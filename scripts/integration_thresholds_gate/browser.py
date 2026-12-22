"""Synthetic UI-only delta; real session, same loopback as the fixture owner."""
import asyncio,json,os,re
from pathlib import Path
from urllib.parse import urlsplit,urljoin,parse_qs
from playwright.async_api import async_playwright,expect
Q=Path('/out')
def http_fact(url,origin,status,method,at):
    try:
        u,o=urlsplit(url),urlsplit(origin)
        if u.username or u.password or (u.scheme,u.hostname,u.port)!=(o.scheme,o.hostname,o.port):return None
        aliases={'/':'root','/masuk':'login','/pengaturan':'settings','/pengaturan/integrasi':'integration'}
        name=aliases.get(u.path)
        if name is None and re.fullmatch(r'/barang-keluar/[0-9]+/retur',u.path):name='return_form'
        if name is None or type(status) is not int or not 100<=status<=599 or method not in ('GET','POST') or not re.fullmatch(r'[A-Za-z_]{1,64}',at):return None
        return {'path':name,'status':status,'method':method,'at':at}
    except (ValueError,TypeError):return None

def login_request_event(url,origin,method,event,at):
    try:
        u,o=urlsplit(url),urlsplit(origin)
        if u.username or u.password or (u.scheme,u.hostname,u.port)!=(o.scheme,o.hostname,o.port) or u.path!='/masuk' or method!='POST':return None
        if event not in ('started','failed') or not re.fullmatch(r'[A-Za-z_]{1,64}',at):return None
        return {'event':event,'at':at}
    except (ValueError,TypeError):return None

def signed_in_destination(url,origin):
    try:
        u,o=urlsplit(url),urlsplit(origin)
        return not (u.username or u.password) and (u.scheme,u.hostname,u.port)==(o.scheme,o.hostname,o.port) and u.path=='/'
    except (ValueError,TypeError):return False

def blocked_category(resource_type):
    return 'origin_navigation_blocked' if resource_type=='document' else 'origin_asset_blocked' if resource_type in ('script','stylesheet','image','font','media') else 'origin_other_blocked'

def return_anchor_valid(href,origin,oid):
    try:
        if not isinstance(href,str) or not href:return False
        u,o=urlsplit(urljoin(origin,href)),urlsplit(origin)
        return not (u.username or u.password) and (u.scheme,u.hostname,u.port)==(o.scheme,o.hostname,o.port) and u.path=='/barang-keluar/'+str(oid)+'/retur' and parse_qs(u.query).get('tab_detail')==['barang'] and u.fragment=='panel-barang'
    except (ValueError,TypeError):return False

async def open_return_goods(page,origin,oid,mark):
    mark('return_anchor_contract');anchor=page.get_by_role('tab',name='Barang',exact=True)
    await expect(anchor).to_be_visible()
    assert return_anchor_valid(await anchor.get_attribute('href'),origin,oid),'RETURN_ANCHOR_CONTRACT'
    mark('return_anchor_click')
    async with page.expect_navigation(wait_until='domcontentloaded'):
        await anchor.click() # normal existing no-JS navigation, never force/direct query goto
    mark('return_anchor_destination')
    assert return_anchor_valid(page.url,origin,oid),'RETURN_ANCHOR_DESTINATION'
    await expect(page.locator('#panel-barang')).to_be_visible()
    await expect(page.locator('#form-pengajuan-retur')).to_be_visible()

