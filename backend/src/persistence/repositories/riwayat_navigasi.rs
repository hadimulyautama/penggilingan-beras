use crate::business::{services::Kapabilitas, use_cases::RepositoryIzin};
use super::dao::{self, SumberIzinTerpercaya};

pub struct IzinRiwayat<S: SumberIzinTerpercaya> {
    sumber: S,
}

impl<S: SumberIzinTerpercaya> IzinRiwayat<S> {
    pub fn dari_sumber_terpercaya(sumber: S) -> Self { Self { sumber } }
}

impl<S: SumberIzinTerpercaya> RepositoryIzin for IzinRiwayat<S> {
    fn baca(&self) -> Result<Option<Kapabilitas>, ()> { dao::baca(&self.sumber) }
}

#[cfg(feature="laravel-http")]
pub struct AkunPostgres;
#[cfg(feature="laravel-http")]
impl crate::business::use_cases::RepositoryAkun for AkunPostgres {
    async fn sah(&self,account:i64,actor:i64,version:i64)->Result<bool,()> {
        tokio::time::timeout(std::time::Duration::from_secs(3),
            super::http_dao::akun_sah(account,actor,version)).await.map_err(|_|())?.map_err(|_|())
    }
}
