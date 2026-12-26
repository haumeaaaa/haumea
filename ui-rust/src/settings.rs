use crate::paths::Paths;
use serde::{Deserialize, Serialize};
use std::env;
use std::fs;
use std::path::PathBuf;

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct Settings {
    #[serde(rename = "PythonPath")]
    pub python_path: String,
    #[serde(rename = "TimeoutSeconds")]
    pub timeout_seconds: f64,
    #[serde(rename = "ActivePid")]
    pub active_pid: Option<i32>,
    #[serde(rename = "AutoDock")]
    pub auto_dock: bool,
    #[serde(rename = "AutoInject")]
    pub auto_inject: bool,
    #[serde(rename = "OfficialKey")]
    pub official_key: String,
    #[serde(rename = "AccountId")]
    pub account_id: String,
    #[serde(rename = "AutoExecuteEnabled")]
    pub auto_execute_enabled: bool,
    #[serde(rename = "AutoExecuteIntervalSeconds")]
    pub auto_execute_interval_seconds: f64,
    #[serde(rename = "AutoExecuteOnAttach")]
    pub auto_execute_on_attach: bool,
    #[serde(rename = "AutoExecuteScript")]
    pub auto_execute_script: String,
    #[serde(rename = "MultiPlaceId")]
    pub multi_place_id: String,
}

impl Default for Settings {
    fn default() -> Self {
        Settings {
            python_path: "auto".into(),
            timeout_seconds: 8.0,
            active_pid: None,
            auto_dock: true,
            auto_inject: false,
            official_key: String::new(),
            account_id: String::new(),
            auto_execute_enabled: false,
            auto_execute_interval_seconds: 3.0,
            auto_execute_on_attach: true,
            auto_execute_script: String::new(),
            multi_place_id: "920587237".into(),
        }
    }
}

impl Settings {
    pub fn load(paths: &Paths) -> Self {
        match fs::read_to_string(&paths.settings_file) {
            Ok(text) => serde_json::from_str(&text).unwrap_or_default(),
            Err(_) => Settings::default(),
        }
    }

    pub fn save(&self, paths: &Paths) {
        if let Ok(text) = serde_json::to_string_pretty(self) {
            let _ = fs::write(&paths.settings_file, text);
        }
    }

    pub fn clamp_auto_interval(&mut self) -> f64 {
        if !self.auto_execute_interval_seconds.is_finite() {
            self.auto_execute_interval_seconds = 3.0;
        }
        self.auto_execute_interval_seconds = self.auto_execute_interval_seconds.clamp(1.0, 120.0);
        self.auto_execute_interval_seconds
    }

    pub fn timeout_clamped(&self) -> f64 {
        if !self.timeout_seconds.is_finite() {
            return 8.0;
        }
        self.timeout_seconds.clamp(1.0, 120.0)
    }

    // HAUMEA_PYTHON > PythonPath (if not "auto") > bundled pythoncore-3.15-* > python.exe
    pub fn resolve_python(&self) -> String {
        if let Ok(p) = env::var("HAUMEA_PYTHON") {
            let t = p.trim().to_string();
            if !t.is_empty() {
                return t;
            }
        }
        let configured = self.python_path.trim();
        if !configured.is_empty() && !configured.eq_ignore_ascii_case("auto") {
            return configured.to_string();
        }
        let local = env::var_os("LOCALAPPDATA")
            .map(PathBuf::from)
            .unwrap_or_else(|| PathBuf::from("."));
        let root = local.join("Python");
        if let Ok(entries) = fs::read_dir(&root) {
            let mut dirs: Vec<PathBuf> = entries
                .filter_map(|e| e.ok().map(|e| e.path()))
                .filter(|p| {
                    p.is_dir()
                        && p.file_name()
                            .map(|n| n.to_string_lossy().starts_with("pythoncore-3.15-"))
                            .unwrap_or(false)
                })
                .collect();
            dirs.sort();
            for dir in dirs.into_iter().rev() {
                let exe = dir.join("python.exe");
                if exe.exists() {
                    return exe.to_string_lossy().to_string();
                }
            }
        }
        let known = root.join("pythoncore-3.15-64").join("python.exe");
        if known.exists() {
            return known.to_string_lossy().to_string();
        }
        "python.exe".into()
    }
}
