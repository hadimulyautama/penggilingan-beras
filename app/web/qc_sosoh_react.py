"""Presentation-only view v1 of an already authorized QC snapshot.

No SQL, business calculation, permission grant or writer. Native HTML remains
complete when disabled, unsupported, too large or JavaScript is unavailable.
"""
import json,os

MAX_SEED=2*1024*1024

def aktif():return os.environ.get('PADIFLOW_QC_SOSOH_REACT','1')=='1'

def siapkan(request,nama,context):
    if (not aktif() or request.method!='GET' or nama!='qc_sosoh_riwayat.html'
            or not request.url.path.startswith('/riwayat-qc/beras-hasil-sosoh/')
            or 'qc_sosoh' not in context):return
    from app.web.portal.scope import is_customer_read
    if is_customer_read(request):return
    from app.web.tampilan import templates
    try:
        data=context['qc_sosoh'];code=context['qc_kode'];stamp=context['PINDAH_KONTEKS']
        account=context.get('akun');edit=bool(account and account.is_admin and context.get('MUTU_AKTIF'))
        clock=templates.env.filters['jam']
        fmt=lambda n:('%.2f'%n).replace('.',',')
        seeds={k:dict(contract=1,kind=k,kode=code,context=stamp,rows=[]) for k in ('hasil','sesi','sampel')}
        for row in data['hasil']:
            seeds['hasil']['rows'].append(dict(jenis=data['jenis_label'][row['jenis']],berat=fmt(row['berat_kg'])+' kg' if row['berat_kg'] is not None else 'Belum dicatat',sesi=', '.join(map(str,row['sesi'])) if row['sesi'] else 'Belum ada sampel'))
        for row in data['sesi']:
            boundary=row['batas_akhir']
            seeds['sesi']['rows'].append(dict(judul=f"Sesi {row['nomor']} · {data['jenis_label'][row['jenis']]}",waktu=clock(row['estimasi_mulai'],'%d/%m/%Y %H:%M')+'–'+clock(row['estimasi_sampai'],'%d/%m/%Y %H:%M'),teramati='Sampel teramati '+clock(row['teramati_mulai'],'%H:%M')+'–'+clock(row['teramati_sampai'],'%H:%M')+'.',pergantian=('Pergantian di antara '+clock(boundary[0],'%d/%m %H:%M')+' dan '+clock(boundary[1],'%d/%m %H:%M')+'.') if boundary else None,durasi=('%.1f'%(row['durasi_detik']/60)).replace('.',',')+' menit',berat='≈ '+fmt(row['berat_estimasi_kg'])+' kg · estimasi' if row['berat_estimasi_kg'] is not None else 'Belum dipetakan ke hasil timbang',sampel=', '.join('#'+str(q.id) for q in row['sampel']),rata=' · '.join(label+' '+fmt(value)+unit+f' ({count} QC)' for label,value,count,unit in row['rata']) if row['rata'] else 'Menunggu hasil QC'))
        for row in data['sampel']:
            q=row['q'];allocation=row['alokasi'];cancelled=q.dibatalkan_pada is not None
            mapping='Dikeluarkan dari pemetaan' if cancelled else 'Sesi '+str(row['sesi'])+(' · ≈ '+fmt(allocation['berat_estimasi_kg'])+' kg' if allocation else ' · Menunggu hasil timbang')
            seeds['sampel']['rows'].append(dict(id=q.id,jenis=data['jenis_label'][q.jenis],kode_jenis=q.jenis,pengambil=str(row['pengambil']),waktu=clock(q.waktu_sampel,'%d/%m/%Y %H:%M'),nilai=row['nilai'],batal=cancelled,alasan=str(q.alasan_batal) if cancelled else None,hasil=clock(q.hasil_pada,'%d/%m/%Y %H:%M') if q.hasil_pada else None,pemeriksa=str(row['pemeriksa']) if q.hasil_pada else None,lengkapi=edit and not cancelled and not q.hasil_pada,boleh_batal=edit and not cancelled,pemetaan=mapping,pemetaan_waktu=(clock(allocation['estimasi_mulai'],'%d/%m %H:%M')+'–'+clock(allocation['estimasi_sampai'],'%d/%m %H:%M')) if allocation and not cancelled else None))
        if len(json.dumps(seeds,ensure_ascii=False,allow_nan=False).encode())>MAX_SEED:
            request.state.qc_react_reason='SEED_LIMIT';return
        context['QC_REACT_SEEDS']=seeds;request.state.qc_react_reason='READY'
    except (KeyError,ValueError,TypeError,AttributeError,ArithmeticError):
        request.state.qc_react_reason='UNSUPPORTED_VIEW'
