use std::env;
use std::path::{Path, PathBuf};

#[derive(Clone, Debug)]
pub struct Paths {
    pub data_dir: PathBuf,
    pub scripts_dir: PathBuf,
    pub settings_file: PathBuf,
    pub accounts_file: PathBuf,
    pub roblox_accounts_file: PathBuf,
    pub telemetry_file: PathBuf,
    pub engine_dir: PathBuf,
}

impl Paths {
    pub fn resolve() -> Self {
        let data_dir = resolve_data_dir();
        let _ = std::fs::create_dir_all(&data_dir);
        let scripts_dir = data_dir.join("scripts");
        let _ = std::fs::create_dir_all(&scripts_dir);
        let engine_dir = resolve_engine_dir();
        Paths {
            settings_file: data_dir.join("settings.json"),
            accounts_file: data_dir.join("accounts.json"),
            roblox_accounts_file: data_dir.join("roblox_accounts.json"),
            telemetry_file: data_dir.join("telemetry.jsonl"),
            scripts_dir,
            data_dir,
            engine_dir,
        }
    }

    pub fn temp_dir(&self) -> PathBuf {
        let d = env::temp_dir().join("Haumea");
        let _ = std::fs::create_dir_all(&d);
        d
    }
}

fn local_appdata() -> PathBuf {
    env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("."))
}

fn resolve_data_dir() -> PathBuf {
    if let Ok(over) = env::var("HAUMEA_HOME") {
        let t = over.trim();
        if !t.is_empty() {
            return PathBuf::from(t);
        }
    }
    local_appdata().join("Haumea")
}

// The engine lives next to the executable in the shipped layout (<exe dir>\engine).
// When running the standalone Rust build from target\release, fall back to the
// installed app engine under %LOCALAPPDATA%\Haumea\app\engine.
fn resolve_engine_dir() -> PathBuf {
    let exe_dir = env::current_exe()
        .ok()
        .and_then(|p| p.parent().map(|p| p.to_path_buf()))
        .unwrap_or_else(|| PathBuf::from("."));
    let beside = exe_dir.join("engine");
    if beside.join("hiiaka.py").exists() {
        return beside;
    }
    let installed = local_appdata().join("Haumea").join("app").join("engine");
    if installed.join("hiiaka.py").exists() {
        return installed;
    }
    beside
}

pub fn file_name_of(path: &Path) -> String {
    path.file_name()
        .map(|n| n.to_string_lossy().to_string())
        .unwrap_or_default()
}
