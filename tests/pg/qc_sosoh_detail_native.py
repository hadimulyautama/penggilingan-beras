"""Frozen Native detail loader from #178 34c6d259; estimator functions are source-guarded."""
from app.services.qc_sosoh import *
async def data_proses(db, proc):
    labels = {r["kode"]: r["nama"] for r in await daftar(db, termasuk_nonaktif=True)}
    labels["beras_b"] = "Beras B"
    sampel = list((await db.scalars(select(SampelQcSosoh).where(SampelQcSosoh.polishing_process_id == proc.id)
                 .order_by(SampelQcSosoh.waktu_sampel, SampelQcSosoh.id))).all())
    hasil = list((await db.scalars(select(PolishingOutputLog).where(PolishingOutputLog.polishing_process_id == proc.id)
                .order_by(PolishingOutputLog.waktu_update, PolishingOutputLog.id))).all())
    nama = dict((await db.execute(select(User.id, User.nama).where(User.id.in_(
        {q.pengambil_id for q in sampel} | {q.pemeriksa_id for q in sampel if q.pemeriksa_id})))).all()) if sampel else {}
    sampai = proc.waktu_selesai or now_local()
    jeda = [(j.mulai, j.selesai or sampai) for j in (await db.scalars(select(JedaProses).where(
        JedaProses.polishing_process_id == proc.id, JedaProses.dibatalkan_pada.is_(None)))).all()]
    aktif = [q for q in sampel if not q.dibatalkan_pada]
    data = petakan(aktif, hasil, mulai=proc.waktu_mulai, sampai=sampai, jeda=jeda)
    sesi_sampel = {q.id: s['nomor'] for s in data['sesi'] for q in s['sampel']}
    data.update(sampel=[dict(q=q, nomor=i+1, nilai=ringkasan(q),
                            pengambil=nama.get(q.pengambil_id, "Tidak tercatat"),
                            pemeriksa=nama.get(q.pemeriksa_id, "Belum dicatat"),
                            sesi=sesi_sampel.get(q.id),
                            alokasi=data['alokasi'].get(q.id))
                        for i, q in enumerate(sampel)],
                sementara=proc.status != "selesai", jenis_label=labels,
                komponen=[dict(nama=k, label=label_komponen(k)) for k in ANGKA],
                menunggu=sum(q.hasil_pada is None for q in aktif))
    return data
