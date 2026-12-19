namespace Haumea.Services.Auth;

public sealed class LicenseInfo
{
    public string Id { get; init; } = "";
    public string Key { get; init; } = "";
    public string Label { get; init; } = "";
    public string CreatedAt { get; init; } = "";
    public string? ExpiresAt { get; init; }
    public string Status { get; init; } = "";
    public string? RevokedAt { get; init; }
    public string? UsedAt { get; init; }
    public string? UsedBy { get; init; }
    public string UsedByName { get; init; } = "";
    public string Hwid { get; init; } = "";
    public string Signature { get; init; } = "";
}

public sealed class LicenseCheck
{
    public bool Valid { get; init; }
    public string State { get; init; } = "";
    public string Message { get; init; } = "";
    public LicenseInfo? Key { get; init; }
}

// Provider contract shared by the signed local registry and the remote API.
public interface ILicenseProvider
{
    LicenseCheck Validate(string? rawKey, DateTime? nowUtc = null, string? accountId = null);
    LicenseCheck RedeemKey(string? rawKey, string accountId, string accountName, DateTime? nowUtc = null);
    string? CaptureRegistryText();
    bool RestoreRegistryText(string? text);
}
