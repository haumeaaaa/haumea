using System.Diagnostics;
using System.Net;
using System.Net.Http;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Web;

namespace Haumea.Services;

public sealed record RobloxIdentity(long UserId, string Username, string DisplayName);

public sealed record RobloxTicketResult(string? Ticket, string? Error);

// Roblox web auth client: validates saved .ROBLOSECURITY cookies, asks for
// per-launch authentication tickets and opens the roblox-player protocol.
public sealed class RobloxAuthService
{
    public const long DefaultPlaceId = 920587237;

    private const string AuthTicketUrl = "https://auth.roblox.com/v1/authentication-ticket/";
    private const string AuthenticatedUserUrl = "https://users.roblox.com/v1/users/authenticated";
    private const string Referer = "https://www.roblox.com/";
    private const string BrowserUa = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36";

    private readonly HttpClient _http;

    public RobloxAuthService(HttpClient? http = null)
    {
        _http = http ?? CreateDefaultClient();
    }

    private static HttpClient CreateDefaultClient()
    {
        var handler = new HttpClientHandler
        {
            UseCookies = false,
            AllowAutoRedirect = true,
            AutomaticDecompression = DecompressionMethods.All
        };
        var client = new HttpClient(handler) { Timeout = TimeSpan.FromSeconds(20) };
        client.DefaultRequestHeaders.TryAddWithoutValidation("User-Agent", BrowserUa);
        client.DefaultRequestHeaders.TryAddWithoutValidation("Accept", "application/json, text/plain, */*");
        client.DefaultRequestHeaders.TryAddWithoutValidation("Accept-Language", "en-US,en;q=0.9");
        return client;
    }

    public static string? ExtractCookie(string? raw)
    {
        if (string.IsNullOrWhiteSpace(raw)) return null;
        string value = raw.Trim();
        const string marker = ".ROBLOSECURITY=";
        int idx = value.IndexOf(marker, StringComparison.OrdinalIgnoreCase);
        if (idx >= 0) value = value[(idx + marker.Length)..];
        int semi = value.IndexOf(';');
        if (semi >= 0) value = value[..semi];
        value = value.Trim().Trim('"');
        if (value.Length == 0 || value.Equals("deleted", StringComparison.OrdinalIgnoreCase)) return null;
        return value;
    }

    public async Task<(RobloxIdentity? Identity, string? Error)> ValidateCookieAsync(string? cookie, CancellationToken ct = default)
    {
        string? cleaned = ExtractCookie(cookie);
        if (cleaned == null) return (null, "Paste a valid .ROBLOSECURITY cookie.");
        try
        {
            using var req = new HttpRequestMessage(HttpMethod.Get, AuthenticatedUserUrl);
            req.Headers.TryAddWithoutValidation("Cookie", ".ROBLOSECURITY=" + cleaned);
            using var resp = await _http.SendAsync(req, ct).ConfigureAwait(false);
            if (resp.StatusCode == HttpStatusCode.Unauthorized)
                return (null, "This Roblox session is invalid or expired. Sign in again.");
            if (!resp.IsSuccessStatusCode)
                return (null, $"Roblox rejected the session (HTTP {(int)resp.StatusCode}).");
            string json = await resp.Content.ReadAsStringAsync(ct).ConfigureAwait(false);
            using var doc = JsonDocument.Parse(json);
            var root = doc.RootElement;
            long id = root.TryGetProperty("id", out var idEl) && idEl.TryGetInt64(out var parsedId) ? parsedId : 0;
            string name = root.TryGetProperty("name", out var n) && n.ValueKind == JsonValueKind.String ? n.GetString() ?? "" : "";
            string display = root.TryGetProperty("displayName", out var d) && d.ValueKind == JsonValueKind.String ? d.GetString() ?? "" : "";
            if (id <= 0 || name.Trim().Length == 0)
                return (null, "Roblox returned an unexpected account payload.");
            return (new RobloxIdentity(id, name.Trim(), display.Trim().Length == 0 ? name.Trim() : display.Trim()), null);
        }
        catch (OperationCanceledException)
        {
            return (null, "Roblox did not answer in time.");
        }
        catch (Exception ex)
        {
            return (null, "Could not reach Roblox: " + ex.Message);
        }
    }

