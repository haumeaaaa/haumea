using System;
using System.Windows;
using System.Windows.Media;

namespace Haumea.Views;

public enum PlanetKind
{
    Hero,
    Sand,
    Ice,
}

/// <summary>
/// Stylized planet rendered once into a retained visual: soft atmosphere glow,
/// shaded sphere, specular highlight and (optionally) a tilted split ring.
/// </summary>
public sealed class PlanetVisual : FrameworkElement
{
    private static readonly Brush HeroGlow = MakeGlow(0x40, 0x7C, 0xC4, 0xFF);
    private static readonly Brush SandGlow = MakeGlow(0xE7, 0xC2, 0x7D, 0x30);
    private static readonly Brush IceGlow = MakeGlow(0x9B, 0x8C, 0xFF, 0x34);

    private static readonly Brush HeroBody = MakeBody(
        (0.00, 0xF4, 0xFA, 0xFF), (0.15, 0xC4, 0xE5, 0xFF), (0.40, 0x6C, 0xAB, 0xF7),
        (0.68, 0x2C, 0x56, 0xB8), (0.90, 0x0F, 0x1F, 0x4D), (1.00, 0x04, 0x08, 0x16));

    private static readonly Brush SandBody = MakeBody(
        (0.00, 0xFF, 0xF6, 0xE2), (0.20, 0xF4, 0xCE, 0x92), (0.50, 0xC4, 0x8B, 0x4E),
        (0.80, 0x5D, 0x35, 0x1E), (1.00, 0x1A, 0x0D, 0x07));

    private static readonly Brush IceBody = MakeBody(
        (0.00, 0xF6, 0xF2, 0xFF), (0.22, 0xCE, 0xC2, 0xFF), (0.52, 0x7F, 0x70, 0xEA),
        (0.80, 0x2D, 0x27, 0x6B), (1.00, 0x08, 0x07, 0x1A));

    private static readonly Brush HeroRing = MakeRing(0xE6, 0xD8, 0xF3, 0xC9, 0xA6, 0xF5, 0x7C, 0xC4, 0xFF);
    private static readonly Brush SandRing = MakeRing(0xFF, 0xEA, 0xCB, 0xF0, 0xC4, 0x86, 0x7A, 0x4A, 0x2A);

    private static readonly Pen HeroRingWide = MakePen(HeroRing, 1.10, 0.30);
    private static readonly Pen HeroRingThin = MakePen(HeroRing, 0.45, 0.55);
    private static readonly Pen SandRingWide = MakePen(SandRing, 1.05, 0.42);
    private static readonly Pen SandRingThin = MakePen(SandRing, 0.45, 0.60);

    private static readonly Brush Highlight = MakeHighlight();
    private static readonly Pen RimPen = MakeFrozenPen(Color.FromArgb(0x28, 0xFF, 0xFF, 0xFF), 1.0);

    private PlanetKind _kind = PlanetKind.Hero;

    public PlanetKind Kind
    {
        get => _kind;
        set
        {
            if (_kind == value) return;
            _kind = value;
            InvalidateVisual();
        }
    }

    public PlanetVisual()
    {
        IsHitTestVisible = false;
        Focusable = false;
        CacheMode = new BitmapCache();
    }

    protected override Size MeasureOverride(Size availableSize)
    {
        double w = double.IsInfinity(availableSize.Width) ? 0 : availableSize.Width;
        double h = double.IsInfinity(availableSize.Height) ? 0 : availableSize.Height;
        return new Size(w, h);
    }

    protected override void OnRender(DrawingContext dc)
    {
        double w = ActualWidth;
        double h = ActualHeight;
        double s = Math.Min(w, h);
        if (s < 4) return;

        var center = new Point(w * 0.5, h * 0.5);
        double bodyR = s * 0.335;
        double ringRx = s * 0.465;
        double ringRy = s * 0.128;
        double ringAngle = _kind == PlanetKind.Sand ? -24 : -19;

        bool hasRing = _kind != PlanetKind.Ice;
        Brush glow = _kind switch
        {
            PlanetKind.Hero => HeroGlow,
            PlanetKind.Sand => SandGlow,
            _ => IceGlow,
        };
        Brush body = _kind switch
        {
            PlanetKind.Hero => HeroBody,
            PlanetKind.Sand => SandBody,
            _ => IceBody,
        };
        Pen ringWide = _kind == PlanetKind.Hero ? HeroRingWide : SandRingWide;
        Pen ringThin = _kind == PlanetKind.Hero ? HeroRingThin : SandRingThin;
        double wideScale = _kind == PlanetKind.Hero ? 0.036 : 0.030;
        var ringWidePen = WithThickness(ringWide, s * wideScale);
        var ringThinPen = WithThickness(ringThin, s * wideScale * 0.36);
        var rimPen = WithThickness(RimPen, s * 0.008);

        // Atmosphere glow.
        dc.DrawEllipse(glow, null, center, s * 0.5, s * 0.5);

        // Back half of the ring, then the planet body over it.
        if (hasRing)
        {
            dc.PushTransform(new RotateTransform(ringAngle, center.X, center.Y));
            DrawRing(dc, center, ringRx, ringRy, ringWidePen, ringThinPen);
            dc.Pop();
        }

        dc.DrawEllipse(body, rimPen, center, bodyR, bodyR);

        // Soft specular highlight on the lit side.
        var hlCenter = new Point(center.X - bodyR * 0.30, center.Y - bodyR * 0.32);
        dc.DrawEllipse(Highlight, null, hlCenter, bodyR * 0.56, bodyR * 0.56);

        // Front half of the ring: redraw clipped to the lower half plane.
        if (hasRing)
        {
            dc.PushTransform(new RotateTransform(ringAngle, center.X, center.Y));
            dc.PushClip(new RectangleGeometry(new Rect(center.X - ringRx - 4, center.Y, ringRx * 2 + 8, ringRy + 8)));
            DrawRing(dc, center, ringRx, ringRy, ringWidePen, ringThinPen);
            dc.Pop();
            dc.Pop();
        }
    }

