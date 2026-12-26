use crate::business::{services::riwayat_navigasi::Kapabilitas, use_cases::riwayat_navigasi::RepositoryIzin};
use crate::persistence::dao::riwayat_navigasi::{self as dao, SumberIzinTerpercaya};

pub struct IzinRiwayat<S: SumberIzinTerpercaya> {
    sumber: S,
}

impl<S: SumberIzinTerpercaya> IzinRiwayat<S> {
    pub fn dari_sumber_terpercaya(sumber: S) -> Self { Self { sumber } }
}

impl<S: SumberIzinTerpercaya> RepositoryIzin for IzinRiwayat<S> {
    fn baca(&self) -> Result<Option<Kapabilitas>, ()> { dao::baca(&self.sumber) }
}

pub struct AkunPostgres;
impl crate::business::use_cases::riwayat_navigasi::RepositoryAkun for AkunPostgres {
    async fn sah(&self,account:i64,actor:i64,version:i64)->Result<bool,()> {
        tokio::time::timeout(std::time::Duration::from_secs(3),
            crate::persistence::dao::riwayat_navigasi_http::akun_sah(account,actor,version)).await.map_err(|_|())?.map_err(|_|())
    }
}
