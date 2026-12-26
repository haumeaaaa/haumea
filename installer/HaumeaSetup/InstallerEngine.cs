using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Net.Http;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Microsoft.Win32;

namespace HaumeaSetup;

public static class InstallerEngine
{
    public static readonly StepDef[] StepDefs =
    {
        new() { Id = "prepare",   Title = "Preparando instalação",          Weight = 3 },
        new() { Id = "payload",   Title = "Baixando o Haumea",              Weight = 28 },
        new() { Id = "extract",   Title = "Instalando o executor",          Weight = 20 },
        new() { Id = "python",    Title = "Instalando o Python 3.15",       Weight = 22 },
        new() { Id = "webview2",  Title = "Verificando o WebView2",         Weight = 9 },
        new() { Id = "configure", Title = "Configurando licença e pastas",  Weight = 8 },
        new() { Id = "shortcuts", Title = "Criando atalhos",                Weight = 5 },
        new() { Id = "finish",    Title = "Finalizando",                    Weight = 5 },
    };

    private static readonly HttpClient Http = CreateHttpClient();

    private static HttpClient CreateHttpClient()
    {
        var handler = new SocketsHttpHandler
        {
            AutomaticDecompression = DecompressionMethods.All,
            AllowAutoRedirect = true,
            ConnectTimeout = TimeSpan.FromSeconds(25),
            PooledConnectionLifetime = TimeSpan.FromMinutes(2)
        };
        var client = new HttpClient(handler) { Timeout = Timeout.InfiniteTimeSpan };
        client.DefaultRequestHeaders.UserAgent.ParseAdd("HaumeaSetup/1.0");
        return client;
    }

