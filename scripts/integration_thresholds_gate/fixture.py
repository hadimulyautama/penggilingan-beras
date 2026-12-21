"""Synthetic factory and image smoke; never a production authorization issuer."""
import asyncio,hashlib,importlib.metadata,json,os,re,sys
from pathlib import Path
from uuid import UUID,uuid4
from decimal import Decimal as D
Q=Path('/out');OP=sys.argv[1]
if OP=='inspect':
 m=json.loads(Path('/qa/source-manifest.json').read_text());report={'passed':False,'phase':'image_identity'}
 try:
  assert tuple(sys.version_info[:3])==(3,11,18),'PYTHON_PATCH'
  assert Path('/app/KOMIT').read_text()==os.environ['PF_GATE_HEAD'],'CODE_COMMIT'
  for row in m['files']:
   p=row['path']
   if p.startswith(('app/','hmu_core/','hmu_identitas/','hmu_tampilan/','hmu_dokumen/','migrations/')) or p in ('requirements.txt','alembic.ini','scripts/portal_pelanggan.py','scripts/hubungkan_perusahaan_lama.py','scripts/tetapkan_ruang_perusahaan.py'):
    assert hashlib.sha256((Path('/app')/p).read_bytes()).hexdigest()==row['sha256'],'IMAGE_SOURCE'
  report['binaries']={name:hashlib.sha256((Path('/app/bin')/name).read_bytes()).hexdigest() for name in ['padiflow-pelanggan-reader','padiflow-riwayat-navigasi','padiflow-jeda-kondisi','padiflow-return-out-local','padiflow-ticket-threshold-settings','padiflow-ticket-process-requirement']}
  assert all(os.access(Path('/app/bin')/name,os.X_OK) for name in report['binaries'])
  for line in Path('/app/requirements.txt').read_text().splitlines():
   line=line.split('#',1)[0].strip()
   if '==' in line:
    name,pin=line.split('==',1);name=name.split('[',1)[0];assert importlib.metadata.version(name)==pin,'PACKAGE_PIN'
  report.update(passed=True,python='3.11.18',commit=os.environ['PF_GATE_HEAD'])
 except Exception as error:report.update(error_type=type(error).__name__,error_code=str(error) if isinstance(error,AssertionError) and re.fullmatch(r'[A-Z_]{1,64}',str(error)) else 'IMAGE_IDENTITY_FAILED')
 (Q/'inspect.json').write_text(json.dumps(report));raise SystemExit(0 if report['passed'] else 1)
from sqlalchemy import select,text
from app.database import SessionLocal,engine,now_local
from app.models import User,Warehouse,ProduksiAkun
from app.services.seed import seed_master
from hmu_core import Perusahaan,ProdukAplikasiPerusahaan as CP,IntegrasiProdukPerusahaan as CI,KeanggotaanPerusahaan as M,AksesProdukAnggota as UP,LokasiPabrik,PenempatanGudang
from hmu_identitas.sandi import hash_sandi
from hmu_identitas.ruang_data import RuangData,pasang_pagar
from hmu_identitas import peran as P
CO=int(os.environ['QA_COMPANY']);RID=str(UUID(os.environ['QA_ROOM_HINT']));PASSWORD='QA-Synthetic-Settings-Only-91!'
TABLES=['outgoing_records','outgoing_items','byproduct_stock','finished_goods_stock','retur_rincian','customer_returns','customer_return_items','return_in_local_intent','retur_pemeriksaan_log','retur_supplier','retur_supplier_items','retur_supplier_keluar','peristiwa','ticket_process_policy_snapshot','retur_supplier_threshold_snapshot','timbangan_transaksi']
async def fingerprint():
 result={}
 async with SessionLocal() as db:
  for table in TABLES:
   payload=await db.scalar(text('SELECT coalesce(json_agg(row_to_json(t) ORDER BY row_to_json(t)::text)::text,\'[]\') FROM '+table+' t'))
   result[table]=hashlib.sha256(payload.encode()).hexdigest()
 return result
