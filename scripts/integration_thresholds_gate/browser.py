"""Synthetic UI-only delta; real session, same loopback as the fixture owner."""
import asyncio,json,os,re
from pathlib import Path
from urllib.parse import urlsplit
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

async def login(context,origin,mark):
    mark('login_open');page=await context.new_page();await page.goto(origin+'/masuk')
    mark('login_username');await page.locator('input[name=username]').fill('qa-settings-admin')
    mark('login_password');await page.locator('input[name=sandi]').fill('QA-Synthetic-Settings-Only-91!')
    mark('login_submit');await page.locator('form').filter(has=page.locator('input[name=username]')).locator('button[type=submit]').click()
    mark('login_redirect');await page.wait_for_url(lambda u:'/masuk' not in str(u));return page
async def layout(page,name):
    await expect(page.locator('input[name=outgoing_min_kg]')).to_be_visible()
    await expect(page.locator('input[name=return_min_kg]')).to_be_visible()
    overflow=await page.evaluate('document.documentElement.scrollWidth > innerWidth + 1')
    assert not overflow,'Horizontal overflow at '+name
    await page.screenshot(path=str(Q/'evidence'/('VIEW-'+name+'.png')),full_page=True)
async def main():
    info=json.loads((Q/'READY.json').read_text());parts=urlsplit(info['url']);assert parts.scheme=='http' and parts.hostname=='app' and parts.port==9000
    origin=info['url'];company=int(os.environ['QA_COMPANY']);kind=os.environ.get('PF_QA_BROWSER','webkit')
    result={'company':company,'browser':kind,'passed':False,'cases':[],'scope':'WebKit UI of the candidate image on an owned internal network; NOT production','http_facts':[]}
    resources=[];stage='browser_launch'
    def mark(value):
        nonlocal stage
        stage=value
    def observe(response):
        fact=http_fact(response.url,origin,response.status,response.request.method,stage)
        if fact:
            result['http_facts'].append(fact);result['http_facts']=result['http_facts'][-64:]
    async with async_playwright() as p:
      kwargs={'headless':True}
      if kind=='chromium':kwargs['chromium_sandbox']=True
      assert kind=='webkit','Only pinned WebKit admitted'
      browser=await getattr(p,kind).launch(**kwargs)
      async def own_only(route):
       target=urlsplit(route.request.url)
       if target.scheme in ('http','https') and (target.hostname!='app' or target.port!=parts.port):
        resources.append(route.request.resource_type);await route.abort()
       else:await route.continue_()
      try:
       stage='compatible_floor'
       if os.environ.get('PF_GATE_FLOOR')=='1':
        context=await browser.new_context(viewport={'width':390,'height':844},service_workers='block')
        try:
         await context.route('**/*',own_only);context.on('response',observe)
         page=await login(context,origin,mark);mark('floor_settings_open');await page.goto(origin+'/pengaturan/integrasi');mark('floor_controls');await expect(page.locator('[data-integration-settings] form button[type=submit]')).to_be_disabled()
         result['cases'].append('compatible_floor_readonly_ui');result['passed']=True
        finally:await context.close()
       for width,height in ([] if os.environ.get('PF_GATE_FLOOR')=='1' else [(1280,900),(390,844),(375,812)]):
        context=await browser.new_context(viewport={'width':width,'height':height},service_workers='block')
        await context.route('**/*',own_only);context.on('response',observe)
        try:
         page=await login(context,origin,mark);mark('menu_open');await page.goto(origin+'/pengaturan')
         link=page.locator('a[href="/pengaturan/integrasi"]');mark('menu_link_visible');await expect(link).to_be_visible();mark('menu_click');await link.click()
         mark('menu_navigation');await page.wait_for_url('**/pengaturan/integrasi')
         form=page.locator('[data-integration-settings] form');out=form.locator('input[name=outgoing_min_kg]');ret=form.locator('input[name=return_min_kg]')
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
        await native.route('**/*',own_only);native.on('response',observe)
        try:
         page=await login(native,origin,mark);mark('native_settings_open');await page.goto(origin+'/pengaturan/integrasi');mark('native_validation')
         form=page.locator('[data-integration-settings] form');await form.locator('input[name=return_min_kg]').fill('-1')
         async with page.expect_response(lambda r:r.url==origin+'/pengaturan/integrasi' and r.request.method=='POST') as future:await form.get_by_role('button',name='Simpan',exact=True).click()
         assert (await future.value).status==422
         await expect(page.get_by_role('alert')).to_be_visible();await page.screenshot(path=str(Q/'evidence'/('VIEW-'+str(company)+'-375-nojs-error.png')),full_page=True)
         await page.goto(origin+'/pengaturan/integrasi');await expect(page.locator('input[name=return_min_kg]')).to_have_value(returning)
         stage='return_inclusive_validation';await page.goto(origin+'/barang-keluar/'+str(info['oid'])+'/retur')
         await page.get_by_role('tab',name='Barang',exact=True).click()
         await expect(page.locator('#panel-barang')).to_be_visible()
         form=page.locator('#form-pengajuan-retur');await expect(form.locator('select[name=tiket_id]')).not_to_have_attribute('required','')
         await form.locator('input[name=jumlah]').fill(returning)
         await form.get_by_role('button',name='Simpan pengajuan retur',exact=True).click()
         await expect(page.get_by_role('alert')).to_contain_text('mencapai batas wajib tiket')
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
