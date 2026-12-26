use crate::accounts::AccountStore;
use base64::Engine;
use chrono::{DateTime, Utc};
use p256::ecdsa::signature::Verifier;
use p256::ecdsa::{Signature, VerifyingKey};
use serde_json::Value;
use std::fs;
use std::path::PathBuf;

pub const SIG_VERSION: &str = "v3";
pub const INVALID_FORMAT_MESSAGE: &str = "Enter a license key in the format KF-XXXX-XXXX-XXXX-XXXX.";
const SPKI_BASE64: &str = "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAE3NUHe3tyWTevPIy0RGCFikYBSNRkMrFFb29Y8dV57V3Giwzbji/3Glb10NhnJWYsJGxfEdzG2qe7iaC0mdK6Tw==";

#[derive(Clone, Debug, Default)]
pub struct LicenseInfo {
    pub id: String,
    pub key: String,
    pub label: String,
    pub created_at: String,
    pub expires_at: Option<String>,
    pub status: String,
    pub revoked_at: Option<String>,
    pub used_at: Option<String>,
    pub used_by: Option<String>,
    pub used_by_name: String,
    pub hwid: String,
    pub signature: String,
}

#[derive(Clone, Debug, Default)]
pub struct LicenseCheck {
    pub valid: bool,
    pub state: String,
    pub message: String,
    pub key: Option<LicenseInfo>,
}

impl LicenseCheck {
    fn fail(state: &str, message: &str, key: Option<LicenseInfo>) -> Self {
        LicenseCheck {
            valid: false,
            state: state.to_string(),
            message: message.to_string(),
            key,
        }
    }
    fn valid(info: LicenseInfo) -> Self {
        LicenseCheck {
            valid: true,
            state: "valid".into(),
            message: "License key accepted.".into(),
            key: Some(info),
        }
    }
}

fn is_key_format(key: &str) -> bool {
    let b = key.as_bytes();
    if b.len() != 22 {
        return false;
    }
    if &b[0..3] != b"KF-" {
        return false;
    }
    for (i, &c) in b.iter().enumerate().skip(3) {
        if (i - 3) % 5 == 4 {
            if c != b'-' {
                return false;
            }
        } else if !(c.is_ascii_uppercase() || c.is_ascii_digit()) {
            return false;
        }
    }
    true
}

pub fn normalize_key(raw: &str) -> String {
    if raw.trim().is_empty() {
        return String::new();
    }
    let mut s: String = raw
        .trim()
        .to_uppercase()
        .chars()
        .filter(|c| !matches!(c, ' ' | '\t'))
        .map(|c| match c {
            '\u{2013}' | '\u{2014}' => '-',
            other => other,
        })
        .collect();
    if is_key_format(&s) {
        return s;
    }
    let alnum: String = s.chars().filter(|c| c.is_ascii_alphanumeric()).collect();
    let alnum = alnum.strip_prefix("KF").unwrap_or(&alnum);
    if alnum.len() == 16 && alnum.chars().all(|c| c.is_ascii_uppercase() || c.is_ascii_digit()) {
        s = format!(
            "KF-{}-{}-{}-{}",
            &alnum[0..4],
            &alnum[4..8],
            &alnum[8..12],
            &alnum[12..16]
        );
        return s;
    }
    s
}

pub fn is_valid_account_id(owner: &str) -> bool {
    let s = owner.trim().to_lowercase();
    let b = s.as_bytes();
    if b.len() != 36 {
        return false;
    }
    for (i, &c) in b.iter().enumerate() {
        match i {
            8 | 13 | 18 | 23 => {
                if c != b'-' {
                    return false;
                }
            }
            _ => {
                if !(c.is_ascii_hexdigit() && !c.is_ascii_uppercase()) {
                    return false;
                }
            }
        }
    }
    true
}

fn is_sig_hex(s: &str) -> bool {
    s.len() == 128 && s.bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
}

