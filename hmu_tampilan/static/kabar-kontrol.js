/* Pengikat mengikuti halaman Kabar yang diganti PINDAH. */
(function(){const root=document.querySelector('.kb'),dialog=root?.querySelector('#kb-panduan'),b=root?.querySelector('[data-kb-panduan]');if(!dialog||!b||b.dataset.siap)return;b.dataset.siap='1';b.addEventListener('click',()=>dialog.showModal());dialog.querySelector('[data-kb-tutup]').addEventListener('click',()=>dialog.close());dialog.addEventListener('close',()=>{if(b.isConnected)b.focus()});dialog.addEventListener('click',e=>{const r=dialog.getBoundingClientRect();if(e.target===dialog&&(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom))dialog.close()});})();

/* Daftar ponsel bertahap; setiap kartu tetap membawa form status native.
 * Tidak ada POST, prefetch arsip, atau penyimpanan data lintas akun di sini. */
(function(){
 'use strict';
 const root=document.querySelector('section.kb,section.kb-kerangka');
 if(!root||root.dataset.kbUi)return;root.dataset.kbUi='1';
 let cleanup=()=>{};
 function navigasi(form,event){
  if(!window.PINDAH||event.defaultPrevented)return;
  const target=new URL(form.action,location.href);target.search=new URLSearchParams(new FormData(form)).toString();
  if(target.origin!==location.origin||target.pathname!=='/kabar')return;
  event.preventDefault();const link=document.createElement('a');link.href=target.pathname+target.search;link.hidden=true;root.append(link);link.click();link.remove();
 }
 function pasang(){
  cleanup();
  const form=root.querySelector('[data-kb-size]');
  if(form&&!form.dataset.siap){
   form.dataset.siap='1';form.addEventListener('submit',e=>navigasi(form,e));
   if(typeof form.requestSubmit==='function'){
    form.querySelector('select').addEventListener('change',()=>form.requestSubmit());
    form.querySelector('[data-kb-size-submit]').hidden=true;
   }
  }
  if(!root.classList.contains('kb')||!window.IntersectionObserver||!matchMedia('(max-width:650px)').matches)return;
  const list=root.querySelector('[data-kb-list]'),more=root.querySelector('[data-kb-load]'),next=root.querySelector('[data-kb-older]');
  if(!list||!more)return;
  const button=more.querySelector('[data-kb-load-button]'),status=more.querySelector('[data-kb-load-status]');
  const initial=location.pathname+location.search,context=root.dataset.kabarKonteks;
  const snapshot=root.dataset.sampai,size=Number(root.dataset.batas),total=root.dataset.kabarTotal;
  let href=next?.getAttribute('href'),busy=false,failed=false,scrolled=false,active=true,controller;
  const seen=new Set(Array.from(root.querySelectorAll('[data-kabar-id]'),n=>n.dataset.kabarId));
  function berubah(){return !active||!root.isConnected||location.pathname+location.search!==initial;}
  function siap(){
   if(berubah())return;
   more.hidden=false;button.disabled=busy;button.hidden=!href;
   if(!href)status.textContent='Semua hasil filter sudah ditampilkan.';
  }
  async function baca(){
   if(busy||!href||berubah()||!matchMedia('(max-width:650px)').matches||root.querySelector('dialog[open]'))return;
   const target=new URL(href,location.href);
   if(target.origin!==location.origin||target.pathname!=='/kabar')return;
   busy=true;failed=false;button.disabled=true;status.textContent='Memuat kabar berikutnya…';controller=new AbortController();
   const timeout=setTimeout(()=>controller.abort(),15000);
   try{
    const response=await fetch(target.href,{credentials:'same-origin',cache:'no-store',headers:{'X-Pindah':'1'},signal:controller.signal});
    if(berubah())return;
    if(!response.ok||response.redirected)throw Error('Kabar berikutnya belum dapat dibaca.');
    const doc=new DOMParser().parseFromString(await response.text(),'text/html'),fresh=doc.querySelector('section.kb');
    if(berubah())return;
    const rows=Array.from(fresh?.querySelectorAll('[data-kabar-id]')||[]);
    // Retensi dapat menghapus cursor saat halaman masih terbuka. Hentikan
    // kelompok lama tanpa mencampurkan halaman pertama ke kartu yang tersisa.
    if(fresh?.dataset.kabarAnchorHilang==='1'){
     const csrf=root.querySelector('input[name="_csrf"]')?.value,latest=fresh.querySelector('[data-kb-latest]'),part=fresh.querySelector('[data-kb-list]');
     if(fresh.dataset.kabarKonteks!==context||fresh.dataset.sampai!==snapshot||fresh.dataset.batas!==String(size)||fresh.dataset.tab!==root.dataset.tab||doc.documentElement.dataset.versi!==document.documentElement.dataset.versi||!csrf||fresh.querySelector('input[name="_csrf"]')?.value!==csrf||rows.length||!part||part.querySelector('script,form')||!latest)throw Error('Sesi berubah. Muat ulang halaman.');
     const url=new URL(latest.getAttribute('href'),location.href);if(url.origin!==location.origin||url.pathname!=='/kabar'||url.searchParams.has('sebelum')||url.searchParams.has('sampai'))throw Error('Tujuan Kabar berubah.');
     list.replaceChildren(...Array.from(part.childNodes,n=>document.importNode(n,true)));
     const link=document.createElement('a');link.href=url.pathname+url.search;link.className='btn';link.textContent='Kembali ke kabar terbaru';list.append(link);
     next?.remove();root.querySelector('[data-kb-range]').textContent='Halaman lama tidak tersedia';
     const unread=root.querySelector('[data-kabar-belum]'),freshUnread=fresh.querySelector('[data-kabar-belum]');if(unread&&freshUnread)unread.textContent=freshUnread.textContent;
     const all=root.querySelector('[data-kabar-semua]'),freshAll=fresh.querySelector('[data-kabar-semua]');if(all&&freshAll)all.disabled=freshAll.disabled;root.dataset.kabarTotal=fresh.dataset.kabarTotal;
     cleanup();root.classList.remove('kb-infinite');more.hidden=true;return;
    }
    if(!fresh||fresh.dataset.kabarKonteks!==context||fresh.dataset.sampai!==snapshot||fresh.dataset.batas!==String(size)||fresh.dataset.tab!==root.dataset.tab||fresh.dataset.jenis!==root.dataset.jenis||fresh.dataset.kabarTotal!==total||!rows.length||rows.length>size||rows.some(n=>seen.has(n.dataset.kabarId)))throw Error('Daftar atau sesi berubah. Muat daftar terbaru.');
    const csrf=root.querySelector('input[name="_csrf"]')?.value;
    if(!csrf||rows.some(n=>Array.from(n.querySelectorAll('input[name="_csrf"]')).some(x=>x.value!==csrf)))throw Error('Sesi berubah. Muat ulang halaman.');
    // Validasi seluruh kelompok sebelum satu pun kartu dipasang.
    const feeds=Array.from(fresh.querySelectorAll('[data-kb-list]>.kb-feed'));
    if(feeds.reduce((n,f)=>n+f.querySelectorAll('[data-kabar-id]').length,0)!==rows.length||new Set(feeds.map(f=>f.dataset.kabarDay)).size!==feeds.length)throw Error('Kelompok tanggal belum lengkap. Coba lagi.');
    const plans=feeds.map(feed=>{
     const group=Array.from(list.querySelectorAll('.kb-feed')).find(n=>n.dataset.kabarDay===feed.dataset.kabarDay);
     const title=Array.from(fresh.querySelectorAll('h2.kb-day')).find(n=>n.dataset.kabarDay===feed.dataset.kabarDay);
     if(!group&&!title)throw Error('Kelompok tanggal belum lengkap. Coba lagi.');
     return {feed,group,title};
    });
    for(const plan of plans){
     let group=plan.group;
     if(!group){
      list.append(document.importNode(plan.title,true));group=document.createElement('div');group.className='kb-feed';group.dataset.kabarDay=plan.feed.dataset.kabarDay;list.append(group);
     }
     for(const row of plan.feed.querySelectorAll('[data-kabar-id]')){seen.add(row.dataset.kabarId);group.append(document.importNode(row,true));}
    }
    href=fresh.querySelector('[data-kb-older]')?.getAttribute('href');
    if(next){if(href)next.setAttribute('href',href);else next.remove();}
    const range=root.querySelector('[data-kb-range]'),freshRange=fresh.querySelector('[data-kb-range]');
    if(range&&freshRange)range.textContent=range.textContent.split('–')[0]+'–'+freshRange.textContent.split('–').slice(1).join('–');
    status.textContent=rows.length+' kabar ditambahkan. Gulir untuk melanjutkan.';button.textContent='Muat lagi';
   }catch(error){if(!berubah()){failed=true;status.textContent=error.name==='AbortError'?'Pembacaan terlalu lama. Coba lagi.':error.message;button.textContent='Coba lagi';}}
   finally{clearTimeout(timeout);busy=false;siap();}
  }
  const observer=new IntersectionObserver(entries=>{if(entries.some(e=>e.isIntersecting)&&scrolled&&!failed)baca();},{rootMargin:'120px 0px'});
  function gulir(){
   if(berubah()){cleanup();return;}
   scrolled=true;const r=more.getBoundingClientRect();if(r.top<innerHeight+120&&r.bottom>0&&!failed)baca();
  }
  function coba(){failed=false;baca();}
  root.classList.add('kb-infinite');root.querySelector('[data-kb-size-unit]').textContent='kabar per muat';
  document.addEventListener('scroll',gulir,{passive:true,capture:true});button.addEventListener('click',coba);
  // PINDAH mengganti isi tanpa pagehide. Lepaskan seluruh sumber hidup
  // ketika root dicabut, sekalipun pengguna belum menggulir lagi.
  const lifetime=new MutationObserver(()=>{if(!root.isConnected)cleanup();});
  lifetime.observe(root.closest('.bingkai')||document.body,{childList:true,subtree:true});
  cleanup=()=>{active=false;controller?.abort();observer.disconnect();lifetime.disconnect();document.removeEventListener('scroll',gulir,true);button.removeEventListener('click',coba);};
  siap();observer.observe(more);
 }
 root.addEventListener('kabar:siap',pasang);
 if(window.PINDAH){PINDAH.pasang(window,'pagehide',()=>cleanup());PINDAH.pasang(window,'pageshow',pasang);}
 pasang();
})();
