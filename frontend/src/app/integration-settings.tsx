import {Component,useState,type ReactNode,type FormEvent} from "react";
import {createRoot,type Root} from "react-dom/client";
type View={mode:string;health:string;can_edit:boolean;policy_revision:string;outgoing_min_kg:string;return_min_kg:string};
type Input={request_id:string;expected_revision:string;outgoing_min_kg:string;return_min_kg:string};
type Props={view:View;input:Input;csrf:string};
type Receipt={request_id:string;policy_revision:number;outgoing_min_kg:string;return_min_kg:string};
type Answer={ok:boolean;status:number;message:string;data:null|{receipt:Receipt;current:View}};
function Form({view:initial,input:original,csrf}:Props){
 const [view,setView]=useState(initial),[input,setInput]=useState(original),[busy,setBusy]=useState(false);
 const [message,setMessage]=useState(""),[uncertain,setUncertain]=useState(false),[saved,setSaved]=useState(false),[refresh,setRefresh]=useState(false);
 const update=(name:"outgoing_min_kg"|"return_min_kg",value:string)=>setInput(p=>({...p,[name]:value}));
 function apply(answer:Answer){
  if(!answer||typeof answer.ok!=="boolean"||typeof answer.status!=="number")throw Error();
  if(answer.ok){
   if(!answer.data||answer.data.receipt.request_id!==input.request_id||typeof answer.data.current.can_edit!=="boolean")throw Error();
   setView(answer.data.current);setSaved(true);setUncertain(false);
   setMessage(`Pengaturan tersimpan · revisi ${answer.data.receipt.policy_revision}.`);
  }else{setMessage(answer.message);setUncertain(answer.status===503);setRefresh(answer.status===409);}
 }
 async function submit(event:FormEvent<HTMLFormElement>){
  event.preventDefault();if(busy||uncertain||saved||refresh)return;
  const body=new FormData(event.currentTarget);setBusy(true);setMessage("");
  const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),20000);
  try{const r=await fetch("/pengaturan/integrasi",{method:"POST",body,credentials:"same-origin",headers:{Accept:"application/json"},signal:controller.signal});apply(await r.json());}
  catch{setUncertain(true);setMessage("Hasil Simpan belum dapat dipastikan. Periksa status kiriman yang sama.");}
  finally{clearTimeout(timeout);setBusy(false);}
 }
 async function status(){
  if(busy)return;setBusy(true);
  try{const r=await fetch(`/pengaturan/integrasi/status/${encodeURIComponent(input.request_id)}`,{credentials:"same-origin",headers:{Accept:"application/json"}}),answer=await r.json();
   if(answer.ok&&answer.data===null){setMessage("Kiriman belum tercatat. Halaman ini tidak mengirim ulang perubahan.");setUncertain(true);}else apply(answer);
  }catch{setMessage("Status kiriman belum dapat dipastikan.");}finally{setBusy(false);}
 }
 const locked=!view.can_edit||busy||uncertain||saved||refresh;
 return <><p>Mode: <strong>{view.mode}</strong> · {view.health}</p>
 <p>Ambang ini berlaku untuk proses baru. Aturan proses yang sudah berjalan tetap.</p>
 {view.mode==="Mandiri"&&<p>Mode Mandiri tidak memerlukan tiket TeraFlow.</p>}
 <form method="post" action="/pengaturan/integrasi" className="org-form" data-jaga-isian="" onSubmit={submit}>
  <input type="hidden" name="_csrf" value={csrf}/><input type="hidden" name="request_id" value={input.request_id}/>
  <input type="hidden" name="expected_revision" value={input.expected_revision}/><input type="hidden" name="kembali_pengaturan" value="/pengaturan/integrasi"/>
  <label>Minimum bobot pengiriman (kg)<input className="fld" name="outgoing_min_kg" inputMode="decimal" value={input.outgoing_min_kg} onChange={e=>update("outgoing_min_kg",e.target.value)} required disabled={locked}/></label>
  <label>Minimum bobot retur (kg)<input className="fld" name="return_min_kg" inputMode="decimal" value={input.return_min_kg} onChange={e=>update("return_min_kg",e.target.value)} required disabled={locked}/></label>
  <p className="bantu">Pada mode Terintegrasi, bobot tepat atau di atas ambang wajib tiket yang sah; di bawahnya opsional.</p>
  <button className="btn btn--utama" type="submit" disabled={locked}>Simpan</button>
 </form>{message&&<p className={saved?"pesan pesan--ok":"nota nota--buruk"} role={saved?"status":"alert"}>{message}</p>}
 {uncertain&&<button className="btn" type="button" disabled={busy} onClick={status}>Periksa status kiriman ini</button>}
 {(saved||refresh)&&<p><a href="/pengaturan/integrasi">Baca pengaturan terbaru</a></p>}</>;
}
class NativeFallback extends Component<{html:string;children:ReactNode},{failed:boolean}>{
 state={failed:false};static getDerivedStateFromError(){return {failed:true};}
 render(){return this.state.failed?<div dangerouslySetInnerHTML={{__html:this.props.html}}/>:this.props.children;}
}
const roots=new Map<HTMLElement,Root>();
function mount(){
 for(const [el,root] of roots)if(!el.isConnected){root.unmount();roots.delete(el);}
 const target=document.querySelector<HTMLElement>("[data-integration-settings]"),seed=document.getElementById("integration-settings-props");
 if(!target||!seed||roots.has(target))return;
 try{const props:Props=JSON.parse(seed.textContent||"");if(!props.view||!props.input||typeof props.csrf!=="string")return;
  for(const name of ["outgoing_min_kg","return_min_kg"] as const){const field=target.querySelector<HTMLInputElement>(`[name=${name}]`);if(field)props.input[name]=field.value;}
  const html=target.innerHTML,root=createRoot(target);roots.set(target,root);root.render(<NativeFallback html={html}><Form {...props}/></NativeFallback>);
 }catch{/* Canonical form remains when module input is absent/invalid. */}
}
mount();new MutationObserver(mount).observe(document.documentElement,{childList:true,subtree:true});