fn is_hwid_hex(s: &str) -> bool {
    s.len() == 64 && s.bytes().all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
}

pub fn normalize_account_name(raw: &str) -> String {
    if raw.trim().is_empty() {
        return String::new();
    }
    let collapsed = raw.split_whitespace().collect::<Vec<_>>().join(" ");
    collapsed.chars().take(60).collect()
}

fn verify_signature(payload: &str, sig_hex: &str) -> bool {
    let Ok(sig_bytes) = hex::decode(sig_hex) else {
        return false;
    };
    if sig_bytes.len() != 64 {
        return false;
    }
    let Ok(spki) = base64::engine::general_purpose::STANDARD.decode(SPKI_BASE64) else {
        return false;
    };
    if spki.len() < 65 {
        return false;
    }
    let sec1 = &spki[spki.len() - 65..];
    let Ok(vk) = VerifyingKey::from_sec1_bytes(sec1) else {
        return false;
    };
    let Ok(sig) = Signature::from_slice(&sig_bytes) else {
        return false;
    };
    vk.verify(payload.as_bytes(), &sig).is_ok()
}

fn payload(
    id: &str,
    key: &str,
    created_at: &str,
    expires_at: Option<&str>,
    status: &str,
    used_at: Option<&str>,
    used_by: Option<&str>,
    used_by_name: &str,
    hwid: &str,
) -> String {
    [
        SIG_VERSION,
        id,
        key,
        created_at,
        expires_at.unwrap_or(""),
        status,
        used_at.unwrap_or(""),
        used_by.unwrap_or(""),
        used_by_name,
        hwid,
    ]
    .join("|")
}

fn str_prop(obj: &Value, name: &str) -> Option<String> {
    obj.get(name).and_then(|v| v.as_str()).map(|s| s.to_string())
}

fn has_prop(obj: &Value, name: &str) -> bool {
    obj.get(name).is_some()
}

fn try_read_record(item: &Value) -> Option<LicenseInfo> {
    let id = str_prop(item, "id")?;
    let key_raw = str_prop(item, "key")?;
    let label = str_prop(item, "label").unwrap_or_default();
    let created_at_raw = str_prop(item, "createdAt")?;
    let expires_at_raw = str_prop(item, "expiresAt");
    let status = str_prop(item, "status")?;
    let revoked_at = str_prop(item, "revokedAt");
    let sig = str_prop(item, "sig")?;

    let id_lower = id.to_lowercase();
    if !is_valid_account_id(&id_lower) {
        return None;
    }
    let key = normalize_key(&key_raw);
    if !is_key_format(&key) {
        return None;
    }
    if crate::util::parse_iso(&created_at_raw).is_none() {
        return None;
    }
    if let Some(exp) = &expires_at_raw {
        if crate::util::parse_iso(exp).is_none() {
            return None;
        }
    }
    if status != "active" && status != "inactive" && status != "revoked" {
        return None;
    }
    if !is_sig_hex(&sig) {
        return None;
    }

    let mut hwid = String::new();
    if let Some(h) = item.get("hwid") {
        if !h.is_null() {
            let Some(s) = h.as_str() else {
                return None;
            };
            hwid = s.trim().to_lowercase();
            if !hwid.is_empty() && !is_hwid_hex(&hwid) {
                return None;
            }
        }
    }

    let has_used_at = has_prop(item, "usedAt");
    let has_used_by = has_prop(item, "usedBy");
    let has_used_by_name = has_prop(item, "usedByName");

    let mut raw_used_at: Option<String> = None;
    if has_used_at {
        let el = item.get("usedAt").unwrap();
        if !el.is_null() {
            let Some(s) = el.as_str() else {
                return None;
            };
            if s.trim().is_empty() || crate::util::parse_iso(s).is_none() {
                return None;
            }
            raw_used_at = Some(s.to_string());
        }
    }

    let mut raw_used_by: Option<String> = None;
    if raw_used_at.is_some() {
        if !has_used_by {
            return None;
        }
        let el = item.get("usedBy").unwrap();
        let Some(s) = el.as_str() else {
            return None;
        };
        let s = s.trim().to_lowercase();
        if !is_valid_account_id(&s) {
            return None;
        }
        raw_used_by = Some(s);
    }

    let mut raw_used_by_name = String::new();
    if raw_used_at.is_some() && has_used_by_name {
        let el = item.get("usedByName").unwrap();
        if !el.is_null() {
            let Some(s) = el.as_str() else {
                return None;
            };
            raw_used_by_name = normalize_account_name(s);
        }
    }

    let created_canon = crate::util::canonical_iso(&created_at_raw);
    let expires_canon = expires_at_raw.as_ref().map(|e| crate::util::canonical_iso(e));
    let used_at_canon = raw_used_at.as_ref().map(|u| crate::util::canonical_iso(u));
    let payload_str = if raw_used_at.is_none() {
        payload(
            &id_lower,
            &key,
            &created_canon,
            expires_canon.as_deref(),
            &status,
            None,
            None,
            "",
            &hwid,
        )
    } else {
        payload(
            &id_lower,
            &key,
            &created_canon,
            expires_canon.as_deref(),
            &status,
            used_at_canon.as_deref(),
            raw_used_by.as_deref(),
            &raw_used_by_name,
            &hwid,
        )
    };
    if !verify_signature(&payload_str, &sig) {
        return None;
    }

    Some(LicenseInfo {
        id: id_lower,
        key,
        label,
        created_at: created_canon,
        expires_at: expires_canon,
        status,
        revoked_at,
        used_at: used_at_canon,
        used_by: raw_used_by,
        used_by_name: raw_used_by_name,
        hwid,
        signature: sig,
    })
}

