using System.IO;
using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Threading;
using Haumea.Services;
using Microsoft.Web.WebView2.Core;

namespace Haumea.Views;

public sealed record RobloxLoginResult(RobloxIdentity Identity, string Cookie);

// Sign-in window for one Roblox account. The embedded WebView2 page performs
// the normal Roblox login; Haumea only reads the resulting .ROBLOSECURITY
// cookie, validates it and returns it to the caller. A paste-cookie fallback
// stays available if WebView2 cannot start.
public partial class RobloxLoginWindow : Window
{
    private const string LoginUrl = "https://www.roblox.com/login";
    private const string CookieUrl = "https://www.roblox.com/";

    private readonly RobloxAuthService _auth = new();
    private readonly DispatcherTimer _cookieTimer = new() { Interval = TimeSpan.FromMilliseconds(1800) };
    private bool _browserReady;
    private bool _checking;
    private bool _closed;
    private string _lastTried = "";

    public RobloxLoginWindow()
    {
        InitializeComponent();
        _cookieTimer.Tick += async (_, _) => await PollCookieAsync();
    }

    public RobloxLoginResult? Result { get; private set; }

    private async void Window_Loaded(object sender, RoutedEventArgs e)
    {
        try
        {
            string userData = Path.Combine(HaumeaPaths.DataDir, "webview2");
            Directory.CreateDirectory(userData);
            var env = await CoreWebView2Environment.CreateAsync(null, userData);
            await Browser.EnsureCoreWebView2Async(env);
            if (_closed) return;

            var settings = Browser.CoreWebView2.Settings;
            settings.AreDefaultContextMenusEnabled = false;
            settings.AreDevToolsEnabled = false;
            settings.IsStatusBarEnabled = false;
            settings.AreBrowserAcceleratorKeysEnabled = false;

            _browserReady = true;
            Browser.Visibility = Visibility.Visible;
            BrowserOverlay.Visibility = Visibility.Collapsed;
            Browser.Source = new Uri(LoginUrl);
            _cookieTimer.Start();
        }
        catch (Exception ex)
        {
            _browserReady = false;
            Browser.Visibility = Visibility.Collapsed;
            BrowserOverlay.Visibility = Visibility.Visible;
            BrowserStatusText.Text = "Embedded browser unavailable";
            BrowserSubText.Text = ex.Message;
            CookiePanel.Visibility = Visibility.Visible;
            SetStatus("Use the cookie option below to add the account.", error: true);
        }
    }

    private async void Browser_NavigationCompleted(object? sender, CoreWebView2NavigationCompletedEventArgs e)
    {
        if (!_browserReady || _closed) return;
        SetStatus(e.IsSuccess ? "Waiting for Roblox sign-in…" : "Roblox page failed to load. Check the connection or paste the cookie below.", error: !e.IsSuccess);
        await PollCookieAsync();
    }

    private async Task PollCookieAsync()
    {
        if (_closed || !_browserReady || _checking || Browser.CoreWebView2 == null) return;
        _checking = true;
        try
        {
            var cookies = await Browser.CoreWebView2.CookieManager.GetCookiesAsync(CookieUrl);
            string? cookie = null;
            foreach (var c in cookies)
            {
                if (!string.Equals(c.Name, ".ROBLOSECURITY", StringComparison.OrdinalIgnoreCase)) continue;
                cookie = RobloxAuthService.ExtractCookie(c.Value);
            }
            if (string.IsNullOrEmpty(cookie) || cookie == _lastTried) return;
            _lastTried = cookie!;
            SetStatus("Validating session…", error: false);
            var (identity, error) = await _auth.ValidateCookieAsync(cookie);
            if (_closed) return;
            if (identity != null)
            {
                Complete(new RobloxLoginResult(identity, cookie!));
                return;
            }
            bool transient = error != null && (error.Contains("reach", StringComparison.OrdinalIgnoreCase) || error.Contains("answer", StringComparison.OrdinalIgnoreCase));
            if (transient) _lastTried = "";
            SetStatus(error ?? "Sign-in not detected yet.", error: true);
        }
        catch (Exception ex)
        {
            if (!_closed) SetStatus("Cookie check failed: " + ex.Message, error: true);
        }
        finally
        {
            _checking = false;
        }
    }

    private void SetStatus(string text, bool error)
    {
        StatusText.Text = text;
        StatusText.Foreground = error ? (Brush)FindResource("DangerBrush") : (Brush)FindResource("AccentCyan");
    }

    private void Complete(RobloxLoginResult result)
    {
        if (_closed) return;
        _closed = true;
        _cookieTimer.Stop();
        Result = result;
        try { DialogResult = true; }
        catch { Close(); }
    }

    private async void CookieUseBtn_Click(object sender, RoutedEventArgs e)
    {
        string? cookie = RobloxAuthService.ExtractCookie(CookieBox.Text);
        if (cookie == null)
        {
            SetStatus("Paste a valid .ROBLOSECURITY cookie.", error: true);
            CookieBox.Focus();
            return;
        }
        CookieUseBtn.IsEnabled = false;
        SetStatus("Validating session…", error: false);
        try
        {
            var (identity, error) = await _auth.ValidateCookieAsync(cookie);
            if (_closed) return;
            if (identity != null)
            {
                Complete(new RobloxLoginResult(identity, cookie));
                return;
            }
            SetStatus(error ?? "This Roblox session is invalid or expired.", error: true);
        }
        finally
        {
            CookieUseBtn.IsEnabled = true;
        }
    }

    private void CookieToggleBtn_Click(object sender, RoutedEventArgs e)
    {
        CookiePanel.Visibility = CookiePanel.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        if (CookiePanel.Visibility == Visibility.Visible) CookieBox.Focus();
    }

    private void TitleBar_MouseLeftButtonDown(object sender, MouseButtonEventArgs e)
    {
        if (e.ButtonState == MouseButtonState.Pressed)
        {
            try { DragMove(); } catch { /* drag cancelled */ }
        }
    }

    private void CloseBtn_Click(object sender, RoutedEventArgs e)
    {
        _closed = true;
        _cookieTimer.Stop();
        Result = null;
        Close();
    }

    private void Window_Closed(object? sender, EventArgs e)
    {
        _closed = true;
        _cookieTimer.Stop();
    }
}
