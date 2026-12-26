using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using Haumea.Services;

namespace Haumea.Views;

/// <summary>
/// Animated theme backdrop. Real theme photographs slowly crossfade and pan
/// beneath an autonomous procedural scene (per-theme nebulae, aurora, alpine
/// ridges, snowfall, ocean tide, airy bokeh), a starfield with shooting stars
/// and an optional ringed planet — all veiled by the Dim option. Rendering
/// pauses while the window is minimized and respects the Animations option.
/// </summary>
public partial class SpaceBackdrop : UserControl
{
    private const double FrameInterval = 1.0 / 30.0;
    private const double SlideSeconds = 13.0;
    private const double FadeMs = 1500;

    private readonly List<ImageSource> _slides = new();
    private readonly DispatcherTimer _slideTimer = new() { Interval = TimeSpan.FromSeconds(SlideSeconds) };
    private readonly Stopwatch _clock = Stopwatch.StartNew();

    private Window? _window;
    private string _themeId = "";
    private int _index;
    private bool _loopAttached;
    private bool _showingA = true;
    private double _lastTick;
    private double _nextFrame;
    private double _time;
    private double _planetOpacity;

    public SpaceBackdrop()
    {
        InitializeComponent();
        Loaded += OnLoaded;
        Unloaded += OnUnloaded;
        IsVisibleChanged += (_, _) => SyncLoop();
        _slideTimer.Tick += (_, _) => ShowNext();
    }

    private void OnLoaded(object sender, RoutedEventArgs e)
    {
        _window = Window.GetWindow(this);
        if (_window != null)
        {
            _window.StateChanged += OnWindowStateChanged;
            _window.Closed += OnWindowClosed;
        }
        ThemeService.ThemeChanged += OnThemeChanged;
        LoadTheme(reload: true);
        SyncLoop();
    }

    private void OnUnloaded(object sender, RoutedEventArgs e)
    {
        ThemeService.ThemeChanged -= OnThemeChanged;
        _slideTimer.Stop();
        DetachLoop();
        if (_window != null)
        {
            _window.StateChanged -= OnWindowStateChanged;
            _window.Closed -= OnWindowClosed;
            _window = null;
        }
    }

    private void OnWindowClosed(object? sender, EventArgs e)
    {
        _slideTimer.Stop();
        DetachLoop();
    }

    private void OnWindowStateChanged(object? sender, EventArgs e) => SyncLoop();

    private void OnThemeChanged()
    {
        LoadTheme(reload: false);
        SyncLoop();
    }

    private void LoadTheme(bool reload)
    {
        ApplyVeil();
        bool themeChanged = !string.Equals(_themeId, ThemeService.Current.Id, StringComparison.OrdinalIgnoreCase);
        ApplyScene(themeChanged || reload);
        if (!reload && !themeChanged) return;

        bool hadPhoto = _showingA ? SlideA.Source != null : SlideB.Source != null;
        _themeId = ThemeService.Current.Id;
        _slides.Clear();
        foreach (var file in ThemeService.Current.Slides)
        {
            var bmp = LoadBitmap(file);
            if (bmp != null) _slides.Add(bmp);
        }
        _index = 0;
        _slideTimer.Stop();
        if (_slides.Count > 0)
        {
            if (hadPhoto && ThemeService.Animations && IsLoaded)
            {
                // Theme swap: crossfade the old photo out under the new one while
                // the procedural scene fades in over it.
                var next = _showingA ? SlideB : SlideA;
                var prev = _showingA ? SlideA : SlideB;
                next.BeginAnimation(OpacityProperty, null);
                next.Source = _slides[0];
                next.Opacity = 0;
                Panel.SetZIndex(prev, 0);
                Panel.SetZIndex(next, 1);
                next.BeginAnimation(OpacityProperty, new DoubleAnimation(0, 1, TimeSpan.FromMilliseconds(900))
                {
                    EasingFunction = new QuadraticEase { EasingMode = EasingMode.EaseInOut },
                });
                _showingA = !_showingA;
            }
            else
            {
                SlideA.Source = _slides[0];
                SlideB.Source = null;
                SlideB.BeginAnimation(OpacityProperty, null);
                SlideA.BeginAnimation(OpacityProperty, null);
                SlideA.Opacity = 1;
                SlideB.Opacity = 0;
                _showingA = true;
            }
        }
        if (_slides.Count > 1 && ThemeService.Animations)
            _slideTimer.Start();
    }

