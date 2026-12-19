using System;
using System.Windows;
using System.Windows.Media;
using System.Windows.Threading;

namespace Haumea.Views;

/// <summary>
/// Parallax starfield rendered from three frozen DrawingVisual layers.
/// Per frame only the layer transforms and opacity are touched, so no
/// geometry is rebuilt and nothing is allocated while the scene animates.
/// </summary>
public sealed class StarField : FrameworkElement
{
    private sealed class Layer
    {
        public int Index;
        public int BaseCount;
        public double SpeedX;
        public double SpeedY;
        public double BaseOpacity;
        public double TwinkleAmp;
        public double TwinkleSpeed;
        public double Phase;
        public double OffsetX;
        public double OffsetY;
        public double TileW;
        public double TileH;
        public readonly DrawingVisual Visual = new();
        public readonly TranslateTransform Transform = new();
    }

    private static readonly Color[] StarPalette =
    {
        Color.FromRgb(0xFF, 0xFF, 0xFF),
        Color.FromRgb(0xDF, 0xE8, 0xFF),
        Color.FromRgb(0xAE, 0xCE, 0xFF),
        Color.FromRgb(0xC4, 0xB6, 0xFF),
        Color.FromRgb(0xFF, 0xE5, 0xC7),
        Color.FromRgb(0x99, 0xEA, 0xFF),
    };

    private readonly VisualCollection _visuals;
    private readonly Layer[] _layers;
    private readonly DispatcherTimer _resizeTimer;
    private readonly DrawingVisual _meteor;
    private readonly TranslateTransform _meteorMove = new();
    private readonly RotateTransform _meteorSpin = new();
    private readonly Random _meteorRng = new(70919);
    private double _meteorWait = 3.2;
    private double _meteorLife;
    private double _meteorDuration = 1.1;
    private double _meteorDistance = 600;
    private double _meteorStartX;
    private double _meteorStartY;
    private double _meteorDirX = -0.88;
    private double _meteorDirY = 0.47;
    private double _width;
    private double _height;
    private double _time;

