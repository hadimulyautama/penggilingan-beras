"""New delta only: four auto-port web workers + unchanged official reader coexistence."""
import os,json,time,asyncio,sys,socket,signal,subprocess
from pathlib import Path
import pytest,httpx
from sqlalchemy import select,text
from app.models import Warehouse,Pelanggan,Supplier,ProduksiAkun
from app.web import security
from tests.pg.test_tiket_antrean_produksi import _klien
from tests.pg.test_ruang_perusahaan import siapkan,aktifkan,konfigurasi
from tests.pg.test_riwayat_full_boot import tree,closed
pytestmark=pytest.mark.asyncio
OUT=Path(os.environ["RIWAYAT_HTTP_OUT"])
ROOT=Path(os.environ["COEXIST_ARTIFACT_ROOT"])
def save(d):(OUT/"coexist-delta.json").write_text(json.dumps(d,indent=2,default=str)+"\n")
def readers(root_pid,bins):
    found=[]
    for row in tree(root_pid):
        try:
            args=(Path("/proc")/str(row["pid"])/"cmdline").read_bytes().decode().split("\0")
            if args[0] in bins and "--port" in args:
                found.append({**row,"kind":bins[args[0]],"port":int(args[args.index("--port")+1]),"start_identity":(Path("/proc")/str(row["pid"])/"stat").read_text().split()[21]})
        except (FileNotFoundError,PermissionError,IndexError,ValueError):pass
    return found
