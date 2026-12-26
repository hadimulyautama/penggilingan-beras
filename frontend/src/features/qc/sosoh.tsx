import {Fragment,type ReactNode} from "react";
import {createRoot,type Root} from "react-dom/client";
import {flushSync} from "react-dom";

type Hasil={jenis:string;berat:string;sesi:string};
type Sesi={judul:string;waktu:string;teramati:string;pergantian:string|null;durasi:string;berat:string;sampel:string;rata:string};
type Sampel={id:number;jenis:string;kode_jenis:string;pengambil:string;waktu:string;nilai:string;batal:boolean;alasan:string|null;hasil:string|null;pemeriksa:string|null;lengkapi:boolean;boleh_batal:boolean;pemetaan:string;pemetaan_waktu:string|null};
type Seed={contract:1;kind:"hasil"|"sesi"|"sampel";kode:string;context:string;rows:Hasil[]|Sesi[]|Sampel[]};
const columns={hasil:["Jenis beras","Total aktual","Sesi menurut QC"],sesi:["Sesi","Estimasi waktu garapan","Durasi aktif estimasi","Bobot sesi · estimasi","Sampel dan hasil QC"],sampel:["Sampel","Jenis saat diambil","Waktu pengambilan","Hasil pemeriksaan","Waktu isi lab","Pemetaan estimasi"]};
const shapes={hasil:{strings:["jenis","berat","sesi"],nullable:[],booleans:[],integers:[]},sesi:{strings:["judul","waktu","teramati","durasi","berat","sampel","rata"],nullable:["pergantian"],booleans:[],integers:[]},sampel:{strings:["jenis","kode_jenis","pengambil","waktu","nilai","pemetaan"],nullable:["alasan","hasil","pemeriksa","pemetaan_waktu"],booleans:["batal","lengkapi","boleh_batal"],integers:["id"]}};
function object(x:unknown):x is Record<string,unknown>{return !!x&&typeof x==="object"&&!Array.isArray(x);}
function string(x:unknown):x is string{return typeof x==="string"&&x.length<=16384;}
function keys(x:Record<string,unknown>,names:string[]){return Object.keys(x).sort().join("|")===names.sort().join("|");}
function checked(raw:string,kind:string,kode:string,context:string):Seed{
 if(raw.length>2*1024*1024)throw Error("QC view limit");
 const s:unknown=JSON.parse(raw);
 if(!object(s)||!keys(s,["contract","kind","kode","context","rows"])||s.contract!==1||!Object.hasOwn(shapes,kind)||s.kind!==kind||s.kode!==kode||s.context!==context||!Array.isArray(s.rows))throw Error("QC view contract");
 const shape=shapes[kind as keyof typeof shapes],ids=new Set<number>();
 for(const r of s.rows){
  if(!object(r)||!keys(r,[...shape.strings,...shape.nullable,...shape.booleans,...shape.integers])||shape.strings.some(k=>!string(r[k]))||shape.nullable.some(k=>r[k]!==null&&!string(r[k]))||shape.booleans.some(k=>typeof r[k]!=="boolean")||shape.integers.some(k=>!Number.isSafeInteger(r[k])||Number(r[k])<1))throw Error("QC view row");
  if(kind==="sampel"){const id=Number(r.id);if(ids.has(id))throw Error("QC sample identity");ids.add(id);if((r.batal&&(r.alasan===null||r.lengkapi||r.boleh_batal))||(r.hasil!==null&&r.pemeriksa===null))throw Error("QC cancelled action");}
 }
 return s as unknown as Seed;
}
function cancel(id:number){const u=new URL(location.href);u.searchParams.set("tab_qc","sampel");u.searchParams.set("buka","batalkan_sampel_qc_sosoh");u.searchParams.set("nilai",String(id));u.hash="";return u.pathname+u.search;}
function Head({kind}:{kind:Seed["kind"]}){return <thead><tr>{columns[kind].map(c=><th scope="col" key={c}>{c}</th>)}</tr></thead>;}
function Cell({label,children}:{label:string;children:ReactNode}){return <td data-label={label}>{children}</td>;}
function HasilRows({rows}:{rows:Hasil[]}){return <tbody>{rows.map((r,n)=><tr key={n}><th scope="row">{r.jenis}</th><Cell label="Total aktual">{r.berat}</Cell><Cell label="Sesi menurut QC">{r.sesi}</Cell></tr>)}</tbody>;}
function SesiRows({rows}:{rows:Sesi[]}){return <tbody>{rows.map((r,n)=><tr key={n}><th scope="row">{r.judul}</th><Cell label="Estimasi waktu garapan">{r.waktu}<br/><small>{r.teramati}</small>{r.pergantian!==null&&<><br/><small>{r.pergantian}</small></>}</Cell><Cell label="Durasi aktif estimasi">{r.durasi}</Cell><Cell label="Bobot sesi">{r.berat}</Cell><Cell label="Sampel dan hasil QC">{r.sampel}<br/>{r.rata}</Cell></tr>)}</tbody>;}
function SampelRows({rows}:{rows:Sampel[]}){return <tbody>{rows.map(r=><tr key={r.id}><th scope="row">#{r.id}<br/><small>{r.pengambil}</small></th><Cell label="Jenis saat diambil">{r.jenis}</Cell><Cell label="Waktu pengambilan">{r.waktu}</Cell><Cell label="Hasil pemeriksaan">{r.nilai}{"\n        "}{r.batal?<><br/><strong>Dibatalkan</strong>{" · "+(r.alasan??"")}{"\n        "}</>:<>{r.boleh_batal&&"\n          "}{r.lengkapi&&<><br/><button className="btn btn--kecil" type="button" data-qc-lengkapi={r.id} data-jenis={r.kode_jenis} data-label={r.jenis} data-waktu={r.waktu}>Isi hasil sampel #{r.id}</button></>}{r.boleh_batal&&"\n          "}{r.boleh_batal&&<><br/><a className="btn btn--kecil" href={cancel(r.id)}>Batalkan sampel</a></>}</>}</Cell><Cell label="Waktu isi lab">{r.hasil??"Belum diisi"}{r.hasil!==null&&<><br/><small>{r.pemeriksa}</small></>}</Cell><Cell label="Pemetaan estimasi">{r.pemetaan}{r.pemetaan_waktu!==null&&<><br/><small>{r.pemetaan_waktu}</small></>}</Cell></tr>)}</tbody>;}
function View({seed}:{seed:Seed}){return <Fragment><Head kind={seed.kind}/>{seed.kind==="hasil"?<HasilRows rows={seed.rows as Hasil[]}/>:seed.kind==="sesi"?<SesiRows rows={seed.rows as Sesi[]}/>:<SampelRows rows={seed.rows as Sampel[]}/>}</Fragment>;}
const roots=new Map<HTMLElement,Root>();
export function mountQcSosoh(){
 for(const [el,root] of roots)if(!el.isConnected){
  // A Native back/offline cache can retain this exact node, including a draft.
  // Release React ownership while keeping its complete read DOM available.
  const nodes=Array.from(el.childNodes);root.unmount();el.replaceChildren(...nodes);
  roots.delete(el);delete el.dataset.qcReact;
 }
 for(const el of document.querySelectorAll<HTMLElement>("main[data-rqd-beras] table[data-qc-react-kind][data-qc-react-seed]")){
  if(roots.has(el)||el.dataset.qcReact)continue;
  const main=el.closest<HTMLElement>("main[data-rqd-beras]");if(!main)continue;
  // An editor may already be open before this optional module arrives.
  // Never replace controls while the Native writer owns a draft/pending state.
  if(main.querySelector('[data-qc-editor]:not([hidden])')||Array.from(main.querySelectorAll<HTMLButtonElement>('[data-qc-baru],[data-qc-lengkapi]')).some(b=>b.disabled))continue;
  let original:Node[]=[];let root:Root|undefined;
  try{
   const code=main.querySelector('.rhs-code')?.textContent?.trim()||"",context=document.querySelector<HTMLElement>('.bingkai')?.dataset.pindahKonteks||"";
   if(!code||!context)throw Error("QC context missing");
   const seed=checked(el.dataset.qcReactSeed||"",el.dataset.qcReactKind||"",code,context);
   original=Array.from(el.childNodes);let failed=false;
   root=createRoot(el,{onUncaughtError:()=>{failed=true;}});roots.set(el,root);
   flushSync(()=>root!.render(<View seed={seed}/>));
   if(failed)throw Error("QC render failed");
   el.dataset.qcReact="1";performance.mark('padiflow:qc-view-ready');
  }catch{
   if(root){root.unmount();roots.delete(el);el.replaceChildren(...original);}
   el.dataset.qcReact="native";
  }
 }
}
