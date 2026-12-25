"""Tabel apa milik siapa, dari sudut PadiFlow.

`KIRIM` dibaca TeraFlow, `TERIMA` dibaca PadiFlow. Isi `TERIMA` harus sama
dengan `KIRIM` di `app/timbangan/salinan/aturan.py` repo TeraFlow, dan
sebaliknya; nama tabel yang tidak dikenal diabaikan penerima.
"""
from app.services.salinan.inti import Tabel

AWALAN = ""
SUMBER = "teraflow"


def _peta(*t: Tabel) -> dict[str, Tabel]:
    return {x.nama: x for x in t}


KIRIM = _peta(
    *(Tabel(n) for n in (
        "suppliers", "pelanggan", "warehouses", "silos", "dryers", "brands", "package_sizes",
        "packaging_materials", "rice_quality_standards", "jasa",
        "users", "produksi_akun", "hmu_companies", "hmu_factory_sites", "hmu_company_memberships",
        "outgoing_records", "kiriman_keluar", "pengiriman_pk")),
    # Harga tidak pernah dikirim ke pos timbang.
    Tabel("outgoing_items", lewati=("harga_per_kg", "total_harga")),
    Tabel("setelan_pabrik", kunci=("kunci",), hanya={"kunci": "ruang_data_perusahaan"}),
    Tabel("hmu_company_products", kunci=("company_id", "produk")),
    Tabel("hmu_member_products", kunci=("company_id", "user_id", "produk")),
    Tabel("hmu_membership_sites", kunci=("keanggotaan_id", "lokasi_pabrik_id")),
    Tabel("hmu_membership_warehouses", kunci=("keanggotaan_id", "warehouse_id")),
    Tabel("hmu_warehouse_sites", kunci=("warehouse_id",)),
    Tabel("hmu_company_integrations", kunci=("company_id", "kode")),
    Tabel("hmu_login_unlocks", kunci=("company_id", "jenis_akun", "akun_id")),
    # Baris tara untuk kemasan baru dan truk baru bisa lahir di PadiFlow;
    # sesudah itu keduanya milik TeraFlow.
    Tabel("kemasan_tara", isi_saja=True),
    Tabel("timbangan_kendaraan", kunci=("nomor_polisi",), lewati=("id",), isi_saja=True),
)

TERIMA = _peta(
    Tabel("timbangan_jenis"),
    # Sandi pos timbang tidak pernah keluar dari TeraFlow.
    Tabel("timbangan_akun", lewati=("password_hash",)),
    # Nomor kendaraan diberikan masing-masing basis data; yang sama platnya.
    Tabel("timbangan_transaksi", lewati=("kendaraan_id",)),
    Tabel("timbangan_muatan"),
    Tabel("timbangan_penimbangan"),
    Tabel("timbangan_kiriman", kunci=("kunci",)),
    Tabel("timbangan_skor_supplier"),
    Tabel("timbangan_audit"),
    Tabel("timbangan_kendaraan", kunci=("nomor_polisi",), lewati=("id",), tanpa_hapus=True),
    Tabel("kemasan_tara"),
    Tabel("proses_terpadu", kunci=("aplikasi", "tabel_sumber", "id_sumber"), lewati=("id",),
          hanya={"aplikasi": "timbangan"}),
    Tabel("hmu_usage_events", kunci=("company_id", "aplikasi", "event_id"), lewati=("id",),
          hanya={"aplikasi": "teraflow"}, tanpa_hapus=True),
    Tabel("hmu_monitoring_sources", kunci=("company_id", "aplikasi"), hanya={"aplikasi": "teraflow"},
          tanpa_hapus=True),
)
