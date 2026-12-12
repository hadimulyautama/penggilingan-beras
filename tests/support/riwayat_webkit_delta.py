"""Real official WebKit only; fixture browser and application share one exec network."""
from pathlib import Path
import json,sys,os
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
cfg=json.loads(Path(sys.argv[1]).read_text());origin=cfg["origin"];out=Path(cfg["output"])
assert urlsplit(origin).hostname=="127.0.0.1" and cfg["company"] in (71,72)
result={"status":"RUNNING","engine":"webkit","company":cfg["company"],"profiles":[],"physical_Safari":False,"production":False}
def save():out.write_text(json.dumps(result,indent=2)+"\n")
probe="""(() => {
 const state={originals:null,committed:false};window.__pfReactProbe=state;
 new MutationObserver(()=>{
  const navs=Array.from(document.querySelectorAll('.laporan-nav > .kontrol-halaman > nav.kontrol-tab,.laporan-nav > nav.laporan-nav__jenis'));
  if(!state.originals&&navs.length)state.originals=navs.map(el=>({el,first:el.firstChild}));
  if(state.originals&&state.originals.some(x=>x.el.isConnected&&x.el.dataset.reactRiwayat==='1'&&x.el.firstChild!==x.first))state.committed=true;
 }).observe(document,{subtree:true,childList:true,attributes:true,attributeFilter:['data-react-riwayat']});
})()"""
capture="""() => Array.from(document.querySelectorAll('.laporan-nav nav a,.laporan-nav nav span')).map(x=>({tag:x.tagName,text:x.textContent.trim(),href:x.getAttribute('href'),current:x.getAttribute('aria-current'),disabled:x.getAttribute('aria-disabled'),classes:x.className}))"""
try:
 with sync_playwright() as p:
  assert Path(p.webkit.executable_path).is_file(),"Approved installed WebKit missing"
  browser=p.webkit.launch(headless=True)
  result["version"]=browser.version
  try:
   for width in [390,1280]:
    context=browser.new_context(viewport={"width":width,"height":900},is_mobile=width==390,has_touch=width==390,device_scale_factor=1,service_workers="block")
    context.add_cookies([{"name":"produksi_sesi","value":cfg["cookie"],"url":origin}])
    external=[];writes=[]
    def gate(route):
     u=route.request.url
     if u.startswith(origin+"/") or u.startswith(("data:","about:")):
      if route.request.method not in ("GET","HEAD","OPTIONS") and not urlsplit(u).path.startswith("/monitoring/"):
       writes.append({"method":route.request.method,"path":urlsplit(u).path});route.abort()
      else:route.continue_()
     else:external.append(urlsplit(u).hostname);route.abort()
    context.route("**/*",gate)
    page=context.new_page();errors=[];console=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.on("console",lambda e:console.append(e.text) if e.type=="error" else None)
    page.add_init_script(probe)
    block=lambda r:r.abort()
    page.route("**/riwayat-ui/**",block)
    r=page.goto(origin+"/riwayat?tab=proses&jenis=giling",wait_until="networkidle")
    assert r.status==200 and urlsplit(page.url).path=="/riwayat-giling"
    before=page.evaluate(capture);assert before
    page.unroute("**/riwayat-ui/**",block);errors.clear();console.clear()
    page.reload(wait_until="networkidle")
    page.wait_for_function("window.__pfReactProbe && window.__pfReactProbe.committed===true",timeout=10000)
    page.locator('[data-react-riwayat="1"]').first.wait_for(state="visible")
    page.wait_for_function("!document.querySelector('[data-shell-table-wrap][aria-busy=true]') && !document.querySelector('[data-shell-retry]:not([hidden])')",timeout=15000)
    after=page.evaluate(capture);assert before==after,"React labels/links/access differ from canonical controls"
    assert page.locator('.laporan-nav__jenis a[href="/riwayat-sosoh"]').count()==0,"G1 must not gain G2 link"
    roots=page.locator('[data-react-riwayat="1"]').count();assert roots==2
    bounds=page.evaluate("({width:innerWidth,scroll:document.documentElement.scrollWidth})")
    assert bounds["scroll"]<=bounds["width"],"Viewport overflow"
    select=page.locator(".laporan-nav__pilihan")
    if select.is_visible():select.select_option("/riwayat-pengeringan");control="select"
    else:page.locator('.laporan-nav__jenis a[href="/riwayat-pengeringan"]').click();control="link"
    page.wait_for_url("**/riwayat-pengeringan")
    page.locator('[data-react-riwayat="1"]').first.wait_for(state="visible")
    page.go_back();page.wait_for_url("**/riwayat-giling")
    page.locator('[data-tab-riwayat="qc"]').click()
    page.wait_for_url("**/riwayat-qc/gabah-basah")
    page.reload(wait_until="networkidle")
    assert page.locator('[data-tab-riwayat="qc"][aria-current="page"]').count()==1
    page.locator('[data-react-riwayat="1"]').first.wait_for(state="visible")
    page.go_back();page.wait_for_url("**/riwayat-giling")
    assert page.locator('[data-tab-riwayat="proses"][aria-current="page"]').count()==1
    page.reload(wait_until="networkidle")
    assert page.locator('[data-tab-riwayat="proses"][aria-current="page"]').count()==1
    assert page.evaluate("window.__pfReactProbe.committed") is True
    assert not errors,errors
    assert not writes,writes
    result["profiles"].append({"width":width,"mobile_emulation":width==390,"canonical_DOM_equal":True,"React_commit_observed":True,"React_roots":roots,"g2_link_not_exposed":True,"control_used":control,"target":"/riwayat-pengeringan","QC_target":"/riwayat-qc/gabah-basah","back_and_refresh":True,"progressive_data_ready":True,"viewport_overflow":False,"page_errors":errors[:],"console_errors":console[:],"business_writes":writes[:],"external_hosts_blocked":sorted(set(external))})
    save();context.close()
   # Browser-level no-JS fallback, separate from prior backend flag tests.
   context=browser.new_context(viewport={"width":1280,"height":900},java_script_enabled=False,service_workers="block")
   context.add_cookies([{"name":"produksi_sesi","value":cfg["cookie"],"url":origin}])
   context.route("**/*",lambda r:r.continue_() if r.request.url.startswith(origin+"/") else r.abort())
   page=context.new_page();page.goto(origin+"/riwayat?tab=proses&jenis=giling")
   assert page.locator('[data-react-riwayat="1"]').count()==0
   page.locator('[data-tab-riwayat="qc"]').click();page.wait_for_url("**/riwayat-qc/gabah-basah")
   result["no_JS_fallback"]={"canonical_controls_visible":True,"QC_native_navigation":True}
   context.close();result["status"]="PASS"
  finally:
   result["page_errors"]=errors if "errors" in locals() else []
   result["console_errors"]=console if "console" in locals() else []
   try:
    result["diagnostic"]=page.evaluate("""() => ({url:location.pathname,markers:document.querySelectorAll('[data-react-riwayat]').length,selectors:document.querySelectorAll('.laporan-nav > .kontrol-halaman > nav.kontrol-tab,.laporan-nav > nav.laporan-nav__jenis').length,scripts:Array.from(document.scripts).filter(s=>s.src.includes('riwayat-ui')).map(s=>({type:s.type,src:s.src})),navs:Array.from(document.querySelectorAll('.laporan-nav')).map(n=>({tag:n.tagName,children:Array.from(n.children).map(c=>({tag:c.tagName,classes:c.className}))})),probe:window.__pfReactProbe?{committed:window.__pfReactProbe.committed,originals:window.__pfReactProbe.originals?.map(x=>({connected:x.el.isConnected,flag:x.el.dataset.reactRiwayat,replaced:x.el.firstChild!==x.first}))}:null})""")
   except Exception as detail:result["diagnostic_error"]=str(detail)[:600]
   browser.close()
except Exception as e:
 result["status"]="FAIL";result["error"]=str(e)[:4000]
 result["page_errors"]=errors if "errors" in locals() else []
 result["console_errors"]=console if "console" in locals() else []
finally:save()
print(json.dumps({"status":result["status"],"company":cfg["company"],"profiles":len(result["profiles"]),"output":str(out)}))
sys.exit(0 if result["status"]=="PASS" else 1)
