using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Text;

[assembly: AssemblyTitle("Haumea Loader")]
[assembly: AssemblyDescription("Instalador standalone do Haumea para Windows x64")]
[assembly: AssemblyCompany("Haumea")]
[assembly: AssemblyProduct("Haumea")]
[assembly: AssemblyVersion("1.0.0.0")]
[assembly: AssemblyFileVersion("1.0.0.0")]

namespace Haumea.Loader
{
    internal static class Program
    {
        private const string ResourceName = "HaumeaLoader.cmd";
        private const string Marker = "#__HAUMEA_LOADER_PS__";

        private static int Main(string[] args)
        {
            string scriptPath = null;
            try
            {
                string cmdText;
                using (Stream stream = Assembly.GetExecutingAssembly().GetManifestResourceStream(ResourceName))
                {
                    if (stream == null)
                    {
                        throw new InvalidOperationException("Recurso embutido '" + ResourceName + "' ausente.");
                    }
                    using (StreamReader reader = new StreamReader(stream, new UTF8Encoding(false), true))
                    {
                        cmdText = reader.ReadToEnd();
                    }
                }

                int markerIndex = cmdText.IndexOf(Marker, StringComparison.Ordinal);
                if (markerIndex < 0)
                {
                    throw new InvalidOperationException("Marcador interno do loader ausente.");
                }

                string psBody = cmdText.Substring(markerIndex + Marker.Length);
                scriptPath = Path.Combine(
                    Path.GetTempPath(),
                    "HaumeaLoader." + Process.GetCurrentProcess().Id + "." + Guid.NewGuid().ToString("N") + ".ps1");
                File.WriteAllText(scriptPath, psBody, new UTF8Encoding(true));

                StringBuilder argLine = new StringBuilder();
                if (args != null)
                {
                    for (int i = 0; i < args.Length; i++)
                    {
                        if (i > 0) { argLine.Append(' '); }
                        argLine.Append(QuoteArgument(args[i]));
                    }
                }

                ProcessStartInfo psi = new ProcessStartInfo();
                psi.FileName = "powershell.exe";
                psi.Arguments = "-NoProfile -ExecutionPolicy Bypass -File \"" + scriptPath + "\"" +
                                (argLine.Length > 0 ? " " + argLine.ToString() : string.Empty);
                psi.UseShellExecute = false;
                psi.WorkingDirectory = Environment.CurrentDirectory;
                psi.EnvironmentVariables["HAUMEA_LOADER_SOURCE"] = CurrentExePath();

                int exitCode = 1;
                using (Process process = Process.Start(psi))
                {
                    if (process == null)
                    {
                        throw new InvalidOperationException("Nao foi possivel iniciar o PowerShell.");
                    }
                    process.WaitForExit();
                    exitCode = process.ExitCode;
                }

                if (exitCode != 0)
                {
                    ReportFailure(exitCode);
                }
                return exitCode;
            }
            catch (Exception ex)
            {
                Console.WriteLine();
                Console.WriteLine("Falha ao iniciar o loader: " + ex.Message);
                Pause();
                return 1;
            }
            finally
            {
                if (scriptPath != null)
                {
                    try
                    {
                        if (File.Exists(scriptPath)) { File.Delete(scriptPath); }
                    }
                    catch { }
                }
            }
        }

        private static string CurrentExePath()
        {
            try
            {
                string path = Process.GetCurrentProcess().MainModule.FileName;
                if (!string.IsNullOrEmpty(path)) { return Path.GetFullPath(path); }
            }
            catch { }
            try { return Path.GetFullPath(Assembly.GetExecutingAssembly().Location); }
            catch { return string.Empty; }
        }

        private static void ReportFailure(int code)
        {
            Console.WriteLine();
            Console.WriteLine("Falha na instalacao do Haumea (codigo " + code + "). Veja as mensagens acima e o log indicado.");
            Pause();
        }

        private static void Pause()
        {
            try
            {
                ProcessStartInfo psi = new ProcessStartInfo("cmd.exe", "/d /c pause");
                psi.UseShellExecute = false;
                using (Process process = Process.Start(psi))
                {
                    if (process != null) { process.WaitForExit(); }
                }
            }
            catch { }
        }

        private static string QuoteArgument(string arg)
        {
            if (arg == null) { arg = string.Empty; }
            if (arg.Length == 0) { return "\"\""; }

            bool needsQuotes = false;
            foreach (char c in arg)
            {
                if (char.IsWhiteSpace(c) || c == '"')
                {
                    needsQuotes = true;
                    break;
                }
            }
            if (!needsQuotes) { return arg; }

            StringBuilder sb = new StringBuilder();
            sb.Append('"');
            int backslashes = 0;
            foreach (char c in arg)
            {
                if (c == '\\')
                {
                    backslashes++;
                    continue;
                }
                if (c == '"')
                {
                    sb.Append('\\', backslashes * 2 + 1);
                    sb.Append('"');
                    backslashes = 0;
                    continue;
                }
                if (backslashes > 0)
                {
                    sb.Append('\\', backslashes);
                    backslashes = 0;
                }
                sb.Append(c);
            }
            if (backslashes > 0)
            {
                sb.Append('\\', backslashes * 2);
            }
            sb.Append('"');
            return sb.ToString();
        }
    }
}
