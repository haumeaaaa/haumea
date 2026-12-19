namespace Haumea.Services;

public enum AutoRunState
{
    Stopped,
    Waiting,
    Running,
    PausedNoTarget,
    PausedLocked
}

// Pure scheduling state machine for Auto-Execute. The window feeds it elapsed
// time on every tick and drains a single run at a time through the normal
// launch queue, so the controller never overlaps executions on its own.
public sealed class AutoExecuteController
{
    public const double MinIntervalSeconds = 1.0;
    public const double MaxIntervalSeconds = 120.0;
    public const double DefaultIntervalSeconds = 3.0;

    public bool Enabled { get; private set; }
    public double IntervalSeconds { get; private set; } = DefaultIntervalSeconds;
    public double ElapsedSeconds { get; private set; }
    public AutoRunState State { get; private set; } = AutoRunState.Stopped;
    public int Runs { get; private set; }
    public int Succeeded { get; private set; }
    public int Failed { get; private set; }
    public string LastScript { get; private set; } = "";
    public string LastMessage { get; private set; } = "Auto-execute is off.";
    public DateTime? LastRunAt { get; private set; }

    private bool _running;
    private bool _fireRequested;

    public static double ClampInterval(double seconds)
    {
        if (double.IsNaN(seconds) || double.IsInfinity(seconds)) return DefaultIntervalSeconds;
        return Math.Clamp(seconds, MinIntervalSeconds, MaxIntervalSeconds);
    }

    public double Progress
    {
        get
        {
            if (!Enabled || State == AutoRunState.Running) return 0;
            return Math.Clamp(ElapsedSeconds / IntervalSeconds, 0, 1);
        }
    }

    public double SecondsToNext
    {
        get
        {
            if (!Enabled || State == AutoRunState.Running) return 0;
            return Math.Max(0, IntervalSeconds - ElapsedSeconds);
        }
    }

    public void Configure(bool enabled, double intervalSeconds)
    {
        IntervalSeconds = ClampInterval(intervalSeconds);
        if (!enabled)
        {
            Enabled = false;
            _fireRequested = false;
            _running = false;
            ElapsedSeconds = 0;
            State = AutoRunState.Stopped;
            if (!LastRunAt.HasValue) LastMessage = "Auto-execute is off.";
            return;
        }
        bool turnedOn = !Enabled;
        Enabled = true;
        if (turnedOn)
        {
            ElapsedSeconds = 0;
            if (State == AutoRunState.Stopped) State = AutoRunState.Waiting;
            if (!LastRunAt.HasValue) LastMessage = "Waiting for the first cycle.";
        }
        if (ElapsedSeconds > IntervalSeconds) ElapsedSeconds = IntervalSeconds;
    }

    public void RequestImmediate()
    {
        if (Enabled && !_running) _fireRequested = true;
    }

    // Advances the countdown by delta. Returns true exactly once per due cycle,
    // when the caller must start a launch and later report it via ApplyResult.
    public bool Advance(TimeSpan delta, bool licensed, bool hasTarget, bool targetBusy)
    {
        if (!Enabled)
        {
            State = AutoRunState.Stopped;
            return false;
        }
        if (_running)
        {
            State = AutoRunState.Running;
            return false;
        }
        if (!licensed)
        {
            State = AutoRunState.PausedLocked;
            return false;
        }
        if (!hasTarget)
        {
            State = AutoRunState.PausedNoTarget;
            return false;
        }
        if (targetBusy)
        {
            State = AutoRunState.Waiting;
            return false;
        }

        State = AutoRunState.Waiting;
        double step = Math.Max(0, delta.TotalSeconds);
        if (step > 0) ElapsedSeconds = Math.Min(IntervalSeconds, ElapsedSeconds + step);

        if (_fireRequested || ElapsedSeconds >= IntervalSeconds)
        {
            _fireRequested = false;
            ElapsedSeconds = 0;
            _running = true;
            State = AutoRunState.Running;
            Runs++;
            LastRunAt = DateTime.Now;
            LastScript = "";
            LastMessage = "Running…";
            return true;
        }
        return false;
    }

    public void ApplyResult(bool ok, string scriptLabel, string message)
    {
        _running = false;
        if (ok) Succeeded++; else Failed++;
        LastScript = scriptLabel ?? "";
        LastMessage = message ?? "";
        State = Enabled ? AutoRunState.Waiting : AutoRunState.Stopped;
    }

    public void ResetCounters()
    {
        Runs = 0;
        Succeeded = 0;
        Failed = 0;
        LastRunAt = null;
        LastScript = "";
        LastMessage = Enabled ? "Waiting for the next cycle." : "Auto-execute is off.";
    }

    public string StateHeadline() => !Enabled
        ? "STOPPED"
        : State switch
        {
            AutoRunState.Running => "RUNNING",
            AutoRunState.PausedLocked => "PAUSED",
            AutoRunState.PausedNoTarget => "PAUSED",
            _ => "ACTIVE"
        };

    public string StateDetail(bool hasTarget, bool licensed)
    {
        if (!Enabled) return "Turn on Auto-Execute to run the selected script on a timer.";
        if (!licensed) return "Sign in to resume auto-execute.";
        if (State == AutoRunState.Running) return "Executing the selected script…";
        if (!hasTarget) return "Dock a Roblox instance to resume.";
        double seconds = SecondsToNext;
        return $"Next run in {seconds.ToString("0.0", System.Globalization.CultureInfo.InvariantCulture)}s";
    }
}