    private void ApplyScene(bool animateIn)
    {
        var theme = ThemeService.Current;
        string id = theme.Id.ToLowerInvariant();
        SceneAnim.SetTheme(id, ThemeService.EffectiveAccent, theme.Light);

        bool showStars = id != "light";
        Stars.Visibility = showStars ? Visibility.Visible : Visibility.Collapsed;
        Stars.Opacity = id switch
        {
            "default" => 0.85,
            "starry" => 1.0,
            "matterhorn" => 0.78,
            "snowalps" => 0.38,
            "ocean" => 0.55,
            _ => 0.0,
        };

        bool showPlanet = id == "default" || id == "starry";
        Planet.Visibility = showPlanet ? Visibility.Visible : Visibility.Collapsed;
        if (showPlanet)
        {
            Planet.Kind = id == "starry" ? PlanetKind.Ice : PlanetKind.Hero;
            _planetOpacity = id == "starry" ? 0.34 : 0.56;
            Planet.Opacity = _planetOpacity;
        }
        else
        {
            _planetOpacity = 0;
            Planet.Opacity = 0;
        }

        SceneAnim.BeginAnimation(OpacityProperty, null);
        if (ThemeService.Animations)
        {
            if (animateIn && IsLoaded)
            {
                SceneAnim.BeginAnimation(OpacityProperty, new DoubleAnimation(0, 1, TimeSpan.FromMilliseconds(720))
                {
                    EasingFunction = new CubicEase { EasingMode = EasingMode.EaseOut },
                });
            }
            else
            {
                SceneAnim.Opacity = 1;
            }
        }
        else
        {
            SceneAnim.Opacity = 1;
            SceneAnim.ResetStatic();
        }
    }

    private static ImageSource? LoadBitmap(string file)
    {
        try
        {
            var bmp = new BitmapImage();
            bmp.BeginInit();
            bmp.UriSource = new Uri(ThemeService.ResolveSlidePackUri(file), UriKind.Absolute);
            bmp.CacheOption = BitmapCacheOption.OnLoad;
            bmp.EndInit();
            bmp.Freeze();
            return bmp;
        }
        catch
        {
            return null;
        }
    }

    private void ApplyVeil()
    {
        try
        {
            string hex = ThemeService.Current.Overlay;
            var color = (Color)ColorConverter.ConvertFromString(hex.StartsWith('#') ? hex : "#" + hex);
            DimVeil.Fill = new SolidColorBrush(color);
        }
        catch
        {
            // Keep the last valid veil colour.
        }
        DimVeil.Opacity = ThemeService.BackdropDimOpacity;
    }

    private void ShowNext()
    {
        if (_slides.Count < 2) return;
        _index = (_index + 1) % _slides.Count;
        var next = _showingA ? SlideB : SlideA;
        var prev = _showingA ? SlideA : SlideB;
        next.BeginAnimation(OpacityProperty, null);
        next.Source = _slides[_index];
        next.Opacity = 0;
        Panel.SetZIndex(prev, 0);
        Panel.SetZIndex(next, 1);
        var ease = new QuadraticEase { EasingMode = EasingMode.EaseInOut };
        next.BeginAnimation(OpacityProperty, new DoubleAnimation(0, 1, TimeSpan.FromMilliseconds(FadeMs)) { EasingFunction = ease });
        _showingA = !_showingA;
    }

