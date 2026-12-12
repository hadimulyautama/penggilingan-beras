"""Real WebKit delta: canonical React Jeda, REST pagination and fallback."""
from pathlib import Path
from urllib.parse import urlsplit,parse_qsl,urlencode
import json,sys,time
from playwright.sync_api import sync_playwright
cfg=json.loads(Path(sys.argv[1]).read_text());origin=cfg['origin'];out=Path(cfg['output'])
def snap(page):
 return page.locator('#riwayat-jeda').evaluate("""n=>({rows:Array.from(n.querySelectorAll('li')).map(x=>({title:x.querySelector('h3').textContent.trim(),person:x.querySelector('strong').textContent.trim(),values:Array.from(x.querySelectorAll('dd'),d=>d.textContent)})),paging:Array.from(n.querySelectorAll('nav a'),a=>({text:a.textContent,query:new URL(a.href).search,hash:new URL(a.href).hash})),page:n.querySelector('nav span')?.textContent||'',dom:Array.from(n.querySelectorAll('*'),e=>[e.tagName.toLowerCase(),e.getAttribute('class')||'',e.getAttribute('aria-label')||'',e.tagName==='DT'?e.textContent:''])})""")
def nojs_snap(page):
 value=snap(page)
 for link in value["paging"]:
  pairs=parse_qsl(link["query"].lstrip("?"),keep_blank_values=True)
  assert ("tab_detail","riwayat") in pairs
  link["query"]="?"+urlencode([(k,v) for k,v in pairs if k!="tab_detail"])
 return value
def context(browser,width=390,js=True):
 c=browser.new_context(viewport={'width':width,'height':1000},is_mobile=width==390,has_touch=width==390,java_script_enabled=js,service_workers='block')
 c.add_cookies([{'name':'produksi_sesi','value':cfg['cookie'],'url':origin}]);c.route('**/*',lambda r:r.continue_() if r.request.url.startswith(origin+'/') else r.abort());return c
