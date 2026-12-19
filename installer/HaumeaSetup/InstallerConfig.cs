namespace HaumeaSetup;

public static class InstallerConfig
{
    public const string AppName = "Haumea";
    public const string SetupName = "Haumea Setup";
    public const string Version = "1.0.0";
    public const string Publisher = "Kuiper Execution Suite";

    // Shared with the official key registry server operated by the owner. The
    // installer writes it to %LOCALAPPDATA%\Haumea\.env so the app always starts
    // in registry mode.
    public const string OfficialSecret = "haumea-keyforge-official-registry-v1::7c1f9a4e2d8b6f03a5e7c9d1b3f5a7c9";

    public const string PayloadUrl = "https://github.com/haumeaaaa/haumea/releases/latest/download/Haumea-app-win-x64.zip";
    public const string PythonUrl = "https://www.python.org/ftp/python/3.15.2/python-3.15.2-embed-amd64.zip";
    public const string WebView2Url = "https://go.microsoft.com/fwlink/p/?LinkId=2124703";
    public const string PythonVersion = "3.15";

    public const string RegistryKeyPath = @"Software\Haumea";
}
