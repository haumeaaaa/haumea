using System.IO;

namespace HaumeaSetup;

public enum StepStatus
{
    Pending,
    Running,
    Done,
    Warning,
    Failed
}

public sealed class StepDef
{
    public required string Id { get; init; }
    public required string Title { get; init; }
    public required double Weight { get; init; }
}

public sealed class InstallerProgress
{
    public required string StepId { get; init; }
    public StepStatus Status { get; init; }
    public double OverallPercent { get; init; }
    public string Detail { get; init; } = "";
    public string? LogLine { get; init; }
}

public sealed class InstallResult
{
    public bool Ok { get; init; }
    public bool Launched { get; init; }
    public string InstallDir { get; init; } = "";
    public string DataDir { get; init; } = "";
    public string PythonExe { get; init; } = "";
    public string Error { get; init; } = "";
    public List<string> Warnings { get; init; } = new();
    public string LogPath { get; init; } = "";
}

public sealed class ReleaseInfo
{
    public string TagName { get; init; } = "";
    public string DownloadUrl { get; init; } = "";
    public string AssetUpdatedAt { get; init; } = "";
    public string AssetDigest { get; init; } = "";
}

public sealed class InstallerOptions
{
    public string InstallDir { get; set; } = "";
    public string DataDir { get; set; } = "";
    public string PythonDir { get; set; } = "";
    public string PayloadPath { get; set; } = "";
    public string PythonZip { get; set; } = "";
    public string WebView2Installer { get; set; } = "";
    public string LogFile { get; set; } = "";
    public bool NoLaunch { get; set; }
    public bool NoShortcuts { get; set; }
    public bool Silent { get; set; }

    public string PythonExe => Path.Combine(PythonDir, "python.exe");
    public string AppExe => Path.Combine(InstallDir, "Haumea.exe");
    public string LoaderExe => Path.Combine(DataDir, InstallerConfig.LoaderExeName);

    public InstallerOptions Normalize()
    {
        if (string.IsNullOrWhiteSpace(DataDir))
            DataDir = Path.Combine(DefaultLocalAppData(), "Haumea");
        DataDir = Path.GetFullPath(DataDir);
        if (string.IsNullOrWhiteSpace(InstallDir))
            InstallDir = Path.Combine(DataDir, "app");
        InstallDir = Path.GetFullPath(InstallDir);
        if (string.IsNullOrWhiteSpace(PythonDir))
            PythonDir = Path.Combine(DataDir, "python");
        PythonDir = Path.GetFullPath(PythonDir);
        if (string.IsNullOrWhiteSpace(LogFile))
            LogFile = Path.Combine(DataDir, "setup.log");
        LogFile = Path.GetFullPath(LogFile);
        return this;
    }

    public static InstallerOptions Parse(string[] args, bool fromEnvironment = true)
    {
        var opt = new InstallerOptions();
        if (fromEnvironment)
        {
            string envHome = (Environment.GetEnvironmentVariable("HAUMEA_HOME") ?? "").Trim();
            if (envHome.Length > 0) opt.DataDir = envHome;
            string envInstall = (Environment.GetEnvironmentVariable("HAUMEA_INSTALL_DIR") ?? "").Trim();
            if (envInstall.Length > 0) opt.InstallDir = envInstall;
        }
        for (int i = 0; i < args.Length; i++)
        {
            string a = args[i];
            string? Next() => i + 1 < args.Length ? args[++i] : null;
            switch (a.ToLowerInvariant())
            {
                case "--silent":
                case "--headless":
                    opt.Silent = true;
                    break;
                case "--no-launch":
                    opt.NoLaunch = true;
                    break;
                case "--no-shortcuts":
                    opt.NoShortcuts = true;
                    break;
                case "--install-dir":
                    opt.InstallDir = Next() ?? opt.InstallDir;
                    break;
                case "--data-dir":
                    opt.DataDir = Next() ?? opt.DataDir;
                    break;
                case "--python-dir":
                    opt.PythonDir = Next() ?? opt.PythonDir;
                    break;
                case "--payload":
                    opt.PayloadPath = Next() ?? "";
                    break;
                case "--python-zip":
                    opt.PythonZip = Next() ?? "";
                    break;
                case "--webview2-installer":
                    opt.WebView2Installer = Next() ?? "";
                    break;
                case "--log":
                    opt.LogFile = Next() ?? "";
                    break;
                default:
                    if (a.StartsWith("--install-dir=", StringComparison.OrdinalIgnoreCase)) opt.InstallDir = a["--install-dir=".Length..];
                    else if (a.StartsWith("--data-dir=", StringComparison.OrdinalIgnoreCase)) opt.DataDir = a["--data-dir=".Length..];
                    else if (a.StartsWith("--python-dir=", StringComparison.OrdinalIgnoreCase)) opt.PythonDir = a["--python-dir=".Length..];
                    else if (a.StartsWith("--payload=", StringComparison.OrdinalIgnoreCase)) opt.PayloadPath = a["--payload=".Length..];
                    else if (a.StartsWith("--python-zip=", StringComparison.OrdinalIgnoreCase)) opt.PythonZip = a["--python-zip=".Length..];
                    else if (a.StartsWith("--webview2-installer=", StringComparison.OrdinalIgnoreCase)) opt.WebView2Installer = a["--webview2-installer=".Length..];
                    else if (a.StartsWith("--log=", StringComparison.OrdinalIgnoreCase)) opt.LogFile = a["--log=".Length..];
                    break;
            }
        }
        return opt.Normalize();
    }

    private static string DefaultLocalAppData()
    {
        return Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
    }
}
