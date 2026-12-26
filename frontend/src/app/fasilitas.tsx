import {Component,type ReactNode} from "react";
import {createRoot,type Root} from "react-dom/client";
import {flushSync} from "react-dom";
import {FasilitasIsi} from "../features/fasilitas/Fasilitas.js";
import type {FasilitasView} from "../features/fasilitas/types.js";

declare global {interface Window {pfPengaturanAlat?:{mount:(root?:Element,preserveOperation?:boolean)=>void}}}
class Boundary extends Component<{failed:()=>void;children:ReactNode},{failed:boolean}> {
 state={failed:false};static getDerivedStateFromError(){return {failed:true};}
 componentDidCatch(){this.props.failed();}
 render(){return this.state.failed?null:this.props.children;}
}
const roots=new Map<HTMLElement,Root>();
function dirty(el:HTMLElement){
 if(el.querySelector('[data-pengaturan-simpan-state]'))return true;
 return Array.from(el.querySelectorAll<HTMLInputElement|HTMLSelectElement>('input,select')).some(f=>{
   if(f instanceof HTMLSelectElement){const original=Array.from(f.options).find(o=>o.defaultSelected)??f.options[0];return f.value!==(original?.value??"");}
   return f.type==='checkbox'?f.checked!==f.defaultChecked:f.value!==f.defaultValue;
 });
}
function valid(v:FasilitasView){
 return v && ['mesin','jenis'].includes(v.mode) && ['jenis','gudang','lini','dryer','penjalan'].every(k=>Array.isArray(v[k as keyof FasilitasView])) &&
 typeof v.csrf==='string' && !!v.csrf && !!v.operasi && typeof v.operasi.editDryer==='string' && typeof v.operasi.tambahDryer==='string' &&
 typeof v.isian==='object' && v.isian!==null && ('asal_isian' in v);
}
function mount(){
 for(const [el,root] of roots)if(!el.isConnected){root.unmount();roots.delete(el);}
 const target=document.querySelector<HTMLElement>('[data-fasilitas]'),seed=document.getElementById('fasilitas-props');
 if(!target||!seed||roots.has(target)||target.dataset.fasilitasNative||target.dataset.fasilitasGuardReady!=="1")return;
 try {
  const payload=JSON.parse(seed.textContent??'');const view:FasilitasView={...payload.view,csrf:payload.csrf,isian:{...payload.view.isian},operasi:{...payload.view.operasi}};
  if(!valid(view))return;
  // Instant navigation can insert HTML before its script tags replay.
  window.pfPengaturanAlat?.mount(target);
  // The native root/dirty guard remains in place. Never replace a dirty or
  // unresolved form, and never render fresh hidden IDs into old input values.
  if(dirty(target)){
   // Preserve edits made before the ordered guard script finished loading.
   // Adopt the existing dirty DOM into that same delegated guard, no submit.
   target.dispatchEvent(new Event('input',{bubbles:true}));
   target.dataset.fasilitasNative='draft-or-pending';return;
  }
  const csrf=Array.from(target.querySelectorAll<HTMLInputElement>('input[name=_csrf]'));
  if(!csrf.length||csrf.some(f=>f.value!==view.csrf))return;
  // Existing form binding owns each new intent, including cached GET visits.
  // Adopt that live token before replacing DOM; React must not create/rotate it.
  for(const [path,key,kind] of [["/pengaturan/alat/dryer/edit","editDryer","dryer-edit"],["/pengaturan/alat/dryer","tambahDryer","dryer-tambah"]] as const){
   const op=target.querySelector<HTMLInputElement>(`form[action="${path}"] input[name=_operasi_alat]`);
   if(op){view.operasi[key]=op.value;if(view.asal_isian?.formulir===kind)view.isian={...view.isian,_operasi_alat:op.value};}
  }
  const html=target.innerHTML;let failed=false;const root=createRoot(target);
  const restore=()=>{failed=true;queueMicrotask(()=>{
   root.unmount();roots.delete(target);if(!target.isConnected)return;
   target.innerHTML=html;target.dataset.fasilitasNative='render-failed';window.pfPengaturanAlat?.mount(target,true);
  });};
  roots.set(target,root);
  flushSync(()=>root.render(<Boundary failed={restore}><FasilitasIsi view={view}/></Boundary>));
  if(!failed){target.dataset.fasilitasReact='1';window.pfPengaturanAlat?.mount(target,true);}
 } catch {/* Native HTML remains available when the module payload is unusable. */}
}
window.addEventListener('pf:fasilitas-ready',mount);
mount();new MutationObserver(mount).observe(document.documentElement,{childList:true,subtree:true});
