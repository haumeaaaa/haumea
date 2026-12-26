using System;
using System.Collections.Generic;
using System.Windows;
using System.Windows.Media;
using System.Windows.Threading;

namespace Haumea.Views;

/// <summary>
/// Autonomous procedural scene layered over the theme photograph.
/// Every theme gets its own hand-tuned living scene (drifting nebulae, aurora
/// curtains, alpine mist, wind-driven snowfall, moonlit tide, airy bokeh).
/// Scenes are built once per size/theme into retained DrawingVisuals and per
/// frame only transforms and opacities are mutated, so the render loop stays
/// allocation-free and smooth at 30 fps.
/// </summary>
public sealed class ThemeScene : FrameworkElement
{
    private sealed class Layer
    {
        public readonly DrawingVisual Visual = new();
        public readonly ScaleTransform Scale = new(1, 1);
        public readonly RotateTransform Rotate = new(0);
        public readonly TranslateTransform Move = new(0, 0);
        public double BaseAlpha = 1;
        public double PulseAmp;
        public double PulsePeriod;
        public double PulsePhase;
        public double SwayAmpX;
        public double SwayAmpY;
        public double SwayPeriod;
        public double SwayPhase;
        public bool Wrap;
        public double WrapSpeedX;
        public double WrapSpeedY;
        public double WrapW;
        public double WrapH;
        public double OffsetX;
        public double OffsetY;
        public double BaseAngle;
        public double SpinAmp;
        public double SpinPeriod;
        public double SpinPhase;
        public double BaseScale = 1;
        public double ScaleAmp;
        public double ScalePeriod;
        public double ScalePhase;
    }

    private readonly VisualCollection _visuals;
    private readonly List<Layer> _layers = new();
    private readonly DispatcherTimer _resizeTimer;
    private string _theme = "";
    private string _accent = "";
    private bool _light;
    private Color _accentColor = Color.FromRgb(0x8E, 0x9B, 0xFF);
    private double _w;
    private double _h;
    private double _time;

    public ThemeScene()
    {
        _visuals = new VisualCollection(this);
        IsHitTestVisible = false;
        Focusable = false;
        ClipToBounds = true;

        _resizeTimer = new DispatcherTimer(DispatcherPriority.Background)
        {
            Interval = TimeSpan.FromMilliseconds(120),
        };
        _resizeTimer.Tick += (_, _) =>
        {
            _resizeTimer.Stop();
            Rebuild();
        };
        SizeChanged += (_, _) =>
        {
            bool big = _w <= 0
                || Math.Abs(ActualWidth - _w) > _w * 0.35
                || Math.Abs(ActualHeight - _h) > _h * 0.35;
            if (big)
            {
                _resizeTimer.Stop();
                Rebuild();
            }
            else
            {
                _resizeTimer.Stop();
                _resizeTimer.Start();
            }
        };
    }

    public string ThemeId => _theme;

    public void SetTheme(string id, string accentHex, bool light)
    {
        id = string.IsNullOrWhiteSpace(id) ? "default" : id.Trim().ToLowerInvariant();
        accentHex ??= "";
        if (id == _theme && accentHex == _accent && light == _light && _layers.Count > 0)
            return;
        _theme = id;
        _accent = accentHex;
        _light = light;
        _accentColor = ParseHex(accentHex, Color.FromRgb(0x8E, 0x9B, 0xFF));
        _time = 0;
        Rebuild();
    }

    public void Advance(double dt)
    {
        if (_w < 8 || _h < 8 || dt <= 0) return;
        _time += dt;
        foreach (var layer in _layers)
            ApplyLayerClock(layer, dt);
    }

    public void ResetStatic()
    {
        _time = 0;
        foreach (var layer in _layers)
        {
            layer.OffsetX = 0;
            layer.OffsetY = 0;
            ApplyLayerStatic(layer);
        }
    }

    protected override int VisualChildrenCount => _visuals.Count;

    protected override Visual GetVisualChild(int index) => _visuals[index];

    protected override Size MeasureOverride(Size availableSize)
    {
        double w = double.IsInfinity(availableSize.Width) ? 0 : availableSize.Width;
        double h = double.IsInfinity(availableSize.Height) ? 0 : availableSize.Height;
        return new Size(w, h);
    }

    private void Rebuild()
    {
        _layers.Clear();
        _visuals.Clear();
        _w = ActualWidth;
        _h = ActualHeight;
        if (_w < 8 || _h < 8) return;
        _time = 0;

        switch (_theme)
        {
            case "starry":
                BuildStarry();
                break;
            case "matterhorn":
                BuildMatterhorn();
                break;
            case "snowalps":
                BuildSnowAlps();
                break;
            case "ocean":
                BuildOcean();
                break;
            case "light":
                BuildLight();
                break;
            default:
                BuildDefaultSpace();
                break;
        }

        foreach (var layer in _layers)
            ApplyLayerStatic(layer);
    }

    /// <summary>Autonomous sky base that screens the photograph behind the procedural scene.</summary>
    private void AddSkyWash(Color top, Color mid, Color bottom, double alpha, double midStop = 0.5)
    {
        var layer = AddLayer(alpha);
        using (var dc = layer.Visual.RenderOpen())
        {
            var geo = new RectangleGeometry(new Rect(-4, -4, _w + 8, _h + 8));
            geo.Freeze();
            dc.DrawGeometry(VGrad((0.0, top), (midStop, mid), (1.0, bottom)), null, geo);
        }
    }

    private Layer AddLayer(double alpha, double centerX = double.NaN, double centerY = double.NaN)
    {
        var layer = new Layer { BaseAlpha = alpha };
        double cx = double.IsNaN(centerX) ? _w * 0.5 : centerX;
        double cy = double.IsNaN(centerY) ? _h * 0.5 : centerY;
        layer.Scale.CenterX = cx;
        layer.Scale.CenterY = cy;
        layer.Rotate.CenterX = cx;
        layer.Rotate.CenterY = cy;
        var group = new TransformGroup();
        group.Children.Add(layer.Scale);
        group.Children.Add(layer.Rotate);
        group.Children.Add(layer.Move);
        layer.Visual.Transform = group;
        _layers.Add(layer);
        _visuals.Add(layer.Visual);
        return layer;
    }

