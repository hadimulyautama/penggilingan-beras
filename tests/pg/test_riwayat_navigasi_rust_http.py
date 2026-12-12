"""Delta HTTP natif→Laravel; bukan pengulangan 168 kasus pure resolver."""
import asyncio,base64,hashlib,hmac,json,os,time
from pathlib import Path
import httpx,pytest
from sqlalchemy import event,select,text
from app.models import User,Warehouse,Dryer,ProduksiAkun
from app.web import security,laporan_navigasi as legacy,riwayat_navigasi_bridge as bridge
from hmu_identitas import token
from hmu_identitas.ruang_data import pasang_pagar
from tests.pg.test_tiket_antrean_produksi import _klien
from tests.pg.test_halaman_bertahap import _sidik
from tests.pg.test_ruang_perusahaan import siapkan,aktifkan,konfigurasi
pytestmark=pytest.mark.asyncio
OUT=Path(os.environ["RIWAYAT_HTTP_OUT"])
def dump(d):(OUT/"delta.json").write_text(json.dumps(d,indent=2,default=str)+"\n")
def digest(b):return hashlib.sha256(b).hexdigest()
def encoded(data):return base64.urlsafe_b64encode(json.dumps(data,ensure_ascii=False,separators=(",",":")).encode()).decode().rstrip("=")

