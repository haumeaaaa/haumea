use crate::paths::Paths;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::fs;
use std::path::PathBuf;

pub const DEFAULT_ITERATIONS: u32 = 120_000;
pub const MIN_NAME_LENGTH: usize = 2;
pub const MAX_NAME_LENGTH: usize = 32;
pub const MIN_PASSWORD_LENGTH: usize = 6;
pub const MAX_PASSWORD_LENGTH: usize = 128;

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct HaumeaAccount {
    #[serde(default)]
    pub id: String,
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub salt: String,
    #[serde(default)]
    pub password_hash: String,
    #[serde(default = "default_iterations")]
    pub iterations: u32,
    #[serde(default)]
    pub key: String,
    #[serde(default)]
    pub key_id: String,
    #[serde(default)]
    pub created_at: String,
}

fn default_iterations() -> u32 {
    DEFAULT_ITERATIONS
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
struct AccountsFile {
    #[serde(default = "default_version")]
    version: u32,
    #[serde(default = "default_app")]
    app: String,
    #[serde(default)]
    updated_at: String,
    #[serde(default)]
    accounts: Vec<HaumeaAccount>,
}

fn default_version() -> u32 {
    1
}
fn default_app() -> String {
    "haumea".into()
}

// ---------- crypto ----------

pub fn random_bytes(len: usize) -> Vec<u8> {
    use windows_sys::Win32::Security::Cryptography::{BCRYPT_USE_SYSTEM_PREFERRED_RNG, BCryptGenRandom};
    let mut buf = vec![0u8; len];
    let status = unsafe {
        BCryptGenRandom(
            std::ptr::null_mut(),
            buf.as_mut_ptr(),
            buf.len() as u32,
            BCRYPT_USE_SYSTEM_PREFERRED_RNG,
        )
    };
    if status != 0 {
        // Extremely unlikely; fall back to a time-seeded xorshift so account creation never panics.
        let mut x = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| d.as_nanos() as u64)
            .unwrap_or(0x9E3779B97F4A7C15)
            | 1;
        for b in buf.iter_mut() {
            x ^= x << 13;
            x ^= x >> 7;
            x ^= x << 17;
            *b = (x & 0xFF) as u8;
        }
    }
    buf
}

pub fn new_guid() -> String {
    let mut b = random_bytes(16);
    b[6] = (b[6] & 0x0F) | 0x40;
    b[8] = (b[8] & 0x3F) | 0x80;
    let h = hex::encode(&b);
    format!("{}-{}-{}-{}-{}", &h[0..8], &h[8..12], &h[12..16], &h[16..20], &h[20..32])
}

fn hmac_sha256(key: &[u8], data: &[u8]) -> [u8; 32] {
    const BLOCK: usize = 64;
    let mut k = [0u8; BLOCK];
    if key.len() > BLOCK {
        let mut h = Sha256::new();
        h.update(key);
        k[..32].copy_from_slice(&h.finalize());
    } else {
        k[..key.len()].copy_from_slice(key);
    }
    let mut ipad = [0x36u8; BLOCK];
    let mut opad = [0x5Cu8; BLOCK];
    for i in 0..BLOCK {
        ipad[i] ^= k[i];
        opad[i] ^= k[i];
    }
    let mut inner = Sha256::new();
    inner.update(ipad);
    inner.update(data);
    let inner_digest = inner.finalize();
    let mut outer = Sha256::new();
    outer.update(opad);
    outer.update(inner_digest);
    let out = outer.finalize();
    let mut result = [0u8; 32];
    result.copy_from_slice(&out);
    result
}

fn pbkdf2_hmac_sha256(password: &[u8], salt: &[u8], iterations: u32, length: usize) -> Vec<u8> {
    let mut out = Vec::with_capacity(length);
    let mut block_index: u32 = 1;
    while out.len() < length {
        let mut salt_block = Vec::with_capacity(salt.len() + 4);
        salt_block.extend_from_slice(salt);
        salt_block.extend_from_slice(&block_index.to_be_bytes());
        let mut u = hmac_sha256(password, &salt_block);
        let mut t = u;
        for _ in 1..iterations {
            u = hmac_sha256(password, &u);
            for i in 0..32 {
                t[i] ^= u[i];
            }
        }
        out.extend_from_slice(&t);
        block_index = block_index.wrapping_add(1);
    }
    out.truncate(length);
    out
}

fn derive(password: &str, salt: &[u8], iterations: u32, length: usize) -> Vec<u8> {
    pbkdf2_hmac_sha256(password.as_bytes(), salt, iterations, length)
}

fn constant_time_eq(a: &[u8], b: &[u8]) -> bool {
    if a.len() != b.len() {
        return false;
    }
    let mut diff = 0u8;
    for i in 0..a.len() {
        diff |= a[i] ^ b[i];
    }
    diff == 0
}

// ---------- naming / validation ----------

pub fn normalize_name(raw: &str) -> String {
    raw.split_whitespace().collect::<Vec<_>>().join(" ")
}

pub fn name_key(name: &str) -> String {
    normalize_name(name).to_lowercase()
}

pub fn validate_name(raw: &str) -> Option<String> {
    let name = normalize_name(raw);
    if name.is_empty() {
        return Some("Enter a name.".into());
    }
    let len = name.chars().count();
    if len < MIN_NAME_LENGTH || len > MAX_NAME_LENGTH {
        return Some(format!(
            "Name must be {} to {} characters.",
            MIN_NAME_LENGTH, MAX_NAME_LENGTH
        ));
    }
    for c in name.chars() {
        if c.is_alphanumeric() || c == ' ' || c == '.' || c == '_' || c == '-' {
            continue;
        }
        return Some("Name can only use letters, numbers, spaces, dots, underscores and hyphens.".into());
    }
    None
}

