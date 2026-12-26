using System.Globalization;
using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace HaumeaSetup;

/// <summary>
/// Reads the shared theme published by Haumea (%LOCALAPPDATA%\Haumea\theme.json)
/// and paints the installer window with the same palette and backdrop photograph.
/// Falls back to the default dark space palette when no theme file exists.
/// </summary>
internal static class InstallerTheme
{
    public static string Name { get; private set; } = "Default";
    public static bool Light { get; private set; }
    public static string DataDir { get; private set; } = "";
    public static string UiFontName { get; private set; } = "Segoe UI";
    public static string CodeFontName { get; private set; } = "Consolas";

    private static readonly Dictionary<string, string> Palette = new(StringComparer.OrdinalIgnoreCase)
    {
        ["bg0"] = "#0D1015",
        ["bg1"] = "#12161C",
        ["bg2"] = "#171B22",
        ["panel"] = "rgba(22, 26, 33, 0.72)",
        ["panelSolid"] = "#171B22",
        ["panelSoft"] = "rgba(19, 22, 28, 0.72)",
        ["border"] = "rgba(255, 255, 255, 0.12)",
        ["borderSoft"] = "rgba(255, 255, 255, 0.07)",
        ["borderStrong"] = "rgba(255, 255, 255, 0.22)",
        ["text"] = "#E8ECF1",
        ["textSoft"] = "#B3BCC9",
        ["muted"] = "#8B95A4",
        ["accent"] = "#8E9BFF",
        ["accentSoft"] = "rgba(142, 155, 255, 0.28)",
        ["green"] = "#5BD69B",
        ["danger"] = "#F07A93",
        ["amber"] = "#E8BD6B",
        ["violet"] = "#A797FF",
    };

    public static void Initialize(string? dataDir)
    {
        string? jsonPath = null;
        if (!string.IsNullOrWhiteSpace(dataDir))
        {
            string candidate = Path.Combine(dataDir, "theme.json");
            if (File.Exists(candidate)) jsonPath = candidate;
        }
        if (jsonPath == null)
        {
            string local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            string candidate = Path.Combine(local, "Haumea", "theme.json");
            if (File.Exists(candidate)) jsonPath = candidate;
        }
        if (jsonPath == null) return;
        DataDir = Path.GetDirectoryName(jsonPath) ?? "";

        try
        {
            using var doc = JsonDocument.Parse(File.ReadAllText(jsonPath));
            var root = doc.RootElement;
            if (root.TryGetProperty("name", out var name) && name.ValueKind == JsonValueKind.String)
                Name = name.GetString() ?? Name;
            if (root.TryGetProperty("light", out var light))
                Light = light.ValueKind == JsonValueKind.True;
            if (root.TryGetProperty("fontFamily", out var font) && font.ValueKind == JsonValueKind.String)
                UiFontName = CleanFont(font.GetString(), "Segoe UI");
            if (root.TryGetProperty("codeFontFamily", out var codeFont) && codeFont.ValueKind == JsonValueKind.String)
                CodeFontName = CleanFont(codeFont.GetString(), "Consolas");
            if (root.TryGetProperty("palette", out var pal) && pal.ValueKind == JsonValueKind.Object)
            {
                foreach (var prop in pal.EnumerateObject())
                {
                    if (prop.Value.ValueKind == JsonValueKind.String)
                        Palette[prop.Name] = prop.Value.GetString() ?? Palette.GetValueOrDefault(prop.Name, "");
                }
            }
        }
        catch
        {
            // A broken theme.json never blocks the installer; defaults stay.
        }
    }

