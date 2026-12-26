using System.Collections.ObjectModel;
using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Threading;
using Haumea.Services;
using Haumea.Services.Auth;

namespace Haumea;

public sealed class ScriptItem
{
    public string Name { get; set; } = "";
    public string Path { get; set; } = "";
    public string Meta { get; set; } = "";
}

public sealed class ConsoleLine
{
    public string Time { get; set; } = "";
    public string Level { get; set; } = "INFO";
    public string Message { get; set; } = "";
    public Brush LevelBrush { get; set; } = Brushes.Gray;
}

public partial class MainWindow : Window
{
    private const string StarterScript = "print(\"hello world :)\");\n";

    private enum ConfirmResult { Primary, Secondary, Cancel }

    private sealed class PendingLaunch
    {
        public PendingLaunch(ScriptTab tab, string source, string label, PlanetInfo target, bool auto = false)
        {
            Tab = tab;
            Source = source;
            Label = label;
            Target = target;
            Auto = auto;
        }

        public ScriptTab Tab { get; }
        public string Source { get; }
        public string Label { get; }
        public PlanetInfo Target { get; }
        public bool Auto { get; }
        public bool Started { get; set; }
    }

    private readonly HaumeaSettings _settings;
    private readonly ObservableCollection<TelemetryEntry> _telemetry = new();
    private readonly ObservableCollection<ScriptTab> _tabs = new();
    private readonly ObservableCollection<ScriptResult> _searchResults = new();
    private readonly AutoExecuteController _auto = new();
    private readonly Stopwatch _autoClock = new();
    private readonly DispatcherTimer _toastTimer = new() { Interval = TimeSpan.FromSeconds(3.6) };
    private readonly DispatcherTimer _licenseTimer = new() { Interval = TimeSpan.FromSeconds(15) };
    private readonly DispatcherTimer _autoTimer = new() { Interval = TimeSpan.FromMilliseconds(100) };
    private readonly Queue<PendingLaunch> _launchQueue = new();
    private readonly RobloxAccountStore _robloxStore = new();
    private readonly RobloxAuthService _robloxAuth = new();
    private readonly RobloxMultiInstanceGuard _multiGuard = new();
    private readonly ObservableCollection<RobloxAccountItem> _multiItems = new();
    private readonly List<PendingRobloxBinding> _pendingRoblox = new();
    private readonly DispatcherTimer _multiTimer = new() { Interval = TimeSpan.FromMilliseconds(1500) };
    private readonly DispatcherTimer _dockTimer = new() { Interval = TimeSpan.FromMilliseconds(1200) };
    private readonly DispatcherTimer _optionsCommitTimer = new() { Interval = TimeSpan.FromMilliseconds(220) };
    private string _lastLoadedPath = "";
    private bool _multiPlaceInit;
    private bool _multiUiInit;

    private sealed class PendingRobloxBinding
    {
        public PendingRobloxBinding(RobloxAccountItem item, HashSet<int> existingPids, DateTime deadline)
        {
            Item = item;
            ExistingPids = existingPids;
            Deadline = deadline;
        }

        public RobloxAccountItem Item { get; }
        public HashSet<int> ExistingPids { get; }
        public DateTime Deadline { get; }
    }

    private CancellationTokenSource? _searchCts;
    private ScriptSearchResponse? _searchResponse;
    private string _searchQuery = "";
    private bool _searchUiInit;
    private bool _searchInitializing;
    private bool _searchPopulating;
    private bool _autoUiInit;
    private bool _autoPopulating;
    private PendingLaunch? _autoActiveJob;
    private DateTime _lastAutoDockScan = DateTime.MinValue;
    private readonly HashSet<int> _injectedPids = new();
    private readonly ObservableCollection<ConsoleLine> _consoleAll = new();
    private readonly ObservableCollection<ConsoleLine> _consoleView = new();
    private List<ScriptItem> _beltItems = new();
    private bool _bindingScripts;
    private bool _bulkDeleteMode;
    private TaskCompletionSource<ConfirmResult>? _confirmTcs;
    private bool _closeApproved;
    private string _lastSaveError = "";
    private bool _configPopulating;
    private string _selectedTheme = "light";
    private string _selectedAccent = "white";
    private int? _consoleTargetPid;
    private readonly HashSet<int> _autoInjectFailed = new();
    private bool _injectBusy;
    private bool _injectBtnAccent;
    private bool _injectUiInit;

    private PlanetInfo? _active;
    private List<PlanetInfo> _planets = new();
    private ScriptTab? _activeTab;
    private ScrollViewer? _tabScroll;
    private bool _busy;
    private bool _probeBusy;
    private bool _bindingDock;
    private bool _loadingEditor;
    private bool _switchingTabs;
    private const string NewKeyRejectedMessage = "This key is not valid. Check the key and try again.";
    private const string RenewalFallbackNotice = "Your old key is no longer valid. Enter a new key to continue.";

    private LicenseInfo? _licenseInfo;
    private HaumeaAccount? _account;
    private HaumeaAccount? _renewAccount;
    private bool _licensed;
    private bool _gateFormatting;
    private bool _gateBusy;
    private string _gateMode = "create";
    private int _caretLine = 1;
    private int _caretCol = 1;
    private int _lineCount = 1;

    public MainWindow()
    {
        AuthService.Initialize();
        InitializeComponent();
        _settings = HaumeaSettings.Load();
        _selectedTheme = (ThemeService.Find(_settings.Theme) ?? ThemeService.Themes[0]).Id;
        _selectedAccent = string.IsNullOrWhiteSpace(_settings.AccentColour) ? "white" : _settings.AccentColour.Trim().ToLowerInvariant();
        ThemeService.Apply(_settings, settingsMode: false, writeShared: true);
        ApplyUiScale();

        TabList.ItemsSource = _tabs;
        TelemetryList.ItemsSource = _telemetry;
        SearchResultsList.ItemsSource = _searchResults;
        ConsoleList.ItemsSource = _consoleView;
        Editor.CaretInfoChanged += OnCaretInfoChanged;
        Editor.ContentChanged += OnEditorContentChanged;
        _toastTimer.Tick += (_, _) => { _toastTimer.Stop(); ToastBar.Visibility = Visibility.Collapsed; };
        _licenseTimer.Tick += (_, _) => { if (_licensed) RevalidateLicense(); };
        _licenseTimer.Start();
        _autoClock.Start();
        _autoTimer.Tick += AutoTimer_Tick;
        _autoTimer.Start();
        _multiTimer.Tick += (_, _) => ScanMultiInstances(userInitiated: false);
        _multiTimer.Start();
        _dockTimer.Tick += (_, _) => RefreshDock();
        _dockTimer.Start();
        _optionsCommitTimer.Tick += (_, _) => CommitOptions();
        Loaded += MainWindow_Loaded;
        Closed += (_, _) =>
        {
            _multiTimer.Stop();
            _dockTimer.Stop();
            _optionsCommitTimer.Stop();
            _multiGuard.Dispose();
            _settings.Save();
        };
        Closing += MainWindow_Closing;
        PreviewKeyDown += MainWindow_PreviewKeyDown;
        PreviewTextInput += MainWindow_PreviewTextInput;
        StateChanged += (_, _) => UpdateMaxGlyph();
    }

    // ---------- Brushes ----------

    private static SolidColorBrush B(string hex)
    {
        var b = new SolidColorBrush((Color)ColorConverter.ConvertFromString(hex));
        b.Freeze();
        return b;
    }

    // ---------- Startup ----------

    private async void MainWindow_Loaded(object sender, RoutedEventArgs e)
    {
        try
        {
            HookTabScroller();
            PopulateConfig();
            LoadTelemetry();
            SeedScriptsIfEmpty();
            RefreshBelt();
            RefreshDock();
            OpenStartupTab();

            UpdateTargetUi();
            UpdateCaretMeta();
            UpdateTabNavButtons();
            InitializeSearch();
            InitializeAutoExecute();
            InitializeMultiAccounts();
            InitializeInjectUi();
            InitializeLicenseGate();

            if (_licensed && _settings.AutoDock && _active != null)
                await ProbePlanetAsync(_active);
            MaybeAutoInject();
        }
        catch (Exception ex)
        {
            Toast("Startup warning: " + ex.Message, error: true);
        }
    }

    private void OpenStartupTab()
    {
        ScriptTab tab;
        string sample = Path.Combine(HaumeaPaths.ScriptsDir, "script.luau");
        if (File.Exists(sample))
        {
            try
            {
                string text = File.ReadAllText(sample, Encoding.UTF8);
                tab = new ScriptTab(Path.GetFileName(sample), text, sample, text);
            }
            catch
            {
                tab = new ScriptTab("script.luau", StarterScript);
            }
        }
        else
        {
            tab = new ScriptTab("script.luau", StarterScript);
        }
        AttachTab(tab);
        _tabs.Add(tab);
        SelectTab(tab, focusEditor: false, animate: false);
    }

    protected override void OnSourceInitialized(EventArgs e)
    {
        base.OnSourceInitialized(e);
        var handle = new WindowInteropHelper(this).Handle;
        HwndSource.FromHwnd(handle)?.AddHook(WndProc);
    }

