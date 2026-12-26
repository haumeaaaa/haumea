use crate::util::{format_count, parse_iso, url_encode};
use serde_json::Value;
use std::time::Duration;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ScriptSourceFilter {
    All,
    ScriptBlox,
    RobloxScripts,
}

impl ScriptSourceFilter {
    pub fn label(self) -> &'static str {
        match self {
            ScriptSourceFilter::All => "All sources",
            ScriptSourceFilter::ScriptBlox => "ScriptBlox",
            ScriptSourceFilter::RobloxScripts => "RobloxScripts",
        }
    }
    pub fn all() -> [ScriptSourceFilter; 3] {
        [
            ScriptSourceFilter::All,
            ScriptSourceFilter::ScriptBlox,
            ScriptSourceFilter::RobloxScripts,
        ]
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ScriptSort {
    Relevance,
    MostViewed,
    Newest,
}

impl ScriptSort {
    pub fn label(self) -> &'static str {
        match self {
            ScriptSort::Relevance => "Relevance",
            ScriptSort::MostViewed => "Most viewed",
            ScriptSort::Newest => "Newest",
        }
    }
    pub fn all() -> [ScriptSort; 3] {
        [
            ScriptSort::Relevance,
            ScriptSort::MostViewed,
            ScriptSort::Newest,
        ]
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ScriptTypeFilter {
    All,
    Free,
    Key,
    Paid,
}

impl ScriptTypeFilter {
    pub fn label(self) -> &'static str {
        match self {
            ScriptTypeFilter::All => "All types",
            ScriptTypeFilter::Free => "Free",
            ScriptTypeFilter::Key => "Key",
            ScriptTypeFilter::Paid => "Paid",
        }
    }
    pub fn all() -> [ScriptTypeFilter; 4] {
        [
            ScriptTypeFilter::All,
            ScriptTypeFilter::Free,
            ScriptTypeFilter::Key,
            ScriptTypeFilter::Paid,
        ]
    }
}

#[derive(Clone, Debug, Default)]
pub struct ScriptResult {
    pub source: String,
    pub source_key: String,
    pub title: String,
    pub slug: String,
    pub page_url: String,
    pub raw_url: String,
    pub inline_script: String,
    pub thumbnail_url: String,
    pub game: String,
    pub author: String,
    pub description: String,
    pub script_type: String,
    pub status_label: String,
    pub views: i64,
    pub likes: i64,
    pub is_patched: bool,
    pub is_broken: bool,
    pub is_universal: bool,
    pub is_exact_match: bool,
    pub match_score: i32,
    pub created_at_ms: Option<i64>,
}

impl ScriptResult {
    pub fn source_short(&self) -> &'static str {
        if self.source_key == "robloxscripts" { "RS" } else { "SB" }
    }
    pub fn badge_text(&self) -> &'static str {
        if self.source_key == "robloxscripts" {
            "RobloxScripts"
        } else {
            "ScriptBlox"
        }
    }
    pub fn source_fg(&self) -> &'static str {
        if self.source_key == "robloxscripts" { "#93A2FF" } else { "#7CC4FF" }
    }
    pub fn source_bg(&self) -> &'static str {
        if self.source_key == "robloxscripts" { "#93A2FF1E" } else { "#7CC4FF1E" }
    }
    pub fn type_fg(&self) -> &'static str {
        match self.script_type.as_str() {
            "Paid" => "#F09AB6",
            "Key" => "#E8BD6B",
            _ => "#5FD3A5",
        }
    }
    pub fn type_bg(&self) -> &'static str {
        match self.script_type.as_str() {
            "Paid" => "#F09AB61E",
            "Key" => "#E8BD6B1E",
            _ => "#5FD3A51C",
        }
    }
    pub fn status_fg(&self) -> &'static str {
        let status = self.status_label.to_lowercase();
        if status.contains("broken") || status.contains("detected") {
            "#F07A93"
        } else if status.contains("patch") {
            "#E8BD6B"
        } else if status.contains("work") || status.contains("active") || status.contains("verified") {
            "#5FD3A5"
        } else {
            "#B9C2D2"
        }
    }
    pub fn status_bg(&self) -> &'static str {
        let status = self.status_label.to_lowercase();
        if status.contains("broken") || status.contains("detected") {
            "#F07A931E"
        } else if status.contains("patch") {
            "#E8BD6B1E"
        } else if status.contains("work") || status.contains("active") || status.contains("verified") {
            "#5FD3A518"
        } else {
            "#B9C2D218"
        }
    }
    pub fn views_label(&self) -> String {
        format!("{} views", format_count(self.views))
    }
    pub fn game_label(&self) -> String {
        if self.game.trim().is_empty() {
            "Any game".into()
        } else {
            self.game.clone()
        }
    }
    pub fn meta_line(&self) -> String {
        let mut parts = vec![self.game_label(), self.views_label()];
        if !self.author.trim().is_empty() {
            parts.push(format!("by {}", self.author.trim()));
        }
        parts.join(" · ")
    }
}