async def prepare():
  await seed_master()
  async with SessionLocal() as db:
   admin=User(nama='QA Settings Admin',role=P.ADMIN,status='aktif');operator=User(nama='QA Settings Operator',role=P.OPERATOR,status='aktif');db.add_all([admin,operator,Perusahaan(id=CO,kode='qa-settings-'+str(CO),nama='QA Synthetic Settings',aktif=True)]);await db.flush()
   db.add_all([CP(company_id=CO,produk='padiflow',aktif=True,warisan=False),CP(company_id=CO,produk='teraflow',aktif=True,warisan=False),CI(company_id=CO,kode='padiflow_teraflow',aktif=True)])
   for u in [admin,operator]:db.add(M(company_id=CO,user_id=u.id,peran=u.role,aktif=True))
   await db.flush()
   for u,n in [(admin,'qa-settings-admin'),(operator,'qa-settings-operator')]:
    db.add(UP(company_id=CO,user_id=u.id,produk='padiflow',aktif=True,peran=u.role))
    db.add(ProduksiAkun(user_id=u.id,username=n,password_hash=hash_sandi(PASSWORD),status='aktif',token_version=1,harus_ganti_sandi=False))
   site=LokasiPabrik(company_id=CO,kode='qa-settings',nama='QA Synthetic Settings');db.add(site);await db.flush()
   for w in await db.scalars(select(Warehouse)):db.add(PenempatanGudang(warehouse_id=w.id,company_id=CO,lokasi_pabrik_id=site.id))
   await db.execute(text("INSERT INTO setelan_pabrik(kunci,nilai) VALUES('organisasi_perusahaan_lama',:v)"),{'v':json.dumps({'company_id':CO})});await db.flush()
   from app.services import ruang_perusahaan as issuer
   scope=RuangData(CO,RID);preview=await issuer.pratinjau(db,scope);await issuer.terapkan(db,scope,bukti=preview['bukti'],nama_persis=preview['nama'],alasan='Synthetic settings fixture scope')
   uid=admin.id;await db.commit()
  os.environ.update(HMU_COMPANY_ID=str(CO),HMU_RUANG_DATA=RID,HMU_SESI_LAMA_SAMPAI='0',PADIFLOW_TICKET_THRESHOLDS='1')
  pasang_pagar(engine,wajib=True)
  from app.services import barang_keluar as bk,ticket_process_policy as policy,ticket_threshold_settings_host as config
  from app.models import Pelanggan,ByproductStock,OutgoingRecord,OutgoingItem
  from app.database import now_local
  from hmu_core import AksesLokasiAnggota
  from decimal import Decimal as D
  async with SessionLocal() as db:
   wh=await db.scalar(select(Warehouse.id).where(Warehouse.kode_fungsi=='g2'))
   op=await db.get(User,operator.id);op.default_warehouse_id=wh
   member=await db.scalar(select(M).where(M.user_id==operator.id,M.company_id==CO))
   db.add(AksesLokasiAnggota(keanggotaan_id=member.id,lokasi_pabrik_id=site.id,company_id=CO,semua_gudang=True))
   pids=[]
   for i in range(2):
    p=Pelanggan(nama_pelanggan='QA Shipping Customer '+str(i),status='aktif',kledo_contact_id=800001+i);db.add(p);await db.flush();pids.append(p.id)
   db.add(ByproductStock(warehouse_id=wh,jenis_produk='bekatul',source_type='polishing',berat_kg=D('100000'),tanggal=now_local().date(),waktu=now_local(),input_by=uid))
   await db.commit()
  # Construct the original shipment through the same stock writer, in explicit Standalone mode.
  async with SessionLocal() as db:
   mode=await db.get(CI,(CO,'padiflow_teraflow'));mode.aktif=False;await db.commit()
  async with SessionLocal() as db:
   groups=await bk.buat_kiriman(db,user=await db.get(User,uid),kelompok=[(pids[0],[bk.BarisPerintah(tipe='byproduct_curah',jenis='bekatul',berat_kg=50000)])]);oid=groups[0].rec.id
  async with SessionLocal() as db:await bk.muat_semua(db,user=await db.get(User,operator.id),rec_id=oid)
  async with SessionLocal() as db:
   await bk.verifikasi(db,user=await db.get(User,uid),rec_id=oid);iid=await db.scalar(select(OutgoingItem.id).where(OutgoingItem.outgoing_record_id==oid))
  async with SessionLocal() as db:
   mode=await db.get(CI,(CO,'padiflow_teraflow'));mode.aktif=True;await db.commit()
  from app.models import Supplier,FinishedGoodsStock,ProductSku,PackagingMaterial,PackageSize,KemasanTara
  async with SessionLocal() as db:
   supplier=Supplier(nama_supplier='QA Synthetic Supplier');db.add(supplier);await db.flush()
   material=PackagingMaterial(kode='qa_gate_sack',nama='QA synthetic sack',aktif=True);db.add(material);await db.flush()
   size=await db.scalar(select(PackageSize.id).where(PackageSize.ukuran_kg==50))
   if size is None:
    item=PackageSize(ukuran_kg=50,aktif=True);db.add(item);await db.flush();size=item.id
   sku=ProductSku(kategori='beras_putih',aktif=True,packaging_material_id=material.id,package_size_id=size);db.add(sku);await db.flush()
   db.add(KemasanTara(packaging_material_id=material.id,package_size_id=size,tara_per_karung_kg=D('.1')))
   tid=await db.scalar(text("INSERT INTO timbangan_transaksi(kode,tanggal,arah,jenis_kode,cara_timbang,supplier_id,timbang1_kg,timbang2_kg,netto_timbangan_kg,total_tara_kg,berat_barang_kg,jumlah_karung,timbang1_waktu,timbang2_waktu,status_tiket,status_transaksi) VALUES('QA-INPUT-SOURCE',CURRENT_DATE,'MASUK','BERAS_MASUK','DUA_KALI',:sid,5000,4000,1000,2,998,20,NOW(),NOW(),'SELESAI','AKTIF') RETURNING id"),{'sid':supplier.id})
   stock=FinishedGoodsStock(product_sku_id=sku.id,source_type='timbangan',source_id=tid,jumlah_karung=20,berat_total_kg=D('998'),warehouse_id=wh,input_by=uid,waktu=now_local());db.add(stock);await db.flush();fid=stock.id;await db.commit()
  (Q/'context.json').write_text(json.dumps(dict(company=CO,ruang_id=RID,oid=oid,iid=iid,uid=uid,tid=tid,fid=fid)))
  (Q/'before-ui.json').write_text(json.dumps(await fingerprint()))