    private static void ApplyLayerStatic(Layer l)
    {
        l.Move.X = l.Wrap ? -l.OffsetX : 0;
        l.Move.Y = l.Wrap ? -l.OffsetY : 0;
        l.Visual.Opacity = Clamp01(l.BaseAlpha);
        l.Rotate.Angle = l.BaseAngle;
        l.Scale.ScaleX = l.Scale.ScaleY = l.BaseScale;
    }

    /// <summary>Scene-clock dependent layer update (called from Advance).</summary>
    private void ApplyLayerClock(Layer l, double dt)
    {
        if (l.Wrap)
        {
            if (l.WrapW > 0) l.OffsetX = Mod(l.OffsetX + l.WrapSpeedX * dt, l.WrapW);
            if (l.WrapH > 0) l.OffsetY = Mod(l.OffsetY + l.WrapSpeedY * dt, l.WrapH);
        }
        double tx = l.Wrap ? -l.OffsetX : 0;
        double ty = l.Wrap ? -l.OffsetY : 0;
        if (l.SwayPeriod > 0)
        {
            double a = _time * Math.PI * 2.0 / l.SwayPeriod + l.SwayPhase;
            tx += Math.Sin(a) * l.SwayAmpX;
            ty += Math.Cos(a) * l.SwayAmpY;
        }
        l.Move.X = tx;
        l.Move.Y = ty;

        double alpha = l.BaseAlpha;
        if (l.PulsePeriod > 0)
            alpha += l.PulseAmp * Math.Sin(_time * Math.PI * 2.0 / l.PulsePeriod + l.PulsePhase);
        l.Visual.Opacity = Clamp01(alpha);

        double angle = l.BaseAngle;
        if (l.SpinPeriod > 0)
            angle += l.SpinAmp * Math.Sin(_time * Math.PI * 2.0 / l.SpinPeriod + l.SpinPhase);
        l.Rotate.Angle = angle;

        double scale = l.BaseScale;
        if (l.ScalePeriod > 0)
            scale += l.ScaleAmp * Math.Sin(_time * Math.PI * 2.0 / l.ScalePeriod + l.ScalePhase);
        l.Scale.ScaleX = l.Scale.ScaleY = scale;

        l.Move.X = tx;
        l.Move.Y = ty;
    }

    // ---------- scene builders ----------

    private void BuildDefaultSpace()
    {
        AddSkyWash(Hex("#050814"), Hex("#0B1226"), Hex("#05070F"), 0.60, 0.5);

        Color accent = _accentColor;
        Color violet = Mix(accent, Hex("#A797FF"), 0.55);
        Color cyan = Mix(accent, Hex("#7CC4FF"), 0.55);
        Color blue = Hex("#4C6BFF");
        Color white = Hex("#DCE9FF");

        var main = AddLayer(0.78);
        main.PulseAmp = 0.13;
        main.PulsePeriod = 12.5;
        main.PulsePhase = 0.4;
        main.ScaleAmp = 0.045;
        main.ScalePeriod = 19.0;
        main.ScalePhase = 0.2;
        main.SwayPeriod = 19;
        main.SwayAmpX = _w * 0.036;
        main.SwayAmpY = _h * 0.024;
        using (var dc = main.Visual.RenderOpen())
        {
            DrawGlow(dc, blue, 104, _w * 0.23, _h * 0.36, _w * 0.36, _h * 0.44);
            DrawGlow(dc, violet, 100, _w * 0.68, _h * 0.42, _w * 0.40, _h * 0.46);
            DrawGlow(dc, cyan, 72, _w * 0.47, _h * 0.74, _w * 0.34, _h * 0.30);
            DrawGlow(dc, white, 24, _w * 0.55, _h * 0.28, _w * 0.20, _h * 0.20);
        }

        var cores = AddLayer(0.72);
        cores.PulseAmp = 0.18;
        cores.PulsePeriod = 7.8;
        cores.PulsePhase = 1.2;
        cores.ScaleAmp = 0.055;
        cores.ScalePeriod = 11.5;
        cores.ScalePhase = 1.1;
        cores.SwayPeriod = 14;
        cores.SwayAmpX = _w * 0.024;
        cores.SwayAmpY = _h * 0.018;
        cores.SwayPhase = 1.4;
        using (var dc = cores.Visual.RenderOpen())
        {
            DrawGlow(dc, accent, 96, _w * 0.38, _h * 0.31, _w * 0.17, _h * 0.16);
            DrawGlow(dc, violet, 82, _w * 0.73, _h * 0.63, _w * 0.20, _h * 0.17);
            DrawGlow(dc, cyan, 62, _w * 0.17, _h * 0.69, _w * 0.15, _h * 0.14);
            DrawGlow(dc, accent, 55, _w * 0.58, _h * 0.57, _w * 0.11, _h * 0.10);
        }

        var dust = AddLayer(0.54, _w * 0.5, _h * 0.46);
        dust.BaseAngle = -17;
        dust.SpinPeriod = 34;
        dust.SpinAmp = 4.5;
        dust.SpinPhase = 0.5;
        dust.PulsePeriod = 16;
        dust.PulseAmp = 0.10;
        dust.SwayPeriod = 22;
        dust.SwayAmpX = _w * 0.028;
        using (var dc = dust.Visual.RenderOpen())
        {
            DrawGlow(dc, mixColor(accent, white, 0.35), 54, _w * 0.48, _h * 0.46, _w * 0.55, _h * 0.105);
            DrawGlow(dc, cyan, 40, _w * 0.58, _h * 0.50, _w * 0.46, _h * 0.06);
        }
    }

