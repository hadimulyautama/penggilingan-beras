"""Menulis ke buku besar peristiwa dan memperbarui proyeksinya.

Satu aturan untuk semua aksi yang pindah ke jalur ini (Tahap 3): satu
pencatatan = SATU transaksi milik pemanggil, yang di dalamnya berurutan —
kunci kiriman, kunci baris sumber daya, tambah peristiwa, constraint yang
menolak keadaan mustahil, pembaruan proyeksi (dan cermin tabel lama). Modul
ini TIDAK commit; gagal di langkah mana pun berarti tak ada yang tersimpan.

`catat()` idempoten pada `kunci_kiriman`: kiriman yang sama dua kali
mengembalikan peristiwa pertama (`baru=False`), tanpa menambah apa pun.

`PENANGAN` memetakan jenis peristiwa → fungsi yang menerapkannya ke
proyeksi. Fungsi yang sama dipakai saat mencatat DAN saat membangun ulang
dari nol, jadi keduanya tak mungkin berbeda.
"""
from __future__ import annotations

import logging
from datetime import date, datetime
from decimal import Decimal
from typing import Awaitable, Callable

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (Peristiwa, ProyeksiGabahMasuk, ProyeksiPindahTumpukanSilo, ProyeksiPkLuarMasuk,
                        ProyeksiPkMasukG2, ProyeksiTransferPk)
from app.models.peristiwa import (DIBATALKAN, GABAH_MASUK, GABAH_MASUK_DIBATALKAN, PK_DIPINDAH_G1G2,
                                  PK_DIPINDAH_G1G2_DIBATALKAN, PK_LUAR_MASUK,
                                  PK_LUAR_MASUK_DIBATALKAN, PK_MASUK_G2, PK_MASUK_G2_DIBATALKAN,
                                  PK_TUMPUKAN_KE_SILO, PK_TUMPUKAN_KE_SILO_DIBATALKAN,
                                  PK_TUMPUKAN_KE_SILO_KOREKSI_BOBOT,
                                  PK_MASUK_G2_KOREKSI_BOBOT, TERCATAT)

log = logging.getLogger("peristiwa")


def bersih(nilai):
    """Muatan → bentuk JSON: tanggal/waktu jadi ISO, Decimal jadi angka."""
    if isinstance(nilai, dict):
        return {k: bersih(v) for k, v in nilai.items()}
    if isinstance(nilai, (list, tuple)):
        return [bersih(v) for v in nilai]
    if isinstance(nilai, datetime):
        return nilai.isoformat()
    if isinstance(nilai, date):
        return nilai.isoformat()
    if isinstance(nilai, Decimal):
        return float(nilai)
    return nilai


async def batalkan(db: AsyncSession, *, jenis_lawan: str, peristiwa_id: int, pelaku_id: int | None,
                   muatan: dict) -> Peristiwa:
    """Peristiwa LAWAN untuk `peristiwa_id`. Kuncinya diturunkan dari yang
    dibatalkan, jadi dua pembatalan atas satu kejadian = satu peristiwa."""
    return await catat(db, jenis=jenis_lawan, pelaku_id=pelaku_id,
                       kunci_kiriman=f"{jenis_lawan}:{peristiwa_id}",
                       muatan={"peristiwa_id": peristiwa_id, **muatan},
                       membatalkan_id=peristiwa_id)


async def catat(db: AsyncSession, *, jenis: str, pelaku_id: int | None, kunci_kiriman: str,
                muatan: dict, membatalkan_id: int | None = None,
                waktu: datetime | None = None, terapkan: bool = True) -> Peristiwa:
    """Tambah satu peristiwa (atau kembalikan yang sudah ada untuk kunci itu),
    lalu terapkan ke proyeksinya. Tidak commit.

    Dicoba dalam SAVEPOINT: tabrakan `kunci_kiriman` tak menggugurkan
    transaksi pemanggil — yang sudah dikunci tetap terkunci.
    """
    e = Peristiwa(jenis=jenis, pelaku_id=pelaku_id, kunci_kiriman=kunci_kiriman,
                  muatan=bersih(muatan), membatalkan_id=membatalkan_id)
    if waktu is not None:
        e.waktu = waktu
    try:
        async with db.begin_nested():
            db.add(e)
            await db.flush()
    except IntegrityError as galat:
        if "kunci_kiriman" not in str(getattr(galat, "orig", galat)):
            raise
        ada = (await db.execute(
            select(Peristiwa).where(Peristiwa.kunci_kiriman == kunci_kiriman))).scalars().first()
        if ada is None:
            raise
        ada.baru = False
        return ada
    e.baru = True
    if terapkan:
        await terapkan_ke_proyeksi(db, e)
    return e


