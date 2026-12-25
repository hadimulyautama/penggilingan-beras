"""Daftar bertiket: saring/hitung di PostgreSQL, hidrasi hanya satu halaman.

Tidak menerima barang, mengubah saldo, atau menentukan izin tindakan. Kartu
halaman tetap dibuat pembaca operasional lama dari tiket yang sudah dibatasi.
"""
from sqlalchemy import text
from app.penggilingan.peta_jenis import PETA_MASUK
from app.penggilingan.gudang1.services import timbang_link as timbang
from app.services import barang_masuk as masuk, berjalan, penerimaan_historis

UKURAN_DITERIMA = (10, 20, 50, 100)


def ukuran_diterima(nilai=None):
    try: nilai = int(nilai)
    except (ValueError, TypeError): return 20
    return nilai if nilai in UKURAN_DITERIMA else 20


def _jenis_sql():
    # Peta yang sama dengan jenis_tiket; kode berasal dari katalog kode,
    # bukan masukan pengguna. Parameter pencarian selalu dibind terpisah.
    pairs = {k: ('gabah_' + v.kondisi if v.model == 'gabah' else 'pk')
             for k, v in PETA_MASUK.items()}
    return "CASE upper(t.jenis_kode) " + ' '.join(
        "WHEN '" + k.replace("'", "''") + "' THEN '" + v + "'" for k, v in pairs.items()) + " ELSE CASE t.jenis_kode WHEN 'BERAS_MASUK' THEN 'beras' WHEN 'BROKEN_MASUK' THEN 'broken' ELSE CASE WHEN (t.jenis_kode LIKE 'HS_%_MASUK' OR t.jenis_kode IN ('MENIR_MASUK','REJECT_MASUK','BEKATUL_MASUK')) THEN 'broken' ELSE 'lain' END END END"



_JASA = '(coalesce(t.jasa,false) OR t.pelanggan_id IS NOT NULL OR t.jasa_id IS NOT NULL)'
_NAMA = "coalesce(nullif(btrim(coalesce(nullif(p.nama_pelanggan,''),t.pihak_nama,'')),''),'Pelanggan belum tercatat')"
_JOINS = '''LEFT JOIN timbangan_jenis j ON j.kode=t.jenis_kode
 LEFT JOIN suppliers s ON s.id=t.supplier_id
 LEFT JOIN pelanggan p ON p.id=t.pelanggan_id LEFT JOIN jasa ja ON ja.id=t.jasa_id'''


def sql_lokasi(table, kode_lama):
    """Gudang sebuah baris penerimaan; catatan lama tanpa gudang memakai fungsi lamanya."""
    if table == 'purchase_batches':
        return "coalesce(warehouse_id,(SELECT warehouse_id FROM dryers WHERE id=purchase_batches.dryer_id),(SELECT d.warehouse_id FROM dryers d JOIN drying_lots dl ON dl.dryer_id=d.id JOIN drying_lot_batches lb ON lb.drying_lot_id=dl.id WHERE lb.purchase_batch_id=purchase_batches.id LIMIT 1),(SELECT id FROM warehouses WHERE kode_fungsi='g1'))"
    return f"coalesce(warehouse_id,(SELECT id FROM warehouses WHERE kode_fungsi='{kode_lama}'))"


def sumber_diterima(g1, g2, terbatas=False):
    sumber=[]
    specs=[]
    if g1:specs.append(('purchase_batches','timbangan_transaksi_id',"timbangan_transaksi_id IS NOT NULL AND dibatalkan_pada IS NULL",'g1'))
    if g2:
        specs += [('pk_purchase_batches','timbangan_transaksi_id',"timbangan_transaksi_id IS NOT NULL AND dibatalkan_pada IS NULL",'g2'),('finished_goods_stock','source_id',"source_type='timbangan'",'g2'),('byproduct_stock','source_id',"source_type='timbangan'",'g2')]
    for table,tid,where,old in specs:
        lokasi=sql_lokasi(table,old)
        if terbatas:where+=' AND '+lokasi+'=:lokasi_id'
        sumber.append(f'SELECT {tid} AS tid,jasa_id,{lokasi} AS warehouse_id FROM {table} WHERE {where}')
    return ' UNION ALL '.join(sumber) or 'SELECT NULL::integer AS tid,NULL::integer AS jasa_id,NULL::integer AS warehouse_id WHERE false'


