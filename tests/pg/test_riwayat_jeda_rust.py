"""New Giling Jeda read migration: canonical DB oracle, native HTML and WebKit only."""
from pathlib import Path
from datetime import datetime,timedelta,timezone
import os,json,sys,time,math,asyncio,subprocess,signal,hashlib,base64,hmac
import pytest,pytest_asyncio,httpx
from sqlalchemy import select,text
from app.models import Warehouse,User,MillingProcess,JedaProses,JedaCatatan,ProduksiAkun
from app.web import security
from app.config import settings
from tests.pg.test_riwayat_giling import pabrik,_giling_selesai
from tests.pg.test_tiket_antrean_produksi import _klien
from tests.pg.test_ruang_perusahaan import siapkan,aktifkan,konfigurasi
from tests.pg.test_riwayat_full_boot import closed
from tests.pg.test_halaman_bertahap import _sidik
from app.services.riwayat_jeda import riwayat_jeda
from bs4 import BeautifulSoup
pytestmark=pytest.mark.asyncio
OUT=Path(os.environ["RIWAYAT_HTTP_OUT"])
def save(d):(OUT/"jeda-delta.json").write_text(json.dumps(d,indent=2,default=str)+"\n")
def b64(x):return base64.urlsafe_b64encode(x).decode().rstrip("=")
def shape(html):
 s=BeautifulSoup(html,"html.parser").select_one("#riwayat-jeda");assert s
 from urllib.parse import urlsplit
 return {"rows":[{"title":li.select_one("h3").get_text().strip(),"person":li.select_one("strong").get_text().strip(),"values":[d.get_text() for d in li.select("dd")]} for li in s.select("li")],"paging":[{"text":a.get_text(),"query":urlsplit(a["href"]).query and "?"+urlsplit(a["href"]).query or "","hash":"#"+urlsplit(a["href"]).fragment if urlsplit(a["href"]).fragment else ""} for a in s.select("nav a")],"page":s.select_one("nav span").get_text() if s.select_one("nav span") else ""}
@pytest_asyncio.fixture(autouse=True)
async def masters(pg):
 from app.services.seed import seed_master
 await seed_master()