    private void BuildStarry()
    {
        AddSkyWash(Hex("#03060F"), Hex("#071227"), Hex("#03070F"), 0.58, 0.5);

        Color accent = _accentColor;
        Color teal = Hex("#5FE9C9");
        Color cyan = Mix(Hex("#8ECBFF"), accent, 0.25);
        Color violet = Mix(accent, Hex("#A797FF"), 0.55);

        AddAuroraCurtain(teal, 0.14, 0.23, 0.040, 1.25, 0.4, 0.64, 9.5, 0.0, 30, 2.0);
        AddAuroraCurtain(cyan, 0.20, 0.20, 0.034, 1.55, 2.1, 0.55, 12.4, 1.0, 36, 2.5);
        AddAuroraCurtain(violet, 0.27, 0.19, 0.030, 1.85, 4.0, 0.48, 15.6, 2.0, 42, 2.8);

        var dust = AddLayer(0.74);
        dust.PulseAmp = 0.22;
        dust.PulsePeriod = 5.6;
        dust.PulsePhase = 0.8;
        dust.SwayPeriod = 18;
        dust.SwayAmpX = _w * 0.016;
        dust.SwayAmpY = _h * 0.012;
        var rng = new Random(48271);
        using (var dc = dust.Visual.RenderOpen())
        {
            for (int i = 0; i < 46; i++)
            {
                double x = rng.NextDouble() * _w;
                double y = rng.NextDouble() * _h;
                double r = 0.7 + rng.NextDouble() * 1.5;
                byte a = (byte)(80 + rng.Next(0, 120));
                Color c = i % 4 == 0 ? accent : (i % 4 == 1 ? teal : Color.FromRgb(0xE8, 0xF2, 0xFF));
                DrawGlow(dc, c, a, x, y, r * 3.2, r * 3.2);
                dc.DrawEllipse(new SolidColorBrush(A(c, (byte)Math.Min(255, a + 60))), null, new Point(x, y), r, r);
            }
        }
    }

    private void AddAuroraCurtain(Color color, double baseYNorm, double heightNorm, double ampNorm,
        double freq, double phase, double alpha, double pulsePeriod, double pulsePhase,
        double swayPeriod, double spinAmp, int index = 0)
    {
        var layer = AddLayer(alpha, _w * 0.5, _h * 0.28);
        layer.PulseAmp = 0.15;
        layer.PulsePeriod = pulsePeriod;
        layer.PulsePhase = pulsePhase;
        layer.SwayPeriod = swayPeriod;
        layer.SwayAmpX = _w * 0.034;
        layer.SwayAmpY = _h * 0.008;
        layer.SwayPhase = phase;
        layer.BaseAngle = -5.5 + index * 2.6;
        layer.SpinPeriod = 29 + index * 7;
        layer.SpinAmp = spinAmp;
        layer.SpinPhase = phase;
        double baseY = _h * baseYNorm;
        double height = _h * heightNorm;
        double amp = _h * ampNorm;
        var geo = BuildBandGeometry(_w, baseY, height, amp, freq, phase);
        Color bright = Mix(color, Color.FromRgb(0xE8, 0xFF, 0xF8), 0.45);
        var brush = VGrad(
            (0.00, A(color, 0)),
            (0.24, A(color, 78)),
            (0.52, A(bright, 138)),
            (0.78, A(color, 72)),
            (1.00, A(color, 0)));
        using (var dc = layer.Visual.RenderOpen())
        {
            dc.DrawGeometry(brush, null, geo);
        }
    }

    private void BuildMatterhorn()
    {
        AddSkyWash(Hex("#060C1A"), Hex("#0B182C"), Hex("#0A1424"), 0.92, 0.42);

        Color accent = _accentColor;
        Color teal = Mix(Hex("#6FE6CE"), accent, 0.25);
        Color violet = Mix(Hex("#9D8CFF"), accent, 0.25);
        Color ice = Hex("#BBD4FF");

        AddAuroraCurtain(teal, 0.08, 0.18, 0.034, 1.30, 1.1, 0.50, 13.2, 0.3, 34, 1.6, 0);
        AddAuroraCurtain(violet, 0.15, 0.16, 0.030, 1.60, 3.6, 0.42, 17.0, 1.9, 41, 1.9, 1);

        var alpenglow = AddLayer(0.62);
        alpenglow.PulseAmp = 0.16;
        alpenglow.PulsePeriod = 10.5;
        alpenglow.PulsePhase = 0.4;
        alpenglow.SwayPeriod = 24;
        alpenglow.SwayAmpX = _w * 0.020;
        using (var dc = alpenglow.Visual.RenderOpen())
        {
            DrawGlow(dc, Hex("#FFB27A"), 128, _w * 0.30, _h * 0.49, _w * 0.44, _h * 0.15);
            DrawGlow(dc, Hex("#FF9E8A"), 88, _w * 0.74, _h * 0.51, _w * 0.36, _h * 0.12);
            DrawGlow(dc, Hex("#FFD7A8"), 70, _w * 0.12, _h * 0.46, _w * 0.24, _h * 0.09);
        }

        var star = AddLayer(0.86);
        star.PulseAmp = 0.12;
        star.PulsePeriod = 6.4;
        star.PulsePhase = 0.6;
        using (var dc = star.Visual.RenderOpen())
        {
            DrawGlow(dc, Hex("#DCE9FF"), 190, _w * 0.135, _h * 0.205, 46, 46);
            dc.DrawEllipse(new SolidColorBrush(A(Hex("#F6FAFF"), 245)), null, new Point(_w * 0.135, _h * 0.205), 5.2, 5.2);
            DrawGlow(dc, Hex("#A9C8FF"), 130, _w * 0.055, _h * 0.42, 22, 22);
            dc.DrawEllipse(new SolidColorBrush(A(Hex("#EFF5FF"), 220)), null, new Point(_w * 0.055, _h * 0.42), 2.6, 2.6);
        }

        // Alpine ridges: far, middle, near.
        AddRidge(new[] { 0.0, 0.72, 0.10, 0.64, 0.20, 0.69, 0.30, 0.55, 0.40, 0.63, 0.52, 0.44, 0.58, 0.51, 0.64, 0.38, 0.70, 0.52, 0.78, 0.60, 0.88, 0.57, 1.0, 0.68 },
            Hex("#243652"), Hex("#070B13"), 0.90, A(ice, 88), 38, 2.5);
        AddRidge(new[] { 0.0, 0.82, 0.10, 0.75, 0.22, 0.79, 0.34, 0.68, 0.46, 0.74, 0.56, 0.58, 0.64, 0.66, 0.72, 0.62, 0.82, 0.72, 0.92, 0.76, 1.0, 0.82 },
            Hex("#17263A"), Hex("#05070C"), 0.95, A(ice, 52), 46, 1.8);
        AddRidge(new[] { 0.0, 0.92, 0.12, 0.86, 0.26, 0.90, 0.40, 0.82, 0.54, 0.88, 0.66, 0.82, 0.78, 0.88, 0.90, 0.88, 1.0, 0.92 },
            Hex("#0C1420"), Hex("#020306"), 0.98, A(ice, 32), 54, 1.2);

        AddFogLayer(0.64, 75, new[] { 0.24, 0.64, 0.30 }, new[] { 0.035, 0.045, 0.028 }, 13, 0.20, 0.3);
        AddFogLayer(0.78, 55, new[] { 0.64, 0.76, 0.52 }, new[] { 0.030, 0.036, 0.024 }, 18, 0.16, 1.7);

        AddSnowLayer(72, 0.55, 1.25, 84, 170, 28, 44, 3191, false, Hex("#DCEBFF"));
    }

