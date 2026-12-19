using System.Globalization;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace Haumea.Services.Auth;

// Offline verification of a signed local license registry (keys.json). Each
// record carries an ECDSA P-256 signature (SHA-256, IEEE P1363, v3 payload)
// produced by the owner's issuer; the app only holds the public key, so a
// client cannot forge, reactivate, extend or rebind a key by editing files.
// The registry file is read-only for Haumea: RedeemKey binds the key to the
// local account without rewriting the signed registry.
public sealed class RegistryLicenseProvider : ILicenseProvider
{
    public const string SigVersion = "v3";
    public const string InvalidFormatMessage = "Enter a license key in the format KF-XXXX-XXXX-XXXX-XXXX.";

    private static readonly Regex KeyRegex = new(@"^KF-[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}$", RegexOptions.Compiled);
    private static readonly Regex UuidRegex = new(@"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", RegexOptions.Compiled);
    private static readonly Regex SigRegex = new(@"^[0-9a-f]{128}$", RegexOptions.Compiled);
    private static readonly Regex HwidRegex = new(@"^[0-9a-f]{64}$", RegexOptions.Compiled);

    private readonly string _registryPath;

    public RegistryLicenseProvider(string registryPath)
    {
        _registryPath = registryPath;
    }

    public string RegistryFile => _registryPath;

    // The registry is signed by the issuer and never modified by Haumea.
    public string? CaptureRegistryText() => null;

    public bool RestoreRegistryText(string? text) => false;

