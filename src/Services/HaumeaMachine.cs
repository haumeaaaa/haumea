using System.Security.Cryptography;
using System.Text;
using Microsoft.Win32;

namespace Haumea.Services;

// Stable per-machine identifier used to bind a license record to one PC.
// Derived from the Windows MachineGuid (64-bit registry view) so it survives
// app reinstalls and profile changes; only the SHA-256 digest is ever exposed.
public static class HaumeaMachine
{
    public const int IdHexLength = 64;

    private static readonly Lazy<string> CachedId = new(ComputeId);

    public static string Id => CachedId.Value;

    public static bool IsValidId(string? raw)
    {
        string value = (raw ?? "").Trim();
        if (value.Length != IdHexLength) return false;
        foreach (char c in value)
        {
            if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;
        }
        return true;
    }

    private static string ComputeId()
    {
        string seed = "";
        try
        {
            object? value = Registry.GetValue(@"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Cryptography", "MachineGuid", null);
            seed = (value as string ?? "").Trim();
        }
        catch
        {
            seed = "";
        }
        if (seed.Length == 0)
            seed = Environment.MachineName + "|" + Environment.UserDomainName;
        byte[] hash = SHA256.HashData(Encoding.UTF8.GetBytes("haumea-hwid-v1|" + seed.ToLowerInvariant()));
        return Convert.ToHexString(hash).ToLowerInvariant();
    }
}
