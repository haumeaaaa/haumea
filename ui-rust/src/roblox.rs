use base64::Engine;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::fs;
use std::path::PathBuf;
use std::time::Duration;

pub const DEFAULT_PLACE_ID: i64 = 920587237;
const AUTH_TICKET_URL: &str = "https://auth.roblox.com/v1/authentication-ticket/";
const AUTHENTICATED_USER_URL: &str = "https://users.roblox.com/v1/users/authenticated";
const REFERER: &str = "https://www.roblox.com/";
const BROWSER_UA: &str = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36";
const DPAPI_ENTROPY: &[u8] = b"Haumea.roblox.v1";
const CRYPTPROTECT_UI_FORBIDDEN: u32 = 0x1;
const DPAPI_DESCRIPTION: &str = "Haumea Roblox session";

#[derive(Clone, Debug)]
pub struct RobloxIdentity {
    pub user_id: i64,
    pub username: String,
    pub display_name: String,
}

pub fn extract_cookie(raw: &str) -> Option<String> {
    if raw.trim().is_empty() {
        return None;
    }
    let mut value = raw.trim().to_string();
    let marker = ".ROBLOSECURITY=";
    let lower = value.to_lowercase();
    if let Some(idx) = lower.find(&marker.to_lowercase()) {
        value = value[idx + marker.len()..].to_string();
    }
    if let Some(semi) = value.find(';') {
        value = value[..semi].to_string();
    }
    let trimmed = value.trim().trim_matches('"').to_string();
    if trimmed.is_empty() || trimmed.eq_ignore_ascii_case("deleted") {
        return None;
    }
    Some(trimmed)
}

fn http_agent() -> ureq::Agent {
    ureq::AgentBuilder::new()
        .timeout(Duration::from_secs(20))
        .user_agent(BROWSER_UA)
        .build()
}

pub fn validate_cookie(cookie_raw: &str) -> (Option<RobloxIdentity>, Option<String>) {
    let Some(cleaned) = extract_cookie(cookie_raw) else {
        return (None, Some("Paste a valid .ROBLOSECURITY cookie.".into()));
    };
    let agent = http_agent();
    let result = agent
        .get(AUTHENTICATED_USER_URL)
        .set("Cookie", &format!(".ROBLOSECURITY={}", cleaned))
        .set("Accept", "application/json, text/plain, */*")
        .set("Accept-Language", "en-US,en;q=0.9")
        .call();
    match result {
        Ok(resp) => {
            let body = resp.into_string().unwrap_or_default();
            let Ok(root) = serde_json::from_str::<Value>(&body) else {
                return (None, Some("Roblox returned an unexpected account payload.".into()));
            };
            let id = root.get("id").and_then(|v| v.as_i64()).unwrap_or(0);
            let name = root.get("name").and_then(|v| v.as_str()).unwrap_or("").trim().to_string();
            let display = root.get("displayName").and_then(|v| v.as_str()).unwrap_or("").trim().to_string();
            if id <= 0 || name.is_empty() {
                return (None, Some("Roblox returned an unexpected account payload.".into()));
            }
            let display_name = if display.is_empty() { name.clone() } else { display };
            (
                Some(RobloxIdentity {
                    user_id: id,
                    username: name,
                    display_name,
                }),
                None,
            )
        }
        Err(ureq::Error::Status(401, _)) => (
            None,
            Some("This Roblox session is invalid or expired. Sign in again.".into()),
        ),
        Err(ureq::Error::Status(code, _)) => (
            None,
            Some(format!("Roblox rejected the session (HTTP {}).", code)),
        ),
        Err(e) => (None, Some(format!("Could not reach Roblox: {}", e))),
    }
}

