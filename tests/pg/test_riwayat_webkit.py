"""Browser-only delta; reuse four-worker/backend proof, do not rerun its matrix."""
from pathlib import Path
import asyncio,os,sys,json,subprocess,signal,time
import pytest,httpx
from sqlalchemy import select,text
from app.models import Warehouse
from app.web import security
from tests.pg.test_tiket_antrean_produksi import _klien
from tests.pg.test_ruang_perusahaan import siapkan,aktifkan,konfigurasi
from tests.pg.test_riwayat_full_boot import closed
pytestmark=pytest.mark.asyncio
OUT=Path(os.environ["RIWAYAT_HTTP_OUT"])
def save(d):(OUT/"webkit-delta.json").write_text(json.dumps(d,indent=2)+"\n")
async def test_native_riwayat_real_webkit(pg,monkeypatch):
 company=int(os.environ["RIWAYAT_HTTP_COMPANY"]);ports=json.loads(os.environ["FIXTURE_PORTS"]);repo=Path(__file__).resolve().parents[2]
 report={"status":"RUNNING","company":company,"session_nonce":os.environ["COEXIST_NONCE"],"owned_session_groups":[],"browser_process":None,"old_fourworker_6boots_112_168_rerun":False}
 save(report)
 from app.services.seed import seed_master
 await seed_master()
 async with pg() as db:
  ws={x.kode_fungsi:x.id for x in await db.scalars(select(Warehouse))}
  await db.execute(text("SELECT setval(pg_get_serial_sequence('hmu_companies','id'),:n,false)"),{"n":company});await db.commit()
 room=await siapkan(pg);await aktifkan(pg,room);konfigurasi(monkeypatch,room)
 c=await _klien(pg,role="operator",gudang_id=ws["g1"]);cookie=c.cookies.get(security.NAMA_COOKIE);await c.aclose()
 env=dict(os.environ);env["PATH"]=str(Path(sys.executable).parent)+":"+env["PATH"]
 for k in ["PADIFLOW_RUST_PORT","PADIFLOW_RIWAYAT_RUST_PORT"]:env.pop(k,None)
 env.update(WEB_CONCURRENCY="1",PORT=str(ports["app"]),HMU_PEKERJA_PORT=str(ports["worker"]),PADIFLOW_RUST_PELANGGAN="1",PADIFLOW_RIWAYAT_RUST="1",PADIFLOW_RIWAYAT_REACT="1",FIXTURE_PROXY_PORT=str(ports["proxy"]),FIXTURE_APP_PORT=str(ports["app"]),COEXIST_ROOT_PID=str(os.getpid()),DB_POOL_SIZE="2",DB_MAX_OVERFLOW="1")
 servers=[];files=[];browser=None;cfgpath=OUT/"browser-private.json"
 try:
  for name,cmd in [("app",["bash","docker/entrypoint.sh",sys.executable,"-B","-m","app.server"]),("proxy",["node","tests/support/owned_loopback_proxy.mjs"])]:
   f=(OUT/(name+".log")).open("w");files.append(f)
   servers.append(subprocess.Popen(cmd,cwd=repo,env=env,stdout=f,stderr=subprocess.STDOUT,start_new_session=True));report["owned_session_groups"].append(servers[-1].pid);save(report)
  origin=f"http://127.0.0.1:{ports['proxy']}"
  async with httpx.AsyncClient(base_url=origin,trust_env=False,timeout=3) as h:
   deadline=time.monotonic()+35
   while time.monotonic()<deadline:
    if servers[0].poll() is not None:raise AssertionError("Fixture native startup failed")
    try:
     r=await h.get("/health")
     if r.status_code==200 and r.json().get("status")=="ok":break
    except (httpx.HTTPError,ValueError):pass
    await asyncio.sleep(.1)
   else:raise AssertionError("Fixture health timeout")
   assert r.json()["company_id"]==company
  cfgpath.write_text(json.dumps({"origin":origin,"company":company,"cookie":cookie,"output":str(OUT/"browser-result.json")}));cfgpath.chmod(0o600)
  runtime=Path(os.environ["PADI_WEBKIT_RUNTIME"]);libs=Path(os.environ["PADI_WEBKIT_LIBS"])
  benv={k:v for k,v in os.environ.items() if k in ["PATH","HOME","LANG","LC_ALL"]}
  benv.update(PLAYWRIGHT_BROWSERS_PATH=str(runtime),LD_LIBRARY_PATH=str(libs/"usr/lib/x86_64-linux-gnu"),GTK_DATA_PREFIX=str(libs/"usr"),GSETTINGS_BACKEND="memory",TMPDIR=str(OUT/"tmp"),XDG_CACHE_HOME=str(OUT/"tmp/cache"))
  f=(OUT/"browser.log").open("w");files.append(f)
  browser=subprocess.Popen([os.environ["PADI_WEBKIT_PYTHON"],"-B",str(repo/("tests/support/riwayat_webkit_commit.py" if os.environ.get("PADI_WEBKIT_COMMIT_ONLY")=="1" else "tests/support/riwayat_webkit_delta.py")),str(cfgpath)],cwd=repo,env=benv,stdout=f,stderr=subprocess.STDOUT,start_new_session=True)
  report["browser_process"]=browser.pid;report["owned_session_groups"].append(browser.pid);save(report)
  try:rc=await asyncio.wait_for(asyncio.to_thread(browser.wait),120)
  except asyncio.TimeoutError:os.killpg(browser.pid,signal.SIGTERM);await asyncio.to_thread(browser.wait);raise
  result=json.loads((OUT/"browser-result.json").read_text());report["browser"]=result;save(report)
  assert rc==0 and result["status"]=="PASS",result.get("error","Browser failed")
  assert len(result["profiles"])==2
  report["status"]="PASS"
 finally:
  cfgpath.unlink(missing_ok=True)
  if browser is not None and browser.poll() is None:os.killpg(browser.pid,signal.SIGTERM);await asyncio.to_thread(browser.wait)
  for p in servers:
   if p.poll() is None:p.terminate()
  for p in servers:
   try:await asyncio.to_thread(p.wait,25)
   except subprocess.TimeoutExpired:os.killpg(p.pid,signal.SIGKILL);await asyncio.to_thread(p.wait);report["forced_kill"]=True
  for f in files:f.close()
  report["exit_codes"]=[p.returncode for p in servers]
  report["ports_closed"]={k:closed(v) for k,v in ports.items() if k in ["app","worker","proxy"]}
  report["shutdown_clean"]=report["exit_codes"]==[0,0] and all(report["ports_closed"].values()) and not report.get("forced_kill")
  report["private_browser_input_removed"]=not cfgpath.exists();report["pool_checked_out"]=pg.kw["bind"].sync_engine.pool.checkedout();save(report)
 assert report["shutdown_clean"]
