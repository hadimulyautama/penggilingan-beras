//! Oracle: laporan_navigasi.py pilihan/masuk pada exact 9bb80663.
//! G1 adalah hasil milling OR drying kanonis, bukan role atau kode gudang.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Kapabilitas {
    pub portal: bool,
    pub admin: bool,
    pub g1: bool,
    pub g2: bool,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Keputusan {
    Alihkan(String),
    Tolak { status: u16, detail: &'static str },
}

pub type Pasangan = Vec<(String, String)>;

const PROSES: &[(&str, &str, bool)] = &[
    ("sosoh", "/riwayat-sosoh", false),
    ("giling", "/riwayat-giling", true),
    ("pengeringan", "/riwayat-pengeringan", true),
];
const QC: &[(&str, &str, bool)] = &[
    ("gabah-basah", "/riwayat-qc/gabah-basah", true),
    ("gabah-kering", "/riwayat-qc/gabah-kering", true),
    ("pk-hasil-giling", "/riwayat-qc/pk-hasil-giling", true),
    ("pk-luar", "/riwayat-qc/pk-luar", false),
    ("beras-hasil-sosoh", "/riwayat-qc/beras-hasil-sosoh", false),
];

fn pilihan(akses: Kapabilitas, tab: &str) -> Option<Vec<(&'static str, &'static str)>> {
    match tab {
        "laporan" => Some(vec![("laporan", "/laporan")]),
        "audit" => Some(if akses.portal || akses.admin { vec![("audit", "/audit")] } else { vec![] }),
        "proses" | "qc" => {
            let rows = if tab == "proses" { PROSES } else { QC };
            let mut out: Vec<_> = rows.iter()
                .filter(|(_, _, g1)| akses.portal || if *g1 { akses.g1 } else { akses.g2 })
                .map(|(jenis, url, _)| (*jenis, *url)).collect();
            if tab == "proses" && akses.portal { out.push(("transfer", "/riwayat-transfer")); }
            Some(out)
        }
        _ => None,
    }
}

fn terakhir<'a>(pairs: &'a [(String, String)], key: &str) -> Option<&'a str> {
    pairs.iter().rev().find(|(k, _)| k == key).map(|(_, v)| v.as_str())
}

// Python urllib.parse.urlencode memakai quote_plus: "~" tetap, "*" di-escape.
// Jangan ganti dengan map/serializer form yang menghapus duplikat atau beda safe set.
fn quote_plus(value: &str) -> String {
    const HEX: &[u8] = b"0123456789ABCDEF";
    let mut out = String::new();
    for b in value.as_bytes() {
        match *b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => out.push(*b as char),
            b' ' => out.push('+'),
            n => { out.push('%'); out.push(HEX[(n >> 4) as usize] as char); out.push(HEX[(n & 15) as usize] as char); }
        }
    }
    out
}

fn dengan_parameter(path: &str, pairs: &[(String, String)]) -> String {
    let encoded: Vec<_> = pairs.iter().filter(|(k, _)| k != "tab" && k != "jenis")
        .map(|(k, v)| format!("{}={}", quote_plus(k), quote_plus(v))).collect();
    if encoded.is_empty() { path.into() } else { format!("{path}?{}", encoded.join("&")) }
}

pub fn masuk(akses: Kapabilitas, pairs: &[(String, String)]) -> Keputusan {
    let tab = terakhir(pairs, "tab");
    let jenis = terakhir(pairs, "jenis").unwrap_or("");
    // Pengecualian legacy terjadi sebelum pemeriksaan opsi, setelah autentikasi.
    if tab == Some("proses") && jenis == "transfer" && !akses.portal {
        return Keputusan::Alihkan("/transfer-bertahap?tab=riwayat".into());
    }
    if tab == Some("proses") && jenis == "retur-supplier" {
        return Keputusan::Alihkan(dengan_parameter("/riwayat-retur-supplier", pairs));
    }
    let tab = tab.unwrap_or_else(|| ["proses", "qc", "laporan", "audit"].into_iter()
        .find(|t| !pilihan(akses, t).expect("tab tetap").is_empty()).expect("laporan tersedia"));
    let Some(rows) = pilihan(akses, tab) else {
        return Keputusan::Tolak { status: 404, detail: "Bagian tidak ditemukan." };
    };
    if rows.is_empty() {
        return Keputusan::Tolak { status: 403, detail: "Bagian ini tidak tersedia untuk peran Anda." };
    }
    let selected = rows.iter().find(|(key, _)| *key == jenis).map(|(_, href)| *href);
    if !jenis.is_empty() && selected.is_none() {
        return Keputusan::Tolak { status: 403, detail: "Jenis riwayat ini tidak tersedia untuk peran Anda." };
    }
    Keputusan::Alihkan(dengan_parameter(selected.unwrap_or(rows[0].1), pairs))
}

pub fn bagian(path: &str) -> Option<&'static str> {
    if path == "/laporan" { return Some("laporan"); }
    if path == "/audit" { return Some("audit"); }
    if path.starts_with("/riwayat-qc/") { return Some("qc"); }
    if PROSES.iter().any(|(_, p, _)| path == *p || path.starts_with(&format!("{p}/")))
        || path == "/riwayat-transfer" || path.starts_with("/riwayat-transfer/") {
        return Some("proses");
    }
    None
}