    public static async Task<InstallResult> RunAsync(InstallerOptions rawOptions, IProgress<InstallerProgress>? progress, CancellationToken ct)
    {
        InstallerOptions opt = rawOptions.Normalize();
        var rep = new Reporter(opt, progress);
        string tempRoot = Path.Combine(Path.GetTempPath(), "HaumeaSetup");
        string payloadZip = Path.Combine(tempRoot, "Haumea-app-win-x64.zip");
        string pythonZip = Path.Combine(tempRoot, "python-3.15-embed-amd64.zip");
        string webviewSetup = Path.Combine(tempRoot, "MicrosoftEdgeWebview2Setup.exe");
        bool payloadDir = false;
        bool payloadIsZip = false;
        string? staging = null;
        ReleaseInfo? release = null;
        try
        {
            Directory.CreateDirectory(tempRoot);

            // 0. prepare ---------------------------------------------------------
            rep.Begin(0, "Conferindo pastas, permissões e processos abertos...");
            ct.ThrowIfCancellationRequested();
            if (string.IsNullOrWhiteSpace(opt.InstallDir) || string.IsNullOrWhiteSpace(opt.DataDir) || string.IsNullOrWhiteSpace(opt.PythonDir))
                throw new InvalidOperationException("Pasta de instalação inválida.");
            Directory.CreateDirectory(opt.DataDir);
            Directory.CreateDirectory(Path.Combine(opt.DataDir, "scripts"));
            Directory.CreateDirectory(opt.InstallDir);
            bool updating = File.Exists(opt.AppExe);
            StopRunningHaumea(opt.InstallDir);
            if (!string.IsNullOrWhiteSpace(opt.PayloadPath))
            {
                string p = Path.GetFullPath(opt.PayloadPath);
                if (Directory.Exists(p))
                {
                    if (!IsValidPayloadDir(p)) throw new InvalidOperationException("A pasta de payload não contém Haumea.exe e engine\\hiiaka.py.");
                    payloadDir = true;
                }
                else if (File.Exists(p) && p.EndsWith(".zip", StringComparison.OrdinalIgnoreCase))
                {
                    ValidatePayloadZip(p);
                    payloadZip = p;
                    payloadIsZip = true;
                }
                else
                {
                    throw new InvalidOperationException("Payload local não encontrado: " + p);
                }
            }
            rep.Complete(updating ? "Instalação anterior detectada · atualizando" : "Pastas prontas em " + opt.InstallDir);

            // 1. payload ---------------------------------------------------------
            if (payloadDir)
            {
                rep.Begin(1, "Usando o pacote local do Haumea...");
                rep.Complete("Pacote local pronto");
            }
            else if (payloadIsZip)
            {
                rep.Begin(1, "Usando o pacote local do Haumea...");
                rep.Report(0.9, "Pacote local validado · " + FormatMb(new FileInfo(payloadZip).Length));
                rep.Complete("Pacote local pronto");
            }
            else
            {
                rep.Begin(1, "Conectando ao GitHub para baixar o executor...");
                release = await FetchLatestReleaseAsync(ct).ConfigureAwait(false);
                string downloadUrl = !string.IsNullOrWhiteSpace(release?.DownloadUrl) ? release!.DownloadUrl : InstallerConfig.PayloadUrl;
                await DownloadFileAsync(downloadUrl, payloadZip, "o executor Haumea",
                    (read, total, _) =>
                    {
                        double f = total is > 0 ? Math.Clamp((double)read / total.Value, 0, 1) : 0.5;
                        string detail = total is > 0
                            ? $"Baixando executor · {FormatMb(read)} de {FormatMb(total.Value)}"
                            : $"Baixando executor · {FormatMb(read)}";
                        rep.Report(f * 0.9, detail);
                    }, ct).ConfigureAwait(false);
                ct.ThrowIfCancellationRequested();
                rep.Report(0.92, "Conferindo o pacote baixado...");
                ValidatePayloadZip(payloadZip);
                VerifyPayloadDigest(payloadZip, release?.AssetDigest);
                rep.Complete("Executor baixado · " + FormatMb(new FileInfo(payloadZip).Length));
            }

            // 2. extract ---------------------------------------------------------
            rep.Begin(2, payloadDir ? "Copiando arquivos para " + opt.InstallDir : "Extraindo arquivos para " + opt.InstallDir);
            ct.ThrowIfCancellationRequested();
            if (payloadDir)
            {
                MirrorDirectory(Path.GetFullPath(opt.PayloadPath), opt.InstallDir, PreserveAppFile, f => rep.Report(f * 0.95, "Instalando o executor..."));
            }
            else
            {
                staging = Path.Combine(tempRoot, "payload-" + Guid.NewGuid().ToString("N"));
                ExtractZip(payloadZip, staging);
                rep.Report(0.45, "Arquivos extraídos · instalando o executor...");
                MirrorDirectory(staging, opt.InstallDir, PreserveAppFile, f => rep.Report(0.45 + f * 0.5, "Instalando o executor..."));
                TryDeleteDir(staging);
                staging = null;
            }
            if (!File.Exists(opt.AppExe) || !File.Exists(Path.Combine(opt.InstallDir, "engine", "hiiaka.py")))
                throw new InvalidOperationException("A instalação do executor ficou incompleta (Haumea.exe ou engine ausente).");
            rep.Report(0.98, "Instalando o bootstrapper " + InstallerConfig.LoaderExeName + "...");
            InstallLoader(opt);
            rep.Complete("Executor e bootstrapper instalados em " + opt.InstallDir);

            // 3. python ----------------------------------------------------------
            rep.Begin(3, "Verificando o Python 3.15...");
            if (File.Exists(opt.PythonExe) && TestPython(opt.PythonExe))
            {
                rep.Complete("Python 3.15 já instalado");
            }
            else
            {
                string zipToUse = pythonZip;
                if (!string.IsNullOrWhiteSpace(opt.PythonZip))
                {
                    zipToUse = Path.GetFullPath(opt.PythonZip);
                    if (!File.Exists(zipToUse)) throw new InvalidOperationException("Python zip local não encontrado: " + zipToUse);
                }
                else
                {
                    rep.Report(0.03, "Baixando o Python 3.15 portátil...");
                    await DownloadFileAsync(InstallerConfig.PythonUrl, pythonZip, "o Python 3.15",
                        (read, total, _) =>
                        {
                            double f = total is > 0 ? Math.Clamp((double)read / total.Value, 0, 1) : 0.5;
                            string detail = total is > 0
                                ? $"Baixando Python 3.15 · {FormatMb(read)} de {FormatMb(total.Value)}"
                                : $"Baixando Python 3.15 · {FormatMb(read)}";
                            rep.Report(0.03 + f * 0.55, detail);
                        }, ct).ConfigureAwait(false);
                    ct.ThrowIfCancellationRequested();
                }
                rep.Report(0.62, "Extraindo o Python 3.15...");
                string pyStaging = Path.Combine(tempRoot, "python-" + Guid.NewGuid().ToString("N"));
                try
                {
                    ExtractZip(zipToUse, pyStaging);
                    if (!File.Exists(Path.Combine(pyStaging, "python.exe")))
                        throw new InvalidOperationException("O pacote do Python não contém python.exe.");
                    MirrorDirectory(pyStaging, opt.PythonDir, null, f => rep.Report(0.62 + f * 0.28, "Instalando o Python 3.15..."));
                }
                finally
                {
                    TryDeleteDir(pyStaging);
                }
                if (!TestPython(opt.PythonExe))
                    throw new InvalidOperationException("O Python portátil não respondeu ao teste de validação.");
                rep.Complete("Python 3.15 instalado em " + opt.PythonDir);
            }

            // 4. webview2 --------------------------------------------------------
            rep.Begin(4, "Procurando o runtime do Microsoft Edge WebView2...");
            if (IsWebView2Installed())
            {
                rep.Complete("WebView2 já está instalado");
            }
            else
            {
                rep.Report(0.15, "WebView2 ausente · baixando o instalador oficial da Microsoft...");
                string setupPath = webviewSetup;
                if (!string.IsNullOrWhiteSpace(opt.WebView2Installer) && File.Exists(opt.WebView2Installer))
                {
                    setupPath = Path.GetFullPath(opt.WebView2Installer);
                }
                else
                {
                    await DownloadFileAsync(InstallerConfig.WebView2Url, webviewSetup, "o runtime WebView2",
                        (read, total, _) => rep.Report(0.15 + (total is > 0 ? Math.Clamp((double)read / total.Value, 0, 1) * 0.35 : 0.2),
                            "Baixando WebView2 · " + FormatMb(read)), ct).ConfigureAwait(false);
                    ct.ThrowIfCancellationRequested();
                }
                rep.Report(0.55, "Instalando o WebView2 (pode levar alguns segundos)...");
                bool installOk = false;
                try
                {
                    var psi = new ProcessStartInfo(setupPath, "/silent /install")
                    {
                        UseShellExecute = false,
                        CreateNoWindow = true
                    };
                    using var proc = Process.Start(psi);
                    if (proc != null)
                    {
                        proc.WaitForExit(240000);
                        installOk = proc.HasExited && proc.ExitCode == 0;
                    }
                }
                catch (Exception ex)
                {
                    rep.Log("WebView2 bootstrapper: " + ex.Message);
                }
                if (!installOk)
                {
                    for (int i = 0; i < 10 && !IsWebView2Installed(); i++)
                    {
                        ct.ThrowIfCancellationRequested();
                        await Task.Delay(500, ct).ConfigureAwait(false);
                    }
                }
                if (IsWebView2Installed())
                    rep.Complete("WebView2 instalado");
                else
                    rep.Warn("WebView2 não pôde ser instalado automaticamente · o Windows 11 já inclui o runtime");
            }

            // 5. configure -------------------------------------------------------
            rep.Begin(5, "Gravando configuração de runtime e pastas...");
            ct.ThrowIfCancellationRequested();
            Directory.CreateDirectory(opt.DataDir);
            Directory.CreateDirectory(Path.Combine(opt.DataDir, "scripts"));
            WriteEnvFile(Path.Combine(opt.DataDir, ".env"), opt.PythonExe);
            WriteRegistry(opt, release);
            if (release != null) WriteLoaderState(opt, release);
            rep.Complete("Python e pastas configurados");

            // 6. shortcuts -------------------------------------------------------
            rep.Begin(6, "Criando atalhos na Área de Trabalho e no Menu Iniciar...");
            if (opt.NoShortcuts)
            {
                rep.Complete("Atalhos ignorados (modo de teste)");
            }
            else
            {
                string desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
                string programs = Environment.GetFolderPath(Environment.SpecialFolder.Programs);
                CreateShortcut(Path.Combine(desktop, "Haumea.lnk"), opt.LoaderExe, opt.DataDir, opt.AppExe);
                CreateShortcut(Path.Combine(programs, "Haumea.lnk"), opt.LoaderExe, opt.DataDir, opt.AppExe);
                rep.Complete("Atalhos criados · Área da Trabalho e Menu Iniciar (abrem pelo loader)");
            }

            // 7. finish ----------------------------------------------------------
            rep.Begin(7, "Conferindo os arquivos instalados...");
            ct.ThrowIfCancellationRequested();
            var missing = new List<string>();
            if (!File.Exists(opt.AppExe)) missing.Add("Haumea.exe");
            if (!File.Exists(Path.Combine(opt.InstallDir, "engine", "hiiaka.py"))) missing.Add("engine\\hiiaka.py");
            if (!File.Exists(opt.PythonExe)) missing.Add("python.exe");
            if (!File.Exists(Path.Combine(opt.DataDir, ".env"))) missing.Add(".env");
            if (!File.Exists(opt.LoaderExe)) missing.Add(InstallerConfig.LoaderExeName);
            if (missing.Count > 0)
                throw new InvalidOperationException("Verificação final falhou: " + string.Join(", ", missing));
            bool launched = false;
            if (!opt.NoLaunch)
            {
                rep.Report(0.5, "Abrindo o Haumea pelo loader...");
                Process.Start(new ProcessStartInfo(opt.LoaderExe)
                {
                    WorkingDirectory = opt.DataDir,
                    UseShellExecute = true
                });
                launched = true;
            }
            rep.Complete(launched ? "Instalação concluída · Haumea aberto" : "Instalação concluída");
            rep.Flush();
            return new InstallResult
            {
                Ok = true,
                Launched = launched,
                InstallDir = opt.InstallDir,
                DataDir = opt.DataDir,
                PythonExe = opt.PythonExe,
                Warnings = rep.Warnings.ToList(),
                LogPath = opt.LogFile
            };
        }
        catch (OperationCanceledException)
        {
            rep.Log("Instalação cancelada pelo usuário.");
            rep.Flush();
            return new InstallResult
            {
                Ok = false, Error = "Instalação cancelada.", InstallDir = opt.InstallDir, DataDir = opt.DataDir,
                LogPath = opt.LogFile
            };
        }
        catch (Exception ex)
        {
            rep.Fail(ex);
            rep.Flush();
            return new InstallResult
            {
                Ok = false, Error = FriendlyError(ex), InstallDir = opt.InstallDir, DataDir = opt.DataDir,
                PythonExe = opt.PythonExe, Warnings = rep.Warnings.ToList(), LogPath = opt.LogFile
            };
        }
        finally
        {
            if (staging != null) TryDeleteDir(staging);
        }
    }

