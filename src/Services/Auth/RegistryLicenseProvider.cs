using System.Globalization;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace Haumea.Services.Auth;

// Offline verification of a signed local license registry (keys.json). The
// registry is HMAC-SHA256 signed by whoever issues keys; the shared secret and
// registry path come from AuthConfig, never from source code. Every key record
// is checked against its signature plus its live status/expiry before Haumea
// unlocks. Keys are single-use and single-account bound: RedeemKey stamps
// usedAt/usedBy/usedByName once with a v2 signature, and a consumed key can
// never be redeemed again.
public sealed class RegistryLicenseProvider : ILicenseProvider
{
    public const string SigVersion = "v2";
    public const string LegacySigVersion = "v1";
    public const string InvalidFormatMessage = "Enter a license key in the format KF-XXXX-XXXX-XXXX-XXXX.";

    private static readonly Regex KeyRegex = new(@"^KF-[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4}$", RegexOptions.Compiled);
    private static readonly Regex UuidRegex = new(@"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", RegexOptions.Compiled);
    private static readonly Regex SigRegex = new(@"^[0-9a-f]{64}$", RegexOptions.Compiled);

    private readonly string _registryPath;
    private readonly byte[] _secret;

    public RegistryLicenseProvider(string registryPath, string secret)
    {
        _registryPath = registryPath;
        _secret = Encoding.UTF8.GetBytes(secret);
    }

    public string RegistryFile => _registryPath;

    public string? CaptureRegistryText()
    {
        try
        {
            return File.Exists(_registryPath) ? File.ReadAllText(_registryPath) : null;
        }
        catch
        {
            return null;
        }
    }

    public bool RestoreRegistryText(string? text)
    {
        if (text == null) return false;
        try
        {
            string tmp = _registryPath + "." + Environment.ProcessId + ".restore.tmp";
            File.WriteAllText(tmp, text, new UTF8Encoding(false));
            File.Move(tmp, _registryPath, overwrite: true);
            return true;
        }
        catch
        {
            return false;
        }
    }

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

    // accountId == null: validating for redemption — a used key is rejected.
    // accountId given: validating a signed-in account — the key must be unused
    // (self-heal path) or already linked to that account.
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

            if (matched.UsedAt == null)
            {
                if (string.IsNullOrWhiteSpace(accountId))
                    return Valid(matched);
                // Unused key validated for an existing account: self-heal will re-stamp it.
                return Valid(matched);
            }

