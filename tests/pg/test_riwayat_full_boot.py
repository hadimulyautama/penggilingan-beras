"""Delta applied wiring: actual entrypoint supervisor + worker/web/Rust + real proxy."""
import os,json,time,asyncio,sys,socket,signal,subprocess
from pathlib import Path
import pytest,httpx
from sqlalchemy import select,text
from app.models import Warehouse
from app.web import security
from tests.pg.test_tiket_antrean_produksi import _klien
from tests.pg.test_ruang_perusahaan import siapkan,aktifkan,konfigurasi
from tests.pg.test_halaman_bertahap import _sidik
from hmu_identitas import token
pytestmark=pytest.mark.asyncio
OUT=Path(os.environ["RIWAYAT_HTTP_OUT"])
def save(data):(OUT/"boot-delta.json").write_text(json.dumps(data,indent=2,default=str)+"\n")
def closed(port):
    with socket.socket() as s:s.settimeout(.2);return s.connect_ex(("127.0.0.1",port))!=0
def tree(pid):
    rows=[line.split() for line in subprocess.check_output(["ps","-eo","pid=,ppid=,comm="],text=True).splitlines()]
    selected={pid};prev=0
    while prev!=len(selected):
        prev=len(selected)
        selected.update(int(p) for p,pp,_ in rows if int(pp) in selected)
    return [{"pid":int(p),"parent":int(pp),"comm":name} for p,pp,name in rows if int(p) in selected]
