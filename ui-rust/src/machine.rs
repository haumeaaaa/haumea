use sha2::{Digest, Sha256};
use std::ffi::OsString;
use std::os::windows::ffi::OsStringExt;

const KEY_PATH: &str = "SOFTWARE\\Microsoft\\Cryptography";

fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16().chain(std::iter::once(0)).collect()
}

// Reads HKLM\SOFTWARE\Microsoft\Cryptography\MachineGuid (64-bit registry view).
fn read_machine_guid() -> String {
    use windows_sys::Win32::System::Registry::{
        HKEY, HKEY_LOCAL_MACHINE, KEY_READ, KEY_WOW64_64KEY, RegCloseKey, RegOpenKeyExW,
        RegQueryValueExW, REG_SZ,
    };

    let subkey = wide(KEY_PATH);
    let value_name = wide("MachineGuid");
    let mut hkey: HKEY = std::ptr::null_mut();
    let status = unsafe {
        RegOpenKeyExW(
            HKEY_LOCAL_MACHINE,
            subkey.as_ptr(),
            0,
            KEY_READ | KEY_WOW64_64KEY,
            &mut hkey,
        )
    };
    if status != 0 {
        return String::new();
    }
    let mut data_type: u32 = 0;
    let mut size: u32 = 512;
    let mut buf = vec![0u8; size as usize];
    let status = unsafe {
        RegQueryValueExW(
            hkey,
            value_name.as_ptr(),
            std::ptr::null_mut(),
            &mut data_type,
            buf.as_mut_ptr(),
            &mut size,
        )
    };
    unsafe { RegCloseKey(hkey) };
    if status != 0 || data_type != REG_SZ || size < 2 {
        return String::new();
    }
    let u16_len = (size as usize) / 2;
    let mut u16s: Vec<u16> = Vec::with_capacity(u16_len);
    for i in 0..u16_len {
        let v = u16::from_le_bytes([buf[i * 2], buf[i * 2 + 1]]);
        if v == 0 {
            break;
        }
        u16s.push(v);
    }
    OsString::from_wide(&u16s).to_string_lossy().trim().to_string()
}

fn compute_id() -> String {
    let mut seed = read_machine_guid();
    if seed.is_empty() {
        let machine = std::env::var("COMPUTERNAME").unwrap_or_default();
        let domain = std::env::var("USERDOMAIN").unwrap_or_default();
        seed = format!("{}|{}", machine, domain);
    }
    let mut hasher = Sha256::new();
    hasher.update(format!("haumea-hwid-v1|{}", seed.to_lowercase()).as_bytes());
    let digest = hasher.finalize();
    hex::encode(digest)
}

pub fn machine_id() -> String {
    static CACHE: std::sync::OnceLock<String> = std::sync::OnceLock::new();
    CACHE.get_or_init(compute_id).clone()
}
