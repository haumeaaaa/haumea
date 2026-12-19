using System.ComponentModel;
using System.Globalization;
using System.Runtime.CompilerServices;
using System.Windows;
using System.Windows.Media;
using Haumea.Services;

namespace Haumea;

public enum TabRunPhase
{
    Idle,
    Queued,
    Running,
    Ok,
    Fault
}

// Per-tab document + run state. Inactive tabs only keep their data here,
// so opening many tabs never creates extra editors or engine processes.
public sealed class ScriptTab : INotifyPropertyChanged
{
    private static readonly Brush DotIdle = Frozen("#7F8FB8");
    private static readonly Brush DotDirty = Frozen("#FFD166");
    private static readonly Brush DotQueued = Frozen("#A78BFA");
    private static readonly Brush DotRunning = Frozen("#79E2FF");
    private static readonly Brush DotOk = Frozen("#6EE7B7");
    private static readonly Brush DotFault = Frozen("#FF7A9C");

    private static readonly Brush StatusSavedFg = Frozen("#6EE7B7");
    private static readonly Brush StatusSavedBorder = Tint("#6EE7B7", 0x66);
    private static readonly Brush StatusSavedBg = Tint("#6EE7B7", 0x1F);
    private static readonly Brush StatusInfoFg = Frozen("#79E2FF");
    private static readonly Brush StatusInfoBorder = Tint("#79E2FF", 0x66);
    private static readonly Brush StatusInfoBg = Tint("#79E2FF", 0x21);
    private static readonly Brush StatusWarnFg = Frozen("#FFD166");
    private static readonly Brush StatusWarnBorder = Tint("#FFD166", 0x66);
    private static readonly Brush StatusWarnBg = Tint("#FFD166", 0x1F);
    private static readonly Brush StatusErrorFg = Frozen("#FF9FB8");
    private static readonly Brush StatusErrorBorder = Tint("#FF7A9C", 0x80);
    private static readonly Brush StatusErrorBg = Tint("#FF7A9C", 0x26);

    private static readonly Brush BadgeIdleBg = Tint("#8190B8", 0x24);
    private static readonly Brush BadgeIdleFg = Frozen("#9AA9CF");
    private static readonly Brush BadgeQueuedBg = Tint("#A78BFA", 0x26);
    private static readonly Brush BadgeQueuedFg = Frozen("#C4B5FD");
    private static readonly Brush BadgeRunningBg = Tint("#79E2FF", 0x26);
    private static readonly Brush BadgeRunningFg = Frozen("#79E2FF");
    private static readonly Brush BadgeOkBg = Tint("#6EE7B7", 0x26);
    private static readonly Brush BadgeOkFg = Frozen("#6EE7B7");
    private static readonly Brush BadgeWarnBg = Tint("#FFD166", 0x26);
    private static readonly Brush BadgeWarnFg = Frozen("#FFD166");
    private static readonly Brush BadgeFaultBg = Tint("#FF7A9C", 0x26);
    private static readonly Brush BadgeFaultFg = Frozen("#FF9FB8");

    private static readonly Brush RunTextQueued = Frozen("#C4B5FD");
    private static readonly Brush RunTextRunning = Frozen("#79E2FF");
    private static readonly Brush RunTextOk = Frozen("#6EE7B7");
    private static readonly Brush RunTextWarn = Frozen("#FFD166");
    private static readonly Brush RunTextFault = Frozen("#FF7A9C");
    private static readonly Brush DetailError = Frozen("#FF9FB8");
    private static readonly Brush DetailWarn = Frozen("#FFD166");
    private static readonly Brush DetailNeutral = Frozen("#8190B8");

    private string _fileName;
    private string _content;
    private string? _savedContent;
    private string? _sourcePath;
    private string? _savedFileName;
    private bool _saveFailed;
    private bool _isRenaming;
    private string _renameDraft = "";

    private TabRunPhase _runPhase = TabRunPhase.Idle;
    private string _runBadge = "IDLE";
    private Brush _badgeBackground = BadgeIdleBg;
    private Brush _badgeForeground = BadgeIdleFg;
    private string _runHeadline = "Nothing launched from this tab yet.";
    private string _runDetail = "";
    private Brush _runDetailBrush = DetailNeutral;
    private string _runTarget = "—";
    private string _runToken = "—";
    private string _runFooter = "No launches from this tab yet.";
    private string _runShort = "";
    private Brush _runShortBrush = RunTextRunning;