# Private QA proposal: existing operator flow, no DOM focus/scroll/submit mutation.
REACT_COMMIT_OBSERVER="(()=>{let current=null;window.__pfQaSettingsCommit=false;new MutationObserver(records=>{const target=document.querySelector(\"[data-integration-settings]\");if(target!==current){current=target;window.__pfQaSettingsCommit=false;}if(!target||location.pathname!==\"/pengaturan/integrasi\")return;for(const r of records)if(r.target===target&&Array.from(r.removedNodes).some(n=>n instanceof Element&&n.matches(\"form[action=\\\"/pengaturan/integrasi\\\"]\")))window.__pfQaSettingsCommit=true;}).observe(document,{childList:true,subtree:true});})();"
OP_STAGES=('anchor_ready','anchor_clicked','quantity_ready','quantity_clicked','quantity_typed','submit_ready','submit_clicked','response','message','after_submit')
OP_FAILURES=('ROUTE','AMOUNT','WHEEL_LIMIT','WHEEL_NO_PROGRESS','HIDDEN_TARGET','OBSCURED_TARGET','LAYOUT_MOVING','FORM_INVALID','FOCUS','VALUE','RESPONSE','POST_COUNT','TIMEOUT','WHEEL_UNSUPPORTED','STATE_UNAVAILABLE','OTHER')
OP_RECT=('x','y','w','h')
async def operator_snapshot(page,kind,amount):
    return await page.evaluate("""({kind,amount}) => {
      const isi=document.getElementById('isi-halaman'),f=document.getElementById('form-pengajuan-retur'),q=f&&f.querySelector('input[name=jumlah]');
      const selectors={anchor:'[role=tab][aria-controls=panel-barang]',quantity:'#form-pengajuan-retur input[name=jumlah]',submit:'#form-pengajuan-retur button[type=submit]'};
      const nodes=document.querySelectorAll(selectors[kind]),t=nodes.length===1?nodes[0]:null,panel=document.getElementById('panel-barang');
      const rect=e=>{if(!e)return null;const r=e.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height}};
      const ir=rect(isi),tr=rect(t),pr=rect(panel),clip=ir&&{x:Math.max(0,ir.x)+3,y:Math.max(0,ir.y)+3,w:Math.min(innerWidth,ir.x+ir.w)-Math.max(0,ir.x)-6,h:Math.min(innerHeight,ir.y+ir.h)-Math.max(0,ir.y)-6};
      const inside=!!(tr&&clip&&tr.w>0&&tr.h>0&&clip.w>0&&clip.h>0&&tr.x>=clip.x&&tr.y>=clip.y&&tr.x+tr.w<=clip.x+clip.w&&tr.y+tr.h<=clip.y+clip.h);
      const hit=inside&&document.elementFromPoint(tr.x+tr.w/2,tr.y+tr.h/2),a=document.activeElement;
      let wheelPoint=null;
      for(const point of clip?[[clip.x+4,clip.y+clip.h*.65],[clip.x+clip.w-4,clip.y+clip.h*.65],[clip.x+4,clip.y+clip.h*.4],[clip.x+clip.w/2,clip.y+clip.h*.65]]:[]){
        const under=document.elementFromPoint(point[0],point[1]);
        if(isi&&under&&isi.contains(under)&&!under.closest('input,select,textarea,button,a,label,summary,[role=button],[contenteditable=true]')){wheelPoint={x:point[0],y:point[1]};break;}
      }
      const round=n=>Math.round(n*10)/10,rnd=r=>r&&Object.fromEntries(Object.entries(r).map(([k,v])=>[k,round(v)]));
      return {kind,count:nodes.length,isi_present:!!isi,isi_auto:!!(isi&&['auto','scroll'].includes(getComputedStyle(isi).overflowY)),wheel_inside:!!wheelPoint,target_inside:inside,target_hit:!!(hit&&t&&(t===hit||t.contains(hit))),enabled:!!(t&&!t.matches(':disabled')&&t.getAttribute('aria-disabled')!=='true'),form_valid:!!(f&&f.matches(':valid')),owner_ok:!!(t&&f&&t.form===f),value_ok:!!(q&&q.value===amount),focus:a===q?'quantity':a===t&&kind==='submit'?'submit':a&&a.tagName==='TEXTAREA'?'textarea':a===document.body?'body':'other',input_focused:!!(a===q),wheel_point:rnd(wheelPoint),clip:rnd(clip),target:rnd(tr),panel:rnd(pr),scroll:isi?round(isi.scrollTop):null,scroll_height:isi?round(isi.scrollHeight):null,client_height:isi?round(isi.clientHeight):null,window_x:round(scrollX),window_y:round(scrollY),visual_x:visualViewport?round(visualViewport.offsetLeft):null,visual_y:visualViewport?round(visualViewport.offsetTop):null};
    }""",{'kind':kind,'amount':amount})

