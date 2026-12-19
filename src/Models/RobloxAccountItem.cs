using System.Collections.ObjectModel;
using System.ComponentModel;
using System.Globalization;
using System.Runtime.CompilerServices;
using System.Windows;
using System.Windows.Media;
using Haumea.Services;

namespace Haumea;

public enum MultiInstanceState
{
    Offline,
    Launching,
    Running,
    Fault
}

public sealed class MultiScriptChoice
{
    public string Name { get; init; } = "";
    public string Path { get; init; } = "";
    public string Meta { get; init; } = "";

    // WPF's ComboBox selection box falls back to ToString() when no item
    // template is generated, so keep the friendly script name there.
    public override string ToString() => Name;
}

// One row in the Multi-Accounts view: a saved Roblox account plus the live
// state of the Roblox instance launched for it and the script picked for it.
public sealed class RobloxAccountItem : INotifyPropertyChanged
{
    private static readonly Brush ColorOffline = Frozen("#8190B8");
    private static readonly Brush ColorLaunching = Frozen("#E8BD6B");
    private static readonly Brush ColorRunning = Frozen("#6EE7B7");
    private static readonly Brush ColorFault = Frozen("#FF9FB8");
    private static readonly Brush ColorResultOk = Frozen("#6EE7B7");
    private static readonly Brush ColorResultWarn = Frozen("#FFD166");
    private static readonly Brush ColorResultError = Frozen("#FF9FB8");
    private static readonly Brush ColorResultMuted = Frozen("#8190B8");

    private RobloxAccount _account;
    private string _selectedScriptPath;
    private bool _isExecuting;
    private int _pid;
    private bool _launching;
    private string _error = "";
    private string _lastResultText = "";
    private Brush _lastResultColor = ColorResultMuted;

    public RobloxAccountItem(RobloxAccount account)
    {
        _account = account;
        _selectedScriptPath = account.LastScriptPath ?? "";
    }

    public event PropertyChangedEventHandler? PropertyChanged;

    public RobloxAccount Account => _account;

    public string Id => _account.Id;

    public long UserId => _account.UserId;

    public string Username => _account.Username;

    public string DisplayName => string.IsNullOrWhiteSpace(_account.DisplayName) ? _account.Username : _account.DisplayName;

    public string Handle => "@" + _account.Username;

    public string Initial
    {
        get
        {
            string source = DisplayName.Trim();
            if (source.Length == 0) source = _account.Username.Trim();
            return source.Length == 0 ? "?" : source[..1].ToUpperInvariant();
        }
    }

    public void ReplaceAccount(RobloxAccount account)
    {
        _account = account;
        Raise(nameof(DisplayName));
        Raise(nameof(Username));
        Raise(nameof(Handle));
        Raise(nameof(Initial));
        Raise(nameof(UserId));
        Raise(nameof(SelectedScriptPath));
    }

    // ---------- Script picker ----------

    public ObservableCollection<MultiScriptChoice> Scripts { get; } = new();

    private bool _updatingScripts;

    public string SelectedScriptPath
    {
        get => _selectedScriptPath;
        set
        {
            if (_updatingScripts) return;
            string next = value ?? "";
            if (string.Equals(_selectedScriptPath, next, StringComparison.Ordinal)) return;
            _selectedScriptPath = next;
            _account.LastScriptPath = next;
            Raise();
            Raise(nameof(CanExecute));
        }
    }

    public void SetScripts(IReadOnlyList<MultiScriptChoice> choices)
    {
        string previous = _selectedScriptPath;
        string next;
        if (previous.Length > 0 && choices.Any(c => string.Equals(c.Path, previous, StringComparison.OrdinalIgnoreCase)))
            next = choices.First(c => string.Equals(c.Path, previous, StringComparison.OrdinalIgnoreCase)).Path;
        else
            next = choices.Count > 0 ? choices[0].Path : "";

        _updatingScripts = true;
        try
        {
            Scripts.Clear();
            foreach (var choice in choices) Scripts.Add(choice);
            _selectedScriptPath = next;
            _account.LastScriptPath = next;
        }
        finally
        {
            _updatingScripts = false;
        }
        Raise(nameof(SelectedScriptPath));
        Raise(nameof(CanExecute));
    }

