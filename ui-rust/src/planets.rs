use std::ffi::c_void;

#[derive(Clone, Debug, Default)]
pub struct PlanetInfo {
    pub pid: i32,
    pub exe_path: String,
    pub version: String,
    pub place_id: u64,
    pub is_tray: bool,
    pub has_window: bool,
    pub place_name: String,
    pub ready: bool,
    pub pool_left: Option<i32>,
    pub error: String,
}

impl PlanetInfo {
    pub fn title(&self) -> String {
        if self.place_name.trim().is_empty() || self.place_name.eq_ignore_ascii_case("Ugc") {
            format!("PLACE {}", self.place_id)
        } else {
            format!("{} · PLACE {}", self.place_name, self.place_id)
        }
    }

    pub fn short_version(&self) -> String {
        self.version.chars().take(8).collect()
    }

    pub fn is_ready(&self) -> bool {
        self.ready && self.error.is_empty()
    }

    pub fn pid_label(&self) -> String {
        format!("PID {}", self.pid)
    }

    pub fn sub_text(&self) -> String {
        let ver = if self.version.is_empty() {
            "version unknown".to_string()
        } else {
            format!("version-{}", self.short_version())
        };
        let mode = if self.is_tray {
            "tray"
        } else if self.has_window {
            "window"
        } else {
            "headless"
        };
        format!("{} · {}", ver, mode)
    }

    pub fn probe_text(&self) -> String {
        if !self.error.is_empty() {
            return self.error.clone();
        }
        if !self.ready {
            return "NOT PROBED".into();
        }
        match self.pool_left {
            Some(p) => format!("CORE OK · pool {}", p),
            None => "CORE OK".into(),
        }
    }

    pub fn status_color(&self) -> &'static str {
        if !self.error.is_empty() {
            "#FF7A93"
        } else if self.is_ready() {
            "#6EE7B7"
        } else {
            "#6476A6"
        }
    }
}

// ---------- process command line (PEB) ----------

fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(std::iter::once(0)).collect()
}

fn read_process_memory(handle: *mut c_void, address: usize, size: usize) -> Option<Vec<u8>> {
    use windows_sys::Win32::System::Diagnostics::Debug::ReadProcessMemory;
    let mut buf = vec![0u8; size];
    let mut read = 0usize;
    let ok = unsafe {
        ReadProcessMemory(
            handle,
            address as *const c_void,
            buf.as_mut_ptr() as *mut c_void,
            size,
            &mut read,
        )
    };
    if ok == 0 || read != size {
        return None;
    }
    Some(buf)
}

pub fn process_command_line(pid: i32) -> String {
    use windows_sys::Win32::Foundation::CloseHandle;
    use windows_sys::Win32::System::Threading::{OpenProcess, PROCESS_QUERY_INFORMATION, PROCESS_VM_READ};
    use windows_sys::Wdk::System::Threading::NtQueryInformationProcess;

    const PROCESS_BASIC_INFORMATION_SIZE: usize = 48;

    unsafe {
        let handle = OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, 0, pid as u32);
        if handle.is_null() {
            return String::new();
        }
        let mut pbi = [0usize; 6];
        let mut ret_len: u32 = 0;
        let status = NtQueryInformationProcess(
            handle,
            0,
            pbi.as_mut_ptr() as *mut c_void,
            PROCESS_BASIC_INFORMATION_SIZE as u32,
            &mut ret_len,
        );
        if status != 0 || pbi[1] == 0 {
            CloseHandle(handle);
            return String::new();
        }
        let peb = pbi[1];
        let Some(pp_bytes) = read_process_memory(handle, peb + 0x20, 8) else {
            CloseHandle(handle);
            return String::new();
        };
        let parameters = u64::from_le_bytes(pp_bytes.try_into().unwrap()) as usize;
        if parameters == 0 {
            CloseHandle(handle);
            return String::new();
        }
        let Some(us_bytes) = read_process_memory(handle, parameters + 0x70, 16) else {
            CloseHandle(handle);
            return String::new();
        };
        let length = u16::from_le_bytes([us_bytes[0], us_bytes[1]]) as usize;
        let buffer = u64::from_le_bytes(us_bytes[8..16].try_into().unwrap()) as usize;
        if length == 0 || buffer == 0 || length > 0x8000 {
            CloseHandle(handle);
            return String::new();
        }
        let Some(text_bytes) = read_process_memory(handle, buffer, length) else {
            CloseHandle(handle);
            return String::new();
        };
        CloseHandle(handle);
        let u16s: Vec<u16> = text_bytes
            .chunks_exact(2)
            .map(|c| u16::from_le_bytes([c[0], c[1]]))
            .collect();
        String::from_utf16_lossy(&u16s)
    }
}

// ---------- window detection ----------

