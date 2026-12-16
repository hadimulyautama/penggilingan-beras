"""Siklus muat reguler: identitas server, alokasi aktual dan receipt atomik.

Tidak menulis stok, hasil timbang atau tara. Tidak melakukan callback HTTP.
"""
from decimal import Decimal as D
from uuid import UUID,uuid4
import hashlib,hmac,json
from sqlalchemy import select,text
from app.models import OutgoingRecord,OutgoingItem,ProductSku
from app.models.siklus_timbang import SiklusTimbang,JejakSiklusTimbang
from app.services import barang_keluar as bk
from hmu_identitas.ruang_data import RuangData

class Konflik(ValueError):pass
class Dilarang(PermissionError):pass

def company():
    ruang=RuangData.lingkungan()
    if ruang is None:raise Konflik('Siklus resmi memerlukan ruang perusahaan server.')
    return ruang.company_id

def decimal_text(value):
    """Exact canonical decimal spelling; never quantize/round a business value."""
    if value is None:return None
    number=D(str(value))
    if not number.is_finite():raise Konflik('Acuan bobot normatif harus berupa angka terbatas.')
    if number==0:return '0'
    rendered=format(number,'f')
    return rendered.rstrip('0').rstrip('.') if '.' in rendered else rendered

def digest(data):return hashlib.sha256(json.dumps(data,sort_keys=True,separators=(',',':'),default=str).encode()).hexdigest()

async def izin(user,kind):
    from app.peran import can_see_financials
    from app.web.muatan import boleh_catat
    if not user or user.status!='aktif':raise Dilarang('Aktor aktif wajib tersedia.')
    allowed=can_see_financials(user) if kind=='tautkan' else await boleh_catat(user) if kind in ('mulai','konfirmasi_muatan') else can_see_financials(user) or await boleh_catat(user)
    if not allowed:raise Dilarang('Peran efektif tidak berhak pada langkah siklus ini.')

async def anchor(db,rid):
    rec=await db.get(OutgoingRecord,rid)
    if not rec or rec.status=='batal':raise Konflik('Pengiriman aktif tidak ditemukan.')
    return rec

async def cycle(db,cid):
    row=await db.scalar(select(SiklusTimbang).where(SiklusTimbang.id==UUID(str(cid)),SiklusTimbang.company_id==company()).with_for_update())
    if not row:raise Konflik('Siklus tidak tersedia pada perusahaan ini.')
    return row

async def live(db,row):
    rec=await anchor(db,row.perintah_id)
    members=[r for r in await bk.anggota_kiriman(db,rec) if r.status!='batal']
    items=list(await db.scalars(select(OutgoingItem).where(OutgoingItem.outgoing_record_id.in_([r.id for r in members])).order_by(OutgoingItem.id)))
    return members,items

async def frame_tiket(db,tid):
    if tid is None:return None,None
    raw=(await db.execute(text('SELECT to_jsonb(t) FROM timbangan_transaksi t WHERE id=:id'),{'id':tid})).scalar_one_or_none()
    if raw is None:return None,None
    fields=('id','kunci_kiriman','arah','cara_timbang','status_tiket','status_transaksi','timbang1_kg','timbang2_kg','netto_timbangan_kg','total_tara_kg','tara_lain_kg','berat_barang_kg','aturan_snapshot','pengiriman_snapshot','updated_at')
    return digest({k:raw.get(k) for k in fields}),raw

