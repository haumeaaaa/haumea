using System.ComponentModel;
using System.Globalization;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Runtime.CompilerServices;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace Haumea.Services;

public enum ScriptSourceFilter
{
    All,
    ScriptBlox,
    RobloxScripts
}

public enum ScriptSort
{
    Relevance,
    MostViewed,
    Newest
}

public enum ScriptTypeFilter
{
    All,
    Free,
    Key,
    Paid
}

// One search hit from either source, already normalized for the Search view.
public sealed class ScriptResult : INotifyPropertyChanged
{
    private static readonly Brush SbFg = Frozen("#7CC4FF");
    private static readonly Brush SbBg = Tint("#7CC4FF", 0x1E);
    private static readonly Brush RsFg = Frozen("#93A2FF");
    private static readonly Brush RsBg = Tint("#93A2FF", 0x1E);
    private static readonly Brush FreeFg = Frozen("#5FD3A5");
    private static readonly Brush FreeBg = Tint("#5FD3A5", 0x1C);
    private static readonly Brush KeyFg = Frozen("#E8BD6B");
    private static readonly Brush KeyBg = Tint("#E8BD6B", 0x1E);
    private static readonly Brush PaidFg = Frozen("#F09AB6");
    private static readonly Brush PaidBg = Tint("#F09AB6", 0x1E);
    private static readonly Brush OkFg = Frozen("#5FD3A5");
    private static readonly Brush OkBg = Tint("#5FD3A5", 0x18);
    private static readonly Brush WarnFg = Frozen("#E8BD6B");
    private static readonly Brush WarnBg = Tint("#E8BD6B", 0x1E);
    private static readonly Brush ErrorFg = Frozen("#F07A93");
    private static readonly Brush ErrorBg = Tint("#F07A93", 0x1E);
    private static readonly Brush NeutralFg = Frozen("#B9C2D2");
    private static readonly Brush NeutralBg = Tint("#B9C2D2", 0x18);
    private static readonly Brush ExactFg = Frozen("#7CC4FF");
    private static readonly Brush ExactBg = Tint("#7CC4FF", 0x1E);

    private BitmapSource? _thumbnail;

    public event PropertyChangedEventHandler? PropertyChanged;

    public string Source { get; set; } = "";
    public string SourceKey { get; set; } = "";
    public string Title { get; set; } = "";
    public string Slug { get; set; } = "";
    public string PageUrl { get; set; } = "";
    public string RawUrl { get; set; } = "";
    public string InlineScript { get; set; } = "";
    public string ThumbnailUrl { get; set; } = "";
    public string Game { get; set; } = "";
    public string Author { get; set; } = "";
    public string Description { get; set; } = "";
    public string ScriptType { get; set; } = "Free";
    public string StatusLabel { get; set; } = "Working";
    public long Views { get; set; }
    public long Likes { get; set; }
    public bool IsPatched { get; set; }
    public bool IsBroken { get; set; }
    public bool IsUniversal { get; set; }
    public bool IsExactMatch { get; set; }
    public int MatchScore { get; set; }
    public DateTime? CreatedAt { get; set; }

    public string SourceShort => SourceKey == "robloxscripts" ? "RS" : "SB";

    public string BadgeText => SourceKey == "robloxscripts" ? "RobloxScripts" : "ScriptBlox";

    public Brush SourceBrush => SourceKey == "robloxscripts" ? RsFg : SbFg;

    public Brush SourceBackground => SourceKey == "robloxscripts" ? RsBg : SbBg;

    public Brush TypeBrush => ScriptType switch
    {
        "Paid" => PaidFg,
        "Key" => KeyFg,
        _ => FreeFg
    };

    public Brush TypeBackground => ScriptType switch
    {
        "Paid" => PaidBg,
        "Key" => KeyBg,
        _ => FreeBg
    };

    public Brush StatusBrush
    {
        get
        {
            string status = (StatusLabel ?? "").ToLowerInvariant();
            if (status.Contains("broken") || status.Contains("detected")) return ErrorFg;
            if (status.Contains("patch")) return WarnFg;
            if (status.Contains("work") || status.Contains("active") || status.Contains("verified")) return OkFg;
            return NeutralFg;
        }
    }

