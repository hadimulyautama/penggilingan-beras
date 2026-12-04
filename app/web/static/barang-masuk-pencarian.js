/* Satu pemilik pembacaan: shell awal dan pencarian memakai renderer native.
 * GET lama boleh dibatalkan/diabaikan; tidak ada cache HTML transaksi atau POST. */
(function(){'use strict';
 function pasang(root){
  if(!root||root.dataset.siap)return;
  // HTML rilis lama boleh bertemu asset baru saat upgrade/rollback. Tanpa
  // penanda otoritatif, pertahankan GET form/link native; jangan membuat stamp.
  let schemas;try{schemas=JSON.parse(root.dataset.bmSchemas);}catch(_){return;}
  if(!root.dataset.bmContext||!root.dataset.bmCap||!schemas?.belum||!schemas?.diterima||!root.querySelector('[data-bm-pagination]'))return;
  root.dataset.siap='1';
  root.querySelector('[data-bm-bootstrap]')?.setAttribute('hidden','');
  const search=root.querySelector('[data-bm-search]'),input=search.querySelector('[name=cari]'),name=search.querySelector('[name=pemasok]');
  const result=root.querySelector('[data-bm-results]'),status=root.querySelector('[data-bm-read-status]'),error=root.querySelector('[data-bm-error]');
  const tokenSesi=()=>document.getElementById('formulir-sesi')?.dataset.token||'';
  const originalToken=tokenSesi(),context=root.dataset.bmContext,cap=root.dataset.bmCap,version=document.documentElement.getAttribute('data-versi')||'';
  const forms=Array.from(root.querySelectorAll('form:not([data-bm-size-form])'));
  let outer=null,stopMore=()=>{},stopPosition=()=>{};
  const phone=matchMedia('(max-width:650px)');
  function modeChanged(){if(!root.isConnected||root.hasAttribute('data-bm-shell')||root.dataset.bmPagerReady!=='1')return;if(!phone.matches&&root.classList.contains('bm-infinite'))baca(lastURL,false,false);else siapkanMore();}
  phone.addEventListener('change',modeChanged);
  let generation=0,controller=null,pending=null,lastURL=location.pathname+location.search,lastDraft='';
  const nilaiIsian=()=>forms.map(f=>new URLSearchParams(new FormData(f)).toString()).join('|');
  let baseline=nilaiIsian();
  const alamatDaftar=u=>{const v=new URL(u,location.href);if(v.origin!==location.origin||v.pathname!=='/barang-masuk')throw Error('Tujuan daftar tidak sesuai.');return v.pathname+v.search;};
  function masihBerlaku(n,url){return root.isConnected&&document.querySelector('[data-bm-page]')===root&&n===generation&&location.pathname+location.search===url&&tokenSesi()===originalToken;}
  function hentikanBaca(){phone.removeEventListener('change',modeChanged);stopPosition();stopMore();++generation;controller?.abort();controller=null;pending=null;observer.disconnect();document.removeEventListener('click',tinggalkanHalaman);if(outer?.bmReadHandler===navigasiDaftar){outer.removeEventListener('click',navigasiDaftar);delete outer.bmReadHandler;}}
  const observer=new MutationObserver(()=>{if(!root.isConnected)hentikanBaca();});observer.observe(document.body,{childList:true,subtree:true});
  function tandaiPilihan(){root.querySelector('#bm-belum-cari').hidden=input.value.trim()===root.dataset.cariTertampil&&name.value===root.dataset.pemasokTertampil;}
  function aturCetak(ready){
   for(const b of document.querySelectorAll('[data-lk-cetak], [data-bm-cetak]')){b.disabled=!ready;if(!ready)b.setAttribute('aria-describedby','bm-cetak-alasan');else if(b.getAttribute('aria-describedby')==='bm-cetak-alasan')b.removeAttribute('aria-describedby');}
   root.querySelector('#bm-cetak-alasan').hidden=ready;
  }
  function tampilkanTabel(state,url){
   const focus=ambilFokus();
   const q=new URL(url,location.href).searchParams,kind=q.get('status')==='diterima'?'diterima':'belum';
   const box=document.createElement('div');box.className='bm-state-scroll';box.tabIndex=0;box.setAttribute('role','region');box.setAttribute('aria-label','Daftar penerimaan · tabel dapat digulir');
   const t=document.createElement('table');t.className='bm-state-table';const head=t.createTHead().insertRow();
   for(const label of schemas[kind]){const th=document.createElement('th');th.scope='col';th.textContent=label;head.append(th);}
   const cell=t.createTBody().insertRow().insertCell();cell.colSpan=schemas[kind].length;cell.dataset.bmStateMessage='';
   cell.textContent=state==='loading'?'Memuat daftar penerimaan. Judul kolom dan pilihan tetap tersedia.':'Daftar penerimaan gagal dimuat. Coba lagi hanya membaca data; ini bukan daftar kosong.';
   box.append(t);result.replaceChildren(box);result.setAttribute('aria-busy',String(state==='loading'));
   if(focus?.region)pulihkanFokus(root,focus);
  }
  function sedangMengisi(){return nilaiIsian()!==baseline||!!root.querySelector('dialog[open]')||root.contains(document.activeElement)&&!document.activeElement.closest('[data-bm-size-form]')&&/^(INPUT|SELECT|TEXTAREA)$/.test(document.activeElement.tagName);}
  function ambilFokus(){const n=document.activeElement;if(!root.contains(n))return null;return {region:n.matches('.bm-state-scroll')||n===result,name:n.name,type:n.type,open:n.dataset?.bmBuka,retry:n.hasAttribute('data-bm-retry'),search:n.closest('[data-bm-search]')&&n.type==='submit',start:n.selectionStart,end:n.selectionEnd};}
  function pulihkanFokus(next,old){if(!old)return;let n;if(old.region){n=next.querySelector('[data-bm-results] .bm-state-scroll')||next.querySelector('[data-bm-results]');if(n&&!n.hasAttribute('tabindex'))n.tabIndex=-1;}else if(old.name)n=Array.from(next.querySelectorAll('input,select,textarea')).find(x=>x.name===old.name&&x.type===old.type);else if(old.open)n=Array.from(next.querySelectorAll('[data-bm-buka]')).find(x=>x.dataset.bmBuka===old.open);else if(old.retry)n=next.querySelector('.bm-jumlah');else if(old.search)n=next.querySelector('[data-bm-search] button[type=submit]');if(n){if(old.retry)n.tabIndex=-1;n.focus({preventScroll:true});if(old.start!=null&&n.setSelectionRange)try{n.setSelectionRange(old.start,old.end);}catch(_){}}}
  function pasangHasil(doc,n,url){
   if(!masihBerlaku(n,url))return;const next=doc.querySelector('[data-bm-page]');
   if(!context||!cap||!next||next.dataset.bmContext!==context||next.dataset.bmCap!==cap||doc.getElementById('formulir-sesi')?.dataset.token!==originalToken||version&&doc.documentElement.getAttribute('data-versi')!==version)throw Error('Sesi, gudang atau versi berubah. Muat ulang halaman sebelum membaca cakupan terbaru.');
   if(next.hasAttribute('data-bm-shell')||next.querySelector('[data-bm-error]:not([hidden])'))throw Error('Daftar belum berhasil dibaca. Coba lagi tanpa mencatat transaksi.');
   if(sedangMengisi()){pending={doc,n,url};status.textContent='Data siap. Isian pilihan tetap dipertahankan; terapkan atau tutup pilihan untuk melanjutkan.';return;}
   const focus=ambilFokus(),holder=document.querySelector('.isi'),scroll=holder?.scrollTop;
   const nextResult=next.querySelector('[data-bm-results]'),nextCount=next.querySelector('.bm-jumlah');
   if(!nextResult||!nextCount)throw Error('Daftar penerimaan belum lengkap. Coba baca lagi.');
   // Header, form, dialog dan tab adalah kerangka tetap. Yang berubah hanya
   // hasil baca dan metadata pilihan; jangan memasang controller daftar kedua.
   for(const form of forms){
    const freshForm=next.querySelector(form.matches('[data-bm-search]')?'[data-bm-search]':'.bm-form-filter');
    const schema=f=>Array.from(f.elements).filter(e=>e.name&&e.type!=='hidden').map(e=>e.name+':'+e.type).sort().join('|');
    if(!freshForm||(form.method||'get').toLowerCase()!=='get'||(freshForm.method||'get').toLowerCase()!=='get'||form.getAttribute('action')!==freshForm.getAttribute('action')||schema(form)!==schema(freshForm))throw Error('Struktur pilihan penerimaan berubah. Muat ulang halaman.');
    const links=Array.from(form.querySelectorAll('a[href]')),targets=Array.from(freshForm.querySelectorAll('a[href]'));
    if(links.length!==targets.length||links.some((link,i)=>{const a=new URL(link.getAttribute('href'),location.href),b=new URL(targets[i].getAttribute('href'),location.href);return a.origin!==location.origin||b.origin!==location.origin||a.pathname!=='/barang-masuk'||b.pathname!==a.pathname;}))throw Error('Tujuan pilihan penerimaan berubah. Muat ulang halaman.');
   }
   const tabPairs=[];
   for(const selector of ['nav[aria-label="Bagian Barang Masuk"]','[data-bm-nav].kontrol-tab']){
    const old=document.querySelector(selector),fresh=doc.querySelector(selector);if(!old||!fresh)continue;
    const links=Array.from(old.querySelectorAll('a')),targets=Array.from(fresh.querySelectorAll('a'));
    if(links.length!==targets.length)throw Error('Pilihan bagian penerimaan berubah. Muat ulang halaman.');
    tabPairs.push({links,targets});
   }
   if(window.PINDAH?.selaraskanChrome&&!PINDAH.selaraskanChrome(doc)){hentikanBaca();location.assign(url);return;}
   for(const form of forms){
    const freshForm=next.querySelector(form.matches('[data-bm-search]')?'[data-bm-search]':'.bm-form-filter');
    for(const field of Array.from(form.elements)){
     if(!field.name)continue;
     const fresh=Array.from(freshForm.elements).find(x=>x.name===field.name&&x.type===field.type);
     if(!fresh){if(field.type==='hidden')field.remove();continue;}
     if(field.tagName==='SELECT')field.replaceChildren(...Array.from(fresh.options,o=>o.cloneNode(true)));
     field.value=fresh.value;field.disabled=fresh.disabled;
     if(!field.disabled)field.removeAttribute('aria-describedby');
    }
    for(const field of freshForm.querySelectorAll('input[type="hidden"]')){
     if(!Array.from(form.elements).some(x=>x.name===field.name&&x.type==='hidden'))form.append(field.cloneNode(true));
    }
    const links=form.querySelectorAll('a[href]'),targets=freshForm.querySelectorAll('a[href]');
    links.forEach((link,i)=>link.setAttribute('href',targets[i].getAttribute('href')));
   }
   for(const {links,targets} of tabPairs){
    links.forEach((link,i)=>{link.href=targets[i].getAttribute('href');if(targets[i].hasAttribute('aria-current'))link.setAttribute('aria-current',targets[i].getAttribute('aria-current'));else link.removeAttribute('aria-current');const count=link.querySelector('.kontrol-tab__jumlah'),freshCount=targets[i].querySelector('.kontrol-tab__jumlah');if(count&&freshCount)count.textContent=freshCount.textContent;});
   }
   for(const selector of ['.kontrol-filter','.bm-tindakan-ponsel [data-bm-buka="bm-filter"]']){
    const old=root.querySelector(selector),fresh=next.querySelector(selector);if(!old||!fresh)continue;
    if(fresh.hasAttribute('aria-label'))old.setAttribute('aria-label',fresh.getAttribute('aria-label'));
    if(old.matches('.kontrol-filter'))old.textContent=fresh.textContent;
    else{const dot=old.querySelector('.bm-titik'),freshDot=fresh.querySelector('.bm-titik');if(dot&&!freshDot)dot.remove();else if(!dot&&freshDot)old.append(freshDot.cloneNode(true));}
   }
   const link=document.querySelector('#laci a[href="/barang-masuk"]'),freshLink=doc.querySelector('#laci a[href="/barang-masuk"]');
   if(link&&freshLink){link.querySelectorAll('.pintu__jml').forEach(x=>x.remove());for(const badge of freshLink.querySelectorAll('.pintu__jml'))link.append(badge.cloneNode(true));}
   result.replaceChildren(...Array.from(nextResult.childNodes,node=>node.cloneNode(true)));
   root.querySelector('.bm-jumlah').replaceChildren(...Array.from(nextCount.childNodes,node=>node.cloneNode(true)));
   aturHalaman(next);
   for(const key of ['cariTertampil','pemasokTertampil','bmStatus','bmSize','bmTotal','bmPageNumber'])root.dataset[key]=next.dataset[key]||'';
   root.removeAttribute('data-bm-shell');root.querySelector('[data-bm-bootstrap]')?.remove();root.querySelector('#bm-nama-alasan')?.remove();
   const catalog=root.querySelector('script[data-bm-detail-catalog]'),freshCatalog=next.querySelector('script[data-bm-detail-catalog]');catalog?.remove();if(freshCatalog)root.prepend(freshCatalog.cloneNode(true));
   pending=null;baseline=nilaiIsian();lastDraft=baseline;error.hidden=true;aturPager(true);aturCetak(true);tandaiPilihan();status.textContent='Daftar penerimaan selesai dibaca.';
   siapkanMore();
   pulihkanPosisi();
   if(window.PINDAH){PINDAH.lupakan();PINDAH.lupakanSentuhan();}pulihkanFokus(root,focus);if(holder&&scroll!=null)holder.scrollTop=scroll;
  }
  function tampilkanGagal(e,n,url){if(!masihBerlaku(n,url))return;aturPager(false);pending=null;error.hidden=false;status.textContent=e.name==='AbortError'?'Pembacaan terlalu lama. Coba lagi tanpa mengirim pencatatan.':e.message;tampilkanTabel('error',url);aturCetak(false);tandaiPilihan();}
  async function baca(url,json=false,push=true){
   stopPosition();stopMore();
   const target=json?location.pathname+location.search:alamatDaftar(url);
   controller?.abort();const n=++generation,active=new AbortController();controller=active;pending=null;lastURL=target;
   if(push&&location.pathname+location.search!==target)history.pushState({pindah:1},'',target);
   const q=new URL(target,location.href).searchParams;
   root.querySelectorAll('input[name=status]').forEach(x=>x.value=q.get('status')==='diterima'?'diterima':'belum');
   const targetStatus=q.get('status')==='diterima'?'diterima':'belum';root.dataset.bmStatus=targetStatus;
   for(const a of document.querySelectorAll('nav[aria-label="Bagian Barang Masuk"] a,[data-bm-page] [data-bm-nav] a')){const u=new URL(a.href,location.href);if(u.pathname!=='/barang-masuk')continue;const current=(u.searchParams.get('status')||'belum')===targetStatus;if(current)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current');}
   root.querySelectorAll('.kontrol-tab__jumlah').forEach(x=>x.textContent='…');
   for(const badge of document.querySelectorAll('#laci a[href="/barang-masuk"] .pintu__jml')){badge.textContent='…';badge.setAttribute('aria-label','Jumlah penerimaan belum dibaca');}
   const count=root.querySelector('.bm-jumlah');count.replaceChildren();const unknown=document.createElement('strong');unknown.textContent='Jumlah hasil belum tersedia';count.append(unknown);if(q.get('cari'))count.append(document.createTextNode(' untuk “'+q.get('cari')+'”'));
   aturPager(false);const range=root.querySelector('[data-bm-range]');if(range)range.textContent='Jumlah hasil belum tersedia';
   baseline=nilaiIsian();lastDraft=baseline;error.hidden=true;tampilkanTabel('loading',target);aturCetak(false);status.textContent='Memuat daftar penerimaan…';
   const timer=setTimeout(()=>active.abort(),25000);
   try{
    const r=await fetch(url,{credentials:'same-origin',cache:'no-store',signal:active.signal,headers:json?{'Accept':'application/json'}:{'X-Barang-Masuk-Cari':'1'}});
    if(!masihBerlaku(n,target))return;
    if(r.redirected||!r.ok)throw Error(r.status===401||r.status===403?'Sesi atau akses berubah. Muat ulang halaman untuk memeriksa akses.':'Daftar penerimaan belum dapat dibaca. Coba lagi tanpa mengirim pencatatan.');
    let html;if(json){const payload=await r.json();if(payload.stamp!==root.dataset.bmStamp)throw Error('Konteks daftar berubah. Muat ulang halaman untuk membaca cakupan yang benar.');html=payload.html;}else html=await r.text();
    if(masihBerlaku(n,target))pasangHasil(new DOMParser().parseFromString(html,'text/html'),n,target);
   }catch(e){tampilkanGagal(e,n,target);}
   finally{clearTimeout(timer);if(masihBerlaku(n,target)){controller=null;result.setAttribute('aria-busy','false');}}
  }
  function lanjutkanHasil(){if(!pending||sedangMengisi())return;const p=pending;pending=null;try{pasangHasil(p.doc,p.n,p.url);}catch(e){tampilkanGagal(e,p.n,p.url);}}
  function aturPager(ready){
   root.dataset.bmPagerReady=ready?'1':'0';
   const footer=root.querySelector('[data-bm-pagination]');if(!footer)return;
   footer.querySelectorAll('input,select,button').forEach(x=>x.disabled=!ready);
   footer.querySelectorAll('a[href]').forEach(x=>{if(ready){x.removeAttribute('aria-disabled');x.removeAttribute('tabindex');}else{x.setAttribute('aria-disabled','true');x.tabIndex=-1;}});
  }
  function pulihkanPosisi(){
   stopPosition();const url=location.pathname+location.search,posisi=new URLSearchParams(location.search).get('posisi_tiket');
   if(!/^[1-9]\d{0,9}$/.test(posisi||''))return;
   const row=root.querySelector('[data-bm-ticket="'+posisi+'"]');if(!row)return;
   let active=true,frame;
   const restore=()=>{cancelAnimationFrame(frame);frame=requestAnimationFrame(()=>{if(active&&root.isConnected&&location.pathname+location.search===url)row.scrollIntoView({block:'center'});});};
   // Gaya impor dapat selesai sesudah pemasangan DOM di Safari. Ikuti
   // perubahan layout, bukan perkiraan jumlah frame. Niat gulir/ketikan
   // pengguna berikutnya langsung melepas pemulihan posisi ini.
   const resize=window.ResizeObserver?new ResizeObserver(restore):null;
   resize?.observe(result);resize?.observe(row);
   const events=['pointerdown','touchstart','wheel','keydown'],intent=()=>stopPosition();
   events.forEach(e=>document.addEventListener(e,intent,{capture:true,passive:true}));
   stopPosition=()=>{active=false;cancelAnimationFrame(frame);resize?.disconnect();events.forEach(e=>document.removeEventListener(e,intent,true));};
   restore();
  }
  function aturHalaman(next){
   const old=root.querySelector('[data-bm-pagination]'),fresh=next.querySelector('[data-bm-pagination]');if(!old||!fresh)throw Error('Kontrol halaman belum lengkap.');
   const form=old.querySelector('[data-bm-size-form]'),newForm=fresh.querySelector('[data-bm-size-form]');
   if(form&&newForm){
    form.querySelector('select').value=newForm.querySelector('select').value;
    form.querySelectorAll('input[type=hidden]').forEach(x=>x.remove());
    for(const x of newForm.querySelectorAll('input[type=hidden]'))form.append(x.cloneNode(true));
    newForm.replaceWith(form);
   }
   old.hidden=fresh.hidden;old.replaceChildren(...Array.from(fresh.childNodes));
  }
  root.addEventListener('submit',e=>{
   const form=e.target.closest('[data-bm-size-form]');if(!form)return;e.preventDefault();
   if(root.dataset.bmPagerReady!=='1'||nilaiIsian()!==baseline||root.querySelector('dialog[open]')){form.querySelector('select').value=root.dataset.bmSize;status.textContent='Terapkan atau tutup pilihan pencarian dan filter terlebih dahulu.';return;}
   const u=new URL(form.action,location.href);u.search=new URLSearchParams(new FormData(form)).toString();baca(u.pathname+u.search);
  });
  root.addEventListener('change',e=>{if(e.target.matches('[data-bm-size-form] select')&&typeof e.target.form.requestSubmit==='function')e.target.form.requestSubmit();});
  function siapkanMore(){
   stopMore();const footer=root.querySelector('[data-bm-pagination]'),form=footer?.querySelector('[data-bm-size-form]');
   if(form){form.querySelector('[data-bm-size-unit]').textContent=matchMedia('(max-width:650px)').matches?'per muat':'per halaman';if(typeof form.requestSubmit==='function')form.querySelector('[data-bm-size-submit]').hidden=true;}
   if(!['belum','diterima'].includes(root.dataset.bmStatus)||root.hasAttribute('data-bm-shell')||!window.IntersectionObserver||!matchMedia('(max-width:650px)').matches)return;
   const more=footer?.querySelector('[data-bm-more]'),button=more?.querySelector('[data-bm-more-button]'),message=more?.querySelector('[data-bm-more-status]');
   if(!more||!button||!message)return;
   const kind=root.dataset.bmStatus,url=location.pathname+location.search,total=Number(root.dataset.bmTotal),size=Number(root.dataset.bmSize);
   let pageNumber=Number(root.dataset.bmPageNumber),href=footer.querySelector('[data-bm-next]')?.getAttribute('href'),active=true,busy=false,failed=false,scrolled=false,fetcher;
   const first=(pageNumber-1)*size+1,seen=new Set(Array.from(result.querySelectorAll('[data-bm-ticket]'),x=>Number(x.dataset.bmTicket)));
   function obsolete(){return !active||!root.isConnected||location.pathname+location.search!==url||tokenSesi()!==originalToken;}
   function ready(){if(obsolete())return;button.hidden=!href;button.disabled=busy;if(!href)message.textContent='Semua hasil halaman ini dan berikutnya sudah ditampilkan.';}
   async function moreRows(){
    if(busy||!href||obsolete()||sedangMengisi()||!matchMedia('(max-width:650px)').matches)return;
    busy=true;failed=false;button.disabled=true;message.textContent='Memuat tiket berikutnya…';fetcher=new AbortController();const timer=setTimeout(()=>fetcher.abort(),25000);
    try{
     const response=await fetch(alamatDaftar(href),{credentials:'same-origin',cache:'no-store',signal:fetcher.signal,headers:{'X-Barang-Masuk-Cari':'1'}});
     if(obsolete())return;if(!response.ok||response.redirected)throw Error('Tiket berikutnya belum dapat dibaca.');
     const doc=new DOMParser().parseFromString(await response.text(),'text/html'),fresh=doc.querySelector('[data-bm-page]');
     if(obsolete())return;
     if(!fresh||fresh.dataset.bmContext!==context||fresh.dataset.bmCap!==cap||doc.documentElement.dataset.versi!==version||doc.getElementById('formulir-sesi')?.dataset.token!==originalToken||fresh.dataset.bmStatus!==kind||Number(fresh.dataset.bmTotal)!==total||Number(fresh.dataset.bmSize)!==size||Number(fresh.dataset.bmPageNumber)!==pageNumber+1||fresh.hasAttribute('data-bm-shell')||fresh.querySelector('[data-bm-error]:not([hidden])'))throw Error('Daftar atau sesi berubah. Muat ulang daftar untuk melanjutkan.');
     const selector=kind==='diterima'?'.masuk-baris[data-bm-ticket]':'[data-bm-ticket]',list=result.querySelector(kind==='diterima'?'.masuk-daftar':'[data-blok] > .antrian-tabel-scroll > .grup'),rows=Array.from(fresh.querySelectorAll('[data-bm-results] '+selector)),ids=rows.map(x=>Number(x.dataset.bmTicket));
     const oldRows=Array.from(result.querySelectorAll('[data-bm-ticket]'));
     const key=row=>kind==='diterima'?String(Number(row.dataset.bmTicket)).padStart(20,'0'):row.dataset.bmOrder;
     const keys=rows.map(key),last=key(oldRows[oldRows.length-1]);
     if(!list||!last||!ids.length||ids.length>size||new Set(ids).size!==ids.length||ids.some((id,i)=>!Number.isSafeInteger(id)||id<=0||seen.has(id)||!keys[i]||keys[i]>=last||i&&keys[i]>=keys[i-1])||seen.size+ids.length>total-first+1)throw Error('Urutan daftar berubah. Muat ulang daftar untuk melanjutkan.');
     // Seluruh validasi selesai sebelum satu baris pun dipasang.
     for(const row of rows){seen.add(Number(row.dataset.bmTicket));list.append(document.importNode(row,true));}
     const count=result.querySelector('[data-blok] > .lbl [data-jumlah]');if(count)count.textContent=String(seen.size);
     pageNumber++;href=fresh.querySelector('[data-bm-next]')?.getAttribute('href');
     footer.querySelector('[data-bm-range]').textContent=first+'–'+(first+seen.size-1)+' dari '+total+' tiket';
     const next=footer.querySelector('[data-bm-next]');if(next){if(href)next.href=href;else next.remove();}
     // Pertahankan prototype native, batasi target pada 100 tautan aktif.
     const oldCatalog=root.querySelector('script[data-bm-detail-catalog]'),newCatalog=fresh.querySelector('script[data-bm-detail-catalog]');
     if(oldCatalog&&newCatalog){try{const a=JSON.parse(oldCatalog.textContent),b=JSON.parse(newCatalog.textContent);if(a.konteks===b.konteks&&a.cap===b.cap&&a.html===b.html){const targets=new Map([...b.targets,...a.targets].map(t=>[t.alamat,t]));a.targets=Array.from(targets.values()).slice(0,100);oldCatalog.textContent=JSON.stringify(a);}}catch(_){}}
     message.textContent=rows.length+' tiket ditambahkan.';button.textContent='Muat lagi';
    }catch(e){if(!obsolete()){failed=true;message.textContent=e.name==='AbortError'?'Pembacaan terlalu lama. Coba lagi.':e.message;button.textContent='Coba lagi';}}
    finally{clearTimeout(timer);busy=false;ready();}
   }
   function scroll(){if(obsolete()){stopMore();return;}scrolled=true;const rect=more.getBoundingClientRect();if(rect.top<innerHeight+120&&rect.bottom>0&&!failed)moreRows();}
   function retry(){failed=false;moreRows();}
   const watch=new IntersectionObserver(entries=>{if(scrolled&&!failed&&entries.some(x=>x.isIntersecting))moreRows();},{rootMargin:'120px 0px'});
   document.addEventListener('scroll',scroll,{passive:true,capture:true});button.addEventListener('click',retry);
   root.classList.add('bm-infinite');more.hidden=false;ready();watch.observe(more);
   stopMore=()=>{active=false;fetcher?.abort();watch.disconnect();document.removeEventListener('scroll',scroll,true);button.removeEventListener('click',retry);root.classList.remove('bm-infinite');};
  }

  search.addEventListener('input',tandaiPilihan);search.addEventListener('change',tandaiPilihan);search.addEventListener('pf:read-state-restored',tandaiPilihan);
  for(const f of forms)f.addEventListener('submit',e=>{e.preventDefault();if(f.matches('.bm-form-filter')){let field=f.querySelector('[name=cari]');if(!field){field=document.createElement('input');field.type='hidden';field.name='cari';f.append(field);}field.value=input.value;f.closest('dialog')?.close();}const u=new URL(f.action,location.href);u.search=new URLSearchParams(new FormData(f)).toString();baca(u.pathname+u.search);});
  function navigasiDaftar(e){const a=e.target.closest('a[href]');if(!a||e.defaultPrevented||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey||e.button!==0||a.target||a.hasAttribute('download'))return;const u=new URL(a.href);if(u.origin!==location.origin||u.pathname!=='/barang-masuk')return;if(a.closest('[data-bm-pagination]')&&root.dataset.bmPagerReady!=='1'){e.preventDefault();e.stopPropagation();return;}e.preventDefault();e.stopPropagation();baca(u.pathname+u.search);}
  root.addEventListener('click',e=>{if(e.target.closest('[data-bm-nav]'))navigasiDaftar(e);});
  outer=document.querySelector('nav[aria-label="Bagian Barang Masuk"]');if(outer){if(outer.bmReadHandler)outer.removeEventListener('click',outer.bmReadHandler);outer.bmReadHandler=navigasiDaftar;outer.addEventListener('click',navigasiDaftar);}
  function tinggalkanHalaman(e){if(e.defaultPrevented||!root.isConnected||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey||e.button!==0)return;const a=e.target.closest('a[href]');if(a&&!a.target&&!a.hash&&!a.hasAttribute('download'))hentikanBaca();}
  document.addEventListener('click',tinggalkanHalaman);
  // Catat pilihan sebelum callback close native, tetapi pulihkan hanya
  // sesudah callback target itu selesai. Semua pembersihan native tetap jalan.
  const filter=root.querySelector('#bm-filter');let pemicuFilter=null,niatFokus=null;
  root.addEventListener('click',e=>{const b=e.target.closest('[data-bm-buka="bm-filter"]');if(b&&root.contains(b)&&!b.closest('dialog'))pemicuFilter=b;},true);
  root.addEventListener('close',e=>{
   if(e.target!==filter)return;niatFokus=null;const isian=document.activeElement;
   if(filter.open||!pemicuFilter||!root.contains(isian)||filter.contains(isian)||!/^(INPUT|SELECT|TEXTAREA)$/.test(isian.tagName))return;
   niatFokus={isian,n:generation,url:location.pathname+location.search,pemicu:pemicuFilter,mulai:isian.selectionStart,akhir:isian.selectionEnd};
  },true);
  function pulihkanPilihanSetelahTutup(){
   const niat=niatFokus;niatFokus=null;if(!niat)return;
   const {isian,n,url,pemicu,mulai,akhir}=niat;
   if(!masihBerlaku(n,url)||!isian.isConnected||isian.matches(':disabled')||document.activeElement!==pemicu||root.querySelector('dialog[open]'))return;
   isian.focus({preventScroll:true});if(mulai!=null&&isian.setSelectionRange)try{isian.setSelectionRange(mulai,akhir);}catch(_){}
  }
  root.addEventListener('close',lanjutkanHasil,true);// Tunggu default perpindahan fokus keyboard selesai sebelum mengganti DOM.
  root.addEventListener('focusout',()=>requestAnimationFrame(lanjutkanHasil));
  root.querySelector('[data-bm-retry]').addEventListener('click',()=>{if(nilaiIsian()!==lastDraft&&lastDraft){status.textContent='Isian pilihan berubah. Tekan Cari atau Terapkan filter agar pilihan terbaru digunakan.';return;}baca(lastURL);});
  if(window.PADIFLOW_MASUK){PADIFLOW_MASUK(root.querySelector('.bm-kepala'));filter?.addEventListener('close',pulihkanPilihanSetelahTutup);}tandaiPilihan();
  if(root.hasAttribute('data-bm-shell'))baca(root.dataset.bmUrl,true,false);else{const ready=!root.querySelector('[data-bm-error]:not([hidden])');aturPager(ready);aturCetak(ready);siapkanMore();pulihkanPosisi();}
 }
 pasang(document.querySelector('[data-bm-page]'));
})();
