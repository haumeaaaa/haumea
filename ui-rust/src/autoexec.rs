#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum AutoRunState {
    Stopped,
    Waiting,
    Running,
    PausedNoTarget,
    PausedLocked,
}

pub const MIN_INTERVAL_SECONDS: f64 = 1.0;
pub const MAX_INTERVAL_SECONDS: f64 = 120.0;
pub const DEFAULT_INTERVAL_SECONDS: f64 = 3.0;

pub fn clamp_interval(seconds: f64) -> f64 {
    if !seconds.is_finite() {
        return DEFAULT_INTERVAL_SECONDS;
    }
    seconds.clamp(MIN_INTERVAL_SECONDS, MAX_INTERVAL_SECONDS)
}

#[derive(Clone, Debug)]
pub struct AutoExecuteController {
    pub enabled: bool,
    pub interval_seconds: f64,
    pub elapsed_seconds: f64,
    pub state: AutoRunState,
    pub runs: i32,
    pub succeeded: i32,
    pub failed: i32,
    pub last_script: String,
    pub last_message: String,
    pub last_run_at: Option<chrono::DateTime<chrono::Local>>,
    running: bool,
    fire_requested: bool,
}

impl Default for AutoExecuteController {
    fn default() -> Self {
        AutoExecuteController {
            enabled: false,
            interval_seconds: DEFAULT_INTERVAL_SECONDS,
            elapsed_seconds: 0.0,
            state: AutoRunState::Stopped,
            runs: 0,
            succeeded: 0,
            failed: 0,
            last_script: String::new(),
            last_message: "Auto-execute is off.".into(),
            last_run_at: None,
            running: false,
            fire_requested: false,
        }
    }
}

impl AutoExecuteController {
    pub fn progress(&self) -> f64 {
        if !self.enabled || self.state == AutoRunState::Running {
            return 0.0;
        }
        (self.elapsed_seconds / self.interval_seconds).clamp(0.0, 1.0)
    }

    pub fn seconds_to_next(&self) -> f64 {
        if !self.enabled || self.state == AutoRunState::Running {
            return 0.0;
        }
        (self.interval_seconds - self.elapsed_seconds).max(0.0)
    }

    pub fn configure(&mut self, enabled: bool, interval_seconds: f64) {
        self.interval_seconds = clamp_interval(interval_seconds);
        if !enabled {
            self.enabled = false;
            self.fire_requested = false;
            self.running = false;
            self.elapsed_seconds = 0.0;
            self.state = AutoRunState::Stopped;
            if self.last_run_at.is_none() {
                self.last_message = "Auto-execute is off.".into();
            }
            return;
        }
        let turned_on = !self.enabled;
        self.enabled = true;
        if turned_on {
            self.elapsed_seconds = 0.0;
            if self.state == AutoRunState::Stopped {
                self.state = AutoRunState::Waiting;
            }
            if self.last_run_at.is_none() {
                self.last_message = "Waiting for the first cycle.".into();
            }
        }
        if self.elapsed_seconds > self.interval_seconds {
            self.elapsed_seconds = self.interval_seconds;
        }
    }

    pub fn request_immediate(&mut self) {
        if self.enabled && !self.running {
            self.fire_requested = true;
        }
    }

    // Advances the countdown by delta. Returns true exactly once per due cycle,
    // when the caller must start a launch and later report it via apply_result.
    pub fn advance(&mut self, delta_seconds: f64, licensed: bool, has_target: bool, target_busy: bool) -> bool {
        if !self.enabled {
            self.state = AutoRunState::Stopped;
            return false;
        }
        if self.running {
            self.state = AutoRunState::Running;
            return false;
        }
        if !licensed {
            self.state = AutoRunState::PausedLocked;
            return false;
        }
        if !has_target {
            self.state = AutoRunState::PausedNoTarget;
            return false;
        }
        if target_busy {
            self.state = AutoRunState::Waiting;
            return false;
        }
        self.state = AutoRunState::Waiting;
        let step = delta_seconds.max(0.0);
        if step > 0.0 {
            self.elapsed_seconds = (self.elapsed_seconds + step).min(self.interval_seconds);
        }
        if self.fire_requested || self.elapsed_seconds >= self.interval_seconds {
            self.fire_requested = false;
            self.elapsed_seconds = 0.0;
            self.running = true;
            self.state = AutoRunState::Running;
            self.runs += 1;
            self.last_run_at = Some(chrono::Local::now());
            self.last_script.clear();
            self.last_message = "Running…".into();
            return true;
        }
        false
    }

    pub fn apply_result(&mut self, ok: bool, script_label: &str, message: &str) {
        self.running = false;
        if ok {
            self.succeeded += 1;
        } else {
            self.failed += 1;
        }
        self.last_script = script_label.to_string();
        self.last_message = message.to_string();
        self.state = if self.enabled {
            AutoRunState::Waiting
        } else {
            AutoRunState::Stopped
        };
    }

    pub fn reset_counters(&mut self) {
        self.runs = 0;
        self.succeeded = 0;
        self.failed = 0;
        self.last_run_at = None;
        self.last_script.clear();
        self.last_message = if self.enabled {
            "Waiting for the next cycle.".into()
        } else {
            "Auto-execute is off.".into()
        };
    }

    pub fn state_headline(&self) -> &'static str {
        if !self.enabled {
            return "STOPPED";
        }
        match self.state {
            AutoRunState::Running => "RUNNING",
            AutoRunState::PausedLocked => "PAUSED",
            AutoRunState::PausedNoTarget => "PAUSED",
            _ => "ACTIVE",
        }
    }

    pub fn state_detail(&self, has_target: bool, licensed: bool) -> String {
        if !self.enabled {
            return "Turn on Auto-Execute to run the selected script on a timer.".into();
        }
        if !licensed {
            return "Sign in to resume auto-execute.".into();
        }
        if self.state == AutoRunState::Running {
            return "Executing the selected script…".into();
        }
        if !has_target {
            return "Dock a Roblox instance to resume.".into();
        }
        format!("Next run in {:.1}s", self.seconds_to_next())
    }
}