    public Brush StatusBackground
    {
        get
        {
            string status = (StatusLabel ?? "").ToLowerInvariant();
            if (status.Contains("broken") || status.Contains("detected")) return ErrorBg;
            if (status.Contains("patch")) return WarnBg;
            if (status.Contains("work") || status.Contains("active") || status.Contains("verified")) return OkBg;
            return NeutralBg;
        }
    }

    public string ViewsLabel => ScriptHubService.FormatCount(Views) + " views";

    public string GameLabel => string.IsNullOrWhiteSpace(Game) ? "Any game" : Game;

    public string MetaLine
    {
        get
        {
            var parts = new List<string> { GameLabel, ViewsLabel };
            if (!string.IsNullOrWhiteSpace(Author)) parts.Add("by " + Author);
            return string.Join(" · ", parts);
        }
    }

    public Visibility DescriptionVisibility =>
        string.IsNullOrWhiteSpace(Description) ? Visibility.Collapsed : Visibility.Visible;

    public Visibility ExactVisibility => IsExactMatch ? Visibility.Visible : Visibility.Collapsed;

    public Brush ExactBrush => ExactFg;

    public Brush ExactBackground => ExactBg;

    public BitmapSource? Thumbnail
    {
        get => _thumbnail;
        set
        {
            if (ReferenceEquals(_thumbnail, value)) return;
            _thumbnail = value;
            Raise(nameof(Thumbnail));
            Raise(nameof(ThumbnailVisibility));
            Raise(nameof(PlaceholderVisibility));
        }
    }

    public Visibility ThumbnailVisibility => _thumbnail != null ? Visibility.Visible : Visibility.Collapsed;

    public Visibility PlaceholderVisibility => _thumbnail != null ? Visibility.Collapsed : Visibility.Visible;

    private void Raise([CallerMemberName] string? propertyName = null) =>
        PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(propertyName));

    private static Brush Frozen(string hex)
    {
        var brush = new SolidColorBrush((Color)ColorConverter.ConvertFromString(hex));
        brush.Freeze();
        return brush;
    }

    private static Brush Tint(string hex, byte alpha)
    {
        var color = (Color)ColorConverter.ConvertFromString(hex);
        var brush = new SolidColorBrush(Color.FromArgb(alpha, color.R, color.G, color.B));
        brush.Freeze();
        return brush;
    }
}

public sealed class ScriptSearchResponse
{
    public string Query { get; set; } = "";
    public List<ScriptResult> Results { get; set; } = new();
    public int ScriptBloxCount { get; set; }
    public int RobloxScriptsCount { get; set; }
    public string? ScriptBloxError { get; set; }
    public string? RobloxScriptsError { get; set; }
    public bool RequestedScriptBlox { get; set; }
    public bool RequestedRobloxScripts { get; set; }

    public bool HasAnyError => !string.IsNullOrWhiteSpace(ScriptBloxError) || !string.IsNullOrWhiteSpace(RobloxScriptsError);

    public bool AllRequestedFailed
    {
        get
        {
            if (!HasAnyError) return false;
            bool sbFailed = RequestedScriptBlox && !string.IsNullOrWhiteSpace(ScriptBloxError);
            bool rsFailed = RequestedRobloxScripts && !string.IsNullOrWhiteSpace(RobloxScriptsError);
            bool sbOk = RequestedScriptBlox && string.IsNullOrWhiteSpace(ScriptBloxError);
            bool rsOk = RequestedRobloxScripts && string.IsNullOrWhiteSpace(RobloxScriptsError);
            return (sbFailed || rsFailed) && !sbOk && !rsOk;
        }
    }

    public string ErrorSummary
    {
        get
        {
            var parts = new List<string>();
            if (!string.IsNullOrWhiteSpace(ScriptBloxError)) parts.Add("ScriptBlox: " + ScriptBloxError);
            if (!string.IsNullOrWhiteSpace(RobloxScriptsError)) parts.Add("RobloxScripts: " + RobloxScriptsError);
            string joined = string.Join("  ·  ", parts);
            if (!AllRequestedFailed && Results.Count > 0) return joined + " Showing results from the other source.";
            return joined;
        }
    }
}

