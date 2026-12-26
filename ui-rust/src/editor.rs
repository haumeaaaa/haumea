use std::ops::Range;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum SynKind {
    Text,
    Keyword,
    String,
    Number,
    Comment,
    Function,
    Global,
    Punct,
}

#[derive(Clone, Debug)]
pub struct Token {
    pub start: usize,
    pub end: usize,
    pub kind: SynKind,
}

const KEYWORDS: &[&str] = &[
    "and", "break", "do", "else", "elseif", "end", "false", "for", "function", "if", "in",
    "local", "nil", "not", "or", "repeat", "return", "then", "true", "until", "while",
    "continue", "type", "export",
];

const GLOBALS: &[&str] = &[
    "game", "workspace", "script", "shared", "plugin", "require", "typeof", "tostring",
    "tonumber", "pairs", "ipairs", "next", "select", "pcall", "xpcall", "error", "assert",
    "print", "warn", "task", "wait", "spawn", "delay", "tick", "time", "os", "string",
    "table", "math", "coroutine", "bit32", "utf8", "buffer", "vector", "Instance", "Vector3",
    "Vector2", "CFrame", "Color3", "UDim2", "UDim", "Enum", "Ray", "Region3", "TweenInfo",
    "NumberRange", "BrickColor", "Random", "getgenv", "getrenv", "getfenv", "setfenv",
    "hookfunction", "hookmetamethod", "newcclosure", "checkcaller", "getrawmetatable",
    "setreadonly", "isreadonly", "getconnections", "firesignal", "fireclickdetector",
    "firetouchinterest", "getgc", "getloadedmodules", "getnilinstances", "getinstances",
    "getreg", "getupvalue", "setupvalue", "getupvalues", "getconstants", "getproto",
    "sethiddenproperty", "gethiddenproperty", "setscriptable", "make_writeable",
    "identifyexecutor", "gethui", "protectgui", "syn", "decompile", "getscriptbytecode",
    "loadstring", "request", "http_request", "readfile", "writefile", "appendfile",
    "isfile", "isfolder", "listfiles", "makefolder", "delfile", "delfolder", "loadfile",
    "getcustomasset", "cloneref", "compareinstances", "setclipboard", "toclipboard",
    "mousemoverel", "mouse1click", "mouse2click", "keypress", "keyrelease", "iskeypressed",
    "setfpscap", "queue_on_teleport", "queueonteleport", "getthreadidentity",
    "setthreadidentity", "setidentity", "getidentity", "crypt", "debug", "io",
];

fn is_ident_start(c: char) -> bool {
    c.is_ascii_alphabetic() || c == '_'
}
fn is_ident_continue(c: char) -> bool {
    c.is_ascii_alphanumeric() || c == '_'
}

fn long_bracket_level(bytes: &[u8], i: usize) -> Option<(usize, usize)> {
    // Returns (level, content_start_index_after_opening_bracket) if bytes[i] == '['
    if i >= bytes.len() || bytes[i] != b'[' {
        return None;
    }
    let mut j = i + 1;
    let mut level = 0usize;
    while j < bytes.len() && bytes[j] == b'=' {
        level += 1;
        j += 1;
    }
    if j < bytes.len() && bytes[j] == b'[' {
        Some((level, j + 1))
    } else {
        None
    }
}

fn find_long_bracket_end(bytes: &[u8], from: usize, level: usize) -> Option<usize> {
    let mut i = from;
    while i < bytes.len() {
        if bytes[i] == b']' {
            let mut j = i + 1;
            let mut l = 0usize;
            while j < bytes.len() && bytes[j] == b'=' {
                l += 1;
                j += 1;
            }
            if l == level && j < bytes.len() && bytes[j] == b']' {
                return Some(j + 1);
            }
        }
        i += 1;
    }
    None
}

