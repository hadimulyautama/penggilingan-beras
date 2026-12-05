"""Umur Kabar 48 jam; hapus pesan dan status baca, bukan catatan asal/audit.

Hanya pekerja latar menjalankan penghapusan. Pembaca tetap menyaring umur
seketika, termasuk ketika pekerja terhenti atau backlog sedang dibersihkan.
Setiap batch mempunyai transaksi sendiri dan kunci parent diambil sebelum
menghapus child, agar penanda baca baru tidak terselip di antara DELETE.
"""
import asyncio
import logging
from datetime import timedelta
from sqlalchemy import select,delete,text
from app.database import SessionLocal,now_local
from app.models import Notification,NotificationRead
from app.models.portal import PortalNotificationRead

HARI=2
UKURAN_BATCH=500
INTERVAL_DETIK=60
log=logging.getLogger('retensi_kabar')

def batas_waktu():
    return now_local()-timedelta(days=HARI)

def masih_berlaku():
    return Notification.created_at>=batas_waktu()

async def hapus_batch(db,*,sebelum=None,setelah_id=0):
    """Pemanggil melakukan commit. SKIP LOCKED menjaga penandaan baca aktif.

    Cursor hanya untuk satu siklus, diulang dari nol pada siklus berikutnya.
    Baris terkunci yang dilewati tidak kehilangan kesempatan dibersihkan.
    """
    if db.get_bind().dialect.name=='postgresql':
        # Basis data dipakai bersama. Relasi baru tidak boleh ikut terhapus
        # karena CASCADE yang belum ditinjau sebagai status baca Kabar.
        refs=set((await db.execute(text("""SELECT n.nspname,c.relname,a.attname
            FROM pg_constraint f JOIN pg_class c ON c.oid=f.conrelid
            JOIN pg_namespace n ON n.oid=c.relnamespace
            JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum=ANY(f.conkey)
            WHERE f.contype='f' AND f.confrelid='notifications'::regclass"""))).all())
        schema=await db.scalar(text('SELECT current_schema()'))
        expected={(schema,'notification_reads','notification_id'),(schema,'portal_notification_reads','notification_id')}
        if refs!=expected:raise RuntimeError('Relasi Kabar berubah; pembersihan dihentikan sebelum DELETE')
    cutoff=sebelum if sebelum is not None else batas_waktu()
    q=(select(Notification.id).where(Notification.created_at<cutoff,Notification.id>setelah_id)
       .order_by(Notification.id).limit(UKURAN_BATCH).with_for_update(skip_locked=True))
    ids=list(await db.scalars(q))
    if not ids:return dict(kabar=0,pribadi=0,portal=0,terakhir=setelah_id)
    pribadi=await db.execute(delete(NotificationRead).where(NotificationRead.notification_id.in_(ids)))
    portal=await db.execute(delete(PortalNotificationRead).where(PortalNotificationRead.notification_id.in_(ids)))
    hasil=await db.execute(delete(Notification).where(Notification.id.in_(ids),Notification.created_at<cutoff))
    return dict(kabar=hasil.rowcount,pribadi=pribadi.rowcount,portal=portal.rowcount,terakhir=max(ids))

async def satu_siklus():
    cutoff=batas_waktu();cursor=0;total=0
    while True:
        async with SessionLocal() as db:
            async with db.begin():
                if db.get_bind().dialect.name=='postgresql':
                    await db.execute(text("SET LOCAL lock_timeout='1s'"))
                    await db.execute(text("SET LOCAL statement_timeout='5s'"))
                hasil=await hapus_batch(db,sebelum=cutoff,setelah_id=cursor)
        total+=hasil['kabar']
        if not hasil['kabar']:return total
        cursor=hasil['terakhir']
        # Beri jalan ke pembaca/writer lain tanpa menahan transaksi/koneksi.
        await asyncio.sleep(.05)

async def jalankan():
    log.info('Retensi Kabar aktif: 48 jam, pemeriksaan setiap %s detik',INTERVAL_DETIK)
    while True:
        try:
            total=await satu_siklus()
            if total:log.info('Kabar lebih dari 48 jam dihapus permanen: %s',total)
        except asyncio.CancelledError:raise
        except Exception:log.exception('Pembersihan Kabar gagal; ulang pada siklus berikutnya')
        await asyncio.sleep(INTERVAL_DETIK)