    private void AddRidge(double[] points, Color top, Color bottom, double alpha, Color rim, double swayPeriod, double swayAmp)
    {
        var layer = AddLayer(alpha);
        layer.SwayPeriod = swayPeriod;
        layer.SwayAmpX = swayAmp;
        layer.SwayPhase = swayPeriod * 0.3;
        var geo = BuildRidgeGeometry(_w, _h, points);
        var fill = VGrad(
            (0.0, top),
            (0.55, Mix(top, bottom, 0.55)),
            (1.0, bottom));
        var pen = new Pen(new SolidColorBrush(rim), 1.15) { LineJoin = PenLineJoin.Round };
        pen.Freeze();
        using (var dc = layer.Visual.RenderOpen())
        {
            dc.DrawGeometry(fill, pen, geo);
        }
    }

    private void BuildSnowAlps()
    {
        AddSkyWash(Hex("#6E88AA"), Hex("#9BB4CF"), Hex("#C4D5E6"), 0.62, 0.5);

        Color accent = _accentColor;
        Color ice = Hex("#E4F0FF");
        Color blue = Mix(Hex("#9ECBFF"), accent, 0.2);

        var wash = AddLayer(0.42);
        wash.PulseAmp = 0.10;
        wash.PulsePeriod = 11;
        wash.SwayPeriod = 28;
        wash.SwayAmpX = _w * 0.025;
        using (var dc = wash.Visual.RenderOpen())
        {
            DrawGlow(dc, blue, 92, _w * 0.28, _h * 0.16, _w * 0.42, _h * 0.38);
            DrawGlow(dc, Hex("#FFFFFF"), 60, _w * 0.72, _h * 0.22, _w * 0.34, _h * 0.30);
            DrawGlow(dc, accent, 32, _w * 0.52, _h * 0.08, _w * 0.28, _h * 0.18);
        }

        AddRidge(new[] { 0.0, 0.80, 0.08, 0.72, 0.18, 0.77, 0.30, 0.63, 0.40, 0.70, 0.50, 0.58, 0.58, 0.66, 0.68, 0.60, 0.78, 0.70, 0.90, 0.74, 1.0, 0.80 },
            Hex("#8199B6"), Hex("#3E536E"), 0.52, A(ice, 95), 48, 1.5);

        AddFogLayer(0.60, 62, new[] { 0.22, 0.56, 0.72 }, new[] { 0.050, 0.060, 0.045 }, 12, 0.14, 0.4);
        AddFogLayer(0.72, 48, new[] { 0.48, 0.76, 0.36 }, new[] { 0.042, 0.048, 0.036 }, 16, 0.12, 2.2);
        AddFogLayer(0.84, 38, new[] { 0.68, 0.84, 0.54 }, new[] { 0.034, 0.040, 0.030 }, 21, 0.11, 2.5);

        AddSnowLayer(150, 0.45, 1.05, 70, 150, 26, 38, 8123, false, Hex("#D8E8FF"));
        AddSnowLayer(96, 1.0, 1.85, 110, 195, 42, 70, 8124, false, Hex("#EDF5FF"));
        AddSnowLayer(36, 1.9, 3.3, 160, 235, 62, 118, 8125, true, Hex("#FFFFFF"));
    }

    private void AddSnowLayer(int count, double rMin, double rMax, byte aMin, byte aMax,
        double speedX, double speedY, int seed, bool halo, Color tint)
    {
        var layer = AddLayer(0.92);
        layer.Wrap = true;
        layer.WrapW = _w;
        layer.WrapH = _h;
        layer.WrapSpeedX = -speedX;
        layer.WrapSpeedY = speedY;
        layer.SwayPeriod = 3.8 + (seed % 5) * 0.35;
        layer.SwayAmpX = halo ? 20 : 9;
        layer.SwayPhase = (seed % 7) * 0.4;

        var rng = new Random(seed);
        var haloBrush = halo ? Glow(tint, 70) : null;
        using (var dc = layer.Visual.RenderOpen())
        {
            for (int i = 0; i < count; i++)
            {
                double x = rng.NextDouble() * _w;
                double y = rng.NextDouble() * _h;
                double pick = rng.NextDouble();
                double r = rMin + Math.Pow(pick, 1.7) * (rMax - rMin);
                byte a = (byte)(aMin + rng.Next(0, Math.Max(1, aMax - aMin + 1)));
                var brush = new SolidColorBrush(A(tint, a));
                brush.Freeze();
                for (int kx = 0; kx < 2; kx++)
                {
                    for (int ky = 0; ky < 2; ky++)
                    {
                        var p = new Point(x + kx * _w, y + ky * _h);
                        if (haloBrush != null && r > 1.8)
                            dc.DrawEllipse(haloBrush, null, p, r * 2.6, r * 2.6);
                        dc.DrawEllipse(brush, null, p, r, r);
                    }
                }
            }
        }
    }