    public static void Apply(Application? app)
    {
        if (app == null) return;
        var res = app.Resources;
        res["TextPrimary"] = Make("#FF" + Hex("text"));
        res["TextSecondary"] = Make("#FF" + Hex("textSoft"));
        res["TextMuted"] = Make("#FF" + Hex("muted"));
        res["AccentCyan"] = Make("#FF" + Hex("accent"));
        res["CardBg"] = Parse(Get("panel"));
        res["CardBorder"] = Parse(Get("border"));
        res["CardBorderStrong"] = Parse(Get("borderStrong"));
        res["ControlBg"] = Make("#FF" + Hex("panelSolid"));
        res["ControlHover"] = Parse(Get("panelSoft"));
        res["InputBg"] = Parse(WithAlpha(Get("bg0"), 0.74));
        res["ErrorBoxBg"] = Parse(WithAlpha(Get("danger"), 0.14));
        res["ErrorBoxBorder"] = Parse(WithAlpha(Get("danger"), 0.38));
        res["ErrorText"] = Make("#FF" + (Light ? Hex("danger") : Lighten(Hex("danger"), 0.25)));

        string primary = Light ? "#FF1B1F24" : "#FFFFFFFF";
        string primaryHover = Light ? "#FF2A303A" : "#FFF1F2F5";
        string primaryPressed = Light ? "#FF343B47" : "#FFE3E6EB";
        res["PrimaryBrush"] = Make(primary);
        res["PrimaryHoverBrush"] = Make(primaryHover);
        res["PrimaryPressedBrush"] = Make(primaryPressed);
        res["PrimaryForeground"] = Make(Light ? "#FFFFFFFF" : "#FF14161B");

        var progress = new LinearGradientBrush(ParseColor(Get("accent")), ParseColor(Get("violet")), 0);
        progress.Freeze();
        res["ProgressBrush"] = progress;

        var title = Parse(WithAlpha(Get("bg1"), 0.82));
        res["TitleBarBg"] = title;
        var bg = new LinearGradientBrush(ParseColor(Get("bg1")), ParseColor(Get("bg0")), 90);
        bg.Freeze();
        res["WindowBg"] = bg;

        res["WindowVeilBrush"] = Parse(WithAlpha(Get("bg0"), Light ? 0.64 : 0.52));
        res["WindowBackdropBrush"] = LoadBackdrop();

        res["UiFont"] = new FontFamily($"{UiFontName}, Segoe UI, Arial");
        res["MonoFont"] = new FontFamily($"{CodeFontName}, Consolas, Courier New");

        // Step badges/titles
        res["StepPendingBg"] = Make("#FF" + Hex("panelSolid"));
        res["StepPendingFg"] = Make("#FF" + Hex("muted"));
        res["StepRunningBg"] = Parse(WithAlpha(Get("accent"), 0.26));
        res["StepRunningFg"] = Make("#FF" + Hex("accent"));
        res["StepDoneBg"] = Parse(WithAlpha(Get("green"), 0.2));
        res["StepDoneFg"] = Make("#FF" + Hex("green"));
        res["StepWarningBg"] = Parse(WithAlpha(Get("amber"), 0.2));
        res["StepWarningFg"] = Make("#FF" + Hex("amber"));
        res["StepFailedBg"] = Parse(WithAlpha(Get("danger"), 0.2));
        res["StepFailedFg"] = Make("#FF" + Hex("danger"));
        res["StepTitleDefault"] = Make("#FF" + Hex("textSoft"));
        res["StepTitleActive"] = Make("#FF" + Hex("text"));
    }

    public static Brush Brush(string key) =>
        Application.Current?.TryFindResource(key) as Brush ?? Brushes.Gray;

    private static string CleanFont(string? value, string fallback)
    {
        var cleaned = new string((value ?? "").Where(c => char.IsLetterOrDigit(c) || c == ' ' || c == '-').ToArray()).Trim();
        return cleaned.Length > 0 ? cleaned[..Math.Min(cleaned.Length, 48)] : fallback;
    }

    private static string Get(string key) => Palette.TryGetValue(key, out var v) ? v : "#FF8B95A4";

    private static string Hex(string key)
    {
        var c = ParseColor(Get(key));
        return $"{c.R:X2}{c.G:X2}{c.B:X2}";
    }