#[derive(Clone, Debug, Default)]
pub struct ScriptSearchResponse {
    pub query: String,
    pub results: Vec<ScriptResult>,
    pub scriptblox_count: usize,
    pub robloxscripts_count: usize,
    pub scriptblox_error: Option<String>,
    pub robloxscripts_error: Option<String>,
    pub requested_scriptblox: bool,
    pub requested_robloxscripts: bool,
}

impl ScriptSearchResponse {
    pub fn has_any_error(&self) -> bool {
        self.scriptblox_error.as_ref().map(|e| !e.trim().is_empty()).unwrap_or(false)
            || self.robloxscripts_error.as_ref().map(|e| !e.trim().is_empty()).unwrap_or(false)
    }
    pub fn all_requested_failed(&self) -> bool {
        if !self.has_any_error() {
            return false;
        }
        let sb_failed = self.requested_scriptblox
            && self.scriptblox_error.as_ref().map(|e| !e.trim().is_empty()).unwrap_or(false);
        let rs_failed = self.requested_robloxscripts
            && self.robloxscripts_error.as_ref().map(|e| !e.trim().is_empty()).unwrap_or(false);
        let sb_ok = self.requested_scriptblox
            && !self.scriptblox_error.as_ref().map(|e| !e.trim().is_empty()).unwrap_or(false);
        let rs_ok = self.requested_robloxscripts
            && !self.robloxscripts_error.as_ref().map(|e| !e.trim().is_empty()).unwrap_or(false);
        (sb_failed || rs_failed) && !sb_ok && !rs_ok
    }
    pub fn error_summary(&self) -> String {
        let mut parts: Vec<String> = Vec::new();
        if let Some(e) = &self.scriptblox_error {
            if !e.trim().is_empty() {
                parts.push(format!("ScriptBlox: {}", e));
            }
        }
        if let Some(e) = &self.robloxscripts_error {
            if !e.trim().is_empty() {
                parts.push(format!("RobloxScripts: {}", e));
            }
        }
        let joined = parts.join("  ·  ");
        if !self.all_requested_failed() && !self.results.is_empty() {
            return format!("{} Showing results from the other source.", joined);
        }
        joined
    }
}

fn http_agent() -> ureq::Agent {
    ureq::AgentBuilder::new()
        .timeout_connect(Duration::from_secs(10))
        .timeout(Duration::from_secs(20))
        .user_agent("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36")
        .build()
}

pub fn http_status_message(source: &str, code: u16) -> String {
    match code {
        429 => format!("Rate limited by {}. Wait a moment and try again.", source),
        404 => format!("{} has no data for this search.", source),
        500 | 502 | 503 | 504 => format!("{} is temporarily unavailable (HTTP {}).", source, code),
        _ => format!("{} returned HTTP {}.", source, code),
    }
}

fn failure_message(source: &str, err: &ureq::Error) -> String {
    match err {
        ureq::Error::Status(code, _) => http_status_message(source, *code),
        ureq::Error::Transport(t) => {
            let msg = t.to_string();
            if msg.to_lowercase().contains("timed out") || msg.to_lowercase().contains("timeout") {
                format!("Request to {} timed out. Try again.", source)
            } else {
                format!("Could not reach {}. Check your connection and try again.", source)
            }
        }
    }
}

struct SourceFetch {
    items: Vec<ScriptResult>,
    error: Option<String>,
}