async def antre_kiriman(db: AsyncSession, kunci_kiriman: str) -> None:
    """Kiriman berkunci sama berjalan bergantian sampai transaksinya selesai.

    Untuk pencatatan TANPA tiket: di jalur bertiket, kunci baris tiketlah yang
    mengantrekan. Tanpanya, kembaran yang datang bersamaan bertabrakan lebih
    dulu di plat atau pemasok baru, sebelum sempat dikenali sebagai ulangan.
    """
    from sqlalchemy import text

    await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 6170138))"),
                     {"k": kunci_kiriman})


async def jumlah_jenis(db: AsyncSession, jenis: str, kunci_muatan: str, nilai) -> int:
    """Berapa peristiwa `jenis` yang muatannya `kunci_muatan` == nilai.
    Dipakai menurunkan kunci kiriman berurutan (pencatatan ke-n satu tiket)."""
    from sqlalchemy import func

    # Tipe kolomnya JSON generik (varian JSONB di Postgres), jadi
    # pembandingnya yang generik pula: `as_string()` jalan di keduanya.
    kolom = Peristiwa.muatan[kunci_muatan].as_string()
    return (await db.execute(
        select(func.count(Peristiwa.id)).where(Peristiwa.jenis == jenis, kolom == str(nilai))
    )).scalar_one()


# ───────────────────────── Penangan per jenis ─────────────────────────

async def _gabah_masuk(db: AsyncSession, e: Peristiwa) -> None:
    m = e.muatan
    e.proyeksi = ProyeksiGabahMasuk(
        peristiwa_id=e.id, kode_batch=m["kode_batch"],
        timbangan_transaksi_id=m.get("timbangan_transaksi_id"),
        supplier_id=m.get("supplier_id"), nama_supplier=m.get("nama_supplier"),
        berat_kg=m.get("berat_kg"), sumber_berat=m.get("sumber_berat", "manual"),
        kondisi=m["kondisi"], no_polisi=m.get("no_polisi"),
        tanggal=date.fromisoformat(m["tanggal"]),
        waktu=datetime.fromisoformat(m["waktu"]),
        pelaku_id=e.pelaku_id, status=TERCATAT,
        purchase_batch_id=m.get("purchase_batch_id"),
    )
    db.add(e.proyeksi)
    await db.flush()


async def _gabah_masuk_dibatalkan(db: AsyncSession, e: Peristiwa) -> None:
    p = await db.get(ProyeksiGabahMasuk, e.membatalkan_id)
    if p is None:
        raise ValueError(f"peristiwa {e.id} membatalkan gabah_masuk #{e.membatalkan_id} yang tak ada")
    p.status = DIBATALKAN
    p.dibatalkan_peristiwa_id = e.id
    await db.flush()


async def _pk_luar_masuk(db: AsyncSession, e: Peristiwa) -> None:
    m = e.muatan
    e.proyeksi = ProyeksiPkLuarMasuk(
        peristiwa_id=e.id, kode_batch=m["kode_batch"],
        timbangan_transaksi_id=m.get("timbangan_transaksi_id"),
        supplier_id=m.get("supplier_id"), nama_supplier=m.get("nama_supplier"),
        berat_kg=m.get("berat_kg"), sumber_berat=m.get("sumber_berat", "manual"),
        jenis_pk=m.get("jenis_pk"), kadar_air=m.get("kadar_air"), no_polisi=m.get("no_polisi"),
        tanggal=date.fromisoformat(m["tanggal"]),
        waktu=datetime.fromisoformat(m["waktu"]),
        pelaku_id=e.pelaku_id, status=TERCATAT,
        pk_purchase_batch_id=m.get("pk_purchase_batch_id"),
    )
    db.add(e.proyeksi)
    await db.flush()


async def _pk_luar_masuk_dibatalkan(db: AsyncSession, e: Peristiwa) -> None:
    p = await db.get(ProyeksiPkLuarMasuk, e.membatalkan_id)
    if p is None:
        raise ValueError(f"peristiwa {e.id} membatalkan pk_luar_masuk #{e.membatalkan_id} yang tak ada")
    p.status = DIBATALKAN
    p.dibatalkan_peristiwa_id = e.id
    await db.flush()


