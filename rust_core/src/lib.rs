use std::collections::HashSet;
use std::ffi::{CStr, CString};
use std::fs;
use std::os::raw::c_char;
use std::sync::{OnceLock, RwLock};

#[derive(Default)]
struct Dictionary {
    // Pre-sorted views so queries never need to re-sort 150k+ words.
    az: Vec<String>,
    short: Vec<String>,
    long: Vec<String>,
    hard: Vec<String>,
    set: HashSet<String>,
    // Preserves any non-[a-z]+ entries from kamus.json when saving new words.
    raw_extra: Vec<String>,
}

static DICT: OnceLock<RwLock<Dictionary>> = OnceLock::new();

fn dict_lock() -> &'static RwLock<Dictionary> {
    DICT.get_or_init(|| RwLock::new(Dictionary::default()))
}

fn is_ascii_lower_word(s: &str) -> bool {
    !s.is_empty() && s.bytes().all(|b| b.is_ascii_lowercase())
}

/// Bobot huruf akhir untuk urutan "Tersulit". Bisa diubah lewat `sk_set_weights`.
static WEIGHTS: OnceLock<RwLock<WeightTable>> = OnceLock::new();

#[derive(Clone, Copy)]
struct WeightTable([u16; 26]);

impl Default for WeightTable {
    fn default() -> Self {
        let mut table = [0u16; 26];
        for (letter, weight) in [
            (b'x', 100),
            (b'q', 95),
            (b'z', 90),
            (b'v', 80),
            (b'f', 75),
            (b'w', 70),
            (b'y', 65),
            (b'k', 55),
            (b'j', 50),
        ] {
            table[(letter - b'a') as usize] = weight;
        }
        WeightTable(table)
    }
}

impl WeightTable {
    fn of(&self, word: &str) -> u16 {
        match word.as_bytes().last() {
            Some(b @ b'a'..=b'z') => self.0[(*b - b'a') as usize],
            _ => 0,
        }
    }
}

fn weight_table() -> &'static RwLock<WeightTable> {
    WEIGHTS.get_or_init(|| RwLock::new(WeightTable::default()))
}

fn current_weights() -> WeightTable {
    weight_table()
        .read()
        .map(|g| *g)
        .unwrap_or_default()
}

/// Urutan "Tersulit": bobot huruf akhir, lalu kata lebih panjang, lalu alfabetis.
fn hard_sort_by(az_words: &[String], table: &WeightTable) -> Vec<String> {
    let mut hard = az_words.to_vec();
    hard.sort_unstable_by(|a, b| {
        let ka = (table.of(a), a.len(), a.as_str());
        let kb = (table.of(b), b.len(), b.as_str());
        kb.cmp(&ka)
    });
    hard
}

fn build_dictionary(az_words: Vec<String>, raw_extra: Vec<String>) -> Dictionary {
    let mut set = HashSet::with_capacity(az_words.len());
    for w in &az_words {
        set.insert(w.clone());
    }

    let mut short = az_words.clone();
    short.sort_unstable_by(|a, b| a.len().cmp(&b.len()).then_with(|| a.cmp(b)));

    let mut long = az_words.clone();
    long.sort_unstable_by(|a, b| b.len().cmp(&a.len()).then_with(|| a.cmp(b)));

    let hard = hard_sort_by(&az_words, &current_weights());

    Dictionary {
        az: az_words,
        short,
        long,
        hard,
        set,
        raw_extra,
    }
}

