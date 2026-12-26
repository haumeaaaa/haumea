using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text;
using System.Text.Json;

namespace Haumea.Services;

public sealed class ProbeResult
{
    public bool Ok { get; set; }
    public string? Datamodel { get; set; }
    public string? Place { get; set; }
    public int? PoolLeft { get; set; }
    public bool? Session { get; set; }
    public bool? Supported { get; set; }
    public string? ClientVersion { get; set; }
    public string[]? SupportedVersions { get; set; }
    public string? Error { get; set; }

    public string Summary()
    {
        if (!Ok) return Error ?? "probe failed";
        var place = string.IsNullOrWhiteSpace(Place) || Place!.Equals("Ugc", StringComparison.OrdinalIgnoreCase)
            ? "place"
            : Place!;
        return PoolLeft.HasValue ? $"{place} · pool {PoolLeft}" : place;
    }
}

public sealed class InjectResult
{
    public bool Ok { get; set; }
    public string Status { get; set; } = "";
    public string? Error { get; set; }
    public string? Target { get; set; }
    public string? Token { get; set; }
    public string? Place { get; set; }
    public double Elapsed { get; set; }
    public int? PoolLeft { get; set; }
    public bool Started { get; set; }
    public bool Done { get; set; }
    public bool WindowWasHidden { get; set; }
    public bool WindowHidden { get; set; }
    public bool WindowRestored { get; set; }
    public bool Retried { get; set; }
    public bool MenuOk { get; set; }
    public bool? MenuClosed { get; set; }
    public string? CloseError { get; set; }
    public string? WindowError { get; set; }
    public int ExitCode { get; set; }
    public bool TimedOut { get; set; }
    public string RawJson { get; set; } = "";
    public string? Stderr { get; set; }
}

public sealed class PrepareResult
{
    public bool Ok { get; set; }
    public string Status { get; set; } = "";
    public string? Error { get; set; }
    public string? Artifact { get; set; }
    public double Elapsed { get; set; }
    public int ExitCode { get; set; }
    public bool TimedOut { get; set; }
}

public sealed class EngineResult
{
    public bool Ok { get; set; }
    public string Status { get; set; } = "";
    public string? Error { get; set; }
    public string? Note { get; set; }
    public string? Target { get; set; }
    public string? Token { get; set; }
    public bool Started { get; set; }
    public bool Done { get; set; }
    public double Elapsed { get; set; }
    public int? PoolLeft { get; set; }
    public int? StartLatencyMs { get; set; }
    public bool Retried { get; set; }
    public bool WindowWasHidden { get; set; }
    public bool WindowHidden { get; set; }
    public bool WindowRestored { get; set; }
    public bool MenuOk { get; set; }
    public bool? MenuClosed { get; set; }
    public string? CloseError { get; set; }
    public string? WindowError { get; set; }
    public int ExitCode { get; set; }
    public bool TimedOut { get; set; }
    public string RawJson { get; set; } = "";
    public string? Stderr { get; set; }
}

public static class EngineRunner
{
    private sealed record RawRun(int ExitCode, string Stdout, string Stderr, bool TimedOut);

    // A bare command name ("python.exe", "python3") is resolved through PATH
    // by Process.Start; anything with a directory component must exist on disk.
    public static bool IsInterpreterAvailable(string? python)
    {
        if (string.IsNullOrWhiteSpace(python)) return false;
        if (File.Exists(python)) return true;
        bool bare = python.IndexOf(Path.DirectorySeparatorChar) < 0 && python.IndexOf(Path.AltDirectorySeparatorChar) < 0;
        return bare;
    }

