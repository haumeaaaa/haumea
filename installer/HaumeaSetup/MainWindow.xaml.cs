using System.Collections.ObjectModel;
using System.ComponentModel;
using System.IO;
using System.Runtime.CompilerServices;
using System.Windows;
using System.Windows.Input;
using System.Windows.Media;

namespace HaumeaSetup;

public partial class MainWindow : Window
{
    private readonly InstallerOptions _options;
    private readonly Dictionary<string, StepItem> _stepsById = new(StringComparer.OrdinalIgnoreCase);
    private CancellationTokenSource? _cts;
    private bool _installing;
    private bool _finished;
    private bool _succeeded;

    public ObservableCollection<StepItem> Steps { get; } = new();

    public MainWindow(string[] args)
    {
        _options = InstallerOptions.Parse(args);
        InstallerTheme.Initialize(_options.DataDir);
        InstallerTheme.Apply(Application.Current);
        InitializeComponent();
        DataContext = this;
        DestinationText.Text = "Destino: " + _options.InstallDir;
        DestinationText.ToolTip = _options.InstallDir;
        BuildStepList();
    }

    private void BuildStepList()
    {
        Steps.Clear();
        _stepsById.Clear();
        foreach (var def in InstallerEngine.StepDefs)
        {
            var item = new StepItem(def.Id, def.Title);
            Steps.Add(item);
            _stepsById[def.Id] = item;
        }
    }

    private void TitleBar_MouseLeftButtonDown(object sender, MouseButtonEventArgs e)
    {
        if (e.ButtonState == MouseButtonState.Pressed) DragMove();
    }

    private void CloseButton_Click(object sender, RoutedEventArgs e)
    {
        if (_installing)
        {
            _cts?.Cancel();
            return;
        }
        Close();
    }

    private void DetailsButton_Click(object sender, RoutedEventArgs e)
    {
        bool show = LogPanel.Visibility != Visibility.Visible;
        LogPanel.Visibility = show ? Visibility.Visible : Visibility.Collapsed;
        DetailsButton.Content = show ? "Ocultar detalhes técnicos ▴" : "Mostrar detalhes técnicos ▾";
    }

    private async void InstallButton_Click(object sender, RoutedEventArgs e)
    {
        if (_installing) return;
        if (_finished && _succeeded)
        {
            Close();
            return;
        }

        _installing = true;
        _finished = false;
        _succeeded = false;
        ErrorBox.Visibility = Visibility.Collapsed;
        LogBox.Clear();
        BuildStepList();
        Bar.Value = 0;
        PercentText.Text = "0%";
        StatusText.Text = "Instalando...";
        DetailText.Text = "Preparando instalação...";
        InstallButton.Content = "Instalando...";
        InstallButton.IsEnabled = false;
        CloseButton.ToolTip = "Cancelar instalação";
        _cts = new CancellationTokenSource();

        var progress = new Progress<InstallerProgress>(ApplyProgress);
        InstallResult result;
        try
        {
            result = await Task.Run(() => InstallerEngine.RunAsync(_options, progress, _cts.Token));
        }
        catch (Exception ex)
        {
            result = new InstallResult { Ok = false, Error = ex.Message, InstallDir = _options.InstallDir, DataDir = _options.DataDir };
        }
        finally
        {
            _cts?.Dispose();
            _cts = null;
            _installing = false;
        }

        _finished = true;
        _succeeded = result.Ok;
        CloseButton.ToolTip = "Fechar";
        InstallButton.IsEnabled = true;

        if (result.Ok)
        {
            Bar.Value = 100;
            PercentText.Text = "100%";
            StatusText.Text = "Instalação concluída";
            DetailText.Text = result.Launched
                ? "Haumea instalado e aberto. Use sua key e faça login para entrar."
                : "Haumea instalado em " + result.InstallDir;
            if (result.Warnings.Count > 0)
                DetailText.Text = string.Join(" · ", result.Warnings);
            InstallButton.Content = "Fechar";
        }
        else
        {
            StatusText.Text = result.Error == "Instalação cancelada." ? "Instalação cancelada" : "Não foi possível concluir a instalação";
            DetailText.Text = "Veja o erro abaixo. O log completo está em " + result.LogPath;
            ErrorText.Text = result.Error;
            ErrorBox.Visibility = Visibility.Visible;
            InstallButton.Content = "Tentar novamente";
        }
    }