    private void BuildOcean()
    {
        AddSkyWash(Hex("#040A14"), Hex("#081827"), Hex("#0A2638"), 0.95, 0.53);

        Color accent = _accentColor;
        Color cyan = Mix(Hex("#7FE7E0"), accent, 0.22);
        Color warm = Mix(Hex("#FFD39A"), accent, 0.35);
        Color moon = Hex("#EEF4FF");
        double horizon = _h * 0.545;

        var sky = AddLayer(0.55);
        sky.PulseAmp = 0.12;
        sky.PulsePeriod = 12.5;
        sky.SwayPeriod = 31;
        sky.SwayAmpX = _w * 0.022;
        using (var dc = sky.Visual.RenderOpen())
        {
            DrawGlow(dc, Hex("#BFD8FF"), 96, _w * 0.76, _h * 0.25, _w * 0.30, _h * 0.34);
            DrawGlow(dc, warm, 62, _w * 0.50, _h * 0.53, _w * 0.58, _h * 0.085);
            DrawGlow(dc, cyan, 34, _w * 0.20, _h * 0.42, _w * 0.26, _h * 0.20);
        }

        var moonLayer = AddLayer(0.96);
        moonLayer.PulseAmp = 0.07;
        moonLayer.PulsePeriod = 8.2;
        moonLayer.SwayPeriod = 29;
        moonLayer.SwayAmpX = 6;
        moonLayer.SwayAmpY = 4;
        using (var dc = moonLayer.Visual.RenderOpen())
        {
            double r = Math.Min(_w, _h) * 0.046;
            double cx = _w * 0.76;
            double cy = _h * 0.235;
            DrawGlow(dc, moon, 120, cx, cy, r * 3.3, r * 3.3);
            DrawGlow(dc, moon, 180, cx, cy, r * 1.45, r * 1.45);
            dc.DrawEllipse(new SolidColorBrush(A(moon, 245)), null, new Point(cx, cy), r, r);
            dc.DrawEllipse(new SolidColorBrush(A(Hex("#C9D8F2"), 70)), null, new Point(cx - r * 0.22, cy + r * 0.12), r * 0.26, r * 0.20);
            dc.DrawEllipse(new SolidColorBrush(A(Hex("#C9D8F2"), 55)), null, new Point(cx + r * 0.28, cy - r * 0.20), r * 0.18, r * 0.14);
        }

        AddFogLayer(0.52, 54, new[] { 0.44, 0.76, 0.30 }, new[] { 0.028, 0.038, 0.022 }, 24, 0.14, 0.8);

        var reflection = AddLayer(0.58);
        reflection.SwayPeriod = 3.2;
        reflection.SwayAmpX = 10;
        reflection.PulsePeriod = 3.1;
        reflection.PulseAmp = 0.24;
        reflection.PulsePhase = 0.5;
        var rrng = new Random(5701);
        using (var dc = reflection.Visual.RenderOpen())
        {
            for (int i = 0; i < 22; i++)
            {
                double t = i / 21.0;
                double y = horizon + _h * 0.012 + t * _h * 0.30;
                double cx = _w * 0.76 + Math.Sin(i * 1.7) * _w * 0.014;
                double rx = _w * (0.018 + t * 0.070) * (0.55 + rrng.NextDouble() * 0.7);
                double ry = 1.2 + t * 2.3;
                byte a = (byte)(70 + (1 - t) * 105);
                DrawGlow(dc, i % 4 == 0 ? warm : moon, a, cx, y, rx, ry * 2.2);
                dc.DrawEllipse(new SolidColorBrush(A(moon, (byte)(a * 0.8))), null, new Point(cx, y), rx * 0.8, ry);
            }
        }

        AddWaveLayer(horizon + _h * 0.006, _h * 0.010, 0.35, 240, Hex("#2D5B77"), Hex("#0A2536"), A(warm, 92), 14, 1);
        AddWaveLayer(horizon + _h * 0.055, _h * 0.013, 1.55, 245, Hex("#1D4E66"), Hex("#071C2A"), A(cyan, 110), 24, 2);
        AddWaveLayer(horizon + _h * 0.140, _h * 0.017, 2.75, 250, Hex("#143D52"), Hex("#061620"), A(cyan, 100), 38, 3);
        AddWaveLayer(horizon + _h * 0.265, _h * 0.021, 4.10, 252, Hex("#0E3042"), Hex("#030C13"), A(cyan, 86), 58, 4);

        var glowA = AddLayer(0.72);
        glowA.PulseAmp = 0.28;
        glowA.PulsePeriod = 3.8;
        glowA.SwayPeriod = 9.5;
        glowA.SwayAmpX = 18;
        glowA.SwayAmpY = 5;
        FillBioluminescence(glowA, 8101, 42, horizon, cyan, warm, moon);
        var glowB = AddLayer(0.60);
        glowB.PulseAmp = 0.26;
        glowB.PulsePeriod = 5.0;
        glowB.PulsePhase = 1.7;
        glowB.SwayPeriod = 13.0;
        glowB.SwayAmpX = 24;
        glowB.SwayAmpY = 7;
        FillBioluminescence(glowB, 8102, 34, horizon, cyan, accent, moon);
    }