    public static async Task<ProbeResult> ProbeAsync(string python, int pid, CancellationToken ct = default)
    {
        if (!IsInterpreterAvailable(python))
            return new ProbeResult { Ok = false, Error = "python not found: " + python };

        var run = await RunPythonAsync(python, new[] { "probe.py", "--pid", pid.ToString(CultureInfo.InvariantCulture) }, 20000, ct);
        if (run.TimedOut)
            return new ProbeResult { Ok = false, Error = "probe timed out" };

        var doc = ParseLastJson(run.Stdout);
        if (doc == null)
        {
            var detail = FirstNonEmpty(run.Stderr, run.Stdout);
            return new ProbeResult { Ok = false, Error = "probe error (exit " + run.ExitCode + ")" + (detail.Length > 0 ? ": " + Shorten(detail, 240) : "") };
        }

        using (doc)
        {
            var root = doc.RootElement;
            var result = new ProbeResult
            {
                Ok = GetBool(root, "ok"),
                Datamodel = GetString(root, "datamodel"),
                Place = GetString(root, "place") ?? GetString(root, "name"),
                PoolLeft = GetInt(root, "pool_left"),
                Session = GetNullableBool(root, "session"),
                Supported = GetNullableBool(root, "supported"),
                ClientVersion = GetString(root, "client_version"),
                SupportedVersions = GetStringArray(root, "supported_versions"),
                Error = GetString(root, "error")
            };
            return result;
        }
    }

    public static async Task<(bool Ok, string Message)> TestPythonAsync(string python, CancellationToken ct = default)
    {
        if (!IsInterpreterAvailable(python))
            return (false, "python not found: " + python);

        var run = await RunPythonAsync(python, new[] { "-c", "import sys; print(sys.version.split()[0])" }, 8000, ct);
        if (run.TimedOut) return (false, "python test timed out");
        var version = run.Stdout.Trim();
        if (run.ExitCode == 0 && version.Length > 0 && char.IsDigit(version[0]))
            return (true, "Python " + version);
        var detail = FirstNonEmpty(run.Stderr, run.Stdout);
        return (false, "python failed (exit " + run.ExitCode + ")" + (detail.Length > 0 ? ": " + Shorten(detail, 200) : ""));
    }

    public static async Task<InjectResult> InjectAsync(string python, int pid, double timeoutSeconds = 8.0, CancellationToken ct = default)
    {
        if (!IsInterpreterAvailable(python))
            return new InjectResult { Ok = false, Status = "python_missing", Error = "Python interpreter not found: " + python };

        double timeout = Math.Clamp(timeoutSeconds, 1.0, 120.0);
        var args = new[]
        {
            "inject.py",
            "--pid", pid.ToString(CultureInfo.InvariantCulture),
            "--timeout", timeout.ToString("0.###", CultureInfo.InvariantCulture)
        };
        var hardLimitMs = (int)((timeout + 30.0) * 1000);
        var run = await RunPythonAsync(python, args, hardLimitMs, ct);
        return ParseInject(run);
    }

    private static InjectResult ParseInject(RawRun run)
    {
        var result = new InjectResult
        {
            ExitCode = run.ExitCode,
            TimedOut = run.TimedOut,
            Stderr = string.IsNullOrWhiteSpace(run.Stderr) ? null : Shorten(run.Stderr.Trim(), 500)
        };
        if (run.TimedOut)
        {
            result.Ok = false;
            result.Status = "timeout";
            result.Error = "inject process did not finish in time";
            return result;
        }

        var doc = ParseLastJson(run.Stdout);
        if (doc == null)
        {
            result.Ok = false;
            result.Status = "engine_crash";
            var detail = FirstNonEmpty(run.Stderr, run.Stdout);
            result.Error = "engine returned no JSON (exit " + run.ExitCode + ")" + (detail.Length > 0 ? ": " + Shorten(detail, 400) : "");
            return result;
        }

        using (doc)
        {
            var root = doc.RootElement;
            result.RawJson = root.GetRawText();
            result.Ok = GetBool(root, "ok");
            result.Status = GetString(root, "status") ?? (result.Ok ? "injected" : "error");
            result.Error = GetString(root, "error");
            result.Target = GetString(root, "target");
            result.Token = GetString(root, "token");
            result.Place = GetString(root, "place");
            result.Started = GetBool(root, "started");
            result.Done = GetBool(root, "done");
            result.Elapsed = GetDouble(root, "elapsed") ?? 0;
            result.PoolLeft = GetInt(root, "pool_left");
            result.WindowWasHidden = GetBool(root, "window_was_hidden");
            result.WindowHidden = GetBool(root, "window_hidden");
            result.WindowRestored = GetBool(root, "window_restored");
            result.Retried = GetBool(root, "retried");
            result.MenuOk = GetBool(root, "menu_ok");
            result.MenuClosed = GetNullableBool(root, "menu_closed");
            result.CloseError = GetString(root, "close_err");
            result.WindowError = GetString(root, "window_err");
            return result;
        }
    }