    public StarField()
    {
        _visuals = new VisualCollection(this);
        _layers = new[]
        {
            MakeLayer(0, 118, 5.5, 1.6, 0.86, 0.10, 0.55, 0.3),
            MakeLayer(1, 54, 11.5, 3.1, 0.94, 0.06, 0.75, 1.7),
            MakeLayer(2, 21, 22.0, 6.0, 1.00, 0.05, 0.95, 3.1),
        };
        foreach (var layer in _layers)
        {
            layer.Visual.Transform = layer.Transform;
            _visuals.Add(layer.Visual);
        }

        _meteor = BuildMeteor();
        _meteor.Opacity = 0;
        _meteor.Transform = new TransformGroup
        {
            Children = { _meteorSpin, _meteorMove },
        };
        _visuals.Add(_meteor);

        IsHitTestVisible = false;
        Focusable = false;
        _resizeTimer = new DispatcherTimer(DispatcherPriority.Background)
        {
            Interval = TimeSpan.FromMilliseconds(110),
        };
        _resizeTimer.Tick += (_, _) =>
        {
            _resizeTimer.Stop();
            Rebuild();
        };
        SizeChanged += (_, _) =>
        {
            // Avoid rebuilding the frozen star tiles on every drag-resize frame;
            // large jumps (maximize/restore) rebuild immediately so no gap shows.
            bool bigJump = _width <= 0
                || Math.Abs(ActualWidth - _width) > _width * 0.35
                || Math.Abs(ActualHeight - _height) > _height * 0.35;
            if (bigJump)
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

    private static Layer MakeLayer(int index, int count, double sx, double sy, double opacity,
        double twinkleAmp, double twinkleSpeed, double phase)
    {
        return new Layer
        {
            Index = index,
            BaseCount = count,
            SpeedX = sx,
            SpeedY = sy,
            BaseOpacity = opacity,
            TwinkleAmp = twinkleAmp,
            TwinkleSpeed = twinkleSpeed,
            Phase = phase,
        };
    }

    protected override int VisualChildrenCount => _visuals?.Count ?? 0;

    protected override Visual GetVisualChild(int index) => _visuals![index];

    protected override Size MeasureOverride(Size availableSize)
    {
        double w = double.IsInfinity(availableSize.Width) ? 0 : availableSize.Width;
        double h = double.IsInfinity(availableSize.Height) ? 0 : availableSize.Height;
        return new Size(w, h);
    }

    private void Rebuild()
    {
        double w = ActualWidth;
        double h = ActualHeight;
        if (w < 8 || h < 8) return;
        if (Math.Abs(w - _width) < 0.5 && Math.Abs(h - _height) < 0.5) return;

        _width = w;
        _height = h;
        foreach (var layer in _layers)
        {
            layer.TileW = w;
            layer.TileH = h;
            layer.OffsetX = (layer.Phase * 0.31 % 1.0) * w;
            layer.OffsetY = (layer.Phase * 0.17 % 1.0) * h;
            var drawing = BuildDrawing(layer, w, h);
            using (DrawingContext dc = layer.Visual.RenderOpen())
            {
                dc.DrawDrawing(drawing);
            }
            layer.Transform.X = -layer.OffsetX;
            layer.Transform.Y = -layer.OffsetY;
            layer.Visual.Opacity = layer.BaseOpacity;
        }
    }

    private static DrawingVisual BuildMeteor()
    {
        // A single fixed streak, pointing along -X from its head at the origin.
        var fade = new LinearGradientBrush
        {
            StartPoint = new Point(0, 0.5),
            EndPoint = new Point(1, 0.5),
            GradientStops =
            {
                new GradientStop(Color.FromArgb(0x00, 0xC4, 0xDC, 0xFF), 0.0),
                new GradientStop(Color.FromArgb(0x66, 0xCF, 0xE4, 0xFF), 0.72),
                new GradientStop(Color.FromArgb(0xE6, 0xFF, 0xFF, 0xFF), 1.0),
            },
        };
        fade.Freeze();
        var haloBrush = fade.Clone();
        haloBrush.Opacity = 0.22;
        haloBrush.Freeze();

        var corePen = new Pen(fade, 1.6)
        {
            StartLineCap = PenLineCap.Round,
            EndLineCap = PenLineCap.Round,
        };
        corePen.Freeze();
        var haloPen = new Pen(haloBrush, 4.2)
        {
            StartLineCap = PenLineCap.Round,
            EndLineCap = PenLineCap.Round,
        };
        haloPen.Freeze();
        var headBrush = new SolidColorBrush(Color.FromArgb(0xF2, 0xFF, 0xFF, 0xFF));
        headBrush.Freeze();

        var visual = new DrawingVisual();
        using (DrawingContext dc = visual.RenderOpen())
        {
            dc.DrawLine(haloPen, new Point(-168, 0), new Point(0, 0));
            dc.DrawLine(corePen, new Point(-168, 0), new Point(0, 0));
            dc.DrawEllipse(headBrush, null, new Point(0, 0), 1.9, 1.9);
        }
        return visual;
    }

    private void SpawnMeteor()
    {
        double angle = 150.0 + _meteorRng.NextDouble() * 16.0;
        double rad = angle * Math.PI / 180.0;
        _meteorDirX = Math.Cos(rad);
        _meteorDirY = Math.Sin(rad);
        _meteorSpin.Angle = angle;
        _meteorStartX = _width * (0.28 + _meteorRng.NextDouble() * 0.72);
        _meteorStartY = _height * (0.02 + _meteorRng.NextDouble() * 0.34);
        _meteorDistance = Math.Max(_width, _height) * (0.52 + _meteorRng.NextDouble() * 0.26);
        _meteorDuration = 0.9 + _meteorRng.NextDouble() * 0.45;
        _meteorLife = _meteorDuration;
        _meteorMove.X = _meteorStartX;
        _meteorMove.Y = _meteorStartY;
        _meteor.Opacity = 0;
    }

    private void AdvanceMeteor(double dt)
    {
        if (_meteorLife > 0)
        {
            _meteorLife -= dt;
            double t = 1.0 - _meteorLife / _meteorDuration;
            if (t < 0) t = 0;
            if (t > 1) t = 1;
            double dist = t * _meteorDistance;
            _meteorMove.X = _meteorStartX + _meteorDirX * dist;
            _meteorMove.Y = _meteorStartY + _meteorDirY * dist;
            _meteor.Opacity = Math.Sin(t * Math.PI) * 0.9;
            if (_meteorLife <= 0)
            {
                _meteor.Opacity = 0;
                _meteorWait = 6.0 + _meteorRng.NextDouble() * 10.0;
            }
            return;
        }
        _meteorWait -= dt;
        if (_meteorWait <= 0) SpawnMeteor();
    }

    private static DrawingGroup BuildDrawing(Layer layer, double w, double h)
    {
        var group = new DrawingGroup();
        var rng = new Random(20261219 + layer.Index * 7919);
        double areaScale = Math.Clamp((w * h) / (1280.0 * 800.0), 0.45, 2.6);
        int count = Math.Max(8, (int)Math.Round(layer.BaseCount * areaScale));

        using (DrawingContext dc = group.Open())
        {
            for (int i = 0; i < count; i++)
            {
                double pick = rng.NextDouble();
                double radius;
                byte alpha;
                if (layer.Index == 0)
                {
                    radius = 0.45 + pick * 0.55;
                    alpha = (byte)((pick < 0.55 ? 70 : 120) + rng.Next(0, 85));
                }
                else if (layer.Index == 1)
                {
                    radius = 0.65 + pick * 0.75;
                    alpha = (byte)(110 + rng.Next(0, 100));
                }
                else
                {
                    radius = pick < 0.86 ? 0.9 + pick * 0.8 : 1.6 + rng.NextDouble() * 0.7;
                    alpha = (byte)(165 + rng.Next(0, 75));
                }
                Color baseColor = StarPalette[rng.Next(StarPalette.Length)];
                var brush = new SolidColorBrush(Color.FromArgb(alpha, baseColor.R, baseColor.G, baseColor.B));
                brush.Freeze();

                double x = rng.NextDouble() * w;
                double y = rng.NextDouble() * h;
                for (int kx = 0; kx < 2; kx++)
                {
                    for (int ky = 0; ky < 2; ky++)
                    {
                        dc.DrawEllipse(brush, null, new Point(x + kx * w, y + ky * h), radius, radius);
                    }
                }

                // A handful of near stars get a very faint four-point glint.
                if (layer.Index == 2 && pick < 0.16)
                {
                    var glint = new Pen(new SolidColorBrush(Color.FromArgb((byte)(alpha * 0.38), baseColor.R, baseColor.G, baseColor.B)), 0.7);
                    glint.Freeze();
                    double arm = radius * 3.2;
                    for (int kx = 0; kx < 2; kx++)
                    {
                        for (int ky = 0; ky < 2; ky++)
                        {
                            var c = new Point(x + kx * w, y + ky * h);
                            dc.DrawLine(glint, new Point(c.X - arm, c.Y), new Point(c.X + arm, c.Y));
                            dc.DrawLine(glint, new Point(c.X, c.Y - arm), new Point(c.X, c.Y + arm));
                        }
                    }
                }
            }
        }
        group.Freeze();
        return group;
    }

    public void Advance(double dt)
    {
        if (_width < 8 || _height < 8 || dt <= 0) return;
        _time += dt;
        foreach (var layer in _layers)
        {
            layer.OffsetX += layer.SpeedX * dt;
            layer.OffsetY += layer.SpeedY * dt;
            if (layer.OffsetX >= layer.TileW) layer.OffsetX %= layer.TileW;
            if (layer.OffsetY >= layer.TileH) layer.OffsetY %= layer.TileH;
            layer.Transform.X = -layer.OffsetX;
            layer.Transform.Y = -layer.OffsetY;
            layer.Visual.Opacity = layer.BaseOpacity +
                layer.TwinkleAmp * Math.Sin(_time * layer.TwinkleSpeed + layer.Phase);
        }
        AdvanceMeteor(dt);
    }
}
