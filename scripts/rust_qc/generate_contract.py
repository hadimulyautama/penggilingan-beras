"""SQL baca tetap dari model dan lokasi kanonis; bukan SQL dari HTTP/pengguna."""
from pathlib import Path
import hashlib,json,sys
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from sqlalchemy import select,literal_column,Numeric
from sqlalchemy.dialects.postgresql import dialect
from app import models as M
from app.models import cermin
from app.services import cakupan_fasilitas as scope

def object_sql(model,alias):
    numbers=[c.name for c in model.__table__.columns if isinstance(c.type,Numeric)]
    # NUMERIC tetap desimal teks di wire; jangan melewati f64 untuk bobot.
    suffix=(','.join(repr(n)+','+alias+'.'+n+'::text' for n in numbers))
    return 'to_jsonb('+alias+')'+(' || jsonb_build_object('+suffix+')' if suffix else '')

def location(model):
    q=str(select(model.id).where(scope.lokasi(model)==literal_column('__QC_SCOPE__')).compile(dialect=dialect(),compile_kwargs={'literal_binds':True}))
    prefix=f'SELECT {model.__tablename__}.id \nFROM {model.__tablename__} \nWHERE '
    assert q.startswith(prefix) and q.endswith(' = __QC_SCOPE__')
    return q[len(prefix):-len(' = __QC_SCOPE__')]