public static class ScriptHubService
{
    private sealed record SourceFetch(List<ScriptResult> Items, string? Error);

    private static readonly HttpClient Http = CreateClient();

    public static async Task<ScriptSearchResponse> SearchAsync(
        string query,
        ScriptSourceFilter source,
        ScriptSort sort,
        ScriptTypeFilter type,
        CancellationToken ct = default,
        int limit = 24)
    {
        string q = (query ?? "").Trim();
        var response = new ScriptSearchResponse
        {
            Query = q,
            RequestedScriptBlox = source is ScriptSourceFilter.All or ScriptSourceFilter.ScriptBlox,
            RequestedRobloxScripts = source is ScriptSourceFilter.All or ScriptSourceFilter.RobloxScripts
        };
        if (q.Length == 0) return response;

        Task<SourceFetch> sbTask = response.RequestedScriptBlox
            ? FetchScriptBloxAsync(q, sort, type, limit, ct)
            : Task.FromResult(new SourceFetch(new List<ScriptResult>(), null));
        Task<SourceFetch> rsTask = response.RequestedRobloxScripts
            ? FetchRobloxScriptsAsync(q, sort, limit, ct)
            : Task.FromResult(new SourceFetch(new List<ScriptResult>(), null));

        await Task.WhenAll(sbTask, rsTask).ConfigureAwait(false);
        var sb = sbTask.Result;
        var rs = rsTask.Result;

        response.ScriptBloxError = sb.Error;
        response.RobloxScriptsError = rs.Error;
        response.ScriptBloxCount = sb.Items.Count;
        response.RobloxScriptsCount = rs.Items.Count;

        var all = new List<ScriptResult>(sb.Items.Count + rs.Items.Count);
        all.AddRange(sb.Items);
        all.AddRange(rs.Items);
        response.Results = RankAndFilter(q, all, sort, type);
        return response;
    }

    private static async Task<SourceFetch> FetchScriptBloxAsync(
        string query, ScriptSort sort, ScriptTypeFilter type, int limit, CancellationToken ct)
    {
        try
        {
            string url = $"https://scriptblox.com/api/script/search?q={Uri.EscapeDataString(query)}&page=1&max={Math.Clamp(limit, 1, 50)}";
            if (sort == ScriptSort.MostViewed) url += "&sortBy=views";
            else if (sort == ScriptSort.Newest) url += "&sortBy=createdAt";
            if (type == ScriptTypeFilter.Paid) url += "&mode=paid";
            else if (type == ScriptTypeFilter.Free) url += "&mode=free";

            using var response = await Http.GetAsync(url, HttpCompletionOption.ResponseHeadersRead, ct).ConfigureAwait(false);
            if (!response.IsSuccessStatusCode)
                return new SourceFetch(new List<ScriptResult>(), HttpStatusMessage("ScriptBlox", response.StatusCode));

            string body = await response.Content.ReadAsStringAsync(ct).ConfigureAwait(false);
            return new SourceFetch(ParseScriptBlox(body), null);
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested)
        {
            throw;
        }
        catch (Exception ex)
        {
            return new SourceFetch(new List<ScriptResult>(), FailureMessage("ScriptBlox", ex));
        }
    }

    private static async Task<SourceFetch> FetchRobloxScriptsAsync(
        string query, ScriptSort sort, int limit, CancellationToken ct)
    {
        try
        {
            string url = $"https://robloxscripts.com/api/v1/scripts?q={Uri.EscapeDataString(query)}&limit={Math.Clamp(limit, 1, 50)}&page=1";
            if (sort == ScriptSort.MostViewed) url += "&sort=most-viewed";
            else if (sort == ScriptSort.Newest) url += "&sort=newest";

            using var response = await Http.GetAsync(url, HttpCompletionOption.ResponseHeadersRead, ct).ConfigureAwait(false);
            if (!response.IsSuccessStatusCode)
                return new SourceFetch(new List<ScriptResult>(), HttpStatusMessage("RobloxScripts", response.StatusCode));

            string body = await response.Content.ReadAsStringAsync(ct).ConfigureAwait(false);
            return new SourceFetch(ParseRobloxScripts(body), null);
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested)
        {
            throw;
        }
        catch (Exception ex)
        {
            return new SourceFetch(new List<ScriptResult>(), FailureMessage("RobloxScripts", ex));
        }
    }

