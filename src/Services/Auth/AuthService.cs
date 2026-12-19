namespace Haumea.Services.Auth;

// Facade between the shell and the configured license provider. In open mode
// there is no provider and no gate: the workspace unlocks without any key.
public static class AuthService
{
    private static bool _initialized;
    private static ILicenseProvider? _provider;

    public static AuthMode Mode { get; private set; } = AuthMode.Open;
    public static string ConfigError { get; private set; } = "";
    public static string RegistryPath { get; private set; } = "";
    public static bool IsOpen => Mode == AuthMode.Open && ConfigError.Length == 0;

    public static void Initialize()
    {
        if (_initialized) return;
        _initialized = true;
        AuthConfig.Load();
        Mode = AuthConfig.Mode;
        ConfigError = AuthConfig.ConfigError;
        RegistryPath = AuthConfig.RegistryPath;
        if (ConfigError.Length > 0 || Mode == AuthMode.Open)
        {
            _provider = null;
            return;
        }
        _provider = Mode == AuthMode.Registry
            ? new RegistryLicenseProvider(AuthConfig.RegistryPath, AuthConfig.Secret)
            : new RemoteLicenseProvider(AuthConfig.ServerUrl);
    }

    private static ILicenseProvider? Provider
    {
        get
        {
            if (!_initialized) Initialize();
            return _provider;
        }
    }

    public static LicenseCheck Validate(string? rawKey, DateTime? nowUtc = null, string? accountId = null)
    {
        var provider = Provider;
        if (ConfigError.Length > 0) return ConfigFailure();
        if (provider == null)
            return new LicenseCheck { Valid = false, State = "open_mode", Message = "License keys are not used in open mode." };
        return provider.Validate(rawKey, nowUtc, accountId);
    }

    public static LicenseCheck RedeemKey(string? rawKey, string accountId, string accountName, DateTime? nowUtc = null)
    {
        var provider = Provider;
        if (ConfigError.Length > 0) return ConfigFailure();
        if (provider == null)
            return new LicenseCheck { Valid = false, State = "open_mode", Message = "License keys are not used in open mode." };
        return provider.RedeemKey(rawKey, accountId, accountName, nowUtc);
    }

    public static string? CaptureRegistryText() => Provider?.CaptureRegistryText();

    public static bool RestoreRegistryText(string? text) => text != null && Provider != null && Provider.RestoreRegistryText(text);

    public static string DescribeExpiry(LicenseInfo info) => RegistryLicenseProvider.DescribeExpiry(info);

    private static LicenseCheck ConfigFailure() => new()
    {
        Valid = false,
        State = "config",
        Message = ConfigError
    };
}