def build():
    loc=hashlib.sha256(Path(scope.__file__).read_bytes()).hexdigest();mirror=hashlib.sha256(Path(cermin.__file__).read_bytes()).hexdigest()
    data={'location_source_sha256':loc,'mirror_source_sha256':mirror,'source_sha256':hashlib.sha256((loc+':'+mirror).encode()).hexdigest(),'kinds':{}}
    for kind,model,qc,fk,sample in [
        ('gabah-basah',M.PurchaseBatch,M.PurchaseBatchQc,'purchase_batch_id',M.PurchaseBatchQcSample),
        ('gabah-kering',M.PurchaseBatch,M.PurchaseBatchQc,'purchase_batch_id',M.PurchaseBatchQcSample),
        ('pk-luar',M.PkPurchaseBatch,M.PkPurchaseQcLog,'pk_purchase_batch_id',None),
        ('pk-hasil-giling',M.MillingProcess,M.MillingQcLog,'milling_process_id',None),
        ('beras-hasil-sosoh',M.PolishingProcess,M.SampelQcSosoh,'polishing_process_id',None)]:
        p=model.__tablename__;q=qc.__tablename__;s=sample.__tablename__ if sample else None
        code='kode_proses' if model in (M.MillingProcess,M.PolishingProcess) else 'kode_batch'
        joins=f'{p} JOIN {q} qc ON qc.{fk}={p}.id'
        if sample:joins+=f' JOIN {s} s ON s.purchase_batch_qc_id=qc.id'
        event='s' if sample else 'qc';time='created_at' if sample else 'waktu_sampel' if model is M.PolishingProcess else 'waktu'
        where=f'($1::boolean OR ({location(model)})=ANY($2::integer[])) AND ($3::text IS NULL OR {p}.{code} ILIKE $3 ESCAPE chr(92))'
        if model in cermin.MODEL_CERMIN:where+=f' AND {p}.dibatalkan_pada IS NULL'
        if sample:where+=f" AND {p}.kondisi_gabah='{kind.split('-')[1]}'"
        first=f'(SELECT f.id FROM {q} f WHERE f.{fk}={p}.id ORDER BY f.waktu,f.id LIMIT 1)'
        is_pk=kind.startswith('pk-')
        select_cols=f'{p}.id,{p}.{code} AS ref,max({event}.{time}) AS stamp,max({event}.id) AS event_id'
        select_cols+=f',min({event}.{time}) AS first_stamp,{first} AS first_event' if is_pk else ',NULL::timestamptz AS first_stamp,NULL::integer AS first_event'
        order=f'max({event}.{time}) DESC,min({event}.{time}),{first},{p}.id' if is_pk else f'max({event}.{time}) DESC,'+(f'{p}.id DESC' if kind=='beras-hasil-sosoh' else f'max({event}.id) DESC,{p}.id DESC')
        group=f' FROM {joins} WHERE {where} GROUP BY {p}.id'
        item={'count':'SELECT count(*)::bigint AS total FROM (SELECT '+p+'.id'+group+') n',
              'page':'SELECT to_jsonb(x) AS data FROM (SELECT '+select_cols+group+' ORDER BY '+order+' LIMIT $4 OFFSET $5) x',
              'models':[model.__name__,qc.__name__,sample.__name__ if sample else None]}
        if kind=='beras-hasil-sosoh':
            item['rows']='SELECT jsonb_build_object(\'id\',polishing_process.id,\'ref\',polishing_process.kode_proses,\'status\',polishing_process.status,\'n\',count(qc.id),\'waiting\',count(qc.id) FILTER(WHERE qc.hasil_pada IS NULL AND qc.dibatalkan_pada IS NULL),\'stamp\',max(qc.waktu_sampel)) AS data FROM '+joins+' WHERE ($1::boolean OR ('+location(model)+')=ANY($2::integer[])) AND polishing_process.id=ANY($3::integer[]) GROUP BY polishing_process.id'
        else:
            select_data="jsonb_build_object('parent',"+object_sql(model,p)+",'qc',"+object_sql(qc,'qc')+",'sample',"+(object_sql(sample,'s') if sample else 'NULL')+",'supplier',"+('suppliers.nama_supplier' if model is not M.MillingProcess else 'NULL')+",'author',users.nama) AS data"
            if model is not M.MillingProcess:joins+=' LEFT JOIN suppliers ON suppliers.id='+p+'.supplier_id'
            joins+=' LEFT JOIN users ON users.id='+event+'.input_by'
            row_where='($1::boolean OR ('+location(model)+')=ANY($2::integer[])) AND '+p+'.id=ANY($3::integer[])'
            if model in cermin.MODEL_CERMIN:row_where+=f' AND {p}.dibatalkan_pada IS NULL'
            if sample:row_where+=f" AND {p}.kondisi_gabah='{kind.split('-')[1]}'"
            item['rows']='SELECT '+select_data+' FROM '+joins+' WHERE '+row_where+' ORDER BY '+event+'.'+time+' DESC,'+event+'.id DESC'
            item['owners']='SELECT DISTINCT jsonb_build_array(jasa.id,jasa.kode,pelanggan.nama_pelanggan) AS data FROM jasa JOIN pelanggan ON pelanggan.id=jasa.pelanggan_id JOIN '+p+' ON '+p+'.jasa_id=jasa.id WHERE '+p+'.id=ANY($1::integer[])'
        if model is M.MillingProcess:
            src='SELECT jsonb_build_array(m.milling_process_id,suppliers.nama_supplier,purchase_batches.no_polisi_truk) AS data FROM milling_process_sources m '
            tail=' LEFT JOIN suppliers ON suppliers.id=purchase_batches.supplier_id WHERE m.milling_process_id=ANY($1::integer[])'
            if M.PurchaseBatch in cermin.MODEL_CERMIN:tail+=' AND purchase_batches.dibatalkan_pada IS NULL'
            item['direct']=src+'JOIN purchase_batches ON purchase_batches.id=m.purchase_batch_id'+tail
            item['lots']=src+'JOIN drying_lot_batches ON drying_lot_batches.drying_lot_id=m.drying_lot_id JOIN purchase_batches ON purchase_batches.id=drying_lot_batches.purchase_batch_id'+tail
        data['kinds'][kind]=item
    return data

if __name__=='__main__':
    data=build();dest=ROOT/'backend/src/persistence/pembaca/qc_sql.json';native=ROOT/'app/web/qc_contract.py'
    raw=json.dumps(data,indent=2,ensure_ascii=False)+'\n'
    py='"""Kontrak sumber lokasi/cermin reader QC; dihasilkan generate_contract.py."""\n'+'\n'.join(name+'='+repr(data[key]) for name,key in [('LOCATION_SHA256','location_source_sha256'),('MIRROR_SHA256','mirror_source_sha256'),('SOURCE_SHA256','source_sha256')])+'\n'
    if '--check' in sys.argv:assert dest.read_text()==raw and native.read_text()==py,'Regenerate/review canonical QC contract'
    else:dest.write_text(raw);native.write_text(py)
    print('QC SQL canonical contract',data['location_source_sha256'])