            if (string.IsNullOrWhiteSpace(accountId))
                return Fail("used", "This key was already used to create an account. Each key works only once.", matched);
            if (!string.Equals(matched.UsedBy, accountId.Trim(), StringComparison.OrdinalIgnoreCase))
                return Fail("used", "This key is linked to another account.", matched);
            return Valid(matched);
        }
    }

    // Atomically consumes a key once for an account: stamps usedAt/usedBy/
    // usedByName on the matching record, re-signs it with v2 and writes the
    // registry back. Other records are left untouched.
    public LicenseCheck RedeemKey(string? rawKey, string accountId, string accountName, DateTime? nowUtc = null)
    {
        string owner = (accountId ?? "").Trim().ToLowerInvariant();
        if (!UuidRegex.IsMatch(owner))
            return Fail("invalid_account", "Account id is invalid.");
        string name = NormalizeAccountName(accountName);
        if (name.Length == 0)
            return Fail("invalid_account", "Account name is required.");

        var check = Validate(rawKey, nowUtc, accountId: null);
        if (!check.Valid || check.Key == null) return check;

        string path = _registryPath;
        string originalText;
        try
        {
            originalText = File.ReadAllText(path);
        }
        catch
        {
            return Fail("bad_registry", "The license registry is unreadable. Try again later.");
        }

        JsonNode? parsed;
        try
        {
            parsed = JsonNode.Parse(originalText);
        }
        catch
        {
            return Fail("bad_registry", "The license registry is unreadable. Try again later.");
        }
        if (parsed is not JsonObject rootObj || rootObj["keys"] is not JsonArray keysArr)
            return Fail("bad_registry", "The license registry is invalid. Try again later.");

        var info = check.Key;
        int targetIndex = -1;
        for (int i = 0; i < keysArr.Count; i++)
        {
            if (keysArr[i] is JsonObject obj
                && obj["key"] is JsonValue keyValue
                && keyValue.TryGetValue<string>(out var candidate)
                && NormalizeKey(candidate) == info.Key)
            {
                targetIndex = i;
                break;
            }
        }
        if (targetIndex < 0)
            return Fail("unknown", "This key was not found. Check the key and try again.");

        string createdAt = CanonicalIso(info.CreatedAt);
        string? expiresAt = info.ExpiresAt == null ? null : CanonicalIso(info.ExpiresAt);
        string nowIso = (nowUtc ?? DateTime.UtcNow).ToUniversalTime()
            .ToString("yyyy-MM-ddTHH:mm:ss.fffZ", CultureInfo.InvariantCulture);
        string payload = PayloadV2(info.Id, info.Key, createdAt, expiresAt, info.Status, nowIso, owner, name);
        string sig = Convert.ToHexString(HMACSHA256.HashData(_secret, Encoding.UTF8.GetBytes(payload))).ToLowerInvariant();

        var replacement = new JsonObject
        {
            ["id"] = info.Id,
            ["key"] = info.Key,
            ["label"] = info.Label,
            ["createdAt"] = createdAt,
            ["expiresAt"] = expiresAt,
            ["status"] = info.Status,
            ["revokedAt"] = info.RevokedAt,
            ["usedAt"] = nowIso,
            ["usedBy"] = owner,
            ["usedByName"] = name,
            ["sig"] = sig
        };
        keysArr[targetIndex] = replacement;
        rootObj["updatedAt"] = nowIso;
        rootObj["count"] = keysArr.Count;

        string tmp = path + "." + Environment.ProcessId + ".tmp";
        try
        {
            string updatedText = rootObj.ToJsonString(new JsonSerializerOptions
            {
                WriteIndented = true,
                Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping
            });
            File.WriteAllText(tmp, updatedText, new UTF8Encoding(false));
            File.Move(tmp, path, overwrite: true);
        }
        catch
        {
            try
            {
                if (File.Exists(tmp)) File.Delete(tmp);
            }
            catch
            {
                // Best-effort cleanup of the temporary file.
            }
            return Fail("write_failed", "Could not update the license registry. Try again later.", info);
        }

        var updated = new LicenseInfo
        {
            Id = info.Id,
            Key = info.Key,
            Label = info.Label,
            CreatedAt = createdAt,
            ExpiresAt = expiresAt,
            Status = info.Status,
            RevokedAt = info.RevokedAt,
            UsedAt = nowIso,
            UsedBy = owner,
            UsedByName = name,
            Signature = sig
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

    private static string CanonicalIso(string value)
    {
        return DateTimeOffset.TryParse(value, CultureInfo.InvariantCulture, DateTimeStyles.RoundtripKind, out var dto)
            ? dto.UtcDateTime.ToString("yyyy-MM-ddTHH:mm:ss.fffZ", CultureInfo.InvariantCulture)
            : value;
    }

    private static string PayloadV2(string id, string key, string createdAt, string? expiresAt, string status,
        string? usedAt, string? usedBy, string usedByName) =>
        string.Join("|", SigVersion, id, key, createdAt, expiresAt ?? "", status, usedAt ?? "", usedBy ?? "", usedByName);

    private static string PayloadV1(string id, string key, string createdAt, string? expiresAt, string status) =>
        string.Join("|", LegacySigVersion, id, key, createdAt, expiresAt ?? "", status);

    private bool HmacMatches(string payload, string sigHex)
    {
        byte[] expected = HMACSHA256.HashData(_secret, Encoding.UTF8.GetBytes(payload));
        byte[] actual;
        try
        {
            actual = Convert.FromHexString(sigHex);
        }
        catch
        {
            return false;
        }
        return actual.Length == expected.Length && CryptographicOperations.FixedTimeEquals(actual, expected);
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

        bool hasUsedAt = item.TryGetProperty("usedAt", out var usedAtEl);
        bool hasUsedBy = item.TryGetProperty("usedBy", out var usedByEl);
        bool hasUsedByName = item.TryGetProperty("usedByName", out var usedByNameEl);
        bool legacyShape = !hasUsedAt && !hasUsedBy && !hasUsedByName;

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
        bool verified = false;
        if (rawUsedAt == null)
        {
            // v2 records without usage: empty used fields are part of the payload.
            string v2 = PayloadV2(idLower, key, CanonicalIso(createdAt), expiresAt == null ? null : CanonicalIso(expiresAt), status, null, null, "");
            verified = HmacMatches(v2, sig);
        }
        else
        {
            string v2 = PayloadV2(idLower, key, CanonicalIso(createdAt), expiresAt == null ? null : CanonicalIso(expiresAt), status,
                CanonicalIso(rawUsedAt), rawUsedBy, rawUsedByName);
            verified = HmacMatches(v2, sig);
        }
        if (!verified && legacyShape)
        {
            // v1 registry written before single-use support: no used fields.
            verified = HmacMatches(PayloadV1(idLower, key, createdAt, expiresAt, status), sig);
        }
        if (!verified) return false;

        if (rawUsedAt == null)
        {
            info = new LicenseInfo
            {
                Id = idLower,
                Key = key,
                Label = label ?? "",
                CreatedAt = CanonicalIso(createdAt),
                ExpiresAt = expiresAt == null ? null : CanonicalIso(expiresAt),
                Status = status,
                RevokedAt = revokedAt,
                Signature = sig
            };
        }
        else
        {
            info = new LicenseInfo
            {
                Id = idLower,
                Key = key,
                Label = label ?? "",
                CreatedAt = CanonicalIso(createdAt),
                ExpiresAt = expiresAt == null ? null : CanonicalIso(expiresAt),
                Status = status,
                RevokedAt = revokedAt,
                UsedAt = CanonicalIso(rawUsedAt),
                UsedBy = rawUsedBy,
                UsedByName = rawUsedByName,
                Signature = sig
            };
        }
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
