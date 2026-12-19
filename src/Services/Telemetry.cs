using System.IO;
using System.Text;
using System.Text.Json;

namespace Haumea.Services;

public sealed class TelemetryEntry
{
    public string Time { get; set; } = "";
    public string Status { get; set; } = "";
    public string Kind { get; set; } = "info"; // ok | error | warn | info
    public string Message { get; set; } = "";
    public string? Target { get; set; }
    public double? Elapsed { get; set; }
    public int? PoolLeft { get; set; }
    public bool Clean { get; set; }

    public string StatusColor => Kind switch
    {
        "ok" => "#6EE7B7",
        "error" => "#FF9FB8",
        "warn" => "#FFD166",
        _ => "#79E2FF"
    };

    public string Detail
    {
        get
        {
            var parts = new List<string>();
            if (!string.IsNullOrWhiteSpace(Target)) parts.Add(Target!);
            if (Elapsed.HasValue) parts.Add($"{Elapsed.Value:0.00}s");
            if (PoolLeft.HasValue) parts.Add($"pool {PoolLeft.Value}");
            return string.Join(" · ", parts);
        }
    }
}

public static class Telemetry
{
    private static readonly object Gate = new();
    private static readonly JsonSerializerOptions JsonOpts = new() { WriteIndented = false };

    public static List<TelemetryEntry> LoadRecent(int max = 150)
    {
        var list = new List<TelemetryEntry>();
        lock (Gate)
        {
            try
            {
                if (!File.Exists(HaumeaPaths.TelemetryFile)) return list;
                var lines = File.ReadAllLines(HaumeaPaths.TelemetryFile, Encoding.UTF8);
                foreach (var line in lines.Skip(Math.Max(0, lines.Length - max)))
                {
                    if (string.IsNullOrWhiteSpace(line)) continue;
                    try
                    {
                        var e = JsonSerializer.Deserialize<TelemetryEntry>(line, JsonOpts);
                        if (e != null) list.Add(e);
                    }
                    catch
                    {
                        // Skip malformed historical lines.
                    }
                }
            }
            catch
            {
                // Telemetry history is optional.
            }
        }
        return list;
    }

    public static void Append(TelemetryEntry entry)
    {
        try
        {
            entry.Time = DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss");
            lock (Gate)
            {
                File.AppendAllText(HaumeaPaths.TelemetryFile, JsonSerializer.Serialize(entry, JsonOpts) + "\n", new UTF8Encoding(false));
            }
        }
        catch
        {
            // Never let log persistence break execution.
        }
    }

    public static void Clear()
    {
        lock (Gate)
        {
            try { if (File.Exists(HaumeaPaths.TelemetryFile)) File.Delete(HaumeaPaths.TelemetryFile); }
            catch { /* history is optional */ }
        }
    }
}
