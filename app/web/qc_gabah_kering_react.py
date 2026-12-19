"""Typed display only; no SQL, mean recalculation or write controls."""
import json,os
MAX_SEED=2*1024*1024
def aktif():return os.environ.get('PADIFLOW_QC_GABAH_KERING_REACT','1')=='1'
def siapkan(request,name,ctx):
 from app.web.portal.scope import is_customer_read
 if not aktif() or request.method!='GET' or name!='riwayat_qc_detail.html' or ctx.get('jenis')!='gabah-kering' or is_customer_read(request):return
 from app.web.tampilan import templates
 from app.web.qc_warna import warna,PALET
 try:
  k=ctx['k'];d=ctx['qc_detail'];clock=templates.env.filters['jam'];n=len(k['rounds']);last=k['rounds'][-1]
  def stamp(r):return clock(r['waktu'],'%d/%m/%Y · %H:%M') if r['waktu'] else 'Waktu tidak tercatat'
  def fields(r):
   values=[]
   for label,value in r['detail']:
    if label=='Kadar air' and r['bacaan_gabah']:
     values.extend(dict(label=f'Kadar air {i}',value=str(v).replace('.',',')+'%' if v is not None else 'Belum diketahui',style=None) for i,v in enumerate(r['bacaan_gabah'],1));continue
    tone=warna(label,value);style=None
    if tone:
     bg,fg=PALET[tone];style=dict(backgroundColor=bg,color=fg,printColorAdjust='exact',WebkitPrintColorAdjust='exact')
    values.append(dict(label=label,value=value.replace('.',',') if label in ('Kadar air','Broken','Susut','Penyusutan') else str(value),style=style))
   return values
  mean=('%.2f'%d['air']).replace('.',',')+'%' if d['air'] is not None else 'Belum diketahui'
  seed=dict(contract=1,kode=k['ref'],context=ctx['PINDAH_KONTEKS'],count=n,reading_count=2*n,current=ctx['qc_nomor'],mean=mean,status='Ditutup lebih awal' if d['ditutup'] else 'Lengkap 5/5' if n>=5 else 'Pemeriksaan masih berjalan',caution=bool(d['ditutup'] or n<5),last_fields=fields(last),last=dict(number='QC '+str(last['nomor']) if last['nomor'] else 'Catatan lama',time=stamp(last),author=next((str(v) for l,v in last['detail'] if l=='Pencatat'),'Tidak tercatat')),rounds=[dict(position=i,title='QC '+str(r['nomor']) if r['nomor'] else 'Hasil QC terbaru',time=stamp(r),fields=fields(r)) for i,r in enumerate(k['rounds'],1)],origin=[dict(label=l,value=v,style=None) for l,v in [('Batch / proses',k['ref']),('Jenis QC',ctx['qc_kategori']),('Asal / pemilik',k['asal'] or 'Tidak tercatat'),('Kepemilikan','Titipan jasa' if d['titipan'] else 'Pabrik'),('Gudang',d['gudang']),('Nomor polisi',k['plat'] or 'Tidak tercatat'),('Jumlah pencatatan',f'{n} putaran'),('Pemeriksaan terakhir',stamp(last))]],source=d['sumber'],closed=[dict(label=l,value=v,style=None) for l,v in [('Waktu penutupan',clock(d['ditutup'],'%d/%m/%Y · %H:%M')),('Petugas',d['penutup'] or 'Tidak tercatat'),('Alasan',d['alasan'] or 'Tidak tercatat')]] if d['ditutup'] else None,links={x:ctx['qc_halaman'](tab=x) for x in ('putaran','perhitungan','asal')})
  if len(json.dumps(seed,ensure_ascii=False,allow_nan=False).encode())>MAX_SEED:return
  ctx['QC_DRY_SEED']=seed
 except (KeyError,ValueError,TypeError,AttributeError,ArithmeticError):return
