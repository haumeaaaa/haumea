using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace Haumea.Services;

// Freeze-frame cover shown over the Roblox window while the engine hides it
// to run the ESC/menu sequence. The player keeps seeing the game instead of
// the window disappearing from the desktop/taskbar, and the ESC menu stays
// out of sight underneath the cover. The cover is click-through, never takes
// focus, and is inserted directly above Roblox in z-order so other windows
// (including Haumea) still draw over it.
public sealed class InjectVeil : IDisposable
{
    private const int GW_HWNDPREV = 3;
    private const int WS_EX_TRANSPARENT = 0x00000020;
    private const int WS_EX_TOOLWINDOW = 0x00000080;
    private const int WS_EX_NOACTIVATE = 0x08000000;
    private const int WS_POPUP = unchecked((int)0x80000000);
    private const uint SWP_NOACTIVATE = 0x0010;
    private const uint SWP_SHOWWINDOW = 0x0040;
    private const uint SRCCOPY = 0x00CC0020;
    private const int DWMWA_EXTENDED_FRAME_BOUNDS = 9;

    private HwndSource? _source;

    public bool IsActive => _source != null;

    public static InjectVeil? TryShow(int pid)
    {
        try
        {
            IntPtr hwnd = RobloxWindow.Find(pid);
            return hwnd == IntPtr.Zero ? null : TryShowWindow(hwnd);
        }
        catch
        {
            return null;
        }
    }

    public static InjectVeil? TryShowWindow(IntPtr hwnd)
    {
        try
        {
            if (hwnd == IntPtr.Zero || !IsWindowVisible(hwnd) || IsIconic(hwnd)) return null;
            if (!TryCapture(hwnd, out var frame, out var rect)) return null;
            int width = rect.Right - rect.Left;
            int height = rect.Bottom - rect.Top;
            if (width <= 0 || height <= 0) return null;

            var source = new HwndSource(new HwndSourceParameters("HaumeaVeil")
            {
                WindowStyle = WS_POPUP,
                ExtendedWindowStyle = WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT,
                PositionX = rect.Left,
                PositionY = rect.Top,
                Width = width,
                Height = height
            });
            var visual = new DrawingVisual();
            using (DrawingContext dc = visual.RenderOpen())
                dc.DrawImage(frame, new Rect(0, 0, width, height));
            source.RootVisual = visual;
            IntPtr above = GetWindow(hwnd, GW_HWNDPREV);
            SetWindowPos(source.Handle, above, rect.Left, rect.Top, width, height, SWP_NOACTIVATE | SWP_SHOWWINDOW);
            return new InjectVeil { _source = source };
        }
        catch
        {
            return null;
        }
    }

    private static bool TryCapture(IntPtr hwnd, out BitmapSource frame, out RECT rect)
    {
        frame = null!;
        rect = new RECT();
        int hr = DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, out rect, Marshal.SizeOf<RECT>());
        if (hr != 0 || rect.Right <= rect.Left || rect.Bottom <= rect.Top)
        {
            if (!GetWindowRect(hwnd, out rect)) return false;
        }
        int width = rect.Right - rect.Left;
        int height = rect.Bottom - rect.Top;
        if (width <= 0 || height <= 0) return false;

        IntPtr screenDc = GetDC(IntPtr.Zero);
        if (screenDc == IntPtr.Zero) return false;
        IntPtr memDc = CreateCompatibleDC(screenDc);
        IntPtr bmp = IntPtr.Zero;
        try
        {
            if (memDc == IntPtr.Zero) return false;
            bmp = CreateCompatibleBitmap(screenDc, width, height);
            if (bmp == IntPtr.Zero) return false;
            IntPtr old = SelectObject(memDc, bmp);
            bool ok = BitBlt(memDc, 0, 0, width, height, screenDc, rect.Left, rect.Top, SRCCOPY);
            SelectObject(memDc, old);
            if (!ok) return false;
            BitmapSource captured = Imaging.CreateBitmapSourceFromHBitmap(bmp, IntPtr.Zero, Int32Rect.Empty, BitmapSizeOptions.FromEmptyOptions());
            var copy = new WriteableBitmap(captured);
            copy.Freeze();
            frame = copy;
            return true;
        }
        finally
        {
            if (bmp != IntPtr.Zero) DeleteObject(bmp);
            if (memDc != IntPtr.Zero) DeleteDC(memDc);
            ReleaseDC(IntPtr.Zero, screenDc);
        }
    }

    public void Dispose()
    {
        var source = _source;
        _source = null;
        if (source == null) return;
        try
        {
            if (source.Dispatcher.CheckAccess()) source.Dispose();
            else source.Dispatcher.Invoke(source.Dispose);
        }
        catch
        {
        }
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct RECT
    {
        public int Left;
        public int Top;
        public int Right;
        public int Bottom;
    }

    [DllImport("dwmapi.dll")]
    private static extern int DwmGetWindowAttribute(IntPtr hwnd, int attribute, out RECT value, int size);

    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GetWindowRect(IntPtr hwnd, out RECT rect);

    [DllImport("user32.dll")]
    private static extern IntPtr GetDC(IntPtr hwnd);

    [DllImport("user32.dll")]
    private static extern int ReleaseDC(IntPtr hwnd, IntPtr hdc);

    [DllImport("user32.dll")]
    private static extern IntPtr GetWindow(IntPtr hwnd, int cmd);

    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool SetWindowPos(IntPtr hwnd, IntPtr insertAfter, int x, int y, int cx, int cy, uint flags);

    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool IsWindowVisible(IntPtr hwnd);

    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool IsIconic(IntPtr hwnd);

    [DllImport("gdi32.dll")]
    private static extern IntPtr CreateCompatibleDC(IntPtr hdc);

    [DllImport("gdi32.dll")]
    private static extern IntPtr CreateCompatibleBitmap(IntPtr hdc, int width, int height);

    [DllImport("gdi32.dll")]
    private static extern IntPtr SelectObject(IntPtr hdc, IntPtr obj);

    [DllImport("gdi32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool BitBlt(IntPtr destDc, int x, int y, int width, int height, IntPtr srcDc, int srcX, int srcY, uint rop);

    [DllImport("gdi32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool DeleteObject(IntPtr obj);

    [DllImport("gdi32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool DeleteDC(IntPtr hdc);
}