fn fetch_scriptblox(
    query: &str,
    sort: ScriptSort,
    type_filter: ScriptTypeFilter,
    limit: usize,
) -> SourceFetch {
    let mut url = format!(
        "https://scriptblox.com/api/script/search?q={}&page=1&max={}",
        url_encode(query),
        limit.clamp(1, 50)
    );
    match sort {
        ScriptSort::MostViewed => url.push_str("&sortBy=views"),
        ScriptSort::Newest => url.push_str("&sortBy=createdAt"),
        ScriptSort::Relevance => {}
    }
    match type_filter {
        ScriptTypeFilter::Paid => url.push_str("&mode=paid"),
        ScriptTypeFilter::Free => url.push_str("&mode=free"),
        _ => {}
    }
    let agent = http_agent();
    match agent.get(&url).call() {
        Ok(resp) => match resp.into_string() {
            Ok(body) => match parse_scriptblox(&body) {
                Ok(items) => SourceFetch { items, error: None },
                Err(_) => SourceFetch {
                    items: Vec::new(),
                    error: Some("ScriptBlox returned an unexpected response.".into()),
                },
            },
            Err(e) => SourceFetch {
                items: Vec::new(),
                error: Some(format!("Search on ScriptBlox failed: {}", e)),
            },
        },
        Err(e) => SourceFetch {
            items: Vec::new(),
            error: Some(failure_message("ScriptBlox", &e)),
        },
    }
}

fn fetch_robloxscripts(query: &str, sort: ScriptSort, limit: usize) -> SourceFetch {
    let mut url = format!(
        "https://robloxscripts.com/api/v1/scripts?q={}&limit={}&page=1",
        url_encode(query),
        limit.clamp(1, 50)
    );
    match sort {
        ScriptSort::MostViewed => url.push_str("&sort=most-viewed"),
        ScriptSort::Newest => url.push_str("&sort=newest"),
        ScriptSort::Relevance => {}
    }
    let agent = http_agent();
    match agent.get(&url).call() {
        Ok(resp) => match resp.into_string() {
            Ok(body) => match parse_robloxscripts(&body) {
                Ok(items) => SourceFetch { items, error: None },
                Err(_) => SourceFetch {
                    items: Vec::new(),
                    error: Some("RobloxScripts returned an unexpected response.".into()),
                },
            },
            Err(e) => SourceFetch {
                items: Vec::new(),
                error: Some(format!("Search on RobloxScripts failed: {}", e)),
            },
        },
        Err(e) => SourceFetch {
            items: Vec::new(),
            error: Some(failure_message("RobloxScripts", &e)),
        },
    }
}

pub fn search(
    query: &str,
    source: ScriptSourceFilter,
    sort: ScriptSort,
    type_filter: ScriptTypeFilter,
    limit: usize,
) -> ScriptSearchResponse {
    let q = query.trim().to_string();
    let mut response = ScriptSearchResponse {
        query: q.clone(),
        requested_scriptblox: matches!(source, ScriptSourceFilter::All | ScriptSourceFilter::ScriptBlox),
        requested_robloxscripts: matches!(source, ScriptSourceFilter::All | ScriptSourceFilter::RobloxScripts),
        ..Default::default()
    };
    if q.is_empty() {
        return response;
    }
    let q2 = q.clone();
    let (sb, rs) = std::thread::scope(|scope| {
        let sb_handle = if response.requested_scriptblox {
            Some(scope.spawn(move || fetch_scriptblox(&q2, sort, type_filter, limit)))
        } else {
            None
        };
        let q3 = q.clone();
        let rs_handle = if response.requested_robloxscripts {
            Some(scope.spawn(move || fetch_robloxscripts(&q3, sort, limit)))
        } else {
            None
        };
        let sb = sb_handle
            .map(|h| h.join().unwrap_or(SourceFetch { items: Vec::new(), error: Some("ScriptBlox search thread failed.".into()) }))
            .unwrap_or(SourceFetch { items: Vec::new(), error: None });
        let rs = rs_handle
            .map(|h| h.join().unwrap_or(SourceFetch { items: Vec::new(), error: Some("RobloxScripts search thread failed.".into()) }))
            .unwrap_or(SourceFetch { items: Vec::new(), error: None });
        (sb, rs)
    });
    response.scriptblox_count = sb.items.len();
    response.robloxscripts_count = rs.items.len();
    response.scriptblox_error = sb.error;
    response.robloxscripts_error = rs.error;
    let mut all = sb.items;
    all.extend(rs.items);
    response.results = rank_and_filter(&q, all, sort, type_filter);
    response
}