pub fn get_auth_ticket(cookie_raw: &str) -> Result<String, String> {
    let Some(cleaned) = extract_cookie(cookie_raw) else {
        return Err("This account has no saved Roblox session. Sign in again.".into());
    };
    let agent = http_agent();
    let cookie_header = format!(".ROBLOSECURITY={}", cleaned);
    let probe = agent
        .post(AUTH_TICKET_URL)
        .set("Cookie", &cookie_header)
        .set("Referer", REFERER)
        .set("Content-Type", "application/json")
        .send_string("");
    let csrf = match probe {
        Ok(resp) => resp.header("x-csrf-token").map(|s| s.to_string()),
        Err(ureq::Error::Status(429, _)) => {
            return Err("Roblox rate-limited the launch. Wait a moment and try again.".into());
        }
        Err(ureq::Error::Status(code, resp)) => {
            if let Some(t) = resp.header("x-csrf-token") {
                Some(t.to_string())
            } else {
                return Err(format!(
                    "Roblox denied the session (HTTP {}). Sign in to this account again.",
                    code
                ));
            }
        }
        Err(e) => return Err(format!("Could not reach Roblox: {}", e)),
    };
    let Some(csrf) = csrf.filter(|s| !s.is_empty()) else {
        return Err("Roblox returned an empty CSRF token.".into());
    };
    let resp = agent
        .post(AUTH_TICKET_URL)
        .set("Cookie", &cookie_header)
        .set("Referer", REFERER)
        .set("X-CSRF-TOKEN", &csrf)
        .set("RBXAuthenticationNegotiation", "1")
        .set("Content-Type", "application/json")
        .send_string("");
    match resp {
        Ok(r) => match r.header("rbx-authentication-ticket") {
            Some(t) if !t.is_empty() => Ok(t.to_string()),
            _ => Err(format!(
                "Roblox returned HTTP {} with no auth ticket. Sign in to this account again.",
                r.status()
            )),
        },
        Err(ureq::Error::Status(429, _)) => {
            Err("Roblox rate-limited the launch. Wait a moment and try again.".into())
        }
        Err(ureq::Error::Status(code, r)) => {
            if let Some(t) = r.header("rbx-authentication-ticket") {
                if !t.is_empty() {
                    return Ok(t.to_string());
                }
            }
            Err(format!(
                "Roblox returned HTTP {} with no auth ticket. Sign in to this account again.",
                code
            ))
        }
        Err(e) => Err(format!("Could not reach Roblox: {}", e)),
    }
}

pub fn build_launch_uri(ticket: &str, place_id: i64, launch_time_ms: Option<i64>) -> String {
    let resolved = if place_id > 0 { place_id } else { DEFAULT_PLACE_ID };
    let unix_ms = launch_time_ms.unwrap_or_else(|| chrono::Utc::now().timestamp_millis());
    let place_launcher = format!(
        "https://assetgame.roblox.com/game/PlaceLauncher.ashx?request=RequestGame&browserTrackerId=0&placeId={}&isPlayTogetherGame=false",
        resolved
    );
    let encoded = crate::util::form_url_encode(&place_launcher);
    format!(
        "roblox-player:1+launchmode:play+gameinfo:{}+launchtime:{}+placelauncherurl:{}+browsertrackerid:0+robloxLocale:en_us+gameLocale:en_us",
        ticket, unix_ms, encoded
    )
}

pub fn try_parse_place_id(input: &str) -> Option<i64> {
    let trimmed = input.trim();
    if trimmed.is_empty() {
        return None;
    }
    if let Ok(id) = trimmed.parse::<i64>() {
        if id > 0 {
            return Some(id);
        }
    }
    for marker in ["placeId=", "/games/"] {
        if let Some(idx) = trimmed.find(marker) {
            let rest = &trimmed[idx + marker.len()..];
            let digits: String = rest.chars().take_while(|c| c.is_ascii_digit()).collect();
            if let Ok(id) = digits.parse::<i64>() {
                if id > 0 {
                    return Some(id);
                }
            }
        }
    }
    None
}