/// Minimal, fast JSON string extractor for `kamus.json` (`{"kata": [...]}` or `[...]`).
fn parse_kamus_json(content: &str) -> (Vec<String>, Vec<String>) {
    let bytes = content.as_bytes();
    let mut i = 0;
    let n = bytes.len();

    // Find the first '[' which starts the word array.
    while i < n && bytes[i] != b'[' {
        i += 1;
    }
    if i >= n {
        return (Vec::new(), Vec::new());
    }
    i += 1;

    let mut valid_set: HashSet<String> = HashSet::with_capacity(160_000);
    let mut extra_set: HashSet<String> = HashSet::new();

    while i < n {
        match bytes[i] {
            b'"' => {
                i += 1;
                let start = i;
                let mut has_escape = false;
                while i < n {
                    if bytes[i] == b'\\' {
                        has_escape = true;
                        i += 2;
                        continue;
                    }
                    if bytes[i] == b'"' {
                        break;
                    }
                    i += 1;
                }
                if i <= n && !has_escape {
                    if let Ok(raw_slice) = std::str::from_utf8(&bytes[start..i]) {
                        let trimmed = raw_slice.trim();
                        if !trimmed.is_empty() {
                            let lower = trimmed.to_ascii_lowercase();
                            if is_ascii_lower_word(&lower) {
                                valid_set.insert(lower);
                            } else {
                                extra_set.insert(lower);
                            }
                        }
                    }
                }
                i += 1;
            }
            b']' => break,
            _ => i += 1,
        }
    }

    let mut az_words: Vec<String> = valid_set.into_iter().collect();
    az_words.sort_unstable();

    let mut raw_extra: Vec<String> = extra_set.into_iter().collect();
    raw_extra.sort_unstable();

    (az_words, raw_extra)
}

unsafe fn cstr_to_str<'a>(ptr: *const c_char) -> Option<&'a str> {
    if ptr.is_null() {
        return None;
    }
    CStr::from_ptr(ptr).to_str().ok()
}

fn write_kamus_json(path: &str, dict: &Dictionary) -> std::io::Result<()> {
    let mut all: Vec<&str> = Vec::with_capacity(dict.az.len() + dict.raw_extra.len());
    for w in &dict.az {
        all.push(w.as_str());
    }
    for w in &dict.raw_extra {
        all.push(w.as_str());
    }
    all.sort_unstable();
    all.dedup();

    let mut out = String::with_capacity(all.len() * 14 + 32);
    out.push_str("{\n  \"kata\": [\n");
    for (idx, w) in all.iter().enumerate() {
        out.push_str("    \"");
        out.push_str(w);
        out.push('"');
        if idx + 1 < all.len() {
            out.push(',');
        }
        out.push('\n');
    }
    out.push_str("  ]\n}");
    fs::write(path, out)
}

#[no_mangle]
pub unsafe extern "C" fn sk_load(path_ptr: *const c_char) -> i64 {
    let Some(path) = cstr_to_str(path_ptr) else {
        return -1;
    };
    let Ok(content) = fs::read_to_string(path) else {
        if let Ok(mut guard) = dict_lock().write() {
            *guard = Dictionary::default();
        }
        return 0;
    };

    let (az_words, raw_extra) = parse_kamus_json(&content);
    let count = az_words.len() as i64;
    let built = build_dictionary(az_words, raw_extra);
    if let Ok(mut guard) = dict_lock().write() {
        *guard = built;
    }
    count
}

#[no_mangle]
pub extern "C" fn sk_count() -> i64 {
    dict_lock()
        .read()
        .map(|g| g.az.len() as i64)
        .unwrap_or(0)
}

#[no_mangle]
pub unsafe extern "C" fn sk_contains(word_ptr: *const c_char) -> i32 {
    let Some(word) = cstr_to_str(word_ptr) else {
        return 0;
    };
    let lower = word.trim().to_ascii_lowercase();
    dict_lock()
        .read()
        .map(|g| i32::from(g.set.contains(&lower)))
        .unwrap_or(0)
}