    private static string FriendlyError(Exception ex)
    {
        string msg = ex.Message;
        if (ex is HttpRequestException || ex is TaskCanceledException ||
            (ex is IOException && msg.Contains("download", StringComparison.OrdinalIgnoreCase)))
            return msg + " Verifique a conexão com a internet e tente novamente.";
        return msg;
    }

    // ---------- reporting ----------

    private sealed class Reporter
    {
        private readonly InstallerOptions _opt;
        private readonly IProgress<InstallerProgress>? _ui;
        private readonly double[] _starts = new double[StepDefs.Length + 1];
        private readonly List<string> _lines = new();
        private readonly object _lock = new();
        private int _index;
        private string? _pendingLog;
        public List<string> Warnings { get; } = new();

        public Reporter(InstallerOptions opt, IProgress<InstallerProgress>? ui)
        {
            _opt = opt;
            _ui = ui;
            double acc = 0;
            for (int i = 0; i < StepDefs.Length; i++)
            {
                _starts[i] = acc;
                acc += StepDefs[i].Weight;
            }
            _starts[StepDefs.Length] = 100.0;
        }

        public void Begin(int index, string detail)
        {
            _index = index;
            Log($"[{StepDefs[index].Id}] {detail}");
            Emit(StepStatus.Running, 0, detail);
        }