async def _pk_masuk_g2(db: AsyncSession, e: Peristiwa) -> None:
    m = e.muatan
    e.proyeksi = ProyeksiPkMasukG2(
        peristiwa_id=e.id, sumber_tipe=m["sumber_tipe"],
        pk_purchase_batch_id=m.get("pk_purchase_batch_id"),
        internal_transfer_id=m.get("internal_transfer_id"),
        tujuan=m["tujuan"], silo_id=m.get("silo_id"), berat_kg=m["berat_kg"],
        hpp_per_kg=m.get("hpp_per_kg"), ke_proses=m.get("ke_proses"),
        tanggal=date.fromisoformat(m["tanggal"]), waktu=datetime.fromisoformat(m["waktu"]),
        pelaku_id=e.pelaku_id, status=TERCATAT, intake_id=m.get("intake_id"),
    )
    db.add(e.proyeksi)
    await db.flush()
    # Pemasukan pasangan sebuah transfer: tautkan ke proyeksi transfernya.
    # Dibaca dari MUATAN, jadi bangun-ulang menghasilkan tautan yang sama.
    if m.get("transfer_peristiwa_id"):
        pt = await db.get(ProyeksiTransferPk, m["transfer_peristiwa_id"])
        if pt is not None:
            pt.intake_peristiwa_id = e.id
            await db.flush()


async def _pk_masuk_g2_dibatalkan(db: AsyncSession, e: Peristiwa) -> None:
    p = await db.get(ProyeksiPkMasukG2, e.membatalkan_id)
    if p is None:
        raise ValueError(f"peristiwa {e.id} membatalkan pk_masuk_g2 #{e.membatalkan_id} yang tak ada")
    p.status = DIBATALKAN
    p.dibatalkan_peristiwa_id = e.id
    await db.flush()


async def _pk_dipindah_g1g2(db: AsyncSession, e: Peristiwa) -> None:
    m = e.muatan
    e.proyeksi = ProyeksiTransferPk(
        peristiwa_id=e.id, kode_transfer=m["kode_transfer"],
        milling_process_id=m.get("milling_process_id"), kode_proses=m.get("kode_proses"),
        berat_kg=m["berat_kg"], lokasi_tujuan=m["lokasi_tujuan"],
        jumlah_karung=m.get("jumlah_karung"), berat_curah_kg=m.get("berat_curah_kg"),
        # Peristiwa LAMA tak memuat `silo_id` — muatannya ditulis sebelum 24
        # September 2026, dan peristiwa tambah-saja. `.get` membuat pembangunan
        # ulang proyeksi tetap jalan di atasnya; baris hasilnya berkolom kosong,
        # persis seperti baris aslinya sebelum migrasi 0057 mengisinya.
        silo_id=m.get("silo_id"), hpp_per_kg=m.get("hpp_per_kg"),
        jenis=m.get("jenis"), tanggal=date.fromisoformat(m["tanggal"]),
        waktu=datetime.fromisoformat(m["waktu"]), pelaku_id=e.pelaku_id, status=TERCATAT,
        intake_peristiwa_id=m.get("intake_peristiwa_id"), transfer_id=m.get("transfer_id"),
    )
    db.add(e.proyeksi)
    await db.flush()


async def _pk_dipindah_g1g2_dibatalkan(db: AsyncSession, e: Peristiwa) -> None:
    p = await db.get(ProyeksiTransferPk, e.membatalkan_id)
    if p is None:
        raise ValueError(f"peristiwa {e.id} membatalkan pk_dipindah_g1g2 #{e.membatalkan_id} yang tak ada")
    p.status = DIBATALKAN
    p.dibatalkan_peristiwa_id = e.id
    await db.flush()


async def _pk_tumpukan_ke_silo(db: AsyncSession, e: Peristiwa) -> None:
    m = e.muatan
    e.proyeksi = ProyeksiPindahTumpukanSilo(
        peristiwa_id=e.id, kode_pindah=m["kode_pindah"], intake_id=m["intake_id"],
        intake_peristiwa_id=m.get("intake_peristiwa_id"), silo_id=m["silo_id"],
        berat_kg=m["berat_kg"], jumlah_karung=m.get("jumlah_karung"),
        jumlah_karung_50=m.get("jumlah_karung_50"), berat_curah_kg=m.get("berat_curah_kg"), ke_proses=m.get("ke_proses"),
        tanggal=date.fromisoformat(m["tanggal"]), waktu=datetime.fromisoformat(m["waktu"]),
        pelaku_id=e.pelaku_id, status=TERCATAT, move_id=m.get("move_id"),
    )
    db.add(e.proyeksi)
    await db.flush()


