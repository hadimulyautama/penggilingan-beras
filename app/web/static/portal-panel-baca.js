/* Panel yang sudah disahkan dalam satu HTML pelanggan; bukan pemuat/editor aksi. */
(() => {
 'use strict';
 const parameter=['tab_detail','tab_qc','tab'];
 function dasar(value){const u=new URL(value,location.href);u.hash='';parameter.forEach(k=>u.searchParams.delete(k));u.searchParams.sort();return u.href;}
 function kelompok(nav){
  if(!nav||nav.closest('[data-portal-proses],[data-portal-menunggu]'))return null;
  const main=document.getElementById('isi-pelanggan'),tabs=[...nav.querySelectorAll('a[role=tab][aria-controls][href]')];
  const panels=tabs.map(a=>main.querySelector('[role=tabpanel][id="'+CSS.escape(a.getAttribute('aria-controls'))+'"]'));
  if(tabs.length<2||!panels.every(Boolean)||new Set(panels).size!==tabs.length)return null;
  const urls=tabs.map(a=>new URL(a.href,location.href));
  if(urls.some(u=>u.origin!==location.origin||u.pathname!==location.pathname)||new Set(urls.map(u=>dasar(u.href))).size!==1)return null;
  return {nav,tabs,panels,urls};
 }
 function tampil(g,i,alamat=false){
  if(!g||i<0)return false;
  g.tabs.forEach((a,n)=>{a.setAttribute('aria-selected',String(n===i));a.removeAttribute('aria-current');a.tabIndex=n===i?0:-1;});g.panels.forEach((p,n)=>p.hidden=n!==i);
  const r=g.tabs[i].getBoundingClientRect(),b=g.nav.getBoundingClientRect();if(r.left<b.left)g.nav.scrollLeft-=b.left-r.left;else if(r.right>b.right)g.nav.scrollLeft+=r.right-b.right;
  if(alamat){const u=g.urls[i];history.replaceState(history.state,'',u.pathname+u.search+u.hash);}
  return true;
 }
 function siapkan(){
  document.querySelectorAll('#isi-pelanggan .portal-panel-tabs').forEach(nav=>{
   const g=kelompok(nav);if(!g)return;const u=new URL(location.href);
   let index=g.urls.findIndex(t=>parameter.some(k=>u.searchParams.has(k)&&u.searchParams.get(k)===t.searchParams.get(k)));
   if(index<0&&u.hash)index=g.panels.findIndex(p=>p.id===u.hash.slice(1));
   if(index<0)index=g.tabs.findIndex(a=>a.getAttribute('aria-selected')==='true');
   tampil(g,index<0?0:index);
  });
 }
 document.addEventListener('click',e=>{
  if(e.defaultPrevented||e.button!==0||e.metaKey||e.ctrlKey||e.altKey||e.shiftKey)return;
  const a=e.target.closest('a[role=tab][aria-controls]');if(!a||a.target||a.hasAttribute('download'))return;
  const g=kelompok(a.closest('.portal-panel-tabs'));if(!g)return;
  if(tampil(g,g.tabs.indexOf(a),true)){e.preventDefault();e.stopPropagation();}
 },true);
 document.addEventListener('keydown',e=>{
  const a=e.target.closest('.portal-panel-tabs [role=tab]');if(!a)return;
  const g=kelompok(a.closest('.portal-panel-tabs')),i=g?.tabs.indexOf(a);if(!g||i<0||!['ArrowLeft','ArrowRight','Home','End',' ','Enter'].includes(e.key))return;
  e.preventDefault();e.stopPropagation();const n=e.key==='Home'?0:e.key==='End'?g.tabs.length-1:e.key==='ArrowRight'?(i+1)%g.tabs.length:e.key==='ArrowLeft'?(i+g.tabs.length-1)%g.tabs.length:i;
  tampil(g,n,true);g.tabs[n].focus({preventScroll:true});
 },true);
 window.PORTAL_PANEL_BACA={lokal(a){return !!kelompok(a?.closest('.portal-panel-tabs'));},alamatSegar(value){
  const g=[...document.querySelectorAll('#isi-pelanggan .portal-panel-tabs')].map(kelompok).find(Boolean);
  return g&&dasar(value)===dasar(location.href)?location.pathname+location.search:value;
 }};
 window.addEventListener('portal:halaman',siapkan);window.addEventListener('hashchange',siapkan);window.addEventListener('popstate',siapkan);siapkan();
})();
