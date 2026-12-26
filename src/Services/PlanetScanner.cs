using System.Diagnostics;
using System.Text.RegularExpressions;

namespace Haumea.Services;

public sealed class PlanetInfo
{
    public int Pid { get; set; }
    public string ExePath { get; set; } = "";
    public string Version { get; set; } = "";
    public uint PlaceId { get; set; }
    public bool IsTray { get; set; }
    public bool HasWindow { get; set; }
    public string PlaceName { get; set; } = "";
    public bool Ready { get; set; }
    public int? PoolLeft { get; set; }
    public string Error { get; set; } = "";

    public string Title => string.IsNullOrWhiteSpace(PlaceName) || PlaceName.Equals("Ugc", StringComparison.OrdinalIgnoreCase)
        ? $"PLACE {PlaceId}"
        : $"{PlaceName} · PLACE {PlaceId}";

    public string ShortVersion => Version.Length > 8 ? Version[..8] : Version;

    public bool IsReady => Ready && string.IsNullOrEmpty(Error);

    public bool VersionSupported => RobloxCompat.IsSupported(Version);

    public string PidLabel => $"PID {Pid}";

    public string SubText
    {
        get
        {
            var ver = string.IsNullOrEmpty(Version) ? "version unknown" : "version-" + ShortVersion;
            var mode = HasWindow ? "window" : IsTray ? "tray" : "headless";
            return VersionSupported ? $"{ver} · {mode}" : $"{ver} · unsupported";
        }
    }

    public string ProbeText
    {
        get
        {
            if (!string.IsNullOrEmpty(Error)) return Error!;
            if (!VersionSupported) return "ROBLOX UNSUPPORTED";
            if (!Ready) return "NOT PROBED";
            return PoolLeft.HasValue ? $"CORE OK · pool {PoolLeft}" : "CORE OK";
        }
    }

    public string StatusColor
    {
        get
        {
            if (!string.IsNullOrEmpty(Error) || !VersionSupported) return "#FF7A93";
            if (IsReady) return "#6EE7B7";
            return "#6476A6";
        }
    }
}

public static class PlanetScanner
{
    private static readonly Regex PlaceRx = new(@"placeId=(\d+)", RegexOptions.Compiled);
    private static readonly Regex ExeRx = new("^\"([^\"]+)\"", RegexOptions.Compiled);
    private static readonly Regex VersionRx = new(@"version-([0-9a-fA-F]+)", RegexOptions.Compiled);

    public static List<PlanetInfo> Scan()
    {
        var list = new List<PlanetInfo>();
        Process[] procs;
        try { procs = Process.GetProcessesByName("RobloxPlayerBeta"); }
        catch { return list; }

        foreach (var p in procs)
        {
            try
            {
                var cmd = ProcessCommandLine.TryGet(p.Id);
                bool tray = cmd.Contains("--launch-to-tray", StringComparison.OrdinalIgnoreCase);
                uint placeId = 0;
                string decoded = cmd;
                try { decoded = Uri.UnescapeDataString(cmd); } catch { }
                var pm = PlaceRx.Match(decoded);
                if (!pm.Success) pm = PlaceRx.Match(cmd);
                if (pm.Success) uint.TryParse(pm.Groups[1].Value, out placeId);

                string exe = "";
                var em = ExeRx.Match(cmd);
                if (em.Success) exe = em.Groups[1].Value;

                string ver = "";
                var vm = VersionRx.Match(exe);
                if (vm.Success) ver = vm.Groups[1].Value;

                // Class/title based so a window hidden by the injector still counts;
                // Process.MainWindowHandle drops to 0 while hidden and would remove
                // the instance from the Dock mid-injection.
                bool hasWindow = RobloxWindow.HasWindow(p.Id);

                // Windowless helpers/tray processes are not real game instances;
                // never list them as "PLACE 0" rows in the dock. The
                // --launch-to-tray flag alone cannot discard a process: current
                // Roblox builds keep it on the process that later owns the visible
                // game window (WINDOWSCLIENT).
                if (!hasWindow) continue;

                list.Add(new PlanetInfo
                {
                    Pid = p.Id,
                    ExePath = exe,
                    Version = ver,
                    PlaceId = placeId,
                    IsTray = tray,
                    HasWindow = hasWindow
                });
            }
            catch
            {
                // Process may exit mid-scan.
            }
            finally
            {
                p.Dispose();
            }
        }

        return list
            .OrderByDescending(x => !x.IsTray)
            .ThenByDescending(x => x.HasWindow)
            .ThenBy(x => x.Pid)
            .ToList();
    }
}