    public ScriptTab(string fileName, string content, string? sourcePath = null, string? savedContent = null)
    {
        _fileName = fileName;
        _content = content ?? "";
        _sourcePath = sourcePath;
        _savedContent = savedContent;
        _savedFileName = string.IsNullOrEmpty(sourcePath) ? null : System.IO.Path.GetFileName(sourcePath);
    }

    public event PropertyChangedEventHandler? PropertyChanged;

    public string FileName
    {
        get => _fileName;
        set
        {
            string next = value ?? "";
            if (string.Equals(_fileName, next, StringComparison.Ordinal)) return;
            _fileName = next;
            if (_saveFailed) _saveFailed = false;
            Raise(nameof(FileName));
            RaiseNameDependent();
        }
    }

    public string Content
    {
        get => _content;
        set
        {
            string next = value ?? "";
            if (string.Equals(_content, next, StringComparison.Ordinal)) return;
            _content = next;
            if (_saveFailed) _saveFailed = false;
            Raise(nameof(Content));
            RaiseSaveState();
        }
    }

    public string? SourcePath => _sourcePath;

    public string? SavedContent => _savedContent;

    public string? SavedFileName => _savedFileName;

    public string PathDisplay => string.IsNullOrEmpty(_sourcePath) ? "Not saved to disk yet" : _sourcePath!;

    public string PathTooltip => PathDisplay;

    public bool IsRenaming => _isRenaming;

    public string RenameDraft
    {
        get => _renameDraft;
        set
        {
            string next = value ?? "";
            if (string.Equals(_renameDraft, next, StringComparison.Ordinal)) return;
            _renameDraft = next;
            Raise();
        }
    }

    public bool IsDirty =>
        _savedContent is null
        || !string.Equals(_content, _savedContent, StringComparison.Ordinal)
        || !IsNameOnDisk;

    private bool IsNameOnDisk =>
        !string.IsNullOrEmpty(_sourcePath)
        && !string.IsNullOrEmpty(_savedFileName)
        && string.Equals(_savedFileName, _fileName, StringComparison.OrdinalIgnoreCase);

    public string DisplayTitle
    {
        get
        {
            string name = (_fileName ?? "").Trim();
            return name.Length == 0 ? "untitled.luau" : name;
        }
    }

    public string SaveStatusText
    {
        get
        {
            if (_saveFailed) return "SAVE FAILED";
            if (!IsDirty) return "SAVED";
            return _savedContent is null || string.IsNullOrEmpty(_sourcePath)
                ? "NEW · UNSAVED"
                : "UNSAVED EDITS";
        }
    }

    public Brush SaveStatusBrush => SaveStatusText switch
    {
        "SAVED" => StatusSavedFg,
        "SAVE FAILED" => StatusErrorFg,
        "NEW · UNSAVED" => StatusInfoFg,
        _ => StatusWarnFg
    };

    public Brush SaveStatusBorder => SaveStatusText switch
    {
        "SAVED" => StatusSavedBorder,
        "SAVE FAILED" => StatusErrorBorder,
        "NEW · UNSAVED" => StatusInfoBorder,
        _ => StatusWarnBorder
    };

    public Brush SaveStatusBackground => SaveStatusText switch
    {
        "SAVED" => StatusSavedBg,
        "SAVE FAILED" => StatusErrorBg,
        "NEW · UNSAVED" => StatusInfoBg,
        _ => StatusWarnBg
    };

    public string Tooltip
    {
        get
        {
            string path = string.IsNullOrEmpty(_sourcePath) ? "Not saved to disk yet" : _sourcePath!;
            return $"{DisplayTitle}\n{SaveStatusText} · {RunBadge}\n{path}\nDouble-click the name to rename";
        }
    }

    public int CaretOffset { get; set; }
    public int CaretLine { get; set; } = 1;
    public int CaretCol { get; set; } = 1;
    public int LineCount { get; set; } = 1;
    public bool IsClosed { get; set; }

    // ---------- Run state ----------

    public TabRunPhase RunPhase => _runPhase;

    public bool IsRunActive => _runPhase is TabRunPhase.Queued or TabRunPhase.Running;

    public Brush TabDotBrush
    {
        get
        {
            if (_runPhase == TabRunPhase.Queued) return DotQueued;
            if (_runPhase == TabRunPhase.Running) return DotRunning;
            if (IsDirty) return DotDirty;
            if (_runPhase == TabRunPhase.Ok) return DotOk;
            if (_runPhase == TabRunPhase.Fault) return DotFault;
            return DotIdle;
        }
    }

    public string RunBadge => _runBadge;