    private void FillBioluminescence(Layer layer, int seed, int count, double horizon, Color c1, Color c2, Color c3)
    {
        var rng = new Random(seed);
        using (var dc = layer.Visual.RenderOpen())
        {
            for (int i = 0; i < count; i++)
            {
                double x = rng.NextDouble() * _w;
                double y = horizon + _h * 0.055 + rng.NextDouble() * _h * 0.385;
                double depth = Math.Clamp((y - horizon) / Math.Max(1, _h - horizon), 0, 1);
                double r = 0.8 + depth * 2.0 + rng.NextDouble() * 1.1;
                byte a = (byte)(90 + depth * 120);
                Color c = i % 3 == 0 ? c2 : (i % 5 == 0 ? c3 : c1);
                DrawGlow(dc, c, a, x, y, r * 4.5, r * 3.2);
                dc.DrawEllipse(new SolidColorBrush(A(c, (byte)Math.Min(255, a + 30))), null, new Point(x, y), r * 0.62, r * 0.55);
            }
        }
    }

    private void AddWaveLayer(double baseY, double amp, double phase, byte fillAlpha,
        Color top, Color bottom, Color rim, double speed, int index)
    {
        var layer = AddLayer(0.99);
        layer.Wrap = true;
        layer.WrapW = _w;
        layer.WrapH = 0;
        layer.WrapSpeedX = speed;
        layer.WrapSpeedY = 0;
        layer.WrapW = _w;
        layer.OffsetX = (index * 0.27) % 1.0 * _w;
        var fill = BuildWaveFillGeometry(_w, _h, baseY, amp, phase);
        var crest = BuildWaveCrestGeometry(_w, baseY, amp, phase);
        var brush = VGrad(
            (0.0, A(top, fillAlpha)),
            (0.35, A(Mix(top, bottom, 0.55), fillAlpha)),
            (1.0, A(bottom, fillAlpha)));
        var pen = new Pen(new SolidColorBrush(rim), 1.35) { LineJoin = PenLineJoin.Round, StartLineCap = PenLineCap.Round, EndLineCap = PenLineCap.Round };
        pen.Freeze();
        using (var dc = layer.Visual.RenderOpen())
        {
            dc.DrawGeometry(brush, null, fill);
            dc.DrawGeometry(null, pen, crest);
        }
    }

    private void BuildLight()
    {
        AddSkyWash(Hex("#EEF3FA"), Hex("#F5F6F9"), Hex("#E8EDF5"), 0.38, 0.5);

        Color accent = _accentColor;
        Color blue = Mix(Hex("#BFD9FF"), accent, 0.25);
        Color lavender = Mix(Hex("#DCCBFF"), accent, 0.35);
        Color peach = Hex("#FFE3C6");
        Color white = Hex("#FFFFFF");

        var wash = AddLayer(0.64);
        wash.PulseAmp = 0.09;
        wash.PulsePeriod = 14;
        wash.ScaleAmp = 0.035;
        wash.ScalePeriod = 23.0;
        wash.ScalePhase = 0.6;
        wash.SwayPeriod = 38;
        wash.SwayAmpX = _w * 0.018;
        using (var dc = wash.Visual.RenderOpen())
        {
            DrawGlow(dc, peach, 110, _w * 0.10, _h * 0.14, _w * 0.42, _h * 0.42);
            DrawGlow(dc, blue, 105, _w * 0.88, _h * 0.18, _w * 0.42, _h * 0.40);
            DrawGlow(dc, lavender, 85, _w * 0.20, _h * 0.88, _w * 0.40, _h * 0.36);
            DrawGlow(dc, white, 105, _w * 0.55, _h * 0.42, _w * 0.38, _h * 0.36);
        }

        var sun = AddLayer(0.48);
        sun.PulseAmp = 0.12;
        sun.PulsePeriod = 9.5;
        sun.SwayPeriod = 27;
        sun.SwayAmpX = _w * 0.022;
        sun.SwayAmpY = _h * 0.012;
        using (var dc = sun.Visual.RenderOpen())
        {
            DrawGlow(dc, Hex("#FFF5E2"), 140, _w * 0.84, _h * 0.10, _w * 0.34, _h * 0.34);
            DrawGlow(dc, peach, 84, _w * 0.84, _h * 0.10, _w * 0.20, _h * 0.20);
        }

        AddCloudLayer(0.60, 120, Hex("#FFE7D2"), 8.0, 1101, new[] { 0.10, 0.45, 0.82 }, new[] { 0.22, 0.30, 0.18 });
        AddCloudLayer(0.54, 110, Mix(Hex("#DCE9FF"), accent, 0.22), 13.0, 1102, new[] { 0.28, 0.62, 0.92 }, new[] { 0.42, 0.35, 0.50 });

        AddBokehLayer(0.72, new[] { accent, peach, lavender, blue, white }, 12, 34, 118, -6.0, -7.0, 7.6, 2601);
        AddBokehLayer(0.62, new[] { lavender, peach, blue, accent }, 9, 26, 92, 7.0, 5.0, 9.8, 2602);
        AddBokehLayer(0.56, new[] { accent, blue, lavender }, 8, 20, 72, -4.0, 8.0, 12.0, 2603);

        var motes = AddLayer(0.72);
        motes.Wrap = true;
        motes.WrapW = _w;
        motes.WrapH = _h;
        motes.WrapSpeedX = 7;
        motes.WrapSpeedY = -15;
        motes.PulsePeriod = 4.6;
        motes.PulseAmp = 0.20;
        motes.SwayPeriod = 4.0;
        motes.SwayAmpX = 6;
        var mrng = new Random(2604);
        using (var dc = motes.Visual.RenderOpen())
        {
            for (int i = 0; i < 42; i++)
            {
                double x = mrng.NextDouble() * _w;
                double y = mrng.NextDouble() * _h;
                double r = 1.0 + mrng.NextDouble() * 1.8;
                byte a = (byte)(110 + mrng.Next(0, 100));
                Color c = i % 3 == 0 ? accent : white;
                var glow = Glow(c, a);
                var core = new SolidColorBrush(A(c, (byte)Math.Min(255, a + 30)));
                core.Freeze();
                for (int kx = 0; kx < 2; kx++)
                {
                    for (int ky = 0; ky < 2; ky++)
                    {
                        var p = new Point(x + kx * _w, y + ky * _h);
                        dc.DrawEllipse(glow, null, p, r * 3.4, r * 3.4);
                        dc.DrawEllipse(core, null, p, r * 0.75, r * 0.75);
                    }
                }
            }
        }
    }

