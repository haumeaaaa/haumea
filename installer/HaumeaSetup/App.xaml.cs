using System.Windows;

namespace HaumeaSetup;

public partial class App : Application
{
    protected override async void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);
        string[] args = e.Args;
        bool silent = args.Any(a =>
            a.Equals("--silent", StringComparison.OrdinalIgnoreCase) ||
            a.Equals("--headless", StringComparison.OrdinalIgnoreCase));
        if (silent)
        {
            ShutdownMode = ShutdownMode.OnExplicitShutdown;
            var options = InstallerOptions.Parse(args);
            options.Silent = true;
            var result = await InstallerEngine.RunAsync(options, null, CancellationToken.None);
            Shutdown(result.Ok ? 0 : 1);
            return;
        }
        ShutdownMode = ShutdownMode.OnMainWindowClose;
        var window = new MainWindow(args);
        MainWindow = window;
        window.Show();
    }
}