pub struct LicenseProvider {
    pub registry_path: PathBuf,
    accounts: AccountStore,
}

impl LicenseProvider {
    pub fn new(paths: &crate::paths::Paths) -> Self {
        LicenseProvider {
            registry_path: paths.data_dir.join("keys.json"),
            accounts: AccountStore::new(paths),
        }
    }

    fn claimed_by_another_local_account(&self, normalized_key: &str, owner: &str) -> bool {
        for account in self.accounts.load_all() {
            if account.id.eq_ignore_ascii_case(owner) {
                continue;
            }
            if normalize_key(&account.key) == normalized_key {
                return true;
            }
        }
        false
    }

    // account_id == None: validating for redemption (a key used by an account
    // in the signed registry is rejected).
    // account_id == Some: validating a signed-in account.
    pub fn validate(&self, raw_key: &str, now_utc: Option<DateTime<Utc>>, account_id: Option<&str>) -> LicenseCheck {
        let key = normalize_key(raw_key);
        if !is_key_format(&key) {
            return LicenseCheck::fail("invalid_format", INVALID_FORMAT_MESSAGE, None);
        }
        if !self.registry_path.exists() {
            return LicenseCheck::fail("no_registry", "No license registry yet. Try again later.", None);
        }
        let Ok(text) = fs::read_to_string(&self.registry_path) else {
            return LicenseCheck::fail("bad_registry", "The license registry is unreadable. Try again later.", None);
        };
        let Ok(root) = serde_json::from_str::<Value>(&text) else {
            return LicenseCheck::fail("bad_registry", "The license registry is unreadable. Try again later.", None);
        };
        let Some(keys_el) = root.get("keys").and_then(|k| k.as_array()) else {
            return LicenseCheck::fail("bad_registry", "The license registry is invalid. Try again later.", None);
        };

        let mut damaged = false;
        let mut matched: Option<LicenseInfo> = None;
        for item in keys_el {
            if !item.is_object() {
                continue;
            }
            let Some(candidate) = str_prop(item, "key") else {
                continue;
            };
            if normalize_key(&candidate) != key {
                continue;
            }
            if let Some(info) = try_read_record(item) {
                matched = Some(info);
                break;
            }
            damaged = true;
        }

        let Some(info) = matched else {
            return if damaged {
                LicenseCheck::fail("invalid_signature", "This key is not valid.", None)
            } else {
                LicenseCheck::fail("unknown", "This key was not found. Check the key and try again.", None)
            };
        };

        let now = now_utc.unwrap_or_else(Utc::now);
        if info.status == "revoked" {
            return LicenseCheck::fail("revoked", "This key was revoked.", Some(info));
        }
        if let Some(exp_raw) = &info.expires_at {
            let Some(expiry) = crate::util::parse_iso(exp_raw) else {
                return LicenseCheck::fail("bad_registry", "The key expiry in the license registry is invalid.", Some(info));
            };
            if expiry <= now {
                return LicenseCheck::fail("expired", "This key has expired.", Some(info));
            }
        }
        if info.status == "inactive" {
            return LicenseCheck::fail("inactive", "This key is deactivated.", Some(info));
        }
        if !info.hwid.is_empty() && info.hwid != crate::machine::machine_id() {
            return LicenseCheck::fail(
                "hwid",
                "This key is bound to another machine. Ask the owner for a key for this machine.",
                Some(info),
            );
        }

        let owner = account_id.unwrap_or("").trim().to_lowercase();
        if info.used_at.is_some() {
            if owner.is_empty() {
                return LicenseCheck::fail(
                    "used",
                    "This key was already used to create an account. Each key works only once.",
                    Some(info),
                );
            }
            let used_by = info.used_by.clone().unwrap_or_default();
            if !used_by.eq_ignore_ascii_case(&owner) {
                return LicenseCheck::fail("used", "This key is linked to another account.", Some(info));
            }
            return LicenseCheck::valid(info);
        }
        if owner.is_empty() {
            return LicenseCheck::valid(info);
        }
        if self.claimed_by_another_local_account(&key, &owner) {
            return LicenseCheck::fail("used", "This key is linked to another account.", Some(info));
        }
        LicenseCheck::valid(info)
    }

