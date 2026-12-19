"""Rust-only estimate of one complete authorized snapshot; all-or-Native fallback.

The cutoff is chosen at the same point as #179, after reading the snapshot.
This adapter formats existing presentation objects. It never saves or rereads DB.
"""
import base64,hashlib,hmac,json,math,os,time
from datetime import datetime
from decimal import Decimal,InvalidOperation
import httpx
from app.services import qc_sosoh as native,spesifikasi_beras as rice
from app.web import pelanggan_rust as reader
from app.web.qc_sosoh_detail_contract import SOURCE
FIELDS=tuple(native.ANGKA)
MAX_INPUT=1_048_576
MAX_RESPONSE=8*1024*1024

def b64(raw):return base64.urlsafe_b64encode(raw).decode().rstrip('=')
def payload(parent,samples,outputs,pauses,cutoff):
    return dict(contract=1,source=SOURCE,process_id=parent.id,kode=parent.kode_proses,
                mulai=parent.waktu_mulai.isoformat() if parent.waktu_mulai else None,sampai=cutoff.isoformat(),
                catalog=list(rice._nama.get().items()),
                samples=[dict(id=q.id,jenis=q.jenis,waktu=q.waktu_sampel.isoformat(),cancelled=q.dibatalkan_pada is not None,
                              has_result=q.hasil_pada is not None,lab=[str(getattr(q,k)) if getattr(q,k) is not None else None for k in FIELDS]) for q in samples],
                outputs=[dict(jenis=r.jenis,waktu=r.waktu_update.isoformat(),kg=str(r.berat_kg)) for r in outputs],
                pauses=[(j.mulai.isoformat(),(j.selesai or cutoff).isoformat()) for j in pauses])

