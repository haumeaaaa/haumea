namespace Haumea.Services.Auth;

// Facade between the shell and the configured license provider. Release
// builds always validate against the signed registry (never open); Open and
// Remote providers exist only in DEBUG builds for local development.
public static class AuthService
{
    private static bool _initialized;
    private static ILicenseProvider? _provider;

    public static AuthMode Mode { get; private set; } = AuthMode.Registry;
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
        if (ConfigError.Length > 0)
        {
            _provider = null;
            return;
        }
        _provider = Mode switch
        {
            AuthMode.Registry => new RegistryLicenseProvider(AuthConfig.RegistryPath),
#if DEBUG
            AuthMode.Remote => new RemoteLicenseProvider(AuthConfig.ServerUrl),
#endif
            _ => null
        };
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
        if (provider == null) return GateUnavailable();
        return provider.Validate(rawKey, nowUtc, accountId);
    }

    public static LicenseCheck RedeemKey(string? rawKey, string accountId, string accountName, DateTime? nowUtc = null)
    {
        var provider = Provider;
        if (ConfigError.Length > 0) return ConfigFailure();
        if (provider == null) return GateUnavailable();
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

    // Fail closed: with no provider the gate stays locked.
    private static LicenseCheck GateUnavailable() => new()
    {
        Valid = false,
        State = "locked",
        Message = "License gate unavailable. Reinstall Haumea."
    };
}