pub fn start_roblox(launch_uri: &str) -> Result<(), String> {
    use windows_sys::Win32::UI::Shell::ShellExecuteW;
    use windows_sys::Win32::UI::WindowsAndMessaging::SW_SHOWNORMAL;
    let wide: Vec<u16> = launch_uri.encode_utf16().chain(std::iter::once(0)).collect();
    let h = unsafe {
        ShellExecuteW(
            std::ptr::null_mut(),
            std::ptr::null(),
            wide.as_ptr(),
            std::ptr::null(),
            std::ptr::null(),
            SW_SHOWNORMAL,
        )
    };
    if (h as isize) > 32 {
        Ok(())
    } else {
        Err(format!(
            "Could not open the roblox-player protocol: ShellExecuteW returned {}.",
            h as isize
        ))
    }
}

// ---------- multi-instance guard ----------

pub struct RobloxMultiInstanceGuard {
    handle: isize,
}

impl RobloxMultiInstanceGuard {
    pub fn acquire() -> Self {
        use windows_sys::Win32::System::Threading::CreateMutexW;
        let name: Vec<u16> = "ROBLOX_singletonEvent"
            .encode_utf16()
            .chain(std::iter::once(0))
            .collect();
        let handle = unsafe { CreateMutexW(std::ptr::null(), 0, name.as_ptr()) } as isize;
        RobloxMultiInstanceGuard { handle }
    }

    pub fn is_held(&self) -> bool {
        self.handle != 0
    }
}

impl Drop for RobloxMultiInstanceGuard {
    fn drop(&mut self) {
        if self.handle != 0 {
            unsafe {
                windows_sys::Win32::Foundation::CloseHandle(self.handle as *mut std::ffi::c_void);
            }
            self.handle = 0;
        }
    }
}

// ---------- DPAPI ----------

fn dpapi_transform(input: &[u8], protect: bool) -> Result<Vec<u8>, String> {
    use windows_sys::Win32::Foundation::LocalFree;
    use windows_sys::Win32::Security::Cryptography::{
        CRYPT_INTEGER_BLOB, CryptProtectData, CryptUnprotectData,
    };
    let mut in_blob = CRYPT_INTEGER_BLOB {
        cbData: input.len() as u32,
        pbData: input.as_ptr() as *mut u8,
    };
    let mut entropy_blob = CRYPT_INTEGER_BLOB {
        cbData: DPAPI_ENTROPY.len() as u32,
        pbData: DPAPI_ENTROPY.as_ptr() as *mut u8,
    };
    let mut out_blob = CRYPT_INTEGER_BLOB {
        cbData: 0,
        pbData: std::ptr::null_mut(),
    };
    let ok = unsafe {
        if protect {
            let desc: Vec<u16> = DPAPI_DESCRIPTION
                .encode_utf16()
                .chain(std::iter::once(0))
                .collect();
            CryptProtectData(
                &in_blob,
                desc.as_ptr(),
                &entropy_blob,
                std::ptr::null(),
                std::ptr::null(),
                CRYPTPROTECT_UI_FORBIDDEN,
                &mut out_blob,
            )
        } else {
            CryptUnprotectData(
                &in_blob,
                std::ptr::null_mut(),
                &entropy_blob,
                std::ptr::null(),
                std::ptr::null(),
                CRYPTPROTECT_UI_FORBIDDEN,
                &mut out_blob,
            )
        }
    };
    if ok == 0 {
        return Err(format!("DPAPI failed with error {}", std::io::Error::last_os_error().raw_os_error().unwrap_or(0)));
    }
    let output = if out_blob.pbData.is_null() || out_blob.cbData == 0 {
        Vec::new()
    } else {
        unsafe { std::slice::from_raw_parts(out_blob.pbData, out_blob.cbData as usize).to_vec() }
    };
    unsafe {
        if !out_blob.pbData.is_null() {
            LocalFree(out_blob.pbData as *mut std::ffi::c_void);
        }
    }
    Ok(output)
}

fn protect(plain: &str) -> Result<String, String> {
    let out = dpapi_transform(plain.as_bytes(), true)?;
    Ok(base64::engine::general_purpose::STANDARD.encode(out))
}