fn str_prop(obj: &Value, name: &str) -> String {
    match obj.get(name) {
        Some(Value::String(s)) => s.clone(),
        Some(Value::Number(n)) => n.to_string(),
        _ => String::new(),
    }
}

fn bool_prop(obj: &Value, name: &str) -> bool {
    matches!(obj.get(name), Some(Value::Bool(true)))
}

fn long_prop(obj: &Value, name: &str) -> i64 {
    match obj.get(name) {
        Some(Value::Number(n)) => n.as_i64().unwrap_or(0),
        Some(Value::String(s)) => s.trim().parse::<i64>().unwrap_or(0),
        _ => 0,
    }
}

fn double_prop(obj: &Value, name: &str) -> f64 {
    match obj.get(name) {
        Some(Value::Number(n)) => n.as_f64().unwrap_or(0.0),
        Some(Value::String(s)) => s.trim().parse::<f64>().unwrap_or(0.0),
        _ => 0.0,
    }
}

fn parse_date(raw: &str) -> Option<i64> {
    let t = raw.trim();
    if t.is_empty() {
        return None;
    }
    if let Some(dt) = parse_iso(t) {
        return Some(dt.timestamp_millis());
    }
    for fmt in ["%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"] {
        if let Ok(dt) = chrono::NaiveDateTime::parse_from_str(t, fmt) {
            return Some(dt.and_utc().timestamp_millis());
        }
        if let Ok(d) = chrono::NaiveDate::parse_from_str(t, fmt) {
            return Some(d.and_hms_opt(0, 0, 0).unwrap().and_utc().timestamp_millis());
        }
    }
    None
}

fn resolve_image_url(base: &str, image: &str) -> String {
    let img = image.trim();
    if img.is_empty() {
        return String::new();
    }
    let lower = img.to_lowercase();
    if lower.starts_with("https://") || lower.starts_with("http://") {
        return img.to_string();
    }
    if img.starts_with("//") {
        return format!("https:{}", img);
    }
    if img.starts_with('/') {
        return format!("{}{}", base, img);
    }
    String::new()
}

fn collapse(text: &str) -> String {
    if text.trim().is_empty() {
        return String::new();
    }
    text.split_whitespace().collect::<Vec<_>>().join(" ")
}

pub fn parse_scriptblox(json: &str) -> Result<Vec<ScriptResult>, serde_json::Error> {
    let root: Value = serde_json::from_str(json)?;
    let mut items = Vec::new();
    let Some(scripts) = root.get("result").and_then(|r| r.get("scripts")).and_then(|s| s.as_array()) else {
        return Ok(items);
    };
    for el in scripts {
        if !el.is_object() {
            continue;
        }
        let slug = str_prop(el, "slug");
        let mut title = str_prop(el, "title");
        if title.is_empty() {
            title = if !slug.is_empty() { slug.clone() } else { "Untitled script".into() };
        }
        let script_type_raw = str_prop(el, "scriptType").to_lowercase();
        let key = bool_prop(el, "key");
        let keyless = bool_prop(el, "keyless");
        let type_label = if script_type_raw == "paid" {
            "Paid"
        } else if key && !keyless {
            "Key"
        } else if key {
            "Key"
        } else {
            "Free"
        };
        let patched = bool_prop(el, "isPatched");
        let game = el
            .get("game")
            .filter(|g| g.is_object())
            .map(|g| str_prop(g, "name"))
            .unwrap_or_default();
        let mut credits: Vec<String> = Vec::new();
        if let Some(arr) = el.get("credits").and_then(|c| c.as_array()) {
            for c in arr {
                if let Some(s) = c.as_str() {
                    if !s.trim().is_empty() {
                        credits.push(s.trim().to_string());
                    }
                }
            }
        }
        let author = credits.iter().take(2).cloned().collect::<Vec<_>>().join(", ");
        let image = str_prop(el, "image");
        let created_raw = str_prop(el, "createdAt");
        items.push(ScriptResult {
            source: "ScriptBlox".into(),
            source_key: "scriptblox".into(),
            title: title.trim().to_string(),
            slug: slug.clone(),
            page_url: if slug.is_empty() {
                String::new()
            } else {
                format!("https://scriptblox.com/script/{}", url_encode(&slug))
            },
            raw_url: if slug.is_empty() {
                String::new()
            } else {
                format!("https://scriptblox.com/raw/{}", url_encode(&slug))
            },
            inline_script: str_prop(el, "script"),
            thumbnail_url: resolve_image_url("https://scriptblox.com", &image),
            game: game.trim().to_string(),
            author,
            description: String::new(),
            script_type: type_label.into(),
            status_label: if patched { "Patched" } else { "Working" }.into(),
            views: long_prop(el, "views"),
            likes: long_prop(el, "likeCount"),
            is_patched: patched,
            is_broken: false,
            is_universal: bool_prop(el, "isUniversal"),
            is_exact_match: false,
            match_score: 0,
            created_at_ms: parse_date(&created_raw),
        });
    }
    Ok(items)
}

