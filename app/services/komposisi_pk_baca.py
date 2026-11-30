"""Proyeksi baca PK untuk kartu; bukan sumber bobot atau writer baru."""
from types import SimpleNamespace

from sqlalchemy import inspect, select
from sqlalchemy.orm import aliased

from app.penggilingan.gudang2.karung import bobot_per_karung
from app.penggilingan.gudang2.models import PkPurchaseBatch, PkTumpukanToSilo


async def gerak_pk_tumpukan(db, silo_id):
    """Urutan SELECT native, tanpa ORM gerak dan batch kg tetap.

    None meminta pemanggil memakai jalur ORM lama. Instance yang sudah ada
    (termasuk dirty/no-autoflush) dapat membawa nilai berbeda dari baris SQL;
    jangan mengganti semantik identity map itu dengan proyeksi baru.
    """
    session = db.sync_session
    if session.new or session.dirty or session.deleted or any(
        isinstance(row, (PkTumpukanToSilo, PkPurchaseBatch))
        for row in session.identity_map.values()
    ):
        return None
    attrs = list(inspect(PkTumpukanToSilo).column_attrs)
    posisi = {attr.key: i for i, attr in enumerate(attrs)}
    # Semua kolom dalam urutan mapper: SQL utama sama persis dengan SELECT
    # entity native. Tidak menambah join/order/cursor yang mengubah urutan tie.
    rows = (await db.execute(select(*(getattr(PkTumpukanToSilo, a.key) for a in attrs))
        .where(PkTumpukanToSilo.silo_id == silo_id))).all()
    dynamic = [r[posisi['id']] for r in rows if r[posisi['jumlah_karung']] is not None]
    batch = {}
    move = aliased(PkTumpukanToSilo)
    for awal in range(0, len(dynamic), 500):
        # Ikuti relasi native, termasuk pagar ORM/cermin pada ketiga tabel.
        # Parent yang batal di antara dua baca tidak punya relasi: None,
        # sama dengan selectin nullable; jangan memicu lazy SQL atau isi nol.
        found = (await db.execute(select(move.id, PkPurchaseBatch.berat_total_kg,
            PkPurchaseBatch.jumlah_karung).select_from(move).join(move.batch)
            .where(move.id.in_(dynamic[awal:awal + 500])))).all()
        batch.update({mid: SimpleNamespace(berat_total_kg=kg, jumlah_karung=n)
                      for mid, kg, n in found})
    return [(r[posisi['waktu']], r[posisi['berat_timbang_kg']]
             if r[posisi['jumlah_karung']] is None else bobot_per_karung(
                 batch.get(r[posisi['id']]), jumlah=r[posisi['jumlah_karung']]))
            for r in rows]