async def view(db,row,user):
    members,items=await live(db,row)
    other=list(await db.scalars(select(SiklusTimbang).where(SiklusTimbang.company_id==company(),SiklusTimbang.id!=row.id,SiklusTimbang.perintah_id.in_([r.id for r in members]))))
    products=list(await db.scalars(select(ProductSku).where(ProductSku.id.in_({i.product_sku_id for i in items if i.product_sku_id})).order_by(ProductSku.id)))
    context=digest(dict(records=[[r.id,r.kiriman_id,r.pelanggan_id,r.nama_pembeli,r.no_polisi] for r in members],items=[[i.id,i.outgoing_record_id,i.item_type,i.jasa_id,decimal_text(i.berat_kg),i.jumlah_karung,i.product_sku_id,i.rice_quality_standard_id] for i in items],products=[[p.id,p.brand_id,p.packaging_material_id,p.package_size_id] for p in products]))
    frame=dict(company_id=company(),actor=user.id,context=context,cycle=str(row.id),version=row.versi,ticket=row.tiket_id,accepted_frame=row.versi_tiket,
        records=[[r.id,r.status] for r in members],
        items=[[i.id,decimal_text(i.berat_kg),i.jumlah_karung,i.product_sku_id,i.rice_quality_standard_id] for i in items],
        allocated=sorted([[str(c.id),c.versi,c.sidik_sumber] for c in other if c.perintah_id in [r.id for r in members]]))
    from app.web.security import _kunci
    key=_kunci();key=key.encode() if isinstance(key,str) else key
    preview=hmac.new(key,b'siklus-preview-v2\0'+digest(frame).encode(),hashlib.sha256).hexdigest()
    ready=all(r.status in ('dimuat','selesai') for r in members)
    ticket_version,_=await frame_tiket(db,row.tiket_id)
    status=row.status if ready else 'menunggu_muatan'
    if row.sumber and context!=row.sidik_konteks:status='menunggu_konfirmasi_muatan'
    if status=='selaras' and ticket_version!=row.versi_tiket:status='menunggu_sinkronisasi'
    return dict(contract=2,siklus_id=str(row.id),perintah_id=row.perintah_id,tiket_id=row.tiket_id,
        versi_sumber=row.versi,sidik_sumber=row.sidik_sumber,status=status,versi_tiket=ticket_version,
        aktual_siap=ready,sidik_konteks=context,muatan_siklus_sah=bool(ready and row.sumber and context==row.sidik_konteks),sumber=row.sumber,preview_simpan=preview)

async def command(db,user,op,data,apply,*,internal_actor=False,simpan=True):
    if not internal_actor:await izin(user,op)
    elif not user or user.status!='aktif':raise Dilarang('Aktor aktif wajib tersedia.')
    co=company();key=UUID(str(data['kunci']))
    fingerprint=digest(dict(company_id=co,actor=user.id,op=op,data=data))
    try:
        await bk._kunci_saldo_keluar(db)
        old=await db.get(JejakSiklusTimbang,(co,key))
        if old:
            if old.sidik_permintaan!=fingerprint:raise Konflik('Kunci retry sudah dipakai dengan isi atau aktor berbeda.')
            row=await cycle(db,old.siklus_id)
            return {**await view(db,row,user),"receipt":old.hasil}
        row=await apply()
        result=await view(db,row,user)
        db.add(JejakSiklusTimbang(company_id=co,kunci=key,siklus_id=row.id,operasi=op,
            sidik_permintaan=fingerprint,pelaku_id=user.id,permintaan=json.loads(json.dumps(data,default=str)),hasil=result))
        if simpan:await db.commit()
        else:await db.flush()
        return {**result,"receipt":result}
    except Exception:
        await db.rollback();raise

async def mulai(db,user,data,*,simpan=True,izinkan_baru=True):
    async def apply():
        rec=await anchor(db,int(data['perintah_id']))
        all_members=await bk.anggota_kiriman(db,rec)
        members=[r for r in all_members if r.status!='batal']
        rec=await anchor(db,min(r.id for r in members))
        latest=await db.scalar(select(SiklusTimbang).where(SiklusTimbang.company_id==company(),SiklusTimbang.perintah_id.in_([r.id for r in all_members])).order_by(SiklusTimbang.urutan.desc()).limit(1))
        if latest and not data.get('baru',False):return latest
        if not izinkan_baru:raise Konflik('Siklus baru dihentikan. Identitas dan riwayat yang sudah ada tetap dipertahankan.')
        if not latest and any(r.timbangan_transaksi_id is not None for r in members):
            raise Konflik('Tiket tanpa identitas siklus sudah dipilih. Pertahankan tautan manual tersebut; jangan membuat siklus pengganti otomatis.')
        if not latest and rec.status=='selesai':raise Konflik('Pengiriman historis tanpa ID siklus tetap melalui pemeriksaan manual; tidak diisi ulang otomatis.')
        if not latest:
            initial=list(await db.scalars(select(OutgoingItem).where(OutgoingItem.outgoing_record_id.in_([r.id for r in members]))))
            if not initial or any(i.item_type!='finished_goods' or i.jasa_id is not None for i in initial) or any(r.jasa_id is not None for r in members) or sum(D(str(i.berat_perintah_kg or 0)) for i in initial)<D(str(bk.MUATAN_KECIL_TANPA_TIKET_KG)):
                raise Konflik('Jenis atau jumlah pengiriman tetap memakai jalur manual yang berlaku.')
            if any(r.status!='perintah' for r in members) or any(D(str(i.berat_kg or 0))!=0 for i in initial):
                raise Konflik('Muatan sudah dicatat tanpa ID siklus. Selesaikan draf lama secara manual; jangan membentuk siklus pengganti.')
        expected=data.get('siklus_sebelumnya')
        if (str(latest.id) if latest else None)!=(str(expected) if expected else None):
            raise Konflik('Siklus terakhir berubah. Periksa sebelum memulai siklus fisik baru.')
        row=SiklusTimbang(id=uuid4(),company_id=company(),perintah_id=rec.id,
            versi=0,urutan=latest.urutan+1 if latest else 1,status='menunggu_muatan',dibuat_oleh=user.id)
        db.add(row);await db.flush();return row
    return await command(db,user,'mulai',data,apply,simpan=simpan)

