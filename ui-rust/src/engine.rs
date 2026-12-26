use crate::paths::Paths;
use crate::util::shorten;
use serde_json::Value;
use std::io::Read;
use std::path::PathBuf;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

#[derive(Clone, Debug, Default)]
pub struct ProbeResult {
    pub ok: bool,
    pub datamodel: Option<String>,
    pub place: Option<String>,
    pub pool_left: Option<i32>,
    pub session: Option<bool>,
    pub error: Option<String>,
}

impl ProbeResult {
    pub fn summary(&self) -> String {
        if !self.ok {
            return self.error.clone().unwrap_or_else(|| "probe failed".into());
        }
        let place = match &self.place {
            Some(p) if !p.trim().is_empty() && !p.eq_ignore_ascii_case("Ugc") => p.clone(),
            _ => "place".into(),
        };
        match self.pool_left {
            Some(pool) => format!("{} · pool {}", place, pool),
            None => place,
        }
    }
}

#[derive(Clone, Debug, Default)]
pub struct InjectResult {
    pub ok: bool,
    pub status: String,
    pub error: Option<String>,
    pub target: Option<String>,
    pub token: Option<String>,
    pub place: Option<String>,
    pub elapsed: f64,
    pub pool_left: Option<i32>,
    pub started: bool,
    pub done: bool,
    pub retried: bool,
    pub exit_code: i32,
    pub timed_out: bool,
    pub stderr: Option<String>,
}

#[derive(Clone, Debug, Default)]
pub struct PrepareResult {
    pub ok: bool,
    pub status: String,
    pub error: Option<String>,
    pub artifact: Option<String>,
    pub elapsed: f64,
    pub exit_code: i32,
    pub timed_out: bool,
}

#[derive(Clone, Debug, Default)]
pub struct EngineResult {
    pub ok: bool,
    pub status: String,
    pub error: Option<String>,
    pub note: Option<String>,
    pub target: Option<String>,
    pub token: Option<String>,
    pub started: bool,
    pub done: bool,
    pub elapsed: f64,
    pub pool_left: Option<i32>,
    pub start_latency_ms: Option<i64>,
    pub retried: bool,
    pub exit_code: i32,
    pub timed_out: bool,
    pub stderr: Option<String>,
}

#[derive(Clone, Debug)]
struct RawRun {
    exit_code: i32,
    stdout: String,
    stderr: String,
    timed_out: bool,
}

pub fn is_interpreter_available(python: &str) -> bool {
    if python.trim().is_empty() {
        return false;
    }
    if std::path::Path::new(python).exists() {
        return true;
    }
    !python.contains('\\') && !python.contains('/')
}

fn run_python(python: &str, args: &[String], timeout_ms: u64, engine_dir: &PathBuf) -> RawRun {
    let mut cmd = Command::new(python);
    cmd.args(args)
        .current_dir(engine_dir)
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    let mut child = match cmd.spawn() {
        Ok(c) => c,
        Err(e) => {
            return RawRun {
                exit_code: -1,
                stdout: String::new(),
                stderr: e.to_string(),
                timed_out: false,
            };
        }
    };
    let mut stdout_pipe = child.stdout.take();
    let mut stderr_pipe = child.stderr.take();
    let out_handle = std::thread::spawn(move || {
        let mut buf = Vec::new();
        if let Some(p) = stdout_pipe.as_mut() {
            let _ = p.read_to_end(&mut buf);
        }
        String::from_utf8_lossy(&buf).to_string()
    });
    let err_handle = std::thread::spawn(move || {
        let mut buf = Vec::new();
        if let Some(p) = stderr_pipe.as_mut() {
            let _ = p.read_to_end(&mut buf);
        }
        String::from_utf8_lossy(&buf).to_string()
    });

    let deadline = Instant::now() + Duration::from_millis(timeout_ms);
    let mut timed_out = false;
    let mut exit_code = -1i32;
    loop {
        match child.try_wait() {
            Ok(Some(status)) => {
                exit_code = status.code().unwrap_or(-1);
                break;
            }
            Ok(None) => {
                if Instant::now() >= deadline {
                    timed_out = true;
                    let pid = child.id();
                    #[cfg(windows)]
                    {
                        use std::os::windows::process::CommandExt;
                        let _ = Command::new("taskkill")
                            .args(["/F", "/T", "/PID", &pid.to_string()])
                            .stdin(Stdio::null())
                            .stdout(Stdio::null())
                            .stderr(Stdio::null())
                            .creation_flags(0x0800_0000)
                            .status();
                    }
                    let _ = child.kill();
                    let _ = child.wait();
                    break;
                }
                std::thread::sleep(Duration::from_millis(15));
            }
            Err(_) => break,
        }
    }
    let stdout = out_handle.join().unwrap_or_default();
    let stderr = err_handle.join().unwrap_or_default();
    RawRun {
        exit_code,
        stdout,
        stderr,
        timed_out,
    }
}