        public void Report(double fraction, string detail, string? log = null)
        {
            if (log != null) Log(log);
            Emit(StepStatus.Running, fraction, detail);
        }

        public void Complete(string detail)
        {
            Log($"[{StepDefs[_index].Id}] OK: {detail}");
            Emit(StepStatus.Done, 1, detail);
        }

        public void Warn(string detail)
        {
            Warnings.Add(detail);
            Log($"[{StepDefs[_index].Id}] AVISO: {detail}");
            Emit(StepStatus.Warning, 1, detail);
        }

        public void Fail(Exception ex)
        {
            string detail = ex.Message;
            Log($"[{StepDefs[_index].Id}] ERRO: {ex.GetType().Name}: {detail}");
            Emit(StepStatus.Failed, 1, detail);
        }

        public void Log(string line)
        {
            string stamped = DateTime.Now.ToString("HH:mm:ss") + "  " + line;
            lock (_lock)
            {
                _lines.Add(stamped);
            }
            _pendingLog = stamped;
        }

        private void Emit(StepStatus status, double fraction, string detail)
        {
            double overall = _starts[_index] + (_starts[_index + 1] - _starts[_index]) * Math.Clamp(fraction, 0, 1);
            string? logLine = _pendingLog;
            _pendingLog = null;
            _ui?.Report(new InstallerProgress
            {
                StepId = StepDefs[_index].Id,
                Status = status,
                OverallPercent = overall,
                Detail = detail,
                LogLine = logLine
            });
        }