class OperatorQAError(Exception):
    pass

def operator_error(code):
    raise OperatorQAError(code)

def operator_record(row,stage,state):
    if len(row['snapshots'])>=48:operator_error('STATE_UNAVAILABLE')
    row['snapshots'].append({'ordinal':len(row['snapshots'])+1,'stage':stage,'state':state})

def operator_route(page,origin,oid,selected=False,exact=None):
    try:
        u,o=urlsplit(page.url),urlsplit(origin)
        good=not(u.username or u.password) and (u.scheme,u.hostname,u.port)==(o.scheme,o.hostname,o.port) and u.path=='/barang-keluar/'+str(oid)+'/retur'
        if selected:good=good and return_anchor_valid(page.url,origin,oid)
        if exact is not None:good=good and page.url==exact
        if not good:operator_error('ROUTE')
    except ValueError:operator_error('ROUTE')

async def operator_ready(page,kind,amount,row):
    for attempt in range(11):
        state=await operator_snapshot(page,kind,amount)
        if state['count']!=1 or not state['isi_present'] or not state['isi_auto']:operator_error('HIDDEN_TARGET')
        if not state['enabled']:operator_error('HIDDEN_TARGET')
        if state['target_inside']:
            if not state['target_hit']:operator_error('OBSCURED_TARGET')
            await asyncio.sleep(.08)
            settled=await operator_snapshot(page,kind,amount)
            if not settled['target_inside'] or not settled['target_hit'] or settled['target']!=state['target'] or settled['scroll']!=state['scroll']:operator_error('LAYOUT_MOVING')
            return settled
        if row['wheel_count']>=10 or attempt==10:operator_error('WHEEL_LIMIT')
        clip=state['clip'];target=state['target']
        if not clip or not target or not state['wheel_inside']:operator_error('HIDDEN_TARGET')
        if target['h']>clip['h'] or target['w']>clip['w']:operator_error('HIDDEN_TARGET')
        delta=-320 if target['y']<clip['y'] else 320
        point=state['wheel_point'];await page.mouse.move(point['x'],point['y'])
        try:await page.mouse.wheel(0,delta)
        except Exception as exc:
            # No DOM-scroll fallback. Do not export exception text.
            if 'not supported' in str(exc).lower():operator_error('WHEEL_UNSUPPORTED')
            raise
        row['wheel_count']+=1;previous=None;last=state
        for _ in range(6):
            await asyncio.sleep(.08);last=await operator_snapshot(page,kind,amount)
            key=(last['scroll'],last['target'])
            if last['scroll']!=state['scroll'] and key==previous:break
            previous=key
        operator_record(row,'wheel_'+kind,last)
        if last['scroll']==state['scroll']:operator_error('WHEEL_NO_PROGRESS')
    operator_error('WHEEL_LIMIT')

async def operator_normal_click(page,state):
    if not state['target_inside'] or not state['target_hit'] or not state['enabled']:operator_error('OBSCURED_TARGET')
    r=state['target']
    # Ordinary pointer gesture on a currently visible/hit-tested control.
    # Unlike locator.click this does not silently call protocol scrollIntoView.
    await page.mouse.click(r['x']+r['w']/2,r['y']+r['h']/2)