fn parse_last_json(stdout: &str) -> Option<Value> {
    if stdout.trim().is_empty() {
        return None;
    }
    for line in stdout.lines().rev() {
        let line = line.trim();
        if !line.starts_with('{') {
            continue;
        }
        if let Ok(v) = serde_json::from_str::<Value>(line) {
            return Some(v);
        }
    }
    None
}

fn get_string(root: &Value, name: &str) -> Option<String> {
    let el = root.get(name)?;
    match el {
        Value::String(s) => Some(s.clone()),
        Value::Number(n) => Some(n.to_string()),
        Value::Bool(b) => Some(if *b { "true".into() } else { "false".into() }),
        _ => None,
    }
}

fn get_bool(root: &Value, name: &str) -> bool {
    matches!(root.get(name), Some(Value::Bool(true)))
}

fn get_nullable_bool(root: &Value, name: &str) -> Option<bool> {
    match root.get(name) {
        Some(Value::Bool(b)) => Some(*b),
        _ => None,
    }
}

fn get_int(root: &Value, name: &str) -> Option<i32> {
    match root.get(name) {
        Some(Value::Number(n)) => n.as_i64().and_then(|v| i32::try_from(v).ok()),
        Some(Value::String(s)) => s.trim().parse::<i32>().ok(),
        _ => None,
    }
}

fn get_double(root: &Value, name: &str) -> Option<f64> {
    match root.get(name) {
        Some(Value::Number(n)) => n.as_f64(),
        Some(Value::String(s)) => s.trim().parse::<f64>().ok(),
        _ => None,
    }
}

fn first_non_empty(values: &[&str]) -> String {
    for v in values {
        if !v.trim().is_empty() {
            return v.trim().to_string();
        }
    }
    String::new()
}

fn fmt_timeout(t: f64) -> String {
    let rounded = (t * 1000.0).round() / 1000.0;
    format!("{}", rounded)
}

pub fn probe(python: &str, pid: i32, paths: &Paths) -> ProbeResult {
    if !is_interpreter_available(python) {
        return ProbeResult {
            ok: false,
            error: Some(format!("python not found: {}", python)),
            ..Default::default()
        };
    }
    let run = run_python(
        python,
        &["probe.py".into(), "--pid".into(), pid.to_string()],
        20_000,
        &paths.engine_dir,
    );
    if run.timed_out {
        return ProbeResult {
            ok: false,
            error: Some("probe timed out".into()),
            ..Default::default()
        };
    }
    let Some(root) = parse_last_json(&run.stdout) else {
        let detail = first_non_empty(&[&run.stderr, &run.stdout]);
        let mut err = format!("probe error (exit {})", run.exit_code);
        if !detail.is_empty() {
            err.push_str(": ");
            err.push_str(&shorten(&detail, 240));
        }
        return ProbeResult {
            ok: false,
            error: Some(err),
            ..Default::default()
        };
    };
    ProbeResult {
        ok: get_bool(&root, "ok"),
        datamodel: get_string(&root, "datamodel"),
        place: get_string(&root, "place").or_else(|| get_string(&root, "name")),
        pool_left: get_int(&root, "pool_left"),
        session: get_nullable_bool(&root, "session"),
        error: get_string(&root, "error"),
    }
}

pub fn test_python(python: &str, paths: &Paths) -> (bool, String) {
    if !is_interpreter_available(python) {
        return (false, format!("python not found: {}", python));
    }
    let run = run_python(
        python,
        &[
            "-c".into(),
            "import sys; print(sys.version.split()[0])".into(),
        ],
        8_000,
        &paths.engine_dir,
    );
    if run.timed_out {
        return (false, "python test timed out".into());
    }
    let version = run.stdout.trim().to_string();
    if run.exit_code == 0 && !version.is_empty() && version.chars().next().map(|c| c.is_ascii_digit()).unwrap_or(false) {
        return (true, format!("Python {}", version));
    }
    let detail = first_non_empty(&[&run.stderr, &run.stdout]);
    let mut msg = format!("python failed (exit {})", run.exit_code);
    if !detail.is_empty() {
        msg.push_str(": ");
        msg.push_str(&shorten(&detail, 200));
    }
    (false, msg)
}