async def test_applied_full_boot_proxy_lifecycle(pg,monkeypatch):
    company=int(os.environ["RIWAYAT_HTTP_COMPANY"]);ports=json.loads(os.environ["FIXTURE_PORTS"])
    repo=Path(__file__).resolve().parents[2]
    report={"status":"RUNNING","company":company,"boots":[],"old112_rerun":False,"old168_rerun":False}
    save(report)
    from app.services.seed import seed_master
    await seed_master()
    async with pg() as db:
        ws={x.kode_fungsi:x.id for x in await db.scalars(select(Warehouse))}
        await db.execute(text("SELECT setval(pg_get_serial_sequence('hmu_companies','id'),:n,false)"),{"n":company});await db.commit()
    room=await siapkan(pg);await aktifkan(pg,room);konfigurasi(monkeypatch,room)
    clients={}
    for label,role,wid in [("admin","admin",None),("g1","operator",ws["g1"]),("g2","operator",ws["g2"])]:
        clients[label]=await _klien(pg,role=role,gudang_id=wid)
    cookies={k:v.cookies.get(security.NAMA_COOKIE) for k,v in clients.items()}
    for c in clients.values():await c.aclose()
    assert room.company_id==company
    modes=[("enabled","1","1",False),("flag_off","0","0",False),("missing_binary","1","0",True)]
    for mode,rust,react,missing in modes:
        part=OUT/mode;part.mkdir();servers=[];files=[]
        e=dict(os.environ);e["PATH"]=str(Path(sys.executable).parent)+":"+e["PATH"];e.update(WEB_CONCURRENCY="1",PORT=str(ports["app"]),HMU_PEKERJA_PORT=str(ports["worker"]),PADIFLOW_RUST_PELANGGAN="0",PADIFLOW_RIWAYAT_RUST=rust,PADIFLOW_RIWAYAT_REACT=react,PADIFLOW_RIWAYAT_RUST_PORT=str(ports["rust"]),FIXTURE_PROXY_PORT=str(ports["proxy"]),FIXTURE_APP_PORT=str(ports["app"]),DB_POOL_SIZE="2",DB_MAX_OVERFLOW="1")
        if missing:e["PADIFLOW_RIWAYAT_RUST_BIN"]=str(part/"absent-binary")
        record={"mode":mode,"status":"RUNNING","ports":ports,"actual_entrypoint":"bash docker/entrypoint.sh python -m app.server","web_concurrency":1,"provider_reader_enabled":False}
        report["boots"].append(record);save(report)
        try:
            for name,cmd in [
                ("app",["bash","docker/entrypoint.sh",sys.executable,"-B","-m","app.server"]),
                ("proxy",["node","tests/support/owned_loopback_proxy.mjs"]),
            ]:
                f=(part/(name+".log")).open("w");files.append(f)
                p=subprocess.Popen(cmd,cwd=repo,env=e,stdout=f,stderr=subprocess.STDOUT,start_new_session=True);servers.append(p)
            server,proxy=servers
            origin=f"http://127.0.0.1:{ports['proxy']}"
            async with httpx.AsyncClient(base_url=origin,trust_env=False,timeout=3,follow_redirects=False) as h:
                deadline=time.monotonic()+35
                while time.monotonic()<deadline:
                    assert server.poll() is None and proxy.poll() is None,"Actual app/proxy exited during startup"
                    try:
                        r=await h.get("/health")
                        if r.status_code==200 and r.json().get("status")=="ok":break
                    except (httpx.HTTPError,ValueError):pass
                    await asyncio.sleep(.1)
                else:raise AssertionError("Full app health not ready")
                health=r.json();assert health["company_id"]==company and health["skema"]["selaras"]
                record["health"]={"status":r.status_code,"company":health["company_id"],"schema_aligned":health["skema"]["selaras"]}
                record["process_tree"]=tree(server.pid);assert len(record["process_tree"])>2
                r=await h.get("/riwayat");assert r.status_code in (302,303) and "/masuk" in r.headers["location"]
                record["guest_redirect"]=r.headers["location"]
                checks=[("g1","/riwayat",303,"/riwayat-giling"),("g2","/laporan-riwayat",303,"/riwayat-sosoh"),("g1","/riwayat?tab=audit",403,None),("admin","/riwayat?tab=audit",303,"/audit"),("admin","/riwayat?tab=",404,None)]
                record["delta_checks"]=[]
                for label,url,status,location in checks:
                    r=await h.get(url,cookies={security.NAMA_COOKIE:cookies[label]})
                    if missing:
                        assert r.status_code==503 and "location" not in r.headers
                    else:
                        assert (r.status_code,r.headers.get("location"))==(status,location),(label,url,r.status_code,r.text[:200])
                        assert (r.headers.get("x-padiflow-riwayat-reader")=="laravel-rust/0.2.0")==(rust=="1")
                    record["delta_checks"].append({"actor":label,"url":url,"status":r.status_code,"location":r.headers.get("location")})
                aid,ver=security.baca_token(cookies["g1"])
                foreign=token.buat_token(security._kunci(),akun_id=aid,versi=ver,umur_detik=3600,ekstra={"company_id":company+1,"ruang_id":room.ruang_id})
                r=await h.get("/riwayat",cookies={security.NAMA_COOKIE:foreign});assert r.status_code in (302,303) and "/masuk" in r.headers["location"]
                record["foreign_company_denied"]=True
                asset=await h.get("/riwayat-ui/riwayat-nav.js")
                assert asset.status_code==(200 if react=="1" else 404)
                record["React_asset_status"]=asset.status_code
                if mode=="enabled":
                    # Full legacy leaf page and React loader through the real proxy.
                    r=await h.get("/riwayat-giling",cookies={security.NAMA_COOKIE:cookies["g1"]})
                    assert r.status_code==200 and "/riwayat-ui/riwayat-nav.js" in r.text,r.text[:200]
                    record["leaf_page_status"]=r.status_code
                    cfg=part/"browser-input.json";cfg.write_text(json.dumps({"origin":origin,"company":company,"cookie":cookies["g1"],"output":str(part/"browser-result.json")}));cfg.chmod(0o600)
                    try:
                        proc=await asyncio.create_subprocess_exec("node","tests/support/riwayat_browser_delta.mjs",str(cfg),cwd=repo,env=e,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.STDOUT)
                        try:stdout,_=await asyncio.wait_for(proc.communicate(),40)
                        except asyncio.TimeoutError:proc.kill();await proc.wait();raise
                        assert proc.returncode==0,stdout.decode()[-2000:]
                        record["browser"]=json.loads((part/"browser-result.json").read_text())
                    finally:cfg.unlink(missing_ok=True)
                record["status"]="PASS"
        finally:
            for p in servers:
                if p.poll() is None:p.terminate()
            for p in servers:
                try:await asyncio.to_thread(p.wait,25)
                except subprocess.TimeoutExpired:
                    os.killpg(p.pid,signal.SIGKILL);await asyncio.to_thread(p.wait);record["forced_kill"]=True
            for f in files:f.close()
            record["exit_codes"]=[p.returncode for p in servers]
            record["ports_closed"]={k:closed(v) for k,v in ports.items()}
            record["shutdown_clean"]=all(record["ports_closed"].values()) and all(x==0 for x in record["exit_codes"]) and not record.get("forced_kill")
            save(report)
        assert record["shutdown_clean"],record
    report.update(status="PASS",pool_checked_out=pg.kw["bind"].sync_engine.pool.checkedout(),note="Real production launcher/entrypoint on Linux host; no OCI engine/image validation. Background jobs confined to synthetic DB.")
    save(report)
