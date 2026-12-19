using System.IO;

namespace Haumea.Services.Auth;

public enum AuthMode
{
    Open,
    Registry,
    Remote
}

// Authentication configuration.
//
// Release builds ALWAYS validate the signed local registry at
// <data dir>/keys.json with the ECDSA public key embedded in the app. Auth
// environment variables and .env overrides are compiled out of Release, so
// removing or editing configuration can never unlock the workspace.
//
// Debug builds keep the development switches (open/remote + HAUMEA_AUTH_*):
//   HAUMEA_AUTH_MODE=open       workspace without license gate (dev only)
//   HAUMEA_AUTH_MODE=registry   signed local registry (default)
//   HAUMEA_AUTH_MODE=remote     HTTP license API at HAUMEA_AUTH_URL (dev only)
public static class AuthConfig
{
    public const string ModeVariable = "HAUMEA_AUTH_MODE";
    public const string RegistryVariable = "HAUMEA_AUTH_REGISTRY";
    public const string UrlVariable = "HAUMEA_AUTH_URL";
    public const string EnvFileVariable = "HAUMEA_ENV_FILE";
    private const string LegacySecretVariable = "HAUMEA_AUTH_SECRET";

    private static bool _envFilesApplied;

    public static AuthMode Mode { get; private set; } = AuthMode.Registry;
    public static string ConfigError { get; private set; } = "";
    public static string RegistryPath { get; private set; } = Path.Combine(HaumeaPaths.DataDir, "keys.json");
    public static string ServerUrl { get; private set; } = "";
    public static string LoadedEnvFiles { get; private set; } = "";

    public static void Load()
    {
        ApplyEnvFiles();
        Mode = AuthMode.Registry;
        ConfigError = "";
        ServerUrl = "";
        RegistryPath = Path.Combine(HaumeaPaths.DataDir, "keys.json");
#if DEBUG
        LoadDevelopmentOverrides();
#endif
    }

#if DEBUG
    private static void LoadDevelopmentOverrides()
    {
        string rawMode = (Environment.GetEnvironmentVariable(ModeVariable) ?? "").Trim().ToLowerInvariant();
        if (rawMode.Length == 0) return;
        switch (rawMode)
        {
            case "open":
                Mode = AuthMode.Open;
                return;
            case "registry":
                LoadRegistryPathOverride();
                return;
            case "remote":
                Mode = AuthMode.Remote;
                LoadRemoteSettings();
                return;
            default:
                ConfigError = $"Invalid {ModeVariable} '{rawMode}'. Expected open, registry or remote.";
                return;
        }
    }

    private static void LoadRegistryPathOverride()
    {
        string custom = (Environment.GetEnvironmentVariable(RegistryVariable) ?? "").Trim();
        if (custom.Length == 0) return;
        try
        {
            string home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            if (custom == "~") custom = home;
            else if (custom.StartsWith("~/", StringComparison.Ordinal) || custom.StartsWith("~\\", StringComparison.Ordinal))
                custom = Path.Combine(home, custom[2..]);
            if (!Path.IsPathRooted(custom)) custom = Path.Combine(HaumeaPaths.DataDir, custom);
            RegistryPath = Path.GetFullPath(custom);
        }
        catch
        {
            ConfigError = $"{RegistryVariable} is not a valid path.";
        }
    }

    private static void LoadRemoteSettings()
    {
        string raw = (Environment.GetEnvironmentVariable(UrlVariable) ?? "").Trim();
        if (!Uri.TryCreate(raw, UriKind.Absolute, out var uri)
            || (uri.Scheme != Uri.UriSchemeHttp && uri.Scheme != Uri.UriSchemeHttps))
        {
            ConfigError = $"{ModeVariable}=remote requires {UrlVariable} with an absolute http(s) URL.";
            return;
        }
        ServerUrl = raw.TrimEnd('/');
    }
#endif

    private static bool IsAuthVariable(string key) =>
        key.Equals(ModeVariable, StringComparison.OrdinalIgnoreCase)
        || key.Equals(RegistryVariable, StringComparison.OrdinalIgnoreCase)
        || key.Equals(UrlVariable, StringComparison.OrdinalIgnoreCase)
        || key.Equals(LegacySecretVariable, StringComparison.OrdinalIgnoreCase);

    // Loads .env files in increasing priority order (app folder, data folder,
    // HAUMEA_ENV_FILE). Values already present in the real process environment
    // always win. Only HAUMEA_* variables are accepted from .env files and, in
    // Release builds, auth variables are never read from them.
    private static void ApplyEnvFiles()
    {
        if (_envFilesApplied) return;
        _envFilesApplied = true;

        var candidates = new List<string>
        {
            Path.Combine(AppContext.BaseDirectory, ".env"),
            Path.Combine(HaumeaPaths.DataDir, ".env")
        };
        string explicitFile = (Environment.GetEnvironmentVariable(EnvFileVariable) ?? "").Trim();
        if (explicitFile.Length > 0) candidates.Add(explicitFile);

        var fromFiles = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        var applied = new List<string>();
        foreach (string path in candidates)
        {
            try
            {
                if (!File.Exists(path)) continue;
                foreach (var pair in ParseEnvFile(File.ReadAllLines(path)))
                    fromFiles[pair.Key] = pair.Value;
                applied.Add(path);
            }
            catch
            {
                // An unreadable optional .env file is ignored.
            }
        }
        foreach (var pair in fromFiles)
        {
#if !DEBUG
            if (IsAuthVariable(pair.Key)) continue;
#endif
            string? existing = Environment.GetEnvironmentVariable(pair.Key);
            if (string.IsNullOrEmpty(existing))
                Environment.SetEnvironmentVariable(pair.Key, pair.Value);
        }
        LoadedEnvFiles = string.Join(";", applied);
    }

    public static IEnumerable<KeyValuePair<string, string>> ParseEnvFile(IEnumerable<string> lines)
    {
        foreach (string rawLine in lines)
        {
            string line = rawLine.Trim();
            if (line.Length == 0 || line.StartsWith('#')) continue;
            if (line.StartsWith("export ", StringComparison.Ordinal)) line = line[7..].TrimStart();
            int eq = line.IndexOf('=');
            if (eq <= 0) continue;
            string key = line[..eq].Trim().ToUpperInvariant();
            string value = line[(eq + 1)..].Trim();
            bool quoted = value.Length >= 2
                && ((value[0] == '"' && value[^1] == '"') || (value[0] == '\'' && value[^1] == '\''));
            if (quoted)
            {
                value = value[1..^1];
            }
            else
            {
                int comment = value.IndexOf(" #", StringComparison.Ordinal);
                if (comment >= 0) value = value[..comment].TrimEnd();
            }
            if (!key.StartsWith("HAUMEA_", StringComparison.Ordinal)) continue;
            yield return new KeyValuePair<string, string>(key, value);
        }
    }
}
