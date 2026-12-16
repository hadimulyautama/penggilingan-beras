// Client intent unit only: no browser or peer integration claim.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('app/web/static/siklus-timbang-mulai.js','utf8');
const CID='00000000-0000-4000-8000-000000000141',KEY='00000000-0000-4000-8000-000000000777';
function setup(binding=false){const els=Object.fromEntries(['submit','tujuan','pesan','galat'].map(k=>[k,{hidden:true,textContent:'',disabled:false}]));
const store=new Map(),calls=[];let valid=true,handle=async()=>({ok:true,json:async()=>({siklus_id:CID,tiket_id:null})});
const bind={disabled:false,dataset:{cycle:CID,ticket:'77',version:'1'}};
const root={querySelectorAll:()=>binding?[bind]:[],dataset:{actor:'141:1:1:7:operator',perintah:'11',tera:'https://tera.synthetic.invalid'},querySelector:s=>binding&&s==='[data-siklus-submit]'?null:els[s.match(/data-siklus-(.+)\]/)[1]]};
const context={document:{querySelector:()=>root,getElementById:()=>({dataset:{token:'synthetic-csrf'}})},window:{SESIFORM:{periksa:()=>valid}},crypto:{randomUUID:()=>KEY},sessionStorage:{getItem:k=>store.get(k),setItem:(k,v)=>store.set(k,v)},fetch:async(u,o)=>{calls.push({u,o});return handle();},setTimeout:()=>1,clearTimeout:()=>{},AbortController,console};
vm.runInNewContext(source,context);assert.equal(calls.length,0);return{els,calls,store,setValid:v=>valid=v,setHandle:f=>handle=f,click:()=>binding?bind.onclick():els.submit.onclick()};}
(async()=>{
let t=setup();t.setHandle(async()=>{const e=Error('timeout');e.name='AbortError';throw e;});await t.click();assert.equal(t.els.tujuan.hidden,true);assert.equal(t.store.size,1);const original=JSON.parse(t.calls[0].o.body);
t.setHandle(async()=>({ok:true,json:async()=>({siklus_id:CID,tiket_id:null})}));await t.click();assert.deepEqual(JSON.parse(t.calls[1].o.body),original);assert.deepEqual(original,{kunci:KEY,perintah_id:11});assert.equal(t.calls[1].u,'/api/actions/siklus-timbang/mulai');assert.equal(t.els.tujuan.href,'https://tera.synthetic.invalid/timbangan/timbang/PENGIRIMAN?siklus_pengiriman_id='+CID);assert.equal(t.els.tujuan.hidden,false);
t.setValid(false);await t.click();assert.equal(t.calls.length,2);assert.equal(t.els.tujuan.hidden,true);
t=setup();t.setHandle(async()=>{t.setValid(false);return{ok:true,json:async()=>({siklus_id:CID})};});await t.click();assert.equal(t.els.tujuan.hidden,true);
t=setup();let release;t.setHandle(()=>new Promise(resolve=>release=resolve));const first=t.click();await t.click();assert.equal(t.calls.length,1);release({ok:true,json:async()=>({siklus_id:CID,tiket_id:77})});await first;assert.equal(t.els.tujuan.href,'https://tera.synthetic.invalid/timbangan/transaksi/77');
t=setup();t.setHandle(async()=>({ok:true,json:async()=>{throw SyntaxError('sensitive response');}}));await t.click();assert.equal(t.els.tujuan.hidden,true);assert.equal(t.els.galat.textContent.includes('sensitive response'),false);
t=setup(true);t.setHandle(async()=>({ok:true,json:async()=>({siklus_id:CID,tiket_id:77})}));await t.click();assert.equal(t.calls[0].u,'/api/actions/siklus-timbang/'+CID+'/tautkan-tiket');assert.deepEqual(JSON.parse(t.calls[0].o.body),{kunci:KEY,versi_sumber:1,tiket_id:77});assert.equal(t.els.tujuan.hidden,false);
console.log(JSON.stringify({client_cases:7,passed:true,load_requests:0,browser:false,peer_integration:false}));
})().catch(e=>{console.error(e);process.exitCode=1});