    public static List<ScriptResult> ParseScriptBlox(string json)
    {
        var items = new List<ScriptResult>();
        using var doc = JsonDocument.Parse(json);
        if (!TryGetProperty(doc.RootElement, "result", out var result)) return items;
        if (!TryGetProperty(result, "scripts", out var scripts) || scripts.ValueKind != JsonValueKind.Array) return items;

        foreach (var el in scripts.EnumerateArray())
        {
            if (el.ValueKind != JsonValueKind.Object) continue;
            string slug = Str(el, "slug");
            string title = Str(el, "title");
            if (title.Length == 0) title = slug.Length > 0 ? slug : "Untitled script";

            string scriptTypeRaw = Str(el, "scriptType").ToLowerInvariant();
            bool key = Bool(el, "key");
            bool keyless = Bool(el, "keyless");
            string type = scriptTypeRaw == "paid" ? "Paid" : (key && !keyless ? "Key" : (key ? "Key" : "Free"));
            bool patched = Bool(el, "isPatched");

            string game = "";
            if (TryGetProperty(el, "game", out var gameEl) && gameEl.ValueKind == JsonValueKind.Object)
                game = Str(gameEl, "name");

            var credits = new List<string>();
            if (TryGetProperty(el, "credits", out var creditsEl) && creditsEl.ValueKind == JsonValueKind.Array)
            {
                foreach (var c in creditsEl.EnumerateArray())
                    if (c.ValueKind == JsonValueKind.String && !string.IsNullOrWhiteSpace(c.GetString()))
                        credits.Add(c.GetString()!.Trim());
            }

            string image = Str(el, "image");
            items.Add(new ScriptResult
            {
                Source = "ScriptBlox",
                SourceKey = "scriptblox",
                Title = title.Trim(),
                Slug = slug,
                PageUrl = slug.Length > 0 ? "https://scriptblox.com/script/" + Uri.EscapeDataString(slug) : "",
                RawUrl = slug.Length > 0 ? "https://scriptblox.com/raw/" + Uri.EscapeDataString(slug) : "",
                InlineScript = Str(el, "script"),
                ThumbnailUrl = ResolveImageUrl("https://scriptblox.com", image),
                Game = game.Trim(),
                Author = string.Join(", ", credits.Take(2)),
                Description = "",
                ScriptType = type,
                StatusLabel = patched ? "Patched" : "Working",
                Views = Long(el, "views"),
                Likes = Long(el, "likeCount"),
                IsPatched = patched,
                IsUniversal = Bool(el, "isUniversal"),
                CreatedAt = ParseDate(Str(el, "createdAt"))
            });
        }
        return items;
    }

