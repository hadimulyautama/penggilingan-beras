/* Customer presentation only. All panels come from one authorized server read. */
(() => {
 'use strict';
 const path=/^\/pelanggan\/proses-aktif\/(pengeringan|pendinginan|giling|sosoh)\/[\w-]+$/;
 function base(value){const u=new URL(value,location.href);u.hash='';for(const key of ['tab_detail','pelanggan_id','pemilik','kepemilikan'])u.searchParams.delete(key);u.searchParams.sort();return u.href;}
 function group(root){
  const nav=root.querySelector('.portal-proses-tabs');if(!nav)return null;
  const tabs=[...nav.querySelectorAll('a[role=tab][aria-controls]')];
  const panels=tabs.map(t=>[...root.querySelectorAll('[role=tabpanel]')].find(p=>p.id===t.getAttribute('aria-controls')));
  return tabs.length===4&&panels.every(Boolean)?{nav,tabs,panels}:null;
 }
 function show(root,id,update=false){
  const g=group(root),index=g?.panels.findIndex(p=>p.id===id);if(!g||index<0)return false;
  if(root.hasAttribute('data-portal-menunggu'))return false;
  g.panels.forEach((p,i)=>p.hidden=i!==index);g.tabs.forEach((t,i)=>{t.setAttribute('aria-selected',String(i===index));t.tabIndex=i===index?0:-1;});
  const selected=g.tabs[index].getBoundingClientRect(),bar=g.nav.getBoundingClientRect();
  if(selected.left<bar.left)g.nav.scrollLeft-=bar.left-selected.left;
  else if(selected.right>bar.right)g.nav.scrollLeft+=selected.right-bar.right;
  if(update){const u=new URL(location.href);u.searchParams.set('tab_detail',id.slice(6));u.hash=id;history.replaceState(history.state,'',u.pathname+u.search+u.hash);}
  return true;
 }
 function prepare(){
  if(!path.test(location.pathname))return;
  const root=document.querySelector('[data-portal-proses]');if(!root||root.hasAttribute('data-portal-menunggu'))return;
  const g=group(root);if(!g)return;
  const u=new URL(location.href),hash=u.hash.slice(1),query=u.searchParams.get('tab_detail');
  const selected=g.tabs.find(t=>t.getAttribute('aria-selected')==='true');
  show(root,g.panels.some(p=>p.id===hash)?hash:query&&g.panels.some(p=>p.id==='panel-'+query)?'panel-'+query:selected?.getAttribute('aria-controls')||g.panels[0].id);
  if(g.nav.portalProsesFocus?.isConnected){g.nav.portalProsesFocus.focus({preventScroll:true});delete g.nav.portalProsesFocus;}
 }
 document.addEventListener('click',e=>{
  if(e.defaultPrevented||e.button!==0||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey||!path.test(location.pathname))return;
  const a=e.target.closest('a[aria-controls],a[href]'),root=a?.closest('[data-portal-proses]');if(!a||!root||a.target||a.hasAttribute('download'))return;
  const g=group(root);if(!g)return;
  if(a.getAttribute('aria-disabled')==='true'){if(g.tabs.includes(a)){e.preventDefault();e.stopPropagation();}return;}
  if(!a.hasAttribute('href'))return;
  const u=new URL(a.href,location.href);
  if(u.origin!==location.origin||u.pathname!==location.pathname||base(u.href)!==base(location.href)||!g.panels.some(p=>p.id===u.hash.slice(1)))return;
  if(show(root,u.hash.slice(1),true)){e.preventDefault();e.stopPropagation();}
 },true);
 document.addEventListener('keydown',e=>{
  const a=e.target.closest('.portal-proses-tabs [role=tab]'),root=a?.closest('[data-portal-proses]');if(!a||!root||!path.test(location.pathname))return;
  const g=group(root),i=g?.tabs.indexOf(a);if(!g||i<0)return;
  if(!['ArrowLeft','ArrowRight','Home','End',' ','Enter'].includes(e.key))return;
  e.preventDefault();e.stopPropagation();
  if(root.hasAttribute('data-portal-menunggu'))return;
  const n=e.key==='Home'?0:e.key==='End'?g.tabs.length-1:e.key==='ArrowRight'?(i+1)%g.tabs.length:e.key==='ArrowLeft'?(i+g.tabs.length-1)%g.tabs.length:i;
  show(root,g.tabs[n].getAttribute('aria-controls'),true);g.tabs[n].focus({preventScroll:true});
 },true);
 window.addEventListener('portal:halaman',prepare);
 window.addEventListener('hashchange',prepare);
 window.addEventListener('popstate',prepare);
 // A background read may finish after a local tab click. Its data is still
 // current for this process, but the older request URL must not select a tab.
 window.PORTAL_PROSES_BACA={kunci(value){
  const u=new URL(value,location.href);return path.test(u.pathname)?base(u.href):value;
 },alamatSegar(value){
  if(!path.test(location.pathname)||!document.querySelector('[data-portal-proses]'))return value;
  const u=new URL(value,location.href);return base(u.href)===base(location.href)?location.pathname+location.search:value;
 }};
 prepare();
})();