    public Brush BadgeBackground => _badgeBackground;

    public Brush BadgeForeground => _badgeForeground;

    public string RunHeadline => _runHeadline;

    public string RunDetail => _runDetail;

    public Brush RunDetailBrush => _runDetailBrush;

    public Visibility RunDetailVisibility => string.IsNullOrWhiteSpace(_runDetail) ? Visibility.Collapsed : Visibility.Visible;

    public string RunTarget => _runTarget;

    public string RunToken => _runToken;

    public string RunFooter => _runFooter;

    public string RunShort => _runShort;

    public Brush RunShortBrush => _runShortBrush;

    public Visibility RunShortVisibility => string.IsNullOrWhiteSpace(_runShort) ? Visibility.Collapsed : Visibility.Visible;

    // ---------- Document mutations ----------

    public void BeginRename()
    {
        _renameDraft = _fileName ?? "";
        Raise(nameof(RenameDraft));
        if (_isRenaming) return;
        _isRenaming = true;
        Raise(nameof(IsRenaming));
    }

    public void CancelRename()
    {
        if (!_isRenaming) return;
        _isRenaming = false;
        Raise(nameof(IsRenaming));
    }

    // Rename an unsaved (or not-yet-moved) tab: only the document name changes.
    public void RenameTo(string fileName)
    {
        string next = fileName ?? "";
        if (_isRenaming)
        {
            _isRenaming = false;
            Raise(nameof(IsRenaming));
        }
        if (string.Equals(_fileName, next, StringComparison.Ordinal)) return;
        _fileName = next;
        if (_saveFailed) _saveFailed = false;
        Raise(nameof(FileName));
        RaiseNameDependent();
    }

    // Rename a tab that already lives on disk: the backing file moved with it.
    public void MarkRenamedOnDisk(string sourcePath, string fileName)
    {
        _sourcePath = sourcePath;
        _savedFileName = fileName;
        _fileName = fileName;
        _saveFailed = false;
        _isRenaming = false;
        Raise(nameof(IsRenaming));
        Raise(nameof(SourcePath));
        Raise(nameof(SavedFileName));
        Raise(nameof(FileName));
        Raise(nameof(PathDisplay));
        Raise(nameof(PathTooltip));
        RaiseNameDependent();
    }

    public void MarkSaved(string sourcePath, string fileName)
    {
        _sourcePath = sourcePath;
        _savedFileName = fileName;
        _fileName = fileName;
        _savedContent = _content;
        _saveFailed = false;
        _isRenaming = false;
        Raise(nameof(IsRenaming));
        Raise(nameof(SourcePath));
        Raise(nameof(SavedContent));
        Raise(nameof(SavedFileName));
        Raise(nameof(FileName));
        Raise(nameof(PathDisplay));
        Raise(nameof(PathTooltip));
        RaiseNameDependent();
    }

    public void MarkSaveFailed()
    {
        if (_saveFailed) return;
        _saveFailed = true;
        RaiseSaveState();
    }

    // The backing file was removed from BELT: keep the text, but it is now unsaved.
    public void MarkMissingOnDisk()
    {
        _sourcePath = null;
        _savedFileName = null;
        _savedContent = null;
        _saveFailed = false;
        Raise(nameof(SourcePath));
        Raise(nameof(SavedContent));
        Raise(nameof(SavedFileName));
        Raise(nameof(PathDisplay));
        Raise(nameof(PathTooltip));
        RaiseSaveState();
    }

    // ---------- Run mutations ----------

    public void MarkQueued(string label)
    {
        _runPhase = TabRunPhase.Queued;
        _runBadge = "QUEUED";
        _badgeBackground = BadgeQueuedBg;
        _badgeForeground = BadgeQueuedFg;
        _runHeadline = $"Waiting for engine · {label}";
        _runDetail = "";
        _runDetailBrush = DetailNeutral;
        _runTarget = "—";
        _runToken = "—";
        _runFooter = $"Queued {label} · waiting for the engine";
        _runShort = "WAIT";
        _runShortBrush = RunTextQueued;
        RaiseRunState();
    }

    public void MarkRunning(string targetTitle, int pid, string label)
    {
        _runPhase = TabRunPhase.Running;
        _runBadge = "RUNNING";
        _badgeBackground = BadgeRunningBg;
        _badgeForeground = BadgeRunningFg;
        _runHeadline = $"Executing on {targetTitle}…";
        _runDetail = "";
        _runDetailBrush = DetailNeutral;
        _runTarget = $"PID {pid.ToString(CultureInfo.InvariantCulture)}";
        _runToken = "—";
        _runFooter = $"Executing {label} on PID {pid.ToString(CultureInfo.InvariantCulture)}…";
        _runShort = "RUN";
        _runShortBrush = RunTextRunning;
        RaiseRunState();
    }