    private static string Lighten(string hex, double amount)
    {
        var c = ParseColor(hex);
        byte r = (byte)Math.Min(255, c.R + (255 - c.R) * amount);
        byte g = (byte)Math.Min(255, c.G + (255 - c.G) * amount);
        byte b = (byte)Math.Min(255, c.B + (255 - c.B) * amount);
        return $"{r:X2}{g:X2}{b:X2}";
    }

    private static string WithAlpha(string value, double alpha)
    {
        var c = ParseColor(value);
        byte a = (byte)Math.Round(Math.Clamp(alpha, 0, 1) * 255);
        return $"#{a:X2}{c.R:X2}{c.G:X2}{c.B:X2}";
    }

    private static Brush Make(string hex) => Parse(hex);

    private static Brush Parse(string value)
    {
        var b = new SolidColorBrush(ParseColor(value));
        b.Freeze();
        return b;
    }

    private static Color ParseColor(string value)
    {
        value = (value ?? "").Trim();
        try
        {
            if (value.StartsWith("#"))
            {
                string hex = value[1..];
                if (hex.Length == 6) return Color.FromRgb(Convert.ToByte(hex[..2], 16), Convert.ToByte(hex.Substring(2, 2), 16), Convert.ToByte(hex.Substring(4, 2), 16));
                if (hex.Length == 8) return Color.FromArgb(Convert.ToByte(hex[..2], 16), Convert.ToByte(hex.Substring(2, 2), 16), Convert.ToByte(hex.Substring(4, 2), 16), Convert.ToByte(hex.Substring(6, 2), 16));
            }
            if (value.StartsWith("rgba", StringComparison.OrdinalIgnoreCase))
            {
                string inner = value[(value.IndexOf('(') + 1)..value.LastIndexOf(')')];
                var parts = inner.Split(',');
                if (parts.Length >= 3)
                {
                    byte r = (byte)int.Parse(parts[0].Trim(), CultureInfo.InvariantCulture);
                    byte g = (byte)int.Parse(parts[1].Trim(), CultureInfo.InvariantCulture);
                    byte b = (byte)int.Parse(parts[2].Trim(), CultureInfo.InvariantCulture);
                    byte a = parts.Length > 3
                        ? (byte)Math.Round(Math.Clamp(double.Parse(parts[3].Trim(), CultureInfo.InvariantCulture), 0, 1) * 255)
                        : (byte)255;
                    return Color.FromArgb(a, r, g, b);
                }
            }
        }
        catch
        {
            // fall through to neutral grey
        }
        return Color.FromRgb(0x8B, 0x95, 0xA4);
    }

    private static Brush LoadBackdrop()
    {
        try
        {
            if (string.IsNullOrEmpty(DataDir)) return Brushes.Transparent;
            string themeFile = Path.Combine(DataDir, "theme.json");
            string? slide = null;
            using (var doc = JsonDocument.Parse(File.ReadAllText(themeFile)))
            {
                if (doc.RootElement.TryGetProperty("slides", out var slides) && slides.ValueKind == JsonValueKind.Array)
                {
                    foreach (var s in slides.EnumerateArray())
                    {
                        if (s.ValueKind == JsonValueKind.String) { slide = s.GetString(); break; }
                    }
                }
            }
            if (string.IsNullOrEmpty(slide)) return Brushes.Transparent;
            string path = Path.Combine(DataDir, "themes", slide);
            if (!File.Exists(path)) return Brushes.Transparent;
            var bmp = new BitmapImage();
            bmp.BeginInit();
            bmp.UriSource = new Uri(path, UriKind.Absolute);
            bmp.CacheOption = BitmapCacheOption.OnLoad;
            bmp.DecodePixelWidth = 1200;
            bmp.EndInit();
            bmp.Freeze();
            var brush = new ImageBrush(bmp) { Stretch = Stretch.UniformToFill };
            brush.Freeze();
            return brush;
        }
        catch
        {
            return Brushes.Transparent;
        }
    }
}
