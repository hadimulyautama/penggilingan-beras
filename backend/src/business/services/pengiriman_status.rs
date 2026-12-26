use serde::Serialize;
use std::collections::HashSet;

#[derive(Clone)]
pub struct Baris {
    pub id: i32,
    pub kode: String,
    pub status: String,
    pub kiriman_id: Option<i32>,
}
pub struct Cuplikan {
    pub tersedia: bool,
    pub baris: Vec<Baris>,
}
#[derive(Serialize, Debug)]
pub struct Perintah {
    pub id: i32,
    pub kode: String,
    pub status: String,
    pub href: String,
}
#[derive(Serialize, Debug)]
pub struct Status {
    pub contract: u8,
    pub tiket_id: i32,
    pub kode: &'static str,
    pub alasan: Option<&'static str>,
    pub perintah: Vec<Perintah>,
}
pub fn ringkas(id: i32, data: Cuplikan) -> Status {
    let mut hasil = Status {
        contract: 1,
        tiket_id: id,
        kode: "tidak_pasti",
        alasan: None,
        perintah: vec![],
    };
    if !data.tersedia {
        hasil.alasan = Some("skema_belum_siap");
        return hasil;
    }
    if data.baris.len() > 1000 {
        hasil.alasan = Some("batas_baca");
        return hasil;
    }
    let aktif: Vec<_> = data
        .baris
        .into_iter()
        .filter(|r| r.status != "batal")
        .collect();
    if aktif.is_empty() {
        hasil.kode = "belum";
        return hasil;
    }
    // Sama dengan pembaca lama: setiap perintah legacy adalah satu perjalanan.
    let perjalanan: HashSet<_> = aktif
        .iter()
        .map(|r| r.kiriman_id.map(|k| (true, k)).unwrap_or((false, r.id)))
        .collect();
    if perjalanan.len() != 1 {
        hasil.alasan = Some("tautan_ambigu");
        return hasil;
    }
    if aktif
        .iter()
        .any(|r| !["perintah", "dimuat", "selesai"].contains(&r.status.as_str()))
    {
        hasil.alasan = Some("status_tidak_dikenal");
        return hasil;
    }
    hasil.kode = if aktif.iter().all(|r| r.status == "selesai") {
        "terverifikasi"
    } else {
        "menunggu"
    };
    hasil.perintah = aktif
        .into_iter()
        .map(|r| Perintah {
            id: r.id,
            kode: r.kode,
            status: r.status,
            href: format!("/barang-keluar/{}", r.id),
        })
        .collect();
    hasil
}
#[cfg(test)]
mod tests {
    use super::*;
    fn row(id: i32, status: &str, k: Option<i32>) -> Baris {
        Baris {
            id,
            kode: format!("UJI-{id}"),
            status: status.into(),
            kiriman_id: k,
        }
    }
    #[test]
    fn semantik_lama_dan_tautan() {
        for (rows, code) in [
            (vec![], "belum"),
            (vec![row(1, "batal", Some(3))], "belum"),
            (
                vec![row(1, "selesai", Some(3)), row(2, "dimuat", Some(3))],
                "menunggu",
            ),
            (
                vec![row(1, "selesai", Some(3)), row(2, "batal", Some(3))],
                "terverifikasi",
            ),
            (vec![row(1, "perintah", Some(3))], "menunggu"),
            (vec![row(1, "selesai", None)], "terverifikasi"),
            (
                vec![row(1, "selesai", None), row(2, "selesai", None)],
                "tidak_pasti",
            ),
        ] {
            let h = ringkas(
                7,
                Cuplikan {
                    tersedia: true,
                    baris: rows,
                },
            );
            assert_eq!(h.kode, code);
            for p in h.perintah {
                assert_eq!(p.href, format!("/barang-keluar/{}", p.id));
            }
        }
    }
    #[test]
    fn gagal_tertutup() {
        assert_eq!(
            ringkas(
                1,
                Cuplikan {
                    tersedia: false,
                    baris: vec![]
                }
            )
            .alasan,
            Some("skema_belum_siap")
        );
        assert_eq!(
            ringkas(
                1,
                Cuplikan {
                    tersedia: true,
                    baris: vec![row(1, "asing", None)]
                }
            )
            .alasan,
            Some("status_tidak_dikenal")
        );
        assert_eq!(
            ringkas(
                1,
                Cuplikan {
                    tersedia: true,
                    baris: (1..1002).map(|i| row(i, "selesai", Some(1))).collect()
                }
            )
            .alasan,
            Some("batas_baca")
        );
    }
}