/// mode: 0 = prefix, 1 = suffix, 2 = contains
/// sort: 0 = az, 1 = short, 2 = long, 3 = hard
/// Returns a newline-separated UTF-8 CString (must be freed with `sk_free_str`).
#[no_mangle]
pub unsafe extern "C" fn sk_search_page(
    query_ptr: *const c_char,
    mode: i32,
    sort: i32,
    offset: usize,
    limit: usize,
    out_total: *mut usize,
) -> *mut c_char {
    if !out_total.is_null() {
        *out_total = 0;
    }
    let Some(raw_q) = cstr_to_str(query_ptr) else {
        return std::ptr::null_mut();
    };
    let q = raw_q.trim().to_ascii_lowercase();
    // Query kosong diizinkan: dipakai dashboard untuk menjelajah seluruh kamus.
    if !q.bytes().all(|b| b.is_ascii_lowercase()) {
        return CString::new("").map(|c| c.into_raw()).unwrap_or(std::ptr::null_mut());
    }

    let Ok(guard) = dict_lock().read() else {
        return std::ptr::null_mut();
    };

    let list: &[String] = match sort {
        1 => &guard.short,
        2 => &guard.long,
        3 => &guard.hard,
        _ => &guard.az,
    };

    let mut total: usize = 0;
    let mut page_buf = String::with_capacity(limit.saturating_mul(16));
    let end = offset.saturating_add(limit);

    // Fast path: prefix + A-Z uses binary search in O(log N).
    if mode == 0 && sort == 0 {
        let start_idx = guard.az.partition_point(|w| w.as_str() < q.as_str());
        for w in &guard.az[start_idx..] {
            if !w.starts_with(&q) {
                break;
            }
            if total >= offset && total < end {
                if !page_buf.is_empty() {
                    page_buf.push('\n');
                }
                page_buf.push_str(w);
            }
            total += 1;
        }
    } else {
        for w in list {
            let matched = match mode {
                0 => w.starts_with(&q),
                1 => w.ends_with(&q),
                2 => w.contains(&q),
                _ => false,
            };
            if matched {
                if total >= offset && total < end {
                    if !page_buf.is_empty() {
                        page_buf.push('\n');
                    }
                    page_buf.push_str(w);
                }
                total += 1;
            }
        }
    }

    if !out_total.is_null() {
        *out_total = total;
    }

    CString::new(page_buf)
        .map(|c| c.into_raw())
        .unwrap_or(std::ptr::null_mut())
}

/// Return codes:
///  1 = added
///  0 = duplicate
/// -1 = invalid / empty / >1 word / non-[a-z]
/// -2 = io error
#[no_mangle]
pub unsafe extern "C" fn sk_add_word(path_ptr: *const c_char, word_ptr: *const c_char) -> i32 {
    let Some(path) = cstr_to_str(path_ptr) else {
        return -2;
    };
    let Some(raw) = cstr_to_str(word_ptr) else {
        return -1;
    };

    let trimmed = raw.trim().to_ascii_lowercase();
    if trimmed.is_empty() || trimmed.split_whitespace().count() > 1 || !is_ascii_lower_word(&trimmed) {
        return -1;
    }

    let weights = current_weights();
    let Ok(mut guard) = dict_lock().write() else {
        return -2;
    };

    if guard.set.contains(&trimmed) {
        return 0;
    }

    guard.set.insert(trimmed.clone());

    let pos_az = guard.az.binary_search(&trimmed).unwrap_or_else(|p| p);
    guard.az.insert(pos_az, trimmed.clone());

    let pos_short = guard
        .short
        .binary_search_by(|w| w.len().cmp(&trimmed.len()).then_with(|| w.cmp(&trimmed)))
        .unwrap_or_else(|p| p);
    guard.short.insert(pos_short, trimmed.clone());

    let pos_long = guard
        .long
        .binary_search_by(|w| trimmed.len().cmp(&w.len()).then_with(|| w.cmp(&trimmed)))
        .unwrap_or_else(|p| p);
    guard.long.insert(pos_long, trimmed.clone());

    let target_hard = (weights.of(&trimmed), trimmed.len(), trimmed.as_str());
    let pos_hard = guard
        .hard
        .binary_search_by(|w| {
            let kw = (weights.of(w), w.len(), w.as_str());
            target_hard.cmp(&kw)
        })
        .unwrap_or_else(|p| p);
    guard.hard.insert(pos_hard, trimmed);

    if write_kamus_json(path, &guard).is_err() {
        return -2;
    }
    1
}

