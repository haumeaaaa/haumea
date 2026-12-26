using System.IO;

namespace Haumea.Services;

public static class HaumeaPaths
{
    public static string DataDir { get; } = ResolveDataDir();
    public static string ScriptsDir => Path.Combine(DataDir, "scripts");
    public static string SettingsFile => Path.Combine(DataDir, "settings.json");
    public static string AccountsFile => Path.Combine(DataDir, "accounts.json");
    public static string RobloxAccountsFile => Path.Combine(DataDir, "roblox_accounts.json");
    public static string TelemetryFile => Path.Combine(DataDir, "telemetry.jsonl");
    public static string ThemeFile => Path.Combine(DataDir, "theme.json");
    public static string ThemeAssetsDir => Path.Combine(DataDir, "themes");
    public static string EngineDir => Path.Combine(AppContext.BaseDirectory, "engine");

    private static string ResolveDataDir()
    {
        var over = (Environment.GetEnvironmentVariable("HAUMEA_HOME") ?? "").Trim();
        string dir;
        if (over.Length > 0)
        {
            try
            {
                dir = Path.GetFullPath(over);
            }
            catch
            {
                dir = over;
            }
        }
        else
        {
            dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Haumea");
        }
        Directory.CreateDirectory(dir);
        Directory.CreateDirectory(Path.Combine(dir, "scripts"));
        return dir;
    }
}