pub fn validate_password(raw: &str) -> Option<String> {
    let len = raw.chars().count();
    if len == 0 {
        return Some("Enter a password.".into());
    }
    if len < MIN_PASSWORD_LENGTH {
        return Some(format!("Password must be at least {} characters.", MIN_PASSWORD_LENGTH));
    }
    if len > MAX_PASSWORD_LENGTH {
        return Some(format!("Password must be at most {} characters.", MAX_PASSWORD_LENGTH));
    }
    None
}

// ---------- store ----------

#[derive(Clone)]
pub struct AccountStore {
    path: PathBuf,
}

impl AccountStore {
    pub fn new(paths: &Paths) -> Self {
        AccountStore {
            path: paths.accounts_file.clone(),
        }
    }

    pub fn new_at(path: PathBuf) -> Self {
        AccountStore { path }
    }

    pub fn load_all(&self) -> Vec<HaumeaAccount> {
        let Ok(text) = fs::read_to_string(&self.path) else {
            return Vec::new();
        };
        let parsed: Result<AccountsFile, _> = serde_json::from_str(&text);
        match parsed {
            Ok(file) => file.accounts.into_iter().filter(is_usable).collect(),
            Err(_) => Vec::new(),
        }
    }

    pub fn find_by_id(&self, id: &str) -> Option<HaumeaAccount> {
        let wanted = id.trim();
        if wanted.is_empty() {
            return None;
        }
        self.load_all()
            .into_iter()
            .find(|a| a.id.eq_ignore_ascii_case(wanted))
    }

    pub fn find_by_name(&self, name: &str) -> Option<HaumeaAccount> {
        let wanted = name_key(name);
        if wanted.is_empty() {
            return None;
        }
        self.load_all().into_iter().find(|a| name_key(&a.name) == wanted)
    }

    pub fn add(&self, account: &HaumeaAccount) -> Result<(), String> {
        let mut accounts = self.load_all();
        let wanted = name_key(&account.name);
        if accounts.iter().any(|a| name_key(&a.name) == wanted) {
            return Err("That name is already registered.".into());
        }
        accounts.push(account.clone());
        self.save_all(&accounts)
    }

    pub fn update_key(&self, account_id: &str, key: &str, key_id: &str) -> Result<(), String> {
        let wanted = account_id.trim();
        let mut accounts = self.load_all();
        let Some(account) = accounts.iter_mut().find(|a| a.id.eq_ignore_ascii_case(wanted)) else {
            return Err("Account not found.".into());
        };
        let normalized_key = key.trim();
        if normalized_key.is_empty() {
            return Err("Key is required.".into());
        }
        account.key = normalized_key.to_string();
        account.key_id = key_id.trim().to_string();
        self.save_all(&accounts)
    }

    pub fn save_all(&self, accounts: &[HaumeaAccount]) -> Result<(), String> {
        let payload = AccountsFile {
            version: 1,
            app: "haumea".into(),
            updated_at: crate::util::iso_now_millis(),
            accounts: accounts.to_vec(),
        };
        let text = serde_json::to_string_pretty(&payload).map_err(|e| e.to_string())?;
        let tmp = PathBuf::from(format!("{}.{}.tmp", self.path.display(), std::process::id()));
        if let Some(dir) = self.path.parent() {
            let _ = fs::create_dir_all(dir);
        }
        fs::write(&tmp, text).map_err(|e| e.to_string())?;
        fs::rename(&tmp, &self.path).map_err(|e| {
            let _ = fs::remove_file(&tmp);
            e.to_string()
        })
    }
}

fn is_usable(account: &HaumeaAccount) -> bool {
    if account.id.trim().is_empty()
        || account.name.trim().is_empty()
        || account.salt.trim().is_empty()
        || account.password_hash.trim().is_empty()
        || account.key.trim().is_empty()
    {
        return false;
    }
    match (hex::decode(&account.salt), hex::decode(&account.password_hash)) {
        (Ok(s), Ok(h)) => !s.is_empty() && !h.is_empty(),
        _ => false,
    }
}

pub fn create_account(name: &str, password: &str, key: &str, key_id: &str) -> Result<HaumeaAccount, String> {
    let normalized = normalize_name(name);
    if let Some(err) = validate_name(&normalized) {
        return Err(err);
    }
    if let Some(err) = validate_password(password) {
        return Err(err);
    }
    let salt = random_bytes(16);
    let hash = derive(password, &salt, DEFAULT_ITERATIONS, 32);
    Ok(HaumeaAccount {
        id: new_guid(),
        name: normalized,
        salt: hex::encode(&salt),
        password_hash: hex::encode(&hash),
        iterations: DEFAULT_ITERATIONS,
        key: key.to_string(),
        key_id: key_id.to_string(),
        created_at: crate::util::iso_now_millis(),
    })
}

pub fn verify_password(account: &HaumeaAccount, password: &str) -> bool {
    let Ok(salt) = hex::decode(&account.salt) else {
        return false;
    };
    let Ok(expected) = hex::decode(&account.password_hash) else {
        return false;
    };
    if salt.is_empty() || expected.is_empty() {
        return false;
    }
    let iterations = account.iterations.clamp(1_000, 2_000_000);
    let actual = derive(password, &salt, iterations, expected.len());
    constant_time_eq(&actual, &expected)
}