async def return_operator_validation(page,origin,oid,amount,result,mark):
    row={'version':1,'passed':False,'mode':'desktop_viewport_nojs','wheel_count':0,'snapshots':[],'url_contract':False,'post_request_count':0,'post_response_count':0,'response_status':None,'response_html':False,'visible_message':False,'failure':None,'stock_proof':'requires_canonical_check'}
    result['return_operator']=row;active=True;future=asyncio.get_running_loop().create_future();frozen=None
    def matching(url,method):
        try:
            u,o=urlsplit(url),urlsplit(origin)
            return method=='POST' and not(u.username or u.password) and (u.scheme,u.hostname,u.port)==(o.scheme,o.hostname,o.port) and u.path=='/barang-keluar/'+str(oid)+'/retur'
        except ValueError:return False
    def request_seen(req):
        if active and matching(req.url,req.method):row['post_request_count']+=1
    def response_seen(resp):
        if active and matching(resp.url,resp.request.method):
            row['post_response_count']+=1;row['response_status']=resp.status;row['response_html']='text/html' in resp.headers.get('content-type','')
            if not future.done():future.set_result(resp.status)
    page.on('request',request_seen);page.on('response',response_seen)
    async def actions():
        nonlocal frozen
        if not isinstance(amount,str) or not re.fullmatch(r'[0-9]{1,6}(?:\.[0-9]{1,2})?',amount):operator_error('AMOUNT')
        operator_route(page,origin,oid)
        anchor=page.get_by_role('tab',name='Barang',exact=True)
        if not return_anchor_valid(await anchor.get_attribute('href'),origin,oid):operator_error('ROUTE')
        state=await operator_ready(page,'anchor',amount,row);operator_record(row,'anchor_ready',state);mark('return_operator_anchor')
        async with page.expect_navigation(wait_until='load',timeout=5000):await operator_normal_click(page,state)
        # no-JS navigation can expose DOM before render-blocking CSS is ready.
        # Observe the loaded page/fonts before hit-testing; no DOM or guard changes.
        await asyncio.wait_for(page.evaluate('async () => { await document.fonts.ready; return true; }'),timeout=3)
        operator_route(page,origin,oid,True);frozen=page.url;row['url_contract']=True
        operator_record(row,'anchor_clicked',await operator_snapshot(page,'quantity',amount))
        state=await operator_ready(page,'quantity',amount,row);operator_record(row,'quantity_ready',state);mark('return_operator_quantity_click')
        await operator_normal_click(page,state);state=await operator_snapshot(page,'quantity',amount);operator_record(row,'quantity_clicked',state)
        if not state['input_focused']:operator_error('FOCUS')
        await page.keyboard.press('ControlOrMeta+A');await page.keyboard.type(amount,delay=25)
        operator_route(page,origin,oid,True,frozen);state=await operator_snapshot(page,'quantity',amount);operator_record(row,'quantity_typed',state)
        if not state['value_ok']:operator_error('VALUE')
        if not state['form_valid']:operator_error('FORM_INVALID')
        state=await operator_ready(page,'submit',amount,row);operator_record(row,'submit_ready',state)
        operator_route(page,origin,oid,True,frozen)
        if not state['form_valid'] or not state['owner_ok'] or not state['value_ok']:operator_error('FORM_INVALID')
        mark('return_operator_submit');await operator_normal_click(page,state);operator_record(row,'submit_clicked',await operator_snapshot(page,'submit',amount))
        mark('return_operator_response')
        try:status=await asyncio.wait_for(asyncio.shield(future),timeout=4)
        except asyncio.TimeoutError:operator_error('RESPONSE')
        # Native HTML validation re-renders the original form with HTTP200;
        # JSON400 and settings422 are different routes/contracts.
        if status!=200 or not row['response_html']:operator_error('RESPONSE')
        mark('return_operator_message');await expect(page.get_by_role('alert')).to_contain_text('mencapai batas wajib tiket',timeout=2500);row['visible_message']=True
        if row['post_request_count']!=1 or row['post_response_count']!=1:operator_error('POST_COUNT')
        row['passed']=True
    try:await asyncio.wait_for(actions(),timeout=30)
    except BaseException as exc:
        row['failure']=str(exc) if isinstance(exc,OperatorQAError) and str(exc) in OP_FAILURES else 'TIMEOUT' if isinstance(exc,asyncio.TimeoutError) else 'OTHER'
        raise
    finally:
        try:operator_record(row,'after_submit',await asyncio.wait_for(operator_snapshot(page,'submit',amount),timeout=.8))
        except BaseException:
            row['passed']=False;row['failure']=row['failure'] or 'STATE_UNAVAILABLE'
        active=False
        if not future.done():future.cancel()
    if not row['passed']:operator_error(row['failure'] or 'OTHER')