async def _pk_tumpukan_ke_silo_dibatalkan(db: AsyncSession, e: Peristiwa) -> None:
    p = await db.get(ProyeksiPindahTumpukanSilo, e.membatalkan_id)
    if p is None:
        raise ValueError(f"peristiwa {e.id} membatalkan pk_tumpukan_ke_silo #{e.membatalkan_id} yang tak ada")
    p.status = DIBATALKAN
    p.dibatalkan_peristiwa_id = e.id
    await db.flush()


async def _pk_tumpukan_ke_silo_koreksi_bobot(db: AsyncSession, e: Peristiwa) -> None:
    """Terapkan koreksi bobot bertambah-tetap pada proyeksi pemindahan asal."""
    m = e.muatan
    p = (await db.execute(
        select(ProyeksiPindahTumpukanSilo).where(
            ProyeksiPindahTumpukanSilo.peristiwa_id == m["peristiwa_asal_id"]
        ).with_for_update()
    )).scalar_one_or_none()
    if p is None:
        raise ValueError(f"pemindahan tumpukan #{m['move_id']} untuk koreksi tidak ditemukan")
    p.berat_kg = m["berat_baru_kg"]
    await db.flush()


async def _pk_masuk_g2_koreksi_bobot(db: AsyncSession, e: Peristiwa) -> None:
    """Samakan proyeksi intake dengan bobot final dari tiket timbang."""
    m = e.muatan
    p = (await db.execute(
        select(ProyeksiPkMasukG2).where(
            ProyeksiPkMasukG2.peristiwa_id == m["peristiwa_asal_id"]
        ).with_for_update()
    )).scalar_one_or_none()
    if p is None:
        raise ValueError(f"intake Gudang 2 #{m['intake_id']} untuk koreksi tidak ditemukan")
    p.berat_kg = m["berat_baru_kg"]
    await db.flush()


PENANGAN: dict[str, Callable[[AsyncSession, Peristiwa], Awaitable[None]]] = {
    GABAH_MASUK: _gabah_masuk,
    GABAH_MASUK_DIBATALKAN: _gabah_masuk_dibatalkan,
    PK_LUAR_MASUK: _pk_luar_masuk,
    PK_LUAR_MASUK_DIBATALKAN: _pk_luar_masuk_dibatalkan,
    PK_MASUK_G2: _pk_masuk_g2,
    PK_MASUK_G2_DIBATALKAN: _pk_masuk_g2_dibatalkan,
    PK_DIPINDAH_G1G2: _pk_dipindah_g1g2,
    PK_DIPINDAH_G1G2_DIBATALKAN: _pk_dipindah_g1g2_dibatalkan,
    PK_TUMPUKAN_KE_SILO: _pk_tumpukan_ke_silo,
    PK_TUMPUKAN_KE_SILO_DIBATALKAN: _pk_tumpukan_ke_silo_dibatalkan,
    PK_TUMPUKAN_KE_SILO_KOREKSI_BOBOT: _pk_tumpukan_ke_silo_koreksi_bobot,
    PK_MASUK_G2_KOREKSI_BOBOT: _pk_masuk_g2_koreksi_bobot,
}

#: Tabel proyeksi yang dikosongkan lalu diisi ulang saat membangun dari nol.
async def _retur_supplier_keluar(db, e):
    from app.models.retur_supplier import ReturSupplierKeluar
    db.add(ReturSupplierKeluar(peristiwa_id=e.id,retur_supplier_id=e.muatan['retur_supplier_id'],
        kode=e.muatan['kode'],snapshot=e.muatan,input_by=e.pelaku_id,waktu=e.waktu))
    await db.flush()