def decode(raw,parent,labels,samples,outputs,names,pauses,cutoff,fingerprint):
    def require(ok):
        if not ok:raise ValueError('QC estimate contract')
    def keys(v,expected):require(isinstance(v,dict) and set(v)==set(expected.split()))
    def integer(v):require(type(v) is int);return v
    def stamp(v):
        require(isinstance(v,str));d=datetime.fromisoformat(v.replace('Z','+00:00'));require(d.tzinfo is not None);return d
    def number(v):
        require(isinstance(v,str) and len(v)<=100);n=Decimal(v);require(n.is_finite() and n.as_tuple().exponent==-2);return n
    keys(raw,'contract source process_id kode sampai input_fingerprint projection')
    require(type(raw['contract']) is int and raw['contract']==1 and raw['source']==SOURCE and integer(raw['process_id'])==parent.id and raw['kode']==parent.kode_proses and raw['sampai']==cutoff.isoformat() and raw['input_fingerprint']==fingerprint)
    data=raw['projection'];keys(data,'sesi hasil alokasi belum_dipetakan catatan')
    require(all(isinstance(data[k],list) for k in data))
    active=sorted((q for q in samples if q.dibatalkan_pada is None),key=lambda q:(q.waktu_sampel,q.id))
    groups=[];intervals=sorted((j.mulai,j.selesai or cutoff) for j in pauses)
    for q in active:
        split=groups and any(groups[-1][-1].waktu_sampel<a<b<=q.waktu_sampel for a,b in reversed(intervals))
        if not groups or groups[-1][-1].jenis!=q.jenis or split:groups.append([])
        groups[-1].append(q)
    require(len(groups)==len(data['sesi']))
    sessions=[]
    for i,(qs,s) in enumerate(zip(groups,data['sesi'])):
        keys(s,'nomor jenis sample_ids teramati_mulai teramati_sampai estimasi_mulai estimasi_sampai durasi_detik berat_estimasi_kg rata batas_awal batas_akhir')
        require(integer(s['nomor'])==i+1 and s['jenis']==qs[0].jenis and isinstance(s['sample_ids'],list) and all(type(x) is int for x in s['sample_ids']) and s['sample_ids']==[q.id for q in qs])
        times=dict(teramati_mulai=qs[0].waktu_sampel,teramati_sampai=qs[-1].waktu_sampel,estimasi_mulai=qs[0].waktu_sampel,estimasi_sampai=groups[i+1][0].waktu_sampel if i+1<len(groups) else cutoff)
        require(all(stamp(s[k])==v for k,v in times.items()))
        for k,expected in [('batas_awal',(groups[i-1][-1].waktu_sampel,qs[0].waktu_sampel) if i else None),('batas_akhir',(qs[-1].waktu_sampel,groups[i+1][0].waktu_sampel) if i+1<len(groups) else None)]:
            require(s[k] is None if expected is None else isinstance(s[k],list) and len(s[k])==2 and tuple(map(stamp,s[k]))==expected)
        duration=s['durasi_detik'];require(type(duration) in (int,float) and math.isfinite(duration) and duration>=0)
        weight=number(s['berat_estimasi_kg']) if s['berat_estimasi_kg'] is not None else None
        require(isinstance(s['rata'],list));averages=[]
        expected_fields=[k for k in FIELDS if any(q.hasil_pada is not None and getattr(q,k) is not None for q in qs)]
        require(len(expected_fields)==len(s['rata']))
        for k,a in zip(expected_fields,s['rata']):
            keys(a,'component value count');value=number(a['value']);count=sum(q.hasil_pada is not None and getattr(q,k) is not None for q in qs)
            require(a['component']==k and integer(a['count'])==count and 0<=value<=(100 if k in native.PERSEN else native.BATAS_ANGKA))
            averages.append((native.ANGKA[k],value,count,'%' if k in native.PERSEN else ''))
        sessions.append(dict(nomor=i+1,jenis=qs[0].jenis,sampel=qs,**times,durasi_detik=duration,berat_estimasi_kg=weight,rata=averages,batas_awal=(groups[i-1][-1].waktu_sampel,qs[0].waktu_sampel) if i else None,batas_akhir=(qs[-1].waktu_sampel,groups[i+1][0].waktu_sampel) if i+1<len(groups) else None))
    # Cheap conservation guards; the weighted allocation and averages are Rust's.
    recognized={**native.JENIS,**{r.jenis:native.label_jenis(r.jenis) for r in [*active,*outputs] if rice.adalah_spek(r.jenis)}}
    totals={}
    for r in outputs:
        if r.jenis in recognized:totals[r.jenis]=totals.get(r.jenis,Decimal(0))+Decimal(str(r.berat_kg or 0)).quantize(Decimal('.01'))
    kinds=[k for k in recognized if any(s['jenis']==k for s in sessions) or totals.get(k,0)]
    require(len(kinds)==len(data['hasil']));recap=[]
    for k,h in zip(kinds,data['hasil']):
        keys(h,'jenis berat_kg sesi belum_dipetakan_kg');ss=[s for s in sessions if s['jenis']==k]
        weight=number(h['berat_kg']) if h['berat_kg'] is not None else None
        missing=number(h['belum_dipetakan_kg'])
        require(h['jenis']==k and isinstance(h['sesi'],list) and all(type(x) is int for x in h['sesi']) and h['sesi']==[s['nomor'] for s in ss] and weight==totals.get(k) and missing==totals.get(k,Decimal(0))-sum((s['berat_estimasi_kg'] or 0 for s in ss),Decimal(0)))
        recap.append(dict(jenis=k,berat_kg=weight,sesi=h['sesi'],belum_dipetakan_kg=missing))
    # Keep the same datetime objects/zones used by Native presentation, including
    # a local-zone live cutoff. Rust timestamps must match these exact bounds.
    allocation_bounds={}
    for s in sessions:
        qs=s['sampel'];bounds=[s['estimasi_mulai'],*[a.waktu_sampel+(b.waktu_sampel-a.waktu_sampel)/2 for a,b in zip(qs,qs[1:])],s['estimasi_sampai']]
        allocation_bounds.update({q.id:(bounds[i],bounds[i+1]) for i,q in enumerate(qs)})
    allocated={};sample_map={q.id:q for q in active}
    for a in data['alokasi']:
        keys(a,'id sesi berat_estimasi_kg estimasi_mulai estimasi_sampai');identity=integer(a['id']);index=integer(a['sesi'])
        require(identity in sample_map and identity not in allocated and 1<=index<=len(sessions));s=sessions[index-1];q=sample_map[identity]
        require(q in s['sampel'] and s['berat_estimasi_kg'] is not None and s['jenis'] in recognized)
        begin,end=allocation_bounds[identity];require(stamp(a['estimasi_mulai'])==begin and stamp(a['estimasi_sampai'])==end)
        allocated[identity]=dict(sesi=index,berat_estimasi_kg=number(a['berat_estimasi_kg']),estimasi_mulai=begin,estimasi_sampai=end)
    expected_ids={q.id for s in sessions if s['berat_estimasi_kg'] is not None and s['jenis'] in recognized for q in s['sampel']}
    require(set(allocated)==expected_ids)
    for s in sessions:
        if s['berat_estimasi_kg'] is not None and s['jenis'] in recognized:require(sum((allocated[q.id]['berat_estimasi_kg'] for q in s['sampel']),Decimal(0))==s['berat_estimasi_kg'])
    require(all(type(x) is int for x in data['belum_dipetakan']) and data['belum_dipetakan']==[q.id for q in active if q.id not in allocated])
    require(all(isinstance(x,str) and len(x)<=2048 for x in data['catatan']))
    session_ids={q.id:s['nomor'] for s in sessions for q in s['sampel']}
    return dict(sesi=sessions,hasil=recap,alokasi=allocated,belum_dipetakan=data['belum_dipetakan'],catatan=data['catatan'],
                sampel=[dict(q=q,nomor=i+1,nilai=native.ringkasan(q),pengambil=names.get(q.pengambil_id,'Tidak tercatat'),pemeriksa=names.get(q.pemeriksa_id,'Belum dicatat'),sesi=session_ids.get(q.id),alokasi=allocated.get(q.id)) for i,q in enumerate(samples)],
                sementara=parent.status!='selesai',jenis_label=labels,komponen=[dict(nama=k,label=native.label_komponen(k)) for k in FIELDS],menunggu=sum(q.hasil_pada is None for q in active))