    private static void DrawRing(DrawingContext dc, Point center, double rx, double ry, Pen wide, Pen thin)
    {
        dc.DrawEllipse(null, wide, center, rx, ry);
        dc.DrawEllipse(null, thin, center, rx * 0.86, ry * 0.86);
    }

    private static Brush MakeGlow(byte r, byte g, byte b, byte a0)
    {
        var brush = new RadialGradientBrush
        {
            Center = new Point(0.5, 0.5),
            GradientOrigin = new Point(0.5, 0.5),
            RadiusX = 0.5,
            RadiusY = 0.5,
        };
        brush.GradientStops.Add(new GradientStop(Color.FromArgb(a0, r, g, b), 0.0));
        brush.GradientStops.Add(new GradientStop(Color.FromArgb((byte)(a0 * 0.45), r, g, b), 0.45));
        brush.GradientStops.Add(new GradientStop(Color.FromArgb(0x00, r, g, b), 1.0));
        brush.Freeze();
        return brush;
    }

    private static Brush MakeBody(params (double Offset, byte R, byte G, byte B)[] stops)
    {
        var brush = new RadialGradientBrush
        {
            Center = new Point(0.42, 0.38),
            GradientOrigin = new Point(0.30, 0.25),
            RadiusX = 0.74,
            RadiusY = 0.74,
        };
        foreach (var s in stops)
            brush.GradientStops.Add(new GradientStop(Color.FromRgb(s.R, s.G, s.B), s.Offset));
        brush.Freeze();
        return brush;
    }

    private static Brush MakeRing(byte r1, byte g1, byte b1, byte r2, byte g2, byte b2, byte r3, byte g3, byte b3)
    {
        var brush = new LinearGradientBrush
        {
            StartPoint = new Point(0, 0.5),
            EndPoint = new Point(1, 0.5),
        };
        brush.GradientStops.Add(new GradientStop(Color.FromArgb(0x88, r1, g1, b1), 0.0));
        brush.GradientStops.Add(new GradientStop(Color.FromArgb(0xD8, r2, g2, b2), 0.48));
        brush.GradientStops.Add(new GradientStop(Color.FromArgb(0x66, r3, g3, b3), 1.0));
        brush.Freeze();
        return brush;
    }

    private static Brush MakeHighlight()
    {
        var brush = new RadialGradientBrush
        {
            Center = new Point(0.5, 0.5),
            GradientOrigin = new Point(0.5, 0.5),
            RadiusX = 0.5,
            RadiusY = 0.5,
        };
        brush.GradientStops.Add(new GradientStop(Color.FromArgb(0x48, 0xFF, 0xFF, 0xFF), 0.0));
        brush.GradientStops.Add(new GradientStop(Color.FromArgb(0x14, 0xFF, 0xFF, 0xFF), 0.55));
        brush.GradientStops.Add(new GradientStop(Color.FromArgb(0x00, 0xFF, 0xFF, 0xFF), 1.0));
        brush.Freeze();
        return brush;
    }

    private static Pen MakePen(Brush brush, double scale, double alpha)
    {
        var clone = brush.Clone();
        clone.Opacity = alpha;
        clone.Freeze();
        var pen = new Pen(clone, scale) { LineJoin = PenLineJoin.Round };
        pen.Freeze();
        return pen;
    }

    private static Pen MakeFrozenPen(Color color, double thickness)
    {
        var brush = new SolidColorBrush(color);
        brush.Freeze();
        var pen = new Pen(brush, thickness);
        pen.Freeze();
        return pen;
    }

    private static Pen WithThickness(Pen source, double thickness)
    {
        var pen = source.Clone();
        pen.Thickness = thickness;
        pen.Freeze();
        return pen;
    }
}