        public void Flush()
        {
            try
            {
                string? dir = Path.GetDirectoryName(_opt.LogFile);
                if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
                lock (_lock)
                {
                    File.WriteAllLines(_opt.LogFile, _lines, new UTF8Encoding(false));
                }
            }
            catch
            {
                // The log is diagnostic only; never fail the install because of it.
            }
        }
    }

    // ---------- steps helpers ----------

    private static bool IsValidPayloadDir(string dir)
    {
        return File.Exists(Path.Combine(dir, "Haumea.exe")) && File.Exists(Path.Combine(dir, "engine", "hiiaka.py"));
    }

    private static void ValidatePayloadZip(string zipPath)
    {
        if (!File.Exists(zipPath)) throw new InvalidOperationException("Pacote do Haumea não encontrado.");
        using var zip = ZipFile.OpenRead(zipPath);
        bool exe = false, engine = false;
        foreach (var e in zip.Entries)
        {
            string n = e.FullName.Replace('\\', '/').TrimStart('/');
            if (n.Equals("Haumea.exe", StringComparison.OrdinalIgnoreCase)) exe = true;
            else if (n.Equals("engine/hiiaka.py", StringComparison.OrdinalIgnoreCase)) engine = true;
        }
        if (!exe || !engine)
            throw new InvalidOperationException("O pacote baixado não contém um Haumea válido.");
    }

    private static async Task<ReleaseInfo?> FetchLatestReleaseAsync(CancellationToken ct)
    {
        try
        {
            using var timeout = CancellationTokenSource.CreateLinkedTokenSource(ct);
            timeout.CancelAfter(TimeSpan.FromSeconds(15));
            using var req = new HttpRequestMessage(HttpMethod.Get, InstallerConfig.ReleaseApi);
            req.Headers.Accept.ParseAdd("application/vnd.github+json");
            req.Headers.TryAddWithoutValidation("X-GitHub-Api-Version", "2022-11-28");
            using var resp = await Http.SendAsync(req, timeout.Token).ConfigureAwait(false);
            if (!resp.IsSuccessStatusCode) return null;
            string body = await resp.Content.ReadAsStringAsync(timeout.Token).ConfigureAwait(false);
            using var doc = JsonDocument.Parse(body);
            var root = doc.RootElement;
            string tag = root.TryGetProperty("tag_name", out var t) ? (t.GetString() ?? "") : "";
            if (!root.TryGetProperty("assets", out var assets) || assets.ValueKind != JsonValueKind.Array) return null;
            foreach (var asset in assets.EnumerateArray())
            {
                string name = asset.TryGetProperty("name", out var n) ? (n.GetString() ?? "") : "";
                if (!name.Equals(InstallerConfig.AppAssetName, StringComparison.OrdinalIgnoreCase)) continue;
                string url = asset.TryGetProperty("browser_download_url", out var u) ? (u.GetString() ?? "") : "";
                if (url.Length == 0) continue;
                return new ReleaseInfo
                {
                    TagName = tag,
                    DownloadUrl = url,
                    AssetUpdatedAt = asset.TryGetProperty("updated_at", out var up) ? (up.GetString() ?? "") : "",
                    AssetDigest = asset.TryGetProperty("digest", out var d) ? (d.GetString() ?? "") : ""
                };
            }
            return null;
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested)
        {
            throw;
        }
        catch
        {
            // Release metadata is best-effort: fall back to the stable latest URL.
            return null;
        }
    }