async def project(request,claims,actor,parent,labels,samples,outputs,names,pauses,*,cutoff):
    request.state.qc_sosoh_estimate_reader='native'
    if os.environ.get('PADIFLOW_RUST_QC_ESTIMATE','1')=='1':
        try:
            value=payload(parent,samples,outputs,pauses,cutoff);encoded=json.dumps(value,separators=(',',':'),ensure_ascii=False).encode()
            if len(encoded)>MAX_INPUT:raise ValueError('QC estimate size')
            raw=b64(encoded);fingerprint=hashlib.sha256(raw.encode()).hexdigest();path='/qc-sosoh/estimasi#baca-v1:'+fingerprint
            proof=b64(json.dumps({**claims,'actor':actor,'exp':int(time.time())+2,'path':path,'contract':1,'ability':'qc-sosoh-estimasi:baca'},separators=(',',':')).encode())
            signature=b64(hmac.new(reader._KUNCI,proof.encode(),hashlib.sha256).digest())
            response=await reader._KLIEN.post('/api/v1/qc-sosoh-estimasi',json={'payload':raw},headers={'x-reader-proof':proof,'x-reader-signature':signature},follow_redirects=False,timeout=3)
            if response.status_code!=200 or len(response.content)>MAX_RESPONSE:raise ValueError('QC estimate unavailable')
            result=decode(response.json(),parent,labels,samples,outputs,names,pauses,cutoff,fingerprint)
            request.state.qc_sosoh_estimate_reader='laravel-rust'
            return result
        except (httpx.HTTPError,ValueError,TypeError,KeyError,OverflowError,AttributeError,ArithmeticError):pass
    return native.proyeksi_data(parent,labels,samples,outputs,names,pauses,sampai=cutoff)
