use crate::business::services::riwayat_navigasi::{Kapabilitas, Keputusan};

/// Port untuk snapshot izin aktor efektif yang sudah diautentikasi.
/// Implementasi tidak boleh mengambil role/izin/perusahaan dari query browser.
pub trait RepositoryIzin {
    fn baca(&self) -> Result<Option<Kapabilitas>, ()>;
}

pub fn masuk(repo: &impl RepositoryIzin, pairs: &[(String, String)]) -> Keputusan {
    match repo.baca() {
        Ok(Some(akses)) => crate::business::services::riwayat_navigasi::masuk(akses, pairs),
        Ok(None) => Keputusan::Tolak { status: 403, detail: "Aktor terautentikasi diperlukan." },
        Err(()) => Keputusan::Tolak { status: 503, detail: "Izin riwayat belum dapat dibaca." },
    }
}

/// Port pemeriksaan akun; infrastruktur PostgreSQL tetap di persistence.
pub trait RepositoryAkun {
    fn sah(&self, account:i64, actor:i64, version:i64)
        -> impl std::future::Future<Output=Result<bool,()>> + Send;
}
pub async fn masuk_http(repo:&impl RepositoryAkun,account:i64,actor:i64,version:i64,
                        cap:Kapabilitas,pairs:&[(String,String)])->Keputusan {
    match repo.sah(account,actor,version).await {
        Ok(true)=>crate::business::services::riwayat_navigasi::masuk(cap,pairs),
        Ok(false)=>Keputusan::Tolak{status:403,detail:"Bukti aktor tidak sah."},
        Err(())=>Keputusan::Tolak{status:503,detail:"Izin riwayat belum dapat dibaca."},
    }
}