async def record_login_boundary(page,records,at):
    try:
        value=await page.evaluate("""() => {
          const forms=document.querySelectorAll('form[action="/masuk"]'),form=forms.length===1?forms[0]:null;
          const context=document.getElementById('formulir-sesi');
          const cookies=('; '+document.cookie).split('; produksi_csrf=');
          const nonce=cookies.length===2?cookies.pop().split(';').shift():'';
          const field=name=>form&&form.querySelector('input[name="'+name+'"]');
          const submit=form&&form.querySelector('button[type="submit"]');
          return {state_available:true,at_login:location.pathname==='/masuk',signed_in_context:!!(context&&context.dataset.aktif==='1'),form_count:Math.min(forms.length,2),
            username_present:!!(field('username')&&field('username').value),password_present:!!(field('sandi')&&field('sandi').value),
            csrf_field_present:!!(field('_csrf')&&field('_csrf').value),nonce_markup_present:!!(context&&context.dataset.nonce),
            nonce_cookie_present:!!nonce,nonce_matches_markup:!!(context&&nonce&&context.dataset.nonce===nonce),
            form_valid:!!(form&&form.matches(':valid')),submit_disabled:!!(submit&&submit.disabled),session_alert_present:!!document.getElementById('sesi-berubah')};
        }""")
        value['at']=at
    except Exception:value={'at':at,'state_available':False}
    records.append(value);del records[:-12]
    return value

async def record_local_fonts(page,records,label):
    row={'label':label,'local_stylesheet':False,'remote_links_absent':False,'family_expected':False,'loaded_weights':[]}
    records.append(row)
    facts=await asyncio.wait_for(page.evaluate("""async () => {
      const loaded=[];
      await document.fonts.ready;
      for (const weight of [400,500,600,700]) {
        const faces=await document.fonts.load(weight+' 16px "IBM Plex Sans"');
        if (faces.length>0 && faces.every(face=>face.status==='loaded')) loaded.push(weight);
      }
      const family=getComputedStyle(document.body).fontFamily.split(',')[0].trim().replace(/^['"]|['"]$/g,'');
      return {
        local_stylesheet:!!document.querySelector('link[rel="stylesheet"][href^="/static/font-lokal.css?"]'),
        remote_links_absent:!document.querySelector('link[href*="fonts.googleapis.com"],link[href*="fonts.gstatic.com"]'),
        family_expected:family==='IBM Plex Sans',
        loaded_weights:loaded
      };
    }"""),timeout=10)
    for key in ('local_stylesheet','remote_links_absent','family_expected','loaded_weights'):row[key]=facts[key]
    assert all(row[key] is True for key in ('local_stylesheet','remote_links_absent','family_expected')) and row['loaded_weights']==[400,500,600,700],'LOCAL_FONT_ASSETS'

async def login(context,origin,mark,records):
    mark('login_open');page=await context.new_page();await page.goto(origin+'/masuk')
    mark('login_username');await page.locator('input[name=username]').fill('qa-settings-admin')
    mark('login_password');await page.locator('input[name=sandi]').fill('QA-Synthetic-Settings-Only-91!')
    await record_login_boundary(page,records,'before_submit')
    mark('login_submit');await page.locator('form').filter(has=page.locator('input[name=username]')).locator('button[type=submit]').click()
    await record_login_boundary(page,records,'after_click')
    mark('login_redirect')
    try:await page.wait_for_url(lambda u:signed_in_destination(str(u),origin))
    finally:state=await record_login_boundary(page,records,'after_wait')
    assert state.get('state_available') is True and state.get('signed_in_context') is True and state.get('at_login') is False,'SIGNED_IN_CONTEXT_NOT_PROVEN'
    return page
async def layout(page,name):
    await expect(page.locator('input[name=outgoing_min_kg]')).to_be_visible()
    await expect(page.locator('input[name=return_min_kg]')).to_be_visible()
    overflow=await page.evaluate('document.documentElement.scrollWidth > innerWidth + 1')
    assert not overflow,'Horizontal overflow at '+name
    await page.screenshot(path=str(Q/'evidence'/('VIEW-'+name+'.png')),full_page=True)
