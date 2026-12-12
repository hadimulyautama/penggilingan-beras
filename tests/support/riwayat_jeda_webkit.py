"""Delta WebKit: existing Giling pause-history section, no new UI."""
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
import json,sys,time
from playwright.sync_api import sync_playwright
cfg=json.loads(Path(sys.argv[1]).read_text());origin=cfg["origin"];out=Path(cfg["output"])
def snap(page):
 return page.locator("#riwayat-jeda").evaluate("""n=>({rows:Array.from(n.querySelectorAll('li')).map(x=>({title:x.querySelector('h3').textContent.trim(),person:x.querySelector('strong').textContent.trim(),values:Array.from(x.querySelectorAll('dd'),d=>d.textContent)})),paging:Array.from(n.querySelectorAll('nav a'),a=>({text:a.textContent,query:new URL(a.href).search,hash:new URL(a.href).hash})),page:n.querySelector('nav span')?.textContent||''})""")
result={"status":"RUNNING","company":cfg["company"],"profiles":[],"physical_Safari":False}
try:
 with sync_playwright() as p:
  browser=p.webkit.launch(headless=True);result["version"]=browser.version
  try:
   for width in [390,1280]:
    context=browser.new_context(viewport={"width":width,"height":1000},is_mobile=width==390,has_touch=width==390,service_workers="block")
    context.add_cookies([{"name":"produksi_sesi","value":cfg["cookie"],"url":origin}])
    context.route("**/*",lambda r:r.continue_() if r.request.url.startswith(origin+"/") else r.abort())
    page=context.new_page();errors=[];business=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.on("request",lambda r:business.append(urlsplit(r.url).path) if r.method not in ["GET","HEAD","OPTIONS"] and not urlsplit(r.url).path.startswith("/monitoring/") else None)
    response=page.goto(origin+cfg["path"],wait_until="networkidle")
    assert response.status==200 and response.headers.get("x-padiflow-jeda-reader")=="laravel-rust/0.2.0"
    page.get_by_role("tab",name="Riwayat",exact=True).click()
    page.locator("#riwayat-jeda").wait_for(state="visible")
    first=snap(page);assert first==cfg["expected"]["1"],"First page differs from canonical renderer"
    started=time.monotonic();page.get_by_role("link",name="Lebih lama",exact=True).click()
    page.wait_for_url("**halaman_jeda=2**");page.locator("#riwayat-jeda nav span").wait_for(state="visible")
    page.wait_for_function("document.querySelector('#riwayat-jeda nav span')?.textContent.trim()==='Halaman 2 / 3'")
    click_ms=(time.monotonic()-started)*1000
    assert snap(page)==cfg["expected"]["2"],"Second page differs from canonical renderer"
    page.reload(wait_until="networkidle");assert snap(page)==cfg["expected"]["2"]
    page.go_back(wait_until="networkidle");page.wait_for_url("**"+cfg["path"]);page.get_by_role("tab",name="Riwayat",exact=True).click();assert snap(page)==cfg["expected"]["1"]
    assert not errors and not business,(errors,business)
    bounds=page.locator("#riwayat-jeda").evaluate("n=>({right:n.getBoundingClientRect().right,width:innerWidth})")
    assert bounds["right"]<=bounds["width"]+1
    result["profiles"].append({"width":width,"canonical_rows_pagination_equal":True,"reader":"laravel-rust/0.2.0","pagination_back_refresh":True,"section_fits":True,"click_to_page2_ms":round(click_ms,2),"page_errors":errors[:],"business_writes":business[:]})
    out.write_text(json.dumps(result,indent=2)+"\n");context.close()
   result["status"]="PASS"
  finally:browser.close()
except Exception as e:result["status"]="FAIL";result["error"]=str(e)[:3000]
finally:out.write_text(json.dumps(result,indent=2)+"\n")
print(json.dumps({"status":result["status"],"company":cfg["company"],"profiles":len(result["profiles"])}))
sys.exit(0 if result["status"]=="PASS" else 1)