    public static async Task<EngineResult> LaunchAsync(string python, int pid, string source, double timeoutSeconds, CancellationToken ct = default)
    {
        if (!IsInterpreterAvailable(python))
            return new EngineResult { Ok = false, Status = "python_missing", Error = "Python interpreter not found: " + python };

        var tmpDir = Path.Combine(Path.GetTempPath(), "Haumea");
        Directory.CreateDirectory(tmpDir);
        var scriptPath = Path.Combine(tmpDir, $"run_{pid}_{DateTime.Now:yyyyMMdd_HHmmss_fff}.luau");
        await File.WriteAllTextAsync(scriptPath, source, new UTF8Encoding(false), ct);
        try
        {
            var t = timeoutSeconds.ToString("0.###", CultureInfo.InvariantCulture);
            var args = new[] { "hiiaka.py", "--pid", pid.ToString(CultureInfo.InvariantCulture), "--script-file", scriptPath, "--timeout", t };
            // Host-side compat may run the Luau resolver (budget ~55s) before injecting.
            var hardLimitMs = (int)((Math.Max(1.0, timeoutSeconds) + 100.0) * 1000);
            var run = await RunPythonAsync(python, args, hardLimitMs, ct);
            return ParseLaunch(run);
        }
        finally
        {
            try { File.Delete(scriptPath); } catch { /* temp cleanup is best effort */ }
        }
    }

    // Host-side stage (compat preprocess + Luau compile/sign + wrapper): can take
    // seconds to a minute and never touches Roblox. Kept separate from the inject
    // stage so the HUD veil only covers the short ESC/module-write window.
    public static async Task<PrepareResult> PrepareAsync(string python, int pid, string source, CancellationToken ct = default)
    {
        if (!IsInterpreterAvailable(python))
            return new PrepareResult { Ok = false, Status = "python_missing", Error = "Python interpreter not found: " + python };

        var tmpDir = Path.Combine(Path.GetTempPath(), "Haumea");
        Directory.CreateDirectory(tmpDir);
        var stamp = DateTime.Now.ToString("yyyyMMdd_HHmmss_fff");
        var scriptPath = Path.Combine(tmpDir, $"prep_{pid}_{stamp}.luau");
        var artifactPath = Path.Combine(tmpDir, $"artifact_{pid}_{stamp}.json");
        await File.WriteAllTextAsync(scriptPath, source, new UTF8Encoding(false), ct);
        try
        {
            var args = new[]
            {
                "hiiaka.py", "--prepare",
                "--pid", pid.ToString(CultureInfo.InvariantCulture),
                "--script-file", scriptPath,
                "--artifact-out", artifactPath
            };
            // Host-side compat may run the Luau resolver (budget ~55s) plus HTTP fetches.
            var run = await RunPythonAsync(python, args, 180000, ct);
            var result = new PrepareResult { ExitCode = run.ExitCode, TimedOut = run.TimedOut };
            if (run.TimedOut)
            {
                result.Status = "timeout";
                result.Error = "prepare process did not finish in time";
                return result;
            }
            var doc = ParseLastJson(run.Stdout);
            if (doc == null)
            {
                result.Status = "engine_crash";
                var detail = FirstNonEmpty(run.Stderr, run.Stdout);
                result.Error = "engine returned no JSON (exit " + run.ExitCode + ")" + (detail.Length > 0 ? ": " + Shorten(detail, 400) : "");
                return result;
            }
            using (doc)
            {
                var root = doc.RootElement;
                result.Ok = GetBool(root, "ok");
                result.Status = GetString(root, "status") ?? (result.Ok ? "prepared" : "error");
                result.Error = GetString(root, "error");
                result.Artifact = GetString(root, "artifact");
                result.Elapsed = GetDouble(root, "elapsed") ?? 0;
                if (result.Ok && (string.IsNullOrEmpty(result.Artifact) || !File.Exists(result.Artifact)))
                {
                    result.Ok = false;
                    result.Status = "artifact_error";
                    result.Error = "prepare reported success but the artifact file is missing";
                }
                return result;
            }
        }
        finally
        {
            try { File.Delete(scriptPath); } catch { /* temp cleanup is best effort */ }
        }
    }

