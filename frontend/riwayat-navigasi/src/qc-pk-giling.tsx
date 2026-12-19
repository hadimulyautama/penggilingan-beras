import {createElement,type ReactNode,type CSSProperties} from "react";
import {createRoot,type Root} from "react-dom/client";
import {flushSync} from "react-dom";
// One authorized response supplies immutable presentation input; no fetch, scores,
// cross-request data cache, hidden destination or replacement controls.
type Item=string|{tag:string;attrs:Record<string,string|boolean|CSSProperties>;children:Item[]};
const tags=new Set(["div","section","h2","h3","p","span","strong","small","dl","dt","dd","a","time","details","summary","table","thead","tbody","tr","th","td","b","br"]);
const styles=new Set(["background-color","color","print-color-adjust","-webkit-print-color-adjust"]);
function local(x:string){return x.startsWith("/")&&!x.startsWith("//")&&!/[\r\n\\]/.test(x);}
function read(node:Node,budget:{n:number},depth=0):Item{
 if(++budget.n>250000||depth>128)throw Error("QC milling presentation size");
 if(node.nodeType===Node.TEXT_NODE){const s=node.textContent??"";if(s.length>32768)throw Error("QC milling text");return s;}
 if(node.nodeType===Node.COMMENT_NODE)return "";
 if(!(node instanceof HTMLElement)||!tags.has(node.tagName.toLowerCase()))throw Error("QC milling element");
 const attrs:Record<string,string|boolean|CSSProperties>={};
 for(const a of node.attributes){
  const k=a.name;
  if(k==="style"){
   const style:Record<string,string>={};
   for(let n=0;n<node.style.length;n++){const name=node.style[n];if(!styles.has(name)||node.style.getPropertyPriority(name))throw Error("QC milling style");
    const camel=name.replace(/-([a-z])/g,(_,c:string)=>c.toUpperCase());style[camel]=node.style.getPropertyValue(name);
   }
   attrs.style=style as CSSProperties;
  }else if(k==="hidden"||k==="open")attrs[k]=true;
  else if(k==="href"){if(!local(a.value))throw Error("QC milling link");attrs.href=a.value;}
  else if(["id","title","role","scope","class","colspan","rowspan","datetime"].includes(k)||/^aria-[a-z-]+$/.test(k)||/^data-[a-z0-9-]+$/.test(k)){
   attrs[k==="class"?"className":k==="colspan"?"colSpan":k==="rowspan"?"rowSpan":k==="datetime"?"dateTime":k]=a.value;
  }else throw Error("QC milling attribute");
 }
 return {tag:node.tagName.toLowerCase(),attrs,children:Array.from(node.childNodes,n=>read(n,budget,depth+1))};
}
function render(item:Item,key:number):ReactNode{
 if(typeof item==="string")return item;
 // Native deliberately emits style="" for uncoloured numeric values.
 // React omits an empty style object; retain that exact DOM attribute too.
 const emptyStyle=typeof item.attrs.style==="object"&&Object.keys(item.attrs.style).length===0;
 const props={...item.attrs,key,...(emptyStyle?{ref:(el:HTMLElement|null)=>{if(el)el.setAttribute("style","");}}:{})};
 return item.tag==="br"?createElement(item.tag,props):createElement(item.tag,props,item.children.map(render));
}
function Content({items}:{items:Item[]}){return <>{items.map(render)}</>;}
const roots=new Map<HTMLElement,Root>();
export function mountQcGiling(){
 for(const [el,root]of roots)if(!el.isConnected){const nodes=Array.from(el.childNodes);root.unmount();el.replaceChildren(...nodes);roots.delete(el);delete el.dataset.qcGilingReact;}
 const current=document.querySelector<HTMLElement>(".bingkai")?.dataset.pindahKonteks;
 for(const host of document.querySelectorAll<HTMLElement>('[data-riwayat-qc][data-qc-kind="pk-hasil-giling"][data-qc-giling-context],[data-riwayat-qc][data-qc-kind="pk-luar"][data-qc-giling-context],[data-qc-pk-list][data-qc-giling-context]')){
  if(!current||host.dataset.qcGilingContext!==current)continue;
  for(const el of host.querySelectorAll<HTMLElement>("[data-qc-giling-part]")){
   if(roots.has(el)||el.dataset.qcGilingReact||el.contains(document.activeElement))continue;
   const original=Array.from(el.childNodes);let root:Root|undefined;
   try{
    const budget={n:0},items=original.map(n=>read(n,budget));let failed=false;
    root=createRoot(el,{onUncaughtError:()=>{failed=true;}});roots.set(el,root);
    flushSync(()=>root!.render(<Content items={items}/>));if(failed)throw Error("QC milling render");el.dataset.qcGilingReact="1";
   }catch{if(root){root.unmount();roots.delete(el);el.replaceChildren(...original);}el.dataset.qcGilingReact="native";}
  }
 }
}