    public static List<ScriptResult> ParseRobloxScripts(string json)
    {
        var items = new List<ScriptResult>();
        using var doc = JsonDocument.Parse(json);
        if (!TryGetProperty(doc.RootElement, "data", out var data) || data.ValueKind != JsonValueKind.Array) return items;

        foreach (var el in data.EnumerateArray())
        {
            if (el.ValueKind != JsonValueKind.Object) continue;
            string slug = Str(el, "slug");
            string title = Str(el, "title");
            if (title.Length == 0) title = slug.Length > 0 ? slug : "Untitled script";

            string access = Str(el, "accessType").ToLowerInvariant();
            bool key = Bool(el, "key");
            double price = Double(el, "price");
            string type = access == "paid" || price > 0 ? "Paid" : (key || access == "key" ? "Key" : "Free");

            bool broken = Bool(el, "broken");
            bool patched = Bool(el, "patched") || Bool(el, "semiPatched");
            bool detected = Bool(el, "reportedDetected");
            string statusRaw = Str(el, "status").ToLowerInvariant();
            if (broken || statusRaw == "broken") { broken = true; }
            else if (patched || statusRaw == "patched" || statusRaw == "semi-patched") { patched = true; }
            string statusLabel = broken ? "Broken"
                : patched ? "Patched"
                : detected ? "Reported"
                : statusRaw.Length == 0 ? "Working"
                : char.ToUpperInvariant(statusRaw[0]) + statusRaw[1..];

            string game = "";
            if (TryGetProperty(el, "game", out var gameEl) && gameEl.ValueKind == JsonValueKind.Object)
                game = Str(gameEl, "name");
            if (game.Length == 0 && TryGetProperty(el, "games", out var gamesEl) && gamesEl.ValueKind == JsonValueKind.Array)
            {
                var names = new List<string>();
                foreach (var g in gamesEl.EnumerateArray())
                    if (g.ValueKind == JsonValueKind.String && !string.IsNullOrWhiteSpace(g.GetString()))
                        names.Add(g.GetString()!.Trim());
                if (names.Count > 0) game = names.Count == 1 ? names[0] : $"{names[0]} +{names.Count - 1}";
            }
            if (game.Length == 0 && Bool(el, "isUniversal")) game = "Universal";

            string author = "";
            if (TryGetProperty(el, "author", out var authorEl) && authorEl.ValueKind == JsonValueKind.Object)
                author = Str(authorEl, "username");

            string rawUrl = Str(el, "rawScriptUrl");
            if (rawUrl.Length == 0 && slug.Length > 0) rawUrl = "https://robloxscripts.com/raw/" + Uri.EscapeDataString(slug);
            string pageUrl = Str(el, "scriptPageUrl");
            if (pageUrl.Length == 0 && slug.Length > 0) pageUrl = "https://robloxscripts.com/script/" + Uri.EscapeDataString(slug);

            items.Add(new ScriptResult
            {
                Source = "RobloxScripts",
                SourceKey = "robloxscripts",
                Title = title.Trim(),
                Slug = slug,
                PageUrl = pageUrl,
                RawUrl = rawUrl,
                InlineScript = Str(el, "script"),
                ThumbnailUrl = ResolveImageUrl("https://robloxscripts.com", Str(el, "image")),
                Game = game.Trim(),
                Author = author.Trim(),
                Description = Collapse(Str(el, "description")),
                ScriptType = type,
                StatusLabel = statusLabel,
                Views = Long(el, "views"),
                Likes = Long(el, "likes"),
                IsPatched = patched,
                IsBroken = broken,
                IsUniversal = Bool(el, "isUniversal"),
                CreatedAt = ParseDate(Str(el, "createdAt"))
            });
        }
        return items;
    }

    // Pure ranking + filtering so callers (and tests) can rely on deterministic ordering:
    // exact title matches first, then the chosen sort order.
    public static List<ScriptResult> RankAndFilter(
        string query, IEnumerable<ScriptResult> items, ScriptSort sort, ScriptTypeFilter type)
    {
        string normQuery = NormalizeForMatch(query);
        var filtered = new List<ScriptResult>();
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

        foreach (var item in items)
        {
            if (item == null) continue;
            if (type == ScriptTypeFilter.Free && item.ScriptType != "Free") continue;
            if (type == ScriptTypeFilter.Key && item.ScriptType != "Key") continue;
            if (type == ScriptTypeFilter.Paid && item.ScriptType != "Paid") continue;

            string key = (item.SourceKey ?? "") + "|" + (item.Slug ?? item.Title ?? "");
            if (!seen.Add(key)) continue;

            string normTitle = NormalizeForMatch(item.Title);
            int score = 0;
            if (normQuery.Length > 0 && normTitle.Length > 0)
            {
                if (normTitle == normQuery) score = 3;
                else if (normTitle.StartsWith(normQuery, StringComparison.Ordinal)) score = 2;
                else if (normTitle.Contains(normQuery, StringComparison.Ordinal)) score = 1;
            }
            item.MatchScore = score;
            item.IsExactMatch = score == 3;
            filtered.Add(item);
        }

        var byScore = filtered.OrderByDescending(i => i.MatchScore);
        var ordered = sort switch
        {
            ScriptSort.Newest => byScore
                .ThenByDescending(i => i.CreatedAt ?? DateTime.MinValue)
                .ThenByDescending(i => i.Views),
            ScriptSort.MostViewed => byScore
                .ThenByDescending(i => i.Views)
                .ThenBy(i => i.Title, StringComparer.OrdinalIgnoreCase),
            _ => byScore
                .ThenByDescending(i => i.Views)
                .ThenBy(i => i.Title, StringComparer.OrdinalIgnoreCase)
        };
        return ordered.ToList();
    }