pub fn parse_robloxscripts(json: &str) -> Result<Vec<ScriptResult>, serde_json::Error> {
    let root: Value = serde_json::from_str(json)?;
    let mut items = Vec::new();
    let Some(data) = root.get("data").and_then(|d| d.as_array()) else {
        return Ok(items);
    };
    for el in data {
        if !el.is_object() {
            continue;
        }
        let slug = str_prop(el, "slug");
        let mut title = str_prop(el, "title");
        if title.is_empty() {
            title = if !slug.is_empty() { slug.clone() } else { "Untitled script".into() };
        }
        let access = str_prop(el, "accessType").to_lowercase();
        let key = bool_prop(el, "key");
        let price = double_prop(el, "price");
        let type_label = if access == "paid" || price > 0.0 {
            "Paid"
        } else if key || access == "key" {
            "Key"
        } else {
            "Free"
        };
        let mut broken = bool_prop(el, "broken");
        let mut patched = bool_prop(el, "patched") || bool_prop(el, "semiPatched");
        let detected = bool_prop(el, "reportedDetected");
        let status_raw = str_prop(el, "status").to_lowercase();
        if broken || status_raw == "broken" {
            broken = true;
        } else if patched || status_raw == "patched" || status_raw == "semi-patched" {
            patched = true;
        }
        let status_label = if broken {
            "Broken".to_string()
        } else if patched {
            "Patched".to_string()
        } else if detected {
            "Reported".to_string()
        } else if status_raw.is_empty() {
            "Working".to_string()
        } else {
            let mut chars = status_raw.chars();
            match chars.next() {
                Some(first) => format!("{}{}", first.to_uppercase(), chars.as_str()),
                None => String::new(),
            }
        };
        let mut game = el
            .get("game")
            .filter(|g| g.is_object())
            .map(|g| str_prop(g, "name"))
            .unwrap_or_default();
        if game.is_empty() {
            if let Some(arr) = el.get("games").and_then(|g| g.as_array()) {
                let mut names: Vec<String> = Vec::new();
                for g in arr {
                    if let Some(s) = g.as_str() {
                        if !s.trim().is_empty() {
                            names.push(s.trim().to_string());
                        }
                    }
                }
                if !names.is_empty() {
                    game = if names.len() == 1 {
                        names[0].clone()
                    } else {
                        format!("{} +{}", names[0], names.len() - 1)
                    };
                }
            }
        }
        if game.is_empty() && bool_prop(el, "isUniversal") {
            game = "Universal".into();
        }
        let author = el
            .get("author")
            .filter(|a| a.is_object())
            .map(|a| str_prop(a, "username"))
            .unwrap_or_default();
        let mut raw_url = str_prop(el, "rawScriptUrl");
        if raw_url.is_empty() && !slug.is_empty() {
            raw_url = format!("https://robloxscripts.com/raw/{}", url_encode(&slug));
        }
        let mut page_url = str_prop(el, "scriptPageUrl");
        if page_url.is_empty() && !slug.is_empty() {
            page_url = format!("https://robloxscripts.com/script/{}", url_encode(&slug));
        }
        let image = str_prop(el, "image");
        let description = collapse(&str_prop(el, "description"));
        let created_raw = str_prop(el, "createdAt");
        items.push(ScriptResult {
            source: "RobloxScripts".into(),
            source_key: "robloxscripts".into(),
            title: title.trim().to_string(),
            slug,
            page_url,
            raw_url,
            inline_script: str_prop(el, "script"),
            thumbnail_url: resolve_image_url("https://robloxscripts.com", &image),
            game: game.trim().to_string(),
            author: author.trim().to_string(),
            description,
            script_type: type_label.into(),
            status_label,
            views: long_prop(el, "views"),
            likes: long_prop(el, "likes"),
            is_patched: patched,
            is_broken: broken,
            is_universal: bool_prop(el, "isUniversal"),
            is_exact_match: false,
            match_score: 0,
            created_at_ms: parse_date(&created_raw),
        });
    }
    Ok(items)
}