    private static void VerifyPayloadDigest(string zipPath, string? digest)
    {
        if (string.IsNullOrWhiteSpace(digest)) return;
        string d = digest!.Trim();
        if (!d.StartsWith("sha256:", StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("Digest do release em formato inesperado: " + d);
        string expected = d["sha256:".Length..].Trim();
        string actual;
        using (var stream = File.OpenRead(zipPath))
        using (var sha = SHA256.Create())
        {
            actual = Convert.ToHexString(sha.ComputeHash(stream));
        }
        if (!actual.Equals(expected, StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("O pacote baixado não confere com o SHA-256 publicado no release (download corrompido ou adulterado).");
    }

    private static void InstallLoader(InstallerOptions opt)
    {
        string? dir = Path.GetDirectoryName(opt.LoaderExe);
        if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
        using var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream(InstallerConfig.LoaderExeName);
        if (stream == null)
            throw new InvalidOperationException("Bootstrap " + InstallerConfig.LoaderExeName + " não está embutido neste instalador.");
        string part = opt.LoaderExe + ".part";
        try
        {
            using (var dst = new FileStream(part, FileMode.Create, FileAccess.Write, FileShare.None))
            {
                stream.CopyTo(dst);
            }
            if (new FileInfo(part).Length < 1024)
                throw new InvalidOperationException("Bootstrap " + InstallerConfig.LoaderExeName + " inválido.");
            File.Move(part, opt.LoaderExe, overwrite: true);
        }
        finally
        {
            TryDelete(part);
        }
    }

    private static void WriteLoaderState(InstallerOptions opt, ReleaseInfo release)
    {
        string stateFile = Path.Combine(opt.DataDir, "loader-state.json");
        var state = new
        {
            loaderVersion = InstallerConfig.Version,
            releaseTag = release.TagName,
            assetUpdatedAt = release.AssetUpdatedAt,
            assetDigest = release.AssetDigest,
            installedAt = DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ"),
            pythonExe = opt.PythonExe,
            installDir = opt.InstallDir,
            dataDir = opt.DataDir,
            loaderPath = opt.LoaderExe
        };
        string json = JsonSerializer.Serialize(state, new JsonSerializerOptions { WriteIndented = true });
        File.WriteAllText(stateFile, json + "\r\n", new UTF8Encoding(false));
    }

    private static bool PreserveAppFile(string relativePath)
    {
        if (relativePath.Contains('/') || relativePath.Contains('\\')) return false;
        return relativePath.Equals(".env", StringComparison.OrdinalIgnoreCase)
            || relativePath.StartsWith(".env.", StringComparison.OrdinalIgnoreCase);
    }

    private static async Task DownloadFileAsync(string url, string destination, string label,
        Action<long, long?, string>? onProgress, CancellationToken ct)
    {
        string? dir = Path.GetDirectoryName(destination);
        if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
        string part = destination + ".part";
        Exception? last = null;
        for (int attempt = 1; attempt <= 3; attempt++)
        {
            ct.ThrowIfCancellationRequested();
            try
            {
                TryDelete(part);
                using var resp = await Http.GetAsync(url, HttpCompletionOption.ResponseHeadersRead, ct).ConfigureAwait(false);
                if (resp.StatusCode == HttpStatusCode.NotFound)
                    throw new InvalidOperationException($"Arquivo não encontrado no servidor (HTTP 404): {label}");
                resp.EnsureSuccessStatusCode();
                long? total = resp.Content.Headers.ContentLength;
                long read = 0;
                var sw = Stopwatch.StartNew();
                long lastTick = 0;
                await using (var src = await resp.Content.ReadAsStreamAsync(ct).ConfigureAwait(false))
                await using (var dst = new FileStream(part, FileMode.Create, FileAccess.Write, FileShare.None, 81920, useAsync: true))
                {
                    byte[] buffer = new byte[81920];
                    int n;
                    while ((n = await src.ReadAsync(buffer, ct).ConfigureAwait(false)) > 0)
                    {
                        await dst.WriteAsync(buffer.AsMemory(0, n), ct).ConfigureAwait(false);
                        read += n;
                        if (sw.ElapsedMilliseconds - lastTick >= 120)
                        {
                            lastTick = sw.ElapsedMilliseconds;
                            onProgress?.Invoke(read, total, label);
                        }
                    }
                }
                ct.ThrowIfCancellationRequested();
                if (total is > 0 && read != total.Value)
                    throw new IOException($"download incompleto ({read} de {total.Value} bytes)");
                File.Move(part, destination, overwrite: true);
                onProgress?.Invoke(read, total ?? read, label);
                return;
            }
            catch (OperationCanceledException)
            {
                TryDelete(part);
                throw;
            }
            catch (Exception ex)
            {
                last = ex;
                TryDelete(part);
                if (ex is InvalidOperationException && ex.Message.Contains("HTTP 404", StringComparison.Ordinal)) break;
                if (attempt < 3) await Task.Delay(700 * attempt, ct).ConfigureAwait(false);
            }
        }
        throw new InvalidOperationException($"Falha ao baixar {label}: {last?.Message}", last);
    }

    private static void ExtractZip(string zipPath, string staging)
    {
        if (Directory.Exists(staging)) Directory.Delete(staging, true);
        Directory.CreateDirectory(staging);
        ZipFile.ExtractToDirectory(zipPath, staging, overwriteFiles: true);
        foreach (string dir in Directory.GetDirectories(staging, "__pycache__", SearchOption.AllDirectories).ToList())
            TryDeleteDir(dir);
        foreach (string file in Directory.GetFiles(staging, "*", SearchOption.AllDirectories).ToList())
        {
            if (file.EndsWith(".pyc", StringComparison.OrdinalIgnoreCase) || file.EndsWith(".pdb", StringComparison.OrdinalIgnoreCase))
                TryDelete(file);
        }
    }

    private static void MirrorDirectory(string source, string target, Func<string, bool>? preserve, Action<double>? onProgress = null)
    {
        Directory.CreateDirectory(target);
        string srcRoot = Path.GetFullPath(source);
        string dstRoot = Path.GetFullPath(target);
        var sourceFiles = Directory.GetFiles(srcRoot, "*", SearchOption.AllDirectories);
        long totalBytes = 0;
        foreach (string f in sourceFiles) totalBytes += new FileInfo(f).Length;
        long copied = 0;
        var wanted = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (string src in sourceFiles)
        {
            string rel = Path.GetRelativePath(srcRoot, src);
            wanted.Add(rel);
            string dst = Path.Combine(dstRoot, rel);
            string? dstDir = Path.GetDirectoryName(dst);
            if (!string.IsNullOrEmpty(dstDir)) Directory.CreateDirectory(dstDir);
            File.Copy(src, dst, overwrite: true);
            copied += new FileInfo(src).Length;
            if (totalBytes > 0) onProgress?.Invoke(Math.Clamp((double)copied / totalBytes, 0, 1));
        }
        foreach (string dst in Directory.GetFiles(dstRoot, "*", SearchOption.AllDirectories).ToList())
        {
            string rel = Path.GetRelativePath(dstRoot, dst);
            if (wanted.Contains(rel)) continue;
            if (preserve != null && preserve(rel)) continue;
            TryDelete(dst);
        }
        foreach (string dir in Directory.GetDirectories(dstRoot, "*", SearchOption.AllDirectories).OrderByDescending(d => d.Length).ToList())
        {
            if (!Directory.EnumerateFileSystemEntries(dir).Any()) TryDeleteDir(dir);
        }
        onProgress?.Invoke(1);
    }

    private static bool TestPython(string pythonExe)
    {
        if (!File.Exists(pythonExe)) return false;
        var (ok, output) = RunCapture(pythonExe,
            "-c \"import sys,json,urllib.request,hashlib,ctypes,ssl,struct,winreg; print(sys.version.split()[0])\"", 20000);
        return ok && output.Trim().StartsWith(InstallerConfig.PythonVersion, StringComparison.Ordinal);
    }

    private static (bool Ok, string Output) RunCapture(string file, string args, int timeoutMs)
    {
        try
        {
            var psi = new ProcessStartInfo(file, args)
            {
                UseShellExecute = false,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                CreateNoWindow = true
            };
            using var p = Process.Start(psi);
            if (p == null) return (false, "não foi possível iniciar o processo");
            var outTask = p.StandardOutput.ReadToEndAsync();
            var errTask = p.StandardError.ReadToEndAsync();
            if (!p.WaitForExit(timeoutMs))
            {
                try { p.Kill(true); } catch { /* already gone */ }
                return (false, "timeout");
            }
            Task.WaitAll(new Task[] { outTask, errTask }, 3000);
            string output = ((outTask.IsCompletedSuccessfully ? outTask.Result : "") + " " +
                             (errTask.IsCompletedSuccessfully ? errTask.Result : "")).Trim();
            return (p.ExitCode == 0, output);
        }
        catch (Exception ex)
        {
            return (false, ex.Message);
        }
    }

    private static bool IsWebView2Installed()
    {
        const string guid = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}";
        string[] paths =
        {
            @"SOFTWARE\Microsoft\EdgeUpdate\Clients\" + guid,
            @"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\" + guid
        };
        foreach (var root in new[] { Registry.CurrentUser, Registry.LocalMachine })
        {
            foreach (string path in paths)
            {
                try
                {
                    using var key = root.OpenSubKey(path);
                    string? pv = key?.GetValue("pv") as string;
                    if (!string.IsNullOrWhiteSpace(pv) && pv != "0.0.0.0") return true;
                }
                catch
                {
                    // Missing or unreadable key: try the next location.
                }
            }
        }
        return false;
    }

    private static void StopRunningHaumea(string installDir)
    {
        string prefix = Path.GetFullPath(installDir).TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
        foreach (string name in new[] { "Haumea" })
        {
            foreach (var proc in Process.GetProcessesByName(name))
            {
                try
                {
                    string? path = proc.MainModule?.FileName;
                    if (path != null && Path.GetFullPath(path).StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
                    {
                        proc.CloseMainWindow();
                        if (!proc.WaitForExit(2500)) proc.Kill(true);
                    }
                }
                catch
                {
                    // Process exited or is not accessible; continue.
                }
                finally
                {
                    proc.Dispose();
                }
            }
        }
    }

    private static void WriteEnvFile(string envPath, string pythonExe)
    {
        string[] managed = { "HAUMEA_AUTH_MODE", "HAUMEA_AUTH_SECRET", "HAUMEA_AUTH_REGISTRY", "HAUMEA_AUTH_URL", "HAUMEA_PYTHON" };
        var lines = File.Exists(envPath) ? File.ReadAllLines(envPath).ToList() : new List<string>();
        var kept = new List<string>();
        foreach (string line in lines)
        {
            string t = line.TrimStart();
            int eq = t.IndexOf('=');
            string key = eq > 0 ? t[..eq].Trim() : "";
            if (managed.Contains(key, StringComparer.OrdinalIgnoreCase)) continue;
            kept.Add(line);
        }
        while (kept.Count > 0 && string.IsNullOrWhiteSpace(kept[^1])) kept.RemoveAt(kept.Count - 1);
        if (kept.Count > 0) kept.Add("");
        kept.Add("# Haumea Setup - runtime (gerenciado pelo instalador)");
        kept.Add("HAUMEA_PYTHON=\"" + pythonExe + "\"");
        string newText = string.Join("\r\n", kept) + "\r\n";
        string? oldText = File.Exists(envPath) ? File.ReadAllText(envPath) : null;
        if (string.Equals(oldText, newText, StringComparison.Ordinal)) return;
        if (oldText != null)
        {
            try { File.Copy(envPath, envPath + ".bak", overwrite: true); } catch { /* backup is best-effort */ }
        }
        File.WriteAllText(envPath, newText, new UTF8Encoding(false));
    }

    private static void WriteRegistry(InstallerOptions opt, ReleaseInfo? release)
    {
        using var key = Registry.CurrentUser.CreateSubKey(InstallerConfig.RegistryKeyPath);
        key.SetValue("InstallDir", opt.InstallDir);
        key.SetValue("DataDir", opt.DataDir);
        key.SetValue("PythonPath", opt.PythonExe);
        key.SetValue("LoaderPath", opt.LoaderExe);
        key.SetValue("LoaderVersion", InstallerConfig.Version);
        key.SetValue("Version", InstallerConfig.Version);
        if (release != null)
        {
            if (release.TagName.Length > 0) key.SetValue("ReleaseTag", release.TagName);
            if (release.AssetDigest.Length > 0) key.SetValue("ReleaseDigest", release.AssetDigest);
        }
        key.SetValue("InstalledAt", DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ"));
    }

    private static void CreateShortcut(string linkPath, string targetExe, string workingDir, string iconPath)
    {
        string? dir = Path.GetDirectoryName(linkPath);
        if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
        var type = Type.GetTypeFromProgID("WScript.Shell")
            ?? throw new InvalidOperationException("WScript.Shell indisponível para criar atalhos.");
        object? shellObj = Activator.CreateInstance(type);
        if (shellObj == null) throw new InvalidOperationException("Não foi possível criar atalhos.");
        try
        {
            dynamic shell = shellObj;
            dynamic shortcut = shell.CreateShortcut(linkPath);
            shortcut.TargetPath = targetExe;
            shortcut.WorkingDirectory = workingDir;
            string icon = string.IsNullOrWhiteSpace(iconPath) ? targetExe : iconPath;
            shortcut.IconLocation = icon + ",0";
            shortcut.Description = "Haumea - Kuiper Execution Suite";
            shortcut.Save();
        }
        finally
        {
            Marshal.FinalReleaseComObject(shellObj);
        }
    }

    private static string FormatMb(long bytes)
    {
        double mb = bytes / (1024.0 * 1024.0);
        return mb >= 100 ? string.Format(System.Globalization.CultureInfo.InvariantCulture, "{0:0} MB", mb)
            : string.Format(System.Globalization.CultureInfo.InvariantCulture, "{0:0.0} MB", mb);
    }

    private static void TryDelete(string path)
    {
        try { if (File.Exists(path)) File.Delete(path); } catch { /* best-effort */ }
    }

    private static void TryDeleteDir(string path)
    {
        try { if (Directory.Exists(path)) Directory.Delete(path, true); } catch { /* best-effort */ }
    }
}
