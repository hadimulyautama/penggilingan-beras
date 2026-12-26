import {Component,type ReactNode} from "react";
import {createRoot,type Root} from "react-dom/client";
import {flushSync} from "react-dom";
import {Operasional} from "../features/operasional/Operasional.js";
import {isView} from "../features/operasional/types.js";
class Boundary extends Component<{failed:()=>void;children:ReactNode},{failed:boolean}>{
 state={failed:false};static getDerivedStateFromError(){return{failed:true};}
 componentDidCatch(){this.props.failed();}
 render(){return this.state.failed?null:this.props.children;}
}
const roots=new Map<HTMLElement,Root>();
function edited(root:HTMLElement){
 if(root.contains(document.activeElement))return true;
 if(Array.from(root.querySelectorAll("details")).some(x=>x.open))return true;
 return Array.from(root.querySelectorAll<HTMLInputElement>("input")).some(x=>x.type==="checkbox"?x.checked!==x.defaultChecked:x.value!==x.defaultValue);
}
function mount(){
 for(const [el,root]of roots)if(!el.isConnected){root.unmount();roots.delete(el);}
 const seed=document.getElementById("operasional-props"),target=document.querySelector<HTMLElement>(".pg > .pg-rincian");
 if(!seed||!target||roots.has(target)||target.dataset.operasionalNative)return;
 try{
 const view:unknown=JSON.parse(seed.textContent??"");
 if(!isView(view)||location.pathname!=="/pengaturan/"+view.mode)return;
 const tokens=Array.from(target.querySelectorAll<HTMLInputElement>('input[name="_csrf"]'));
 if(!tokens.length||tokens.some(x=>x.value!==view.csrf))return;
 // Revalidation/late modules must retain the user's original Native form.
 if(edited(target)){target.dataset.operasionalNative="edited";return;}
 const html=target.innerHTML,root=createRoot(target);let failed=false;
 const restore=()=>{failed=true;queueMicrotask(()=>{root.unmount();roots.delete(target);if(target.isConnected){target.innerHTML=html;target.dataset.operasionalNative="render-failed";}});};
 roots.set(target,root);
 flushSync(()=>root.render(<Boundary failed={restore}><Operasional view={view}/></Boundary>));
 if(!failed)target.dataset.operasionalReact="1";
 }catch{/* The Native form remains the fallback; no network/POST is issued here. */}
}
mount();new MutationObserver(mount).observe(document.documentElement,{childList:true,subtree:true});
