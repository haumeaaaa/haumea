using System.IO;
using System.Text.Json;

namespace Haumea.Services;

// Reads engine/roblox_compat.json so the Dock can flag targets whose Roblox
// build is not covered by this Haumea version. The engine (roblox_compat.py)
// enforces the same manifest and is the authoritative gate.
public static class RobloxCompat
{
    private static readonly object Sync = new();
    private static string _loadedPath = "";
    private static DateTime _loadedStamp = DateTime.MinValue;
    private static readonly List<string> Supported = new();

    public static string ManifestPath => Path.Combine(HaumeaPaths.EngineDir, "roblox_compat.json");

    private static void EnsureLoaded()
    {
        string path = ManifestPath;
        DateTime stamp;
        try { stamp = File.Exists(path) ? File.GetLastWriteTimeUtc(path) : DateTime.MinValue; }
        catch { stamp = DateTime.MinValue; }
        lock (Sync)
        {
            if (path == _loadedPath && stamp == _loadedStamp) return;
            _loadedPath = path;
            _loadedStamp = stamp;
            Supported.Clear();
            if (stamp == DateTime.MinValue) return;
            try
            {
                using var doc = JsonDocument.Parse(File.ReadAllText(path));
                if (doc.RootElement.ValueKind != JsonValueKind.Object) return;
                if (!doc.RootElement.TryGetProperty("supported", out var items) || items.ValueKind != JsonValueKind.Array) return;
                foreach (var item in items.EnumerateArray())
                {
                    string? raw = null;
                    if (item.ValueKind == JsonValueKind.String) raw = item.GetString();
                    else if (item.ValueKind == JsonValueKind.Object && item.TryGetProperty("client_version_upload", out var cv))
                        raw = cv.GetString();
                    string version = Normalize(raw);
                    if (version.Length > 0 && !Supported.Contains(version)) Supported.Add(version);
                }
            }
            catch
            {
                // Invalid manifest leaves the list empty: fail closed.
            }
        }
    }

    public static string Normalize(string? value)
    {
        if (string.IsNullOrWhiteSpace(value)) return "";
        string s = value.Trim().ToLowerInvariant();
        if (s.StartsWith("version-", StringComparison.Ordinal)) s = s[8..];
        if (s.Length != 16) return "";
        foreach (char c in s)
        {
            bool hex = (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f');
            if (!hex) return "";
        }
        return "version-" + s;
    }

    public static string[] SupportedVersions()
    {
        EnsureLoaded();
        lock (Sync) { return Supported.ToArray(); }
    }

    // Unknown version in the Dock row is not blocked here; the engine still
    // refuses to inject when it cannot detect the client build.
    public static bool IsSupported(string? version)
    {
        string v = Normalize(version);
        if (v.Length == 0) return true;
        EnsureLoaded();
        lock (Sync) { return Supported.Contains(v); }
    }

    public static string UnsupportedMessage(string? version)
    {
        string[] list = SupportedVersions();
        if (list.Length == 0)
            return "Roblox compatibility manifest missing or invalid. Open the Haumea Loader to repair the installation.";
        string v = Normalize(version);
        string shown = v.Length > 0 ? v : (version ?? "unknown");
        return $"Roblox {shown} is not supported by this Haumea build (supported: {string.Join(", ", list)}). Open the Haumea Loader to update.";
    }
}