    // ---------- Instance state ----------

    public MultiInstanceState State =>
        _launching ? MultiInstanceState.Launching
        : _pid > 0 ? MultiInstanceState.Running
        : _error.Length > 0 ? MultiInstanceState.Fault
        : MultiInstanceState.Offline;

    public int Pid => _pid;

    public bool IsExecuting => _isExecuting;

    public string StatusText => State switch
    {
        MultiInstanceState.Launching => "LAUNCHING...",
        MultiInstanceState.Running => "RUNNING",
        MultiInstanceState.Fault => "FAULT",
        _ => "OFFLINE"
    };

    public Brush StatusColor => State switch
    {
        MultiInstanceState.Launching => ColorLaunching,
        MultiInstanceState.Running => ColorRunning,
        MultiInstanceState.Fault => ColorFault,
        _ => ColorOffline
    };

    public string StatusDetail
    {
        get
        {
            if (_launching) return "Fetching auth ticket and opening Roblox...";
            if (_pid > 0) return $"PID {_pid.ToString(CultureInfo.InvariantCulture)} · RobloxPlayerBeta · User {UserId.ToString(CultureInfo.InvariantCulture)}";
            if (_error.Length > 0) return _error;
            return "Offline · saved session ready";
        }
    }

    public string LaunchLabel => State switch
    {
        MultiInstanceState.Launching => "Launching...",
        MultiInstanceState.Running => "Online",
        _ => "Launch"
    };

    public bool CanLaunch => !_launching && _pid <= 0;
    public bool CanClose => _pid > 0 && !_launching;
    public bool CanRemove => !_launching && _pid <= 0 && !_isExecuting;
    public bool CanExecute => _pid > 0 && !_isExecuting && !string.IsNullOrWhiteSpace(_selectedScriptPath);
    public bool ScriptsEnabled => !_isExecuting;

    public string LastResultText => _lastResultText;

    public Brush LastResultColor => _lastResultColor;

    public Visibility LastResultVisibility => string.IsNullOrWhiteSpace(_lastResultText) ? Visibility.Collapsed : Visibility.Visible;

    public void SetLaunching()
    {
        _launching = true;
        _pid = 0;
        _error = "";
        RaiseState();
    }

    public void SetRunning(int pid)
    {
        _launching = false;
        _pid = pid;
        _error = "";
        RaiseState();
    }

    public void SetOffline(string? reason = null)
    {
        _launching = false;
        _pid = 0;
        _error = reason ?? "";
        RaiseState();
    }

    public void SetFault(string error)
    {
        _launching = false;
        _pid = 0;
        _error = string.IsNullOrWhiteSpace(error) ? "Launch failed." : error;
        RaiseState();
    }

    public void SetExecuting(bool executing)
    {
        if (_isExecuting == executing) return;
        _isExecuting = executing;
        Raise(nameof(IsExecuting));
        RaiseState();
    }

    public void SetLastResult(bool ok, string text, bool warn = false)
    {
        _lastResultText = text ?? "";
        _lastResultColor = !ok ? ColorResultError : warn ? ColorResultWarn : ColorResultOk;
        Raise(nameof(LastResultText));
        Raise(nameof(LastResultColor));
        Raise(nameof(LastResultVisibility));
    }

    private void RaiseState()
    {
        Raise(nameof(State));
        Raise(nameof(Pid));
        Raise(nameof(StatusText));
        Raise(nameof(StatusColor));
        Raise(nameof(StatusDetail));
        Raise(nameof(LaunchLabel));
        Raise(nameof(CanLaunch));
        Raise(nameof(CanClose));
        Raise(nameof(CanRemove));
        Raise(nameof(CanExecute));
        Raise(nameof(ScriptsEnabled));
    }

    private void Raise([CallerMemberName] string? propertyName = null) =>
        PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(propertyName));

    private static Brush Frozen(string hex)
    {
        var brush = new SolidColorBrush((Color)ColorConverter.ConvertFromString(hex));
        brush.Freeze();
        return brush;
    }
}