/// Hapus satu kata dari index dan dari kamus di disk.
/// Return: 1 = terhapus, 0 = tidak ditemukan, -1 = input tidak valid, -2 = io error.
#[no_mangle]
pub unsafe extern "C" fn sk_remove_word(path_ptr: *const c_char, word_ptr: *const c_char) -> i32 {
    let Some(path) = cstr_to_str(path_ptr) else {
        return -2;
    };
    let Some(raw) = cstr_to_str(word_ptr) else {
        return -1;
    };

    let trimmed = raw.trim().to_ascii_lowercase();
    if !is_ascii_lower_word(&trimmed) {
        return -1;
    }

    let weights = current_weights();
    let Ok(mut guard) = dict_lock().write() else {
        return -2;
    };

    if !guard.set.remove(&trimmed) {
        return 0;
    }

    if let Ok(pos) = guard.az.binary_search(&trimmed) {
        guard.az.remove(pos);
    }
    if let Ok(pos) = guard
        .short
        .binary_search_by(|w| w.len().cmp(&trimmed.len()).then_with(|| w.cmp(&trimmed)))
    {
        guard.short.remove(pos);
    }
    if let Ok(pos) = guard
        .long
        .binary_search_by(|w| trimmed.len().cmp(&w.len()).then_with(|| w.cmp(&trimmed)))
    {
        guard.long.remove(pos);
    }
    let hard_key = (weights.of(&trimmed), trimmed.len(), trimmed.as_str());
    if let Ok(pos) = guard.hard.binary_search_by(|w| {
        hard_key.cmp(&(weights.of(w), w.len(), w.as_str()))
    }) {
        guard.hard.remove(pos);
    }

    if write_kamus_json(path, &guard).is_err() {
        return -2;
    }
    1
}

/// Ganti bobot huruf akhir untuk urutan "Tersulit".
/// Format spec: `x:100,q:95,z:90` — huruf yang tidak disebut direset ke 0.
/// Return: jumlah bobot yang diterapkan, atau -1 jika spec tidak valid.
#[no_mangle]
pub unsafe extern "C" fn sk_set_weights(spec_ptr: *const c_char) -> i32 {
    let Some(spec) = cstr_to_str(spec_ptr) else {
        return -1;
    };

    let mut table = [0u16; 26];
    let mut applied = 0i32;
    for part in spec.split(',') {
        let part = part.trim();
        if part.is_empty() {
            continue;
        }
        let (letter, value) = match part.split_once(':') {
            Some(pair) => pair,
            None => return -1,
        };
        let bytes = letter.trim().as_bytes();
        if bytes.len() != 1 || !bytes[0].is_ascii_lowercase() {
            return -1;
        }
        let weight: u16 = match value.trim().parse() {
            Ok(v) => v,
            Err(_) => return -1,
        };
        table[(bytes[0] - b'a') as usize] = weight;
        applied += 1;
    }

    // Urutan lock selalu weights -> dict supaya tidak deadlock.
    if let Ok(mut guard) = weight_table().write() {
        *guard = WeightTable(table);
    } else {
        return -1;
    }

    let weights = WeightTable(table);
    if let Ok(mut guard) = dict_lock().write() {
        guard.hard = hard_sort_by(&guard.az, &weights);
    }
    applied
}

/// Jumlah entri kamus yang bukan `[a-z]+` (mis. `abrit-abritan`) dan ikut disimpan ulang.
#[no_mangle]
pub extern "C" fn sk_extra_count() -> i64 {
    dict_lock()
        .read()
        .map(|g| g.raw_extra.len() as i64)
        .unwrap_or(0)
}

#[no_mangle]
pub unsafe extern "C" fn sk_free_str(ptr: *mut c_char) {
    if !ptr.is_null() {
        drop(CString::from_raw(ptr));
    }
}
