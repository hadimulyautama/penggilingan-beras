import {useEffect,useState,useLayoutEffect,useRef} from "react";
import {createRoot,type Root} from "react-dom/client";
type Item={aksi:string;petugas:string;waktu:string;dicatat:string;sebab:string;catatan:string;alasan:string;dibatalkan:boolean};
type Data={items:Item[];jumlah:number;halaman:number;halaman_total:number};
declare global {interface Window {PINDAH?:{aturPembacaRiwayat:(reader:(path:string,state:unknown)=>boolean)=>void}}}
function checked(x:unknown):Data {
 const d=x as Data,fields=["aksi","petugas","waktu","dicatat","sebab","catatan","alasan"] as const;
 if(!d||!Array.isArray(d.items)||![d.jumlah,d.halaman,d.halaman_total].every(Number.isSafeInteger)||d.jumlah<0||d.halaman<1||d.halaman_total<1||d.halaman>d.halaman_total||d.items.some(i=>!i||typeof i.dibatalkan!=="boolean"||fields.some(k=>typeof i[k]!=="string")))throw Error("Invalid Jeda contract");return d;
}
function Jeda({el,seed,endpoint,path}:{el:HTMLElement;seed:Data;endpoint:string;path:string}) {
 const [data,setData]=useState(seed),[busy,setBusy]=useState(false),rendered=useRef(seed.halaman);
 useLayoutEffect(()=>{if(rendered.current!==data.halaman){rendered.current=data.halaman;el.scrollIntoView({block:"start"});performance.mark("padiflow:jeda-commit");}},[data,el]);
 useEffect(()=>{
  el.dataset.reactJedaReady="1";performance.mark("padiflow:jeda-ready");
  return ()=>{delete el.dataset.reactJedaReady;};
 },[el]);
 useEffect(()=>{el.hidden=!data.jumlah;},[el,data]);
 useEffect(()=>{
  let stopped=false,sequence=0,active:AbortController|undefined;
  const base=new URL(location.href);base.searchParams.delete("halaman_jeda");base.hash="";
  const allowed=(u:URL)=>{const p=new URL(u);p.searchParams.delete("halaman_jeda");p.hash="";return u.origin===location.origin&&u.pathname===path&&p.href===base.href;};
  async function load(u:URL,push:boolean){
   const serial=++sequence;active?.abort();active=new AbortController();setBusy(true);
   try {
    const api=new URL(endpoint,location.origin);api.searchParams.set("halaman_jeda",u.searchParams.get("halaman_jeda")||"1");
    const r=await fetch(api,{credentials:"same-origin",cache:"no-store",redirect:"error",signal:active.signal,headers:{Accept:"application/json"}});
    if(!r.ok||r.headers.get("x-padiflow-contract")!=="riwayat-jeda-v1")throw Error("Reader unavailable");
    const next=checked(await r.json());if(stopped||serial!==sequence||!el.isConnected)return;
    if(push)history.pushState({...history.state,padiflowJeda:1},"",u);
    setData(next);setBusy(false);performance.mark("padiflow:jeda-data");
   }catch(e){if(stopped||serial!==sequence||(e instanceof DOMException&&e.name==="AbortError"))return;location.assign(u.href);}
  }
  const click=(e:MouseEvent)=>{
   const a=(e.target as Element).closest<HTMLAnchorElement>("nav a");if(!a||!el.contains(a)||e.button!==0||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return;
   const u=new URL(a.href);if(!allowed(u))return;e.preventDefault();load(u,true);
  };
  el.addEventListener("click",click);
  window.PINDAH?.aturPembacaRiwayat(address=>{if(stopped||!el.isConnected)return false;const u=new URL(location.href);if(!allowed(u)||u.pathname+u.search!==address)return false;load(u,false);return true;});
  return ()=>{stopped=true;++sequence;active?.abort();el.removeEventListener("click",click);};
 },[el,endpoint,path]);
 function href(page:number){const u=new URL(location.href);u.searchParams.set("halaman_jeda",String(page));u.hash="riwayat-jeda";return u.href;}
 return <><h2>Riwayat jeda proses</h2><p className="bantu">Waktu kejadian berbeda dari waktu pencatatan. Perubahan kondisi tidak melanjutkan mesin.</p><ol className="jeda-riwayat__daftar">{data.items.map((i,n)=><li className="jeda-riwayat__catatan" key={n}><h3>{i.aksi}{i.dibatalkan?" · Dibatalkan":""}</h3><p><strong>{i.petugas}</strong></p><dl>{[["Waktu kejadian",i.waktu],["Dicatat pada",i.dicatat],["Penyebab",i.sebab],...(i.catatan?[["Catatan kondisi",i.catatan]]:[]),...(i.alasan?[["Alasan terlambat",i.alasan]]:[])].map(([label,value])=><div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl></li>)}</ol>{data.halaman_total>1&&<nav aria-label="Halaman riwayat jeda" aria-busy={busy||undefined}>{data.halaman>1&&<a className="btn btn--kecil" href={href(data.halaman-1)}>Lebih baru</a>}<span>Halaman {data.halaman} / {data.halaman_total}</span>{data.halaman<data.halaman_total&&<a className="btn btn--kecil" href={href(data.halaman+1)}>Lebih lama</a>}</nav>}</>;
}
const roots=new Map<HTMLElement,Root>();
export function mountJeda(){
 for(const [el,root] of roots)if(!el.isConnected){root.unmount();roots.delete(el);}
 document.querySelectorAll<HTMLElement>("section[data-jeda-rest]").forEach(el=>{
  if(roots.has(el))return;
  try {const endpoint=el.dataset.jedaRest||"",match=endpoint.match(/^\/api\/padiflow\/v1\/riwayat\/(giling|sosoh|pengeringan)\/([1-9]\d*)\/jeda$/);if(!match)throw Error("Invalid endpoint");
   const seed=checked(JSON.parse(el.dataset.jedaSeed||"null")),root=createRoot(el);roots.set(el,root);root.render(<Jeda el={el} seed={seed} endpoint={endpoint} path={"/riwayat-"+match[1]+"/"+match[2]}/>);
  }catch{/* Canonical server HTML remains intact if configuration is unsupported. */}
 });
}