    public async Task<RobloxTicketResult> GetAuthTicketAsync(string? cookie, CancellationToken ct = default)
    {
        string? cleaned = ExtractCookie(cookie);
        if (cleaned == null) return new RobloxTicketResult(null, "This account has no saved Roblox session. Sign in again.");

        try
        {
            // First POST without a CSRF token: Roblox answers with the token to echo.
            using var probe = new HttpRequestMessage(HttpMethod.Post, AuthTicketUrl);
            probe.Headers.TryAddWithoutValidation("Cookie", ".ROBLOSECURITY=" + cleaned);
            probe.Headers.Referrer = new Uri(Referer);
            probe.Content = new StringContent("", Encoding.UTF8, "application/json");
            using var probeResp = await _http.SendAsync(probe, ct).ConfigureAwait(false);
            if ((int)probeResp.StatusCode == 429)
                return new RobloxTicketResult(null, "Roblox rate-limited the launch. Wait a moment and try again.");
            if (!probeResp.Headers.TryGetValues("x-csrf-token", out var csrfValues))
                return new RobloxTicketResult(null, $"Roblox denied the session (HTTP {(int)probeResp.StatusCode}). Sign in to this account again.");
            string? csrf = csrfValues.FirstOrDefault();
            if (string.IsNullOrEmpty(csrf))
                return new RobloxTicketResult(null, "Roblox returned an empty CSRF token.");

            using var req = new HttpRequestMessage(HttpMethod.Post, AuthTicketUrl);
            req.Headers.TryAddWithoutValidation("Cookie", ".ROBLOSECURITY=" + cleaned);
            req.Headers.Referrer = new Uri(Referer);
            req.Headers.TryAddWithoutValidation("X-CSRF-TOKEN", csrf);
            req.Headers.TryAddWithoutValidation("RBXAuthenticationNegotiation", "1");
            req.Content = new StringContent("", Encoding.UTF8, "application/json");
            using var resp = await _http.SendAsync(req, ct).ConfigureAwait(false);
            if ((int)resp.StatusCode == 429)
                return new RobloxTicketResult(null, "Roblox rate-limited the launch. Wait a moment and try again.");
            if (resp.Headers.TryGetValues("rbx-authentication-ticket", out var tickets))
            {
                string? ticket = tickets.FirstOrDefault();
                if (!string.IsNullOrEmpty(ticket)) return new RobloxTicketResult(ticket, null);
            }
            return new RobloxTicketResult(null, $"Roblox returned HTTP {(int)resp.StatusCode} with no auth ticket. Sign in to this account again.");
        }
        catch (OperationCanceledException)
        {
            return new RobloxTicketResult(null, "Roblox did not answer in time.");
        }
        catch (Exception ex)
        {
            return new RobloxTicketResult(null, "Could not reach Roblox: " + ex.Message);
        }
    }

    public static string BuildLaunchUri(string ticket, long placeId, long? launchTimeMs = null)
    {
        long resolved = placeId > 0 ? placeId : DefaultPlaceId;
        long unixMs = launchTimeMs ?? DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
        string placeLauncher = $"https://assetgame.roblox.com/game/PlaceLauncher.ashx?request=RequestGame&browserTrackerId=0&placeId={resolved}&isPlayTogetherGame=false";
        string encoded = HttpUtility.UrlEncode(placeLauncher);
        return $"roblox-player:1+launchmode:play+gameinfo:{ticket}+launchtime:{unixMs}+placelauncherurl:{encoded}+browsertrackerid:0+robloxLocale:en_us+gameLocale:en_us";
    }

    private static readonly Regex PlaceRx = new(@"(?:placeId=|/games/)(\d+)", RegexOptions.Compiled);

    public static bool TryParsePlaceId(string? input, out long placeId)
    {
        placeId = 0;
        if (string.IsNullOrWhiteSpace(input)) return false;
        string trimmed = input.Trim();
        if (long.TryParse(trimmed, out placeId)) return placeId > 0;
        placeId = 0;
        var match = PlaceRx.Match(trimmed);
        if (match.Success && long.TryParse(match.Groups[1].Value, out placeId)) return placeId > 0;
        placeId = 0;
        return false;
    }

    public static (bool Ok, string? Error) StartRoblox(string launchUri)
    {
        try
        {
            Process.Start(new ProcessStartInfo { FileName = launchUri, UseShellExecute = true });
            return (true, null);
        }
        catch (Exception ex)
        {
            return (false, "Could not open the roblox-player protocol: " + ex.Message);
        }
    }
}

// Holds the named mutex the Roblox client looks for before allowing a second
// player process. Kept alive for the lifetime of the Haumea window.
public sealed class RobloxMultiInstanceGuard : IDisposable
{
    public const string MutexName = "ROBLOX_singletonEvent";
    private Mutex? _mutex;

    public bool IsHeld => _mutex != null;

    public bool Acquire()
    {
        if (_mutex != null) return true;
        try
        {
            _mutex = new Mutex(false, MutexName, out _);
            return true;
        }
        catch
        {
            _mutex = null;
            return false;
        }
    }

    public void Dispose()
    {
        try { _mutex?.Dispose(); } catch { /* already released */ }
        _mutex = null;
    }
}
