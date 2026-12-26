use app::business::services::riwayat_navigasi::{self as services, Kapabilitas, Keputusan};
use app::business::use_cases::riwayat_navigasi::RepositoryIzin;
use app::persistence::{
    dao::riwayat_navigasi::SumberIzinTerpercaya, repositories::riwayat_navigasi::IzinRiwayat,
};
use app::presentation::controllers::riwayat_navigasi as controllers;
use std::cell::Cell;

#[test]
fn hasil_source_legacy_168_kasus_tetap() {
    let fixture: serde_json::Value = serde_json::from_str(include_str!("../fixtures/riwayat-navigasi-legacy-9bb.json")).unwrap();
    let cases = fixture["cases"].as_array().unwrap();
    assert_eq!(cases.len(), 168);
    for c in cases {
        let a = &c["access"];
        let access = Kapabilitas {
            portal: a["portal"].as_bool().unwrap(),
            admin: a["admin"].as_bool().unwrap(),
            g1: a["milling"].as_bool().unwrap() || a["drying"].as_bool().unwrap(),
            g2: a["polishing"].as_bool().unwrap(),
        };
        let pairs: Vec<_> = c["pairs"].as_array().unwrap().iter().map(|p| (
            p[0].as_str().unwrap().to_owned(), p[1].as_str().unwrap().to_owned()
        )).collect();
        let actual = services::masuk(access, &pairs);
        let expected = &c["expected"];
        match actual {
            Keputusan::Alihkan(url) => {
                assert_eq!(expected["status"], 303, "{}", c["name"]);
                assert_eq!(expected["location"], url, "{}", c["name"]);
            }
            Keputusan::Tolak { status, detail } => {
                assert_eq!(expected["status"], status, "{}", c["name"]);
                assert_eq!(expected["detail"], detail, "{}", c["name"]);
            }
        }
    }
}

struct Sumber { akses: Result<Option<Kapabilitas>, ()>, calls: Cell<usize> }
impl SumberIzinTerpercaya for &Sumber {
    fn snapshot(&self) -> Result<Option<Kapabilitas>, ()> {
        self.calls.set(self.calls.get() + 1);
        self.akses
    }
}

#[test]
fn controller_use_case_repository_dao_tidak_menaikkan_izin() {
    for (access, status) in [(Ok(None), 403), (Err(()), 503)] {
        let source = Sumber { akses: access, calls: Cell::new(0) };
        let repo = IzinRiwayat::dari_sumber_terpercaya(&source);
        let forged = vec![("role".into(), "superadmin".into()), ("portal".into(), "true".into()), ("g1".into(), "1".into())];
        assert!(matches!(controllers::masuk(&repo, &forged), Keputusan::Tolak { status:s, .. } if s == status));
        assert_eq!(source.calls.get(), 1);
    }
    let source = Sumber { akses: Ok(Some(Kapabilitas { portal:false, admin:false, g1:false, g2:false })), calls: Cell::new(0) };
    let repo = IzinRiwayat::dari_sumber_terpercaya(&source);
    assert_eq!(controllers::masuk(&repo, &[]), Keputusan::Alihkan("/laporan".into()));
    assert_eq!(source.calls.get(), 1);
    assert!(repo.baca().unwrap().is_some());
}

#[test]
fn klasifikasi_path_mengikuti_batas_segment() {
    for (path, want) in [
        ("/laporan",Some("laporan")), ("/laporan/1",None), ("/audit",Some("audit")),
        ("/audit/1",None), ("/riwayat-qc/asing",Some("qc")), ("/riwayat-qc",None),
        ("/riwayat-giling/4",Some("proses")), ("/riwayat-gilingx",None),
        ("/riwayat-transfer",Some("proses")), ("/riwayat-transfer/3",Some("proses")),
        ("/stok",None),
    ] { assert_eq!(services::bagian(path), want, "{path}"); }
}
