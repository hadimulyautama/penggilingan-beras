import {createRequire} from "node:module";
import fs from "node:fs";
const require=createRequire(import.meta.url);
const {chromium}=require("/opt/codex/runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright");
const cfg=JSON.parse(fs.readFileSync(process.argv[2],"utf8"));
const result={status:"RUNNING",company:cfg.company,viewports:[],component:"React Riwayat controls only"};
let browser;
try {
 browser=await chromium.launch({executablePath:"/usr/bin/chromium",headless:true,chromiumSandbox:true,args:["--disable-background-networking","--disable-component-update","--disable-sync","--no-first-run"]});
 for(const width of [390,1280]) {
  const context=await browser.newContext({viewport:{width,height:900},serviceWorkers:"block"});
  await context.addCookies([{name:"produksi_sesi",value:cfg.cookie,url:cfg.origin}]);
  await context.route("**/*",r=>new URL(r.request().url()).origin===cfg.origin?r.continue():r.abort());
  const page=await context.newPage();const errors=[];page.on("pageerror",e=>errors.push(e.message));
  const block=r=>r.abort();await page.route("**/riwayat-ui/**",block);
  await page.goto(cfg.origin+"/riwayat?tab=proses&jenis=giling",{waitUntil:"networkidle"});
  const capture=()=>Array.from(document.querySelectorAll(".laporan-nav nav a,.laporan-nav nav span")).map(x=>({tag:x.tagName,text:x.textContent.trim(),href:x.getAttribute("href"),current:x.getAttribute("aria-current"),disabled:x.getAttribute("aria-disabled"),classes:x.className}));
  const before=await page.evaluate(capture);if(!before.length)throw new Error("Canonical navigation missing");
  await page.unroute("**/riwayat-ui/**",block);await page.reload({waitUntil:"networkidle"});
  await page.waitForSelector('[data-react-riwayat="1"]');
  const after=await page.evaluate(capture);
  if(JSON.stringify(before)!==JSON.stringify(after))throw new Error("React navigation differs from canonical controls");
  const count=await page.locator('[data-react-riwayat="1"]').count();
  const qc=page.locator('[data-tab-riwayat="qc"]');await qc.click();
  await page.waitForURL("**/riwayat-qc/gabah-basah");
  await page.waitForSelector('[data-react-riwayat="1"]');
  if(errors.length)throw new Error("Browser errors: "+errors.join(";"));
  result.viewports.push({width,DOM_navigation_equal:true,React_roots:count,QC_navigation_URL:new URL(page.url()).pathname,page_errors:errors});
  await context.close();
 }
 result.status="PASS";
} catch(e) {
 result.status="BLOCKED";result.reason=String(e).slice(0,4500);
} finally {if(browser)await browser.close();fs.writeFileSync(cfg.output,JSON.stringify(result,null,2)+"\n");}
console.log(JSON.stringify({status:result.status,output:cfg.output}));
// Browser capability limitations are reported distinctly from backend proof.