fn normalize_for_match(text: &str) -> String {
    if text.trim().is_empty() {
        return String::new();
    }
    text.trim().to_lowercase().split_whitespace().collect::<Vec<_>>().join(" ")
}

pub fn rank_and_filter(
    query: &str,
    items: Vec<ScriptResult>,
    sort: ScriptSort,
    type_filter: ScriptTypeFilter,
) -> Vec<ScriptResult> {
    let norm_query = normalize_for_match(query);
    let mut filtered: Vec<ScriptResult> = Vec::new();
    let mut seen: std::collections::HashSet<String> = std::collections::HashSet::new();
    for mut item in items {
        match type_filter {
            ScriptTypeFilter::Free if item.script_type != "Free" => continue,
            ScriptTypeFilter::Key if item.script_type != "Key" => continue,
            ScriptTypeFilter::Paid if item.script_type != "Paid" => continue,
            _ => {}
        }
        let key_slug = if item.slug.is_empty() { &item.title } else { &item.slug };
        let key = format!("{}|{}", item.source_key, key_slug).to_lowercase();
        if !seen.insert(key) {
            continue;
        }
        let norm_title = normalize_for_match(&item.title);
        let mut score = 0;
        if !norm_query.is_empty() && !norm_title.is_empty() {
            if norm_title == norm_query {
                score = 3;
            } else if norm_title.starts_with(&norm_query) {
                score = 2;
            } else if norm_title.contains(&norm_query) {
                score = 1;
            }
        }
        item.match_score = score;
        item.is_exact_match = score == 3;
        filtered.push(item);
    }
    filtered.sort_by(|a, b| {
        let score_cmp = b.match_score.cmp(&a.match_score);
        if score_cmp != std::cmp::Ordering::Equal {
            return score_cmp;
        }
        match sort {
            ScriptSort::Newest => {
                let ta = a.created_at_ms.unwrap_or(i64::MIN);
                let tb = b.created_at_ms.unwrap_or(i64::MIN);
                tb.cmp(&ta).then_with(|| b.views.cmp(&a.views))
            }
            ScriptSort::MostViewed | ScriptSort::Relevance => b
                .views
                .cmp(&a.views)
                .then_with(|| a.title.to_lowercase().cmp(&b.title.to_lowercase())),
        }
    });
    filtered
}

fn fallback_inline(item: &ScriptResult) -> String {
    if item.inline_script.trim().is_empty() {
        return String::new();
    }
    let normalized = item.inline_script.replace("\r\n", "\n").replace('\r', "\n");
    format!("{}\n", normalized.trim_end())
}

pub fn get_raw_script(item: &ScriptResult) -> Result<String, String> {
    if item.raw_url.trim().is_empty() {
        return Ok(fallback_inline(item));
    }
    let agent = http_agent();
    match agent.get(item.raw_url.trim()).call() {
        Ok(resp) => {
            let body = resp
                .into_string()
                .map_err(|e| format!("Search on {} failed: {}", item.source, e))?;
            let body = body.replace("\r\n", "\n").replace('\r', "\n");
            let body = body.trim_end().to_string();
            let start = body.trim_start();
            let start_lower = start.to_lowercase();
            if start_lower.starts_with("<!doctype") || start_lower.starts_with("<html") || start.starts_with("{\"") {
                let fallback = fallback_inline(item);
                if !fallback.is_empty() {
                    return Ok(fallback);
                }
                return Err("The source returned a web page instead of script code.".into());
            }
            if start.is_empty() {
                let fallback = fallback_inline(item);
                if !fallback.is_empty() {
                    return Ok(fallback);
                }
                return Err("The source returned an empty script.".into());
            }
            Ok(format!("{}\n", body))
        }
        Err(e) => {
            let fallback = fallback_inline(item);
            if !fallback.is_empty() {
                return Ok(fallback);
            }
            Err(failure_message(&item.source, &e))
        }
    }
}