    // Clamp maximize to the monitor work area for the chrome-less window.
    private IntPtr WndProc(IntPtr hwnd, int msg, IntPtr wParam, IntPtr lParam, ref bool handled)
    {
        if (msg == 0x0024) // WM_GETMINMAXINFO
        {
            var mmi = Marshal.PtrToStructure<MINMAXINFO>(lParam);
            var monitor = MonitorFromWindow(hwnd, 2);
            if (monitor != IntPtr.Zero)
            {
                var mi = new MONITORINFO { cbSize = Marshal.SizeOf<MONITORINFO>() };
                if (GetMonitorInfo(monitor, ref mi))
                {
                    mmi.ptMaxPosition.X = mi.rcWork.Left - mi.rcMonitor.Left;
                    mmi.ptMaxPosition.Y = mi.rcWork.Top - mi.rcMonitor.Top;
                    mmi.ptMaxSize.X = mi.rcWork.Right - mi.rcWork.Left;
                    mmi.ptMaxSize.Y = mi.rcWork.Bottom - mi.rcWork.Top;
                    Marshal.StructureToPtr(mmi, lParam, true);
                }
            }
        }
        return IntPtr.Zero;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct POINT { public int X; public int Y; }

    [StructLayout(LayoutKind.Sequential)]
    private struct RECT { public int Left; public int Top; public int Right; public int Bottom; }

    [StructLayout(LayoutKind.Sequential)]
    private struct MINMAXINFO
    {
        public POINT ptReserved;
        public POINT ptMaxSize;
        public POINT ptMaxPosition;
        public POINT ptMinTrackSize;
        public POINT ptMaxTrackSize;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct MONITORINFO
    {
        public int cbSize;
        public RECT rcMonitor;
        public RECT rcWork;
        public uint dwFlags;
    }

    [DllImport("user32.dll")]
    private static extern IntPtr MonitorFromWindow(IntPtr hwnd, uint flags);

    [DllImport("user32.dll")]
    private static extern bool GetMonitorInfo(IntPtr monitor, ref MONITORINFO info);

    // ---------- Window chrome ----------

    private void TitleBar_MouseLeftButtonDown(object sender, MouseButtonEventArgs e)
    {
        if (e.ClickCount == 2)
        {
            ToggleMaximize();
            return;
        }
        if (e.ButtonState == MouseButtonState.Pressed)
        {
            try { DragMove(); } catch { /* drag cancelled */ }
        }
    }

    private void MinBtn_Click(object sender, RoutedEventArgs e) => WindowState = WindowState.Minimized;

    private void MaxBtn_Click(object sender, RoutedEventArgs e) => ToggleMaximize();

    private void CloseBtn_Click(object sender, RoutedEventArgs e) => Close();

    private void ToggleMaximize() =>
        WindowState = WindowState == WindowState.Maximized ? WindowState.Normal : WindowState.Maximized;

    private void UpdateMaxGlyph()
    {
        if (MaxBtn != null)
            MaxBtn.Content = WindowState == WindowState.Maximized ? "\uE923" : "\uE922";
    }

    private void MainWindow_Closing(object? sender, CancelEventArgs e)
    {
        SyncActiveTabFromEditor();
        if (_closeApproved) return;
        var dirty = _tabs.Where(t => t.IsDirty).ToList();
        if (dirty.Count == 0) return;

        e.Cancel = true;
        if (_confirmTcs != null) return;
        _ = ConfirmCloseAsync(dirty);
    }

    private async Task ConfirmCloseAsync(List<ScriptTab> dirty)
    {
        string prompt = dirty.Count == 1
            ? $"Save changes to {dirty[0].DisplayTitle} before closing Haumea?"
            : $"You have unsaved changes in {dirty.Count} tabs.";
        var result = await ShowConfirmAsync("Unsaved changes", prompt, "Save", "Discard", "Cancel");
        if (result == ConfirmResult.Cancel) return;
        if (result == ConfirmResult.Primary)
        {
            foreach (var tab in dirty)
            {
                if (!SaveTab(tab, refreshUi: false))
                {
                    RefreshBelt();
                    await ShowConfirmAsync("Save failed", _lastSaveError, "OK", null, null, danger: true);
                    return;
                }
            }
        }
        _closeApproved = true;
        Close();
    }

    private void MainWindow_PreviewTextInput(object sender, TextCompositionEventArgs e)
    {
        if (ConfirmOverlay != null && ConfirmOverlay.Visibility == Visibility.Visible) e.Handled = true;
    }

    // ---------- In-app confirmation dialog ----------

    private Task<ConfirmResult> ShowConfirmAsync(string title, string message, string primaryText,
        string? secondaryText = null, string? cancelText = "Cancel", bool danger = false)
    {
        _confirmTcs?.TrySetResult(ConfirmResult.Cancel);
        var tcs = new TaskCompletionSource<ConfirmResult>();
        _confirmTcs = tcs;
        if (ConfirmOverlay == null)
        {
            _confirmTcs = null;
            tcs.SetResult(ConfirmResult.Cancel);
            return tcs.Task;
        }
        if (ConfirmTitle != null) ConfirmTitle.Text = title ?? "";
        if (ConfirmMessage != null) ConfirmMessage.Text = message ?? "";
        if (ConfirmAccentDot != null)
        {
            try { ConfirmAccentDot.Fill = (Brush)FindResource(danger ? "DangerBrush" : "AccentCyan"); } catch { }
        }
        if (ConfirmEyebrow != null) ConfirmEyebrow.Text = danger ? "CONFIRM" : "HAUMEA";
        if (ConfirmPrimaryBtn != null)
        {
            ConfirmPrimaryBtn.Content = primaryText;
            ConfirmPrimaryBtn.Style = (Style)FindResource(danger ? "DangerActionButton" : "PrimaryButton");
        }
        if (ConfirmSecondaryBtn != null)
        {
            ConfirmSecondaryBtn.Content = secondaryText ?? "";
            ConfirmSecondaryBtn.Visibility = string.IsNullOrEmpty(secondaryText) ? Visibility.Collapsed : Visibility.Visible;
        }
        if (ConfirmCancelBtn != null)
        {
            ConfirmCancelBtn.Content = cancelText ?? "Cancel";
            ConfirmCancelBtn.Visibility = string.IsNullOrEmpty(cancelText) ? Visibility.Collapsed : Visibility.Visible;
        }
        ConfirmOverlay.Visibility = Visibility.Visible;
        return tcs.Task;
    }

    private void ResolveConfirm(ConfirmResult result)
    {
        var tcs = _confirmTcs;
        _confirmTcs = null;
        if (ConfirmOverlay != null) ConfirmOverlay.Visibility = Visibility.Collapsed;
        tcs?.TrySetResult(result);
    }

    private void ConfirmPrimary_Click(object sender, RoutedEventArgs e) => ResolveConfirm(ConfirmResult.Primary);
    private void ConfirmSecondary_Click(object sender, RoutedEventArgs e) => ResolveConfirm(ConfirmResult.Secondary);
    private void ConfirmCancel_Click(object sender, RoutedEventArgs e) => ResolveConfirm(ConfirmResult.Cancel);

    // ---------- Navigation ----------

    private void Nav_Checked(object sender, RoutedEventArgs e)
    {
        if (OrbitView == null) return;
        if (NavOrbit.IsChecked != true && _bulkDeleteMode) ExitBulkDeleteMode();
        OrbitView.Visibility = NavOrbit.IsChecked == true ? Visibility.Visible : Visibility.Collapsed;
        SearchView.Visibility = NavSearch.IsChecked == true ? Visibility.Visible : Visibility.Collapsed;
        BeltView.Visibility = NavBelt.IsChecked == true ? Visibility.Visible : Visibility.Collapsed;
        AutoView.Visibility = NavAuto.IsChecked == true ? Visibility.Visible : Visibility.Collapsed;
        MultiView.Visibility = NavMulti.IsChecked == true ? Visibility.Visible : Visibility.Collapsed;
        DockView.Visibility = NavDock.IsChecked == true ? Visibility.Visible : Visibility.Collapsed;
        TelemetryView.Visibility = NavTelemetry.IsChecked == true ? Visibility.Visible : Visibility.Collapsed;
        ConfigView.Visibility = NavConfig.IsChecked == true ? Visibility.Visible : Visibility.Collapsed;

        bool settingsMode = NavConfig.IsChecked == true;
        if (_settings != null && settingsMode != ThemeService.SettingsMode)
            ThemeService.Apply(_settings, settingsMode, writeShared: false);
        if (settingsMode) ApplyConfigThemeFooter();

        FrameworkElement? shown = null;
        if (NavOrbit.IsChecked == true) shown = OrbitView;
        else if (NavSearch.IsChecked == true) shown = SearchView;
        else if (NavBelt.IsChecked == true) shown = BeltView;
        else if (NavAuto.IsChecked == true) shown = AutoView;
        else if (NavMulti.IsChecked == true) shown = MultiView;
        else if (NavDock.IsChecked == true) shown = DockView;
        else if (NavTelemetry.IsChecked == true) shown = TelemetryView;
        else if (NavConfig.IsChecked == true) shown = ConfigView;
        if (IsLoaded && shown != null) AnimateViewIn(shown);

        if (NavSearch.IsChecked == true && IsLoaded)
            Dispatcher.BeginInvoke(DispatcherPriority.Input, new Action(() => { if (NavSearch.IsChecked == true) SearchQueryBox.Focus(); }));
        else if (NavBelt.IsChecked == true) RefreshBelt();
        else if (NavAuto.IsChecked == true) UpdateAutoUi();
        else if (NavMulti.IsChecked == true) { RefreshMultiScripts(); UpdateMultiSummary(); ScanMultiInstances(userInitiated: false); }
        else if (NavTelemetry.IsChecked == true) LoadTelemetry();
        else if (NavDock.IsChecked == true) RefreshDock();
        else if (NavConfig.IsChecked == true) PopulateConfig();
    }

    private bool MatchesMenuKey(Key key)
    {
        string name = (_settings?.MenuKey ?? "Insert").Trim();
        return Enum.TryParse<Key>(name, ignoreCase: true, out var mapped) && mapped == key;
    }

    private void MainWindow_PreviewKeyDown(object sender, KeyEventArgs e)
    {
        if (ConfirmOverlay != null && ConfirmOverlay.Visibility == Visibility.Visible)
        {
            e.Handled = true;
            if (e.Key == Key.Escape)
                ResolveConfirm(ConfirmCancelBtn?.Visibility == Visibility.Visible ? ConfirmResult.Cancel : ConfirmResult.Primary);
            else if (e.Key == Key.Enter)
                ResolveConfirm(ConfirmResult.Primary);
            return;
        }
        var mods = Keyboard.Modifiers;
        if (mods == ModifierKeys.None && MatchesMenuKey(e.Key))
        {
            e.Handled = true;
            if (WindowState == WindowState.Minimized)
            {
                Show();
                WindowState = WindowState.Normal;
                Activate();
            }
            else
            {
                WindowState = WindowState.Minimized;
            }
            return;
        }
        if (!_licensed) return;
        if (e.Key == Key.S && mods == ModifierKeys.Control)
        {
            if (_activeTab != null) SaveTab(_activeTab);
            e.Handled = true;
        }
        else if (e.Key == Key.F5 || (e.Key == Key.Enter && mods == ModifierKeys.Control))
        {
            e.Handled = true;
            if (_activeTab != null) _ = EnqueueTabLaunchAsync(_activeTab);
        }
        else if (e.Key == Key.T && mods == ModifierKeys.Control)
        {
            e.Handled = true;
            AddNewTab();
        }
        else if (e.Key == Key.W && mods == ModifierKeys.Control)
        {
            e.Handled = true;
            if (_activeTab != null) CloseTab(_activeTab);
        }
        else if (e.Key == Key.Tab && mods == ModifierKeys.Control)
        {
            e.Handled = true;
            CycleTab(1);
        }
        else if (e.Key == Key.Tab && mods == (ModifierKeys.Control | ModifierKeys.Shift))
        {
            e.Handled = true;
            CycleTab(-1);
        }
        else if (e.Key == Key.PageDown && mods == ModifierKeys.Control)
        {
            e.Handled = true;
            CycleTab(1);
        }
        else if (e.Key == Key.PageUp && mods == ModifierKeys.Control)
        {
            e.Handled = true;
            CycleTab(-1);
        }
    }

    // ---------- Toast / motion / starfield ----------

    private static Brush Res(string key, string fallbackHex)
    {
        if (Application.Current?.TryFindResource(key) is Brush b) return b;
        return B(fallbackHex);
    }

    private void Toast(string message, bool error = false)
    {
        AddConsole(error ? "ERROR" : "INFO", message);
        if (ToastBar == null) return;
        ToastText.Text = message;
        ToastBar.BorderBrush = Res(error ? "DangerBrush" : "AccentBorderBrush", error ? "#CCFF7A9C" : "#9979E2FF");
        ToastText.Foreground = Res(error ? "ErrorTextBrush" : "ToastTextBrush", error ? "#FFD6E0" : "#F4F7FF");
        bool silent = _settings != null && !_settings.Notifications;
        _toastTimer.Stop();
        if (silent)
        {
            ToastBar.Visibility = Visibility.Collapsed;
            return;
        }
        ToastBar.Visibility = Visibility.Visible;
        _toastTimer.Start();
    }

    // ---------- Console (OUTPUT / ERRORS) ----------

    private void AddConsole(string level, string message)
    {
        if (ConsoleList == null) return;
        string lv = string.IsNullOrWhiteSpace(level) ? "INFO" : level.Trim().ToUpperInvariant();
        _consoleAll.Add(new ConsoleLine
        {
            Time = DateTime.Now.ToString("HH:mm:ss", CultureInfo.InvariantCulture),
            Level = lv,
            Message = message ?? ""
        });
        while (_consoleAll.Count > 600) _consoleAll.RemoveAt(0);
        RebuildConsoleView();
    }

    private void RebuildConsoleView()
    {
        if (ConsoleList == null) return;
        bool errorsOnly = ConsoleErrorsTab?.IsChecked == true;
        string filter = (ConsoleFilterBox?.Text ?? "").Trim();
        _consoleView.Clear();
        foreach (var line in _consoleAll)
        {
            if (errorsOnly && line.Level != "ERROR") continue;
            if (filter.Length > 0 &&
                line.Message.IndexOf(filter, StringComparison.OrdinalIgnoreCase) < 0 &&
                line.Level.IndexOf(filter, StringComparison.OrdinalIgnoreCase) < 0) continue;
            line.LevelBrush = line.Level == "ERROR"
                ? Res("DangerBrush", "#F07A93")
                : line.Level is "PRINT" or "OUTPUT" ? Res("AccentCyan", "#7CC4FF")
                : Res("TextMuted", "#8B95A4");
            _consoleView.Add(line);
        }
        if (ConsoleEmpty != null)
            ConsoleEmpty.Visibility = _consoleView.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
    }

    private void ConsoleTab_Checked(object sender, RoutedEventArgs e) => RebuildConsoleView();

    private void ConsoleFilterBox_TextChanged(object sender, TextChangedEventArgs e) => RebuildConsoleView();

    private void ConsoleCopyBtn_Click(object sender, RoutedEventArgs e)
    {
        if (_consoleView.Count == 0)
        {
            Toast("Console is empty");
            return;
        }
        var sb = new StringBuilder();
        foreach (var line in _consoleView)
            sb.AppendLine($"{line.Time} {line.Level,-5} {line.Message}");
        try
        {
            Clipboard.SetText(sb.ToString());
            Toast($"Copied {_consoleView.Count} console line(s)");
        }
        catch (Exception ex)
        {
            Toast("Clipboard unavailable: " + ex.Message, error: true);
        }
    }

    private void ConsoleClearBtn_Click(object sender, RoutedEventArgs e)
    {
        _consoleAll.Clear();
        RebuildConsoleView();
    }

    private void AnimateViewIn(FrameworkElement view)
    {
        var ease = new QuadraticEase { EasingMode = EasingMode.EaseOut };
        view.BeginAnimation(OpacityProperty, new DoubleAnimation(0.0, 1.0, TimeSpan.FromMilliseconds(170))
        {
            EasingFunction = ease
        });
    }

    private void AnimateEditorSwitch()
    {
        var ease = new QuadraticEase { EasingMode = EasingMode.EaseOut };
        EditorHost.BeginAnimation(OpacityProperty, new DoubleAnimation(0.35, 1.0, TimeSpan.FromMilliseconds(150))
        {
            EasingFunction = ease
        });
        EditorShift.BeginAnimation(TranslateTransform.YProperty, new DoubleAnimation(6.0, 0.0, TimeSpan.FromMilliseconds(170))
        {
            EasingFunction = ease
        });
    }

    // ---------- Multi-tab workspace ----------

    private void AttachTab(ScriptTab tab) => tab.PropertyChanged += Tab_PropertyChanged;

    private void DetachTab(ScriptTab tab) => tab.PropertyChanged -= Tab_PropertyChanged;

    private void Tab_PropertyChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (sender is not ScriptTab tab || !ReferenceEquals(tab, _activeTab)) return;
        if (e.PropertyName is nameof(ScriptTab.RunPhase)
            or nameof(ScriptTab.IsRunActive)
            or nameof(ScriptTab.RunShort)
            or nameof(ScriptTab.RunBadge))
        {
            UpdateRunButton();
        }
    }

    private void HookTabScroller()
    {
        _tabScroll = FindVisualChild<ScrollViewer>(TabList);
    }

    private static T? FindVisualChild<T>(DependencyObject parent) where T : DependencyObject
    {
        int count = VisualTreeHelper.GetChildrenCount(parent);
        for (int i = 0; i < count; i++)
        {
            var child = VisualTreeHelper.GetChild(parent, i);
            if (child is T match) return match;
            var found = FindVisualChild<T>(child);
            if (found != null) return found;
        }
        return null;
    }

    private void TabList_PreviewMouseWheel(object sender, MouseWheelEventArgs e)
    {
        _tabScroll ??= FindVisualChild<ScrollViewer>(TabList);
        if (_tabScroll == null) return;
        double next = _tabScroll.HorizontalOffset - e.Delta * 0.7;
        _tabScroll.ScrollToHorizontalOffset(Math.Clamp(next, 0, _tabScroll.ScrollableWidth));
        e.Handled = true;
    }

    private void EnsureTabVisible(ScriptTab tab)
    {
        Dispatcher.BeginInvoke(DispatcherPriority.Loaded, new Action(() =>
        {
            if (!_tabs.Contains(tab)) return;
            _tabScroll ??= FindVisualChild<ScrollViewer>(TabList);
            if (_tabScroll == null || TabList.ItemContainerGenerator.ContainerFromItem(tab) is not FrameworkElement container)
            {
                TabList.ScrollIntoView(tab);
                return;
            }
            try
            {
                var pos = container.TransformToAncestor(_tabScroll).Transform(new Point(0, 0));
                double left = _tabScroll.HorizontalOffset + pos.X;
                double right = left + container.ActualWidth;
                double viewLeft = _tabScroll.HorizontalOffset;
                double viewRight = viewLeft + _tabScroll.ViewportWidth;
                if (left < viewLeft)
                    _tabScroll.ScrollToHorizontalOffset(Math.Max(0, left - 8));
                else if (right > viewRight)
                    _tabScroll.ScrollToHorizontalOffset(Math.Min(_tabScroll.ScrollableWidth, right - _tabScroll.ViewportWidth + 8));
            }
            catch
            {
                TabList.ScrollIntoView(tab);
            }
        }));
    }

    private void SyncActiveTabFromEditor()
    {
        if (_activeTab == null || _loadingEditor) return;
        _activeTab.Content = Editor.EditorText;
        _activeTab.CaretOffset = Editor.CaretOffset;
    }

    private void SelectTab(ScriptTab tab, bool focusEditor, bool animate = true)
    {
        if (!_tabs.Contains(tab)) return;
        if (!ReferenceEquals(TabList.SelectedItem, tab))
        {
            _switchingTabs = true;
            try { TabList.SelectedItem = tab; }
            finally { _switchingTabs = false; }
        }
        if (!ReferenceEquals(_activeTab, tab))
        {
            SwitchToTab(tab, focusEditor, animate);
        }
        else
        {
            UpdateRunButton();
            UpdateTabNavButtons();
            EnsureTabVisible(tab);
            if (focusEditor && NavOrbit.IsChecked == true) FocusEditorSoon();
        }
    }

    private void SwitchToTab(ScriptTab next, bool focusEditor, bool animate)
    {
        if (!_tabs.Contains(next)) return;
        SyncActiveTabFromEditor();

        _loadingEditor = true;
        try
        {
            _activeTab = next;
            OrbitView.DataContext = next;
            if (!string.IsNullOrEmpty(next.SourcePath)) _lastLoadedPath = next.SourcePath!;
            Editor.EditorText = next.Content;
            Editor.CaretOffset = next.CaretOffset;
        }
        finally
        {
            _loadingEditor = false;
        }

        UpdateCaretMeta();
        UpdateRunButton();
        UpdateTabNavButtons();
        if (AutoScriptCombo != null && AutoScriptCombo.SelectedIndex == 0) UpdateAutoScriptHint();
        if (animate) AnimateEditorSwitch();
        EnsureTabVisible(next);
        if (focusEditor && NavOrbit.IsChecked == true) FocusEditorSoon();
    }

    private void FocusEditorSoon()
    {
        Dispatcher.BeginInvoke(DispatcherPriority.Input, new Action(() =>
        {
            if (_activeTab != null && NavOrbit.IsChecked == true) Editor.FocusEditor();
        }));
    }

    private void TabList_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_switchingTabs) return;
        if (TabList.SelectedItem is ScriptTab selected)
        {
            if (!ReferenceEquals(selected, _activeTab))
                SwitchToTab(selected, focusEditor: true, animate: true);
        }
        else if (_activeTab != null)
        {
            // The ListBox briefly clears selection while the collection changes; keep the active tab.
            _switchingTabs = true;
            try { TabList.SelectedItem = _activeTab; }
            finally { _switchingTabs = false; }
        }
    }

    private void TabAddBtn_Click(object sender, RoutedEventArgs e) => AddNewTab();

    private void TabCloseBtn_Click(object sender, RoutedEventArgs e)
    {
        if (_activeTab != null) CloseTab(_activeTab);
    }

    private void TabClose_MouseDown(object sender, MouseButtonEventArgs e)
    {
        if (sender is FrameworkElement { DataContext: ScriptTab tab })
        {
            e.Handled = true;
            CloseTab(tab);
        }
    }

    // ---------- Inline tab rename ----------

    private void TabTitle_MouseDown(object sender, MouseButtonEventArgs e)
    {
        if (e.ClickCount != 2 || sender is not FrameworkElement { DataContext: ScriptTab tab }) return;
        e.Handled = true;
        if (!ReferenceEquals(tab, _activeTab)) SelectTab(tab, focusEditor: false, animate: false);
        BeginTabRename(tab);
    }

    private void BeginTabRename(ScriptTab tab)
    {
        if (!_tabs.Contains(tab)) return;
        tab.BeginRename();
        Dispatcher.BeginInvoke(DispatcherPriority.Input, new Action(() =>
        {
            if (!tab.IsRenaming) return;
            TabList.UpdateLayout();
            var container = TabList.ItemContainerGenerator.ContainerFromItem(tab) as DependencyObject;
            var box = container == null ? null : FindVisualChild<TextBox>(container);
            if (box == null) return;
            box.Focus();
            box.SelectAll();
        }));
    }

    private void TabRenameBox_IsVisibleChanged(object sender, DependencyPropertyChangedEventArgs e)
    {
        if (sender is not TextBox box || box.Visibility != Visibility.Visible) return;
        if (box.DataContext is not ScriptTab tab || !tab.IsRenaming) return;
        if (!box.IsLoaded)
        {
            box.Loaded += FocusRenameBoxOnLoad;
            return;
        }
        FocusRenameBox(box, tab);
    }

    private void FocusRenameBoxOnLoad(object sender, RoutedEventArgs e)
    {
        if (sender is not TextBox box) return;
        box.Loaded -= FocusRenameBoxOnLoad;
        if (box.DataContext is ScriptTab tab && tab.IsRenaming && box.Visibility == Visibility.Visible)
            FocusRenameBox(box, tab);
    }

    private void FocusRenameBox(TextBox box, ScriptTab tab)
    {
        Dispatcher.BeginInvoke(DispatcherPriority.Input, new Action(() =>
        {
            if (!tab.IsRenaming || box.Visibility != Visibility.Visible) return;
            box.Focus();
            box.SelectAll();
        }));
    }

    private void TabRenameBox_KeyDown(object sender, KeyEventArgs e)
    {
        if (sender is not TextBox box || box.DataContext is not ScriptTab tab) return;
        if (e.Key == Key.Enter)
        {
            e.Handled = true;
            CommitTabRename(tab);
            if (NavOrbit.IsChecked == true) FocusEditorSoon();
        }
        else if (e.Key == Key.Escape)
        {
            e.Handled = true;
            tab.CancelRename();
            if (NavOrbit.IsChecked == true) FocusEditorSoon();
        }
    }

    private void TabRenameBox_LostFocus(object sender, RoutedEventArgs e)
    {
        if (sender is TextBox { DataContext: ScriptTab tab } && tab.IsRenaming)
            CommitTabRename(tab);
    }

    private void CommitTabRename(ScriptTab tab)
    {
        if (tab == null || !tab.IsRenaming) return;
        string normalized = NormalizeFileName(tab.RenameDraft);
        string current = tab.FileName ?? "";
        string? source = tab.SourcePath;
        bool onDisk = !string.IsNullOrEmpty(source) && File.Exists(source);

        if (!onDisk)
        {
            if (string.Equals(normalized, current, StringComparison.Ordinal))
            {
                tab.CancelRename();
                return;
            }
            tab.RenameTo(normalized);
            RefreshBelt();
            Toast("Renamed tab to " + normalized);
            return;
        }

        string dir = Path.GetDirectoryName(source!) ?? HaumeaPaths.ScriptsDir;
        string target = Path.Combine(dir, normalized);
        if (!PathEquals(source!, target) && File.Exists(target))
        {
            tab.CancelRename();
            Toast(normalized + " already exists — choose another name", error: true);
            return;
        }
        if (PathEquals(source!, target))
        {
            if (string.Equals(Path.GetFileName(source), normalized, StringComparison.Ordinal))
            {
                tab.RenameTo(normalized);
                return;
            }
            // Case-only rename: Windows needs a temporary hop before changing case.
            string temp = Path.Combine(dir, normalized + "." + Guid.NewGuid().ToString("N")[..8] + ".tmp");
            try
            {
                File.Move(source!, temp);
                File.Move(temp, target);
            }
            catch (Exception ex)
            {
                try { if (File.Exists(temp) && !File.Exists(source!)) File.Move(temp, source!); } catch { /* best effort rollback */ }
                tab.CancelRename();
                Toast("Rename failed: " + ex.Message, error: true);
                return;
            }
        }
        else
        {
            try
            {
                File.Move(source!, target);
            }
            catch (Exception ex)
            {
                tab.CancelRename();
                Toast("Rename failed: " + ex.Message, error: true);
                return;
            }
        }

        string oldPath = source!;
        tab.MarkRenamedOnDisk(target, normalized);

        if (!string.IsNullOrEmpty(_lastLoadedPath) && PathEquals(_lastLoadedPath, oldPath)) _lastLoadedPath = target;
        if (!string.IsNullOrWhiteSpace(_settings.AutoExecuteScript) && PathEquals(_settings.AutoExecuteScript, oldPath))
        {
            _settings.AutoExecuteScript = target;
            _settings.Save();
        }
        foreach (var item in _multiItems)
        {
            if (!string.IsNullOrEmpty(item.SelectedScriptPath) && PathEquals(item.SelectedScriptPath, oldPath))
                item.SelectedScriptPath = target;
        }
        RefreshBelt();
        Toast("Renamed to " + normalized);
    }

    private void TabPrevBtn_Click(object sender, RoutedEventArgs e) => CycleTab(-1);

    private void TabNextBtn_Click(object sender, RoutedEventArgs e) => CycleTab(1);

    private void CycleTab(int delta)
    {
        if (_tabs.Count < 2 || _activeTab == null) return;
        int idx = _tabs.IndexOf(_activeTab);
        int next = (idx + delta + _tabs.Count) % _tabs.Count;
        if (NavOrbit.IsChecked != true) NavOrbit.IsChecked = true;
        SelectTab(_tabs[next], focusEditor: true, animate: true);
    }

    private string NextNewTabName()
    {
        int n = 1;
        string name;
        do
        {
            name = n == 1 ? "script.luau" : $"script-{n}.luau";
            n++;
        }
        while (File.Exists(Path.Combine(HaumeaPaths.ScriptsDir, name))
               || _tabs.Any(t => string.Equals(t.FileName.Trim(), name, StringComparison.OrdinalIgnoreCase)));
        return name;
    }

    private ScriptTab CreateFreshTab()
    {
        var tab = new ScriptTab(NextNewTabName(), StarterScript);
        AttachTab(tab);
        _tabs.Add(tab);
        return tab;
    }

    private void AddNewTab()
    {
        var tab = CreateFreshTab();
        if (NavOrbit.IsChecked != true) NavOrbit.IsChecked = true;
        SelectTab(tab, focusEditor: true, animate: true);
        Toast("New tab — save to keep it in the belt");
    }

    private async void CloseTab(ScriptTab tab)
    {
        if (tab == null || !_tabs.Contains(tab)) return;
        if (ReferenceEquals(tab, _activeTab)) SyncActiveTabFromEditor();

        if (tab.IsDirty)
        {
            var answer = await ShowConfirmAsync("Unsaved changes", $"Save changes to {tab.DisplayTitle} before closing?",
                "Save", "Discard", "Cancel");
            if (answer == ConfirmResult.Cancel) return;
            if (!_tabs.Contains(tab)) return;
            if (answer == ConfirmResult.Primary && !SaveTab(tab)) return;
        }

        tab.IsClosed = true;
        int idx = _tabs.IndexOf(tab);
        bool wasActive = ReferenceEquals(tab, _activeTab);
        _switchingTabs = true;
        ScriptTab? next = null;
        try
        {
            DetachTab(tab);
            _tabs.Remove(tab);
            if (wasActive)
            {
                _activeTab = null;
                next = _tabs.Count == 0 ? CreateFreshTab() : _tabs[Math.Min(idx, _tabs.Count - 1)];
                TabList.SelectedItem = next;
            }
        }
        finally
        {
            _switchingTabs = false;
        }

        if (wasActive && next != null)
        {
            if (NavOrbit.IsChecked != true) NavOrbit.IsChecked = true;
            SwitchToTab(next, focusEditor: true, animate: true);
        }
        UpdateTabNavButtons();
    }

    private void UpdateTabNavButtons()
    {
        if (TabPrevBtn == null || TabNextBtn == null || TabCloseBtn == null) return;
        TabPrevBtn.IsEnabled = _tabs.Count > 1;
        TabNextBtn.IsEnabled = _tabs.Count > 1;
        TabCloseBtn.IsEnabled = _tabs.Count > 0;
    }

    private void UpdateRunButton()
    {
        if (RunBtn == null || RunBtnLabel == null) return;
        if (!_licensed)
        {
            RunBtnLabel.Text = "Locked";
            RunBtn.IsEnabled = false;
            RunBtn.ToolTip = "License key required";
            return;
        }
        var tab = _activeTab;
        if (tab == null)
        {
            RunBtnLabel.Text = "Execute";
            RunBtn.IsEnabled = false;
            RunBtn.ToolTip = "No script tab open";
            return;
        }
        if (tab.IsRunActive)
        {
            RunBtnLabel.Text = tab.RunPhase == TabRunPhase.Queued ? "Queued" : "Executing";
            RunBtn.IsEnabled = false;
            RunBtn.ToolTip = "This tab is already queued or running";
            return;
        }
        RunBtnLabel.Text = "Execute";
        if (_active == null)
        {
            RunBtn.IsEnabled = false;
            RunBtn.ToolTip = "No Roblox target docked - open Dock and scan for Roblox";
            return;
        }
        if (!_active.VersionSupported)
        {
            RunBtn.IsEnabled = false;
            RunBtn.ToolTip = RobloxCompat.UnsupportedMessage(_active.Version);
            return;
        }
        if (_injectBusy)
        {
            RunBtn.IsEnabled = false;
            RunBtn.ToolTip = "Inject is running - Execute unlocks when it finishes";
            return;
        }
        if (!IsTargetInjected(_active))
        {
            RunBtn.IsEnabled = false;
            RunBtn.ToolTip = $"Click Inject first to unlock Execute for PID {_active.Pid}";
            return;
        }
        RunBtn.IsEnabled = true;
        RunBtn.ToolTip = "Compile, sign and inject the active tab (F5 / Ctrl+Enter)";
    }

    private bool IsTargetInjected(PlanetInfo? target) => target != null && _injectedPids.Contains(target.Pid);

    private void UpdateInjectButton()
    {
        if (InjectBtn == null || InjectBtnLabel == null || InjectBtnDot == null) return;
        bool injected = IsTargetInjected(_active);
        bool accent = injected && _licensed;
        if (_injectBtnAccent != accent)
        {
            _injectBtnAccent = accent;
            InjectBtn.Style = (Style)FindResource(accent ? "AccentGhostButton" : "GhostButton");
        }
        InjectBtn.IsEnabled = _licensed && !_injectBusy && !injected && !_busy && _launchQueue.Count == 0
            && !(_active is { VersionSupported: false });
        if (!_licensed)
        {
            InjectBtnLabel.Text = "Inject";
            InjectBtnDot.Fill = Res("TextMuted", "#7C879B");
            InjectBtn.ToolTip = "License key required";
            return;
        }
        if (_injectBusy)
        {
            InjectBtnLabel.Text = "Injecting...";
            InjectBtnDot.Fill = Res("WarningBrush", "#E8BD6B");
            InjectBtn.ToolTip = "Injecting Haumea into Roblox - no script is being run";
            return;
        }
        if (_active != null && !_active.VersionSupported)
        {
            InjectBtnLabel.Text = "Inject";
            InjectBtnDot.Fill = Res("DangerBrush", "#FF7A93");
            InjectBtn.ToolTip = RobloxCompat.UnsupportedMessage(_active.Version);
            return;
        }
        if (injected && _active != null)
        {
            InjectBtnLabel.Text = "Injected";
            InjectBtnDot.Fill = Res("SuccessBrush", "#5FD3A5");
            InjectBtn.ToolTip = $"Haumea is injected into PID {_active.Pid} - Execute is unlocked";
            return;
        }
        InjectBtnLabel.Text = "Inject";
        InjectBtnDot.Fill = Res("TextMuted", "#7C879B");
        InjectBtn.ToolTip = _active == null
            ? "Dock a Roblox process, then click Inject to unlock Execute"
            : (_busy || _launchQueue.Count > 0)
                ? "Wait for the current launch to finish"
                : $"Inject Haumea into PID {_active.Pid} to unlock Execute (no script is run)";
    }

    private void InitializeInjectUi()
    {
        if (AutoInjectToggle == null) return;
        _injectUiInit = false;
        AutoInjectToggle.IsChecked = _settings.AutoInject;
        _injectUiInit = true;
        UpdateAutoInjectUi();
        UpdateInjectButton();
    }

    private void UpdateAutoInjectUi()
    {
        if (AutoInjectToggle == null) return;
        bool on = _settings.AutoInject;
        if (AutoInjectToggle.IsChecked != on)
        {
            bool guard = _injectUiInit;
            _injectUiInit = false;
            AutoInjectToggle.IsChecked = on;
            _injectUiInit = guard;
        }
        AutoInjectToggle.IsEnabled = _licensed;
        AutoInjectToggle.ToolTip = !_licensed
            ? "License key required"
            : on
                ? "Auto Inject is on - turn it off to stop injecting new Roblox targets automatically"
                : "Inject Haumea automatically whenever Roblox opens or a new target is docked";
    }

    private void AutoInjectToggle_Changed(object sender, RoutedEventArgs e)
    {
        if (!_injectUiInit || AutoInjectToggle == null) return;
        bool enabled = AutoInjectToggle.IsChecked == true;
        if (_settings.AutoInject != enabled)
        {
            _settings.AutoInject = enabled;
            _settings.Save();
        }
        if (enabled) _autoInjectFailed.Clear();
        UpdateAutoInjectUi();
        if (!enabled)
        {
            Toast("Auto Inject off - manual Inject only");
            return;
        }
        if (!_licensed)
        {
            Toast("Auto Inject on - unlock with your key to inject automatically", error: true);
            return;
        }
        if (_active == null)
        {
            Toast("Auto Inject on - waiting for Roblox to open");
            return;
        }
        if (!_active.VersionSupported)
        {
            Toast("Auto Inject blocked - Roblox build not supported. Open the Haumea Loader to update.", error: true);
            return;
        }
        if (IsTargetInjected(_active))
        {
            Toast($"Auto Inject on - PID {_active.Pid} is already injected");
            return;
        }
        Toast($"Auto Inject on - injecting PID {_active.Pid} now");
        _ = RunInjectAsync(_active, auto: true);
    }

    // ---------- Editor & files ----------

    private void OnEditorContentChanged(object? sender, EventArgs e)
    {
        if (_loadingEditor || _activeTab == null) return;
        _activeTab.Content = Editor.EditorText;
        _activeTab.CaretOffset = Editor.CaretOffset;
        UpdateCaretMeta();
    }

    private void OnCaretInfoChanged(int line, int col, int lines)
    {
        _caretLine = line;
        _caretCol = col;
        _lineCount = lines;
        if (_activeTab != null)
        {
            _activeTab.CaretLine = line;
            _activeTab.CaretCol = col;
            _activeTab.LineCount = lines;
        }
        UpdateCaretMeta();
    }

    private void UpdateCaretMeta()
    {
        if (EditorMeta == null) return;
        int chars = Editor.EditorText.Length;
        string linesWord = _lineCount == 1 ? "line" : "lines";
        string charsWord = chars == 1 ? "char" : "chars";
        EditorMeta.Text = $"Ln {_caretLine}, Col {_caretCol} · {_lineCount} {linesWord} · {chars} {charsWord}";
    }

    private static string NormalizeFileName(string raw)
    {
        string name = (raw ?? "").Trim();
        if (name.Length == 0) name = "script.luau";
        foreach (char c in Path.GetInvalidFileNameChars()) name = name.Replace(c, '_');
        name = name.Trim().Trim('.');
        if (name.Length == 0) name = "script.luau";
        if (!name.EndsWith(".luau", StringComparison.OrdinalIgnoreCase)) name += ".luau";
        return name;
    }

    private bool SaveTab(ScriptTab tab, bool refreshUi = true)
    {
        if (tab == null || !_tabs.Contains(tab)) return false;
        if (ReferenceEquals(tab, _activeTab)) SyncActiveTabFromEditor();

        string raw = (tab.FileName ?? "").Trim();
        bool keepExisting = !string.IsNullOrEmpty(tab.SourcePath)
                            && raw.Length > 0
                            && string.Equals(Path.GetFileName(tab.SourcePath), raw, StringComparison.OrdinalIgnoreCase);

        string name;
        string target;
        if (keepExisting)
        {
            name = Path.GetFileName(tab.SourcePath!);
            target = tab.SourcePath!;
        }
        else
        {
            name = NormalizeFileName(raw);
            target = Path.Combine(HaumeaPaths.ScriptsDir, name);
        }

        try
        {
            string? dir = Path.GetDirectoryName(target);
            if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
            File.WriteAllText(target, tab.Content, new UTF8Encoding(false));
            tab.MarkSaved(target, name);
            _lastLoadedPath = target;
            if (refreshUi)
            {
                RefreshBelt();
                bool inBelt = string.Equals(dir, HaumeaPaths.ScriptsDir, StringComparison.OrdinalIgnoreCase);
                Toast(inBelt ? "Saved " + name + " to the Kuiper belt" : "Saved " + name);
            }
            return true;
        }
        catch (Exception ex)
        {
            tab.MarkSaveFailed();
            _lastSaveError = "Save failed for " + tab.DisplayTitle + ": " + ex.Message;
            if (refreshUi) Toast("Save failed: " + ex.Message, error: true);
            return false;
        }
    }

    private static bool PathEquals(string a, string b)
    {
        try { return string.Equals(Path.GetFullPath(a), Path.GetFullPath(b), StringComparison.OrdinalIgnoreCase); }
        catch { return string.Equals(a, b, StringComparison.OrdinalIgnoreCase); }
    }

    private ScriptTab? OpenFileInTab(string path, bool selectTab, bool focusEditor, bool showToast, bool forceNew = false)
    {
        if (string.IsNullOrWhiteSpace(path) || !File.Exists(path))
        {
            Toast("Script file not found: " + path, error: true);
            return null;
        }

        string fullPath;
        try { fullPath = Path.GetFullPath(path); }
        catch { fullPath = path; }

        if (!forceNew)
        {
            var existing = _tabs.FirstOrDefault(t => !string.IsNullOrEmpty(t.SourcePath) && PathEquals(t.SourcePath!, fullPath));
            if (existing != null)
            {
                if (selectTab)
                {
                    if (NavOrbit.IsChecked != true) NavOrbit.IsChecked = true;
                    SelectTab(existing, focusEditor, animate: true);
                }
                if (showToast)
                    Toast(existing.DisplayTitle + " is already open" + (existing.IsDirty ? " — keeping unsaved edits" : ""));
                return existing;
            }
        }

        string text;
        try
        {
            text = File.ReadAllText(fullPath, Encoding.UTF8);
        }
        catch (Exception ex)
        {
            Toast("Open failed: " + ex.Message, error: true);
            return null;
        }

        var tab = new ScriptTab(Path.GetFileName(fullPath), text, fullPath, text);
        AttachTab(tab);
        _tabs.Add(tab);
        _lastLoadedPath = fullPath;
        if (selectTab)
        {
            if (NavOrbit.IsChecked != true) NavOrbit.IsChecked = true;
            SelectTab(tab, focusEditor, animate: true);
        }
        UpdateTabNavButtons();
        if (showToast) Toast("Opened " + tab.DisplayTitle + " in a new tab");
        return tab;
    }

    private async void ClearBtn_Click(object sender, RoutedEventArgs e)
    {
        if (_activeTab == null) return;
        SyncActiveTabFromEditor();
        var tab = _activeTab;
        if (tab.Content.Length > 0)
        {
            var answer = await ShowConfirmAsync("Clear script", $"Clear all text in {tab.DisplayTitle}?",
                "Clear", null, "Cancel", danger: true);
            if (answer != ConfirmResult.Primary) return;
            if (!_tabs.Contains(tab)) return;
        }

        _loadingEditor = true;
        try
        {
            Editor.EditorText = "";
            tab.Content = "";
            tab.CaretOffset = 0;
            tab.CaretLine = 1;
            tab.CaretCol = 1;
            tab.LineCount = 1;
            _caretLine = 1;
            _caretCol = 1;
            _lineCount = 1;
        }
        finally
        {
            _loadingEditor = false;
        }
        UpdateCaretMeta();
        Editor.FocusEditor();
        Toast("Cleared " + tab.DisplayTitle);
    }

    private void OpenBtn_Click(object sender, RoutedEventArgs e)
    {
        var dlg = new Microsoft.Win32.OpenFileDialog
        {
            Title = "Open Luau script",
            Filter = "Luau scripts (*.luau;*.lua)|*.luau;*.lua|All files (*.*)|*.*",
            CheckFileExists = true,
            Multiselect = false
        };
        if (Directory.Exists(HaumeaPaths.ScriptsDir)) dlg.InitialDirectory = HaumeaPaths.ScriptsDir;
        if (dlg.ShowDialog(this) == true)
            OpenFileInTab(dlg.FileName, selectTab: true, focusEditor: true, showToast: true);
    }

    private void SaveBtn_Click(object sender, RoutedEventArgs e)
    {
        if (_activeTab != null) SaveTab(_activeTab);
    }

    private void SeedScriptsIfEmpty()
    {
        try
        {
            Directory.CreateDirectory(HaumeaPaths.ScriptsDir);
            string legacy = Path.Combine(HaumeaPaths.ScriptsDir, "orbit_sample.luau");
            string seeded = Path.Combine(HaumeaPaths.ScriptsDir, "script.luau");
            if (File.Exists(legacy) && !File.Exists(seeded))
                File.Move(legacy, seeded);
            if (!Directory.EnumerateFiles(HaumeaPaths.ScriptsDir, "*.luau").Any())
                File.WriteAllText(seeded, StarterScript, new UTF8Encoding(false));
        }
        catch
        {
            // Seeding is optional; the editor works even if the scripts folder is read-only.
        }
    }

    private static string FormatSize(long bytes)
    {
        if (bytes < 1024) return bytes + " B";
        if (bytes < 1024 * 1024) return (bytes / 1024.0).ToString("0.0", CultureInfo.InvariantCulture) + " KB";
        return (bytes / (1024.0 * 1024.0)).ToString("0.00", CultureInfo.InvariantCulture) + " MB";
    }

    private void RefreshBelt()
    {
        var items = new List<ScriptItem>();
        try
        {
            Directory.CreateDirectory(HaumeaPaths.ScriptsDir);
            foreach (var fi in new DirectoryInfo(HaumeaPaths.ScriptsDir).GetFiles("*.luau").OrderByDescending(f => f.LastWriteTime))
            {
                items.Add(new ScriptItem
                {
                    Name = fi.Name,
                    Path = fi.FullName,
                    Meta = $"{FormatSize(fi.Length)} · edited {fi.LastWriteTime:yyyy-MM-dd HH:mm}"
                });
            }
        }
        catch
        {
            // Listing failure leaves the belt empty rather than crashing the view.
        }
        BeltList.ItemsSource = items;
        BeltList.Visibility = items.Count == 0 ? Visibility.Collapsed : Visibility.Visible;
        BeltEmpty.Visibility = items.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
        BeltCountText.Text = items.Count == 1
            ? "1 saved Luau script in the Kuiper belt"
            : $"{items.Count} saved Luau scripts in the Kuiper belt";
        _beltItems = items;
        ApplyOrbitScriptFilter();
        if (_bulkDeleteMode) UpdateBulkDeleteUi();
        if (AutoScriptCombo != null) PopulateAutoScripts();
        RefreshMultiScripts();
    }

    // ---------- Scripts sidebar (Orbit) ----------

    private void ApplyOrbitScriptFilter()
    {
        if (OrbitScriptsList == null) return;
        string raw = OrbitScriptsBox?.Text ?? "";
        string q = raw.Trim();
        if (OrbitScriptsPlaceholder != null)
            OrbitScriptsPlaceholder.Visibility = raw.Length == 0 ? Visibility.Visible : Visibility.Collapsed;
        List<ScriptItem> filtered = q.Length == 0
            ? _beltItems
            : _beltItems.Where(i => i.Name.IndexOf(q, StringComparison.OrdinalIgnoreCase) >= 0).ToList();
        OrbitScriptsList.ItemsSource = filtered;
        if (OrbitScriptsEmpty != null)
            OrbitScriptsEmpty.Visibility = filtered.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
        if (_bulkDeleteMode) UpdateBulkDeleteUi();
    }

    private void OrbitScriptsBox_TextChanged(object sender, TextChangedEventArgs e) => ApplyOrbitScriptFilter();

    private void OrbitScriptsList_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_bindingScripts) return;
        if (_bulkDeleteMode)
        {
            UpdateBulkDeleteUi();
            return;
        }
        if (OrbitScriptsList.SelectedItem is not ScriptItem item) return;
        _bindingScripts = true;
        try { OrbitScriptsList.SelectedItem = null; }
        finally { _bindingScripts = false; }
        OpenFileInTab(item.Path, selectTab: true, focusEditor: true, showToast: true);
    }

    private void OrbitScriptsNewBtn_Click(object sender, RoutedEventArgs e) => BeltNewBtn_Click(sender, e);

    private void OrbitScriptsRefreshBtn_Click(object sender, RoutedEventArgs e) => BeltRefreshBtn_Click(sender, e);

    // ---------- Orbit script deletion (hover + bulk selection) ----------

    private void OrbitScriptsBulkDeleteBtn_Click(object sender, RoutedEventArgs e)
    {
        if (!_bulkDeleteMode)
        {
            EnterBulkDeleteMode();
            return;
        }
        var selected = OrbitScriptsList.SelectedItems.Cast<ScriptItem>().ToList();
        if (selected.Count == 0)
        {
            ExitBulkDeleteMode();
            Toast("Select scripts to delete first");
            return;
        }
        _ = RunBulkDeleteAsync(selected);
    }

    private async Task RunBulkDeleteAsync(List<ScriptItem> selected)
    {
        bool done = await DeleteScriptsAsync(selected);
        if (done) ExitBulkDeleteMode();
    }

    private void EnterBulkDeleteMode()
    {
        if (OrbitScriptsList == null) return;
        _bulkDeleteMode = true;
        _bindingScripts = true;
        try
        {
            OrbitScriptsList.SelectionMode = SelectionMode.Multiple;
            OrbitScriptsList.SelectedItems.Clear();
            OrbitScriptsList.SelectedItem = null;
        }
        catch { }
        finally { _bindingScripts = false; }
        if (OrbitScriptsBulkDeleteBtn != null)
        {
            OrbitScriptsBulkDeleteBtn.Style = (Style)FindResource("DangerIconButton");
            OrbitScriptsBulkDeleteBtn.ToolTip = "Click to delete selected scripts";
        }
        UpdateBulkDeleteUi();
        Toast("Select the scripts to delete, then click the trash button again");
    }

    private void ExitBulkDeleteMode()
    {
        if (!_bulkDeleteMode) return;
        _bulkDeleteMode = false;
        if (OrbitScriptsList != null)
        {
            _bindingScripts = true;
            try
            {
                OrbitScriptsList.SelectedItems.Clear();
                OrbitScriptsList.SelectedItem = null;
                OrbitScriptsList.SelectionMode = SelectionMode.Single;
            }
            catch { }
            finally { _bindingScripts = false; }
        }
        if (OrbitScriptsBulkDeleteBtn != null)
        {
            OrbitScriptsBulkDeleteBtn.Style = (Style)FindResource("IconButton");
            OrbitScriptsBulkDeleteBtn.ToolTip = "Select scripts to delete";
        }
        UpdateBulkDeleteUi();
    }

    private void UpdateBulkDeleteUi()
    {
        if (OrbitScriptsTitle != null)
            OrbitScriptsTitle.Text = _bulkDeleteMode ? "Select scripts" : "Scripts";
        if (OrbitScriptsBulkDeleteBtn != null && _bulkDeleteMode)
        {
            int count = OrbitScriptsList?.SelectedItems.Count ?? 0;
            OrbitScriptsBulkDeleteBtn.ToolTip = count > 0
                ? $"Delete {count} selected script{(count == 1 ? "" : "s")}"
                : "Click to delete selected scripts";
        }
    }

    private async void OrbitScriptDelete_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not FrameworkElement { DataContext: ScriptItem item }) return;
        if (_bulkDeleteMode) ExitBulkDeleteMode();
        await DeleteScriptsAsync(new[] { item });
    }

    private async Task<bool> DeleteScriptsAsync(IEnumerable<ScriptItem> source)
    {
        var items = source
            .Where(i => !string.IsNullOrWhiteSpace(i.Path))
            .GroupBy(i => i.Path, StringComparer.OrdinalIgnoreCase)
            .Select(g => g.First())
            .ToList();
        if (items.Count == 0) return false;

        string prompt = items.Count == 1
            ? $"Delete {items[0].Name} from the Kuiper belt? Open tabs keep their text as unsaved."
            : $"Delete {items.Count} scripts from the Kuiper belt? Open tabs keep their text as unsaved.";
        var answer = await ShowConfirmAsync(items.Count == 1 ? "Delete script" : "Delete scripts", prompt,
            items.Count == 1 ? "Delete" : "Delete all", null, "Cancel", danger: true);
        if (answer != ConfirmResult.Primary) return false;

        int deleted = 0;
        string? firstError = null;
        foreach (var item in items)
        {
            try
            {
                if (File.Exists(item.Path)) File.Delete(item.Path);
                deleted++;
                foreach (var tab in _tabs)
                {
                    if (!string.IsNullOrEmpty(tab.SourcePath) && PathEquals(tab.SourcePath!, item.Path))
                        tab.MarkMissingOnDisk();
                }
                if (!string.IsNullOrEmpty(_lastLoadedPath) && PathEquals(_lastLoadedPath, item.Path)) _lastLoadedPath = "";
            }
            catch (Exception ex)
            {
                firstError ??= ex.Message;
            }
        }
        RefreshBelt();
        if (firstError != null)
            Toast((deleted > 0 ? $"Deleted {deleted} of {items.Count}; " : "Delete failed: ") + firstError, error: true);
        else if (deleted == 1)
            Toast("Deleted " + items[0].Name + " — open tabs keep their text as unsaved");
        else
            Toast($"Deleted {deleted} scripts — open tabs keep their text as unsaved");
        return firstError == null;
    }

    // ---------- Last loaded script (Orbit side panel) ----------

    private void LastLoadedOpenBtn_Click(object sender, RoutedEventArgs e)
    {
        if (NavOrbit.IsChecked != true) NavOrbit.IsChecked = true;
        string? path = !string.IsNullOrEmpty(_activeTab?.SourcePath) ? _activeTab!.SourcePath : _lastLoadedPath;
        if (!string.IsNullOrWhiteSpace(path) && File.Exists(path))
        {
            var opened = OpenFileInTab(path, selectTab: true, focusEditor: true, showToast: false);
            if (opened != null) Toast("Editing " + opened.DisplayTitle);
            return;
        }
        FocusEditorSoon();
    }

    private void LastLoadedCopyBtn_Click(object sender, RoutedEventArgs e)
    {
        string? path = !string.IsNullOrEmpty(_activeTab?.SourcePath) ? _activeTab!.SourcePath : _lastLoadedPath;
        if (string.IsNullOrWhiteSpace(path))
        {
            Toast("Save the script first to copy its path", error: true);
            return;
        }
        try
        {
            Clipboard.SetText(path!);
            Toast("Script path copied");
        }
        catch (Exception ex)
        {
            Toast("Clipboard unavailable: " + ex.Message, error: true);
        }
    }

    private void BeltRefreshBtn_Click(object sender, RoutedEventArgs e)
    {
        RefreshBelt();
        Toast("Kuiper belt refreshed");
    }

    private void BeltNewBtn_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            Directory.CreateDirectory(HaumeaPaths.ScriptsDir);
            string name = NextNewTabName();
            string path = Path.Combine(HaumeaPaths.ScriptsDir, name);
            File.WriteAllText(path, StarterScript, new UTF8Encoding(false));
            RefreshBelt();
            if (NavOrbit.IsChecked != true) NavOrbit.IsChecked = true;
            OpenFileInTab(path, selectTab: true, focusEditor: true, showToast: false);
            Editor.FocusEditor();
            Toast("Created " + name + " in a new tab");
        }
        catch (Exception ex)
        {
            Toast("Create failed: " + ex.Message, error: true);
        }
    }

    private void BeltOpenFolderBtn_Click(object sender, RoutedEventArgs e) => OpenFolder(HaumeaPaths.ScriptsDir);

    private void OpenDataFolderBtn_Click(object sender, RoutedEventArgs e) => OpenFolder(HaumeaPaths.DataDir);

    private void OpenFolder(string dir)
    {
        try
        {
            Directory.CreateDirectory(dir);
            Process.Start(new ProcessStartInfo("explorer.exe", "\"" + dir + "\"") { UseShellExecute = true });
        }
        catch (Exception ex)
        {
            Toast("Cannot open folder: " + ex.Message, error: true);
        }
    }

    private void ScriptOpen_Click(object sender, RoutedEventArgs e)
    {
        if (sender is FrameworkElement { DataContext: ScriptItem item })
            OpenFileInTab(item.Path, selectTab: true, focusEditor: true, showToast: true);
    }

    private async void ScriptRun_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not FrameworkElement { DataContext: ScriptItem item }) return;
        var tab = OpenFileInTab(item.Path, selectTab: false, focusEditor: false, showToast: false);
        if (tab == null) return;
        await EnqueueTabLaunchAsync(tab);
    }

    private async void ScriptDelete_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not FrameworkElement { DataContext: ScriptItem item }) return;
        await DeleteScriptsAsync(new[] { item });
    }

    // ---------- DOCK ----------

    private static bool SameDockRows(List<PlanetInfo> left, List<PlanetInfo> right)
    {
        if (left.Count != right.Count) return false;
        for (int i = 0; i < left.Count; i++)
        {
            if (left[i].Pid != right[i].Pid || left[i].Title != right[i].Title) return false;
        }
        return true;
    }

    private void RefreshDock()
    {
        int? beforePid = _active?.Pid;
        var scanned = PlanetScanner.Scan();
        foreach (var p in scanned)
        {
            var old = _planets.FirstOrDefault(x => x.Pid == p.Pid);
            if (old == null) continue;
            p.Ready = old.Ready;
            p.PoolLeft = old.PoolLeft;
            p.Error = old.Error;
            p.PlaceName = old.PlaceName;
        }
        if (SameDockRows(_planets, scanned))
        {
            // Same live places: keep the current rows (and their probe state) untouched.
            UpdateTargetUi();
            return;
        }

        int? keepPid = _active?.Pid ?? _settings.ActivePid;
        _planets = scanned;
        var livePids = new HashSet<int>(scanned.Select(p => p.Pid));
        _injectedPids.RemoveWhere(pid => !livePids.Contains(pid));
        _autoInjectFailed.RemoveWhere(pid => !livePids.Contains(pid));
        PlanetInfo? match = keepPid.HasValue ? _planets.FirstOrDefault(p => p.Pid == keepPid.Value) : null;
        match ??= _planets.FirstOrDefault(p => p.HasWindow) ?? _planets.FirstOrDefault();
        _active = match;
        _settings.ActivePid = match?.Pid;

        _bindingDock = true;
        try
        {
            DockList.ItemsSource = null;
            DockList.ItemsSource = _planets;
            DockList.SelectedItem = _active;
        }
        finally
        {
            _bindingDock = false;
        }
        DockEmpty.Visibility = _planets.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
        UpdateTargetUi();
        if (_autoUiInit && _active != null && _active.Pid != beforePid) NotifyTargetAttached();
    }

    private void DockRefreshBtn_Click(object sender, RoutedEventArgs e)
    {
        RefreshDock();
        Toast(_active != null ? $"Docked to PID {_active.Pid}" : "No Roblox process found");
    }

    private void DockList_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_bindingDock) return;
        if (DockList.SelectedItem is PlanetInfo p && _active?.Pid != p.Pid)
        {
            _active = p;
            _autoInjectFailed.Remove(p.Pid);
            _settings.ActivePid = p.Pid;
            _settings.Save();
            UpdateTargetUi();
            NotifyTargetAttached();
        }
    }

    private async void DockItem_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not FrameworkElement { DataContext: PlanetInfo planet }) return;
        _active = planet;
        _autoInjectFailed.Remove(planet.Pid);
        _settings.ActivePid = planet.Pid;
        _settings.Save();
        _bindingDock = true;
        try { DockList.SelectedItem = planet; }
        finally { _bindingDock = false; }
        UpdateTargetUi();
        NotifyTargetAttached();
        await ProbePlanetAsync(planet);
    }

    private async void ProbeBtn_Click(object sender, RoutedEventArgs e)
    {
        if (_active == null)
        {
            Toast("No Roblox instance docked — scan in DOCK first", error: true);
            return;
        }
        await ProbePlanetAsync(_active);
    }

    private async Task ProbePlanetAsync(PlanetInfo planet)
    {
        if (_probeBusy) return;
        _probeBusy = true;
        DockProbeActiveBtn.IsEnabled = false;
        if (DockActiveText != null) DockActiveText.Text = $"Probing PID {planet.Pid}…";
        if (DockActiveSub != null) DockActiveSub.Text = "running CoreGui readiness probe";
        try
        {
            var probe = await EngineRunner.ProbeAsync(_settings.ResolvePython(), planet.Pid);
            if (string.IsNullOrEmpty(planet.Version) && !string.IsNullOrWhiteSpace(probe.ClientVersion))
            {
                string cv = RobloxCompat.Normalize(probe.ClientVersion);
                if (cv.Length > 0) planet.Version = cv[8..];
            }
            planet.Ready = probe.Ok;
            planet.Error = probe.Ok ? "" : (probe.Error ?? "probe failed");
            if (probe.Ok)
            {
                planet.PoolLeft = probe.PoolLeft;
                if (!string.IsNullOrWhiteSpace(probe.Place)) planet.PlaceName = probe.Place!;
                if (probe.Session.HasValue)
                {
                    if (probe.Session.Value) _injectedPids.Add(planet.Pid);
                    else _injectedPids.Remove(planet.Pid);
                }
                RecordTelemetry(new TelemetryEntry
                {
                    Status = "probe",
                    Kind = "info",
                    Message = $"Dock probe OK · {planet.Title} · {probe.Summary()}",
                    Target = "PID " + planet.Pid
                });
            }
            else
            {
                RecordTelemetry(new TelemetryEntry
                {
                    Status = "probe",
                    Kind = "error",
                    Message = $"Dock probe failed · {planet.Title} · {planet.Error}",
                    Target = "PID " + planet.Pid
                });
            }
            DockList.Items.Refresh();
            UpdateTargetUi();
            Toast(probe.Ok ? $"PID {planet.Pid} · readiness OK · {probe.Summary()}" : $"PID {planet.Pid} · {planet.Error}", error: !probe.Ok);
        }
        finally
        {
            _probeBusy = false;
            DockProbeActiveBtn.IsEnabled = true;
        }
    }

    // ---------- Target UI ----------

    private void UpdateTargetUi()
    {
        if (HeaderTargetText == null) return;
        int? pidNow = _active?.Pid;
        if (ConsoleList != null && _consoleTargetPid != pidNow)
        {
            _consoleTargetPid = pidNow;
            if (_active != null) AddConsole("INFO", $"Attached - PID {_active.Pid} ({_active.Title})");
            else AddConsole("INFO", "Detached - no Roblox target");
        }
        if (_active == null)
        {
            HeaderTargetText.Text = "—";
            PidChipText.Text = "PID — · pool —";
            DockActiveText.Text = "No target docked";
            DockActiveSub.Text = "";
        }
        else
        {
            string pool = _active.PoolLeft.HasValue ? _active.PoolLeft.Value.ToString(CultureInfo.InvariantCulture) : "—";
            HeaderTargetText.Text = $"PID {_active.Pid}";
            PidChipText.Text = $"PID {_active.Pid} · pool {pool}";
            DockActiveText.Text = $"{_active.Title} · PID {_active.Pid}";
            DockActiveSub.Text = !_active.VersionSupported
                ? RobloxCompat.UnsupportedMessage(_active.Version)
                : _active.IsReady
                    ? $"core ready · pool {pool}"
                    : string.IsNullOrEmpty(_active.Error) ? "not probed" : _active.Error;
        }
        UpdateInjectButton();
        UpdateRunButton();
        UpdateTitleStatus();
    }

    private void UpdateTitleStatus()
    {
        if (StatusText == null || _busy) return;
        if (!_licensed)
        {
            StatusDot.Fill = Res("WarningBrush", "#E8BD6B");
            StatusText.Text = "LOCKED";
            return;
        }
        if (_active == null)
        {
            StatusDot.Fill = Res("TextMuted", "#7C879B");
            StatusText.Text = "NO TARGET";
        }
        else
        {
            StatusDot.Fill = Res("SuccessBrush", "#5FD3A5");
            StatusText.Text = "DOCKED";
        }
    }

    // ---------- License gate ----------
    // Accounts live in %LOCALAPPDATA%\Haumea\accounts.json (PBKDF2-SHA256
    // password hashes). Each account is bound to one single-use key at a time.
    // The signed-in session persists through settings.AccountId + OfficialKey,
    // so a restart resumes the unlocked workspace; the key is revalidated live
    // against the registry. When the key of an existing account expires (or is
    // revoked/deactivated/removed), the gate opens the "Use new key" tab with an
    // explanation and rebinds the account to a fresh, unused key.

    private static bool IsRenewableKeyState(string state) =>
        state is "expired" or "inactive" or "revoked" or "unknown" or "invalid_signature" or "used" or "hwid";

    private static string RenewNoticeFor(LicenseCheck check) => check.State switch
    {
        "expired" => "Your old key has expired. Enter a new key to continue.",
        "inactive" => "Your old key is no longer active. Enter a new key to continue.",
        "revoked" => "Your old key was revoked. Enter a new key to continue.",
        "hwid" => "This key is bound to another machine. Enter a new key to continue.",
        _ => RenewalFallbackNotice
    };

    private void SetGateRenewContext(HaumeaAccount? account, string? notice)
    {
        _renewAccount = account;
        bool visible = account != null;
        if (GateRenewTab != null) GateRenewTab.Visibility = visible ? Visibility.Visible : Visibility.Collapsed;
        if (GateTabGrid != null && GateTabGrid.ColumnDefinitions.Count >= 3)
            GateTabGrid.ColumnDefinitions[2].Width = visible ? new GridLength(1, GridUnitType.Star) : new GridLength(0);
        if (GateRenewAccountText != null) GateRenewAccountText.Text = account?.Name ?? "";
        if (GateRenewWarningText != null) GateRenewWarningText.Text = notice ?? RenewalFallbackNotice;
        if (GateRenewPanel != null && !visible) GateRenewPanel.Visibility = Visibility.Collapsed;
        if (RenewKeyInputBox != null) RenewKeyInputBox.Text = "";
    }

    private void InitializeLicenseGate()
    {
        if (GateMachineText != null) GateMachineText.Text = "Machine ID: " + HaumeaMachine.Id;
        // Release builds always require the signed registry + account. Open
        // mode exists only in DEBUG development builds. A broken configuration
        // fails closed with its message on the gate instead of unlocking.
        if (AuthService.ConfigError.Length > 0)
        {
            _account = null;
            LockWorkspace(AuthService.ConfigError, announce: false);
            return;
        }
        if (AuthService.IsOpen)
        {
            _account = null;
            _licenseInfo = null;
            _gateMode = "";
            UnlockWorkspace(null, announce: false);
            return;
        }

        var accounts = HaumeaAccounts.LoadAll();
        string storedKey = (_settings.OfficialKey ?? "").Trim();
        string storedAccountId = (_settings.AccountId ?? "").Trim();
        HaumeaAccount? storedAccount = storedAccountId.Length > 0
            ? accounts.FirstOrDefault(a => string.Equals(a.Id, storedAccountId, StringComparison.OrdinalIgnoreCase))
            : null;

        // Adopt a session saved by a pre-account build (OfficialKey only) when an
        // account already owns that key; otherwise the gate asks for login/account.
        if (storedAccount == null && storedKey.Length > 0)
        {
            storedAccount = accounts.FirstOrDefault(a => string.Equals(a.Key, storedKey, StringComparison.OrdinalIgnoreCase));
            if (storedAccount != null)
            {
                _settings.AccountId = storedAccount.Id;
                _settings.OfficialKey = storedAccount.Key;
                _settings.Save();
            }
        }

        if (storedAccount != null)
        {
            var check = AuthService.Validate(storedAccount.Key, accountId: storedAccount.Id);
            if (check.Valid && check.Key != null)
            {
                if (check.Key.UsedAt == null)
                {
                    // Self-heal: bind a still-unused key to its account once.
                    var redeemed = AuthService.RedeemKey(storedAccount.Key, storedAccount.Id, storedAccount.Name);
                    if (!redeemed.Valid || redeemed.Key == null)
                    {
                        LockWorkspace(redeemed.Message, announce: false, loginName: storedAccount.Name);
                        return;
                    }
                    check = redeemed;
                }
                _account = storedAccount;
                UnlockWorkspace(check.Key, announce: false);
                return;
            }
            bool renewable = IsRenewableKeyState(check.State);
            LockWorkspace(check.Message, announce: false, loginName: storedAccount.Name,
                renewAccount: renewable ? storedAccount : null,
                renewNotice: renewable ? RenewNoticeFor(check) : null);
            return;
        }

        LockWorkspace(null, announce: false);
    }

    private void UnlockWorkspace(LicenseInfo? info, bool announce, string? toast = null)
    {
        _licensed = true;
        _licenseInfo = info;
        if (info != null)
        {
            string desiredAccount = _account?.Id ?? _settings.AccountId ?? "";
            if (!string.Equals(_settings.OfficialKey, info.Key, StringComparison.Ordinal)
                || !string.Equals(_settings.AccountId, desiredAccount, StringComparison.Ordinal))
            {
                _settings.OfficialKey = info.Key;
                _settings.AccountId = desiredAccount;
                _settings.Save();
            }
        }
        SetGateRenewContext(null, null);
        KeyGateOverlay.BeginAnimation(OpacityProperty, null);
        KeyGateOverlay.Opacity = 1.0;
        KeyGateOverlay.Visibility = Visibility.Collapsed;
        SetLockedChrome(false);
        UpdateLicenseCard();
        UpdateTitleStatus();
        UpdateAutoInjectUi();
        UpdateInjectButton();
        UpdateRunButton();
        UpdateAutoUi();
        MaybeAutoInject();
        if (announce && info != null) Toast(toast ?? ("License key accepted · " + info.Key));
    }

    // While the gate is up the title bar stays minimal: brand + LOCKED + window buttons.
    private void SetLockedChrome(bool locked)
    {
        var chrome = locked ? Visibility.Collapsed : Visibility.Visible;
        if (SuiteBadge != null) SuiteBadge.Visibility = chrome;
        if (PidDivider != null) PidDivider.Visibility = chrome;
        if (PidChipText != null) PidChipText.Visibility = chrome;
    }

    private void LockWorkspace(string? message, bool focusInput = true, bool prefillKey = false, bool announce = true,
        string? loginName = null, HaumeaAccount? renewAccount = null, string? renewNotice = null)
    {
        bool wasLicensed = _licensed;
        string? previousName = loginName ?? _account?.Name;
        _licensed = false;
        _licenseInfo = null;
        _account = null;
        _launchQueue.Clear();
        if (_autoActiveJob != null && !_autoActiveJob.Started)
        {
            _autoActiveJob = null;
            if (_auto.Enabled) _auto.ApplyResult(false, _auto.LastScript, "Paused — Haumea is locked.");
        }
        KeyGateOverlay.BeginAnimation(OpacityProperty, null);
        KeyGateOverlay.Opacity = 1.0;
        KeyGateOverlay.Visibility = Visibility.Visible;
        SetLockedChrome(true);

        GatePasswordBox.Clear();
        GateLoginPasswordBox.Clear();
        SetGateBusy(false);

        bool createMode = !HaumeaAccounts.HasAccounts;
        HaumeaAccount? renewContext = !createMode && renewAccount != null
            ? HaumeaAccounts.FindById(renewAccount.Id)
            : null;
        if (createMode)
        {
            SetGateRenewContext(null, null);
            GateLoginNameBox.Text = "";
            KeyInputBox.Text = prefillKey ? (_settings.OfficialKey ?? "") : "";
            SelectGateTab("create", focus: false, message: message);
        }
        else if (renewContext != null)
        {
            GateNameBox.Text = "";
            KeyInputBox.Text = "";
            GateLoginNameBox.Text = renewContext.Name;
            SetGateRenewContext(renewContext, renewNotice);
            SelectGateTab("renew", focus: false, message: null);
        }
        else
        {
            SetGateRenewContext(null, null);
            GateNameBox.Text = "";
            KeyInputBox.Text = "";
            GateLoginNameBox.Text = previousName ?? "";
            SelectGateTab("login", focus: false, message: message);
        }

        StatusDot.Fill = Res("WarningBrush", "#E8BD6B");
        StatusText.Text = "LOCKED";
        UpdateLicenseCard();
        UpdateAutoInjectUi();
        UpdateInjectButton();
        UpdateRunButton();
        UpdateAutoUi();
        if (focusInput)
        {
            Dispatcher.BeginInvoke(DispatcherPriority.Input, new Action(() =>
            {
                if (KeyGateOverlay.Visibility != Visibility.Visible) return;
                FocusGateField();
            }));
        }
        if (wasLicensed && announce)
            Toast("Haumea locked · " + (message ?? "license key required"), error: true);
    }

    private void SetGateMessage(string message, bool error)
    {
        if (GateMessageText == null) return;
        GateMessageText.Text = message;
        GateMessageText.Foreground = error ? Res("ErrorTextBrush", "#FF9FB8") : Res("TextSecondary", "#9FB2DC");
    }

    private void UpdateGateButton()
    {
        if (GateActivateBtn == null) return;
        GateActivateBtn.IsEnabled = !_gateBusy;
        GateActivateBtn.Content = _gateBusy ? "PLEASE WAIT…" : _gateMode switch
        {
            "create" => "CREATE ACCOUNT",
            "renew" => "ACTIVATE KEY",
            _ => "LOGIN"
        };
    }

    private void SetGateBusy(bool busy)
    {
        _gateBusy = busy;
        UpdateGateButton();
    }

    private void SelectGateTab(string mode, bool focus = true, string? message = null)
    {
        bool create = string.Equals(mode, "create", StringComparison.Ordinal);
        bool renew = !create && string.Equals(mode, "renew", StringComparison.Ordinal) && _renewAccount != null;
        bool login = !create && !renew;
        _gateMode = create ? "create" : (renew ? "renew" : "login");
        if (GateCreateTab != null) GateCreateTab.IsChecked = create;
        if (GateLoginTab != null) GateLoginTab.IsChecked = login;
        if (GateRenewTab != null) GateRenewTab.IsChecked = renew;
        if (GateCreatePanel != null) GateCreatePanel.Visibility = create ? Visibility.Visible : Visibility.Collapsed;
        if (GateLoginPanel != null) GateLoginPanel.Visibility = login ? Visibility.Visible : Visibility.Collapsed;
        if (GateRenewPanel != null) GateRenewPanel.Visibility = renew ? Visibility.Visible : Visibility.Collapsed;
        if (GateTitleText != null) GateTitleText.Text = create ? "CREATE ACCOUNT" : (renew ? "USE NEW KEY" : "LOGIN");
        UpdateGateButton();
        string defaultMessage = create
            ? "Create your account with a license key"
            : (renew ? "Enter a new key to continue." : "Welcome back. Sign in to continue.");
        SetGateMessage(message ?? defaultMessage, error: message != null);
        if (focus)
        {
            Dispatcher.BeginInvoke(DispatcherPriority.Input, new Action(() =>
            {
                if (KeyGateOverlay.Visibility == Visibility.Visible) FocusGateField();
            }));
        }
    }

    private void FocusGateField()
    {
        if (KeyGateOverlay.Visibility != Visibility.Visible) return;
        if (_gateMode == "renew")
        {
            RenewKeyInputBox.Focus();
            RenewKeyInputBox.SelectAll();
        }
        else if (_gateMode == "create")
        {
            if (string.IsNullOrWhiteSpace(GateNameBox.Text)) { GateNameBox.Focus(); return; }
            if (GatePasswordBox.Password.Length == 0) { GatePasswordBox.Focus(); return; }
            KeyInputBox.Focus();
            KeyInputBox.SelectAll();
        }
        else
        {
            if (string.IsNullOrWhiteSpace(GateLoginNameBox.Text)) { GateLoginNameBox.Focus(); return; }
            GateLoginPasswordBox.Focus();
        }
    }

    private void GateTab_Checked(object sender, RoutedEventArgs e)
    {
        if (GateCreatePanel == null || GateLoginPanel == null || GateCreateTab == null || GateLoginTab == null) return;
        string mode = ReferenceEquals(sender, GateLoginTab) ? "login" : (ReferenceEquals(sender, GateRenewTab) ? "renew" : "create");
        if (_gateBusy || string.Equals(_gateMode, mode, StringComparison.Ordinal)) return;
        if (mode == "renew" && _renewAccount == null) return;
        // Carry a typed name across tabs so switching does not lose it.
        if (mode == "login" && GateLoginNameBox.Text.Trim().Length == 0 && GateNameBox.Text.Trim().Length > 0)
            GateLoginNameBox.Text = GateNameBox.Text.Trim();
        else if (mode == "create" && GateNameBox.Text.Trim().Length == 0 && GateLoginNameBox.Text.Trim().Length > 0)
            GateNameBox.Text = GateLoginNameBox.Text.Trim();
        SelectGateTab(mode, focus: true);
    }

    private bool RevalidateLicense()
    {
        if (!_licensed) return false;
        if (AuthService.IsOpen) return true;
        if (_account == null)
        {
            LockWorkspace("Sign in to continue.", focusInput: true, announce: true);
            return false;
        }
        string key = _licenseInfo?.Key ?? _settings.OfficialKey;
        var check = AuthService.Validate(key, accountId: _account.Id);
        if (check.Valid && check.Key != null)
        {
            if (check.Key.UsedAt == null)
            {
                var redeemed = AuthService.RedeemKey(key, _account.Id, _account.Name);
                if (redeemed.Valid && redeemed.Key != null) check = redeemed;
                else
                {
                    LockWorkspace(redeemed.Message, focusInput: true, announce: true, loginName: _account.Name);
                    return false;
                }
            }
            _licenseInfo = check.Key;
            UpdateLicenseCard();
            return true;
        }
        var account = _account;
        bool renewable = IsRenewableKeyState(check.State);
        LockWorkspace(check.Message, focusInput: true, announce: true, loginName: account.Name,
            renewAccount: renewable ? account : null,
            renewNotice: renewable ? RenewNoticeFor(check) : null);
        return false;
    }

    private void SubmitGate()
    {
        if (_gateBusy) return;
        if (_gateMode == "create") SubmitCreateAccount();
        else if (_gateMode == "renew") SubmitRenewKey();
        else SubmitLogin();
    }

    // Credentials were valid, but the account's key is no longer usable:
    // switch to the "Use new key" tab carrying the account + specific notice.
    private void EnterRenewMode(HaumeaAccount account, LicenseCheck check)
    {
        GateLoginNameBox.Text = account.Name;
        GateLoginPasswordBox.Clear();
        SetGateRenewContext(account, RenewNoticeFor(check));
        SelectGateTab("renew", focus: true, message: null);
    }

    // Existing account, new single-use key: validate first, consume the key for
    // the same account/name, rebind the account, persist session, unlock. Any
    // rejection shows the same generic message (no backend details) and leaves
    // the account, registry and session untouched.
    private void SubmitRenewKey()
    {
        var pending = _renewAccount;
        if (pending == null)
        {
            SelectGateTab("login", focus: true);
            return;
        }
        var account = HaumeaAccounts.FindById(pending.Id);
        if (account == null)
        {
            SetGateRenewContext(null, null);
            GateLoginNameBox.Text = pending.Name;
            SelectGateTab("login", focus: true, message: "Account not found. Sign in again.");
            return;
        }
        string rawKey = RenewKeyInputBox.Text ?? "";
        if (string.IsNullOrWhiteSpace(rawKey))
        {
            SetGateMessage("Enter a new key.", error: true);
            RenewKeyInputBox.Focus();
            return;
        }

        var check = AuthService.Validate(rawKey);
        if (!check.Valid || check.Key == null)
        {
            SetGateMessage(NewKeyRejectedMessage, error: true);
            RenewKeyInputBox.Focus();
            RenewKeyInputBox.SelectAll();
            return;
        }
        string newKey = check.Key.Key;

        SetGateBusy(true);
        try
        {
            string? snapshot = AuthService.CaptureRegistryText();
            var redeemed = AuthService.RedeemKey(newKey, account.Id, account.Name);
            if (!redeemed.Valid || redeemed.Key == null)
            {
                SetGateMessage(NewKeyRejectedMessage, error: true);
                RenewKeyInputBox.Focus();
                RenewKeyInputBox.SelectAll();
                return;
            }
            if (!HaumeaAccounts.UpdateKey(account.Id, redeemed.Key.Key, redeemed.Key.Id, out _))
            {
                // Never burn a fresh key without rebinding the account: roll back.
                AuthService.RestoreRegistryText(snapshot);
                SetGateMessage("Could not update your account. Try again.", error: true);
                RenewKeyInputBox.Focus();
                return;
            }
            account.Key = redeemed.Key.Key;
            account.KeyId = redeemed.Key.Id;
            _account = account;
            _settings.OfficialKey = redeemed.Key.Key;
            _settings.AccountId = account.Id;
            _settings.Save();
            GateLoginPasswordBox.Clear();
            GateLoginNameBox.Text = account.Name;
            RenewKeyInputBox.Text = "";
            UnlockWorkspace(redeemed.Key, announce: true, toast: $"New key activated · {account.Name}");
        }
        finally
        {
            SetGateBusy(false);
        }
    }

    private void SubmitCreateAccount()
    {
        string? nameError = HaumeaAccounts.ValidateName(GateNameBox.Text);
        if (nameError != null)
        {
            SetGateMessage(nameError, error: true);
            GateNameBox.Focus();
            GateNameBox.SelectAll();
            return;
        }
        string name = HaumeaAccounts.NormalizeName(GateNameBox.Text);
        string password = GatePasswordBox.Password;
        string? passwordError = HaumeaAccounts.ValidatePassword(password);
        if (passwordError != null)
        {
            SetGateMessage(passwordError, error: true);
            GatePasswordBox.Focus();
            return;
        }
        if (HaumeaAccounts.FindByName(name) != null)
        {
            SetGateMessage("That name is already registered. Sign in instead.", error: true);
            GatePasswordBox.Focus();
            return;
        }
        var check = AuthService.Validate(KeyInputBox.Text);
        if (!check.Valid || check.Key == null)
        {
            SetGateMessage(check.Message, error: true);
            KeyInputBox.Focus();
            KeyInputBox.SelectAll();
            return;
        }

        string key = check.Key.Key;
        SetGateBusy(true);
        try
        {
            var account = HaumeaAccounts.Create(name, password, key, check.Key.Id);
            string? snapshot = AuthService.CaptureRegistryText();
            var redeemed = AuthService.RedeemKey(key, account.Id, account.Name);
            if (!redeemed.Valid || redeemed.Key == null)
            {
                SetGateMessage(redeemed.Message, error: true);
                KeyInputBox.Focus();
                KeyInputBox.SelectAll();
                return;
            }
            if (!HaumeaAccounts.Add(account, out string addError))
            {
                // Never burn a key without an account: put the registry back.
                AuthService.RestoreRegistryText(snapshot);
                SetGateMessage("Could not save the account: " + addError, error: true);
                return;
            }
            _account = account;
            _settings.OfficialKey = key;
            _settings.AccountId = account.Id;
            _settings.Save();
            GateNameBox.Text = "";
            GatePasswordBox.Clear();
            GateLoginPasswordBox.Clear();
            KeyInputBox.Text = "";
            UnlockWorkspace(redeemed.Key, announce: true, toast: $"Account created · {account.Name}");
        }
        finally
        {
            SetGateBusy(false);
        }
    }

    private void SubmitLogin()
    {
        string name = HaumeaAccounts.NormalizeName(GateLoginNameBox.Text);
        if (name.Length == 0)
        {
            SetGateMessage("Enter your name.", error: true);
            GateLoginNameBox.Focus();
            return;
        }
        string password = GateLoginPasswordBox.Password;
        if (password.Length == 0)
        {
            SetGateMessage("Enter your password.", error: true);
            GateLoginPasswordBox.Focus();
            return;
        }
        var account = HaumeaAccounts.FindByName(name);
        if (account == null || !HaumeaAccounts.VerifyPassword(account, password))
        {
            SetGateMessage("Incorrect name or password.", error: true);
            GateLoginPasswordBox.Clear();
            GateLoginPasswordBox.Focus();
            return;
        }

        SetGateBusy(true);
        try
        {
            var check = AuthService.Validate(account.Key, accountId: account.Id);
            if (check.Valid && check.Key != null && check.Key.UsedAt == null)
            {
                // Self-heal: an unused key linked to this account gets stamped once.
                var redeemed = AuthService.RedeemKey(account.Key, account.Id, account.Name);
                check = redeemed;
            }
            if (!check.Valid || check.Key == null)
            {
                if (IsRenewableKeyState(check.State))
                {
                    // Existing account whose key expired/stopped working: recovery tab.
                    EnterRenewMode(account, check);
                    return;
                }
                SetGateMessage(check.Message, error: true);
                GateLoginPasswordBox.Focus();
                return;
            }
            _account = account;
            _settings.OfficialKey = check.Key.Key;
            _settings.AccountId = account.Id;
            _settings.Save();
            GateLoginNameBox.Text = account.Name;
            GateLoginPasswordBox.Clear();
            UnlockWorkspace(check.Key, announce: true, toast: $"Signed in as {account.Name}");
        }
        finally
        {
            SetGateBusy(false);
        }
    }

    private void GateActivateBtn_Click(object sender, RoutedEventArgs e) => SubmitGate();

    private void GateField_KeyDown(object sender, KeyEventArgs e)
    {
        if (e.Key != Key.Enter) return;
        e.Handled = true;
        SubmitGate();
    }

    private void KeyInputBox_TextChanged(object sender, TextChangedEventArgs e)
    {
        if (_gateFormatting || sender is not TextBox box) return;
        string text = box.Text ?? "";
        string upper = text.ToUpperInvariant();
        if (string.Equals(text, upper, StringComparison.Ordinal)) return;
        _gateFormatting = true;
        try
        {
            int caret = box.CaretIndex;
            box.Text = upper;
            box.CaretIndex = Math.Min(caret, upper.Length);
        }
        finally
        {
            _gateFormatting = false;
        }
    }

    private void LockLicenseBtn_Click(object sender, RoutedEventArgs e)
    {
        if (AuthService.IsOpen) return;
        string? name = _account?.Name;
        _settings.OfficialKey = "";
        _settings.AccountId = "";
        _settings.Save();
        LockWorkspace(null, focusInput: true, prefillKey: false, announce: false, loginName: name);
    }

    private void UpdateLicenseCard()
    {
        if (LicenseKeyText == null || LicenseMetaText == null) return;
        if (LicenseMachineText != null) LicenseMachineText.Text = "Machine ID: " + HaumeaMachine.Id;
        if (LicenseSignOutBtn != null)
            LicenseSignOutBtn.Visibility = AuthService.IsOpen ? Visibility.Collapsed : Visibility.Visible;
        if (AuthService.IsOpen)
        {
            if (_licensed)
            {
                LicenseKeyText.Text = "OPEN MODE";
                LicenseMetaText.Text = "No license service configured · workspace unlocked locally.";
                LicenseKeyText.Foreground = Res("SuccessBrush", "#5EEAD4");
            }
            else
            {
                LicenseKeyText.Text = "—";
                LicenseMetaText.Text = "Starting local session…";
                LicenseKeyText.Foreground = Res("WarningBrush", "#FFD166");
            }
            return;
        }
        if (_licensed && _licenseInfo != null)
        {
            var info = _licenseInfo;
            LicenseKeyText.Text = info.Key;
            string label = string.IsNullOrWhiteSpace(info.Label) ? "no label" : info.Label;
            string accountName = _account?.Name ?? (string.IsNullOrWhiteSpace(info.UsedByName) ? "account" : info.UsedByName);
            LicenseMetaText.Text = $"ACTIVE · {label} · {AuthService.DescribeExpiry(info)} · account: {accountName}";
            LicenseKeyText.Foreground = Res("SuccessBrush", "#5EEAD4");
        }
        else
        {
            LicenseKeyText.Text = "—";
            LicenseMetaText.Text = "Locked · no license key active.";
            LicenseKeyText.Foreground = Res("WarningBrush", "#FFD166");
        }
    }

    // ---------- Launch queue (isolated per tab, serialized on the engine) ----------

    private async void RunBtn_Click(object sender, RoutedEventArgs e)
    {
        if (_activeTab != null) await EnqueueTabLaunchAsync(_activeTab);
    }

    private async Task EnqueueTabLaunchAsync(ScriptTab tab)
    {
        if (tab == null || !_tabs.Contains(tab) || tab.IsClosed) return;
        if (!_licensed || !RevalidateLicense())
        {
            Toast("License key required — Haumea is locked.", error: true);
            return;
        }
        if (ReferenceEquals(tab, _activeTab)) SyncActiveTabFromEditor();
        if (tab.IsRunActive)
        {
            Toast(tab.DisplayTitle + " is already queued or running.");
            return;
        }

        string source = tab.Content;
        string label = tab.DisplayTitle;
        if (string.IsNullOrWhiteSpace(source))
        {
            tab.MarkEmpty(label);
            Toast("Nothing to launch — " + label + " is empty.", error: true);
            return;
        }

        if (_active == null) RefreshDock();
        if (_active == null)
        {
            var noTarget = new EngineResult
            {
                Ok = false,
                Status = "no_target",
                Error = "No Roblox instance docked. Open DOCK and scan for Roblox."
            };
            ApplyLaunchResult(tab, noTarget, null, label);
            return;
        }
        if (!_active.VersionSupported)
        {
            var blocked = new EngineResult
            {
                Ok = false,
                Status = "roblox_unsupported",
                Error = RobloxCompat.UnsupportedMessage(_active.Version)
            };
            ApplyLaunchResult(tab, blocked, _active, label);
            return;
        }
        if (_injectBusy)
        {
            Toast("Inject is running - Execute unlocks when it finishes.", error: true);
            return;
        }
        if (!IsTargetInjected(_active))
        {
            var locked = new EngineResult
            {
                Ok = false,
                Status = "not_injected",
                Error = "Run Inject first to unlock Execute for this Roblox process."
            };
            ApplyLaunchResult(tab, locked, _active, label);
            return;
        }

        var target = _active;
        var job = new PendingLaunch(tab, source, label, target);
        tab.MarkQueued(label);
        _launchQueue.Enqueue(job);

        bool wasBusy = _busy;
        Toast(wasBusy
            ? $"Queued {label} — runs after the current launch."
            : $"Launching {label} on PID {target.Pid}…");
        if (!wasBusy) await PumpLaunchQueueAsync();
    }

    private async Task PumpLaunchQueueAsync()
    {
        if (_busy) return;
        _busy = true;
        UpdateInjectButton();
        try
        {
            while (_launchQueue.Count > 0)
            {
                var job = _launchQueue.Dequeue();
                if (job.Tab.IsClosed || (!job.Auto && !_tabs.Contains(job.Tab)))
                {
                    if (job.Auto)
                    {
                        _autoActiveJob = null;
                        _auto.ApplyResult(false, job.Label, "Skipped — the script is no longer available.");
                        UpdateAutoUi();
                    }
                    continue;
                }
                job.Started = true;
                await RunPendingLaunchAsync(job);
            }
        }
        finally
        {
            _busy = false;
            UpdateTitleStatus();
            UpdateInjectButton();
            UpdateRunButton();
            UpdateAutoUi();
        }
    }

    private async Task RunPendingLaunchAsync(PendingLaunch job)
    {
        var tab = job.Tab;
        var target = job.Target;
        tab.MarkRunning(target.Title, target.Pid, job.Label);

        StatusDot.Fill = Res("WarningBrush", "#FFD166");
        StatusText.Text = "PREPARING";

        EngineResult result;
        string? artifact = null;
        double timeout = Math.Clamp(_settings.TimeoutSeconds, 1.0, 120.0);
        try
        {
            if (!target.VersionSupported)
            {
                result = new EngineResult
                {
                    Ok = false,
                    Status = "roblox_unsupported",
                    Error = RobloxCompat.UnsupportedMessage(target.Version)
                };
            }
            else
            {
                // Host-side prepare (compat preprocess + Luau compile) runs outside the
                // veil: Roblox stays playable while the engine resolves the script, and
                // the freeze-frame only covers the short ESC/module-write inject window.
                var prep = await EngineRunner.PrepareAsync(_settings.ResolvePython(), target.Pid, job.Source);
                if (!prep.Ok)
                {
                    result = new EngineResult { Ok = false, Status = prep.Status, Error = prep.Error, Elapsed = prep.Elapsed };
                }
                else
                {
                    artifact = prep.Artifact;
                    StatusDot.Fill = Res("WarningBrush", "#FFD166");
                    StatusText.Text = "EXECUTING";
                    using (InjectVeil.TryShow(target.Pid))
                    {
                        result = await EngineRunner.LaunchArtifactAsync(_settings.ResolvePython(), target.Pid, artifact!, timeout);
                    }
                }
            }
        }
        catch (Exception ex)
        {
            result = new EngineResult { Ok = false, Status = "launcher_error", Error = ex.Message };
        }
        finally
        {
            if (!string.IsNullOrEmpty(artifact))
            {
                try { File.Delete(artifact!); } catch { /* temp cleanup is best effort */ }
            }
        }
        ApplyLaunchResult(tab, result, target, job.Label, job.Auto);
        UpdateRunButton();
    }

    private void ApplyLaunchResult(ScriptTab tab, EngineResult r, PlanetInfo? target, string label, bool auto = false)
    {
        string kind = r.Ok ? (r.Status == "running" ? "warn" : "ok") : "error";
        string headline = HeadlineFor(r);
        string badge = BadgeText(r.Status);
        if (!tab.IsClosed)
            tab.ApplyResult(r, target, label, badge, headline);

        if (target != null && r.Status != "not_injected")
        {
            target.Ready = r.Ok;
            if (r.PoolLeft.HasValue) target.PoolLeft = r.PoolLeft;
            if (r.Status == "no_target") target.PoolLeft = 0;
            target.Error = r.Ok ? "" : (r.Status == "roblox_unsupported" && !string.IsNullOrWhiteSpace(r.Error)
                ? r.Error!
                : ShortError(r));
            if (ReferenceEquals(target, _active)) UpdateTargetUi();
            DockList.Items.Refresh();
        }

        string poolPart = r.PoolLeft.HasValue ? $" · pool {r.PoolLeft.Value}" : "";
        string labelPart = string.IsNullOrWhiteSpace(label) ? "" : $" · {label}";
        string message = r.Ok
            ? (r.Status == "running" ? "Started · still running after timeout" : $"Injected in {FmtElapsed(r.Elapsed)}s") + poolPart + labelPart
            : $"Launch failed · {headline}{labelPart}";

        RecordTelemetry(new TelemetryEntry
        {
            Status = auto ? "auto" : r.Status,
            Kind = kind,
            Message = auto ? "auto · " + message : message,
            Target = r.Target ?? (target != null ? "PID " + target.Pid : null),
            Elapsed = r.Elapsed > 0 ? r.Elapsed : null,
            PoolLeft = r.PoolLeft
        });

        if (auto)
        {
            string autoDetail = r.Ok
                ? (r.Status == "running" ? "Started · still running after timeout" : $"Injected in {FmtElapsed(r.Elapsed)}s") + poolPart
                : headline + (string.IsNullOrWhiteSpace(r.Error) ? "" : " · " + r.Error);
            _autoActiveJob = null;
            _auto.ApplyResult(r.Ok, label, autoDetail);
            UpdateAutoUi();
            Toast(r.Ok ? $"Auto-Execute · {label} · {headline}" : $"Auto-Execute failed · {headline} · {label}", error: !r.Ok);
            return;
        }

        string toast = r.Ok ? $"Launch OK · {headline}{poolPart}" : $"Launch failed · {headline}";
        if (!string.IsNullOrWhiteSpace(labelPart)) toast += labelPart;
        if (r.WindowRestored) toast += " · window restored";
        Toast(toast, error: !r.Ok);
    }

    private static string BadgeText(string status) => status.ToLowerInvariant() switch
    {
        "ok" => "OK",
        "running" => "RUNNING",
        "roblox_unsupported" => "UNSUPPORTED",
        "no_target" => "NO TARGET",
        "script_error" => "SCRIPT ERR",
        "compile_error" => "COMPILE ERR",
        "compat_error" => "FETCH ERR",
        "not_started" => "NOT STARTED",
        "roblox_not_ready" => "NOT READY",
        "timeout" => "TIMEOUT",
        "engine_crash" => "NO JSON",
        "python_missing" => "NO PYTHON",
        "executor_error" => "ENGINE ERR",
        "artifact_error" => "ARTIFACT ERR",
        "restore_failed" => "RESTORE ERR",
        "launcher_error" => "LAUNCH ERR",
        "not_injected" => "NOT INJECTED",
        _ => status.Length > 12 ? status[..12].ToUpperInvariant() : status.ToUpperInvariant()
    };

    private static string FmtElapsed(double elapsed) => elapsed.ToString("0.00", CultureInfo.InvariantCulture);

    private static string HeadlineFor(EngineResult r)
    {
        switch (r.Status)
        {
            case "ok": return $"Injected in {FmtElapsed(r.Elapsed)}s";
            case "running": return $"Started in {FmtElapsed(r.Elapsed)}s · still running";
            case "roblox_unsupported": return "Roblox build not supported - open the Haumea Loader to update";
            case "compile_error": return "Luau compile failed";
            case "compat_error": return "HTTP fetch failed on host";
            case "script_error": return "Script raised an error in Roblox";
            case "no_target":
                return r.Target == null && (r.Error ?? "").StartsWith("No Roblox", StringComparison.Ordinal)
                    ? "No Roblox target docked"
                    : "No fresh injection targets left";
            case "not_started": return "Script marker never appeared";
            case "roblox_not_ready": return "Roblox CoreGui not ready";
            case "timeout": return "Engine process timed out";
            case "engine_crash": return "Engine returned no JSON";
            case "python_missing": return "Python runtime missing";
            case "executor_error": return "Engine error";
            case "artifact_error": return "Artifact missing";
            case "launcher_error": return "Launcher failed";
            case "restore_failed": return "CoreGui restore failed";
            case "not_injected": return "Run Inject first";
            default: return r.Ok ? "Launch finished" : "Launch failed";
        }
    }

    private static string ShortError(EngineResult r) => r.Status.ToLowerInvariant() switch
    {
        "roblox_unsupported" => "ROBLOX UNSUPPORTED",
        "no_target" => "POOL EMPTY",
        "script_error" => "SCRIPT ERROR",
        "compile_error" => "COMPILE ERROR",
        "compat_error" => "FETCH ERROR",
        "not_started" => "NOT STARTED",
        "roblox_not_ready" => "NOT READY",
        "timeout" => "TIMEOUT",
        "engine_crash" => "ENGINE CRASH",
        "python_missing" => "NO PYTHON",
        "restore_failed" => "RESTORE ERR",
        "not_injected" => "NOT INJECTED",
        _ => "FAULT"
    };

    // ---------- Inject / Auto Inject ----------

    private async void InjectBtn_Click(object sender, RoutedEventArgs e)
    {
        if (!_licensed || !RevalidateLicense())
        {
            Toast("License key required - Haumea is locked.", error: true);
            return;
        }
        if (_injectBusy) return;
        if (_active == null) RefreshDock();
        if (_active == null)
        {
            Toast("No Roblox instance docked - open Dock and scan for Roblox.", error: true);
            UpdateInjectButton();
            UpdateRunButton();
            return;
        }
        var target = _active;
        if (!target.VersionSupported)
        {
            Toast(RobloxCompat.UnsupportedMessage(target.Version), error: true);
            UpdateInjectButton();
            UpdateRunButton();
            return;
        }
        if (IsTargetInjected(target))
        {
            UpdateInjectButton();
            UpdateRunButton();
            return;
        }
        if (_busy || _launchQueue.Count > 0)
        {
            Toast("A launch is already running - wait for it to finish before injecting.", error: true);
            return;
        }
        _autoInjectFailed.Remove(target.Pid);
        await RunInjectAsync(target, auto: false);
    }

    private async Task RunInjectAsync(PlanetInfo target, bool auto)
    {
        if (_injectBusy) return;
        if (_busy || _launchQueue.Count > 0)
        {
            if (!auto) Toast("A launch is already running - wait for it to finish before injecting.", error: true);
            return;
        }
        if (!target.VersionSupported)
        {
            var blocked = new InjectResult
            {
                Ok = false,
                Status = "roblox_unsupported",
                Error = RobloxCompat.UnsupportedMessage(target.Version)
            };
            ApplyInjectResult(target, blocked, auto);
            UpdateTitleStatus();
            UpdateInjectButton();
            UpdateRunButton();
            return;
        }
        _injectBusy = true;
        UpdateInjectButton();
        UpdateRunButton();
        if (!_busy)
        {
            StatusDot.Fill = Res("WarningBrush", "#E8BD6B");
            StatusText.Text = "INJECTING";
        }
        if (auto) Toast($"Auto Inject - injecting into PID {target.Pid}…");

        InjectResult result;
        using (InjectVeil.TryShow(target.Pid))
        {
            try
            {
                double timeout = Math.Clamp(_settings.TimeoutSeconds, 1.0, 120.0);
                result = await EngineRunner.InjectAsync(_settings.ResolvePython(), target.Pid, timeout);
            }
            catch (Exception ex)
            {
                result = new InjectResult { Ok = false, Status = "launcher_error", Error = ex.Message };
            }
        }

        _injectBusy = false;
        ApplyInjectResult(target, result, auto);
        UpdateTitleStatus();
        UpdateInjectButton();
        UpdateRunButton();
    }

    private void ApplyInjectResult(PlanetInfo target, InjectResult r, bool auto = false)
    {
        if (r.Ok)
        {
            _injectedPids.Add(target.Pid);
            _autoInjectFailed.Remove(target.Pid);
        }
        else if (auto)
        {
            _autoInjectFailed.Add(target.Pid);
        }
        target.Ready = r.Ok;
        if (r.PoolLeft.HasValue) target.PoolLeft = r.PoolLeft;
        if (r.Status == "no_target") target.PoolLeft = 0;
        target.Error = r.Ok ? "" : (r.Status == "roblox_unsupported" && !string.IsNullOrWhiteSpace(r.Error)
            ? r.Error!
            : ShortInjectError(r));
        if (ReferenceEquals(target, _active)) UpdateTargetUi();
        DockList.Items.Refresh();

        string poolPart = r.PoolLeft.HasValue ? $" · pool {r.PoolLeft.Value}" : "";
        string headline = InjectHeadlineFor(r);
        string prefix = auto ? "Auto Inject" : "Inject";
        string message = r.Ok
            ? $"{prefix} OK - injected in {FmtElapsed(r.Elapsed)}s{poolPart} · {target.Title}"
            : $"{prefix} failed - {headline}{(string.IsNullOrWhiteSpace(r.Error) ? "" : ": " + r.Error)}";
        RecordTelemetry(new TelemetryEntry
        {
            Status = "inject",
            Kind = r.Ok ? "ok" : "error",
            Message = message,
            Target = "PID " + target.Pid,
            Elapsed = r.Elapsed > 0 ? r.Elapsed : null,
            PoolLeft = r.PoolLeft
        });

        if (r.Ok)
        {
            Toast($"{prefix} OK - PID {target.Pid} unlocked{poolPart}");
        }
        else
        {
            string detail = string.IsNullOrWhiteSpace(r.Error) ? "" : " · " + r.Error!.Split('\n')[0];
            Toast($"{prefix} failed - {headline}{detail}", error: true);
        }
    }

    private static string InjectHeadlineFor(InjectResult r) => r.Status switch
    {
        "injected" => $"Injected in {FmtElapsed(r.Elapsed)}s",
        "roblox_unsupported" => "Roblox build not supported - open the Haumea Loader to update",
        "attach_failed" => "Could not open the Roblox process",
        "roblox_not_ready" => "Roblox CoreGui not ready",
        "no_target" => "No fresh injection targets left - restart Roblox",
        "compile_error" => "Bootstrap compile failed",
        "restore_failed" => "CoreGui restore failed",
        "script_error" => "Bootstrap raised an error in Roblox",
        "timeout" => "Injection timed out",
        "not_started" => "Injection marker never appeared",
        "executor_error" => "Injector error",
        "engine_crash" => "Engine returned no JSON",
        "python_missing" => "Python runtime missing",
        "launcher_error" => "Injector failed",
        _ => r.Ok ? "Injected" : "Injection failed"
    };

    private static string ShortInjectError(InjectResult r) => r.Status switch
    {
        "roblox_unsupported" => "ROBLOX UNSUPPORTED",
        "no_target" => "POOL EMPTY",
        "attach_failed" => "ATTACH ERR",
        "roblox_not_ready" => "NOT READY",
        "compile_error" => "COMPILE ERR",
        "restore_failed" => "RESTORE ERR",
        "script_error" => "SCRIPT ERROR",
        "timeout" => "TIMEOUT",
        "not_started" => "NOT STARTED",
        "python_missing" => "NO PYTHON",
        "engine_crash" => "ENGINE CRASH",
        _ => "INJECT ERR"
    };

    // ---------- Auto-Execute ----------

    private void InitializeAutoExecute()
    {
        _autoUiInit = false;
        double interval = _settings.ClampAutoInterval();
        _auto.Configure(_settings.AutoExecuteEnabled, interval);
        AutoToggle.IsChecked = _settings.AutoExecuteEnabled;
        AutoOnAttachBox.IsChecked = _settings.AutoExecuteOnAttach;
        AutoIntervalBox.Text = interval.ToString("0.#", CultureInfo.InvariantCulture);
        AutoIntervalHint.Text = "Allowed range: 1 to 120 seconds.";
        AutoIntervalHint.Foreground = Res("TextMuted", "#7C879B");
        PopulateAutoScripts();
        _autoClock.Restart();
        _autoUiInit = true;
        if (_auto.Enabled && _settings.AutoExecuteOnAttach && _active != null && _autoActiveJob == null)
        {
            _auto.RequestImmediate();
        }
        UpdateAutoUi();
    }

    private void PopulateAutoScripts()
    {
        if (AutoScriptCombo == null) return;
        _autoPopulating = true;
        try
        {
            AutoScriptCombo.Items.Clear();
            AutoScriptCombo.Items.Add(new ComboBoxItem { Content = "Active Orbit tab", Tag = "", ToolTip = "Follow whichever tab is active in Orbit" });
            var items = BeltList?.ItemsSource as List<ScriptItem> ?? new List<ScriptItem>();
            string configured = (_settings.AutoExecuteScript ?? "").Trim();
            int selected = 0;
            int index = 1;
            foreach (var item in items)
            {
                AutoScriptCombo.Items.Add(new ComboBoxItem { Content = item.Name, Tag = item.Path, ToolTip = item.Path });
                if (configured.Length > 0 && PathEquals(item.Path, configured)) selected = index;
                index++;
            }
            if (configured.Length > 0 && selected == 0)
            {
                AutoScriptCombo.Items.Add(new ComboBoxItem
                {
                    Content = Path.GetFileName(configured) + " (missing)",
                    Tag = configured,
                    ToolTip = configured
                });
                selected = index;
            }
            AutoScriptCombo.SelectedIndex = selected;
            UpdateAutoScriptHint();
        }
        finally
        {
            _autoPopulating = false;
        }
    }

    private void UpdateAutoScriptHint()
    {
        if (AutoScriptHint == null) return;
        string configured = (_settings.AutoExecuteScript ?? "").Trim();
        if (configured.Length == 0)
        {
            string activeName = _activeTab?.DisplayTitle ?? "none";
            AutoScriptHint.Text = $"Follows the active Orbit tab (currently {activeName}).";
            AutoScriptHint.Foreground = Res("TextMuted", "#7C879B");
            return;
        }
        if (ResolveAutoScriptPath(configured) == null)
        {
            AutoScriptHint.Text = "Saved script not found: " + Path.GetFileName(configured) + ". Pick another script or switch back to the active Orbit tab.";
            AutoScriptHint.Foreground = Res("WarningBrush", "#E8BD6B");
            return;
        }
        AutoScriptHint.Text = $"Runs {Path.GetFileName(configured)} from the Kuiper belt on every cycle.";
        AutoScriptHint.Foreground = Res("TextMuted", "#7C879B");
    }

    private string? ResolveAutoScriptPath(string configured)
    {
        if (string.IsNullOrWhiteSpace(configured)) return null;
        try
        {
            if (File.Exists(configured)) return Path.GetFullPath(configured);
            string candidate = Path.Combine(HaumeaPaths.ScriptsDir, Path.GetFileName(configured));
            if (File.Exists(candidate)) return candidate;
        }
        catch
        {
            // Fall through: an invalid path is reported as missing.
        }
        return null;
    }

    private void AutoScriptCombo_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_autoPopulating || !_autoUiInit) return;
        if (AutoScriptCombo.SelectedItem is not ComboBoxItem item || item.Tag is not string path) return;
        _settings.AutoExecuteScript = path;
        _settings.Save();
        UpdateAutoScriptHint();
        Toast(path.Length == 0 ? "Auto-Execute follows the active Orbit tab" : "Auto-Execute script: " + Path.GetFileName(path));
    }

    private void AutoUseActiveBtn_Click(object sender, RoutedEventArgs e)
    {
        if (AutoScriptCombo.SelectedIndex == 0)
        {
            UpdateAutoScriptHint();
            Toast("Auto-Execute already follows the active Orbit tab");
            return;
        }
        AutoScriptCombo.SelectedIndex = 0;
    }

    private double ReadAutoInterval()
    {
        string raw = (AutoIntervalBox.Text ?? "").Trim().Replace(',', '.');
        if (double.TryParse(raw, NumberStyles.Float, CultureInfo.InvariantCulture, out double value))
            return value;
        return double.NaN;
    }

    private void ApplyAutoInterval(double value, bool announce)
    {
        double clamped = AutoExecuteController.ClampInterval(value);
        _auto.Configure(_auto.Enabled, clamped);
        _settings.AutoExecuteIntervalSeconds = clamped;
        _settings.Save();
        _autoClock.Restart();
        AutoIntervalBox.Text = clamped.ToString("0.#", CultureInfo.InvariantCulture);
        bool wasClamped = !double.IsNaN(value) && Math.Abs(clamped - value) > 0.0001;
        AutoIntervalHint.Text = wasClamped
            ? $"Adjusted to {clamped.ToString("0.#", CultureInfo.InvariantCulture)}s (allowed range: 1 to 120 seconds)."
            : $"Interval set to {clamped.ToString("0.#", CultureInfo.InvariantCulture)}s.";
        AutoIntervalHint.Foreground = wasClamped ? Res("WarningBrush", "#E8BD6B") : Res("SuccessBrush", "#5FD3A5");
        UpdateAutoUi();
        if (announce) Toast($"Auto-Execute interval: {clamped.ToString("0.#", CultureInfo.InvariantCulture)}s");
    }

    private void AutoIntervalApplyBtn_Click(object sender, RoutedEventArgs e)
    {
        double value = ReadAutoInterval();
        if (double.IsNaN(value) || double.IsInfinity(value))
        {
            AutoIntervalBox.Text = _auto.IntervalSeconds.ToString("0.#", CultureInfo.InvariantCulture);
            AutoIntervalHint.Text = "Enter a number between 1 and 120.";
            AutoIntervalHint.Foreground = Res("DangerBrush", "#F07A93");
            AutoIntervalBox.Focus();
            AutoIntervalBox.SelectAll();
            return;
        }
        ApplyAutoInterval(value, announce: true);
    }

    private void AutoIntervalBox_KeyDown(object sender, KeyEventArgs e)
    {
        if (e.Key != Key.Enter) return;
        e.Handled = true;
        AutoIntervalApplyBtn_Click(sender, e);
    }

    private void AutoPreset_Click(object sender, RoutedEventArgs e)
    {
        if (sender is FrameworkElement { Tag: string raw }
            && double.TryParse(raw, NumberStyles.Float, CultureInfo.InvariantCulture, out double value))
        {
            ApplyAutoInterval(value, announce: true);
        }
    }

    private void AutoToggle_Changed(object sender, RoutedEventArgs e)
    {
        if (!_autoUiInit) return;
        bool on = AutoToggle.IsChecked == true;
        double interval = ReadAutoInterval();
        if (double.IsNaN(interval) || double.IsInfinity(interval)) interval = _settings.AutoExecuteIntervalSeconds;
        _auto.Configure(on, interval);
        _settings.AutoExecuteEnabled = on;
        _settings.AutoExecuteIntervalSeconds = _auto.IntervalSeconds;
        _settings.Save();
        _autoClock.Restart();
        if (on)
        {
            _auto.RequestImmediate();
            Toast("Auto-Execute on — the first cycle starts immediately");
        }
        else
        {
            Toast("Auto-Execute off");
        }
        UpdateAutoUi();
    }

    private void AutoOnAttach_Changed(object sender, RoutedEventArgs e)
    {
        if (!_autoUiInit) return;
        _settings.AutoExecuteOnAttach = AutoOnAttachBox.IsChecked == true;
        _settings.Save();
        UpdateAutoUi();
    }

    private void AutoRunNowBtn_Click(object sender, RoutedEventArgs e)
    {
        if (!_auto.Enabled)
        {
            Toast("Turn on Auto-Execute first", error: true);
            return;
        }
        if (_autoActiveJob != null)
        {
            Toast("Auto-Execute is already running a cycle");
            return;
        }
        _auto.RequestImmediate();
        _autoClock.Restart();
        UpdateAutoUi();
        Toast(_active == null ? "Auto-Execute is waiting for a docked Roblox target" : "Auto-Execute · starting the next cycle now");
    }

    private void AutoResetBtn_Click(object sender, RoutedEventArgs e)
    {
        _auto.ResetCounters();
        UpdateAutoUi();
        Toast("Auto-Execute counters reset");
    }

    private void AutoChip_MouseDown(object sender, MouseButtonEventArgs e)
    {
        e.Handled = true;
        NavAuto.IsChecked = true;
    }

    private void NotifyTargetAttached()
    {
        if (!_autoUiInit) return;
        // Auto Inject is driven by AutoTimer_Tick so it never races a probe or launch.
        if (!_auto.Enabled || !_settings.AutoExecuteOnAttach || _active == null) return;
        if (_autoActiveJob != null) return;
        _auto.RequestImmediate();
        _autoClock.Restart();
        UpdateAutoUi();
        Toast("Target attached — auto-execute starts now");
    }

    private void AutoTimer_Tick(object? sender, EventArgs e)
    {
        if (!IsLoaded || !_autoUiInit) return;
        var delta = _autoClock.Elapsed;
        _autoClock.Restart();

        if (_active == null && !_busy && !_probeBusy
            && (DateTime.UtcNow - _lastAutoDockScan).TotalMilliseconds > 1500)
        {
            _lastAutoDockScan = DateTime.UtcNow;
            RefreshDock();
        }

        MaybeAutoInject();

        if (!_auto.Enabled) return;
        bool targetBusy = _busy || _probeBusy || _injectBusy || _launchQueue.Count > 0
            || (_active != null && !_active.VersionSupported);
        bool due = _auto.Advance(delta, _licensed, _active != null, targetBusy);
        if (due) _ = StartAutoCycleAsync();
        UpdateAutoUi(lightweight: true);
    }

    private void MaybeAutoInject()
    {
        if (!_injectUiInit || !_licensed || !_settings.AutoInject) return;
        if (_injectBusy || _busy || _probeBusy || _launchQueue.Count > 0) return;
        var target = _active;
        if (target == null || IsTargetInjected(target)) return;
        if (!target.VersionSupported)
        {
            if (_autoInjectFailed.Add(target.Pid))
            {
                target.Error = RobloxCompat.UnsupportedMessage(target.Version);
                if (ReferenceEquals(target, _active)) UpdateTargetUi();
                DockList.Items.Refresh();
                Toast("Auto Inject blocked - Roblox build not supported. Open the Haumea Loader to update.", error: true);
            }
            return;
        }
        if (_autoInjectFailed.Contains(target.Pid)) return;
        _ = RunInjectAsync(target, auto: true);
    }

    private async Task StartAutoCycleAsync()
    {
        try
        {
            UpdateAutoUi();
            string configured = (_settings.AutoExecuteScript ?? "").Trim();
            ScriptTab? tab;
            if (configured.Length > 0)
            {
                string? path = ResolveAutoScriptPath(configured);
                if (path == null)
                {
                    FailAutoCycle(Path.GetFileName(configured), "Saved script not found. Pick another script in Auto-Execute.");
                    return;
                }
                tab = OpenFileInTab(path, selectTab: false, focusEditor: false, showToast: false);
                if (tab == null)
                {
                    FailAutoCycle(Path.GetFileName(configured), "Could not open the selected script file.");
                    return;
                }
            }
            else
            {
                SyncActiveTabFromEditor();
                tab = _activeTab;
                if (tab == null)
                {
                    FailAutoCycle("(no script)", "No script selected. Open a script in Orbit or pick a saved script.");
                    return;
                }
            }

            string label = tab.DisplayTitle;
            if (tab.IsClosed || tab.IsRunActive)
            {
                FailAutoCycle(label, label + " is already queued or running.");
                return;
            }
            if (!_licensed || !RevalidateLicense())
            {
                FailAutoCycle(label, "License key required — Haumea is locked.");
                return;
            }
            if (string.IsNullOrWhiteSpace(tab.Content))
            {
                FailAutoCycle(label, label + " is empty.");
                return;
            }
            if (_active == null) RefreshDock();
            if (_active == null)
            {
                FailAutoCycle(label, "No Roblox instance docked.");
                return;
            }
            if (!_active.VersionSupported)
            {
                FailAutoCycle(label, "Roblox build not supported by this Haumea build. Open the Haumea Loader to update.");
                return;
            }
            if (_injectBusy)
            {
                FailAutoCycle(label, "Inject is running - waiting for it to finish.");
                return;
            }
            if (!IsTargetInjected(_active))
            {
                FailAutoCycle(label, "Run Inject first to unlock Execute for this Roblox process.");
                return;
            }

            // Snapshot into a detached tab so the scheduler never hijacks the
            // workspace tab's run badge or blocks manual runs of that tab.
            var snapshot = new ScriptTab(label, tab.Content);
            var job = new PendingLaunch(snapshot, tab.Content, label, _active, auto: true);
            _autoActiveJob = job;
            snapshot.MarkQueued(label);
            _launchQueue.Enqueue(job);
            if (!_busy) await PumpLaunchQueueAsync();
        }
        catch (Exception ex)
        {
            if (_autoActiveJob != null) _autoActiveJob = null;
            FailAutoCycle(_auto.LastScript.Length > 0 ? _auto.LastScript : "(auto)", "Auto-execute error: " + ex.Message);
        }
    }

    private void FailAutoCycle(string label, string reason)
    {
        _autoActiveJob = null;
        _auto.ApplyResult(false, label, reason);
        RecordTelemetry(new TelemetryEntry
        {
            Status = "auto",
            Kind = "error",
            Message = "auto · " + reason + (string.IsNullOrWhiteSpace(label) ? "" : " · " + label),
            Target = _active != null ? "PID " + _active.Pid : null
        });
        UpdateAutoUi();
    }

    private void UpdateAutoUi(bool lightweight = false)
    {
        if (AutoStateText == null || AutoChip == null || _auto == null) return;
        bool enabled = _auto.Enabled;
        string headline = _auto.StateHeadline();
        Brush stateBrush = !enabled ? Res("TextMuted", "#7C879B")
            : _auto.State == AutoRunState.Running ? Res("WarningBrush", "#E8BD6B")
            : _auto.State is AutoRunState.PausedLocked or AutoRunState.PausedNoTarget ? Res("WarningBrush", "#E8BD6B")
            : Res("SuccessBrush", "#5FD3A5");
        AutoStateText.Text = headline;
        AutoStateText.Foreground = stateBrush;
        AutoStateDetailText.Text = _auto.StateDetail(_active != null, _licensed);
        AutoProgress.Value = enabled ? (_auto.State == AutoRunState.Running ? 1 : _auto.Progress) : 0;

        string countdown;
        if (!enabled) countdown = "Idle";
        else if (_auto.State == AutoRunState.Running) countdown = "Executing…";
        else if (_auto.State == AutoRunState.PausedLocked) countdown = "Paused · locked";
        else if (_auto.State == AutoRunState.PausedNoTarget) countdown = "Paused · no target";
        else countdown = $"Next run in {_auto.SecondsToNext.ToString("0.0", CultureInfo.InvariantCulture)}s · every {_auto.IntervalSeconds.ToString("0.#", CultureInfo.InvariantCulture)}s";
        AutoCountdownText.Text = countdown;

        AutoChip.Visibility = enabled ? Visibility.Visible : Visibility.Collapsed;
        if (enabled)
        {
            string chipText = _auto.State == AutoRunState.Running ? "AUTO · RUNNING"
                : _auto.State is AutoRunState.PausedLocked or AutoRunState.PausedNoTarget ? "AUTO · PAUSED"
                : $"AUTO · {_auto.SecondsToNext.ToString("0.0", CultureInfo.InvariantCulture)}s";
            AutoChipText.Text = chipText;
            AutoChipDot.Fill = _auto.State == AutoRunState.Waiting ? Res("SuccessBrush", "#5FD3A5") : Res("WarningBrush", "#E8BD6B");
            AutoChip.BorderBrush = _auto.State == AutoRunState.Running ? Res("WarningSoftBrush", "#66E8BD6B") : Res("PanelBorderBrush", "#FF2C3647");
        }

        if (lightweight) return;
        AutoRunsText.Text = _auto.Runs.ToString(CultureInfo.InvariantCulture);
        AutoOkText.Text = _auto.Succeeded.ToString(CultureInfo.InvariantCulture);
        AutoFailText.Text = _auto.Failed.ToString(CultureInfo.InvariantCulture);
        AutoLastRunText.Text = _auto.LastRunAt.HasValue
            ? "Last run " + _auto.LastRunAt.Value.ToString("HH:mm:ss", CultureInfo.InvariantCulture)
            : "No runs yet";
        AutoLastScriptText.Text = string.IsNullOrEmpty(_auto.LastScript) ? "No script launched yet" : _auto.LastScript;
        AutoLastMessageText.Text = _auto.LastMessage;
    }

    // ---------- Multi-Accounts / Multi-Roblox ----------

    private bool _multiRefreshingScripts;

    private void InitializeMultiAccounts()
    {
        MultiList.ItemsSource = _multiItems;
        _multiUiInit = false;

        string savedPlace = (_settings.MultiPlaceId ?? "").Trim();
        if (!RobloxAuthService.TryParsePlaceId(savedPlace, out long parsedPlace))
        {
            parsedPlace = RobloxAuthService.DefaultPlaceId;
            savedPlace = parsedPlace.ToString(CultureInfo.InvariantCulture);
            _settings.MultiPlaceId = savedPlace;
            _settings.Save();
        }
        _multiPlaceInit = true;
        try { MultiPlaceBox.Text = parsedPlace.ToString(CultureInfo.InvariantCulture); }
        finally { _multiPlaceInit = false; }
        UpdateMultiPlaceTooltip(parsedPlace);

        try
        {
            foreach (var account in _robloxStore.LoadAll())
                AddMultiItem(account);
        }
        catch (Exception ex)
        {
            Toast("Could not load Roblox accounts: " + ex.Message, error: true);
        }

        bool held = _multiGuard.Acquire();
        _multiUiInit = true;
        RefreshMultiScripts();
        UpdateMultiGuardUi(held);
        UpdateMultiSummary();
    }

    private RobloxAccountItem AddMultiItem(RobloxAccount account)
    {
        var item = new RobloxAccountItem(account);
        item.PropertyChanged += MultiItem_PropertyChanged;
        _multiItems.Add(item);
        return item;
    }

    private void MultiItem_PropertyChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (sender is not RobloxAccountItem) return;
        if (e.PropertyName == nameof(RobloxAccountItem.SelectedScriptPath))
        {
            if (!_multiRefreshingScripts) SaveMultiStore(silent: true);
        }
        else if (e.PropertyName == nameof(RobloxAccountItem.State))
        {
            UpdateMultiSummary();
        }
    }

    private bool SaveMultiStore(bool silent = false)
    {
        bool ok = _robloxStore.SaveAll(_multiItems.Select(i => i.Account));
        if (!ok && !silent) Toast("Could not save Roblox accounts to disk.", error: true);
        return ok;
    }

    private void UpdateMultiGuardUi(bool? heldOverride = null)
    {
        if (MultiGuardText == null || MultiGuardDot == null) return;
        bool held = heldOverride ?? _multiGuard.IsHeld;
        MultiGuardText.Text = held ? "MULTI-INSTANCE GUARD ACTIVE" : "MULTI-INSTANCE GUARD OFF";
        MultiGuardText.Foreground = held ? Res("SuccessBrush", "#6EE7B7") : Res("WarningBrush", "#E8BD6B");
        MultiGuardDot.Fill = held ? Res("SuccessBrush", "#6EE7B7") : Res("WarningBrush", "#E8BD6B");
        MultiGuardText.ToolTip = held
            ? "Haumea holds the ROBLOX_singletonEvent mutex so several Roblox players can run side by side."
            : "The multi-instance mutex is not held yet; launching an account tries again.";
    }

    private void UpdateMultiSummary()
    {
        if (MultiSummaryText == null || MultiEmpty == null) return;
        int total = _multiItems.Count;
        int running = _multiItems.Count(i => i.State == MultiInstanceState.Running);
        int launching = _multiItems.Count(i => i.State == MultiInstanceState.Launching);
        int fault = _multiItems.Count(i => i.State == MultiInstanceState.Fault);
        if (total == 0)
        {
            MultiSummaryText.Text = "No Roblox accounts yet";
        }
        else
        {
            var parts = new List<string> { total == 1 ? "1 account" : total + " accounts" };
            parts.Add(running == 1 ? "1 running" : running + " running");
            if (launching > 0) parts.Add(launching == 1 ? "1 launching" : launching + " launching");
            if (fault > 0) parts.Add(fault == 1 ? "1 fault" : fault + " faults");
            int offline = total - running - launching - fault;
            if (offline > 0) parts.Add(offline == 1 ? "1 offline" : offline + " offline");
            MultiSummaryText.Text = string.Join(" · ", parts);
        }
        MultiEmpty.Visibility = total == 0 ? Visibility.Visible : Visibility.Collapsed;
    }

    private void RefreshMultiScripts()
    {
        if (MultiList == null) return;
        var belt = BeltList?.ItemsSource as List<ScriptItem> ?? new List<ScriptItem>();
        var choices = belt.Select(i => new MultiScriptChoice { Name = i.Name, Path = i.Path, Meta = i.Meta }).ToList();
        bool changed = false;
        _multiRefreshingScripts = true;
        try
        {
            foreach (var item in _multiItems)
            {
                string before = item.SelectedScriptPath;
                item.SetScripts(choices);
                if (!string.Equals(before, item.SelectedScriptPath, StringComparison.Ordinal)) changed = true;
            }
        }
        finally
        {
            _multiRefreshingScripts = false;
        }
        if (changed && _multiUiInit) SaveMultiStore(silent: true);
        UpdateMultiSummary();
    }

    private void UpdateMultiPlaceTooltip(long placeId)
    {
        if (MultiPlaceBox == null) return;
        MultiPlaceBox.ToolTip = $"Roblox place joined when launching: {placeId}";
    }

    private void MultiPlaceBox_TextChanged(object sender, TextChangedEventArgs e)
    {
        if (_multiPlaceInit || !_multiUiInit || MultiPlaceBox == null) return;
        string raw = (MultiPlaceBox.Text ?? "").Trim();
        if (RobloxAuthService.TryParsePlaceId(raw, out long placeId))
        {
            string normalized = placeId.ToString(CultureInfo.InvariantCulture);
            if (!string.Equals(_settings.MultiPlaceId, normalized, StringComparison.Ordinal))
            {
                _settings.MultiPlaceId = normalized;
                _settings.Save();
            }
            UpdateMultiPlaceTooltip(placeId);
        }
        else
        {
            MultiPlaceBox.ToolTip = "Enter a numeric Roblox place ID or a roblox.com/games link.";
        }
    }

    private bool TryResolveMultiPlaceId(out long placeId)
    {
        string raw = (MultiPlaceBox?.Text ?? "").Trim();
        if (raw.Length == 0)
        {
            placeId = RobloxAuthService.DefaultPlaceId;
            return true;
        }
        return RobloxAuthService.TryParsePlaceId(raw, out placeId);
    }

    private void MultiAddAccount_Click(object sender, RoutedEventArgs e)
    {
        if (!_licensed || !RevalidateLicense())
        {
            Toast("License key required — Haumea is locked.", error: true);
            return;
        }
        var login = new Views.RobloxLoginWindow { Owner = this };
        bool? ok = login.ShowDialog();
        var result = login.Result;
        if (ok != true || result == null) return;
        UpsertRobloxAccount(result);
    }

    // Links a validated Roblox session to the Multi-Accounts list. Shared by the
    // login window flow and the self-test.
    private RobloxAccountItem UpsertRobloxAccount(Views.RobloxLoginResult result)
    {
        string now = DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ", CultureInfo.InvariantCulture);
        var existing = _multiItems.FirstOrDefault(i => i.UserId == result.Identity.UserId);
        RobloxAccountItem item;
        bool added = existing == null;
        if (existing != null)
        {
            item = existing;
            var account = item.Account;
            account.Username = result.Identity.Username;
            account.DisplayName = result.Identity.DisplayName;
            account.Cookie = result.Cookie;
            item.ReplaceAccount(account);
        }
        else
        {
            var account = new RobloxAccount
            {
                Id = Guid.NewGuid().ToString(),
                UserId = result.Identity.UserId,
                Username = result.Identity.Username,
                DisplayName = result.Identity.DisplayName,
                Cookie = result.Cookie,
                AddedAt = now
            };
            item = AddMultiItem(account);
        }
        SaveMultiStore();
        RefreshMultiScripts();
        UpdateMultiSummary();
        RecordTelemetry(new TelemetryEntry
        {
            Status = "multi",
            Kind = "info",
            Message = (added ? "Account linked" : "Session refreshed") + $" · @{result.Identity.Username}",
            Target = "User " + result.Identity.UserId.ToString(CultureInfo.InvariantCulture)
        });
        Toast((added ? "Added @" : "Refreshed session for @") + result.Identity.Username);
        return item;
    }

    private static HashSet<int> RobloxProcessIds()
    {
        var set = new HashSet<int>();
        Process[] procs;
        try { procs = Process.GetProcessesByName("RobloxPlayerBeta"); }
        catch { return set; }
        foreach (var p in procs)
        {
            set.Add(p.Id);
            p.Dispose();
        }
        return set;
    }

    private async void MultiLaunch_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not FrameworkElement { DataContext: RobloxAccountItem item }) return;
        if (!item.CanLaunch) return;
        if (!_licensed || !RevalidateLicense())
        {
            Toast("License key required — Haumea is locked.", error: true);
            return;
        }
        if (!TryResolveMultiPlaceId(out long placeId))
        {
            Toast("Enter a valid Roblox place ID or link (for example 920587237).", error: true);
            return;
        }
        if (!_multiGuard.Acquire())
        {
            UpdateMultiGuardUi(false);
            item.SetFault("Could not hold the multi-instance mutex (ROBLOX_singletonEvent).");
            Toast("Multi-instance guard unavailable — close other Roblox launchers and try again.", error: true);
            return;
        }
        UpdateMultiGuardUi(true);

        string cookie = item.Account.Cookie;
        if (string.IsNullOrWhiteSpace(cookie))
        {
            item.SetFault("No saved Roblox session. Add this account again to sign in.");
            Toast($"No saved session for @{item.Username} — add the account again.", error: true);
            return;
        }

        item.SetLastResult(true, "", warn: false);
        item.SetLaunching();
        UpdateMultiSummary();

        try
        {
            var ticket = await _robloxAuth.GetAuthTicketAsync(cookie);
            if (ticket.Ticket == null)
            {
                string error = ticket.Error ?? "Could not fetch the Roblox auth ticket.";
                item.SetFault(error);
                UpdateMultiSummary();
                RecordTelemetry(new TelemetryEntry
                {
                    Status = "multi",
                    Kind = "error",
                    Message = $"multi · @{item.Username} · {error}",
                    Target = "User " + item.UserId.ToString(CultureInfo.InvariantCulture)
                });
                Toast($"@{item.Username} · {error}", error: true);
                return;
            }

            var existing = RobloxProcessIds();
            var started = RobloxAuthService.StartRoblox(RobloxAuthService.BuildLaunchUri(ticket.Ticket, placeId));
            if (!started.Ok)
            {
                string error = started.Error ?? "Could not open Roblox.";
                item.SetFault(error);
                UpdateMultiSummary();
                RecordTelemetry(new TelemetryEntry
                {
                    Status = "multi",
                    Kind = "error",
                    Message = $"multi · @{item.Username} · {error}",
                    Target = "User " + item.UserId.ToString(CultureInfo.InvariantCulture)
                });
                Toast($"@{item.Username} · {error}", error: true);
                return;
            }

            item.Account.LastUsedAt = DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ", CultureInfo.InvariantCulture);
            SaveMultiStore(silent: true);
            _pendingRoblox.Add(new PendingRobloxBinding(item, existing, DateTime.UtcNow.AddSeconds(45)));
            RecordTelemetry(new TelemetryEntry
            {
                Status = "multi",
                Kind = "info",
                Message = $"multi · launch requested · @{item.Username} · place {placeId}",
                Target = "User " + item.UserId.ToString(CultureInfo.InvariantCulture)
            });
            Toast($"Opening Roblox for @{item.Username}…");
            _ = Dispatcher.BeginInvoke(DispatcherPriority.Background, new Action(() => ScanMultiInstances(userInitiated: false)));
        }
        catch (Exception ex)
        {
            item.SetFault("Launch error: " + ex.Message);
            UpdateMultiSummary();
            Toast($"@{item.Username} · launch error: {ex.Message}", error: true);
        }
    }

    private void MultiScanBtn_Click(object sender, RoutedEventArgs e) => ScanMultiInstances(userInitiated: true);

    private void ScanMultiInstances(bool userInitiated)
    {
        if (MultiList == null) return;
        bool changed = false;
        var pids = RobloxProcessIds();

        // Instances that were closed outside Haumea go back to offline.
        foreach (var item in _multiItems)
        {
            if (item.Pid <= 0) continue;
            if (pids.Contains(item.Pid)) continue;
            int oldPid = item.Pid;
            item.SetOffline();
            RecordTelemetry(new TelemetryEntry
            {
                Status = "multi",
                Kind = "info",
                Message = $"Instance closed · @{item.Username} · PID {oldPid}",
                Target = "PID " + oldPid
            });
            changed = true;
        }

        // Pending launches that never produced a new Roblox process expire.
        for (int i = _pendingRoblox.Count - 1; i >= 0; i--)
        {
            var pending = _pendingRoblox[i];
            if (!_multiItems.Contains(pending.Item) || pending.Item.State != MultiInstanceState.Launching)
            {
                _pendingRoblox.RemoveAt(i);
                continue;
            }
            if (DateTime.UtcNow > pending.Deadline)
            {
                _pendingRoblox.RemoveAt(i);
                pending.Item.SetFault("Roblox did not start a new instance in time. Check that Roblox is installed and try again.");
                RecordTelemetry(new TelemetryEntry
                {
                    Status = "multi",
                    Kind = "error",
                    Message = $"multi · @{pending.Item.Username} · launch timed out",
                    Target = "User " + pending.Item.UserId.ToString(CultureInfo.InvariantCulture)
                });
                Toast($"@{pending.Item.Username} · Roblox did not open in time", error: true);
                changed = true;
            }
        }

        // New Roblox processes are claimed by the oldest pending launch first.
        for (int i = 0; i < _pendingRoblox.Count; )
        {
            var pending = _pendingRoblox[i];
            int? claimed = null;
            foreach (int pid in pids.OrderBy(p => p))
            {
                if (pending.ExistingPids.Contains(pid)) continue;
                if (_multiItems.Any(x => x.Pid == pid)) continue;
                claimed = pid;
                break;
            }
            if (claimed == null)
            {
                i++;
                continue;
            }
            int assignedPid = claimed.Value;
            _pendingRoblox.RemoveAt(i);
            pending.Item.SetRunning(assignedPid);
            pending.Item.Account.LastUsedAt = DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ", CultureInfo.InvariantCulture);
            SaveMultiStore(silent: true);
            RecordTelemetry(new TelemetryEntry
            {
                Status = "multi",
                Kind = "ok",
                Message = $"Instance ready · @{pending.Item.Username}",
                Target = "PID " + assignedPid
            });
            Toast($"@{pending.Item.Username} · Roblox ready on PID {assignedPid}");
            changed = true;
        }

        if (changed) UpdateMultiSummary();
        if (userInitiated)
        {
            if (!_multiGuard.IsHeld && _multiGuard.Acquire()) UpdateMultiGuardUi(true);
            UpdateMultiSummary();
            int running = _multiItems.Count(i => i.State == MultiInstanceState.Running);
            int launching = _multiItems.Count(i => i.State == MultiInstanceState.Launching);
            string msg = _multiItems.Count == 0
                ? "No Roblox accounts yet"
                : launching > 0
                    ? $"Scan complete · {running} running · {launching} launching"
                    : $"Scan complete · {running} of {_multiItems.Count} running";
            Toast(msg);
        }
    }

    private async void MultiExecute_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not FrameworkElement { DataContext: RobloxAccountItem item }) return;
        if (!item.CanExecute) return;
        if (!_licensed || !RevalidateLicense())
        {
            Toast("License key required — Haumea is locked.", error: true);
            return;
        }
        string path = item.SelectedScriptPath;
        if (string.IsNullOrWhiteSpace(path) || !File.Exists(path))
        {
            item.SetLastResult(false, "Selected script file was not found.");
            Toast($"@{item.Username} · script file not found", error: true);
            RefreshBelt();
            return;
        }
        if (item.Pid <= 0 || !RobloxProcessIds().Contains(item.Pid))
        {
            int deadPid = item.Pid;
            item.SetOffline();
            UpdateMultiSummary();
            Toast($"@{item.Username} · Roblox instance is no longer running", error: true);
            if (deadPid > 0)
            {
                RecordTelemetry(new TelemetryEntry
                {
                    Status = "multi",
                    Kind = "info",
                    Message = $"Instance closed · @{item.Username} · PID {deadPid}",
                    Target = "PID " + deadPid
                });
            }
            return;
        }
        string source;
        try
        {
            source = File.ReadAllText(path, Encoding.UTF8);
        }
        catch (Exception ex)
        {
            item.SetLastResult(false, "Could not read script: " + ex.Message);
            Toast($"@{item.Username} · {ex.Message}", error: true);
            return;
        }
        string label = Path.GetFileName(path);
        if (string.IsNullOrWhiteSpace(source))
        {
            item.SetLastResult(false, "Script is empty.");
            Toast($"@{item.Username} · {label} is empty", error: true);
            return;
        }
        await RunMultiScriptAsync(item, label, source);
    }

    // Runs one script on one account's Roblox PID. Every call spawns its own
    // engine process with its own temp script file, so accounts execute in
    // parallel and never share a queue with Orbit or with each other.
    private async Task RunMultiScriptAsync(RobloxAccountItem item, string label, string source)
    {
        if (item == null || item.IsExecuting) return;
        int pid = item.Pid;
        item.SetExecuting(true);
        item.SetLastResult(true, $"Executing on PID {pid}…", warn: true);

        EngineResult result;
        string? artifact = null;
        double timeout = Math.Clamp(_settings.TimeoutSeconds, 1.0, 120.0);
        try
        {
            var prep = await EngineRunner.PrepareAsync(_settings.ResolvePython(), pid, source);
            if (!prep.Ok)
            {
                result = new EngineResult { Ok = false, Status = prep.Status, Error = prep.Error, Elapsed = prep.Elapsed };
            }
            else
            {
                artifact = prep.Artifact;
                using (InjectVeil.TryShow(pid))
                {
                    result = await EngineRunner.LaunchArtifactAsync(_settings.ResolvePython(), pid, artifact!, timeout);
                }
            }
        }
        catch (Exception ex)
        {
            result = new EngineResult { Ok = false, Status = "launcher_error", Error = ex.Message };
        }
        finally
        {
            if (!string.IsNullOrEmpty(artifact))
            {
                try { File.Delete(artifact!); } catch { /* temp cleanup is best effort */ }
            }
        }
        item.SetExecuting(false);

        string poolPart = result.PoolLeft.HasValue ? $" · pool {result.PoolLeft.Value}" : "";
        string headline = HeadlineFor(result);
        string message = result.Ok
            ? (result.Status == "running" ? "Started · still running after timeout" : $"Injected in {FmtElapsed(result.Elapsed)}s") + poolPart
            : headline + (string.IsNullOrWhiteSpace(result.Error) ? "" : " · " + result.Error);
        bool warn = result.Ok && result.Status == "running";
        item.SetLastResult(result.Ok, message, warn);

        RecordTelemetry(new TelemetryEntry
        {
            Status = "multi",
            Kind = result.Ok ? (warn ? "warn" : "ok") : "error",
            Message = $"multi · @{item.Username} · {label} · {message}",
            Target = result.Target ?? "PID " + pid.ToString(CultureInfo.InvariantCulture),
            Elapsed = result.Elapsed > 0 ? result.Elapsed : null,
            PoolLeft = result.PoolLeft
        });
        Toast(result.Ok ? $"@{item.Username} · {label} · {headline}" : $"@{item.Username} · {label} · {headline}", error: !result.Ok);
    }

    private static (bool Closed, string? Error) CloseRobloxPid(int pid)
    {
        try
        {
            using var proc = Process.GetProcessById(pid);
            proc.Kill(entireProcessTree: true);
            return (true, null);
        }
        catch (ArgumentException)
        {
            return (true, null);
        }
        catch (Exception ex)
        {
            return (false, ex.Message);
        }
    }

    private void MultiClose_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not FrameworkElement { DataContext: RobloxAccountItem item }) return;
        if (!item.CanClose) return;
        int pid = item.Pid;
        var (closed, error) = CloseRobloxPid(pid);
        if (!closed)
        {
            Toast($"@{item.Username} · could not close PID {pid}: {error}", error: true);
            return;
        }
        _pendingRoblox.RemoveAll(p => ReferenceEquals(p.Item, item));
        item.SetOffline();
        UpdateMultiSummary();
        RecordTelemetry(new TelemetryEntry
        {
            Status = "multi",
            Kind = "info",
            Message = $"Closed instance · @{item.Username}",
            Target = "PID " + pid
        });
        Toast($"@{item.Username} · closed PID {pid}");
    }

    private async void MultiRemove_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not FrameworkElement { DataContext: RobloxAccountItem item }) return;
        if (!item.CanRemove) return;
        var answer = await ShowConfirmAsync("Remove account",
            $"Remove @{item.Username} from Haumea?\n\nThe saved Roblox session will be deleted from this PC.",
            "Remove", null, "Cancel", danger: true);
        if (answer != ConfirmResult.Primary) return;
        RemoveMultiAccount(item);
    }

    private void RemoveMultiAccount(RobloxAccountItem item)
    {
        if (item == null || !_multiItems.Contains(item)) return;
        _pendingRoblox.RemoveAll(p => ReferenceEquals(p.Item, item));
        item.PropertyChanged -= MultiItem_PropertyChanged;
        _multiItems.Remove(item);
        SaveMultiStore();
        UpdateMultiSummary();
        RecordTelemetry(new TelemetryEntry
        {
            Status = "multi",
            Kind = "info",
            Message = $"Account removed · @{item.Username}",
            Target = "User " + item.UserId.ToString(CultureInfo.InvariantCulture)
        });
        Toast($"Removed @{item.Username}");
    }

    // ---------- Script search ----------

    private const string SearchEmptySubtitleDefault =
        "Queries ScriptBlox and RobloxScripts together, ranks exact title matches first, and loads the script straight into Orbit.";

    private void InitializeSearch()
    {
        _searchInitializing = true;
        try
        {
            SearchSortCombo.Items.Clear();
            SearchSortCombo.Items.Add("Relevance");
            SearchSortCombo.Items.Add("Most viewed");
            SearchSortCombo.Items.Add("Newest");
            SearchSortCombo.SelectedIndex = 0;
            SearchTypeCombo.Items.Clear();
            SearchTypeCombo.Items.Add("All types");
            SearchTypeCombo.Items.Add("Free");
            SearchTypeCombo.Items.Add("Key");
            SearchTypeCombo.Items.Add("Paid");
            SearchTypeCombo.SelectedIndex = 0;
            SearchPlaceholder.Visibility = Visibility.Visible;
            _searchUiInit = true;
        }
        finally
        {
            _searchInitializing = false;
        }
    }

    private ScriptSourceFilter CurrentSourceFilter()
    {
        if (SearchSourceScriptBlox?.IsChecked == true) return ScriptSourceFilter.ScriptBlox;
        if (SearchSourceRobloxScripts?.IsChecked == true) return ScriptSourceFilter.RobloxScripts;
        return ScriptSourceFilter.All;
    }

    private ScriptSort CurrentSortFilter() => SearchSortCombo?.SelectedIndex switch
    {
        1 => ScriptSort.MostViewed,
        2 => ScriptSort.Newest,
        _ => ScriptSort.Relevance
    };

    private ScriptTypeFilter CurrentTypeFilter() => SearchTypeCombo?.SelectedIndex switch
    {
        1 => ScriptTypeFilter.Free,
        2 => ScriptTypeFilter.Key,
        3 => ScriptTypeFilter.Paid,
        _ => ScriptTypeFilter.All
    };

    private void SearchSource_Checked(object sender, RoutedEventArgs e)
    {
        if (!_searchUiInit || _searchPopulating || _searchInitializing || SearchView == null) return;
        if (SearchSourceAll?.IsChecked != true && SearchSourceScriptBlox?.IsChecked != true && SearchSourceRobloxScripts?.IsChecked != true) return;
        string q = (SearchQueryBox?.Text ?? "").Trim();
        if (q.Length == 0) q = _searchQuery;
        if (q.Length > 0) _ = RunSearchAsync(q);
    }

    private void SearchQueryBox_TextChanged(object sender, TextChangedEventArgs e)
    {
        if (SearchPlaceholder == null || SearchQueryBox == null) return;
        SearchPlaceholder.Visibility = string.IsNullOrEmpty(SearchQueryBox.Text) ? Visibility.Visible : Visibility.Collapsed;
    }

    private void SearchQueryBox_KeyDown(object sender, KeyEventArgs e)
    {
        if (e.Key != Key.Enter) return;
        e.Handled = true;
        _ = RunSearchAsync();
    }

    private void SearchGoBtn_Click(object sender, RoutedEventArgs e) => _ = RunSearchAsync();

    private void SearchSuggestion_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not FrameworkElement { Tag: string tag }) return;
        SearchQueryBox.Text = tag;
        _ = RunSearchAsync(tag);
    }

    private void SearchFilterBtn_Click(object sender, RoutedEventArgs e)
    {
        bool show = SearchFiltersPanel.Visibility != Visibility.Visible;
        SearchFiltersPanel.Visibility = show ? Visibility.Visible : Visibility.Collapsed;
        SearchFilterBtn.Foreground = show ? (Brush)FindResource("AccentCyan") : (Brush)FindResource("TextSecondary");
    }

    private void SearchSortCombo_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!_searchUiInit || _searchPopulating || _searchInitializing) return;
        if (_searchQuery.Length > 0) _ = RunSearchAsync(_searchQuery);
    }

    private void SearchTypeCombo_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!_searchUiInit || _searchPopulating || _searchInitializing) return;
        if (_searchQuery.Length > 0) _ = RunSearchAsync(_searchQuery);
    }

    private void SearchGameBox_TextChanged(object sender, TextChangedEventArgs e)
    {
        if (!_searchUiInit || _searchPopulating || _searchInitializing) return;
        if (_searchResponse != null) ApplyGameFilter();
    }

    private void SearchResetBtn_Click(object sender, RoutedEventArgs e)
    {
        if (!_searchUiInit) return;
        _searchPopulating = true;
        try
        {
            SearchSortCombo.SelectedIndex = 0;
            SearchTypeCombo.SelectedIndex = 0;
            SearchGameBox.Text = "";
            SearchSourceAll.IsChecked = true;
        }
        finally
        {
            _searchPopulating = false;
        }
        string q = (_searchQuery.Length > 0 ? _searchQuery : (SearchQueryBox.Text ?? "").Trim());
        if (q.Length > 0)
        {
            _ = RunSearchAsync(q);
        }
        else
        {
            Toast("Search filters reset");
        }
    }

    private void SearchClearBtn_Click(object sender, RoutedEventArgs e)
    {
        _searchCts?.Cancel();
        _searchCts?.Dispose();
        _searchCts = null;
        _searchQuery = "";
        _searchResponse = null;
        _searchResults.Clear();
        _searchPopulating = true;
        try
        {
            SearchQueryBox.Text = "";
            SearchGameBox.Text = "";
            SearchSortCombo.SelectedIndex = 0;
            SearchTypeCombo.SelectedIndex = 0;
            SearchSourceAll.IsChecked = true;
        }
        finally
        {
            _searchPopulating = false;
        }
        SearchPlaceholder.Visibility = Visibility.Visible;
        SearchBanner.Visibility = Visibility.Collapsed;
        SearchErrorPanel.Visibility = Visibility.Collapsed;
        SearchLoadingPanel.Visibility = Visibility.Collapsed;
        SearchResultsScroll.Visibility = Visibility.Collapsed;
        SearchEmptyTitle.Text = "Search scripts by exact name";
        SearchEmptySubtitle.Text = SearchEmptySubtitleDefault;
        SearchEmptyState.Visibility = Visibility.Visible;
        SearchSummaryText.Text = "Search scripts by exact name to begin.";
        SearchGoBtn.IsEnabled = true;
        if (NavSearch.IsChecked == true) SearchQueryBox.Focus();
    }

    private void SearchRetry_Click(object sender, RoutedEventArgs e)
    {
        string q = (_searchQuery.Length > 0 ? _searchQuery : (SearchQueryBox.Text ?? "").Trim());
        if (q.Length == 0)
        {
            Toast("Type a script name to search", error: true);
            SearchQueryBox.Focus();
            return;
        }
        _ = RunSearchAsync(q);
    }

    private async Task RunSearchAsync(string? overrideQuery = null)
    {
        if (!_searchUiInit) return;
        string q = (overrideQuery ?? SearchQueryBox.Text ?? "").Trim();
        if (overrideQuery != null && !string.Equals(SearchQueryBox.Text, q, StringComparison.Ordinal))
            SearchQueryBox.Text = q;
        if (q.Length == 0)
        {
            Toast("Type a script name to search", error: true);
            if (NavSearch.IsChecked == true) SearchQueryBox.Focus();
            return;
        }

        _searchCts?.Cancel();
        _searchCts?.Dispose();
        var cts = new CancellationTokenSource();
        _searchCts = cts;
        _searchQuery = q;
        _searchResponse = null;
        _searchResults.Clear();

        SearchGoBtn.IsEnabled = false;
        SearchErrorPanel.Visibility = Visibility.Collapsed;
        SearchBanner.Visibility = Visibility.Collapsed;
        SearchEmptyState.Visibility = Visibility.Collapsed;
        SearchResultsScroll.Visibility = Visibility.Collapsed;
        SearchLoadingQueryText.Text = "Query: " + q;
        SearchLoadingPanel.Visibility = Visibility.Visible;
        SearchSummaryText.Text = $"Searching for “{q}”…";

        try
        {
            var response = await ScriptHubService.SearchAsync(q, CurrentSourceFilter(), CurrentSortFilter(), CurrentTypeFilter(), cts.Token);
            if (cts.IsCancellationRequested || !ReferenceEquals(_searchCts, cts)) return;
            _searchResponse = response;
            _searchQuery = response.Query;
            ApplySearchResponse(response);
            StartThumbnailLoads(response.Results, cts.Token);
        }
        catch (OperationCanceledException)
        {
            // Superseded by a newer query or cleared by the user.
        }
        catch (Exception ex)
        {
            if (!ReferenceEquals(_searchCts, cts)) return;
            ShowSearchError(ex.Message);
        }
        finally
        {
            if (ReferenceEquals(_searchCts, cts))
            {
                SearchGoBtn.IsEnabled = true;
                SearchLoadingPanel.Visibility = Visibility.Collapsed;
            }
        }
    }

    private void ShowSearchError(string message)
    {
        _searchResponse = null;
        _searchResults.Clear();
        SearchLoadingPanel.Visibility = Visibility.Collapsed;
        SearchResultsScroll.Visibility = Visibility.Collapsed;
        SearchEmptyState.Visibility = Visibility.Collapsed;
        SearchBanner.Visibility = Visibility.Collapsed;
        SearchErrorPanel.Visibility = Visibility.Visible;
        SearchErrorText.Text = message;
        SearchSummaryText.Text = "Search failed.";
    }

    private void ApplySearchResponse(ScriptSearchResponse response)
    {
        _searchResponse = response;
        if (!string.IsNullOrEmpty(response.Query)) _searchQuery = response.Query;
        SearchLoadingPanel.Visibility = Visibility.Collapsed;
        if (response.AllRequestedFailed)
        {
            ShowSearchError(response.ErrorSummary);
            return;
        }
        SearchErrorPanel.Visibility = Visibility.Collapsed;
        if (response.HasAnyError)
        {
            SearchBanner.Visibility = Visibility.Visible;
            SearchBannerText.Text = response.ErrorSummary;
        }
        else
        {
            SearchBanner.Visibility = Visibility.Collapsed;
        }
        ApplyGameFilter();
    }

    private void ApplyGameFilter()
    {
        var response = _searchResponse;
        if (response == null) return;
        string filter = (SearchGameBox?.Text ?? "").Trim();
        List<ScriptResult> filtered = filter.Length == 0
            ? response.Results
            : response.Results.Where(r =>
                (r.Game ?? "").Contains(filter, StringComparison.OrdinalIgnoreCase)
                || (r.Title ?? "").Contains(filter, StringComparison.OrdinalIgnoreCase)).ToList();

        _searchResults.Clear();
        foreach (var item in filtered) _searchResults.Add(item);

        bool hasResults = _searchResults.Count > 0;
        SearchResultsScroll.Visibility = hasResults ? Visibility.Visible : Visibility.Collapsed;
        SearchEmptyState.Visibility = hasResults ? Visibility.Collapsed : Visibility.Visible;
        if (hasResults)
        {
            int sb = _searchResults.Count(r => r.SourceKey == "scriptblox");
            int rs = _searchResults.Count(r => r.SourceKey == "robloxscripts");
            string summary = $"{_searchResults.Count} {(_searchResults.Count == 1 ? "result" : "results")} for “{response.Query}” · ScriptBlox {sb} · RobloxScripts {rs}";
            if (filter.Length > 0) summary += $" · filtered from {response.Results.Count}";
            if (response.HasAnyError) summary += " · partial";
            SearchSummaryText.Text = summary;
            return;
        }

        if (response.Results.Count > 0)
        {
            SearchEmptyTitle.Text = "No results match your filters";
            SearchEmptySubtitle.Text = $"None of the {response.Results.Count} results match “{filter}”. Clear the game filter or reset the filters.";
            SearchSummaryText.Text = $"0 of {response.Results.Count} results match “{filter}”.";
        }
        else
        {
            SearchEmptyTitle.Text = $"No results for “{response.Query}”";
            SearchEmptySubtitle.Text = "Exact-title matches are ranked first. Check the spelling, try another source, or search fewer words.";
            SearchSummaryText.Text = $"No results for “{response.Query}”.";
        }
    }

    private async void StartThumbnailLoads(List<ScriptResult> items, CancellationToken ct)
    {
        try
        {
            using var gate = new SemaphoreSlim(4);
            var tasks = items
                .Where(i => !string.IsNullOrWhiteSpace(i.ThumbnailUrl) && i.Thumbnail == null)
                .Select(async item =>
                {
                    await gate.WaitAsync(ct);
                    try
                    {
                        if (ct.IsCancellationRequested) return;
                        var bmp = await ScriptHubService.LoadThumbnailAsync(item.ThumbnailUrl, ct);
                        if (bmp != null && !ct.IsCancellationRequested && _searchResults.Contains(item))
                            item.Thumbnail = bmp;
                    }
                    catch (OperationCanceledException)
                    {
                        // Query superseded; nothing to update.
                    }
                    catch
                    {
                        // Thumbnail loading is optional; the placeholder stays visible.
                    }
                    finally
                    {
                        gate.Release();
                    }
                })
                .ToList();
            await Task.WhenAll(tasks);
        }
        catch
        {
            // Thumbnail loading must never surface as a search failure.
        }
    }

    private static string SanitizeScriptBase(string title)
    {
        string raw = (title ?? "").Trim();
        var sb = new StringBuilder();
        foreach (char c in raw)
        {
            if (char.IsLetterOrDigit(c) || c == '-' || c == '_') sb.Append(c);
            else if (char.IsWhiteSpace(c) || c == '.') sb.Append('_');
        }
        string result = sb.ToString().Trim('_', '.');
        if (result.Length > 48) result = result[..48].Trim('_', '.');
        return result.Length == 0 ? "script" : result;
    }

    private string UniqueScriptFileName(string title)
    {
        string baseName = SanitizeScriptBase(title);
        string name = baseName + ".luau";
        int n = 2;
        while (File.Exists(Path.Combine(HaumeaPaths.ScriptsDir, name))
               || _tabs.Any(t => string.Equals(t.FileName.Trim(), name, StringComparison.OrdinalIgnoreCase)))
        {
            name = $"{baseName}_{n}.luau";
            n++;
        }
        return name;
    }

    private async void SearchLoad_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not FrameworkElement { DataContext: ScriptResult item } el) return;
        var button = el as Button;
        if (button != null) button.IsEnabled = false;
        try
        {
            Toast($"Fetching {item.Title} from {item.Source}…");
            string code = await ScriptHubService.GetRawScriptAsync(item);
            SyncActiveTabFromEditor();
            string name = UniqueScriptFileName(item.Title);
            var tab = new ScriptTab(name, code);
            AttachTab(tab);
            _tabs.Add(tab);
            if (NavOrbit.IsChecked != true) NavOrbit.IsChecked = true;
            SelectTab(tab, focusEditor: true, animate: true);
            UpdateTabNavButtons();
            Toast($"Loaded {item.Title} from {item.Source} into Orbit");
        }
        catch (Exception ex)
        {
            Toast($"Could not load {item.Title}: {ex.Message}", error: true);
        }
        finally
        {
            if (button != null) button.IsEnabled = true;
        }
    }

    private async void SearchSave_Click(object sender, RoutedEventArgs e)
    {
        if (sender is not FrameworkElement { DataContext: ScriptResult item } el) return;
        var button = el as Button;
        if (button != null) button.IsEnabled = false;
        try
        {
            Toast($"Saving {item.Title} from {item.Source}…");
            string code = await ScriptHubService.GetRawScriptAsync(item);
            Directory.CreateDirectory(HaumeaPaths.ScriptsDir);
            string name = UniqueScriptFileName(item.Title);
            string path = Path.Combine(HaumeaPaths.ScriptsDir, name);
            File.WriteAllText(path, code, new UTF8Encoding(false));
            RefreshBelt();
            Toast($"Saved {name} to the Kuiper belt");
        }
        catch (Exception ex)
        {
            Toast($"Could not save {item.Title}: {ex.Message}", error: true);
        }
        finally
        {
            if (button != null) button.IsEnabled = true;
        }
    }

    // ---------- Telemetry ----------

    private void RecordTelemetry(TelemetryEntry entry)
    {
        Telemetry.Append(entry);
        if (string.IsNullOrEmpty(entry.Time)) entry.Time = DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss");
        _telemetry.Insert(0, entry);
        while (_telemetry.Count > 400) _telemetry.RemoveAt(_telemetry.Count - 1);
        UpdateTelemetrySummary();
    }

    private void LoadTelemetry()
    {
        var recent = Telemetry.LoadRecent(150);
        recent.Reverse();
        _telemetry.Clear();
        foreach (var entry in recent) _telemetry.Add(entry);
        UpdateTelemetrySummary();
    }

    private void UpdateTelemetrySummary()
    {
        if (TelemetryOkText == null) return;
        int ok = _telemetry.Count(e => e.Kind == "ok");
        int err = _telemetry.Count(e => e.Kind == "error");
        TelemetryOkText.Text = ok.ToString(CultureInfo.InvariantCulture);
        TelemetryErrText.Text = err.ToString(CultureInfo.InvariantCulture);
        TelemetryEmpty.Visibility = _telemetry.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
    }

    private void TelemetryRefreshBtn_Click(object sender, RoutedEventArgs e)
    {
        LoadTelemetry();
        Toast("Telemetry reloaded from disk");
    }

    private void TelemetryClearBtn_Click(object sender, RoutedEventArgs e)
    {
        _telemetry.Clear();
        UpdateTelemetrySummary();
        Toast("Telemetry view cleared — history stays on disk");
    }

    // ---------- Config ----------

    private void PopulateConfig()
    {
        if (PythonPathBox == null) return;
        _configPopulating = true;
        try
        {
            PythonPathBox.Text = _settings.PythonPath;
            TimeoutBox.Text = _settings.TimeoutSeconds.ToString("0.###", CultureInfo.InvariantCulture);
            AutoDockBox.IsChecked = _settings.AutoDock;
            UpdateLicenseCard();
            UpdateResolvedPython();
            EngineDirText.Text = HaumeaPaths.EngineDir;
            DataDirText.Text = HaumeaPaths.DataDir;
            TimeoutChip.Text = _settings.TimeoutSeconds.ToString("0.0", CultureInfo.InvariantCulture) + "s";
            ConfigSavedText.Text = "";
            PythonTestText.Text = "";

            AutoInjectToggle.IsChecked = _settings.AutoInject;
            _selectedTheme = (ThemeService.Find(_settings.Theme) ?? ThemeService.Themes[0]).Id;
            _selectedAccent = string.IsNullOrWhiteSpace(_settings.AccentColour) ? "white" : _settings.AccentColour.Trim().ToLowerInvariant();
            var tile = FindThemeTile(_selectedTheme);
            if (tile != null) tile.IsChecked = true;
            var swatch = FindAccentSwatch(_selectedAccent);
            if (swatch != null) swatch.IsChecked = true;
            SelectComboTag(MenuKeyBox, _settings.MenuKey);
            SelectComboTag(UiFontBox, _settings.UiFontFamily);
            SelectComboTag(CodeFontBox, _settings.CodeFontFamily);
            SelectComboTag(UiScaleBox, ((int)Math.Round(_settings.UiScale)).ToString(CultureInfo.InvariantCulture));
            SelectComboTag(LanguageBox, _settings.Language);
            AnimationsToggle.IsChecked = _settings.Animations;
            WatermarkToggle.IsChecked = _settings.Watermark;
            NotificationsToggle.IsChecked = _settings.Notifications;
            UnlockFpsToggle.IsChecked = _settings.UnlockFps;
            AutoAttachToggle.IsChecked = _settings.AutoAttach;
            ConfirmClearToggle.IsChecked = _settings.ConfirmClear;
            DimSlider.Value = Math.Clamp(_settings.Dim, 0, 100);
            DimValueText.Text = $"{(int)Math.Round(DimSlider.Value)}%";
            FrostedToggle.IsChecked = _settings.FrostedPanels;
            EditorFontSlider.Value = Math.Clamp(_settings.EditorFontSize, 10, 22);
            EditorFontValueText.Text = $"{(int)Math.Round(EditorFontSlider.Value)} DIP";
            WrapLinesToggle.IsChecked = _settings.WrapLongLines;
            ApplyConfigThemeFooter();
        }
        finally
        {
            _configPopulating = false;
        }
    }

    private RadioButton? FindThemeTile(string id) => id.ToLowerInvariant() switch
    {
        "default" => ThemeDefault,
        "starry" => ThemeStarry,
        "matterhorn" => ThemeMatterhorn,
        "snowalps" => ThemeSnowAlps,
        "ocean" => ThemeOcean,
        _ => ThemeLight
    };

    private RadioButton? FindAccentSwatch(string id) => id.ToLowerInvariant() switch
    {
        "pink" => AccentPink,
        "green" => AccentGreen,
        "yellow" => AccentYellow,
        "blue" => AccentBlue,
        "purple" => AccentPurple,
        _ => AccentWhite
    };

    private static string ComboTag(ComboBox? box, string fallback)
    {
        if (box?.SelectedItem is ComboBoxItem { Tag: not null } item)
            return item.Tag.ToString() ?? fallback;
        return fallback;
    }

    private static void SelectComboTag(ComboBox? box, string? tag)
    {
        if (box == null || box.Items.Count == 0) return;
        for (int i = 0; i < box.Items.Count; i++)
        {
            if (box.Items[i] is ComboBoxItem item && string.Equals(item.Tag?.ToString(), tag, StringComparison.OrdinalIgnoreCase))
            {
                box.SelectedIndex = i;
                return;
            }
        }
        if (box.SelectedIndex < 0) box.SelectedIndex = 0;
    }

    private void ApplyConfigThemeFooter()
    {
        if (ThemeFooterText != null)
            ThemeFooterText.Text = "theme: " + ThemeService.Current.Name;
    }

    private void ApplyUiScale()
    {
        if (RootBorder == null || _settings == null) return;
        double scale = Math.Clamp(_settings.UiScale, 80, 125) / 100.0;
        RootBorder.LayoutTransform = Math.Abs(scale - 1.0) < 0.001 ? Transform.Identity : new ScaleTransform(scale, scale);
    }

    private void Option_Changed(object sender, RoutedEventArgs e)
    {
        if (_configPopulating || !IsLoaded) return;
        ApplyOptionsPreview();
        ScheduleOptionsCommit(immediate: false);
    }

    private void ThemeTile_Checked(object sender, RoutedEventArgs e)
    {
        if (sender is FrameworkElement { Tag: string id } && id.Length > 0)
            _selectedTheme = id;
        if (_configPopulating || !IsLoaded) return;
        ApplyOptionsPreview();
        ScheduleOptionsCommit(immediate: true);
    }

    private void AccentSwatch_Checked(object sender, RoutedEventArgs e)
    {
        if (sender is FrameworkElement { Tag: string id } && id.Length > 0)
            _selectedAccent = id;
        if (_configPopulating || !IsLoaded) return;
        ApplyOptionsPreview();
        ScheduleOptionsCommit(immediate: true);
    }

    private void DimSlider_ValueChanged(object sender, RoutedPropertyChangedEventArgs<double> e)
    {
        if (DimValueText != null) DimValueText.Text = $"{(int)Math.Round(e.NewValue)}%";
        if (_configPopulating || !IsLoaded) return;
        ApplyOptionsPreview();
        ScheduleOptionsCommit(immediate: false);
    }

    private void EditorFontSlider_ValueChanged(object sender, RoutedPropertyChangedEventArgs<double> e)
    {
        if (EditorFontValueText != null) EditorFontValueText.Text = $"{(int)Math.Round(e.NewValue)} DIP";
        if (_configPopulating || !IsLoaded) return;
        ApplyOptionsPreview();
        ScheduleOptionsCommit(immediate: false);
    }

    private void ScheduleOptionsCommit(bool immediate)
    {
        _optionsCommitTimer.Stop();
        if (immediate) CommitOptions();
        else _optionsCommitTimer.Start();
    }

    private void CommitOptions()
    {
        _optionsCommitTimer.Stop();
        if (!SyncOptionsFromUi()) return;
        _settings.Save();
        ThemeService.Apply(_settings, settingsMode: NavConfig.IsChecked == true, writeShared: true);
        ApplyUiScale();
        ApplyConfigThemeFooter();
    }

    private bool SyncOptionsFromUi()
    {
        if (_settings == null || PythonPathBox == null) return false;
        _settings.Theme = _selectedTheme;
        _settings.AccentColour = _selectedAccent;
        _settings.MenuKey = ComboTag(MenuKeyBox, _settings.MenuKey);
        _settings.UiFontFamily = ComboTag(UiFontBox, _settings.UiFontFamily);
        _settings.CodeFontFamily = ComboTag(CodeFontBox, _settings.CodeFontFamily);
        if (double.TryParse(ComboTag(UiScaleBox, "100"), NumberStyles.Float, CultureInfo.InvariantCulture, out double scale))
            _settings.UiScale = scale;
        _settings.Language = ComboTag(LanguageBox, _settings.Language);
        _settings.Animations = AnimationsToggle?.IsChecked == true;
        _settings.Watermark = WatermarkToggle?.IsChecked == true;
        _settings.Notifications = NotificationsToggle?.IsChecked == true;
        _settings.UnlockFps = UnlockFpsToggle?.IsChecked == true;
        _settings.AutoAttach = AutoAttachToggle?.IsChecked == true;
        _settings.ConfirmClear = ConfirmClearToggle?.IsChecked == true;
        _settings.Dim = DimSlider?.Value ?? _settings.Dim;
        _settings.FrostedPanels = FrostedToggle?.IsChecked == true;
        _settings.EditorFontSize = EditorFontSlider?.Value ?? _settings.EditorFontSize;
        _settings.WrapLongLines = WrapLinesToggle?.IsChecked == true;
        return true;
    }

    private void ApplyOptionsPreview()
    {
        if (!SyncOptionsFromUi()) return;
        ThemeService.Apply(_settings, settingsMode: NavConfig.IsChecked == true, writeShared: false);
        ApplyUiScale();
        ApplyConfigThemeFooter();
    }

    private void ApplyOptionsBtn_Click(object sender, RoutedEventArgs e)
    {
        CommitOptions();
        Toast("Options applied");
    }

    private void KillRobloxBtn_Click(object sender, RoutedEventArgs e)
    {
        int killed = 0;
        foreach (string name in new[] { "RobloxPlayerBeta", "RobloxPlayerLauncher" })
        {
            foreach (var proc in Process.GetProcessesByName(name))
            {
                try
                {
                    if (!proc.HasExited) { proc.Kill(); killed++; }
                }
                catch
                {
                    // A process that already exited or is protected is skipped.
                }
                finally
                {
                    proc.Dispose();
                }
            }
        }
        Toast(killed > 0 ? $"Killed {killed} Roblox process(es)" : "No Roblox process running", error: killed == 0);
    }

    private void KillHaumeaBtn_Click(object sender, RoutedEventArgs e)
    {
        int self = Environment.ProcessId;
        foreach (var proc in Process.GetProcessesByName("Haumea"))
        {
            if (proc.Id == self) { proc.Dispose(); continue; }
            try { proc.Kill(); } catch { /* best effort */ } finally { proc.Dispose(); }
        }
        Close();
    }

    private string ResolvePythonFromBox()
    {
        var probe = new HaumeaSettings { PythonPath = (PythonPathBox.Text ?? "").Trim() };
        return probe.ResolvePython();
    }

    private void UpdateResolvedPython()
    {
        if (PythonResolvedText == null) return;
        string resolved = ResolvePythonFromBox();
        bool found = EngineRunner.IsInterpreterAvailable(resolved);
        PythonResolvedText.Text = "Resolved: " + resolved + (found ? "" : "  (not found on disk)");
        PythonResolvedText.Foreground = found ? Res("TextSecondary", "#C7D2F0") : Res("WarningBrush", "#FFD166");
    }

    private void PythonAutoBtn_Click(object sender, RoutedEventArgs e)
    {
        PythonPathBox.Text = "auto";
        UpdateResolvedPython();
        PythonTestText.Text = "Set to auto — save settings to apply.";
        PythonTestText.Foreground = Res("AccentCyan", "#79E2FF");
    }

    private async void PythonTestBtn_Click(object sender, RoutedEventArgs e)
    {
        PythonTestText.Text = "Testing interpreter…";
        PythonTestText.Foreground = Res("AccentCyan", "#79E2FF");
        var (ok, message) = await EngineRunner.TestPythonAsync(ResolvePythonFromBox());
        PythonTestText.Text = message;
        PythonTestText.Foreground = ok ? Res("SuccessBrush", "#6EE7B7") : Res("ErrorTextBrush", "#FF9FB8");
    }

    private void SaveConfigBtn_Click(object sender, RoutedEventArgs e)
    {
        string rawTimeout = (TimeoutBox.Text ?? "").Trim().Replace(',', '.');
        if (!double.TryParse(rawTimeout, NumberStyles.Float, CultureInfo.InvariantCulture, out double timeout) || timeout < 1.0 || timeout > 120.0)
        {
            ConfigSavedText.Text = "Timeout must be a number between 1 and 120 seconds.";
            ConfigSavedText.Foreground = Res("ErrorTextBrush", "#FF9FB8");
            return;
        }
        string py = (PythonPathBox.Text ?? "").Trim();
        _settings.PythonPath = py.Length == 0 ? "auto" : py;
        _settings.TimeoutSeconds = timeout;
        _settings.AutoDock = AutoDockBox.IsChecked == true;
        _settings.Save();

        UpdateResolvedPython();
        TimeoutChip.Text = timeout.ToString("0.0", CultureInfo.InvariantCulture) + "s";
        ConfigSavedText.Text = "Saved at " + DateTime.Now.ToString("HH:mm:ss");
        ConfigSavedText.Foreground = Res("SuccessBrush", "#6EE7B7");
        Toast("Settings saved");
    }
}