    public static async Task<string> GetRawScriptAsync(ScriptResult item, CancellationToken ct = default)
    {
        if (item == null) throw new ArgumentNullException(nameof(item));
        if (string.IsNullOrWhiteSpace(item.RawUrl))
            return FallbackInline(item);

        try
        {
            using var request = new HttpRequestMessage(HttpMethod.Get, item.RawUrl);
            using var response = await Http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, ct).ConfigureAwait(false);
            if (!response.IsSuccessStatusCode)
                throw new InvalidOperationException(HttpStatusMessage(item.Source, response.StatusCode));

            string body = await response.Content.ReadAsStringAsync(ct).ConfigureAwait(false);
            body = body.Replace("\r\n", "\n").Replace('\r', '\n').TrimEnd();
            string start = body.TrimStart();
            if (start.StartsWith("<!DOCTYPE", StringComparison.OrdinalIgnoreCase)
                || start.StartsWith("<html", StringComparison.OrdinalIgnoreCase)
                || start.StartsWith("{\"", StringComparison.Ordinal))
            {
                string fallback = FallbackInline(item);
                if (fallback.Length > 0) return fallback;
                throw new InvalidOperationException("The source returned a web page instead of script code.");
            }
            if (start.Length == 0)
            {
                string fallback = FallbackInline(item);
                if (fallback.Length > 0) return fallback;
                throw new InvalidOperationException("The source returned an empty script.");
            }
            return body + "\n";
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested)
        {
            throw;
        }
        catch (InvalidOperationException)
        {
            throw;
        }
        catch (Exception ex)
        {
            string fallback = FallbackInline(item);
            if (fallback.Length > 0) return fallback;
            throw new InvalidOperationException(FailureMessage(item.Source, ex), ex);
        }
    }

    public static async Task<BitmapSource?> LoadThumbnailAsync(string url, CancellationToken ct = default)
    {
        if (string.IsNullOrWhiteSpace(url)) return null;
        try
        {
            using var response = await Http.GetAsync(url, HttpCompletionOption.ResponseHeadersRead, ct).ConfigureAwait(false);
            if (!response.IsSuccessStatusCode) return null;
            byte[] bytes = await response.Content.ReadAsByteArrayAsync(ct).ConfigureAwait(false);
            if (bytes.Length == 0 || bytes.Length > 6_000_000) return null;
            using var stream = new MemoryStream(bytes);
            var bitmap = new BitmapImage();
            bitmap.BeginInit();
            bitmap.CacheOption = BitmapCacheOption.OnLoad;
            bitmap.CreateOptions = BitmapCreateOptions.IgnoreColorProfile;
            bitmap.DecodePixelWidth = 240;
            bitmap.StreamSource = stream;
            bitmap.EndInit();
            bitmap.Freeze();
            return bitmap;
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested)
        {
            throw;
        }
        catch
        {
            return null;
        }
    }

    public static string HttpStatusMessage(string source, HttpStatusCode code) => (int)code switch
    {
        429 => $"Rate limited by {source}. Wait a moment and try again.",
        404 => $"{source} has no data for this search.",
        500 or 502 or 503 or 504 => $"{source} is temporarily unavailable (HTTP {(int)code}).",
        _ => $"{source} returned HTTP {(int)code}."
    };

    public static string FailureMessage(string source, Exception ex)
    {
        if (ex is HttpRequestException http)
        {
            if (http.StatusCode.HasValue) return HttpStatusMessage(source, http.StatusCode.Value);
            return $"Could not reach {source}. Check your connection and try again.";
        }
        if (ex is TaskCanceledException || ex is TimeoutException)
            return $"Request to {source} timed out. Try again.";
        if (ex is JsonException)
            return $"{source} returned an unexpected response.";
        return $"Search on {source} failed: {ex.Message}";
    }

    public static string FormatCount(long value)
    {
        if (value < 0) value = 0;
        if (value >= 1_000_000_000) return (value / 1_000_000_000.0).ToString("0.#", CultureInfo.InvariantCulture) + "B";
        if (value >= 1_000_000) return (value / 1_000_000.0).ToString("0.#", CultureInfo.InvariantCulture) + "M";
        if (value >= 1_000) return (value / 1_000.0).ToString("0.#", CultureInfo.InvariantCulture) + "K";
        return value.ToString(CultureInfo.InvariantCulture);
    }

    public static string NormalizeForMatch(string? text)
    {
        if (string.IsNullOrWhiteSpace(text)) return "";
        string lower = text.Trim().ToLowerInvariant();
        return Regex.Replace(lower, @"\s+", " ");
    }

    private static string FallbackInline(ScriptResult item)
    {
        if (string.IsNullOrWhiteSpace(item.InlineScript)) return "";
        return item.InlineScript.Replace("\r\n", "\n").Replace('\r', '\n').TrimEnd() + "\n";
    }

    private static string ResolveImageUrl(string baseUrl, string image)
    {
        string img = (image ?? "").Trim();
        if (img.Length == 0) return "";
        if (img.StartsWith("https://", StringComparison.OrdinalIgnoreCase) || img.StartsWith("http://", StringComparison.OrdinalIgnoreCase))
            return img;
        if (img.StartsWith("//", StringComparison.Ordinal)) return "https:" + img;
        if (img.StartsWith("/", StringComparison.Ordinal)) return baseUrl + img;
        return "";
    }

    private static string Collapse(string text)
    {
        if (string.IsNullOrWhiteSpace(text)) return "";
        return Regex.Replace(text.Trim(), @"\s+", " ");
    }

    private static HttpClient CreateClient()
    {
        var handler = new SocketsHttpHandler
        {
            AutomaticDecompression = DecompressionMethods.All,
            ConnectTimeout = TimeSpan.FromSeconds(10),
            PooledConnectionLifetime = TimeSpan.FromMinutes(5)
        };
        var client = new HttpClient(handler) { Timeout = TimeSpan.FromSeconds(20) };
        client.DefaultRequestHeaders.UserAgent.ParseAdd(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36");
        return client;
    }

    private static bool TryGetProperty(JsonElement obj, string name, out JsonElement value)
    {
        value = default;
        return obj.ValueKind == JsonValueKind.Object && obj.TryGetProperty(name, out value);
    }

    private static string Str(JsonElement obj, string name)
    {
        if (!TryGetProperty(obj, name, out var el)) return "";
        return el.ValueKind switch
        {
            JsonValueKind.String => el.GetString() ?? "",
            JsonValueKind.Number => el.GetRawText(),
            _ => ""
        };
    }

    private static bool Bool(JsonElement obj, string name)
    {
        if (!TryGetProperty(obj, name, out var el)) return false;
        return el.ValueKind == JsonValueKind.True;
    }

    private static long Long(JsonElement obj, string name)
    {
        if (!TryGetProperty(obj, name, out var el)) return 0;
        if (el.ValueKind == JsonValueKind.Number && el.TryGetInt64(out var l)) return l;
        if (el.ValueKind == JsonValueKind.String && long.TryParse(el.GetString(), NumberStyles.Integer, CultureInfo.InvariantCulture, out var s)) return s;
        return 0;
    }

    private static double Double(JsonElement obj, string name)
    {
        if (!TryGetProperty(obj, name, out var el)) return 0;
        if (el.ValueKind == JsonValueKind.Number && el.TryGetDouble(out var d)) return d;
        if (el.ValueKind == JsonValueKind.String && double.TryParse(el.GetString(), NumberStyles.Float, CultureInfo.InvariantCulture, out var s)) return s;
        return 0;
    }

    private static DateTime? ParseDate(string raw)
    {
        if (DateTime.TryParse(raw, CultureInfo.InvariantCulture, DateTimeStyles.AdjustToUniversal | DateTimeStyles.AssumeUniversal, out var dt))
            return dt;
        return null;
    }
}