def dasar_diterima(g1, g2, terbatas=False, *, halaman_g1=False):
    # Semua catatan pada tiket tetap ikut menentukan pemilik; filter pelanggan
    # memakai EXISTS, bukan memangkas catatan pemilik lain dari tiket staf.
    arsip = ('SELECT * FROM ('+penerimaan_historis.SQL+") old WHERE :lokasi_id=(SELECT id FROM warehouses WHERE kode_fungsi='g2')" if terbatas else penerimaan_historis.SQL) if g2 else 'SELECT NULL::integer AS tid WHERE false'
    # Hanya SELECT baris halaman pertama tanpa filter yang boleh membatasi
    # identitas sebelum pengayaan. Sumber/lokasi dan seluruh catatan pemilik
    # tetap sama; G2/arsip, hitungan, pilihan nama dan filter tetap native.
    pilih = ''
    tabel_tiket = 'timbangan_transaksi'
    batas_kelompok = ''
    if halaman_g1 and g1 and not g2:
        pilih = '''halaman_ids AS MATERIALIZED (
 SELECT DISTINCT src.tid AS id FROM sumber src
 JOIN timbangan_transaksi tiket ON tiket.id=src.tid
 WHERE tiket.arah='MASUK' ORDER BY src.tid DESC LIMIT :limit),
 halaman_tiket AS MATERIALIZED (
 SELECT t.id,t.kode,t.nomor_polisi,t.jenis_kode,t.arah,t.jasa,t.pelanggan_id,
        t.jasa_id,t.supplier_id,t.pihak_nama,t.nama_sopir
 FROM timbangan_transaksi t JOIN halaman_ids h ON h.id=t.id),
 '''
        tabel_tiket = 'halaman_tiket'
        batas_kelompok = ' WHERE tid IN (SELECT id FROM halaman_ids)'
    return f'''WITH sumber AS ({sumber_diterima(g1,g2,terbatas)}),
 {pilih}arsip AS ({arsip}),
 kelompok AS (SELECT tid,bool_or(jasa_id IS NULL) AS pabrik,bool_or(jasa_id IS NOT NULL) AS jasa
              FROM sumber{batas_kelompok} GROUP BY tid UNION ALL
 SELECT DISTINCT a.tid,false,false FROM arsip a
 WHERE NOT EXISTS(SELECT 1 FROM sumber src WHERE src.tid=a.tid)),
 dasar AS (SELECT t.id,t.kode,t.nomor_polisi,t.jenis_kode,j.nama AS jenis_nama,
 {_jenis_sql()} AS jenis,
 CASE WHEN {_JASA} THEN {_NAMA} ELSE coalesce(nullif(s.nama_supplier,''),nullif(t.pihak_nama,''),'?') END AS nama,
 CASE WHEN k.pabrik AND k.jasa THEN 'campuran' WHEN k.jasa THEN 'jasa' WHEN k.pabrik THEN 'pabrik' ELSE 'periksa' END AS kepemilikan,
 coalesce((SELECT min(coalesce(w.kode_fungsi,'wh:'||w.id)) FROM sumber src JOIN warehouses w ON w.id=src.warehouse_id WHERE src.tid=t.id),CASE WHEN {_jenis_sql()} LIKE 'gabah_%' THEN 'g1' ELSE 'g2' END) AS gudang,
 concat_ws(' ',t.kode,s.nama_supplier,p.nama_pelanggan,t.pihak_nama,t.nomor_polisi,t.nama_sopir,j.nama,t.jenis_kode,ja.kode) AS cari,
 EXISTS(SELECT 1 FROM sumber src JOIN jasa js ON js.id=src.jasa_id
        WHERE src.tid=t.id AND js.pelanggan_id=:pid) AS pelanggan_cocok
 FROM {tabel_tiket} t JOIN kelompok k ON k.tid=t.id {_JOINS}
 WHERE t.arah='MASUK')'''