    private void AddCloudLayer(double alpha, byte peakAlpha, Color tint, double speed, int seed, double[] yNorms, double[] sizeNorms)
    {
        var layer = AddLayer(alpha);
        layer.Wrap = true;
        layer.WrapW = _w;
        layer.WrapH = 0;
        layer.WrapSpeedX = speed;
        layer.PulseAmp = 0.08;
        layer.PulsePeriod = 13 + (seed % 5);
        var brush = Glow(tint, peakAlpha);
        var brush2 = Glow(tint, (byte)(peakAlpha * 0.72));
        using (var dc = layer.Visual.RenderOpen())
        {
            for (int c = 0; c < yNorms.Length; c++)
            {
                double baseX = ((c * 0.37 + (seed % 7) * 0.11) % 1.0) * _w;
                double baseY = yNorms[c] * _h;
                double size = sizeNorms[c] * _w;
                for (int k = 0; k < 6; k++)
                {
                    double ox = (k - 2.5) * size * 0.24;
                    double oy = Math.Sin(k * 1.9 + c) * size * 0.055;
                    double rx = size * (0.24 + (k % 3) * 0.08);
                    double ry = size * (0.13 + (k % 2) * 0.04);
                    for (int kx = 0; kx < 2; kx++)
                    {
                        double x = baseX + ox + k * _w;
                        dc.DrawEllipse(k % 2 == 0 ? brush : brush2, null, new Point(x, baseY + oy), rx, ry);
                    }
                }
            }
        }
    }

    private void AddBokehLayer(double alpha, Color[] colors, int count, double rMin, double rMax,
        double speedX, double speedY, double pulsePeriod, int seed)
    {
        var layer = AddLayer(alpha);
        layer.Wrap = true;
        layer.WrapW = _w;
        layer.WrapH = _h;
        layer.WrapSpeedX = speedX;
        layer.WrapSpeedY = speedY;
        layer.PulsePeriod = pulsePeriod;
        layer.PulseAmp = 0.18;
        layer.PulsePhase = seed * 0.07;
        var rng = new Random(seed);
        using (var dc = layer.Visual.RenderOpen())
        {
            for (int i = 0; i < count; i++)
            {
                double x = rng.NextDouble() * _w;
                double y = rng.NextDouble() * _h;
                double r = rMin + rng.NextDouble() * (rMax - rMin);
                byte a = (byte)(72 + rng.Next(0, 88));
                Color c = colors[i % colors.Length];
                var glow = Glow(c, a);
                for (int kx = 0; kx < 2; kx++)
                {
                    for (int ky = 0; ky < 2; ky++)
                    {
                        var p = new Point(x + kx * _w, y + ky * _h);
                        dc.DrawEllipse(glow, null, p, r, r);
                    }
                }
            }
        }
    }

    private void AddFogLayer(double alpha, byte peakAlpha, double[] xNorms, double[] sizeNorms, double swayPeriod, double pulseAmp, double phase)
    {
        var layer = AddLayer(alpha);
        layer.SwayPeriod = swayPeriod;
        layer.SwayAmpX = _w * 0.075;
        layer.SwayAmpY = _h * 0.008;
        layer.SwayPhase = phase;
        layer.PulsePeriod = swayPeriod * 0.55;
        layer.PulseAmp = pulseAmp;
        // y placement for fog layers is stored in the layer's phase metadata:
        // fog bands are spread across the lower half of the scene.
        double y = _h * (0.55 + (phase * 0.11 % 0.26));
        using (var dc = layer.Visual.RenderOpen())
        {
            for (int i = 0; i < xNorms.Length; i++)
            {
                double cx = xNorms[i] * _w;
                double ry = sizeNorms[i] * _h;
                double rx = _w * (0.30 + i * 0.06);
                DrawGlow(dc, Hex("#C9DCFF"), peakAlpha, cx, y + i * _h * 0.035, rx, ry);
            }
        }
    }

    // ---------- geometry / colour helpers ----------

    private static StreamGeometry BuildBandGeometry(double w, double baseY, double height, double amp, double freq, double phase)
    {
        var geo = new StreamGeometry();
        using (var ctx = geo.Open())
        {
            double x0 = -w * 0.22;
            double x1 = w * 1.22;
            int segs = 6;
            double step = (x1 - x0) / segs;
            double k = freq * Math.PI * 2.0 / w;

            double TopY(double x) => baseY + amp * Math.Sin(k * x + phase);
            double TopSlope(double x) => amp * k * Math.Cos(k * x + phase);
            double BotY(double x) => baseY + height + amp * 0.72 * Math.Sin(k * x + phase + 0.8);
            double BotSlope(double x) => amp * 0.72 * k * Math.Cos(k * x + phase + 0.8);

            ctx.BeginFigure(new Point(x0, TopY(x0)), true, true);
            for (int i = 0; i < segs; i++)
            {
                double xa = x0 + i * step;
                double xb = xa + step;
                double ya = TopY(xa);
                double yb = TopY(xb);
                double sa = TopSlope(xa);
                double sb = TopSlope(xb);
                ctx.BezierTo(
                    new Point(xa + step / 3.0, ya + sa * step / 3.0),
                    new Point(xb - step / 3.0, yb - sb * step / 3.0),
                    new Point(xb, yb), true, true);
            }
            ctx.LineTo(new Point(x1, BotY(x1)), true, true);
            for (int i = segs - 1; i >= 0; i--)
            {
                double xr = x0 + (i + 1) * step;
                double xl = x0 + i * step;
                double yr = BotY(xr);
                double yl = BotY(xl);
                double sr = BotSlope(xr);
                double sl = BotSlope(xl);
                ctx.BezierTo(
                    new Point(xr - step / 3.0, yr - sr * step / 3.0),
                    new Point(xl + step / 3.0, yl + sl * step / 3.0),
                    new Point(xl, yl), true, true);
            }
        }
        geo.Freeze();
        return geo;
    }