    private void ApplyProgress(InstallerProgress p)
    {
        if (!_stepsById.TryGetValue(p.StepId, out var current)) return;

        foreach (var def in InstallerEngine.StepDefs)
        {
            var item = _stepsById[def.Id];
            if (!string.Equals(def.Id, p.StepId, StringComparison.OrdinalIgnoreCase))
            {
                if (item.State == StepState.Running) item.SetState(StepState.Pending, "Aguardando");
                continue;
            }
            current.SetState(p.Status switch
            {
                StepStatus.Running => StepState.Running,
                StepStatus.Done => StepState.Done,
                StepStatus.Warning => StepState.Warning,
                StepStatus.Failed => StepState.Failed,
                _ => StepState.Pending
            }, p.Detail);
        }

        Bar.Value = Math.Clamp(p.OverallPercent, 0, 100);
        PercentText.Text = Math.Round(p.OverallPercent) + "%";
        StatusText.Text = current.Title;
        DetailText.Text = p.Detail;
        if (!string.IsNullOrEmpty(p.LogLine))
        {
            LogBox.AppendText(p.LogLine + Environment.NewLine);
            LogBox.ScrollToEnd();
        }
    }
}

public enum StepState
{
    Pending,
    Running,
    Done,
    Warning,
    Failed
}

public sealed class StepItem : INotifyPropertyChanged
{
    private static Brush PendingBg => InstallerTheme.Brush("StepPendingBg");
    private static Brush PendingFg => InstallerTheme.Brush("StepPendingFg");
    private static Brush RunningBg => InstallerTheme.Brush("StepRunningBg");
    private static Brush RunningFg => InstallerTheme.Brush("StepRunningFg");
    private static Brush DoneBg => InstallerTheme.Brush("StepDoneBg");
    private static Brush DoneFg => InstallerTheme.Brush("StepDoneFg");
    private static Brush WarningBg => InstallerTheme.Brush("StepWarningBg");
    private static Brush WarningFg => InstallerTheme.Brush("StepWarningFg");
    private static Brush FailedBg => InstallerTheme.Brush("StepFailedBg");
    private static Brush FailedFg => InstallerTheme.Brush("StepFailedFg");
    private static Brush TitleDefault => InstallerTheme.Brush("StepTitleDefault");
    private static Brush TitleActive => InstallerTheme.Brush("StepTitleActive");
    private static Brush TitleMuted => InstallerTheme.Brush("StepTitleDefault");

    private StepState _state = StepState.Pending;
    private string _detail = "Aguardando";
    private Brush _badgeBrush = PendingBg;
    private Brush _glyphBrush = PendingFg;
    private Brush _titleBrush = TitleDefault;
    private string _glyph = "•";

    public string Id { get; }
    public string Title { get; }

    public StepState State => _state;
    public string Detail => _detail;
    public Brush BadgeBrush => _badgeBrush;
    public Brush GlyphBrush => _glyphBrush;
    public Brush TitleBrush => _titleBrush;
    public string Glyph => _glyph;

    public StepItem(string id, string title)
    {
        Id = id;
        Title = title;
    }

    public void SetState(StepState state, string detail)
    {
        bool changed = _state != state || _detail != detail;
        _state = state;
        _detail = string.IsNullOrWhiteSpace(detail) ? _detail : detail;
        switch (state)
        {
            case StepState.Running:
                _badgeBrush = RunningBg;
                _glyphBrush = RunningFg;
                _titleBrush = TitleActive;
                _glyph = "…";
                break;
            case StepState.Done:
                _badgeBrush = DoneBg;
                _glyphBrush = DoneFg;
                _titleBrush = TitleActive;
                _glyph = "✓";
                break;
            case StepState.Warning:
                _badgeBrush = WarningBg;
                _glyphBrush = WarningFg;
                _titleBrush = TitleActive;
                _glyph = "!";
                break;
            case StepState.Failed:
                _badgeBrush = FailedBg;
                _glyphBrush = FailedFg;
                _titleBrush = TitleActive;
                _glyph = "✕";
                break;
            default:
                _badgeBrush = PendingBg;
                _glyphBrush = PendingFg;
                _titleBrush = TitleDefault;
                _glyph = "•";
                break;
        }
        if (changed) RaiseAll();
    }

    private void RaiseAll()
    {
        OnPropertyChanged(nameof(State));
        OnPropertyChanged(nameof(Detail));
        OnPropertyChanged(nameof(BadgeBrush));
        OnPropertyChanged(nameof(GlyphBrush));
        OnPropertyChanged(nameof(TitleBrush));
        OnPropertyChanged(nameof(Glyph));
    }

    public event PropertyChangedEventHandler? PropertyChanged;

    private void OnPropertyChanged([CallerMemberName] string? name = null)
        => PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(name));
}
