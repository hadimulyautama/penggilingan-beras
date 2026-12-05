"""Bundel pemilik hanya dalam satu penyusunan kartu GET yang terverifikasi.

Bukan cache lintas permintaan, izin, saldo atau pengganti validasi penulis.
Penanda primary sebelum/sesudah mendeteksi commit luar kontainer juga; bila
berubah, cocokkan ulang sumber pemilik sebelum menerima hasil bundel.
Perubahan sumber atau pemeriksaan yang tak pasti memakai pembacaan native.
"""
from contextvars import ContextVar
from dataclasses import dataclass,field
from functools import wraps
import asyncio
from sqlalchemy import select,text
from sqlalchemy.exc import SQLAlchemyError
from hmu_identitas.ruang_data import RuangData,RuangDataTidakCocok
from app import performa
from app.models import SiloStorage

_aktif=ContextVar('bundel_pemilik_silo',default=None)


def _ruang():
    return RuangData.lingkungan()


def _boleh(db):
    scope=performa._konteks.get()
    return bool(scope is not None and scope['boleh_memo']
                and not any(getattr(db,k,()) for k in ('new','dirty','deleted'))
                and db.get_bind().dialect.name=='postgresql' and _ruang() is not None)


async def _penanda(db):
    """Probe terisolasi; kegagalan SQL tak merusak transaksi pemanggil."""
    ruang=_ruang()
    if ruang is None:return None
    try:
        conn=await db.connection()
        # Core savepoint, bukan Session.begin_nested: tidak memicu hook
        # after_commit ORM hanya karena probe baca selesai.
        async with conn.begin_nested():
            row=(await conn.execute(text("""SELECT
              (SELECT nilai FROM setelan_pabrik WHERE kunci='ruang_data_perusahaan'),
              CASE WHEN pg_is_in_recovery() THEN NULL ELSE
              current_database() || ':' || pg_postmaster_start_time()::text || ':' ||
              pg_current_wal_insert_lsn()::text || ':' || txid_current_snapshot()::text END"""))).one()
    except SQLAlchemyError:
        return None
    ruang.cocokkan(row[0])  # Identitas salah adalah penolakan, bukan cache miss.
    return row[1]


@dataclass
class _Bundel:
    db: object
    bind: object
    transaction: object
    task: object
    ruang: object
    owners: dict=field(default_factory=dict)
    loaded: set=field(default_factory=set)
    invalid: bool=False

    def sah(self,db):
        if _ruang()!=self.ruang:
            raise RuangDataTidakCocok('Ruang data berubah saat membaca pemilik silo.')
        ok=(db is self.db and db.get_bind() is self.bind
            and db.sync_session.get_transaction() is self.transaction
            and asyncio.current_task() is self.task and _boleh(db))
        if not ok:self.invalid=True
        return ok and not self.invalid


async def siapkan(db,ids):
    """ID berasal dari katalog tujuan native yang sudah dipilih pemanggil."""
    scope=_aktif.get()
    if scope is None or not scope.sah(db):return
    missing=set(ids)-scope.loaded
    if not missing:return
    from app.performa import dalam
    rows=(await db.execute(select(SiloStorage.silo_id,SiloStorage.jasa_id)
        .where(dalam(db,SiloStorage.silo_id,missing),SiloStorage.status=='terisi')
        .distinct())).all()
    values={i:[] for i in missing}
    for sid,owner in rows:values[sid].append(owner)
    scope.owners.update({i:tuple(values[i]) for i in missing})
    scope.loaded.update(missing)


async def baca(db,silo_id):
    scope=_aktif.get()
    if scope is not None and scope.sah(db) and silo_id in scope.loaded:
        return list(scope.owners[silo_id])
    # Tetap dipakai POST, pekerja, sesi lain/kotor, ID di luar batch, dan
    # fallback. NULL tetap pabrik; daftar kosong tetap silo tanpa isi.
    return list((await db.execute(select(SiloStorage.jasa_id).where(
        SiloStorage.silo_id==silo_id,SiloStorage.status=='terisi').distinct())).scalars().all())


async def _pemilik_tetap(db,scope):
    """WAL global boleh berubah karena tabel lain; cocokkan sumber bundel.

    Ini tetap pembacaan PostgreSQL baru, bukan TTL atau cap izin. Commit
    yang mengubah pemilik/status sumber mana pun membuang seluruh bundel.
    Savepoint Core menjaga transaksi pemanggil bila pemeriksaan gagal.
    """
    if not scope.sah(db):return False
    if not scope.loaded:return True
    from app.performa import dalam
    try:
        conn=await db.connection()
        async with conn.begin_nested():
            rows=(await conn.execute(select(SiloStorage.silo_id,SiloStorage.jasa_id)
                .where(dalam(db,SiloStorage.silo_id,scope.loaded),SiloStorage.status=='terisi')
                .distinct())).all()
    except SQLAlchemyError:
        return False
    actual={sid:set() for sid in scope.loaded}
    for sid,owner in rows:actual[sid].add(owner)
    return (scope.sah(db) and all(actual[sid]==set(scope.owners[sid])
                                   for sid in scope.loaded))


def selama_penyusunan(fn):
    @wraps(fn)
    async def baca_kartu(db,*args,**kwargs):
        if _aktif.get() is not None or not _boleh(db):
            return await fn(db,*args,**kwargs)
        before=await _penanda(db)
        if before is None:return await fn(db,*args,**kwargs)
        scope=_Bundel(db,db.get_bind(),db.sync_session.get_transaction(),asyncio.current_task(),_ruang())
        token=_aktif.set(scope)
        try:
            result=await fn(db,*args,**kwargs)
            after=await _penanda(db) if scope.sah(db) else None
            if after is not None and scope.sah(db):
                # Penanda global masih wajib sah dan ruang data tetap diperiksa.
                # Bila WAL bergerak, baca ulang persis sumber yang dibundel;
                # hanya perubahan kepemilikannya yang memerlukan susun ulang.
                if (before==after or await _pemilik_tetap(db,scope)) and scope.sah(db):
                    return result
        finally:
            _aktif.reset(token)
        # Fn ini khusus penyusun baca. Jangan memakai lagi pilihan/memo yang
        # sempat dibuat dari snapshot lama, termasuk snapshot parent 2 detik.
        request=performa._konteks.get()
        if request is not None:request['memo'].clear()
        performa.lupakan_cache()
        return await fn(db,*args,**kwargs)
    return baca_kartu
