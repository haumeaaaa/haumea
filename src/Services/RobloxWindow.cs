using System.Runtime.InteropServices;

namespace Haumea.Services;

// Locates the Roblox game window by class/title, ignoring visibility.
// Process.MainWindowHandle returns 0 while the window is hidden by the
// injector, which used to make the instance vanish from the Dock (and wipe
// its injected state) during Inject/Execute.
public static class RobloxWindow
{
    private const string WindowClass = "WINDOWSCLIENT";
    private delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);

    public static IntPtr Find(int pid)
    {
        IntPtr visible = IntPtr.Zero;
        IntPtr hidden = IntPtr.Zero;
        EnumWindows((hwnd, _) =>
        {
            if (!Matches(hwnd, pid)) return true;
            if (IsWindowVisible(hwnd))
            {
                visible = hwnd;
                return false;
            }
            if (hidden == IntPtr.Zero) hidden = hwnd;
            return true;
        }, IntPtr.Zero);
        return visible != IntPtr.Zero ? visible : hidden;
    }

    public static bool HasWindow(int pid)
    {
        bool found = false;
        EnumWindows((hwnd, _) =>
        {
            if (!Matches(hwnd, pid)) return true;
            found = true;
            return false;
        }, IntPtr.Zero);
        return found;
    }

    private static bool Matches(IntPtr hwnd, int pid)
    {
        uint owner;
        GetWindowThreadProcessId(hwnd, out owner);
        if (owner != (uint)pid) return false;
        var cls = new char[64];
        int clsLen = GetClassNameW(hwnd, cls, cls.Length);
        if (clsLen <= 0) return false;
        if (new string(cls, 0, clsLen) != WindowClass) return false;
        return GetWindowTextLengthW(hwnd) > 0;
    }

    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool EnumWindows(EnumWindowsProc cb, IntPtr lParam);

    [DllImport("user32.dll")]
    private static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int GetClassNameW(IntPtr hWnd, [Out] char[] className, int maxCount);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int GetWindowTextLengthW(IntPtr hWnd);

    [DllImport("user32.dll")]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool IsWindowVisible(IntPtr hWnd);
}
