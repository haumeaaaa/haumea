using System.IO;
using System.Text.Json;

namespace Haumea.Services;

public sealed class HaumeaSettings
{
    public string PythonPath { get; set; } = "auto";
    public double TimeoutSeconds { get; set; } = 8.0;
    public int? ActivePid { get; set; }
    public bool AutoDock { get; set; } = true;
    public bool AutoInject { get; set; }
    public string OfficialKey { get; set; } = "";
    public string AccountId { get; set; } = "";
    public bool AutoExecuteEnabled { get; set; }
    public double AutoExecuteIntervalSeconds { get; set; } = 3.0;
    public bool AutoExecuteOnAttach { get; set; } = true;
    public string AutoExecuteScript { get; set; } = "";
    public string MultiPlaceId { get; set; } = "920587237";

    public double ClampAutoInterval()
    {
        if (double.IsNaN(AutoExecuteIntervalSeconds) || double.IsInfinity(AutoExecuteIntervalSeconds))
            AutoExecuteIntervalSeconds = 3.0;
        AutoExecuteIntervalSeconds = Math.Clamp(AutoExecuteIntervalSeconds, 1.0, 120.0);
        return AutoExecuteIntervalSeconds;
    }

    private static readonly JsonSerializerOptions JsonOpts = new() { WriteIndented = true };

    public static HaumeaSettings Load()
    {
        try
        {
            if (File.Exists(HaumeaPaths.SettingsFile))
                return JsonSerializer.Deserialize<HaumeaSettings>(File.ReadAllText(HaumeaPaths.SettingsFile)) ?? new HaumeaSettings();
        }
        catch
        {
            // Corrupt/unreadable settings fall back to defaults.
        }
        return new HaumeaSettings();
    }

    public void Save()
    {
        try
        {
            File.WriteAllText(HaumeaPaths.SettingsFile, JsonSerializer.Serialize(this, JsonOpts));
        }
        catch
        {
            // Settings are best-effort; a failed save is reported by Config view on next check.
        }
    }

    public string ResolvePython()
    {
        // HAUMEA_PYTHON overrides everything (portable across machines).
        string envPython = (Environment.GetEnvironmentVariable("HAUMEA_PYTHON") ?? "").Trim();
        if (envPython.Length > 0) return envPython;

        if (!string.IsNullOrWhiteSpace(PythonPath) &&
            !PythonPath.Equals("auto", StringComparison.OrdinalIgnoreCase))
        {
            return PythonPath;
        }

        if (OperatingSystem.IsWindows())
        {
            var local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            try
            {
                var root = Path.Combine(local, "Python");
                if (Directory.Exists(root))
                {
                    foreach (var dir in Directory.GetDirectories(root, "pythoncore-3.15-*").OrderByDescending(d => d))
                    {
                        var exe = Path.Combine(dir, "python.exe");
                        if (File.Exists(exe)) return exe;
                    }
                }
            }
            catch
            {
                // Ignore and continue with remaining candidates.
            }

            var known = Path.Combine(local, "Python", "pythoncore-3.15-64", "python.exe");
            if (File.Exists(known)) return known;
            return "python.exe";
        }
        return "python3";
    }
}