    private void OnRendering(object? sender, EventArgs e)
    {
        double now = _clock.Elapsed.TotalSeconds;
        if (_nextFrame <= 0)
        {
            _lastTick = now;
            _nextFrame = now + FrameInterval;
            return;
        }
        if (now < _nextFrame) return;
        double dt = now - _lastTick;
        _lastTick = now;
        _nextFrame += FrameInterval;
        if (_nextFrame < now) _nextFrame = now + FrameInterval;
        if (dt > 0.1) dt = 0.1;
        _time += dt;

        ApplyKenBurns(ScaleA, MoveA, 0.0, 17.0);
        ApplyKenBurns(ScaleB, MoveB, 0.45, 21.0);
        if (Stars.Visibility == Visibility.Visible)
            Stars.Advance(dt);
        SceneAnim.Advance(dt);
        AdvancePlanet();
    }

    private void AdvancePlanet()
    {
        if (Planet.Visibility != Visibility.Visible) return;
        double p = _time * Math.PI * 2.0;
        double bob = Math.Sin(p / 16.0 + 0.4) * 10.0;
        double drift = Math.Sin(p / 29.0) * 12.0;
        double scale = 1.0 + 0.022 * Math.Sin(p / 21.0 + 0.7);
        PlanetMove.X = drift;
        PlanetMove.Y = bob;
        PlanetScale.ScaleX = scale;
        PlanetScale.ScaleY = scale;
        Planet.Opacity = _planetOpacity * (0.88 + 0.12 * Math.Sin(p / 11.0 + 1.2));
    }

    private void ApplyKenBurns(ScaleTransform scale, TranslateTransform move, double phase, double period)
    {
        double w = Math.Max(360.0, ActualWidth);
        double h = Math.Max(240.0, ActualHeight);
        double p = (_time / period) * Math.PI * 2.0 + phase;
        double zoom = 1.07 + 0.050 * (1.0 - Math.Cos(p)); // 1.07 .. 1.17
        double ampX = Math.Min(24.0, w * 0.015);
        double ampY = Math.Min(16.0, h * 0.015);
        scale.ScaleX = zoom;
        scale.ScaleY = zoom;
        move.X = Math.Sin(p) * ampX;
        move.Y = Math.Sin(p * 0.8 + 1.1) * ampY;
    }

    private void ApplyStaticTransforms()
    {
        foreach (var (scale, move) in new[] { (ScaleA, MoveA), (ScaleB, MoveB) })
        {
            scale.ScaleX = 1.08;
            scale.ScaleY = 1.08;
            move.X = 0;
            move.Y = 0;
        }
        PlanetMove.X = 0;
        PlanetMove.Y = 0;
        PlanetScale.ScaleX = 1;
        PlanetScale.ScaleY = 1;
        if (Planet.Visibility == Visibility.Visible)
            Planet.Opacity = _planetOpacity;
        SceneAnim.ResetStatic();
    }

    private bool ShouldAnimate
    {
        get
        {
            if (!IsVisible || !IsLoaded) return false;
            if (_window != null && _window.WindowState == WindowState.Minimized) return false;
            return true;
        }
    }

    private void SyncLoop()
    {
        bool anim = ThemeService.Animations;
        if (!anim)
        {
            _slideTimer.Stop();
            DetachLoop();
            ApplyStaticTransforms();
            return;
        }
        if (_slides.Count > 1 && ShouldAnimate)
        {
            if (!_slideTimer.IsEnabled) _slideTimer.Start();
        }
        else
        {
            _slideTimer.Stop();
        }
        if (ShouldAnimate) AttachLoop();
        else DetachLoop();
    }

    private void AttachLoop()
    {
        if (_loopAttached) return;
        _loopAttached = true;
        _clock.Restart();
        _lastTick = 0;
        _nextFrame = 0;
        _time = 0;
        CompositionTarget.Rendering += OnRendering;
    }

    private void DetachLoop()
    {
        if (!_loopAttached) return;
        _loopAttached = false;
        CompositionTarget.Rendering -= OnRendering;
    }
}
