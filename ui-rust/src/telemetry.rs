use crate::paths::Paths;
use serde::{Deserialize, Serialize};
use std::fs::OpenOptions;
use std::io::Write;

#[derive(Clone, Debug, Default, Serialize, Deserialize)]
pub struct TelemetryEntry {
    #[serde(rename = "Time", default)]
    pub time: String,
    #[serde(rename = "Status", default)]
    pub status: String,
    #[serde(rename = "Kind", default = "default_kind")]
    pub kind: String,
    #[serde(rename = "Message", default)]
    pub message: String,
    #[serde(rename = "Target", default)]
    pub target: Option<String>,
    #[serde(rename = "Elapsed", default)]
    pub elapsed: Option<f64>,
    #[serde(rename = "PoolLeft", default)]
    pub pool_left: Option<i32>,
    #[serde(rename = "Clean", default)]
    pub clean: bool,
}

fn default_kind() -> String {
    "info".into()
}

#[derive(Serialize)]
struct WireEntry<'a> {
    #[serde(rename = "Time")]
    time: &'a str,
    #[serde(rename = "Status")]
    status: &'a str,
    #[serde(rename = "Kind")]
    kind: &'a str,
    #[serde(rename = "Message")]
    message: &'a str,
    #[serde(rename = "Target")]
    target: Option<&'a str>,
    #[serde(rename = "Elapsed")]
    elapsed: Option<f64>,
    #[serde(rename = "PoolLeft")]
    pool_left: Option<i32>,
    #[serde(rename = "StatusColor")]
    status_color: &'a str,
    #[serde(rename = "Detail")]
    detail: String,
    #[serde(rename = "Clean")]
    clean: bool,
}

impl TelemetryEntry {
    pub fn new(status: &str, kind: &str, message: &str) -> Self {
        TelemetryEntry {
            time: String::new(),
            status: status.to_string(),
            kind: kind.to_string(),
            message: message.to_string(),
            target: None,
            elapsed: None,
            pool_left: None,
            clean: true,
        }
    }

    pub fn with_target(mut self, target: impl Into<String>) -> Self {
        self.target = Some(target.into());
        self
    }

    pub fn with_elapsed(mut self, elapsed: f64) -> Self {
        self.elapsed = Some(elapsed);
        self
    }

    pub fn with_pool(mut self, pool: Option<i32>) -> Self {
        self.pool_left = pool;
        self
    }

    pub fn status_color(&self) -> &'static str {
        match self.kind.as_str() {
            "ok" => "#6EE7B7",
            "error" => "#FF9FB8",
            "warn" => "#FFD166",
            _ => "#79E2FF",
        }
    }

    pub fn detail(&self) -> String {
        let mut parts: Vec<String> = Vec::new();
        if let Some(t) = &self.target {
            if !t.trim().is_empty() {
                parts.push(t.clone());
            }
        }
        if let Some(e) = self.elapsed {
            parts.push(format!("{:.2}s", e));
        }
        if let Some(p) = self.pool_left {
            parts.push(format!("pool {}", p));
        }
        parts.join(" · ")
    }
}

pub fn load_recent(paths: &Paths, max: usize) -> Vec<TelemetryEntry> {
    let Ok(text) = std::fs::read_to_string(&paths.telemetry_file) else {
        return Vec::new();
    };
    let lines: Vec<&str> = text.lines().collect();
    let start = lines.len().saturating_sub(max);
    let mut list = Vec::new();
    for line in &lines[start..] {
        let line = line.trim();
        if line.is_empty() {
            continue;
        }
        if let Ok(e) = serde_json::from_str::<TelemetryEntry>(line) {
            list.push(e);
        }
    }
    list
}

pub fn append(paths: &Paths, entry: &TelemetryEntry) {
    let time = if entry.time.is_empty() {
        crate::util::local_stamp()
    } else {
        entry.time.clone()
    };
    let wire = WireEntry {
        time: &time,
        status: &entry.status,
        kind: &entry.kind,
        message: &entry.message,
        target: entry.target.as_deref(),
        elapsed: entry.elapsed,
        pool_left: entry.pool_left,
        status_color: entry.status_color(),
        detail: entry.detail(),
        clean: entry.clean,
    };
    let Ok(json) = serde_json::to_string(&wire) else {
        return;
    };
    if let Some(dir) = paths.telemetry_file.parent() {
        let _ = std::fs::create_dir_all(dir);
    }
    if let Ok(mut file) = OpenOptions::new()
        .create(true)
        .append(true)
        .open(&paths.telemetry_file)
    {
        let _ = writeln!(file, "{}", json);
    }
}

pub fn clear(paths: &Paths) {
    let _ = std::fs::remove_file(&paths.telemetry_file);
}