    private static StreamGeometry BuildRidgeGeometry(double w, double h, double[] pts)
    {
        var geo = new StreamGeometry();
        using (var ctx = geo.Open())
        {
            ctx.BeginFigure(new Point(-w * 0.05, h), true, true);
            for (int i = 0; i + 1 < pts.Length; i += 2)
                ctx.LineTo(new Point(pts[i] * w, pts[i + 1] * h), true, true);
            ctx.LineTo(new Point(w * 1.05, h), true, true);
        }
        geo.Freeze();
        return geo;
    }

    private static StreamGeometry BuildWaveFillGeometry(double w, double h, double baseY, double amp, double phase)
    {
        var geo = new StreamGeometry();
        using (var ctx = geo.Open())
        {
            int seg = 72;
            ctx.BeginFigure(new Point(0, WaveY(0, w, baseY, amp, phase)), true, true);
            for (int i = 1; i <= seg; i++)
            {
                double x = 2.0 * w * i / seg;
                ctx.LineTo(new Point(x, WaveY(x, w, baseY, amp, phase)), true, true);
            }
            ctx.LineTo(new Point(2.0 * w, h + 4), true, true);
            ctx.LineTo(new Point(0, h + 4), true, true);
        }
        geo.Freeze();
        return geo;
    }

    private static StreamGeometry BuildWaveCrestGeometry(double w, double baseY, double amp, double phase)
    {
        var geo = new StreamGeometry();
        using (var ctx = geo.Open())
        {
            int seg = 72;
            ctx.BeginFigure(new Point(0, WaveY(0, w, baseY, amp, phase)), false, false);
            for (int i = 1; i <= seg; i++)
            {
                double x = 2.0 * w * i / seg;
                ctx.LineTo(new Point(x, WaveY(x, w, baseY, amp, phase)), true, true);
            }
        }
        geo.Freeze();
        return geo;
    }

    private static double WaveY(double x, double w, double baseY, double amp, double phase)
    {
        double u = Math.PI * 2.0 * x / w;
        return baseY
            + amp * Math.Sin(2.0 * u + phase)
            + amp * 0.55 * Math.Sin(3.0 * u - phase * 1.25)
            + amp * 0.28 * Math.Sin(5.0 * u + phase * 0.6);
    }

    private static double Mod(double value, double m)
    {
        if (m <= 0) return 0;
        double r = value % m;
        return r < 0 ? r + m : r;
    }

    private static double Clamp01(double v) => v < 0 ? 0 : (v > 1 ? 1 : v);

    private static void DrawGlow(DrawingContext dc, Color c, byte alpha, double cx, double cy, double rx, double ry)
    {
        dc.DrawEllipse(Glow(c, alpha), null, new Point(cx, cy), Math.Max(0.5, rx), Math.Max(0.5, ry));
    }

    private static RadialGradientBrush Glow(Color c, byte alpha)
    {
        var brush = new RadialGradientBrush
        {
            Center = new Point(0.5, 0.5),
            GradientOrigin = new Point(0.5, 0.5),
            RadiusX = 0.5,
            RadiusY = 0.5,
        };
        brush.GradientStops.Add(new GradientStop(A(c, alpha), 0.0));
        brush.GradientStops.Add(new GradientStop(A(c, (byte)(alpha * 0.48)), 0.42));
        brush.GradientStops.Add(new GradientStop(A(c, (byte)(alpha * 0.14)), 0.72));
        brush.GradientStops.Add(new GradientStop(A(c, 0), 1.0));
        brush.Freeze();
        return brush;
    }

    private static LinearGradientBrush VGrad(params (double Offset, Color Color)[] stops)
    {
        var brush = new LinearGradientBrush
        {
            StartPoint = new Point(0, 0),
            EndPoint = new Point(0, 1),
        };
        foreach (var s in stops)
            brush.GradientStops.Add(new GradientStop(s.Color, s.Offset));
        brush.Freeze();
        return brush;
    }

    private static Color A(Color c, byte a) => Color.FromArgb(a, c.R, c.G, c.B);

    private static Color Hex(string hex) => ParseHex(hex, Colors.White);

    private static Color Mix(Color a, Color b, double t)
    {
        t = Math.Clamp(t, 0, 1);
        return Color.FromRgb(
            (byte)Math.Round(a.R + (b.R - a.R) * t),
            (byte)Math.Round(a.G + (b.G - a.G) * t),
            (byte)Math.Round(a.B + (b.B - a.B) * t));
    }

    private static Color mixColor(Color a, Color b, double t) => Mix(a, b, t);

    private static Color ParseHex(string? value, Color fallback)
    {
        if (string.IsNullOrWhiteSpace(value)) return fallback;
        string s = value.Trim().TrimStart('#');
        if (s.Length == 8) s = s[2..];
        if (s.Length != 6) return fallback;
        if (!int.TryParse(s, System.Globalization.NumberStyles.HexNumber, System.Globalization.CultureInfo.InvariantCulture, out int v))
            return fallback;
        return Color.FromRgb((byte)((v >> 16) & 0xFF), (byte)((v >> 8) & 0xFF), (byte)(v & 0xFF));
    }
}