// Tokenizes Luau source into contiguous, non-overlapping byte ranges covering the whole text.
pub fn tokenize(text: &str) -> Vec<Token> {
    let bytes = text.as_bytes();
    let len = bytes.len();
    let mut tokens: Vec<Token> = Vec::new();
    let mut i = 0usize;
    let mut last_function_kw = false;

    let push = |tokens: &mut Vec<Token>, start: usize, end: usize, kind: SynKind| {
        if end > start {
            tokens.push(Token { start, end, kind });
        }
    };

    while i < len {
        let b = bytes[i];
        // whitespace
        if b.is_ascii_whitespace() {
            let start = i;
            while i < len && bytes[i].is_ascii_whitespace() {
                i += 1;
            }
            push(&mut tokens, start, i, SynKind::Text);
            continue;
        }
        // comments
        if b == b'-' && i + 1 < len && bytes[i + 1] == b'-' {
            let start = i;
            let mut j = i + 2;
            if j < len && bytes[j] == b'[' {
                if let Some((level, content_start)) = long_bracket_level(bytes, j) {
                    let end = find_long_bracket_end(bytes, content_start, level).unwrap_or(len);
                    push(&mut tokens, start, end, SynKind::Comment);
                    i = end;
                    continue;
                }
            }
            while j < len && bytes[j] != b'\n' {
                j += 1;
            }
            push(&mut tokens, start, j, SynKind::Comment);
            i = j;
            continue;
        }
        // long strings
        if b == b'[' {
            if let Some((level, content_start)) = long_bracket_level(bytes, i) {
                let start = i;
                let end = find_long_bracket_end(bytes, content_start, level).unwrap_or(len);
                push(&mut tokens, start, end, SynKind::String);
                i = end;
                continue;
            }
        }
        // quoted strings
        if b == b'"' || b == b'\'' {
            let quote = b;
            let start = i;
            i += 1;
            while i < len {
                let c = bytes[i];
                if c == b'\\' {
                    i += 2;
                    if i > len {
                        i = len;
                    }
                    continue;
                }
                if c == quote {
                    i += 1;
                    break;
                }
                if c == b'\n' {
                    break;
                }
                i += 1;
            }
            push(&mut tokens, start, i, SynKind::String);
            last_function_kw = false;
            continue;
        }
        // numbers
        if b.is_ascii_digit() || (b == b'.' && i + 1 < len && bytes[i + 1].is_ascii_digit()) {
            let start = i;
            if b == b'0' && i + 1 < len && (bytes[i + 1] == b'x' || bytes[i + 1] == b'X') {
                i += 2;
                while i < len && (bytes[i].is_ascii_hexdigit() || bytes[i] == b'_') {
                    i += 1;
                }
            } else {
                while i < len && (bytes[i].is_ascii_digit() || bytes[i] == b'_') {
                    i += 1;
                }
                if i < len && bytes[i] == b'.' && !(i + 1 < len && bytes[i + 1] == b'.') {
                    i += 1;
                    while i < len && (bytes[i].is_ascii_digit() || bytes[i] == b'_') {
                        i += 1;
                    }
                }
                if i < len && (bytes[i] == b'e' || bytes[i] == b'E') {
                    let save = i;
                    i += 1;
                    if i < len && (bytes[i] == b'+' || bytes[i] == b'-') {
                        i += 1;
                    }
                    let digits_start = i;
                    while i < len && bytes[i].is_ascii_digit() {
                        i += 1;
                    }
                    if i == digits_start {
                        i = save;
                    }
                }
            }
            push(&mut tokens, start, i, SynKind::Number);
            last_function_kw = false;
            continue;
        }
        // identifiers / keywords
        let ch = text[i..].chars().next().unwrap();
        if is_ident_start(ch) {
            let start = i;
            i += ch.len_utf8();
            while i < len {
                let c = text[i..].chars().next().unwrap();
                if is_ident_continue(c) {
                    i += c.len_utf8();
                } else {
                    break;
                }
            }
            let word = &text[start..i];
            let kind = if KEYWORDS.contains(&word) {
                last_function_kw = word == "function";
                SynKind::Keyword
            } else if last_function_kw {
                last_function_kw = false;
                SynKind::Function
            } else if GLOBALS.contains(&word) {
                last_function_kw = false;
                SynKind::Global
            } else {
                // function call or method call
                let mut j = i;
                while j < len && (bytes[j] == b' ' || bytes[j] == b'\t') {
                    j += 1;
                }
                let is_call = j < len && bytes[j] == b'(';
                last_function_kw = false;
                if is_call { SynKind::Function } else { SynKind::Text }
            };
            push(&mut tokens, start, i, kind);
            continue;
        }
        // punctuation / operators (single char is enough for coloring)
        let start = i;
        i += ch.len_utf8();
        push(&mut tokens, start, i, SynKind::Punct);
    }
    tokens
}