    pub fn redeem_key(
        &self,
        raw_key: &str,
        account_id: &str,
        account_name: &str,
        now_utc: Option<DateTime<Utc>>,
    ) -> LicenseCheck {
        let owner = account_id.trim().to_lowercase();
        if !is_valid_account_id(&owner) {
            return LicenseCheck::fail("invalid_account", "Account id is invalid.", None);
        }
        let name = normalize_account_name(account_name);
        if name.is_empty() {
            return LicenseCheck::fail("invalid_account", "Account name is required.", None);
        }
        let check = self.validate(raw_key, now_utc, Some(&owner));
        if !check.valid {
            return check;
        }
        let Some(info) = check.key.clone() else {
            return check;
        };
        if info.used_at.is_some() {
            if info.used_by.as_deref().unwrap_or("").to_lowercase() != owner {
                return LicenseCheck::fail("used", "This key is linked to another account.", Some(info));
            }
            return LicenseCheck {
                valid: true,
                state: "redeemed".into(),
                message: "License key activated.".into(),
                key: Some(info),
            };
        }
        let now_iso = now_utc
            .unwrap_or_else(Utc::now)
            .format("%Y-%m-%dT%H:%M:%S%.3fZ")
            .to_string();
        let updated = LicenseInfo {
            used_at: Some(now_iso),
            used_by: Some(owner),
            used_by_name: name,
            ..info
        };
        LicenseCheck {
            valid: true,
            state: "redeemed".into(),
            message: "License key activated.".into(),
            key: Some(updated),
        }
    }

    pub fn describe_expiry(info: &LicenseInfo) -> String {
        match &info.expires_at {
            None => "never expires".into(),
            Some(raw) => match crate::util::local_datetime_from_iso(raw) {
                Some(local) => format!("expires {}", local),
                None => "unknown expiry".into(),
            },
        }
    }
}
