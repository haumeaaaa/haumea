using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;

namespace Haumea.Views;

/// <summary>
/// Procedural animated space backdrop: parallax stars plus slowly drifting
/// planets. Animation is driven by CompositionTarget.Rendering and updates only
/// transforms/opacity, pausing automatically while the window is minimized.
/// </summary>
public partial class SpaceBackdrop : UserControl
{
    private sealed class PlanetDrift
    {
        public FrameworkElement Element = null!;
        public double U;
        public double V;
        public double Speed;
        public double BobAmp;
        public double BobSpeed;
        public double Phase;
        public double Traveled;
        public TranslateTransform Transform = new();
    }

    private const double FrameInterval = 1.0 / 60.0;

    private readonly List<PlanetDrift> _planets = new();
    private Window? _window;
    private Stopwatch _clock = Stopwatch.StartNew();
    private double _lastTick;
    private double _nextFrame;
    private double _time;
    private bool _loopAttached;

    public SpaceBackdrop()
    {
        InitializeComponent();
        Loaded += OnLoaded;
        Unloaded += OnUnloaded;
        SizeChanged += (_, _) => ApplyScene();
        IsVisibleChanged += (_, _) => SyncLoop();
    }

    private void OnLoaded(object sender, RoutedEventArgs e)
    {
        InitPlanets();
        _window = Window.GetWindow(this);
        if (_window != null)
        {
            _window.StateChanged += OnWindowStateChanged;
            _window.Closed += OnWindowClosed;
        }
        ApplyScene();
        SyncLoop();
    }

    private void OnUnloaded(object sender, RoutedEventArgs e)
    {
        DetachLoop();
        if (_window != null)
        {
            _window.StateChanged -= OnWindowStateChanged;
            _window.Closed -= OnWindowClosed;
            _window = null;
        }
    }

    private void OnWindowClosed(object? sender, EventArgs e) => DetachLoop();

    private void OnWindowStateChanged(object? sender, EventArgs e) => SyncLoop();

    private void InitPlanets()
    {
        if (_planets.Count > 0) return;
        AddPlanet(PlanetHero, 0.63, 0.20, 8.0, 5.0, 0.10, 0.4);
        AddPlanet(PlanetSand, 0.155, 0.61, 13.0, 6.5, 0.14, 2.2);
        AddPlanet(PlanetIce, 0.48, 0.215, 18.0, 4.0, 0.18, 4.4);
    }

    private void AddPlanet(FrameworkElement element, double u, double v, double speed,
        double bobAmp, double bobSpeed, double phase)
    {
        var drift = new PlanetDrift
        {
            Element = element,
            U = u,
            V = v,
            Speed = speed,
            BobAmp = bobAmp,
            BobSpeed = bobSpeed,
            Phase = phase,
        };
        element.RenderTransform = drift.Transform;
        Canvas.SetLeft(element, 0);
        Canvas.SetTop(element, 0);
        _planets.Add(drift);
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
        if (dt > 0.06) dt = 0.06;
        _time += dt;

        Stars.Advance(dt);
        AdvancePlanets(dt);
    }

    private void AdvancePlanets(double dt)
    {
        double w = ActualWidth;
        double h = ActualHeight;
        if (w < 8 || h < 8) return;

        foreach (var p in _planets)
        {
            double size = p.Element.Width;
            double rangeX = w + size * 2;
            double rangeY = h + size * 2;
            p.Traveled += p.Speed * dt;
            double rawX = p.U * rangeX - p.Traveled;
            rawX %= rangeX;
            if (rawX < 0) rawX += rangeX;
            double x = rawX - size;
            double y = p.V * rangeY - size + Math.Sin(_time * p.BobSpeed + p.Phase) * p.BobAmp;
            p.Transform.X = x;
            p.Transform.Y = y;
        }
    }

    private void ApplyScene()
    {
        if (_planets.Count == 0) return;
        AdvancePlanets(0);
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
        CompositionTarget.Rendering += OnRendering;
    }

    private void DetachLoop()
    {
        if (!_loopAttached) return;
        _loopAttached = false;
        CompositionTarget.Rendering -= OnRendering;
    }
}