    public static async Task<EngineResult> LaunchArtifactAsync(string python, int pid, string artifactPath, double timeoutSeconds, CancellationToken ct = default)
    {
        if (!IsInterpreterAvailable(python))
            return new EngineResult { Ok = false, Status = "python_missing", Error = "Python interpreter not found: " + python };

        var t = timeoutSeconds.ToString("0.###", CultureInfo.InvariantCulture);
        var args = new[]
        {
            "hiiaka.py", "--inject-artifact", artifactPath,
            "--pid", pid.ToString(CultureInfo.InvariantCulture),
            "--timeout", t
        };
        var hardLimitMs = (int)((Math.Clamp(timeoutSeconds, 1.0, 120.0) + 30.0) * 1000);
        var run = await RunPythonAsync(python, args, hardLimitMs, ct);
        return ParseLaunch(run);
    }

    private static EngineResult ParseLaunch(RawRun run)
    {
        var result = new EngineResult { ExitCode = run.ExitCode, TimedOut = run.TimedOut, Stderr = string.IsNullOrWhiteSpace(run.Stderr) ? null : Shorten(run.Stderr.Trim(), 500) };
        if (run.TimedOut)
        {
            result.Ok = false;
            result.Status = "timeout";
            result.Error = "engine process did not finish in time";
            return result;
        }

        var doc = ParseLastJson(run.Stdout);
        if (doc == null)
        {
            result.Ok = false;
            result.Status = "engine_crash";
            var detail = FirstNonEmpty(run.Stderr, run.Stdout);
            result.Error = "engine returned no JSON (exit " + run.ExitCode + ")" + (detail.Length > 0 ? ": " + Shorten(detail, 400) : "");
            return result;
        }

        using (doc)
        {
            var root = doc.RootElement;
            result.RawJson = root.GetRawText();
            result.Ok = GetBool(root, "ok");
            result.Status = GetString(root, "status") ?? (result.Ok ? "ok" : "error");
            result.Error = GetString(root, "error");
            result.Note = GetString(root, "note");
            result.Target = GetString(root, "target");
            result.Token = GetString(root, "token");
            result.Started = GetBool(root, "started");
            result.Done = GetBool(root, "done");
            result.Elapsed = GetDouble(root, "elapsed") ?? 0;
            result.PoolLeft = GetInt(root, "pool_left");
            result.Retried = GetBool(root, "retried");
            result.WindowWasHidden = GetBool(root, "window_was_hidden");
            result.WindowHidden = GetBool(root, "window_hidden");
            result.WindowRestored = GetBool(root, "window_restored");
            result.MenuOk = GetBool(root, "menu_ok");
            result.MenuClosed = GetNullableBool(root, "menu_closed");
            result.CloseError = GetString(root, "close_err");
            result.WindowError = GetString(root, "window_err");
            var startLatency = GetDouble(root, "start_latency");
            if (startLatency.HasValue) result.StartLatencyMs = (int)Math.Round(startLatency.Value * 1000);
            return result;
        }
    }

    private static async Task<RawRun> RunPythonAsync(string python, string[] args, int timeoutMs, CancellationToken ct)
    {
        var psi = new ProcessStartInfo
        {
            FileName = python,
            WorkingDirectory = HaumeaPaths.EngineDir,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8
        };
        foreach (var a in args) psi.ArgumentList.Add(a);

        using var proc = new Process { StartInfo = psi };
        try
        {
            proc.Start();
        }
        catch (Exception ex)
        {
            return new RawRun(-1, "", ex.Message, false);
        }

        var outTask = proc.StandardOutput.ReadToEndAsync();
        var errTask = proc.StandardError.ReadToEndAsync();
        using var timeoutCts = CancellationTokenSource.CreateLinkedTokenSource(ct);
        timeoutCts.CancelAfter(timeoutMs);
        bool timedOut = false;
        try
        {
            await proc.WaitForExitAsync(timeoutCts.Token).ConfigureAwait(false);
        }
        catch (OperationCanceledException)
        {
            timedOut = !proc.HasExited;
            if (!proc.HasExited)
            {
                try { proc.Kill(entireProcessTree: true); } catch { /* already gone */ }
            }
        }

        var stdout = await SafeAwait(outTask).ConfigureAwait(false);
        var stderr = await SafeAwait(errTask).ConfigureAwait(false);
        int exit = -1;
        try { if (proc.HasExited) exit = proc.ExitCode; } catch { /* ignore */ }
        return new RawRun(exit, stdout, stderr, timedOut);
    }