PENANGAN['retur_supplier_keluar']=_retur_supplier_keluar
async def _retur_supplier_perubahan(db,e):
    from app.models.retur_supplier_koreksi import ReturSupplierPerubahan as P,ReturSupplierSelisih as S,ReturSupplierEfektif as E
    m=e.muatan
    db.add(P(peristiwa_id=e.id,retur_supplier_id=m['retur_supplier_id'],versi=m['versi_sesudah'],jenis=m['jenis'],snapshot=m,input_by=e.pelaku_id,waktu=e.waktu))
    await db.flush()
    for x in m.get('items',[]):
        if m['jenis']=='jumlah':db.add(S(peristiwa_id=e.id,item_id=x['item_id'],bobot_kg=Decimal(x['bobot_baru'])-Decimal(x['bobot_lama']),jumlah=Decimal(x['jumlah_baru'])-Decimal(x['jumlah_lama'])))
    state=await db.get(E,m['retur_supplier_id'])
    if state is None:
        state=E(retur_supplier_id=m['retur_supplier_id'],versi=0,dibatalkan=False,wajib_manual=False)
        db.add(state)
    # Efektif menyimpan juga penahanan pemeriksaan yang belum menjadi mutasi.
    # Replay versi yang sama/lama tidak boleh menghapus kewajiban manual itu.
    if state.versi<m['versi_sesudah']:
        state.versi=m['versi_sesudah']
        if m['jenis']=='keterangan':state.keterangan=m['keterangan_baru']
        if m['jenis']=='batal':state.dibatalkan=True;state.keberadaan=m['keberadaan']
    await db.flush()

PENANGAN['retur_supplier_koreksi']=_retur_supplier_perubahan
PENANGAN['retur_supplier_batal_administratif']=_retur_supplier_perubahan
from app.models.retur_supplier import ReturSupplierKeluar
from app.models.retur_supplier_koreksi import ReturSupplierSelisih,ReturSupplierPerubahan
TABEL_PROYEKSI = (ReturSupplierSelisih,ReturSupplierPerubahan,ProyeksiGabahMasuk, ProyeksiPkLuarMasuk, ProyeksiPkMasukG2, ProyeksiTransferPk,
                  ProyeksiPindahTumpukanSilo,ReturSupplierKeluar)


async def terapkan_ke_proyeksi(db: AsyncSession, e: Peristiwa) -> None:
    fn = PENANGAN.get(e.jenis)
    if fn is not None:
        await fn(db, e)


async def bangun_ulang(db: AsyncSession) -> dict[str, int]:
    """Kosongkan seluruh proyeksi, lalu terapkan kembali semua peristiwa
    berurutan id. Mengembalikan hitungan per tabel. Commit di akhir.

    Inilah bukti bahwa proyeksi memang turunan: bila hasilnya berbeda dari
    keadaan hidup, yang salah adalah penangannya — dan uji
    `test_bangun_ulang_sama_dengan_keadaan_hidup` menangkapnya.
    """
    for tabel in TABEL_PROYEKSI:
        await db.execute(delete(tabel))
    n = 0
    hasil = (await db.execute(select(Peristiwa).order_by(Peristiwa.id))).scalars()
    for e in hasil:
        await terapkan_ke_proyeksi(db, e)
        n += 1
    laporan = {"peristiwa": n}
    for tabel in TABEL_PROYEKSI:
        from sqlalchemy import func
        laporan[tabel.__tablename__] = (await db.execute(
            select(func.count()).select_from(tabel))).scalar_one()
    await db.commit()
    return laporan


async def _koreksi_bahan_aktif(db, e):
    """Replay proyeksi pemindahan mengikuti koreksi, tanpa mengulang stok."""
    for x in e.muatan.get('hasil',{}).get('proyeksi',[]):
        if not x.get('peristiwa_asal_id'):
            continue  # Catatan lama tanpa ledger tidak dibuatkan asal palsu.
        row = await db.get(ProyeksiPindahTumpukanSilo,x['peristiwa_asal_id'])
        if row is None:
            raise ValueError('Proyeksi pemindahan asal tidak ditemukan.')
        row.intake_id=x['intake_id'];row.berat_kg=x['berat_kg']
        row.jumlah_karung=x['jumlah_karung'];row.jumlah_karung_50=x['jumlah_karung_50']
        row.berat_curah_kg=x['berat_curah_kg']
        if x['batal']:
            row.status=DIBATALKAN;row.dibatalkan_peristiwa_id=e.id
    await db.flush()

PENANGAN['koreksi_bahan_hasil_berjalan']=_koreksi_bahan_aktif


async def _koreksi_kepemilikan_rantai(db,e):
    if e.muatan.get('pk_chain'):
        from app.services.pk_koreksi_rantai import proyeksi
        await proyeksi(db,e)

PENANGAN['koreksi_kepemilikan_rinci']=_koreksi_kepemilikan_rantai
PENANGAN['koreksi_transfer_pk']=_koreksi_kepemilikan_rantai

async def _koreksi_gudang_penerimaan(db,e):
    from app.services.koreksi_gudang_penerimaan import terapkan_peristiwa
    await terapkan_peristiwa(db,e)
PENANGAN['koreksi_gudang_penerimaan']=_koreksi_gudang_penerimaan
