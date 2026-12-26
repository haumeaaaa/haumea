using System.Globalization;
using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Media;

namespace Haumea.Services;

public sealed class ThemeDefinition
{
    public required string Id { get; init; }
    public required string Name { get; init; }
    public bool Light { get; init; }
    public required string Accent { get; init; }
    public required string[] Slides { get; init; }
    /// <summary>Opaque RGB (6 hex digits) of the veil drawn over the backdrop photo.</summary>
    public required string Overlay { get; init; }
}

/// <summary>
/// Shared Haumea/KeyForge/loader theme system. Owns the six photo themes,
/// applies palette brushes to the WPF application and publishes theme.json
/// (plus the current backdrop photos) to %LOCALAPPDATA%\Haumea so the loader,
/// installer and KeyForge follow the same look.
/// </summary>
public static class ThemeService
{
    public static IReadOnlyList<ThemeDefinition> Themes { get; } = new[]
    {
        new ThemeDefinition { Id = "default", Name = "Default", Light = false, Accent = "#8E9BFF", Slides = new[] { "default-1.jpg", "default-2.jpg" }, Overlay = "#080B12" },
        new ThemeDefinition { Id = "starry", Name = "Starry Night", Light = false, Accent = "#9DB7FF", Slides = new[] { "starry-1.jpg", "starry-2.jpg" }, Overlay = "#080B14" },
        new ThemeDefinition { Id = "matterhorn", Name = "Matterhorn", Light = false, Accent = "#A9BFE8", Slides = new[] { "matterhorn-1.jpg", "matterhorn-2.jpg" }, Overlay = "#0A0E16" },
        new ThemeDefinition { Id = "snowalps", Name = "Snow Alps", Light = false, Accent = "#8CC8FF", Slides = new[] { "snowalps-1.jpg", "snowalps-2.jpg" }, Overlay = "#0A0E16" },
        new ThemeDefinition { Id = "ocean", Name = "Ocean", Light = false, Accent = "#FFB07A", Slides = new[] { "ocean-1.jpg", "ocean-2.jpg" }, Overlay = "#0A0E16" },
        new ThemeDefinition { Id = "light", Name = "Light", Light = true, Accent = "#5B72F2", Slides = new[] { "light-1.jpg", "light-2.jpg" }, Overlay = "#F3F5F8" },
    };

    public static readonly (string Id, string Label, string Hex)[] AccentSwatches =
    {
        ("white", "White", ""),
        ("pink", "Pink", "#F28BB1"),
        ("green", "Green", "#5BD69F"),
        ("yellow", "Yellow", "#F2C94C"),
        ("blue", "Blue", "#6FAEFF"),
        ("purple", "Purple", "#A797FF"),
    };

    public static ThemeDefinition Current { get; private set; } = Themes[0];
    public static bool SettingsMode { get; private set; }
    public static double Dim { get; private set; } = 50;
    public static bool Frosted { get; private set; } = true;
    public static bool Animations { get; private set; } = true;
    public static bool Watermark { get; private set; }
    public static double EditorFontSize { get; private set; } = 12;
    public static bool WrapLongLines { get; private set; }
    public static double UiScale { get; private set; } = 100;
    public static string EffectiveAccent { get; private set; } = Themes[0].Accent;
    public static string UiFontFamily { get; private set; } = "Segoe UI";
    public static string CodeFontFamily { get; private set; } = "Consolas";

    /// <summary>Opacity (0..1) of the veil drawn over the backdrop photo. Driven by the Dim option.</summary>
    public static double BackdropDimOpacity =>
        Current.Light ? 0.42 + 0.5 * (Dim / 100.0) : 0.2 + 0.68 * (Dim / 100.0);

    public static event Action? ThemeChanged;

    public static ThemeDefinition? Find(string? id) =>
        Themes.FirstOrDefault(t => string.Equals(t.Id, id, StringComparison.OrdinalIgnoreCase));

    public static string SwatchHex(string? swatch)
    {
        var s = AccentSwatches.FirstOrDefault(x => string.Equals(x.Id, swatch, StringComparison.OrdinalIgnoreCase));
        return string.IsNullOrEmpty(s.Id) ? "" : s.Hex;
    }