struct WindowSearch {
    pid: u32,
    visible: *mut c_void,
    hidden: *mut c_void,
}

unsafe extern "system" fn enum_windows_proc(hwnd: *mut c_void, lparam: isize) -> i32 {
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        GetClassNameW, GetWindowTextLengthW, GetWindowThreadProcessId, IsWindowVisible,
    };
    let ctx = &mut *(lparam as *mut WindowSearch);
    let mut owner: u32 = 0;
    GetWindowThreadProcessId(hwnd, &mut owner);
    if owner != ctx.pid {
        return 1;
    }
    let mut class_buf = [0u16; 64];
    let len = GetClassNameW(hwnd, class_buf.as_mut_ptr(), 64);
    if len <= 0 {
        return 1;
    }
    let class = String::from_utf16_lossy(&class_buf[..len as usize]);
    if class != "WINDOWSCLIENT" {
        return 1;
    }
    if GetWindowTextLengthW(hwnd) <= 0 {
        return 1;
    }
    if IsWindowVisible(hwnd) != 0 {
        ctx.visible = hwnd;
        return 0;
    }
    if ctx.hidden.is_null() {
        ctx.hidden = hwnd;
    }
    1
}

fn find_window(pid: u32) -> (bool, bool) {
    use windows_sys::Win32::UI::WindowsAndMessaging::EnumWindows;
    let mut ctx = WindowSearch {
        pid,
        visible: std::ptr::null_mut(),
        hidden: std::ptr::null_mut(),
    };
    unsafe {
        EnumWindows(
            Some(enum_windows_proc),
            &mut ctx as *mut WindowSearch as isize,
        );
    }
    let has = !ctx.visible.is_null() || !ctx.hidden.is_null();
    (has, !ctx.visible.is_null())
}

// ---------- command line parsing ----------

fn percent_decode(input: &str) -> String {
    let bytes = input.as_bytes();
    let mut out: Vec<u8> = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' && i + 2 < bytes.len() {
            if let (Some(h), Some(l)) = (hex_val(bytes[i + 1]), hex_val(bytes[i + 2])) {
                out.push((h << 4) | l);
                i += 3;
                continue;
            }
        }
        out.push(bytes[i]);
        i += 1;
    }
    String::from_utf8_lossy(&out).to_string()
}

fn hex_val(b: u8) -> Option<u8> {
    match b {
        b'0'..=b'9' => Some(b - b'0'),
        b'a'..=b'f' => Some(b - b'a' + 10),
        b'A'..=b'F' => Some(b - b'A' + 10),
        _ => None,
    }
}

fn find_place_id(text: &str) -> Option<u64> {
    let idx = text.find("placeId=")?;
    let rest = &text[idx + "placeId=".len()..];
    let digits: String = rest.chars().take_while(|c| c.is_ascii_digit()).collect();
    if digits.is_empty() {
        return None;
    }
    digits.parse::<u64>().ok()
}

fn extract_exe(cmd: &str) -> String {
    if let Some(rest) = cmd.strip_prefix('"') {
        if let Some(end) = rest.find('"') {
            return rest[..end].to_string();
        }
    }
    String::new()
}

fn extract_version(exe: &str) -> String {
    let Some(idx) = exe.find("version-") else {
        return String::new();
    };
    let rest = &exe[idx + "version-".len()..];
    rest.chars().take_while(|c| c.is_ascii_hexdigit()).collect()
}

pub fn scan() -> Vec<PlanetInfo> {
    let mut list: Vec<PlanetInfo> = Vec::new();
    let mut sys = sysinfo::System::new();
    sys.refresh_processes(sysinfo::ProcessesToUpdate::All, true);
    for proc_ in sys.processes_by_name(std::ffi::OsStr::new("RobloxPlayerBeta")) {
        let pid = proc_.pid().as_u32() as i32;
        let cmd = process_command_line(pid);
        let tray = cmd.to_ascii_lowercase().contains("--launch-to-tray");
        let decoded = percent_decode(&cmd);
        let place_id = find_place_id(&decoded)
            .or_else(|| find_place_id(&cmd))
            .unwrap_or(0);
        let exe = extract_exe(&cmd);
        let version = extract_version(&exe);
        let (has_window, _visible) = find_window(pid as u32);
        if tray || !has_window {
            continue;
        }
        list.push(PlanetInfo {
            pid,
            exe_path: exe,
            version,
            place_id,
            is_tray: tray,
            has_window,
            ..Default::default()
        });
    }
    list.sort_by(|a, b| {
        a.is_tray
            .cmp(&b.is_tray)
            .then(b.has_window.cmp(&a.has_window))
            .then(a.pid.cmp(&b.pid))
    });
    list
}

#[allow(dead_code)]
pub fn wide_cstr(s: &str) -> Vec<u16> {
    wide(s)
}