def dasar_belum(g1, g2, admin):
    # Pertahankan eligibilitas antrean (termasuk jendela tiket susulan), dan
    # produk hanya bagi peran yang lama memang mendapat kartu produk.
    allowed = []
    if g1: allowed.append("jenis LIKE 'gabah_%'")
    if g2: allowed.append("jenis='pk'")
    if admin: allowed.append("jenis IN ('beras','broken','lain')")
    return f'''WITH tiket AS ({timbang.SQL_MASUK_BELUM_DITAUT}),
 bernama AS (SELECT t.*, {timbang.SQL_BERAT_TIKET} AS berat_cari, {timbang.SQL_SUMBER_BERAT} AS sumber_cari, {_jenis_sql()} AS jenis,
 CASE WHEN {_JASA} THEN 'JASA · ' || CASE WHEN nullif(btrim(ja.kode),'') IS NOT NULL THEN btrim(ja.kode)||' ' ELSE '' END ||
 coalesce(nullif(btrim(coalesce(nullif(p.nama_pelanggan,''),t.pihak_nama,'')),''),'pelanggan')
 ELSE coalesce(nullif(t.nama_supplier,''),nullif(t.pihak_nama,''),'?') END AS nama,
 CASE WHEN {_JASA} THEN 'jasa' ELSE 'pabrik' END AS kepemilikan,
 (t.jasa_id IN (SELECT id FROM jasa WHERE pelanggan_id=:pid)
 OR (t.jasa AND t.pelanggan_id=:pid)) AS pelanggan_cocok
 FROM tiket t LEFT JOIN pelanggan p ON p.id=t.pelanggan_id LEFT JOIN jasa ja ON ja.id=t.jasa_id),
 dasar AS (SELECT bernama.*, coalesce((SELECT coalesce(w.kode_fungsi,'wh:'||w.id) FROM warehouses w WHERE w.id=:lokasi_id),nullif(:gudang,''),CASE WHEN jenis LIKE 'gabah_%' THEN 'g1' WHEN jenis!='lain' THEN 'g2' END) AS gudang,
 concat_ws(' ',kode,nama,jenis_nama,jenis_kode,nomor_polisi,nama_sopir,jasa_kode,
 CASE WHEN kepemilikan='jasa' THEN 'jasa' ELSE 'bukan jasa' END,
 CASE WHEN status_tiket='SELESAI' THEN 'susulan' ELSE '' END,
 CASE WHEN jenis='pk' THEN 'PK luar' ELSE '' END,
 CASE WHEN berat_cari IS NOT NULL THEN replace(to_char(berat_cari,'FM999,999,999,990'),',','.') || ' kg (' || sumber_cari || ')' ELSE '' END,
 CASE WHEN sumber_cari='timbangan' AND coalesce(berat_acuan_kg,0)>0 THEN
 'nota '||replace(to_char(berat_acuan_kg,'FM999,999,999,990'),',','.')||' kg, kurang '||replace(to_char(berat_acuan_kg-berat_cari,'FM999,999,999,990'),',','.')||' kg > batas' ELSE '' END) AS cari
 FROM bernama WHERE {' OR '.join(allowed) or 'false'})'''


def _filter():
    return '''(:jenis='' OR jenis=:jenis)
 AND (:pemilik='' OR kepemilikan IN (:pemilik,'campuran'))
 AND (:gudang='' OR gudang=:gudang) AND (:pid IS NULL OR pelanggan_cocok)'''


def _pola(q):
    return '%' + q.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'