    public static void Apply(HaumeaSettings settings, bool settingsMode, bool writeShared)
    {
        Current = Find(settings.Theme) ?? Themes[0];
        SettingsMode = settingsMode;
        Dim = Math.Clamp(double.IsFinite(settings.Dim) ? settings.Dim : 50, 0, 100);
        Frosted = settings.FrostedPanels;
        Animations = settings.Animations;
        Watermark = settings.Watermark;
        EditorFontSize = Math.Clamp(double.IsFinite(settings.EditorFontSize) ? settings.EditorFontSize : 12, 10, 22);
        WrapLongLines = settings.WrapLongLines;
        UiScale = Math.Clamp(double.IsFinite(settings.UiScale) ? settings.UiScale : 100, 80, 125);
        string over = SwatchHex(settings.AccentColour);
        EffectiveAccent = over.Length > 0 ? over : Current.Accent;
        UiFontFamily = string.IsNullOrWhiteSpace(settings.UiFontFamily) ? "Segoe UI" : settings.UiFontFamily.Trim();
        CodeFontFamily = string.IsNullOrWhiteSpace(settings.CodeFontFamily) ? "Consolas" : settings.CodeFontFamily.Trim();

        var palette = BuildPalette(Current, EffectiveAccent, settingsMode, Frosted);
        ApplyResources(palette);
        ApplyFonts();
        ThemeChanged?.Invoke();

        if (writeShared)
            WriteShared(settings);
    }