async def test_four_workers_official_reader_coexist(pg,monkeypatch):
    company=int(os.environ["RIWAYAT_HTTP_COMPANY"]);ports=json.loads(os.environ["FIXTURE_PORTS"]);repo=Path(__file__).resolve().parents[2]
    report={"status":"RUNNING","company":company,"web_concurrency":4,"ports_automatic":True,"official_reader":"unchanged rust-reader exact9bb","session_nonce":os.environ["COEXIST_NONCE"],"owned_session_groups":[],"checks":[],"old6_boots_rerun":False,"old112_rerun":False,"old168_rerun":False}
    save(report)
    from app.services.seed import seed_master
    await seed_master()
    async with pg() as db:
        ws={w.kode_fungsi:w.id for w in await db.scalars(select(Warehouse))}
        db.add_all([Pelanggan(nama_pelanggan=f"Pelanggan Sintetis {company}"),Supplier(nama_supplier=f"Pemasok Sintetis {company}")])
        await db.execute(text("SELECT setval(pg_get_serial_sequence('hmu_companies','id'),:n,false)"),{"n":company});await db.commit()
    room=await siapkan(pg);await aktifkan(pg,room);konfigurasi(monkeypatch,room)
    c=await _klien(pg,role="operator",gudang_id=ws["g1"]);cookie=c.cookies.get(security.NAMA_COOKIE);await c.aclose()
    aid,_=security.baca_token(cookie)
    async with pg() as db:ui_username=(await db.get(ProduksiAkun,aid)).username
    env=dict(os.environ);env["PATH"]=str(Path(sys.executable).parent)+":"+env["PATH"]
    for k in ("PADIFLOW_RIWAYAT_RUST_PORT","PADIFLOW_RUST_PORT"):env.pop(k,None)
    env.update(WEB_CONCURRENCY="4",PORT=str(ports["app"]),HMU_PEKERJA_PORT=str(ports["worker"]),PADIFLOW_RUST_PELANGGAN="1",PADIFLOW_RIWAYAT_RUST="1",PADIFLOW_RIWAYAT_REACT="1",COEXIST_ROOT_PID=str(os.getpid()),FIXTURE_PROXY_PORT=str(ports["proxy"]),FIXTURE_APP_PORT=str(ports["app"]),DB_POOL_SIZE="2",DB_MAX_OVERFLOW="1")
    monkeypatch.setenv("COEXIST_ROOT_PID",str(os.getpid()))
    bins={env["PADIFLOW_RUST_BIN"]:"official",env["PADIFLOW_RIWAYAT_RUST_BIN"]:"riwayat"}
    servers=[];files=[];observed=[]
    try:
        for name,cmd in [("app",["bash","docker/entrypoint.sh",sys.executable,"-B","-m","app.server"]),("proxy",["node","tests/support/owned_loopback_proxy.mjs"])]:
            f=(OUT/(name+".log")).open("w");files.append(f)
            servers.append(subprocess.Popen(cmd,cwd=repo,env=env,stdout=f,stderr=subprocess.STDOUT,start_new_session=True))
            report["owned_session_groups"].append(servers[-1].pid);save(report)
        report["supervisor_pid"]=servers[0].pid;report["proxy_pid"]=servers[1].pid;save(report)
        server,proxy=servers;origin=f"http://127.0.0.1:{ports['proxy']}"
        async with httpx.AsyncClient(base_url=origin,trust_env=False,timeout=4,follow_redirects=False) as h:
            deadline=time.monotonic()+50
            while time.monotonic()<deadline:
                if server.poll() is not None:raise AssertionError("Actual four-worker launcher exited")
                try:
                    response=await h.get("/health");observed=readers(server.pid,bins)
                    if response.status_code==200 and response.json().get("status")=="ok" and len(observed)==8:break
                except (httpx.HTTPError,ValueError):pass
                await asyncio.sleep(.2)
            else:raise AssertionError("Four-worker/8-reader startup not ready")
            assert response.json()["company_id"]==company
            assert len({x["port"] for x in observed})==8
            parents={kind:{x["parent"] for x in observed if x["kind"]==kind} for kind in ["official","riwayat"]}
            assert len(parents["official"])==4 and parents["official"]==parents["riwayat"]
            report["reader_pairs"]=observed;report["process_tree"]=tree(server.pid);save(report)
            monkeypatch.setenv("COEXIST_VERIFIED_PORTS",",".join(str(x["port"]) for x in observed))
            # Only own fixture-child environment is inspected, never emitted or persisted.
            for child in observed:
                raw=(Path("/proc")/str(child["pid"])/"environ").read_bytes().split(b"\0")
                conf=dict(x.decode().split("=",1) for x in raw if b"=" in x)
                nonce=conf["PADIFLOW_RUST_INSTANCE"]
                path="/api/readiness" if child["kind"]=="official" else "/api/riwayat/readiness"
                target=f"http://127.0.0.1:{child['port']}"
                async with httpx.AsyncClient(base_url=target,trust_env=False,timeout=4) as private:
                    deadline=time.monotonic()+10
                    while time.monotonic()<deadline:
                        try:
                            r=await private.get(path,headers={"x-reader-instance":nonce});value=r.json()
                            if r.status_code==200 and value.get("instance")==nonce and value.get("database")=="read-only-ready":break
                        except (httpx.HTTPError,ValueError):pass
                        await asyncio.sleep(.1)
                    else:raise AssertionError("Private nonce/readonly readiness not valid")
                    for hdr in [{},{"x-reader-instance":"not-the-instance"}]:
                        r=await private.get(path,headers=hdr);assert r.status_code==403 and "location" not in r.headers
                    guarded="/api/v1/acuan" if child["kind"]=="official" else "/api/v1/riwayat/navigasi"
                    r=await (private.get(guarded) if child["kind"]=="official" else private.post(guarded,json={"payload":"invalid"}))
                    assert r.status_code==403
                conf.clear();del raw,nonce
                report["checks"].append({"kind":child["kind"],"pid":child["pid"],"readiness_missing_or_wrong_nonce":403,"private_ready":200,"unsigned_business_request":403})
            for path in ["/api/readiness","/api/riwayat/readiness"]:
                r=await h.get(path);assert r.status_code==404
            report["public_readiness_exposure"]="404 both internal readiness aliases; each private nonce guard403"
            cookie_header={security.NAMA_COOKIE:cookie}
            r=await h.get("/api/acuan",cookies=cookie_header);assert r.status_code==200 and r.headers.get("x-padiflow-acuan-reader")=="laravel-rust"
            canonical=r.json();names={x["judul"]:x["isi"] for x in canonical["daftar"]}
            assert f"Pelanggan Sintetis {company}" in names["Pelanggan"] and f"Pelanggan Sintetis {143-company}" not in names["Pelanggan"]
            r=await h.get("/riwayat",cookies=cookie_header);assert r.status_code==303 and r.headers["location"]=="/riwayat-giling" and r.headers.get("x-padiflow-riwayat-reader")=="laravel-rust/0.2.0"
            report["native_coexist_flow"]={"acuan":"laravel-rust","riwayat":"/riwayat-giling","company_specific_names":True}
            async with pg() as db:
                rows=(await db.execute(text("SELECT application_name,count(*) AS n FROM pg_stat_activity WHERE datname=current_database() AND backend_type='client backend' GROUP BY application_name"))).mappings().all()
                report["connections_snapshot"]=[dict(x) for x in rows]
            counts={x["application_name"]:x["n"] for x in report["connections_snapshot"]}
            assert counts.get("padiflow-pelanggan-laravel-rust",0)<=8 and counts.get("padiflow-riwayat-navigasi",0)<=4
            report["connections_note"]="snapshot, not load peak/p95; official max2 and riwayat max1 per worker"
            save(report)
            if company==71:
                done_path=ROOT/("COEXIST-BROWSER-DONE-"+os.environ["COEXIST_NONCE"]+".json")
                (ROOT/"COEXIST-LIVE.json").write_text(json.dumps({"origin":origin,"company":company,"username":ui_username,"status":"READY_BROWSER","run_nonce":os.environ["COEXIST_NONCE"],"done_file":str(done_path),"seconds_available":300,"fixture_only":True,"no_public_port":True},indent=2)+"\n")
                deadline=time.monotonic()+300;done=None
                while time.monotonic()<deadline:
                    if done_path.exists():
                        d=json.loads(done_path.read_text())
                        if d.get("run_nonce")==os.environ["COEXIST_NONCE"]:done=d;break
                    await asyncio.sleep(.5)
                report["managed_browser_result"]=done or {"status":"NOT_COMPLETED"}
                done_path.unlink(missing_ok=True)
                (ROOT/"COEXIST-LIVE.json").unlink(missing_ok=True)
            def stop_own(child):
                fresh=readers(server.pid,bins)
                if not any((x["pid"],x["start_identity"],x["kind"],x["port"])==(child["pid"],child["start_identity"],child["kind"],child["port"]) for x in fresh):raise AssertionError("Fixture child identity changed; refusing signal")
                os.kill(child["pid"],signal.SIGTERM)
            # Inject only fixture process failure: unchanged provider returns native canonical fallback.
            for child in observed:
                if child["kind"]=="official":stop_own(child)
            deadline=time.monotonic()+8
            while time.monotonic()<deadline and any(not closed(x["port"]) for x in observed if x["kind"]=="official"):await asyncio.sleep(.1)
            for _ in range(4):
                r=await h.get("/api/acuan",cookies=cookie_header,headers={"connection":"close"})
                assert r.status_code==200 and r.headers.get("x-padiflow-acuan-reader")=="native"
                actual=r.json();assert {k:v for k,v in actual.items() if k!="pukul"}=={k:v for k,v in canonical.items() if k!="pukul"}
            r=await h.get("/riwayat",cookies=cookie_header);assert r.status_code==303 and r.headers.get("x-padiflow-riwayat-reader")=="laravel-rust/0.2.0"
            report["provider_stop_fallback"]={"canonical_native_parity":True,"riwayat_still_Rust":True}
            for child in observed:
                if child["kind"]=="riwayat":stop_own(child)
            deadline=time.monotonic()+8
            while time.monotonic()<deadline and any(not closed(x["port"]) for x in observed):await asyncio.sleep(.1)
            for _ in range(4):
                r=await h.get("/riwayat",cookies=cookie_header,headers={"connection":"close"});assert r.status_code==503 and "location" not in r.headers
            report["riwayat_stop"]="503 without Location; no permissive fallback"
            report["status"]="PASS"
    finally:
        for p in servers:
            if p.poll() is None:p.terminate()
        for p in servers:
            try:await asyncio.to_thread(p.wait,25)
            except subprocess.TimeoutExpired:os.killpg(p.pid,signal.SIGKILL);await asyncio.to_thread(p.wait);report["forced_kill"]=True
        for f in files:f.close()
        report["exit_codes"]=[x.returncode for x in servers]
        report["ports_closed"]={str(p):closed(p) for p in [ports["app"],ports["worker"],ports["proxy"]]+[x["port"] for x in observed]}
        report["shutdown_clean"]=all(report["ports_closed"].values()) and report["exit_codes"]==[0,0] and not report.get("forced_kill")
        report["pool_checked_out"]=pg.kw["bind"].sync_engine.pool.checkedout()
        save(report)
    assert report["shutdown_clean"]
