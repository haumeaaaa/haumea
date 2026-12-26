use gpui::{Hsla, Rgba, rgb, rgba};

// Palette derived from the old Haumea WPF chrome (deep space navy + Haumea purple).
pub fn bg0() -> Rgba { rgb(0x0B0E17) }
pub fn bg1() -> Rgba { rgb(0x10141F) }
pub fn bg2() -> Rgba { rgb(0x151A2A) }
pub fn bg3() -> Rgba { rgb(0x1B2136) }
pub fn bg4() -> Rgba { rgb(0x232B45) }
pub fn border() -> Rgba { rgb(0x222A42) }
pub fn border_hi() -> Rgba { rgb(0x33405F) }

pub fn accent() -> Rgba { rgb(0x9979E2) }
pub fn accent_hi() -> Rgba { rgb(0xB8A0F5) }
pub fn accent_soft() -> Rgba { rgba(0x9979E226) }
pub fn accent_line() -> Rgba { rgba(0x9979E266) }

pub fn ok() -> Rgba { rgb(0x6EE7B7) }
pub fn warn() -> Rgba { rgb(0xFFD166) }
pub fn danger() -> Rgba { rgb(0xFF9FB8) }
pub fn danger_hot() -> Rgba { rgb(0xFF7A93) }
pub fn info() -> Rgba { rgb(0x79E2FF) }
pub fn teal() -> Rgba { rgb(0x5EEAD4) }

pub fn text() -> Rgba { rgb(0xF4F7FF) }
pub fn text2() -> Rgba { rgb(0xE6EBF3) }
pub fn muted() -> Rgba { rgb(0xAAB2CA) }
pub fn dim() -> Rgba { rgb(0x7C879B) }
pub fn faint() -> Rgba { rgb(0x4A5570) }

pub fn alpha(c: Rgba, a: f32) -> Hsla {
    c.opacity(a).into()
}

// Syntax colors for the Luau editor.
pub fn syn_kw() -> Rgba { rgb(0xC792EA) }
pub fn syn_str() -> Rgba { rgb(0xC3E88D) }
pub fn syn_num() -> Rgba { rgb(0xF78C6C) }
pub fn syn_com() -> Rgba { rgb(0x5C6784) }
pub fn syn_fn() -> Rgba { rgb(0x82AAFF) }
pub fn syn_global() -> Rgba { rgb(0xFFCB6B) }
pub fn syn_punct() -> Rgba { rgb(0x89DDFF) }