    private static (int r, int g, int b) ParseRgb(string hex)
    {
        hex = hex.TrimStart('#');
        if (hex.Length == 8) hex = hex[2..];
        int v = int.Parse(hex, NumberStyles.HexNumber, CultureInfo.InvariantCulture);
        return ((v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF);
    }

    private static string WithAlpha(string hex, int alpha) =>
        $"#{alpha:X2}{hex.TrimStart('#')[^6..]}";

    private static string Rgba(string hex, double alpha)
    {
        var (r, g, b) = ParseRgb(hex);
        return string.Create(CultureInfo.InvariantCulture, $"rgba({r}, {g}, {b}, {alpha:0.###})");
    }

    private static Dictionary<string, string> BuildPalette(ThemeDefinition t, string accent, bool settingsMode, bool frosted)
    {
        var p = new Dictionary<string, string>(StringComparer.Ordinal);
        if (t.Light)
        {
            p["WindowBackdropBrush"] = settingsMode ? "#00FFFFFF" : "#FFECEEF2";
            p["TitleBarBrush"] = settingsMode ? "#E6F7F8FA" : "#E6F7F8FA";
            p["RailGlassBrush"] = settingsMode ? "#C0F1F2F4" : "#D9F1F2F4";
            p["StatusBarBrush"] = settingsMode ? "#E6F7F8FA" : "#E6F7F8FA";
            p["SidebarBrush"] = settingsMode ? "#CCF5F6F8" : "#E0F7F8F9";
            p["TabStripBrush"] = "#FFF1F3F6";
            p["PanelBrush"] = "#FFFFFFFF";
            p["PanelBrushSoft"] = "#FFF6F7F9";
            p["PanelBorderBrush"] = "#FFE2E6EC";
            p["PanelBorderSoft"] = "#FFEDF0F4";
            p["ChromeBorderBrush"] = "#FFDCE1E8";
            p["ControlBrush"] = "#FFFFFFFF";
            p["ControlHoverBrush"] = "#FFEEF1F5";
            p["ControlBorderBrush"] = "#FFD9DEE6";
            p["GlassPanelBrush"] = frosted ? "#C4FFFFFF" : "#EBFFFFFF";
            p["GlassPanelHiBrush"] = "#FFFFFFFF";
            p["TabActiveBrush"] = "#FFFFFFFF";
            p["TextPrimary"] = "#FF1B1F24";
            p["TextSecondary"] = "#FF4B5361";
            p["TextMuted"] = "#FF7D8694";
            p["SuccessBrush"] = "#FF2FA36B";
            p["DangerBrush"] = "#FFD9534F";
            p["WarningBrush"] = "#FFC08A20";
            p["HoverBrush"] = "#FFEDF0F4";
            p["PressedBrush"] = "#FFE4E8EE";
            p["InputBrush"] = "#FFFFFFFF";
            p["InputFocusBrush"] = "#FFFBFCFE";
            p["PopupBrush"] = "#FFFFFFFF";
            p["TooltipBrush"] = "#FF232830";
            p["TooltipTextBrush"] = "#FFF4F6F9";
            p["ScrollThumbBrush"] = "#FFC9D0D9";
            p["EditorBgBrush"] = "#FFFFFFFF";
            p["GutterBgBrush"] = "#FFFAFBFC";
            p["GutterBorderBrush"] = "#FFECEFF3";
            p["GutterTextBrush"] = "#FF9AA3B0";
            p["DividerBrush"] = "#FFE7EBF0";
            p["CardBorderBrush"] = "#FFE4E8EE";
            p["RailActiveBrush"] = "#FFE4E8EF";
            p["RailHoverBrush"] = "#FFEBEEF2";
            p["OutputBgBrush"] = "#FFF7F8FA";
            p["WatermarkBrush"] = "#33707A8A";
            p["ToastBrush"] = "#FFFFFFFF";
            p["ToastBorderBrush"] = "#FFD8DEE6";
            p["ToastTextBrush"] = "#FF1B1F24";
            p["GateOverlayBrush"] = "#F2EEF0F3";
            p["ScrimBrush"] = "#7A141A24";
            p["ErrorTextBrush"] = "#FFB4232A";
            p["SuccessTextBrush"] = "#FF1E7E4E";
            p["SatelliteBrush"] = "#FF3B4250";
            // Syntax colours (light)
            p["CodeText"] = "#FF1F2430";
            p["CodeComment"] = "#FF8A93A2";
            p["CodeString"] = "#FF2E8B57";
            p["CodeNumber"] = "#FFB4600E";
            p["CodeKeyword"] = "#FF3F5BD9";
            p["CodeBuiltin"] = "#FF0E7FA8";
            p["CodeLiteral"] = "#FFB13278";
            p["CodeCall"] = "#FF2F6FBE";
            p["CodeProperty"] = "#FF5B6472";
        }
        else
        {
            p["WindowBackdropBrush"] = settingsMode ? "#00000000" : "#B80D1015";
            p["TitleBarBrush"] = settingsMode ? "#B30E1116" : "#E60F1217";
            p["RailGlassBrush"] = settingsMode ? "#A611141A" : "#E60F1217";
            p["StatusBarBrush"] = settingsMode ? "#B30E1116" : "#E60F1217";
            p["SidebarBrush"] = settingsMode ? "#9912161C" : "#D914181E";
            p["TabStripBrush"] = "#FF121519";
            p["PanelBrush"] = "#E6171B22";
            p["PanelBrushSoft"] = "#CC13161C";
            p["PanelBorderBrush"] = "#FF2A3038";
            p["PanelBorderSoft"] = "#FF20252C";
            p["ChromeBorderBrush"] = "#FF242A32";
            p["ControlBrush"] = "#FF1B1F26";
            p["ControlHoverBrush"] = "#FF232830";
            p["ControlBorderBrush"] = "#FF30373F";
            p["GlassPanelBrush"] = frosted ? "#B3161A21" : "#E6161A21";
            p["GlassPanelHiBrush"] = "#FF1A1F27";
            p["TabActiveBrush"] = "#FF1E232B";
            p["TextPrimary"] = "#FFE8ECF1";
            p["TextSecondary"] = "#FFB3BCC9";
            p["TextMuted"] = "#FF8B95A4";
            p["SuccessBrush"] = "#FF5BD69B";
            p["DangerBrush"] = "#FFF07A93";
            p["WarningBrush"] = "#FFE8BD6B";
            p["HoverBrush"] = "#FF222831";
            p["PressedBrush"] = "#FF2A303A";
            p["InputBrush"] = "#FF14181E";
            p["InputFocusBrush"] = "#FF181D24";
            p["PopupBrush"] = "#FF171B21";
            p["TooltipBrush"] = "#FF22272F";
            p["TooltipTextBrush"] = "#FFF1F4F8";
            p["ScrollThumbBrush"] = "#FF3A424D";
            p["EditorBgBrush"] = "#FF111419";
            p["GutterBgBrush"] = "#FF0E1115";
            p["GutterBorderBrush"] = "#FF1C2128";
            p["GutterTextBrush"] = "#FF6A7482";
            p["DividerBrush"] = "#FF232830";
            p["CardBorderBrush"] = "#FF2A3038";
            p["RailActiveBrush"] = "#FF242A34";
            p["RailHoverBrush"] = "#FF1B2027";
            p["OutputBgBrush"] = "#FF0F1217";
            p["WatermarkBrush"] = "#33C8D0DC";
            p["ToastBrush"] = "#F2191D24";
            p["ToastBorderBrush"] = "#FF30373F";
            p["ToastTextBrush"] = "#FFE8ECF1";
            p["GateOverlayBrush"] = "#F20A0D12";
            p["ScrimBrush"] = "#A6050A12";
            p["ErrorTextBrush"] = "#FFFFA5B4";
            p["SuccessTextBrush"] = "#FF7CE0B0";
            p["SatelliteBrush"] = "#FFC7D0DC";
            // Syntax colours (dark)
            p["CodeText"] = "#FFE6EBF3";
            p["CodeComment"] = "#FF6B7688";
            p["CodeString"] = "#FF9AD8B0";
            p["CodeNumber"] = "#FFE8B77A";
            p["CodeKeyword"] = "#FF9FB4FF";
            p["CodeBuiltin"] = "#FF7CC4FF";
            p["CodeLiteral"] = "#FFE89AB6";
            p["CodeCall"] = "#FF8AB6F0";
            p["CodeProperty"] = "#FFAAB6CA";
        }

        // Accent-derived tokens
        p["AccentCyan"] = accent;
        p["AccentViolet"] = t.Light ? "#8B5CF6" : "#A797FF";
        p["AccentBlue"] = t.Light ? "#2F7DF6" : "#6FAEFF";
        p["AccentGold"] = t.Light ? "#B7791F" : "#E7C27D";
        p["AccentPink"] = t.Light ? "#D6457C" : "#F09AB6";
        p["AccentSoftBrush"] = WithAlpha(accent, 0x2B);
        p["AccentBorderBrush"] = WithAlpha(accent, 0x80);
        p["SuccessSoftBrush"] = WithAlpha(p["SuccessBrush"], 0x28);
        p["DangerSoftBrush"] = WithAlpha(p["DangerBrush"], 0x26);
        p["WarningSoftBrush"] = WithAlpha(p["WarningBrush"], 0x28);
        p["SelectionBrush"] = WithAlpha(accent, 0x55);
        p["PrimaryGradientBrush"] = t.Light ? "#FF1B1F24" : "#FFFFFFFF";
        p["PrimaryHoverBrush"] = t.Light ? "#FF2A303A" : "#FFF1F2F5";
        p["PrimaryPressedBrush"] = t.Light ? "#FF343B47" : "#FFE3E6EB";
        p["PrimaryForegroundBrush"] = t.Light ? "#FFFFFFFF" : "#FF14161B";
        p["PrimaryBorderBrush"] = t.Light ? "#FF1B1F24" : "#33FFFFFF";
        p["DangerButtonBrush"] = t.Light ? "#FFFBE9EA" : "#33F07A93";
        p["DangerButtonHoverBrush"] = t.Light ? "#FFF6D5D7" : "#4DF07A93";
        p["DangerButtonBorderBrush"] = t.Light ? "#FFE7B6B9" : "#4DF07A93";
        p["DangerButtonTextBrush"] = t.Light ? "#FFB4232A" : "#FFFFC2CE";
        p["DangerBorderBrush"] = WithAlpha(p["DangerBrush"], 0x55);
        p["WarningBorderBrush"] = WithAlpha(p["WarningBrush"], 0x55);
        p["CloseHoverBrush"] = "#FFE5484D";
        return p;
    }

    private static void ApplyResources(Dictionary<string, string> palette)
    {
        var app = Application.Current;
        if (app == null) return;
        foreach (var kv in palette)
        {
            object value;
            if (TryParseHex(kv.Value, out var color))
            {
                var b = new SolidColorBrush(color);
                b.Freeze();
                value = b;
            }
            else
            {
                value = kv.Value;
            }
            app.Resources[kv.Key] = value;
        }
        app.Resources["EditorFontSize"] = EditorFontSize;
    }

    private static void ApplyFonts()
    {
        var app = Application.Current;
        if (app == null) return;
        app.Resources["UiFont"] = new FontFamily($"{UiFontFamily}, Segoe UI, Arial");
        app.Resources["BodyFont"] = new FontFamily($"{UiFontFamily}, Segoe UI, Arial");
        app.Resources["MonoFontFamily"] = new FontFamily($"{CodeFontFamily}, Consolas, Courier New");
    }

    private static bool TryParseHex(string s, out Color color)
    {
        color = Colors.Transparent;
        if (string.IsNullOrEmpty(s) || s[0] != '#') return false;
        try
        {
            color = (Color)ColorConverter.ConvertFromString(s);
            return true;
        }
        catch
        {
            return false;
        }
    }

    // ---------- shared theme.json (KeyForge / loader / installer) ----------

    private static string SlideOutName(ThemeDefinition t, int index) => $"theme-{t.Id}-{index + 1}.jpg";

    public static string BuildSharedJson(HaumeaSettings settings)
    {
        var t = Find(settings.Theme) ?? Themes[0];
        string accent = SwatchHex(settings.AccentColour) is { Length: > 0 } over ? over : t.Accent;
        bool light = t.Light;
        string accent2 = light ? "#8B5CF6" : "#A797FF";

        var root = new Dictionary<string, object?>
        {
            ["id"] = t.Id,
            ["name"] = t.Name,
            ["light"] = light,
            ["accent"] = accent,
            ["accent2"] = accent2,
            ["slides"] = new[] { SlideOutName(t, 0), SlideOutName(t, 1) },
            ["dim"] = Math.Clamp(settings.Dim, 0, 100) / 100.0,
            ["frosted"] = settings.FrostedPanels,
            ["animations"] = settings.Animations,
            ["fontSize"] = settings.EditorFontSize,
            ["wrapLongLines"] = settings.WrapLongLines,
            ["fontFamily"] = string.IsNullOrWhiteSpace(settings.UiFontFamily) ? "Segoe UI" : settings.UiFontFamily.Trim(),
            ["codeFontFamily"] = string.IsNullOrWhiteSpace(settings.CodeFontFamily) ? "Consolas" : settings.CodeFontFamily.Trim(),
            ["menuKey"] = settings.MenuKey,
            ["watermark"] = settings.Watermark,
            ["watermarkUrl"] = "haumea://watermark",
            ["uiScale"] = settings.UiScale / 100.0,
            ["updatedAt"] = DateTime.UtcNow.ToString("O", CultureInfo.InvariantCulture),
            ["palette"] = new Dictionary<string, string>
            {
                ["bg0"] = light ? "#F2F3F5" : "#0D1015",
                ["bg1"] = light ? "#F7F8FA" : "#12161C",
                ["bg2"] = light ? "#FFFFFF" : "#171B22",
                ["panel"] = light
                    ? Rgba("#FFFFFF", settings.FrostedPanels ? 0.80 : 0.96)
                    : Rgba("#161A21", settings.FrostedPanels ? 0.72 : 0.94),
                ["panelSolid"] = light ? "#FFFFFF" : "#171B22",
                ["panelSoft"] = light ? "rgba(246, 247, 249, 0.86)" : "rgba(19, 22, 28, 0.72)",
                ["border"] = light ? "rgba(27, 31, 36, 0.12)" : "rgba(255, 255, 255, 0.12)",
                ["borderStrong"] = light ? "rgba(27, 31, 36, 0.22)" : "rgba(255, 255, 255, 0.22)",
                ["borderSoft"] = light ? "rgba(27, 31, 36, 0.07)" : "rgba(255, 255, 255, 0.07)",
                ["text"] = light ? "#1B1F24" : "#E8ECF1",
                ["textSoft"] = light ? "#4B5361" : "#B3BCC9",
                ["muted"] = light ? "#7D8694" : "#8B95A4",
                ["faint"] = light ? "#9AA3B0" : "#6A7482",
                ["accent"] = accent,
                ["accentSoft"] = Rgba(accent, 0.28),
                ["green"] = light ? "#2FA36B" : "#5BD69B",
                ["danger"] = light ? "#D9534F" : "#F07A93",
                ["amber"] = light ? "#C08A20" : "#E8BD6B",
                ["violet"] = accent2,
            },
        };
        return JsonSerializer.Serialize(root, new JsonSerializerOptions { WriteIndented = true });
    }

    public static void WriteShared(HaumeaSettings settings)
    {
        try
        {
            var t = Find(settings.Theme) ?? Themes[0];
            Directory.CreateDirectory(HaumeaPaths.ThemeAssetsDir);
            for (int i = 0; i < t.Slides.Length; i++)
            {
                string src = t.Slides[i];
                string dest = Path.Combine(HaumeaPaths.ThemeAssetsDir, SlideOutName(t, i));
                try
                {
                    var uri = new Uri($"pack://application:,,,/Assets/themes/{src}", UriKind.Absolute);
                    using var stream = Application.GetResourceStream(uri)?.Stream;
                    if (stream == null) continue;
                    using var fs = File.Create(dest);
                    stream.CopyTo(fs);
                }
                catch
                {
                    // Missing slide must not stop theme.json from being written.
                }
            }
            File.WriteAllText(HaumeaPaths.ThemeFile, BuildSharedJson(settings));
        }
        catch
        {
            // Shared theme is best-effort; local UI keeps working without it.
        }
    }

    public static string ResolveSlidePackUri(string fileName) =>
        $"pack://application:,,,/Assets/themes/{fileName}";
}
