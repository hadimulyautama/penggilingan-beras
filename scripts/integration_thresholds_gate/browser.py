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
    result={'company':company,'browser':kind,'passed':False,'cases':[],'scope':'WebKit UI of the candidate image on an owned internal network; NOT production','http_facts':[],'login_boundaries':[],'login_request_events':[]}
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
         page=await login(context,origin,mark,result['login_boundaries']);mark('floor_settings_open');await page.goto(origin+'/pengaturan/integrasi');mark('floor_controls');await expect(page.locator('[data-integration-settings] form button[type=submit]')).to_be_disabled()
         result['cases'].append('compatible_floor_readonly_ui');result['passed']=True
        finally:await context.close()
       for width,height in ([] if os.environ.get('PF_GATE_FLOOR')=='1' else [(1280,900),(390,844),(375,812)]):
        context=await browser.new_context(viewport={'width':width,'height':height},service_workers='block')
        await context.route('**/*',own_only);context.on('response',observe);context.on('request',lambda r:observe_request(r,'started'));context.on('requestfailed',lambda r:observe_request(r,'failed'))
        try:
         page=await login(context,origin,mark,result['login_boundaries']);mark('menu_open');await page.goto(origin+'/pengaturan')
         link=page.locator('a[href="/pengaturan/integrasi"]');mark('menu_link_visible');await expect(link).to_be_visible();mark('menu_click');await link.click()
         mark('menu_navigation');await page.wait_for_url('**/pengaturan/integrasi')
         form=page.locator('[data-integration-settings] form');out=form.locator('input[name=outgoing_min_kg]');ret=form.locator('input[name=return_min_kg]')
         if width==1280:
          mark('default_thresholds');await expect(out).to_have_value('1000.00');await expect(ret).to_have_value('1000.00')
          result['cases'].append('default_shipping_and_return_thresholds_1000_display')
         stage='react_validation';await out.fill('-1')
         async with page.expect_response(lambda r:r.url==origin+'/pengaturan/integrasi' and r.request.method=='POST') as future:await form.get_by_role('button',name='Simpan',exact=True).click()
         response=await future.value;assert response.status==422 and 'application/json' in response.headers.get('content-type',''),'React JSON handler did not run'
         await expect(page.get_by_role('alert')).to_be_visible();await expect(out).to_have_value('-1')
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
        native=await browser.new_context(viewport={'width':375,'height':812},java_script_enabled=False,service_workers='block')
        await native.route('**/*',own_only);native.on('response',observe);native.on('request',lambda r:observe_request(r,'started'));native.on('requestfailed',lambda r:observe_request(r,'failed'))
        try:
         page=await login(native,origin,mark,result['login_boundaries']);mark('native_settings_open');await page.goto(origin+'/pengaturan/integrasi');mark('native_validation')
         form=page.locator('[data-integration-settings] form');await form.locator('input[name=return_min_kg]').fill('-1')
         async with page.expect_response(lambda r:r.url==origin+'/pengaturan/integrasi' and r.request.method=='POST') as future:await form.get_by_role('button',name='Simpan',exact=True).click()
         assert (await future.value).status==422
         await expect(page.get_by_role('alert')).to_be_visible();await page.screenshot(path=str(Q/'evidence'/('VIEW-'+str(company)+'-375-nojs-error.png')),full_page=True)
         await page.goto(origin+'/pengaturan/integrasi');await expect(page.locator('input[name=return_min_kg]')).to_have_value(returning)
         stage='return_inclusive_validation';await page.goto(origin+'/barang-keluar/'+str(info['oid'])+'/retur')
         await open_return_goods(page,origin,info['oid'],mark)
         mark('return_form_controls');form=page.locator('#form-pengajuan-retur');await expect(form.locator('select[name=tiket_id]')).not_to_have_attribute('required','')
         mark('return_quantity');await form.locator('input[name=jumlah]').fill(returning)
         mark('return_inclusive_submit');await form.get_by_role('button',name='Simpan pengajuan retur',exact=True).click()
         mark('return_inclusive_message');await expect(page.get_by_role('alert')).to_contain_text('mencapai batas wajib tiket')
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