    public static string NormalizeKey(string? raw)
    {
        if (string.IsNullOrWhiteSpace(raw)) return "";
        string s = raw.Trim().ToUpperInvariant()
            .Replace(" ", "", StringComparison.Ordinal)
            .Replace("\t", "", StringComparison.Ordinal)
            .Replace("\u2013", "-", StringComparison.Ordinal)
            .Replace("\u2014", "-", StringComparison.Ordinal);
        if (KeyRegex.IsMatch(s)) return s;

        var chars = s.Where(char.IsLetterOrDigit).ToArray();
        string alnum = new string(chars);
        if (alnum.StartsWith("KF", StringComparison.Ordinal)) alnum = alnum[2..];
        if (alnum.Length == 16 && alnum.All(c => (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9')))
            return $"KF-{alnum[..4]}-{alnum[4..8]}-{alnum[8..12]}-{alnum[12..16]}";
        return s;
    }

    public static bool IsKeyFormat(string key) => KeyRegex.IsMatch(key ?? "");

    internal static bool IsValidAccountId(string? owner) => UuidRegex.IsMatch((owner ?? "").Trim().ToLowerInvariant());

    internal static string NormalizeAccountName(string? raw)
    {
        if (string.IsNullOrWhiteSpace(raw)) return "";
        string collapsed = string.Join(" ", raw.Trim().Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries));
        return collapsed.Length > 60 ? collapsed[..60] : collapsed;
    }

    // accountId == null: validating for redemption — a key used by an account
    // in the signed registry is rejected.
    // accountId given: validating a signed-in account — the key must be unused
    // (self-heal path), linked to that account in the registry, or already
    // stored on that same local account.
    public LicenseCheck Validate(string? rawKey, DateTime? nowUtc = null, string? accountId = null)
    {
        string key = NormalizeKey(rawKey);
        if (!KeyRegex.IsMatch(key))
            return Fail("invalid_format", InvalidFormatMessage);

        string path = _registryPath;
        if (!File.Exists(path))
            return Fail("no_registry", "No license registry yet. Try again later.");

        JsonDocument doc;
        try
        {
            doc = JsonDocument.Parse(File.ReadAllText(path));
        }
        catch
        {
            return Fail("bad_registry", "The license registry is unreadable. Try again later.");
        }

        using (doc)
        {
            var root = doc.RootElement;
            if (root.ValueKind != JsonValueKind.Object
                || !root.TryGetProperty("keys", out var keysEl)
                || keysEl.ValueKind != JsonValueKind.Array)
            {
                return Fail("bad_registry", "The license registry is invalid. Try again later.");
            }

            bool damaged = false;
            LicenseInfo? matched = null;
            foreach (var item in keysEl.EnumerateArray())
            {
                if (item.ValueKind != JsonValueKind.Object) continue;
                string? candidate = GetString(item, "key");
                if (candidate == null || NormalizeKey(candidate) != key) continue;
                if (TryReadRecord(item, out var info))
                {
                    matched = info;
                    break;
                }
                damaged = true;
            }

            if (matched == null)
            {
                return damaged
                    ? Fail("invalid_signature", "This key is not valid.")
                    : Fail("unknown", "This key was not found. Check the key and try again.");
            }

            DateTime now = nowUtc ?? DateTime.UtcNow;
            if (matched.Status == "revoked")
                return Fail("revoked", "This key was revoked.", matched);
            if (matched.ExpiresAt != null)
            {
                if (!DateTimeOffset.TryParse(matched.ExpiresAt, CultureInfo.InvariantCulture, DateTimeStyles.RoundtripKind, out var expiry))
                    return Fail("bad_registry", "The key expiry in the license registry is invalid.", matched);
                if (expiry.UtcDateTime <= now)
                    return Fail("expired", "This key has expired.", matched);
            }
            if (matched.Status == "inactive")
                return Fail("inactive", "This key is deactivated.", matched);

            // Machine binding: when the signed record carries a hwid it only
            // works on that machine.
            if (matched.Hwid.Length > 0 && !string.Equals(matched.Hwid, HaumeaMachine.Id, StringComparison.Ordinal))
                return Fail("hwid", "This key is bound to another machine. Ask the owner for a key for this machine.", matched);

            string owner = (accountId ?? "").Trim().ToLowerInvariant();
            if (matched.UsedAt != null)
            {
                if (owner.Length == 0)
                    return Fail("used", "This key was already used to create an account. Each key works only once.", matched);
                if (!string.Equals(matched.UsedBy, owner, StringComparison.OrdinalIgnoreCase))
                    return Fail("used", "This key is linked to another account.", matched);
                return Valid(matched);
            }

            if (owner.Length == 0)
                return Valid(matched);

            // Single-use local binding: a key already stored on another local
            // account cannot be claimed by a second account.
            if (ClaimedByAnotherLocalAccount(key, owner))
                return Fail("used", "This key is linked to another account.", matched);
            return Valid(matched);
        }
    }

    // Binds the key to the account once. The signed registry is never rewritten;
    // the binding lives in accounts.json (HaumeaAccounts). Returns a check with
    // the usage stamped in memory for the current session.
    public LicenseCheck RedeemKey(string? rawKey, string accountId, string accountName, DateTime? nowUtc = null)
    {
        string owner = (accountId ?? "").Trim().ToLowerInvariant();
        if (!UuidRegex.IsMatch(owner))
            return Fail("invalid_account", "Account id is invalid.");
        string name = NormalizeAccountName(accountName);
        if (name.Length == 0)
            return Fail("invalid_account", "Account name is required.");

        var check = Validate(rawKey, nowUtc, accountId: owner);
        if (!check.Valid || check.Key == null) return check;

        var info = check.Key;
        if (info.UsedAt != null)
        {
            if (!string.Equals(info.UsedBy, owner, StringComparison.OrdinalIgnoreCase))
                return Fail("used", "This key is linked to another account.", info);
            return new LicenseCheck
            {
                Valid = true,
                State = "redeemed",
                Message = "License key activated.",
                Key = info
            };
        }

        string nowIso = (nowUtc ?? DateTime.UtcNow).ToUniversalTime()
            .ToString("yyyy-MM-ddTHH:mm:ss.fffZ", CultureInfo.InvariantCulture);
        var updated = new LicenseInfo
        {
            Id = info.Id,
            Key = info.Key,
            Label = info.Label,
            CreatedAt = info.CreatedAt,
            ExpiresAt = info.ExpiresAt,
            Status = info.Status,
            RevokedAt = info.RevokedAt,
            UsedAt = nowIso,
            UsedBy = owner,
            UsedByName = name,
            Hwid = info.Hwid,
            Signature = info.Signature
        };
        return new LicenseCheck
        {
            Valid = true,
            State = "redeemed",
            Message = "License key activated.",
            Key = updated
        };
    }

    public static string DescribeExpiry(LicenseInfo info)
    {
        if (info.ExpiresAt == null) return "never expires";
        if (!DateTimeOffset.TryParse(info.ExpiresAt, CultureInfo.InvariantCulture, DateTimeStyles.RoundtripKind, out var expiry))
            return "unknown expiry";
        return "expires " + expiry.ToLocalTime().ToString("yyyy-MM-dd HH:mm", CultureInfo.InvariantCulture);
    }

    private static LicenseCheck Valid(LicenseInfo info) => new()
    {
        Valid = true,
        State = "valid",
        Message = "License key accepted.",
        Key = info
    };

    private static bool ClaimedByAnotherLocalAccount(string normalizedKey, string owner)
    {
        foreach (var account in HaumeaAccounts.LoadAll())
        {
            if (string.Equals(account.Id, owner, StringComparison.OrdinalIgnoreCase)) continue;
            if (string.Equals(NormalizeKey(account.Key), normalizedKey, StringComparison.Ordinal))
                return true;
        }
        return false;
    }

    private static string CanonicalIso(string value)
    {
        return DateTimeOffset.TryParse(value, CultureInfo.InvariantCulture, DateTimeStyles.RoundtripKind, out var dto)
            ? dto.UtcDateTime.ToString("yyyy-MM-ddTHH:mm:ss.fffZ", CultureInfo.InvariantCulture)
            : value;
    }

    private static string Payload(string id, string key, string createdAt, string? expiresAt, string status,
        string? usedAt, string? usedBy, string usedByName, string hwid) =>
        string.Join("|", SigVersion, id, key, createdAt, expiresAt ?? "", status, usedAt ?? "", usedBy ?? "", usedByName, hwid ?? "");

    private static bool SignatureMatches(string payload, string sigHex)
    {
        byte[] sig;
        try
        {
            sig = Convert.FromHexString(sigHex);
        }
        catch
        {
            return false;
        }
        if (sig.Length != 64) return false;
        try
        {
            using var ecdsa = ECDsa.Create();
            ecdsa.ImportSubjectPublicKeyInfo(Convert.FromBase64String(LicensePublicKey.SpkiBase64), out _);
            return ecdsa.VerifyData(Encoding.UTF8.GetBytes(payload), sig,
                HashAlgorithmName.SHA256, DSASignatureFormat.IeeeP1363FixedFieldConcatenation);
        }
        catch
        {
            return false;
        }
    }

    private bool TryReadRecord(JsonElement item, out LicenseInfo info)
    {
        info = null!;
        string? id = GetString(item, "id");
        string? key = GetString(item, "key");
        string? label = GetString(item, "label");
        string? createdAt = GetString(item, "createdAt");
        string? expiresAt = GetString(item, "expiresAt");
        string? status = GetString(item, "status");
        string? revokedAt = GetString(item, "revokedAt");
        string? sig = GetString(item, "sig");

        if (id == null || !UuidRegex.IsMatch(id.ToLowerInvariant())) return false;
        if (key == null) return false;
        key = NormalizeKey(key);
        if (!KeyRegex.IsMatch(key)) return false;
        if (createdAt == null || !DateTimeOffset.TryParse(createdAt, CultureInfo.InvariantCulture, DateTimeStyles.RoundtripKind, out _)) return false;
        if (expiresAt != null && !DateTimeOffset.TryParse(expiresAt, CultureInfo.InvariantCulture, DateTimeStyles.RoundtripKind, out _)) return false;
        if (status != "active" && status != "inactive" && status != "revoked") return false;
        if (sig == null || !SigRegex.IsMatch(sig)) return false;

        string hwid = "";
        if (item.TryGetProperty("hwid", out var hwidEl) && hwidEl.ValueKind != JsonValueKind.Null)
        {
            if (hwidEl.ValueKind != JsonValueKind.String) return false;
            hwid = (hwidEl.GetString() ?? "").Trim().ToLowerInvariant();
            if (hwid.Length > 0 && !HwidRegex.IsMatch(hwid)) return false;
        }

        bool hasUsedAt = item.TryGetProperty("usedAt", out var usedAtEl);
        bool hasUsedBy = item.TryGetProperty("usedBy", out var usedByEl);
        bool hasUsedByName = item.TryGetProperty("usedByName", out var usedByNameEl);

        string? rawUsedAt = null;
        if (hasUsedAt && usedAtEl.ValueKind != JsonValueKind.Null)
        {
            if (usedAtEl.ValueKind != JsonValueKind.String) return false;
            rawUsedAt = usedAtEl.GetString();
            if (string.IsNullOrWhiteSpace(rawUsedAt)
                || !DateTimeOffset.TryParse(rawUsedAt, CultureInfo.InvariantCulture, DateTimeStyles.RoundtripKind, out _))
                return false;
        }

        string? rawUsedBy = null;
        if (rawUsedAt != null)
        {
            if (!hasUsedBy || usedByEl.ValueKind != JsonValueKind.String) return false;
            rawUsedBy = usedByEl.GetString()?.Trim().ToLowerInvariant();
            if (rawUsedBy == null || !UuidRegex.IsMatch(rawUsedBy)) return false;
        }

        string rawUsedByName = "";
        if (rawUsedAt != null && hasUsedByName && usedByNameEl.ValueKind != JsonValueKind.Null)
        {
            if (usedByNameEl.ValueKind != JsonValueKind.String) return false;
            rawUsedByName = NormalizeAccountName(usedByNameEl.GetString());
        }

        string idLower = id.ToLowerInvariant();
        string createdCanon = CanonicalIso(createdAt);
        string? expiresCanon = expiresAt == null ? null : CanonicalIso(expiresAt);
        string payload = rawUsedAt == null
            ? Payload(idLower, key, createdCanon, expiresCanon, status, null, null, "", hwid)
            : Payload(idLower, key, createdCanon, expiresCanon, status, CanonicalIso(rawUsedAt), rawUsedBy, rawUsedByName, hwid);
        if (!SignatureMatches(payload, sig)) return false;

        info = new LicenseInfo
        {
            Id = idLower,
            Key = key,
            Label = label ?? "",
            CreatedAt = createdCanon,
            ExpiresAt = expiresCanon,
            Status = status,
            RevokedAt = revokedAt,
            UsedAt = rawUsedAt == null ? null : CanonicalIso(rawUsedAt),
            UsedBy = rawUsedBy,
            UsedByName = rawUsedByName,
            Hwid = hwid,
            Signature = sig
        };
        return true;
    }

    private static string? GetString(JsonElement obj, string name)
    {
        if (!obj.TryGetProperty(name, out var el)) return null;
        return el.ValueKind == JsonValueKind.String ? el.GetString() : null;
    }

    private static LicenseCheck Fail(string state, string message, LicenseInfo? key = null) => new()
    {
        Valid = false,
        State = state,
        Message = message,
        Key = key
    };
}