init="""(()=>{window.__jeda={frameworkDOM:null,nativeDataDOM:null,reactCommit:null,removed:0,added:0,navRemoved:0,navAdded:0,busyAt:null};new MutationObserver(rs=>{const d=window.__jeda,t=performance.now();if(d.frameworkDOM===null&&document.querySelector('[data-riwayat-sosoh]'))d.frameworkDOM=t;const n=document.querySelector('#riwayat-jeda');if(d.nativeDataDOM===null&&n?.querySelector('li'))d.nativeDataDOM=t;for(const r of rs){if(r.target===n&&r.type==='childList'){const a=[...r.addedNodes].filter(x=>x.nodeType===1).length,b=[...r.removedNodes].filter(x=>x.nodeType===1).length;d.removed+=b;if(d.removed)d.added+=a;if(d.removed&&d.added&&d.reactCommit===null)d.reactCommit=t;}if(r.type==='childList'&&r.target instanceof Element&&r.target.matches('.laporan-nav > .kontrol-halaman > nav.kontrol-tab,.laporan-nav > nav.laporan-nav__jenis')){d.navRemoved+=[...r.removedNodes].filter(x=>x.nodeType===1).length;if(d.navRemoved)d.navAdded+=[...r.addedNodes].filter(x=>x.nodeType===1).length;}if(r.type==='attributes'&&r.attributeName==='aria-busy'&&r.target.getAttribute('aria-busy')==='true')d.busyAt=t;}}).observe(document,{subtree:true,childList:true,attributes:true,attributeFilter:['aria-busy']});})()"""
result={'status':'RUNNING','company':cfg['company'],'profiles':cfg.get('reused_profiles',[]),'physical_Safari':False}
try:
 with sync_playwright() as p:
  b=p.webkit.launch(headless=True);result['browser']=b.version
  try:
   for width in ([] if cfg.get("reused_profiles") else [390,1280]):
    c=context(b,width);page=c.new_page();page.add_init_script(init);errors=[];writes=[];api=[];documents=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    def request(r):
     if r.method not in ['GET','HEAD','OPTIONS'] and not urlsplit(r.url).path.startswith('/monitoring/'):writes.append(urlsplit(r.url).path)
     if r.url.startswith(origin+cfg['api']):api.append(r.url)
     if r.resource_type=='document':documents.append(urlsplit(r.url).path)
    page.on('request',request)
    response=page.goto(origin+cfg['path'],wait_until='networkidle');assert response.status==200
    page.locator('[data-react-jeda-ready="1"]').wait_for(state='attached');page.get_by_role('tab',name='Riwayat',exact=True).click()
    assert snap(page)==cfg['expected']['1'],'Canonical DOM/labels/classes differ on React seed'
    initial=page.evaluate('({probe:window.__jeda,nav:performance.getEntriesByType("navigation").map(x=>({responseStart:x.responseStart,domContentLoaded:x.domContentLoadedEventEnd,load:x.loadEventEnd})),ready:performance.getEntriesByName("padiflow:jeda-ready")[0]?.startTime})')
    result['last_probe']=initial;out.write_text(json.dumps(result,indent=2)+'\n')
    assert initial['probe']['removed']>=3 and initial['probe']['added']>=3,'No strict React DOM commit'
    page.wait_for_function('window.__jeda.navRemoved>0&&window.__jeda.navAdded>0');assert page.locator('[data-react-riwayat="1"]').count()>0
    assert not api,'Seed must avoid a duplicate initial REST read'
    page.evaluate('window.__main=document.querySelector("[data-riwayat-sosoh]");window.__click=performance.now();window.__jeda.busyAt=null')
    started=time.monotonic();page.get_by_role('link',name='Lebih lama',exact=True).click();page.wait_for_url('**halaman_jeda=2**');page.wait_for_function("document.querySelector('#riwayat-jeda nav span')?.textContent==='Halaman 2 / 3'")
    elapsed=(time.monotonic()-started)*1000;assert snap(page)==cfg['expected']['2']
    delta=page.evaluate('({sameMain:window.__main===document.querySelector("[data-riwayat-sosoh]"),busyAfterClick:window.__jeda.busyAt===null?null:window.__jeda.busyAt-window.__click,commitAfterClick:performance.getEntriesByName("padiflow:jeda-commit").at(-1)?.startTime-window.__click})')
    assert delta['sameMain'] and len(documents)==1 and len(api)==1,'Pagination replaced detail or bypassed REST'
    page.go_back();page.wait_for_url('**'+cfg['path']);page.wait_for_function("document.querySelector('#riwayat-jeda nav span')?.textContent==='Halaman 1 / 3'");assert snap(page)==cfg['expected']['1']
    assert page.evaluate('window.__main===document.querySelector("[data-riwayat-sosoh]")') and len(documents)==1 and len(api)==2
    page.reload(wait_until='networkidle');page.locator('[data-react-jeda-ready="1"]').wait_for(state='attached');page.get_by_role('tab',name='Riwayat',exact=True).click();assert snap(page)==cfg['expected']['1']
    assert not errors and not writes,(errors,writes)
    assert page.locator('#riwayat-jeda').evaluate('n=>n.getBoundingClientRect().right<=innerWidth+1')
    result['profiles'].append({'width':width,'canonical_rows_labels_structure_classes_equal':True,'strict_React_commit':True,'existing_navigation_commit_in_new_bundle':True,'zero_duplicate_initial_REST':True,'REST_pagination_preserves_detail_node':True,'back_refresh':True,'initial_ms':initial,'pagination_ms':{'click_to_data_observed':round(elapsed,2),**delta},'page_errors':errors[:],'business_writes':writes[:]});out.write_text(json.dumps(result,indent=2)+'\n');c.close()
   # New-component fallback only; no old navigator matrix rerun.
   result['stage']='mobile-no-JS'
   c=context(b,width=390,js=False);page=c.new_page();events=[]
   page.on('response',lambda r:events.append({'path':urlsplit(r.url).path,'query':urlsplit(r.url).query,'status':r.status}) if urlsplit(r.url).path.startswith(cfg['path']) else None)
   page.goto(origin+cfg['path']+'?tab_detail=riwayat',wait_until='networkidle');assert nojs_snap(page)==cfg['expected']['1']
   link=page.get_by_role('link',name='Lebih lama',exact=True);link.scroll_into_view_if_needed();link.tap()
   page.wait_for_url('**halaman_jeda=2**',wait_until='commit',timeout=5000)
   page.wait_for_function("document.querySelector('#riwayat-jeda nav span')?.textContent==='Halaman 2 / 3'");assert nojs_snap(page)==cfg['expected']['2']
   result['mobile_no_JS']={'activation':'real WebKit touch tap','native_responses':events,'same_data_DOM_classes':True};c.close()
   result['stage']='admin-draft'
   c=context(b,width=1280);c.add_cookies([{'name':'produksi_sesi','value':cfg['admin_cookie'],'url':origin}]);page=c.new_page();writes=[];errors=[]
   page.on('pageerror',lambda e:errors.append(str(e)))
   page.on('request',lambda r:writes.append(urlsplit(r.url).path) if r.method not in ['GET','HEAD','OPTIONS'] and not urlsplit(r.url).path.startswith('/monitoring/') else None)
   page.goto(origin+cfg['path'],wait_until='networkidle');page.locator('[data-react-jeda-ready="1"]').wait_for(state='attached')
   page.locator('[data-rhs-edit]:visible').first.click()
   field=page.locator('input[name=hasil_medium]');reason=page.locator('textarea[name=alasan]')
   assert field.is_visible() and reason.is_visible()
   target=str(round(float(field.input_value())+1,2));draft='Draf Admin sintetis '+str(cfg['company']);field.fill(target);reason.fill(draft)
   page.evaluate('window.__draftField=document.querySelector("input[name=hasil_medium]");window.__draftMain=document.querySelector("[data-riwayat-sosoh]")')
   page.get_by_role('tab',name='Riwayat',exact=True).click();assert snap(page)==cfg['expected']['1']
   page.get_by_role('link',name='Lebih lama',exact=True).click();page.wait_for_function("document.querySelector('#riwayat-jeda nav span')?.textContent==='Halaman 2 / 3'");assert snap(page)==cfg['expected']['2']
   assert page.evaluate('window.__draftField===document.querySelector("input[name=hasil_medium]")&&window.__draftMain===document.querySelector("[data-riwayat-sosoh]")')
   page.get_by_role('tab',name='Hasil',exact=True).click();assert field.input_value()==target and reason.input_value()==draft
   assert not writes and not errors,(writes,errors)
   result['admin_draft']={'same_input_main_nodes':True,'same_number_reason':True,'no_submit_or_business_write':True};c.close()
   result["stage"]="REST503-fallback";out.write_text(json.dumps(result,indent=2)+"\n")
   c=context(b);page=c.new_page();page.goto(origin+cfg['path'],wait_until='networkidle');page.locator('[data-react-jeda-ready="1"]').wait_for(state='attached');page.get_by_role('tab',name='Riwayat',exact=True).click()
   page.route(origin+cfg['api']+'*',lambda r:r.fulfill(status=503,content_type='application/json',body='{"detail":"Synthetic reader unavailable"}'))
   page.get_by_role('link',name='Lebih lama',exact=True).click();page.wait_for_url('**halaman_jeda=2**');page.locator('[data-react-jeda-ready="1"]').wait_for(state='attached');assert snap(page)==cfg['expected']['2'];c.close();result['REST503_native_page_fallback']=True
   result['status']='PASS'
  finally:b.close()
except Exception as e:result.update(status='FAIL',error=str(e)[:3000],last_url=page.url);result['no_JS_events']=locals().get('nojs_events',[])
finally:out.write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({'status':result['status'],'company':cfg['company'],'profiles':len(result['profiles'])}));sys.exit(0 if result['status']=='PASS' else 1)