async def test_jeda_new_slice(pg,pabrik,monkeypatch):
 company=int(os.environ["RIWAYAT_HTTP_COMPANY"]);ports=json.loads(os.environ["FIXTURE_PORTS"]);repo=Path(__file__).resolve().parents[2]
 report={"status":"RUNNING","company":company,"session_nonce":os.environ["COEXIST_NONCE"],"owned_session_groups":[],"browser_process":None,"old_tests_rerun":False,"oracle_cases":[]};save(report)
 code=await _giling_selesai(pg,pabrik)
 async with pg() as db:
  proc=await db.scalar(select(MillingProcess).where(MillingProcess.kode_proses==code));pid=proc.id
  proc.waktu_mulai=datetime(2021,11,6,tzinfo=timezone.utc);proc.waktu_selesai=datetime(2021,11,8,tzinfo=timezone.utc)
  blank=User(nama="",role="operator",status="nonaktif");db.add(blank);await db.flush()
  for i in range(43):
   at=datetime(2021,11,7,5,30,tzinfo=timezone.utc)+timedelta(seconds=(i//2)*60)
   j=JedaProses(jenis="giling",milling_process_id=pid,mulai=at,selesai=at+timedelta(seconds=10) if i%2==0 else None,sebab=f"Sebab sintetis {company} / {i}",dicatat_oleh=blank.id if i%7==0 else pabrik["user"],created_at=at+timedelta(days=1),dibatalkan_pada=at if i%11==0 else None)
   db.add(j);await db.flush()
   if i%4:
    for k,action in enumerate(["hentikan","kondisi","lanjutkan","akhir_proses","penutupan_lama","aksi_lama"]):
     db.add(JedaCatatan(jeda_id=j.id,aksi=action,waktu_kejadian=at+timedelta(seconds=k//2),dicatat_pada=at+timedelta(hours=2),dicatat_oleh=None if k==2 else blank.id if k==3 else pabrik["user"],sebab=f"Kondisi {k}",catatan="Catatan\né ∙ <aman>" if k%2 else "",alasan_terlambat="Terlambat lintas hari" if k==1 else None,dibatalkan_pada=at if k==2 else None))
  await db.execute(text("SELECT setval(pg_get_serial_sequence('hmu_companies','id'),:n,false)"),{"n":company});await db.commit()
 room=await siapkan(pg);await aktifkan(pg,room);konfigurasi(monkeypatch,room)
 async with pg() as db:wid=(await db.scalar(select(Warehouse).where(Warehouse.kode_fungsi=="g1"))).id;g2=(await db.scalar(select(Warehouse).where(Warehouse.kode_fungsi=="g2"))).id
 clients={name:await _klien(pg,role=role,gudang_id=wh) for name,role,wh in [("g1","operator",wid),("g2","operator",g2),("admin","admin",None)]}
 cookies={k:v.cookies.get(security.NAMA_COOKIE) for k,v in clients.items()};aid,version=security.baca_token(cookies["g1"])
 async with pg() as db:a=await db.get(ProduksiAkun,aid);actor=a.user_id
 # Native full-page oracle with the new slice explicitly disabled.
 monkeypatch.setenv("PADIFLOW_RIWAYAT_JEDA_RUST","0")
 expected={}
 for page in ["1","2"]:
  r=await clients["g1"].get(f"/riwayat-giling/{pid}"+("" if page=="1" else "?halaman_jeda="+page),follow_redirects=False);assert r.status_code==200
  expected[page]=shape(r.text)
 for c in clients.values():await c.aclose()
 env=dict(os.environ);env["PATH"]=str(Path(sys.executable).parent)+":"+env["PATH"]
 for k in ["PADIFLOW_RUST_PORT","PADIFLOW_RIWAYAT_RUST_PORT"]:env.pop(k,None)
 env.update(WEB_CONCURRENCY="1",PORT=str(ports["app"]),HMU_PEKERJA_PORT=str(ports["worker"]),PADIFLOW_RUST_PELANGGAN="1",PADIFLOW_RIWAYAT_RUST="1",PADIFLOW_RIWAYAT_JEDA_RUST="1",PADIFLOW_RIWAYAT_REACT="1",FIXTURE_PROXY_PORT=str(ports["proxy"]),FIXTURE_APP_PORT=str(ports["app"]),COEXIST_ROOT_PID=str(os.getpid()),DB_POOL_SIZE="2",DB_MAX_OVERFLOW="1")
 servers=[];files=[];browser=None;cfgpath=OUT/"browser-private.json"
 try:
  for name,cmd in [("app",["bash","docker/entrypoint.sh",sys.executable,"-B","-m","app.server"]),("proxy",["node","tests/support/owned_loopback_proxy.mjs"])]:
   f=(OUT/(name+".log")).open("w");files.append(f);servers.append(subprocess.Popen(cmd,cwd=repo,env=env,stdout=f,stderr=subprocess.STDOUT,start_new_session=True));report["owned_session_groups"].append(servers[-1].pid);save(report)
  origin=f"http://127.0.0.1:{ports['proxy']}"
  from tests.pg.test_riwayat_four_worker_coexist import readers
  bins={env["PADIFLOW_RIWAYAT_RUST_BIN"]:"riwayat"}
  async with httpx.AsyncClient(base_url=origin,trust_env=False,timeout=8,follow_redirects=False) as h:
   deadline=time.monotonic()+40
   while time.monotonic()<deadline:
    try:
     r=await h.get("/health");found=readers(servers[0].pid,bins)
     if r.status_code==200 and r.json().get("status")=="ok" and len(found)==1:break
    except (httpx.HTTPError,ValueError):pass
    await asyncio.sleep(.1)
   else:raise AssertionError("Jeda fixture startup failed")
   child=found[0];monkeypatch.setenv("COEXIST_ROOT_PID",str(os.getpid()));monkeypatch.setenv("COEXIST_VERIFIED_PORTS",str(child["port"]))
   raw=(Path("/proc")/str(child["pid"])/"environ").read_bytes().split(b"\0");childenv=dict(x.decode().split("=",1) for x in raw if b"=" in x);secret=childenv["PADIFLOW_RUST_SECRET"].encode();del raw,childenv
   url=f"http://127.0.0.1:{child['port']}/api/v1/riwayat/jeda"
   def make_payload(page="1",**changes):
    return dict(actor=actor,account_id=aid,session_version=version,process_id=pid,halaman=page,zone=settings.app_timezone,admin=False,warehouse=wid,warehouse_filter=None,**changes)
   def proof(data,**changes):
    ed=b64(json.dumps(data,ensure_ascii=False,separators=(",",":")).encode());path=f"/riwayat-giling/{data['process_id']}#jeda-v1:"+hashlib.sha256(ed.encode()).hexdigest()
    p={**room.klaim(),"actor":data["actor"],"exp":int(time.time())+2,"path":path,"ability":"riwayat-jeda:baca","contract":1,**changes};ep=b64(json.dumps(p,separators=(",",":")).encode());return ed,{"x-reader-proof":ep,"x-reader-signature":b64(hmac.new(secret,ep.encode(),hashlib.sha256).digest())}
   before=await _sidik(pg)
   prefix_path=Path(os.environ["COEXIST_ARTIFACT_ROOT"])/"JEDA-READ-PREFIX-A.json"
   if company==71 and prefix_path.is_file():
    prefix=json.loads(prefix_path.read_text());root=Path(os.environ["COEXIST_ARTIFACT_ROOT"])
    assert all(hashlib.sha256((root/k).read_bytes()).hexdigest()==v for k,v in prefix["sha256"].items()),"Reuse source differs"
    report.update(prefix["result"]);report["reused_prefix"]=prefix["source"]
   else:
    async with httpx.AsyncClient(trust_env=False,timeout=4,follow_redirects=False) as rpc:
     for raw_page in [None,"","abc","-2","0","1","2","3","4","999999999999999999999999999999999"," ２ ","+2","1_0"]:
      try:n=str(int(raw_page if raw_page is not None else "1"))
      except (TypeError,ValueError):n="1"
      async with pg() as db:oracle=await riwayat_jeda(db,jenis="giling",id_=pid,params={} if raw_page is None else {"halaman_jeda":raw_page})
      data=make_payload(n);ed,hdr=proof(data);r=await rpc.post(url,json={"payload":ed},headers=hdr);assert r.status_code==200,r.text
      assert r.json()==oracle,(raw_page,r.json(),oracle)
      report["oracle_cases"].append({"raw_page":raw_page,"halaman":oracle["halaman"],"items":len(oracle["items"]),"jumlah":oracle["jumlah"]})
     save(report)
     report["guards"]=[]
     for label,kwargs in [("foreign-company",{"company_id":company+1}),("foreign-room",{"ruang_id":"not-this-room"}),("expired",{"exp":int(time.time())-1}),("purpose",{"ability":"riwayat-navigasi:baca"}),("actor",{"actor":actor+999})]:
      ed,hdr=proof(make_payload(),**kwargs);r=await rpc.post(url,json={"payload":ed},headers=hdr);assert r.status_code==403 and "location" not in r.headers;report["guards"].append(label)
     ed,hdr=proof(make_payload());r=await rpc.post(url,json={"payload":ed});assert r.status_code==403;report["guards"].append("unsigned")
     bad=make_payload();bad["warehouse"]=g2;ed,hdr=proof(bad);r=await rpc.post(url,json={"payload":ed},headers=hdr);assert r.status_code==403;report["guards"].append("facility")
     bad=make_payload();bad["session_version"]+=1;ed,hdr=proof(bad);r=await rpc.post(url,json={"payload":ed},headers=hdr);assert r.status_code==403;report["guards"].append("stale-session")
     timings=[]
     for _ in range(25):
      ed,hdr=proof(make_payload());started=time.perf_counter();r=await rpc.post(url,json={"payload":ed},headers=hdr);timings.append((time.perf_counter()-started)*1000);assert r.status_code==200
     report["private_API_profile"]={"n":25,"p95_ms":round(sorted(timings)[math.ceil(.95*25)-1],2),"max_ms":round(max(timings),2),"fixture":"43 pauses, mixed six-event/legacy rows; synthetic only","production_representative":False}
    for name,status in [("g1",200),("g2",403)]:
     r=await h.get(f"/riwayat-giling/{pid}",cookies={security.NAMA_COOKIE:cookies[name]});assert r.status_code==status
     if status==200:assert r.headers.get("x-padiflow-jeda-reader")=="laravel-rust/0.2.0" and shape(r.text)==expected["1"]
    report["native_entry_status"]={"g1":200,"g2":403,"same_URL":True}
   prefix_ui=Path(os.environ["COEXIST_ARTIFACT_ROOT"])/"JEDA-UI-PREFIX-B.json"
   if company==71 and prefix_ui.is_file():
    accepted=json.loads(prefix_ui.read_text());root=Path(os.environ["COEXIST_ARTIFACT_ROOT"])
    assert all(hashlib.sha256((root/k).read_bytes()).hexdigest()==v for k,v in accepted["sha256"].items()),"Browser reuse source differs"
    report.update(accepted["result"]);report["reused_browser"]=accepted["source"]
    # New assertion delta: canonical telemetry stays active; verify a fresh read reaches Rust.
    r=await h.get(f"/riwayat-giling/{pid}",cookies={security.NAMA_COOKIE:cookies["g1"]})
    assert r.status_code==200 and r.headers.get("x-padiflow-jeda-reader")=="laravel-rust/0.2.0" and shape(r.text)==expected["1"]
   else:
    # New delta: a rejected correction redisplays the same reader, without reaching a writer.
    from app.web import csrf
    nonce=h.cookies.get(csrf.NAMA_COOKIE);assert nonce
    token=csrf.untuk_sesi(nonce,security.baca_token(cookies["admin"]),"")
    r=await h.post(f"/riwayat-giling/{pid}/koreksi",cookies={security.NAMA_COOKIE:cookies["admin"]},headers={"origin":origin},data={csrf.NAMA_FIELD:token,"wajib_periksa":"1"})
    assert r.status_code==422 and "location" not in r.headers,r.status_code
    assert r.headers.get("x-padiflow-jeda-reader")=="laravel-rust/0.2.0" and shape(r.text)==expected["1"]
    report["rejected_correction_redisplay"]={"status":422,"same_history":True,"writer_not_reached":True};save(report)
    cfgpath.write_text(json.dumps({"origin":origin,"company":company,"cookie":cookies["g1"],"path":f"/riwayat-giling/{pid}","expected":expected,"output":str(OUT/"browser-result.json")}));cfgpath.chmod(0o600)
    libs=Path(os.environ["PADI_WEBKIT_LIBS"]);benv={k:v for k,v in os.environ.items() if k in ["PATH","HOME","LANG","LC_ALL"]};benv.update(PLAYWRIGHT_BROWSERS_PATH=os.environ["PADI_WEBKIT_RUNTIME"],LD_LIBRARY_PATH=str(libs/"usr/lib/x86_64-linux-gnu"),GTK_DATA_PREFIX=str(libs/"usr"),GSETTINGS_BACKEND="memory",TMPDIR=str(OUT/"tmp"),XDG_CACHE_HOME=str(OUT/"tmp/cache"))
    f=(OUT/"browser.log").open("w");files.append(f);browser=subprocess.Popen([os.environ["PADI_WEBKIT_PYTHON"],"-B",str(repo/"tests/support/riwayat_jeda_webkit.py"),str(cfgpath)],cwd=repo,env=benv,stdout=f,stderr=subprocess.STDOUT,start_new_session=True);report["browser_process"]=browser.pid;report["owned_session_groups"].append(browser.pid);save(report)
    rc=await asyncio.wait_for(asyncio.to_thread(browser.wait),100);report["browser"]=json.loads((OUT/"browser-result.json").read_text());save(report);assert rc==0,report["browser"].get("error")
   after=await _sidik(pg);report["changed_tables"]=[k for k in before if before[k]!=after[k]]
   telemetry={"hmu_monitoring_sources","hmu_usage_events"}
   report["changed_business_tables"]=[k for k in report["changed_tables"] if k not in telemetry]
   report["canonical_monitoring_tables"]=sorted(telemetry.intersection(report["changed_tables"]))
   assert not report["changed_business_tables"],report["changed_business_tables"]
   # Stop only this slice worker: enabled feature must fail closed, not fall back silently.
   os.kill(child["pid"],signal.SIGTERM)
   deadline=time.monotonic()+6
   while time.monotonic()<deadline and not closed(child["port"]):await asyncio.sleep(.1)
   r=await h.get(f"/riwayat-giling/{pid}",cookies={security.NAMA_COOKIE:cookies["g1"]});assert r.status_code==503 and "location" not in r.headers
   report["worker_failure"]="503 without Location";report["status"]="PASS"
 finally:
  cfgpath.unlink(missing_ok=True)
  if browser is not None and browser.poll() is None:os.killpg(browser.pid,signal.SIGTERM);await asyncio.to_thread(browser.wait)
  for p in servers:
   if p.poll() is None:p.terminate()
  for p in servers:
   try:await asyncio.to_thread(p.wait,25)
   except subprocess.TimeoutExpired:os.killpg(p.pid,signal.SIGKILL);await asyncio.to_thread(p.wait);report["forced_kill"]=True
  for f in files:f.close()
  report["exit_codes"]=[p.returncode for p in servers];report["ports_closed"]={k:closed(v) for k,v in ports.items() if k in ["app","worker","proxy"]};report["shutdown_clean"]=report["exit_codes"]==[0,0] and all(report["ports_closed"].values()) and not report.get("forced_kill");report["private_browser_input_removed"]=not cfgpath.exists();report["pool_checked_out"]=pg.kw["bind"].sync_engine.pool.checkedout();save(report)
 assert report["shutdown_clean"]