fn parse_inject(run: RawRun) -> InjectResult {
    let mut result = InjectResult {
        exit_code: run.exit_code,
        timed_out: run.timed_out,
        stderr: if run.stderr.trim().is_empty() {
            None
        } else {
            Some(shorten(run.stderr.trim(), 500))
        },
        ..Default::default()
    };
    if run.timed_out {
        result.status = "timeout".into();
        result.error = Some("inject process did not finish in time".into());
        return result;
    }
    let Some(root) = parse_last_json(&run.stdout) else {
        result.status = "engine_crash".into();
        let detail = first_non_empty(&[&run.stderr, &run.stdout]);
        let mut err = format!("engine returned no JSON (exit {})", run.exit_code);
        if !detail.is_empty() {
            err.push_str(": ");
            err.push_str(&shorten(&detail, 400));
        }
        result.error = Some(err);
        return result;
    };
    result.ok = get_bool(&root, "ok");
    result.status = get_string(&root, "status").unwrap_or_else(|| {
        if result.ok { "injected".into() } else { "error".into() }
    });
    result.error = get_string(&root, "error");
    result.target = get_string(&root, "target");
    result.token = get_string(&root, "token");
    result.place = get_string(&root, "place");
    result.started = get_bool(&root, "started");
    result.done = get_bool(&root, "done");
    result.elapsed = get_double(&root, "elapsed").unwrap_or(0.0);
    result.pool_left = get_int(&root, "pool_left");
    result.retried = get_bool(&root, "retried");
    result
}

pub fn inject(python: &str, pid: i32, timeout_seconds: f64, paths: &Paths) -> InjectResult {
    if !is_interpreter_available(python) {
        return InjectResult {
            status: "python_missing".into(),
            error: Some(format!("Python interpreter not found: {}", python)),
            ..Default::default()
        };
    }
    let timeout = timeout_seconds.clamp(1.0, 120.0);
    let args = vec![
        "inject.py".to_string(),
        "--pid".into(),
        pid.to_string(),
        "--timeout".into(),
        fmt_timeout(timeout),
    ];
    let hard_limit_ms = ((timeout + 30.0) * 1000.0) as u64;
    let run = run_python(python, &args, hard_limit_ms, &paths.engine_dir);
    parse_inject(run)
}

pub fn launch(python: &str, pid: i32, source: &str, timeout_seconds: f64, paths: &Paths) -> EngineResult {
    if !is_interpreter_available(python) {
        return EngineResult {
            status: "python_missing".into(),
            error: Some(format!("Python interpreter not found: {}", python)),
            ..Default::default()
        };
    }
    let tmp_dir = paths.temp_dir();
    let script_path = tmp_dir.join(format!("run_{}_{}.luau", pid, crate::util::file_stamp()));
    let _ = std::fs::write(&script_path, source.as_bytes());
    let args = vec![
        "hiiaka.py".to_string(),
        "--pid".into(),
        pid.to_string(),
        "--script-file".into(),
        script_path.to_string_lossy().to_string(),
        "--timeout".into(),
        fmt_timeout(timeout_seconds),
    ];
    let hard_limit_ms = ((timeout_seconds.max(1.0) + 100.0) * 1000.0) as u64;
    let run = run_python(python, &args, hard_limit_ms, &paths.engine_dir);
    let _ = std::fs::remove_file(&script_path);
    parse_launch(run)
}

pub fn prepare(python: &str, pid: i32, source: &str, paths: &Paths) -> PrepareResult {
    if !is_interpreter_available(python) {
        return PrepareResult {
            status: "python_missing".into(),
            error: Some(format!("Python interpreter not found: {}", python)),
            ..Default::default()
        };
    }
    let tmp_dir = paths.temp_dir();
    let stamp = crate::util::file_stamp();
    let script_path = tmp_dir.join(format!("prep_{}_{}.luau", pid, stamp));
    let artifact_path = tmp_dir.join(format!("artifact_{}_{}.json", pid, stamp));
    let _ = std::fs::write(&script_path, source.as_bytes());
    let args = vec![
        "hiiaka.py".to_string(),
        "--prepare".into(),
        "--pid".into(),
        pid.to_string(),
        "--script-file".into(),
        script_path.to_string_lossy().to_string(),
        "--artifact-out".into(),
        artifact_path.to_string_lossy().to_string(),
    ];
    let run = run_python(python, &args, 180_000, &paths.engine_dir);
    let _ = std::fs::remove_file(&script_path);
    let mut result = PrepareResult {
        exit_code: run.exit_code,
        timed_out: run.timed_out,
        ..Default::default()
    };
    if run.timed_out {
        result.status = "timeout".into();
        result.error = Some("prepare process did not finish in time".into());
        return result;
    }
    let Some(root) = parse_last_json(&run.stdout) else {
        result.status = "engine_crash".into();
        let detail = first_non_empty(&[&run.stderr, &run.stdout]);
        let mut err = format!("engine returned no JSON (exit {})", run.exit_code);
        if !detail.is_empty() {
            err.push_str(": ");
            err.push_str(&shorten(&detail, 400));
        }
        result.error = Some(err);
        return result;
    };
    result.ok = get_bool(&root, "ok");
    result.status = get_string(&root, "status").unwrap_or_else(|| {
        if result.ok { "prepared".into() } else { "error".into() }
    });
    result.error = get_string(&root, "error");
    result.artifact = get_string(&root, "artifact");
    result.elapsed = get_double(&root, "elapsed").unwrap_or(0.0);
    if result.ok {
        let artifact_ok = result
            .artifact
            .as_ref()
            .map(|p| !p.is_empty() && std::path::Path::new(p).exists())
            .unwrap_or(false);
        if !artifact_ok {
            result.ok = false;
            result.status = "artifact_error".into();
            result.error = Some("prepare reported success but the artifact file is missing".into());
        }
    }
    result
}