async def test_native_entrypoint_dua_perusahaan_delta(pg,monkeypatch,caplog):
    company=int(os.environ["RIWAYAT_HTTP_COMPANY"])
    report={"status":"RUNNING","company":company,"HTTP_pairs":[],"guards":[],"old168_rerun":False,"fixture":"owned synthetic only"}
    dump(report)
    from app.services.seed import seed_master
    await seed_master()
    async with pg() as db:
        ws={w.kode_fungsi:w.id for w in await db.scalars(select(Warehouse))}
        custom=Warehouse(nama_gudang="Gudang drying saja",aktif=True)
        db.add(custom);await db.flush()
        db.add(Dryer(nama="Dryer custom",warehouse_id=custom.id,kapasitas_kg=10000,status="aktif"))
        await db.execute(text("SELECT setval(pg_get_serial_sequence('hmu_companies','id'),:n,false)"),{"n":company})
        await db.commit();custom_id=custom.id
    space=await siapkan(pg);await aktifkan(pg,space);konfigurasi(monkeypatch,space)
    assert space.company_id==company
    engine=pg.kw["bind"];pasang_pagar(engine,wajib=True)
    clients={}
    profiles=[("admin","admin",None),("super","superadmin",None),("g1","operator",ws["g1"]),("g2","operator",ws["g2"]),("drying","operator",custom_id),("none","operator",None),("view_g2","superadmin",None)]
    for label,role,wid in profiles:clients[label]=await _klien(pg,role=role,gudang_id=wid)
    from app.web.lihat_sebagai import NAMA_KUKI
    clients["view_g2"].cookies.set(NAMA_KUKI,"operator:g2")
    inactive=await _klien(pg,role="operator",gudang_id=ws["g1"])
    stale=await _klien(pg,role="operator",gudang_id=ws["g1"])
    ia=security.baca_token(inactive.cookies.get(security.NAMA_COOKIE))[0]
    sa=security.baca_token(stale.cookies.get(security.NAMA_COOKIE))[0]
    async with pg() as db:
        a=await db.get(ProduksiAkun,ia);a.status="nonaktif"
        a=await db.get(ProduksiAkun,sa);a.token_version+=1
        await db.commit()
    before=await _sidik(pg)
    native_code=legacy.masuk.__code__
    async def proposed(request,tab=None,jenis="",akun=None):
        from app.web.riwayat_navigasi_bridge import dispatch
        return await dispatch(request,akun)
    queries=[
        "/riwayat",
        "/laporan-riwayat?tab=proses&jenis=giling&sebelum=7",
        "/riwayat?tab=qc&jenis=pk-luar",
        "/laporan-riwayat?tab=audit&rentang=semua",
        "/riwayat?tab=&jenis=sosoh",
        "/laporan-riwayat?tab=proses&jenis=transfer&x=1&x=",
        "/riwayat?tab=proses&jenis=retur-supplier&supplier=2&x=a&x=b",
        "/laporan-riwayat?tab=laporan&tab=proses&jenis=sosoh&jenis=&x=a+b&x=&simbol=%2A~%2F%C3%A9",
    ]
    def readonly(conn):conn.exec_driver_sql("SET TRANSACTION READ ONLY")
    event.listen(engine.sync_engine,"begin",readonly)
    expected={}
    # Applied wiring is opt-in: capture canonical baseline with its flag off.
    monkeypatch.setenv("PADIFLOW_RIWAYAT_RUST","0")
    try:
        for label,c in clients.items():
            for url in queries:
                r=await c.get(url,follow_redirects=False)
                expected[(label,url)]=(r.status_code,r.headers.get("location"),r.content)
        guests=httpx.AsyncClient(transport=clients["admin"]._transport,base_url="http://uji")
        denied_clients={"guest":guests,"inactive":inactive,"stale":stale}
        denial_expected={}
        for label,c in denied_clients.items():
            r=await c.get("/riwayat",follow_redirects=False)
            denial_expected[label]=(r.status_code,r.headers.get("location"),r.content)
        monkeypatch.setenv("PADIFLOW_RIWAYAT_RUST","1")
        await bridge.mulai()
        assert bridge._PROSES is not None and bridge._KLIEN is not None,"Rust worker not ready"
        proc=bridge._PROSES
        report["rust_pid"]=proc.pid
        # Route object/dependency/middleware unchanged; install proposed delegation only in fixture memory.
        legacy.masuk.__code__=proposed.__code__
        for label,c in clients.items():
            for url in queries:
                r=await c.get(url,follow_redirects=False)
                assert (r.status_code,r.headers.get("location"),r.content)==expected[(label,url)],(label,url,r.status_code,r.text[:200])
                assert r.headers.get("x-padiflow-riwayat-reader")=="laravel-rust/0.2.0",(label,url,"no Rust marker")
                report["HTTP_pairs"].append({"actor":label,"url":url,"status":r.status_code,"location":r.headers.get("location"),"body_sha256":digest(r.content),"Rust":True})
            dump(report)
        for label,c in denied_clients.items():
            r=await c.get("/riwayat",follow_redirects=False)
            assert (r.status_code,r.headers.get("location"),r.content)==denial_expected[label],label
            assert "x-padiflow-riwayat-reader" not in r.headers,label
            report["guards"].append(label+" native denied before Rust")
        # Same session MAC, wrong company claim: canonical native auth rejects before bridge.
        c=clients["admin"];saved=c.cookies.get(security.NAMA_COOKIE);aid,ver=security.baca_token(saved)
        bad=token.buat_token(security._kunci(),akun_id=aid,versi=ver,umur_detik=3600,
            ekstra={"company_id":company+1,"ruang_id":space.ruang_id})
        c.cookies.set(security.NAMA_COOKIE,bad)
        r=await c.get("/riwayat",follow_redirects=False)
        assert r.status_code in (302,303) and "/masuk" in r.headers["location"] and "x-padiflow-riwayat-reader" not in r.headers
        c.cookies.set(security.NAMA_COOKIE,saved)
        report["guards"].append("foreign-company cookie denied before Rust")
        # Direct private HTTP negatives exercise real signature and PostgreSQL actor guards.
        async with pg() as db:
            a=await db.get(ProduksiAkun,aid)
            payload={"entry_path":"/riwayat","actor":a.user_id,"account_id":a.id,"session_version":a.token_version,
                     "capability":{"portal":False,"admin":True,"g1":True,"g2":True},"pairs":[]}
            inactive_account=await db.get(ProduksiAkun,ia)
            stale_account=await db.get(ProduksiAkun,sa)
            negative_accounts=[("inactive SQL guard",inactive_account.id,inactive_account.user_id,inactive_account.token_version),
                               ("stale SQL guard",stale_account.id,stale_account.user_id,stale_account.token_version-1)]
        async def rpc(data,headers):
            return await bridge._KLIEN.post("/api/v1/riwayat/navigasi",json={"payload":data},headers=headers,follow_redirects=False)
        data=encoded(payload);proof=bridge._proof(data,payload["actor"],payload["entry_path"])
        good=await rpc(data,proof);assert good.status_code==303
        for label,headers,body in [
            ("missing proof",{},data),
            ("tampered signature",{**proof,"x-reader-signature":"invalid"},data),
            ("tampered payload",proof,encoded({**payload,"pairs":[["tab","audit"]]})),
            ("browser-forged scope",{"x-reader-proof":"invalid","x-reader-signature":"invalid","x-hmu-company":str(company),"role":"superadmin"},data),
        ]:
            r=await rpc(body,headers);assert r.status_code==403 and "location" not in r.headers,label
            report["guards"].append(label)
        # Re-sign fixture-only claims to prove binding, never using a real session secret.
        original=json.loads(base64.urlsafe_b64decode(proof["x-reader-proof"]+"="*(-len(proof["x-reader-proof"])%4)))
        for label,changes in [("wrong company",{"company_id":company+1}),("wrong room",{"ruang_id":"wrong-room"}),
                              ("expired",{"exp":int(time.time())-1}),("future expiry",{"exp":int(time.time())+20}),
                              ("wrong ability",{"ability":"acuan:baca"}),("wrong contract",{"contract":2}),
                              ("wrong actor",{"actor":payload["actor"]+1000})]:
            p={**original,**changes};ep=encoded(p)
            hdr={"x-reader-proof":ep,"x-reader-signature":base64.urlsafe_b64encode(hmac.new(bridge._KUNCI,ep.encode(),hashlib.sha256).digest()).decode().rstrip("=")}
            r=await rpc(data,hdr);assert r.status_code==403 and "location" not in r.headers,label
            report["guards"].append(label)
        for label,account,actor,version in negative_accounts:
            p={**payload,"account_id":account,"actor":actor,"session_version":version};ed=encoded(p)
            r=await rpc(ed,bridge._proof(ed,actor,p["entry_path"]))
            assert r.status_code==403 and "location" not in r.headers,label
            report["guards"].append(label)
        await bridge.tutup()
        assert proc.returncode is not None
        r=await clients["admin"].get("/riwayat",follow_redirects=False)
        assert r.status_code==503 and "location" not in r.headers
        report["guards"].append("real stopped Rust worker returns503, no default redirect")
        assert await _sidik(pg)==before
        assert not [x.getMessage() for x in caplog.records if x.levelno>=40]
        report.update(status="PASS",all_public_table_fingerprints_equal=True,Rust_process_stopped=True,HTTP_pair_count=len(report["HTTP_pairs"]))
    finally:
        legacy.masuk.__code__=native_code
        await bridge.tutup()
        event.remove(engine.sync_engine,"begin",readonly)
        for c in list(clients.values())+[inactive,stale]:
            await c.aclose()
        if "guests" in locals():await guests.aclose()
        report["pool_checked_out"]=engine.sync_engine.pool.checkedout()
        dump(report)