fn unprotect(protected_base64: &str) -> Result<String, String> {
    let data = base64::engine::general_purpose::STANDARD
        .decode(protected_base64)
        .map_err(|e| e.to_string())?;
    let out = dpapi_transform(&data, false)?;
    Ok(String::from_utf8_lossy(&out).to_string())
}

// ---------- account store ----------

#[derive(Clone, Debug, Default)]
pub struct RobloxAccount {
    pub id: String,
    pub user_id: i64,
    pub username: String,
    pub display_name: String,
    pub cookie_protected: String,
    pub added_at: String,
    pub last_used_at: String,
    pub last_script_path: String,
    pub cookie: String,
}

#[derive(Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
struct WireAccount {
    #[serde(default)]
    id: String,
    #[serde(default)]
    user_id: i64,
    #[serde(default)]
    username: String,
    #[serde(default)]
    display_name: String,
    #[serde(default)]
    cookie_protected: String,
    #[serde(default)]
    added_at: String,
    #[serde(default)]
    last_used_at: String,
    #[serde(default)]
    last_script_path: String,
}

#[derive(Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
struct WireStore {
    #[serde(default = "one")]
    version: u32,
    #[serde(default = "app_name")]
    app: String,
    #[serde(default)]
    accounts: Vec<WireAccount>,
}

fn one() -> u32 {
    1
}
fn app_name() -> String {
    "haumea".into()
}

#[derive(Clone)]
pub struct RobloxAccountStore {
    pub path: PathBuf,
}

impl RobloxAccountStore {
    pub fn new(path: PathBuf) -> Self {
        RobloxAccountStore { path }
    }

    pub fn load_all(&self) -> Vec<RobloxAccount> {
        let Ok(text) = fs::read_to_string(&self.path) else {
            return Vec::new();
        };
        let Ok(doc) = serde_json::from_str::<WireStore>(&text) else {
            return Vec::new();
        };
        let mut result = Vec::new();
        for w in doc.accounts {
            if w.user_id <= 0 {
                continue;
            }
            let mut acc = RobloxAccount {
                id: if w.id.is_empty() { crate::accounts::new_guid() } else { w.id },
                user_id: w.user_id,
                username: w.username,
                display_name: w.display_name,
                cookie_protected: w.cookie_protected,
                added_at: w.added_at,
                last_used_at: w.last_used_at,
                last_script_path: w.last_script_path,
                cookie: String::new(),
            };
            if acc.display_name.is_empty() {
                acc.display_name = acc.username.clone();
            }
            if !acc.cookie_protected.is_empty() {
                acc.cookie = unprotect(&acc.cookie_protected).unwrap_or_default();
            }
            result.push(acc);
        }
        result
    }

    pub fn save_all(&self, accounts: &[RobloxAccount]) -> bool {
        let mut to_write = Vec::with_capacity(accounts.len());
        for acc in accounts {
            let protected_value = if !acc.cookie.is_empty() {
                match protect(&acc.cookie) {
                    Ok(p) => p,
                    Err(_) => return false,
                }
            } else {
                acc.cookie_protected.clone()
            };
            to_write.push(WireAccount {
                id: acc.id.clone(),
                user_id: acc.user_id,
                username: acc.username.clone(),
                display_name: acc.display_name.clone(),
                cookie_protected: protected_value,
                added_at: acc.added_at.clone(),
                last_used_at: acc.last_used_at.clone(),
                last_script_path: acc.last_script_path.clone(),
            });
        }
        let doc = WireStore {
            version: 1,
            app: "haumea".into(),
            accounts: to_write,
        };
        let Ok(text) = serde_json::to_string_pretty(&doc) else {
            return false;
        };
        if let Some(dir) = self.path.parent() {
            let _ = fs::create_dir_all(dir);
        }
        let tmp = PathBuf::from(format!("{}.tmp", self.path.display()));
        if fs::write(&tmp, text).is_err() {
            return false;
        }
        fs::rename(&tmp, &self.path).is_ok()
    }
}
