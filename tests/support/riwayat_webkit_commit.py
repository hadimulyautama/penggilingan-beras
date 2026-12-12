"""Strict commit evidence only; full navigation/DOM parity profiles are reused."""
from pathlib import Path
from urllib.parse import urlsplit
import json,sys
from playwright.sync_api import sync_playwright
cfg=json.loads(Path(sys.argv[1]).read_text());origin=cfg["origin"];out=Path(cfg["output"])
assert urlsplit(origin).hostname=="127.0.0.1"
result={"status":"RUNNING","company":cfg["company"],"engine":"webkit","scope":"Strict native-node removal + React child insertion after installation; no repeated navigation matrix","profiles":[],"physical_Safari":False}
init="""(() => {
 const selector='.laporan-nav > .kontrol-halaman > nav.kontrol-tab,.laporan-nav > nav.laporan-nav__jenis';
 const records=new Map();window.__pfStrictCommit={get roots(){return Array.from(records.values());},get complete(){return records.size===2&&Array.from(records.values()).every(x=>x.removedElements>0&&x.addedElements>0);}};
 new MutationObserver(changes=>{
  for(const r of changes){
   if(r.type!=='childList'||!(r.target instanceof Element)||!r.target.matches(selector)||r.target.dataset.reactRiwayat!=='1')continue;
   const v=records.get(r.target)||{removedElements:0,addedElements:0};
   v.removedElements+=Array.from(r.removedNodes).filter(n=>n.nodeType===1).length;
   v.addedElements+=Array.from(r.addedNodes).filter(n=>n.nodeType===1).length;
   records.set(r.target,v);
  }
 }).observe(document,{childList:true,subtree:true});
})()"""
try:
 with sync_playwright() as p:
  browser=p.webkit.launch(headless=True);result["version"]=browser.version
  try:
   for width in [390,1280]:
    context=browser.new_context(viewport={"width":width,"height":900},is_mobile=width==390,has_touch=width==390,service_workers="block")
    context.add_cookies([{"name":"produksi_sesi","value":cfg["cookie"],"url":origin}])
    context.route("**/*",lambda r:r.continue_() if r.request.url.startswith(origin+"/") else r.abort())
    page=context.new_page();page.add_init_script(init);errors=[];gateway=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    def response(r):
     if urlsplit(r.url).path=="/riwayat":gateway.append({"status":r.status,"reader":r.headers.get("x-padiflow-riwayat-reader"),"location":r.headers.get("location")})
    page.on("response",response)
    page.goto(origin+"/riwayat?tab=proses&jenis=giling",wait_until="networkidle")
    page.wait_for_function("window.__pfStrictCommit && window.__pfStrictCommit.complete",timeout=10000)
    proof=page.evaluate("window.__pfStrictCommit.roots")
    result["last_probe"]={"width":width,"roots":proof,"gateway_events":gateway,"page_errors":errors[:]}
    assert len(proof)==2 and all(x["removedElements"]>0 and x["addedElements"]>0 for x in proof), "Strict child replacement not observed"
    assert urlsplit(page.url).path=="/riwayat-giling", "Browser landed outside canonical target"
    assert not errors,errors
    result["profiles"].append({"width":width,"strict_React_commit":True,"roots":proof,"gateway_events":gateway,"canonical_target":urlsplit(page.url).path,"page_errors":errors[:]})
    out.write_text(json.dumps(result,indent=2)+"\n");context.close()
   result["status"]="PASS"
  finally:browser.close()
except Exception as e:result["status"]="FAIL";result["error"]=str(e)[:2000]
finally:out.write_text(json.dumps(result,indent=2)+"\n")
print(json.dumps({"company":cfg["company"],"status":result["status"],"profiles":len(result["profiles"])}))
sys.exit(0 if result["status"]=="PASS" else 1)