    public void MarkEmpty(string label)
    {
        _runPhase = TabRunPhase.Fault;
        _runBadge = "EMPTY";
        _badgeBackground = BadgeWarnBg;
        _badgeForeground = BadgeWarnFg;
        _runHeadline = "Nothing to launch";
        _runDetail = "Write or load some Luau in this tab before executing.";
        _runDetailBrush = DetailWarn;
        _runTarget = "—";
        _runToken = "—";
        _runFooter = $"Last launch: Nothing to launch · {label}";
        _runShort = "ERR";
        _runShortBrush = RunTextWarn;
        RaiseRunState();
    }

    public void ApplyResult(EngineResult r, PlanetInfo? target, string label, string badge, string headline)
    {
        bool ok = r.Ok;
        bool warn = ok && r.Status == "running";
        _runPhase = ok ? TabRunPhase.Ok : TabRunPhase.Fault;
        _runBadge = badge;
        if (ok && !warn)
        {
            _badgeBackground = BadgeOkBg;
            _badgeForeground = BadgeOkFg;
        }
        else if (warn)
        {
            _badgeBackground = BadgeWarnBg;
            _badgeForeground = BadgeWarnFg;
        }
        else
        {
            _badgeBackground = BadgeFaultBg;
            _badgeForeground = BadgeFaultFg;
        }

        _runHeadline = headline;
        if (!ok)
        {
            _runDetail = string.IsNullOrWhiteSpace(r.Error) ? r.Status : r.Error!;
            _runDetailBrush = DetailError;
        }
        else if (!string.IsNullOrWhiteSpace(r.Note))
        {
            _runDetail = r.Note!;
            _runDetailBrush = DetailWarn;
        }
        else
        {
            _runDetail = "";
            _runDetailBrush = DetailNeutral;
        }

        _runTarget = r.Target ?? (target != null ? $"PID {target.Pid.ToString(CultureInfo.InvariantCulture)}" : "—");
        _runToken = $"{r.Token ?? "—"} · {(r.PoolLeft.HasValue ? r.PoolLeft.Value.ToString(CultureInfo.InvariantCulture) : "—")}";
        _runFooter = $"Last launch: {headline} · {label}";
        _runShort = ok ? "OK" : "ERR";
        _runShortBrush = ok ? (warn ? RunTextWarn : RunTextOk) : RunTextFault;
        RaiseRunState();
    }

    // ---------- Notification helpers ----------

    private void RaiseNameDependent()
    {
        Raise(nameof(DisplayTitle));
        RaiseSaveState();
    }

    private void RaiseSaveState()
    {
        Raise(nameof(IsDirty));
        Raise(nameof(SaveStatusText));
        Raise(nameof(SaveStatusBrush));
        Raise(nameof(SaveStatusBorder));
        Raise(nameof(SaveStatusBackground));
        Raise(nameof(TabDotBrush));
        Raise(nameof(Tooltip));
    }

    private void RaiseRunState()
    {
        Raise(nameof(RunPhase));
        Raise(nameof(IsRunActive));
        Raise(nameof(TabDotBrush));
        Raise(nameof(RunBadge));
        Raise(nameof(BadgeBackground));
        Raise(nameof(BadgeForeground));
        Raise(nameof(RunHeadline));
        Raise(nameof(RunDetail));
        Raise(nameof(RunDetailBrush));
        Raise(nameof(RunDetailVisibility));
        Raise(nameof(RunTarget));
        Raise(nameof(RunToken));
        Raise(nameof(RunFooter));
        Raise(nameof(RunShort));
        Raise(nameof(RunShortBrush));
        Raise(nameof(RunShortVisibility));
        Raise(nameof(Tooltip));
    }

    private void Raise([CallerMemberName] string? propertyName = null) =>
        PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(propertyName));

    private static Brush Frozen(string hex)
    {
        var brush = new SolidColorBrush((Color)ColorConverter.ConvertFromString(hex));
        brush.Freeze();
        return brush;
    }

    private static Brush Tint(string hex, byte alpha)
    {
        var color = (Color)ColorConverter.ConvertFromString(hex);
        var brush = new SolidColorBrush(Color.FromArgb(alpha, color.R, color.G, color.B));
        brush.Freeze();
        return brush;
    }
}