    private static async Task<string> SafeAwait(Task<string> task)
    {
        try { return (await task.ConfigureAwait(false)) ?? ""; }
        catch { return ""; }
    }

    private static JsonDocument? ParseLastJson(string stdout)
    {
        if (string.IsNullOrWhiteSpace(stdout)) return null;
        var lines = stdout.Split('\n', StringSplitOptions.RemoveEmptyEntries);
        for (int i = lines.Length - 1; i >= 0; i--)
        {
            var line = lines[i].Trim();
            if (!line.StartsWith('{')) continue;
            try
            {
                return JsonDocument.Parse(line);
            }
            catch (JsonException)
            {
                // Keep scanning upward for the engine's JSON line.
            }
        }
        return null;
    }

    internal static string? GetString(JsonElement root, string name)
    {
        if (root.ValueKind != JsonValueKind.Object || !root.TryGetProperty(name, out var el)) return null;
        return el.ValueKind switch
        {
            JsonValueKind.String => el.GetString(),
            JsonValueKind.Number => el.GetRawText(),
            JsonValueKind.True => "true",
            JsonValueKind.False => "false",
            _ => null
        };
    }

    internal static bool GetBool(JsonElement root, string name)
    {
        if (root.ValueKind != JsonValueKind.Object || !root.TryGetProperty(name, out var el)) return false;
        return el.ValueKind == JsonValueKind.True;
    }

    internal static bool? GetNullableBool(JsonElement root, string name)
    {
        if (root.ValueKind != JsonValueKind.Object || !root.TryGetProperty(name, out var el)) return null;
        if (el.ValueKind == JsonValueKind.True) return true;
        if (el.ValueKind == JsonValueKind.False) return false;
        return null;
    }

    internal static string[]? GetStringArray(JsonElement root, string name)
    {
        if (root.ValueKind != JsonValueKind.Object || !root.TryGetProperty(name, out var el)) return null;
        if (el.ValueKind != JsonValueKind.Array) return null;
        var list = new List<string>();
        foreach (var item in el.EnumerateArray())
        {
            if (item.ValueKind == JsonValueKind.String)
            {
                var s = item.GetString();
                if (!string.IsNullOrEmpty(s)) list.Add(s);
            }
        }
        return list.Count > 0 ? list.ToArray() : null;
    }

    internal static int? GetInt(JsonElement root, string name)
    {
        if (root.ValueKind != JsonValueKind.Object || !root.TryGetProperty(name, out var el)) return null;
        if (el.ValueKind == JsonValueKind.Number && el.TryGetInt32(out var v)) return v;
        if (el.ValueKind == JsonValueKind.String && int.TryParse(el.GetString(), NumberStyles.Integer, CultureInfo.InvariantCulture, out var s)) return s;
        return null;
    }

    internal static double? GetDouble(JsonElement root, string name)
    {
        if (root.ValueKind != JsonValueKind.Object || !root.TryGetProperty(name, out var el)) return null;
        if (el.ValueKind == JsonValueKind.Number && el.TryGetDouble(out var v)) return v;
        if (el.ValueKind == JsonValueKind.String && double.TryParse(el.GetString(), NumberStyles.Float, CultureInfo.InvariantCulture, out var s)) return s;
        return null;
    }

    private static string FirstNonEmpty(params string[] values)
    {
        foreach (var v in values)
            if (!string.IsNullOrWhiteSpace(v)) return v.Trim();
        return "";
    }

    private static string Shorten(string s, int max)
    {
        s = s.Replace("\r", "").Replace("\n", " | ");
        return s.Length <= max ? s : s[..max] + "…";
    }
}
