using System.Net.Http;
using System.Text;
using System.Text.Json;

namespace Haumea.Services.Auth;

// Client for an external license API. Contract:
//   POST {base}/api/validate  {"key": "...", "accountId": "..."?}
//        -> {"valid": bool, "state": "...", "key": {...}?}
//   POST {base}/api/redeem    {"key": "...", "accountId": "...", "accountName": "..."}
//        -> {"ok": true, "state": "redeemed", "key": {...}}  (200)
//        -> {"ok": false, "state": "...", "message": "..."}  (error status)
// Messages shown in the UI are always produced locally from the state code,
// never copied from the server, so UI text stays consistent and neutral.
public sealed class RemoteLicenseProvider : ILicenseProvider
{
    private static readonly HttpClient Http = new() { Timeout = TimeSpan.FromSeconds(8) };
    private readonly string _baseUrl;

    public RemoteLicenseProvider(string baseUrl)
    {
        _baseUrl = baseUrl.TrimEnd('/');
    }

    public LicenseCheck Validate(string? rawKey, DateTime? nowUtc = null, string? accountId = null)
    {
        string key = RegistryLicenseProvider.NormalizeKey(rawKey);
        if (!RegistryLicenseProvider.IsKeyFormat(key))
            return Fail("invalid_format");

        var payload = new Dictionary<string, object?> { ["key"] = key };
        if (!string.IsNullOrWhiteSpace(accountId))
            payload["accountId"] = accountId.Trim().ToLowerInvariant();

        if (!TryPost("/api/validate", payload, out _, out var doc, out string error))
            return Fail("unreachable", error);
        using (doc)
        {
            var root = doc!.RootElement;
            bool valid = GetBool(root, "valid");
            string state = GetString(root, "state") ?? (valid ? "valid" : "unknown");
            if (!valid) return Fail(state);
            var info = ReadInfo(root, key);
            if (info == null) return Fail("unknown");
            return new LicenseCheck
            {
                Valid = true,
                State = state,
                Message = state == "redeemed" ? "License key activated." : "License key accepted.",
                Key = info
            };
        }
    }

    public LicenseCheck RedeemKey(string? rawKey, string accountId, string accountName, DateTime? nowUtc = null)
    {
        string owner = (accountId ?? "").Trim().ToLowerInvariant();
        if (!RegistryLicenseProvider.IsValidAccountId(owner))
            return Fail("invalid_account");
        string name = RegistryLicenseProvider.NormalizeAccountName(accountName);
        if (name.Length == 0)
            return Fail("invalid_account");

        string key = RegistryLicenseProvider.NormalizeKey(rawKey);
        if (!RegistryLicenseProvider.IsKeyFormat(key))
            return Fail("invalid_format");

        var payload = new Dictionary<string, object?>
        {
            ["key"] = key,
            ["accountId"] = owner,
            ["accountName"] = name
        };
        if (!TryPost("/api/redeem", payload, out _, out var doc, out string error))
            return Fail("unreachable", error);
        using (doc)
        {
            var root = doc!.RootElement;
            if (GetBool(root, "ok"))
            {
                var info = ReadInfo(root, key);
                if (info == null) return Fail("unreachable", ServerError);
                return new LicenseCheck
                {
                    Valid = true,
                    State = "redeemed",
                    Message = "License key activated.",
                    Key = info
                };
            }
            return Fail(GetString(root, "state") ?? "unknown");
        }
    }

    public string? CaptureRegistryText() => null;

    public bool RestoreRegistryText(string? text) => false;

    private bool TryPost(string route, object payload, out int status, out JsonDocument? doc, out string error)
    {
        status = 0;
        doc = null;
        error = "";
        try
        {
            string json = JsonSerializer.Serialize(payload);
            using var request = new HttpRequestMessage(HttpMethod.Post, _baseUrl + route)
            {
                Content = new StringContent(json, Encoding.UTF8, "application/json")
            };
            using var response = Http.Send(request);
            status = (int)response.StatusCode;
            string body = response.Content.ReadAsStringAsync().GetAwaiter().GetResult();
            try
            {
                doc = JsonDocument.Parse(body);
            }
            catch (JsonException)
            {
                error = ServerError;
                return false;
            }
            if (doc.RootElement.ValueKind != JsonValueKind.Object)
            {
                doc.Dispose();
                doc = null;
                error = ServerError;
                return false;
            }
            // 4xx responses still carry a valid {ok:false,state} body.
            if (status >= 500)
            {
                doc.Dispose();
                doc = null;
                error = ServerError;
                return false;
            }
            return true;
        }
        catch (Exception ex) when (ex is HttpRequestException or TaskCanceledException or InvalidOperationException or UriFormatException)
        {
            error = "Could not reach the license server. Check HAUMEA_AUTH_URL and try again.";
            return false;
        }
    }

    private const string ServerError = "The license server returned an unexpected response. Try again later.";

    private static LicenseInfo? ReadInfo(JsonElement root, string fallbackKey)
    {
        if (!root.TryGetProperty("key", out var el) || el.ValueKind != JsonValueKind.Object) return null;
        string? key = GetString(el, "key");
        if (string.IsNullOrWhiteSpace(key)) key = fallbackKey;
        string? status = GetString(el, "status");
        return new LicenseInfo
        {
            Id = GetString(el, "id") ?? "",
            Key = RegistryLicenseProvider.NormalizeKey(key),
            Label = GetString(el, "label") ?? "",
            CreatedAt = GetString(el, "createdAt") ?? "",
            ExpiresAt = GetString(el, "expiresAt"),
            Status = string.IsNullOrWhiteSpace(status) ? "active" : status!,
            RevokedAt = GetString(el, "revokedAt"),
            UsedAt = GetString(el, "usedAt"),
            UsedBy = GetString(el, "usedBy"),
            UsedByName = GetString(el, "usedByName") ?? ""
        };
    }

    private static string? GetString(JsonElement obj, string name)
    {
        if (!obj.TryGetProperty(name, out var el)) return null;
        return el.ValueKind == JsonValueKind.String ? el.GetString() : null;
    }

    private static bool GetBool(JsonElement obj, string name) =>
        obj.TryGetProperty(name, out var el) && el.ValueKind == JsonValueKind.True;

    private static LicenseCheck Fail(string state, string? message = null) => new()
    {
        Valid = false,
        State = state,
        Message = message ?? MessageFor(state)
    };

    private static string MessageFor(string state) => state switch
    {
        "invalid_format" => RegistryLicenseProvider.InvalidFormatMessage,
        "no_registry" => "No license registry yet. Try again later.",
        "invalid_signature" => "This key is not valid.",
        "revoked" => "This key was revoked.",
        "expired" => "This key has expired.",
        "inactive" => "This key is deactivated.",
        "used" => "This key was already used to create an account. Each key works only once.",
        "invalid_account" => "Account id is invalid.",
        "unreachable" => "Could not reach the license server. Check HAUMEA_AUTH_URL and try again.",
        "bad_registry" => "The license server returned an unexpected response. Try again later.",
        _ => "This key was not found. Check the key and try again."
    };
}