pub fn launch_artifact(python: &str, pid: i32, artifact_path: &str, timeout_seconds: f64, paths: &Paths) -> EngineResult {
    if !is_interpreter_available(python) {
        return EngineResult {
            status: "python_missing".into(),
            error: Some(format!("Python interpreter not found: {}", python)),
            ..Default::default()
        };
    }
    let args = vec![
        "hiiaka.py".to_string(),
        "--inject-artifact".into(),
        artifact_path.to_string(),
        "--pid".into(),
        pid.to_string(),
        "--timeout".into(),
        fmt_timeout(timeout_seconds),
    ];
    let hard_limit_ms = ((timeout_seconds.clamp(1.0, 120.0) + 30.0) * 1000.0) as u64;
    let run = run_python(python, &args, hard_limit_ms, &paths.engine_dir);
    parse_launch(run)
}

fn parse_launch(run: RawRun) -> EngineResult {
    let mut result = EngineResult {
        exit_code: run.exit_code,
        timed_out: run.timed_out,
        stderr: if run.stderr.trim().is_empty() {
            None
        } else {
            Some(shorten(run.stderr.trim(), 500))
        },
        ..Default::default()
    };
    if run.timed_out {
        result.status = "timeout".into();
        result.error = Some("engine process did not finish in time".into());
        return result;
    }
    let Some(root) = parse_last_json(&run.stdout) else {
        result.status = "engine_crash".into();
        let detail = first_non_empty(&[&run.stderr, &run.stdout]);
        let mut err = format!("engine returned no JSON (exit {})", run.exit_code);
        if !detail.is_empty() {
            err.push_str(": ");
            err.push_str(&shorten(&detail, 400));
        }
        result.error = Some(err);
        return result;
    };
    result.ok = get_bool(&root, "ok");
    result.status = get_string(&root, "status").unwrap_or_else(|| {
        if result.ok { "ok".into() } else { "error".into() }
    });
    result.error = get_string(&root, "error");
    result.note = get_string(&root, "note");
    result.target = get_string(&root, "target");
    result.token = get_string(&root, "token");
    result.started = get_bool(&root, "started");
    result.done = get_bool(&root, "done");
    result.elapsed = get_double(&root, "elapsed").unwrap_or(0.0);
    result.pool_left = get_int(&root, "pool_left");
    result.retried = get_bool(&root, "retried");
    if let Some(latency) = get_double(&root, "start_latency") {
        result.start_latency_ms = Some((latency * 1000.0).round() as i64);
    }
    result
}

pub fn badge_text(status: &str) -> String {
    match status {
        "ok" => "OK",
        "running" => "RUNNING",
        "no_target" => "NO TARGET",
        "script_error" => "SCRIPT ERR",
        "compile_error" => "COMPILE ERR",
        "compat_error" => "FETCH ERR",
        "not_started" => "NOT STARTED",
        "roblox_not_ready" => "NOT READY",
        "timeout" => "TIMEOUT",
        "engine_crash" => "NO JSON",
        "python_missing" => "NO PYTHON",
        "executor_error" => "ENGINE ERR",
        "artifact_error" => "ARTIFACT ERR",
        "restore_failed" => "RESTORE ERR",
        "launcher_error" => "LAUNCH ERR",
        "not_injected" => "NOT INJECTED",
        "injected" => "INJECTED",
        "prepared" => "PREPARED",
        other => other,
    }
    .to_string()
}