async def konfirmasi_muatan(db,user,cid,data,*,simpan=True):
    # Decimal spelling is not a new actual load (10000 == 10000.000).
    data={**data,'muatan':[{**r,'berat_kg':decimal_text(r['berat_kg'])} for r in data['muatan']]}
    async def apply():
        row=await cycle(db,cid)
        current=await view(db,row,user)
        if row.versi!=data['versi_sumber'] or not hmac.compare_digest(current['preview_simpan'],data['preview_simpan']):
            raise Konflik('Preview muatan atau versi siklus berubah. Baca dan konfirmasi ulang.')
        if not current['aktual_siap']:raise Konflik('Tambahan perintah belum menjadi catatan barang dimuat yang dikonfirmasi.')
        members,items=await live(db,row);lookup={i.id:i for i in items};rows=data['muatan']
        if not rows or len({r['item_id'] for r in rows})!=len(rows):raise Konflik('Alokasi item wajib ada dan tidak boleh ganda.')
        others=list(await db.scalars(select(SiklusTimbang).where(SiklusTimbang.company_id==company(),SiklusTimbang.id!=row.id,SiklusTimbang.perintah_id.in_([r.id for r in members]))))
        used={}
        for other in others:
            for it in (other.sumber or {}).get('muatan',[]):used[it['item_id']]=used.get(it['item_id'],D(0))+D(it['berat_kg'])
        output=[]
        for requested in rows:
            item=lookup.get(requested['item_id'])
            if not item or item.item_type!='finished_goods':raise Konflik('Irisan ini hanya beras kemasan reguler dari item pengiriman yang sah; gunakan jalur manual untuk jenis lain.')
            kg=D(str(requested['berat_kg']));bags=requested['jumlah_karung']
            total=D(str(item.berat_kg or 0));total_bags=item.jumlah_karung or 0
            if not kg.is_finite() or kg<=0 or type(bags) is not int or bags<=0 or not total_bags or abs(kg-D(bags)*total/D(total_bags))>D('.000001'):
                raise Konflik('Bobot dan karung alokasi tidak sesuai acuan normatif item yang tercatat dimuat.')
            if kg+used.get(item.id,D(0))>total:raise Konflik('Catatan item dimuat sudah dialokasikan pada siklus lain.')
            sku=await db.get(ProductSku,item.product_sku_id)
            output.append(dict(item_id=item.id,perintah_id=item.outgoing_record_id,jenis_kode='BERAS',
                berat_kg=decimal_text(kg),jumlah_karung=bags,sku_id=item.product_sku_id,std_id=item.rice_quality_standard_id,
                merek_produk_id=sku.brand_id,packaging_material_id=sku.packaging_material_id,package_size_id=sku.package_size_id))
        source=dict(contract=2,company_id=company(),siklus_id=str(row.id),perintah_id=row.perintah_id,
            kiriman_id=(await anchor(db,row.perintah_id)).kiriman_id,nomor_polisi=(await anchor(db,row.perintah_id)).no_polisi,penerima=[dict(perintah_id=m.id,kode_perintah=m.kode,pelanggan_id=m.pelanggan_id,pelanggan=m.nama_pembeli) for m in members],muatan=sorted(output,key=lambda r:r['item_id']),otoritas_tara='teraflow_tersimpan')
        fingerprint=digest(source)
        row.sidik_konteks=current['sidik_konteks']
        if fingerprint!=row.sidik_sumber:
            row.versi+=1;row.sidik_sumber=fingerprint;row.sumber=source
            row.status='menunggu_sinkronisasi' if row.tiket_id else 'menunggu_tiket'
        return row
    return await command(db,user,'konfirmasi_muatan',{**data,'siklus_id':str(cid)},apply,simpan=simpan)

