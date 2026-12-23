"""View projection only; authorization and writers remain in canonical handlers."""
from uuid import UUID
_FIELDS={
 'jenis': {'objek','id','versi','nama','kode','aktif'},
 'lini': {'objek','id','versi','nama','kode','aktif','warehouse_id','jenis_proses_id','dryer_id'},
 'dryer-tambah': {'nama','warehouse_id','kapasitas_kg','_operasi_alat'},
 'dryer-edit': {'dryer_id','nama','kapasitas_kg','target_kadar_air','target_umum','tungku','_operasi_alat'},
}

def asal_draf(formulir, raw_id=None):
    if formulir not in _FIELDS:return None
    if raw_id in (None,''):
        return {'formulir':formulir,'id':None} if formulir!='dryer-edit' else None
    try:
        identitas=int(raw_id)
        if identitas<=0:return None
    except (TypeError,ValueError):return None
    return {'formulir':formulir,'id':identitas} if formulir!='dryer-tambah' else None

def draf_terbatas(form, asal):
    if not asal or asal['formulir'] not in _FIELDS:return {}
    kind=asal['formulir'];ident=asal['id']
    if kind in ('jenis','lini'):
        if form.get('objek')!=kind or form.get('id','')!=('' if ident is None else str(ident)):return {}
    elif form.get('objek') or (kind=='dryer-edit' and form.get('dryer_id')!=str(ident)) or (kind=='dryer-tambah' and form.get('dryer_id')):return {}
    result={k:str(v) for k,v in form.items() if k in _FIELDS[kind]}
    if '_operasi_alat' in result:
        try:result['_operasi_alat']=str(UUID(result['_operasi_alat']))
        except (ValueError,TypeError,AttributeError):result.pop('_operasi_alat')
    return result

def proyeksi(*,mode,jenis,lini,gudang,dryer,detail,pengering,target_global,tungku,penjalan,isian,asal_isian,operasi,err,pesan,tersimpan):
    def fields(row,names):return {k:getattr(row,k) for k in names.split()}
    def line(row):return fields(row,'id nama kode aktif versi warehouse_id jenis_proses_id dryer_id')
    def dry(row):
        v=fields(row,'id nama warehouse_id status');v['kapasitas_kg']=str(row.kapasitas_kg)
        v['target_kadar_air']=None if row.target_kadar_air is None else str(row.target_kadar_air);return v
    return dict(mode=mode,jenis=[fields(x,'id nama kode aktif versi') for x in jenis],lini=[line(x) for x in lini],
      gudang=[fields(x,'id nama_gudang aktif') for x in gudang],dryer=[dry(x) for x in dryer],
      detail=line(detail) if detail else None,pengering=dry(pengering) if pengering else None,
      target_global=str(target_global),tungku={str(k):v for k,v in tungku.items()},penjalan=sorted(penjalan),
      isian=isian,asal_isian=asal_isian,operasi=operasi,err=err,pesan=pesan,tersimpan=tersimpan)
