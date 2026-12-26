use crate::business::services::riwayat_navigasi::Kapabilitas;

/// Adapter kanonis membaca izin melalui sumber identitas existing.
/// Resolver tidak menjalankan SQL/saldo/histori; lookup PostgreSQL izin belum
/// dimigrasikan di fase ini. Tanpa adapter terpercaya, akses tetap tertutup.
pub trait SumberIzinTerpercaya {
    fn snapshot(&self) -> Result<Option<Kapabilitas>, ()>;
}

pub fn baca(sumber: &impl SumberIzinTerpercaya) -> Result<Option<Kapabilitas>, ()> {
    sumber.snapshot()
}