async def daftar(db, *, g1, g2, admin, status, jenis='', pemilik='', gudang='', pid=None,
                 cari='', pemasok='', halaman=1, user=None, batas=None, hitung_menunggu=True):
    if type(hitung_menunggu) is not bool or (status == 'belum' and not hitung_menunggu):
        raise ValueError('Pembacaan antrean tidak diaktifkan untuk panggilan ini.')
    from app.services import setelan
    tol=await setelan.toleransi_nota_persen(db)
    p = dict(tol_persen=tol,jenis=jenis,pemilik=pemilik,gudang=gudang,pid=pid,
             hari=timbang.HARI_SUSULAN,cari=_pola(cari.strip()),pemasok=pemasok)
    from hmu_identitas import peran as P
    terbatas=user is not None and not P.admin_keatas(user.role)
    p['lokasi_id']=user.default_warehouse_id if terbatas else None
    from app.services.jenis_hasil_samping import nama_timbang_sql
    bases = {'diterima':dasar_diterima(g1,g2,terbatas)}
    if hitung_menunggu:
        bases = {'belum':dasar_belum(g1,g2,admin), **bases}
    bases = {k:v.replace('j.nama',nama_timbang_sql()) for k,v in bases.items()}
    # Penerimaan tanpa tiket ikut daftar yang sama: dicari, disaring, dihitung
    # dan dibagi halaman bersama tiket, bukan sebagai daftar kedua.
    from app.services import penerimaan_manual_halaman as tanpa_tiket
    manual = tanpa_tiket.sql(g1, g2, terbatas)
    tabel = dict.fromkeys(bases, 'dasar')
    if manual:
        bases['diterima'] = tanpa_tiket.gabung(bases['diterima'], manual)
        tabel['diterima'] = 'gabungan'
    totals = {}
    for key,base in bases.items():
        totals[key] = await db.scalar(text(base + ' SELECT count(*) FROM '+tabel[key]+' WHERE '+_filter()),p)
    base = bases[status]
    # Pilihan nama dari seluruh cakupan filter, tidak dari halaman/kata cari.
    names = list((await db.scalars(text(base + ' SELECT DISTINCT nama FROM '+tabel[status]+' WHERE '+_filter()+' ORDER BY nama'),p)).all())
    where = _filter() + " AND (:pemasok='' OR nama=:pemasok) AND cari ILIKE :cari ESCAPE '\\'"
    count = await db.scalar(text(base + ' SELECT count(*) FROM '+tabel[status]+' WHERE '+where),p)
    ukuran=ukuran_diterima(batas)
    last=max(1,(count+ukuran-1)//ukuran)
    try: page=min(last,max(1,int(halaman)))
    except (ValueError,TypeError): page=1
    p.update(limit=ukuran,offset=(page-1)*ukuran)
    order="(status_tiket='TERBUKA') DESC,tanggal DESC,id DESC" if status=='belum' else 'id DESC'
    # Semua saringan nonkosong memakai pembaca lama. Jangan membatasi ID
    # sebelum filter karena itu akan mengubah hasil/hitungan halaman.
    halaman_awal_g1 = (status == 'diterima' and g1 and not g2 and page == 1
                       and count >= ukuran
                       and jenis == pemilik == gudang == pemasok == ''
                       and pid is None and not cari.strip())
    base_baris = (dasar_diterima(g1, g2, terbatas, halaman_g1=True)
                  .replace('j.nama', nama_timbang_sql()) if halaman_awal_g1 else base)
    pilih_baris=' SELECT * FROM dasar WHERE '
    if tabel[status]=='gabungan':
        if halaman_awal_g1:
            base_baris=tanpa_tiket.gabung(base_baris,manual)
        pilih_baris=tanpa_tiket.SQL_URUT
        order='urut DESC,eid DESC'
    rows=(await db.execute(text(base_baris+pilih_baris+where+' ORDER BY '+order+' LIMIT :limit OFFSET :offset'),p)).all()
    cards=[];history=[];meta={}
    if status=='diterima':
        history=await masuk.riwayat(db,g1=g1,g2=g2,ids_tiket=[r.id for r in rows if r.id>0],user=user)
        arsip=await penerimaan_historis.baca(db,[r.id for r in rows if r.id>0 and r.id not in {t['id'] for t in history}]) if g2 else []
        history+=arsip
        if manual:
            history+=await tanpa_tiket.riwayat(db,[r for r in rows if r.id<0])
            # Teks yang urut menurun seperti barisnya; dipakai "Muat lagi"
            # di ponsel untuk memastikan daftar belum berubah di tengah jalan.
            urut={r.id:f'{r.urut:020d}-{r.eid:020d}' for r in rows}
            for t in history:t['urut']=urut[t['id']]
        history.sort(key=lambda t:t.get('urut') or f"{t['id']:020d}",reverse=True)
    else:
        from app.services.identitas_pekerjaan import lengkapi
        tickets=[timbang._row(r,tol) for r in rows]
        if g1:
            group=await berjalan._tiket_belum_ditaut(db,tiket=tickets)
            for c in group:c.gudang='g1'
            cards+=group
        if g2:
            group=await berjalan._tiket_pk_luar(db,boleh_catat=admin,tiket=tickets)
            for c in group:c.gudang='g2'
            cards+=group
        if admin:
            group=await berjalan._tiket_jenis_tak_dikenal(db,jenis_diizinkan={'BERAS_MASUK','BROKEN_MASUK'},tiket=tickets)
            for c in group:c.gudang='g2'
            cards+=group+await berjalan._tiket_jenis_tak_dikenal(db,tiket=tickets)
        await lengkapi(db,cards)
        rank={r.kode:i for i,r in enumerate(rows)}
        cards.sort(key=lambda c:rank[c.kode])
        meta={r.kode:dict(r._mapping) for r in rows}
        for c in cards:c.gudang=meta.get(c.kode,{}).get('gudang',c.gudang)
    return dict(menunggu=cards,riwayat=history,meta_tiket=meta,nama_saring=names,
                total_belum=totals.get('belum'),total_diterima=totals['diterima'],
                jumlah=count,halaman=page,halaman_akhir=last,batas=ukuran)