async def main():
    info=json.loads((Q/'READY.json').read_text());parts=urlsplit(info['url']);assert parts.scheme=='http' and parts.hostname=='app.test' and parts.port==9000
    origin=info['url'];company=int(os.environ['QA_COMPANY']);kind=os.environ.get('PF_QA_BROWSER','webkit')
    result={'company':company,'browser':kind,'passed':False,'cases':[],'scope':'WebKit UI of the candidate image on an owned internal network; NOT production','http_facts':[],'login_boundaries':[],'login_request_events':[],'font_assets':[],'react_validation':[]}
    resources=[];stage='browser_launch'
    def mark(value):
        nonlocal stage
        stage=value
    def observe(response):
        fact=http_fact(response.url,origin,response.status,response.request.method,stage)
        if fact:
            result['http_facts'].append(fact);result['http_facts']=result['http_facts'][-64:]
    def observe_request(request,event):
        fact=login_request_event(request.url,origin,request.method,event,stage)
        if fact:
            result['login_request_events'].append(fact);result['login_request_events']=result['login_request_events'][-12:]
    async with async_playwright() as p:
      kwargs={'headless':True}
      if kind=='chromium':kwargs['chromium_sandbox']=True
      assert kind=='webkit','Only pinned WebKit admitted'
      browser=await getattr(p,kind).launch(**kwargs)
      async def own_only(route):
       target=urlsplit(route.request.url)
       if target.scheme in ('http','https') and (target.hostname!='app.test' or target.port!=parts.port):
        resources.append(blocked_category(route.request.resource_type));await route.abort()
       else:await route.continue_()
      try:
       stage='compatible_floor'
       if os.environ.get('PF_GATE_FLOOR')=='1':
        context=await browser.new_context(viewport={'width':390,'height':844},service_workers='block')
        try:
         await context.route('**/*',own_only);context.on('response',observe);context.on('request',lambda r:observe_request(r,'started'));context.on('requestfailed',lambda r:observe_request(r,'failed'))
         page=await login(context,origin,mark,result['login_boundaries']);mark('local_font_assets');await record_local_fonts(page,result['font_assets'],'signed_in');mark('floor_settings_open');await page.goto(origin+'/pengaturan/integrasi');mark('floor_controls');await expect(page.locator('[data-integration-settings] form button[type=submit]')).to_be_disabled()
         result['cases'].append('compatible_floor_readonly_ui');result['passed']=True
        finally:await context.close()
       for width,height in ([] if os.environ.get('PF_GATE_FLOOR')=='1' else [(1280,900),(390,844),(375,812)]):
        context=await browser.new_context(viewport={'width':width,'height':height},service_workers='block')
        await context.add_init_script(REACT_COMMIT_OBSERVER)
        await context.route('**/*',own_only);context.on('response',observe);context.on('request',lambda r:observe_request(r,'started'));context.on('requestfailed',lambda r:observe_request(r,'failed'))
        try:
         page=await login(context,origin,mark,result['login_boundaries']);mark('local_font_assets');await record_local_fonts(page,result['font_assets'],'signed_in');mark('menu_open');await page.goto(origin+'/pengaturan')
         link=page.locator('a[href="/pengaturan/integrasi"]');mark('menu_link_visible');await expect(link).to_be_visible();mark('menu_click');await link.click()
         mark('menu_navigation');await page.wait_for_url('**/pengaturan/integrasi')
         validation={'viewport':width,'commit_observed':False,'response_status':None,'response_kind':'unobserved','alert_visible':False,'value_retained':False,'passed':False}
         result['react_validation'].append(validation);mark('react_mount_ready')
         await page.wait_for_function('window.__pfQaSettingsCommit === true',timeout=5000);validation['commit_observed']=True
         form=page.locator('[data-integration-settings] form');out=form.locator('input[name=outgoing_min_kg]');ret=form.locator('input[name=return_min_kg]')
         if width==1280:
          mark('default_thresholds');await expect(out).to_have_value('1000.00');await expect(ret).to_have_value('1000.00')
          result['cases'].append('default_shipping_and_return_thresholds_1000_display')
         stage='react_validation';await out.fill('-1')
         async with page.expect_response(lambda r:r.url==origin+'/pengaturan/integrasi' and r.request.method=='POST') as future:await form.get_by_role('button',name='Simpan',exact=True).click()
         response=await future.value
         validation['response_status']=response.status;kind=response.headers.get('content-type','')
         validation['response_kind']='json' if 'application/json' in kind else 'html' if 'text/html' in kind else 'other'
         assert response.status==422 and 'application/json' in kind,'React JSON handler did not run'
         await expect(page.get_by_role('alert')).to_be_visible();validation['alert_visible']=True;await expect(out).to_have_value('-1');validation['value_retained']=True;validation['passed']=True
         result['cases'].append(str(width)+'_react_server_validation_retains_input')
         outgoing='1200.00' if company==141 else '1700.00';returning='800.00' if company==141 else '900.00'
         stage='react_save';await out.fill(outgoing);await ret.fill(returning)
         async with page.expect_response(lambda r:r.url==origin+'/pengaturan/integrasi' and r.request.method=='POST') as future:await form.get_by_role('button',name='Simpan',exact=True).click()
         response=await future.value;assert response.status==200 and (await response.json())['ok']
         await expect(page.get_by_text('Pengaturan tersimpan',exact=False)).to_be_visible();await expect(form.get_by_role('button',name='Simpan',exact=True)).to_be_disabled()
         await page.get_by_role('link',name='Baca pengaturan terbaru').click()
         await expect(page.locator('input[name=outgoing_min_kg]')).to_have_value(outgoing);await expect(page.locator('input[name=return_min_kg]')).to_have_value(returning)
         stage='layout';await layout(page,str(company)+'-'+str(width))
         result['cases'].append(str(width)+'_operator_menu_react_save_readback_and_layout')
        finally:await context.close()
       if os.environ.get('PF_GATE_FLOOR')!='1':
        native=await browser.new_context(viewport={'width':375,'height':812},java_script_enabled=False,service_workers='block',is_mobile=False,has_touch=False)
        await native.route('**/*',own_only);native.on('response',observe);native.on('request',lambda r:observe_request(r,'started'));native.on('requestfailed',lambda r:observe_request(r,'failed'))
        try:
         page=await login(native,origin,mark,result['login_boundaries']);mark('local_font_assets');await record_local_fonts(page,result['font_assets'],'signed_in');mark('native_settings_open');await page.goto(origin+'/pengaturan/integrasi');mark('native_validation')
         form=page.locator('[data-integration-settings] form');await form.locator('input[name=return_min_kg]').fill('-1')
         async with page.expect_response(lambda r:r.url==origin+'/pengaturan/integrasi' and r.request.method=='POST') as future:await form.get_by_role('button',name='Simpan',exact=True).click()
         assert (await future.value).status==422
         await expect(page.get_by_role('alert')).to_be_visible();await page.screenshot(path=str(Q/'evidence'/('VIEW-'+str(company)+'-375-nojs-error.png')),full_page=True)
         await page.goto(origin+'/pengaturan/integrasi');await expect(page.locator('input[name=return_min_kg]')).to_have_value(returning)
         stage='return_inclusive_validation';await page.goto(origin+'/barang-keluar/'+str(info['oid'])+'/retur')
         mark('return_font_assets');await record_local_fonts(page,result['font_assets'],'return_form')
         await return_operator_validation(page,origin,info['oid'],returning,result,mark)
         assert not await page.evaluate('document.documentElement.scrollWidth > innerWidth + 1')
         await page.screenshot(path=str(Q/'evidence'/('VIEW-'+str(company)+'-375-return-required.png')),full_page=True)
         result['cases'].append('375_nojs_server_validation_and_inclusive_return_requirement')
        finally:await native.close()
       assert not resources,'Required/nonfixture external resources blocked; cannot claim complete visual parity'
       result['passed']=True
      except Exception as error:result.update(passed=False,failure_type=type(error).__name__,failed_step=stage)
      finally:
       await browser.close();result['external_requests_blocked']=resources
       (Q/'evidence'/('BROWSER-'+str(company)+('-floor' if os.environ.get('PF_GATE_FLOOR')=='1' else '')+'.json')).write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))
    return 0 if result['passed'] else 1
raise SystemExit(asyncio.run(main()))