async def smoke():
 from app.services import retur_pengajuan as r,retur_penerimaan as receive,retur_supplier as rs,retur_supplier_selesai as finish
 from app.models import CustomerReturn,ByproductStock
 from app.models.retur_supplier import ReturSupplierItem
 ctx=json.loads((Q/'context.json').read_text());key=str(uuid4())
 async with SessionLocal() as db:
  request=await r.simpan(db,pengiriman_id=ctx['oid'],tiket_id=None,jumlah={ctx['iid']:'249.50'},pelaku_id=ctx['uid'],intent_id=key)
  receipt=await receive.periksa_dan_terima(db,request.id);assert receipt is not None and receipt.berat_rincian_kg==D('249.50')
  assert all(getattr(receipt,n) is None for n in ['timbangan_transaksi_id','kode_tiket','timbang1_kg','timbang2_kg','berat_tiket_kg','selisih_kg'])
  values=dict(request_id=request.id,receipt_id=receipt.id,intent=key)
  await db.commit()
 async with SessionLocal() as db:
  actor=await db.get(User,ctx['uid']);rows=[dict(kunci='beras:'+str(ctx['fid']),jumlah='5')]
  preview=await rs.periksa(db,ctx['tid'],actor,rows,'QA synthetic source return','')
  rec=await rs.simpan(db,user=actor,tid=ctx['tid'],jumlah=rows,alasan=preview['alasan'],catatan=preview['catatan'],kunci=uuid4().hex,dasar=preview['dasar'])
  await db.commit();values['return_out_id']=rec.id
 async with SessionLocal() as db:
  actor=await db.get(User,ctx['uid']);item=await db.scalar(select(ReturSupplierItem).where(ReturSupplierItem.retur_supplier_id==values['return_out_id']))
  preview=await finish.periksa(db,identitas=values['return_out_id'],user=actor,jumlah=[dict(item_id=item.id,jumlah='5')]);assert preview['status']=='terverifikasi_lokal'
  event=await finish.catat_keluar(db,identitas=values['return_out_id'],user=actor,dasar=preview['dasar'],konfirmasi=True);values.update(return_out_event=event.peristiwa_id,return_out_basis=preview['dasar']);await db.commit()
 (Q/'smoke.json').write_text(json.dumps(values));(Q/'after-smoke.json').write_text(json.dumps(await fingerprint()))
async def replay():
 from app.services import retur_pengajuan as r,retur_penerimaan as receive,retur_supplier_selesai as finish
 ctx=json.loads((Q/'context.json').read_text());v=json.loads((Q/'smoke.json').read_text())
 async with SessionLocal() as db:
  request=await r.simpan(db,pengiriman_id=ctx['oid'],tiket_id=None,jumlah={ctx['iid']:'249.50'},pelaku_id=ctx['uid'],intent_id=v['intent'])
  receipt=await receive.periksa_dan_terima(db,request.id);assert (request.id,receipt.id)==(v['request_id'],v['receipt_id']);await db.commit()
 async with SessionLocal() as db:
  event=await finish.catat_keluar(db,identitas=v['return_out_id'],user=await db.get(User,ctx['uid']),dasar=v['return_out_basis'],konfirmasi=True);assert event.peristiwa_id==v['return_out_event'];await db.commit()
 async with SessionLocal() as db:
  try:await r.simpan(db,pengiriman_id=ctx['oid'],tiket_id=None,jumlah={ctx['iid']:'1'},pelaku_id=ctx['uid'],intent_id=str(uuid4()))
  except ValueError:await db.rollback()
  else:raise AssertionError('FLAG_OFF_ALLOWED_NEW_WRITE')
 assert await fingerprint()==json.loads((Q/'after-smoke.json').read_text()),'REPLAY_MUTATION'
async def check():
 assert await fingerprint()==json.loads((Q/'before-ui.json').read_text()),'REJECTED_UI_MUTATION'
async def main():
 result={'phase':OP,'company':CO,'passed':False}
 try:
  assert OP in ('prepare','check','smoke','replay')
  if OP!='prepare':pasang_pagar(engine,wajib=True)
  await globals()[OP]();result['passed']=True
 except Exception as error:result.update(error_type=type(error).__name__,error_code=str(error) if isinstance(error,AssertionError) and re.fullmatch(r'[A-Z_]{1,64}',str(error)) else 'FIXTURE_STEP_FAILED')
 finally:
  await engine.dispose();(Q/(OP+'-result.json')).write_text(json.dumps(result));print(json.dumps(result))
 return 0 if result['passed'] else 1
raise SystemExit(asyncio.run(main()))
