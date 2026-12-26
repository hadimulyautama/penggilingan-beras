import {mountQcGiling} from "../features/qc/pk-giling";
import {mountQcDry} from "../features/qc/gabah-kering";
import {mountQcSosoh} from "../features/qc/sosoh";
import {mountJeda} from "../features/riwayat/jeda";
import {createElement, type ReactNode} from "react";
import {createRoot, type Root} from "react-dom/client";

// Incremental component only. Server HTML supplies the canonical visible controls;
// every destination still passes the original server permission guard.
type Item = string | {tag:"a"|"span";attrs:Record<string,string>;children:Item[]};
function read(node:Node):Item {
  if(node.nodeType===Node.TEXT_NODE) return node.textContent??"";
  if(!(node instanceof HTMLElement)||!["A","SPAN"].includes(node.tagName)) throw new Error("Unsupported navigation node");
  const attrs:Record<string,string>={};
  for(const a of node.attributes) {
    if(a.name==="href"&&(!a.value.startsWith("/")||a.value.startsWith("//"))) throw new Error("Unsafe destination");
    if(["class","href","aria-current","aria-disabled","title"].includes(a.name)||a.name.startsWith("data-")) attrs[a.name==="class"?"className":a.name]=a.value;
  }
  return {tag:node.tagName.toLowerCase() as "a"|"span",attrs,children:Array.from(node.childNodes,read)};
}
function render(item:Item,key:number):ReactNode {
  return typeof item==="string"?item:createElement(item.tag,{...item.attrs,key},item.children.map(render));
}
function Navigation({items}:{items:Item[]}) { return <>{items.map(render)}</>; }
const roots=new Map<HTMLElement,Root>();
function mount() {
  mountQcSosoh();
  mountQcDry();
  mountQcGiling();
  document.documentElement.dataset.qcReactModule="1";
  const bootstrap=document.querySelector<HTMLScriptElement>('script[data-padi-react]');
  if(bootstrap&&bootstrap.dataset.navReact!=="1")return;
  mountJeda();
  for(const [el,root] of roots) if(!el.isConnected) {root.unmount();roots.delete(el);}
  document.querySelectorAll<HTMLElement>(".laporan-nav > .kontrol-halaman > nav.kontrol-tab,.laporan-nav > nav.laporan-nav__jenis").forEach(el=>{
    if(el.dataset.reactRiwayat) return;
    try {
      const items=Array.from(el.childNodes,read);
      el.dataset.reactRiwayat="1";
      const root=createRoot(el);roots.set(el,root);root.render(<Navigation items={items}/>);
    } catch { /* canonical server controls remain available if conversion fails */ }
  });
}
mount();
new MutationObserver(mount).observe(document.documentElement,{subtree:true,childList:true});