async def tautkan(db,user,cid,data):
    async def apply():
        row=await cycle(db,cid)
        if row.versi!=data['versi_sumber']:raise Konflik('Versi sumber berubah.')
        tid=data['tiket_id']
        if row.tiket_id not in (None,tid):raise Konflik('Siklus ini sudah mempunyai tiket kanonis; koreksi tidak boleh menggantinya.')
        raw=(await db.execute(text('SELECT to_jsonb(t) FROM timbangan_transaksi t WHERE id=:id FOR UPDATE'),{'id':tid})).scalar_one_or_none()
        if not raw or raw.get('arah')!='KELUAR' or raw.get('status_transaksi')!='AKTIF' or raw.get('kunci_kiriman')!=str(row.id):
            raise Konflik('Tiket tidak membawa identitas siklus resmi yang sama. Tanpa ID gunakan pemeriksaan manual, bukan pencocokan implisit.')
        legacy=await db.scalar(select(OutgoingRecord.id).where(OutgoingRecord.timbangan_transaksi_id==tid,OutgoingRecord.status!='batal').limit(1))
        if legacy:raise Konflik('Tiket sudah mempunyai tautan pengiriman manual. Jangan mengambil alih atau mengisi ulang identitas histori.')
        other=await db.scalar(select(SiklusTimbang.id).where(SiklusTimbang.company_id==company(),SiklusTimbang.tiket_id==tid,SiklusTimbang.id!=row.id))
        if other:raise Konflik('Tiket sudah terikat siklus lain.')
        row.tiket_id=tid;row.status='menunggu_sinkronisasi' if row.sumber else 'menunggu_muatan'
        return row
    return await command(db,user,'tautkan',{**data,'siklus_id':str(cid)},apply)

async def baca(db,user,cid,*,internal_actor=False):
    if not internal_actor:await izin(user,'baca')
    elif not user or user.status!='aktif':raise Dilarang('Aktor aktif wajib tersedia.')
    row=await cycle(db,cid);return await view(db,row,user)

async def konfirmasi_sinkron(db,user,cid,data):
    async def apply():
        row=await cycle(db,cid)
        current=await view(db,row,user)
        if not current['muatan_siklus_sah'] or not row.sumber:raise Konflik('Catatan barang dimuat belum sah untuk siklus ini.')
        if row.tiket_id!=data['tiket_id'] or row.versi!=data['versi_sumber'] or row.sidik_sumber!=data['sidik_sumber']:
            raise Konflik('Identitas tiket atau versi sumber berubah.')
        # Urutan kunci lokal: pagar muat PadiFlow -> siklus -> tiket. Tidak ada HTTP di sini.
        if db.get_bind().dialect.name=='postgresql':await db.execute(text("SET LOCAL lock_timeout='1500ms'"))
        await db.execute(text('SELECT id FROM timbangan_transaksi WHERE id=:id FOR UPDATE'),{'id':row.tiket_id})
        version,raw=await frame_tiket(db,row.tiket_id)
        if version!=data['versi_tiket']:raise Konflik('Versi tiket timbang berubah sejak preview.')
        stored=(raw or {}).get('pengiriman_snapshot') or {}
        if not isinstance(stored,dict) or stored.get('siklus_id')!=str(row.id) or stored.get('sidik_sumber')!=row.sidik_sumber or stored.get('versi_sumber')!=row.versi:
            raise Konflik('TeraFlow belum menyimpan identitas dan versi acuan siklus yang sama.')
        if raw.get('arah')!='KELUAR' or raw.get('status_transaksi')!='AKTIF' or raw.get('status_tiket')!='SELESAI':raise Konflik('Tiket belum selesai timbang yang sah.')
        try:bk.periksa_angka_otomatis(raw,sum(D(i['berat_kg']) for i in row.sumber['muatan']))
        except bk.BarangKeluarError as exc:raise Konflik(str(exc)) from exc
        row.status='selaras';row.versi_tiket=version
        return row
    return await command(db,user,'konfirmasi_sinkron',{**data,'siklus_id':str(cid)},apply,internal_actor=True)
