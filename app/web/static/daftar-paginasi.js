/* GET daftar berizin. Pola kelompok server, konteks dan lifecycle yang sama
 * dengan Barang Masuk; tidak memuat seluruh arsip atau menyimpan transaksi. */
(function(){'use strict';
 const root=document.querySelector('[data-daftar-page]');
 if(!root||root.dataset.dlReady||!root.dataset.dlContext||!root.dataset.dlCap)return;
 const noun=root.dataset.dlLabel||'proses';
 const path=location.pathname,context=root.dataset.dlContext,cap=root.dataset.dlCap,version=document.documentElement.dataset.versi;
 const sesi=()=>document.getElementById('formulir-sesi')?.dataset.token||'',token=sesi();
 const filter=root.querySelector('[data-dl-filter]'),state=root.querySelector('[data-dl-state]'),retry=root.querySelector('[data-dl-retry]');
 if(!filter||!state||!retry||!root.querySelector('[data-dl-footer]'))return;
 root.dataset.dlReady='1';
 const phone=matchMedia('(max-width:650px)'),rows=()=>Array.from(root.querySelectorAll('[data-dl-row]'));
 let generation=0,controller,stopMore=()=>{},stopPosition=()=>{},lastURL=location.pathname+location.search;
 const serialized=form=>{const q=new URLSearchParams(new FormData(form));q.sort();return q.toString();};const fields=()=>serialized(filter);let baseline=fields();
 function address(value){const u=new URL(value,location.href);if(u.origin!==location.origin||u.pathname!==path)throw Error('Tujuan daftar berubah. Muat ulang halaman.');return u.pathname+u.search;}
 function footer(){return root.querySelector('[data-dl-footer]');}
 function alive(n,url){return root.isConnected&&document.querySelector('[data-daftar-page]')===root&&generation===n&&location.pathname+location.search===url&&sesi()===token;}
 function validate(doc){const next=doc.querySelector('[data-daftar-page]');if(!next||next.dataset.dlContext!==context||next.dataset.dlCap!==cap||doc.documentElement.dataset.versi!==version||doc.getElementById('formulir-sesi')?.dataset.token!==token||!next.querySelector('[data-dl-footer]')||!next.querySelector('[data-dl-filter]'))throw Error('Sesi, gudang atau versi berubah. Muat ulang halaman.');return next;}
 async function fetchPage(url,signal){const r=await fetch(address(url),{credentials:'same-origin',cache:'no-store',signal,headers:{'X-Pindah':'1'}});if(!r.ok||r.redirected)throw Error(r.status===401||r.status===403?'Akses atau sesi berubah. Muat ulang halaman.':'Daftar belum dapat dibaca. Coba lagi.');const doc=new DOMParser().parseFromString(await r.text(),'text/html');return {doc,next:validate(doc)};}
 function pager(ready){for(const x of footer().querySelectorAll('input,select,button'))x.disabled=!ready;for(const a of footer().querySelectorAll('a')){if(ready){a.removeAttribute('aria-disabled');a.removeAttribute('tabindex');}else{a.setAttribute('aria-disabled','true');a.tabIndex=-1;}}}
 function currentRowsHidden(hidden){for(const n of root.querySelectorAll('[data-dl-row],[data-dl-empty]'))n.hidden=hidden;}
 function restore(){stopPosition();const id=new URLSearchParams(location.search).get('posisi_qc');if(!/^[1-9]\d{0,9}$/.test(id||''))return;const row=root.querySelector('[data-dl-row="'+id+'"]');if(!row)return;let frame,active=true;const url=location.pathname+location.search;
  const move=()=>{cancelAnimationFrame(frame);frame=requestAnimationFrame(()=>{if(active&&root.isConnected&&location.pathname+location.search===url)row.scrollIntoView({block:'center'});});};
  const resize=window.ResizeObserver?new ResizeObserver(move):null;resize?.observe(root);resize?.observe(row);
  const events=['pointerdown','touchstart','wheel','keydown'],intent=()=>stopPosition();events.forEach(e=>document.addEventListener(e,intent,{capture:true,passive:true}));stopPosition=()=>{active=false;cancelAnimationFrame(frame);resize?.disconnect();events.forEach(e=>document.removeEventListener(e,intent,true));};move();
 }
 function patch(next,preserveCari){
  const old=Array.from(root.querySelectorAll('[data-dl-row],[data-dl-empty]')),fresh=Array.from(next.querySelectorAll('[data-dl-row],[data-dl-empty]'));
  if(!fresh.length)throw Error('Isi daftar belum lengkap. Coba lagi.');
  const marker=document.createComment('daftar');if(old.length)old[0].before(marker);else footer().before(marker);
  old.forEach(x=>x.remove());marker.replaceWith(...fresh.map(x=>document.importNode(x,true)));
  const f=footer(),nf=next.querySelector('[data-dl-footer]'),form=f.querySelector('[data-dl-size-form]'),newForm=nf.querySelector('[data-dl-size-form]');
  form.querySelector('select').value=newForm.querySelector('select').value;form.querySelectorAll('input[type=hidden]').forEach(x=>x.remove());for(const x of newForm.querySelectorAll('input[type=hidden]'))form.append(x.cloneNode(true));newForm.replaceWith(form);f.replaceChildren(...nf.childNodes);
  const freshFilter=next.querySelector('[data-dl-filter]');filter.querySelectorAll('input[type=hidden]').forEach(x=>x.remove());for(const x of freshFilter.querySelectorAll('input[type=hidden]'))filter.append(x.cloneNode(true));if(!preserveCari)filter.elements.cari.value=freshFilter.elements.cari.value;
  for(const key of ['dlSize','dlPage','dlTotal'])root.dataset[key]=next.dataset[key];baseline=serialized(freshFilter);const summary=root.querySelector('[data-dl-summary]'),freshSummary=next.querySelector('[data-dl-summary]');if(summary&&freshSummary)summary.replaceChildren(...Array.from(freshSummary.childNodes,n=>n.cloneNode(true)));
 }
 async function read(url,push=true){if(document.querySelector('dialog[open]'))return;stopMore();stopPosition();controller?.abort();const n=++generation,target=address(url),active=new AbortController(),focused=root.contains(document.activeElement)?document.activeElement:null;controller=active;lastURL=target;const draftAtStart=fields(),hadDraft=draftAtStart!==baseline,targetCari=(new URL(target,location.href).searchParams.get('cari')||'').trim().slice(0,120);
  if(push&&location.pathname+location.search!==target)history.pushState({pindah:1},'',target);
  currentRowsHidden(true);pager(false);footer().querySelector('[data-dl-range]').textContent='Jumlah '+noun+' belum tersedia';const navLabel=footer().querySelector('[data-dl-nav] span');if(navLabel)navLabel.textContent='Membaca halaman…';state.textContent='Memuat daftar '+(root.dataset.dlName||'QC')+'…';retry.hidden=true;root.setAttribute('aria-busy','true');const timer=setTimeout(()=>active.abort(),25000);
  try{const {doc,next}=await fetchPage(target,active.signal);if(!alive(n,target))return;
   if(window.PINDAH?.selaraskanChrome&&!PINDAH.selaraskanChrome(doc))throw Error('Konteks navigasi berubah. Muat ulang halaman.');
   patch(next,fields()!==draftAtStart||hadDraft&&filter.elements.cari.value.trim().slice(0,120)!==targetCari);pager(true);state.textContent=fields()===baseline?'Daftar selesai dibaca.':'Daftar selesai dibaca. Terapkan pencarian yang belum diterapkan untuk mengubah hasil.';if(focused&&document.activeElement===document.body){const target=focused.isConnected?focused:state;if(target===state)state.tabIndex=-1;target.focus({preventScroll:true});}setupMore();restore();if(window.PINDAH){PINDAH.lupakan();PINDAH.lupakanSentuhan();}
  }catch(e){if(alive(n,target)){state.textContent=e.name==='AbortError'?'Pembacaan terlalu lama. Coba lagi.':e.message;retry.hidden=false;}}
  finally{clearTimeout(timer);if(alive(n,target)){root.setAttribute('aria-busy','false');controller=null;}}
 }
 function setupMore(){stopMore();const f=footer(),form=f.querySelector('[data-dl-size-form]');form.querySelector('[data-dl-unit]').textContent=phone.matches?'per muat':'per halaman';if(typeof form.requestSubmit==='function')form.querySelector('[data-dl-apply]').hidden=true;
  if(!phone.matches||!window.IntersectionObserver)return;
  const more=f.querySelector('[data-dl-more]'),button=more.querySelector('button'),message=more.querySelector('[data-dl-more-state]'),url=location.pathname+location.search,total=Number(root.dataset.dlTotal),size=Number(root.dataset.dlSize);
  let page=Number(root.dataset.dlPage),href=f.querySelector('[data-dl-next]')?.getAttribute('href'),active=true,busy=false,failed=false,scrolled=false,fetcher;
  const first=(page-1)*size+1,seen=new Set(rows().map(x=>x.dataset.dlRow));
  function obsolete(){return !active||!root.isConnected||location.pathname+location.search!==url||sesi()!==token;}
  function ready(){button.hidden=!href;button.disabled=busy;if(!href)message.textContent='Semua hasil sudah ditampilkan.';}
  async function moreRows(){if(obsolete()||busy||!href||!phone.matches||fields()!==baseline||document.querySelector('dialog[open]'))return;
   busy=true;failed=false;button.disabled=true;message.textContent='Memuat '+noun+' berikutnya…';fetcher=new AbortController();const timer=setTimeout(()=>fetcher.abort(),25000);
   try{const {next}=await fetchPage(href,fetcher.signal);if(obsolete())return;
    if(Number(next.dataset.dlTotal)!==total||Number(next.dataset.dlSize)!==size||Number(next.dataset.dlPage)!==page+1)throw Error('Daftar berubah. Muat ulang untuk melanjutkan.');
    const fresh=Array.from(next.querySelectorAll('[data-dl-row]')),last=rows().at(-1),keys=fresh.map(x=>x.dataset.dlOrder),ids=fresh.map(x=>x.dataset.dlRow);
    if(!last||!ids.length||ids.length>size||new Set(ids).size!==ids.length||ids.some((id,i)=>!/^\d+$/.test(id)||seen.has(id)||!keys[i]||keys[i]>=last.dataset.dlOrder||i&&keys[i]>=keys[i-1])||seen.size+ids.length>total-first+1)throw Error('Urutan daftar berubah. Muat ulang untuk melanjutkan.');
    for(const row of fresh){seen.add(row.dataset.dlRow);last.parentElement.append(document.importNode(row,true));}
    page++;href=next.querySelector('[data-dl-next]')?.getAttribute('href');f.querySelector('[data-dl-range]').textContent=first+'–'+(first+seen.size-1)+' dari '+total+' '+noun;message.textContent=ids.length+' '+noun+' ditambahkan.';const count=root.querySelector('[data-dl-item-count]'),units=root.querySelector('[data-dl-child-count]');if(count)count.textContent=String(seen.size);if(units)units.textContent=String(rows().reduce((sum,row)=>sum+Number(row.dataset.dlUnits||0),0));button.textContent='Muat lagi';
   }catch(e){if(!obsolete()){failed=true;message.textContent=e.name==='AbortError'?'Pembacaan terlalu lama. Coba lagi.':e.message;button.textContent='Coba lagi';}}
   finally{clearTimeout(timer);busy=false;if(!obsolete())ready();}
  }
  function scroll(){if(obsolete()){stopMore();return;}scrolled=true;const r=more.getBoundingClientRect();if(r.top<innerHeight+120&&r.bottom>0&&!failed)moreRows();}
  function retryMore(){failed=false;moreRows();}
  const watch=new IntersectionObserver(es=>{if(scrolled&&!failed&&es.some(e=>e.isIntersecting))moreRows();},{rootMargin:'120px 0px'});document.addEventListener('scroll',scroll,{capture:true,passive:true});button.addEventListener('click',retryMore);root.classList.add('dl-infinite');more.hidden=false;ready();watch.observe(more);
  stopMore=()=>{active=false;fetcher?.abort();watch.disconnect();document.removeEventListener('scroll',scroll,true);button.removeEventListener('click',retryMore);root.classList.remove('dl-infinite');more.hidden=true;};
 }
 root.addEventListener('submit',e=>{const form=e.target.closest('[data-dl-filter],[data-dl-size-form]');if(!form)return;e.preventDefault();if(document.querySelector('dialog[open]'))return;if(form.matches('[data-dl-size-form]')&&fields()!==baseline){state.textContent='Terapkan pencarian terlebih dahulu.';return;}const u=new URL(form.action,location.href);u.search=new URLSearchParams(new FormData(form)).toString();read(u);});
 root.addEventListener('change',e=>{if(e.target.matches('[data-dl-size-form] select')&&typeof e.target.form.requestSubmit==='function')e.target.form.requestSubmit();});
 root.addEventListener('click',e=>{const a=e.target.closest('[data-dl-nav] a');if(!a||e.defaultPrevented||e.button!==0||e.ctrlKey||e.metaKey||e.altKey||e.shiftKey)return;e.preventDefault();e.stopPropagation();if(fields()!==baseline){state.textContent='Terapkan pencarian terlebih dahulu.';return;}if(a.getAttribute('aria-disabled')!=='true')read(a.href);});
 retry.addEventListener('click',()=>read(lastURL,false));
 function mode(){if(root.getAttribute('aria-busy')==='true')return;if(!phone.matches&&root.classList.contains('dl-infinite'))read(location.href,false);else setupMore();}
 phone.addEventListener('change',mode);
 function pop(){setTimeout(()=>{if(root.isConnected&&location.pathname===path&&location.pathname+location.search!==lastURL)read(location.href,false);},0);}
 window.addEventListener('popstate',pop);
 const observer=new MutationObserver(()=>{if(!root.isConnected){++generation;controller?.abort();stopMore();stopPosition();observer.disconnect();phone.removeEventListener('change',mode);window.removeEventListener('popstate',pop);}});observer.observe(document.body,{childList:true,subtree:true});
 setupMore();restore();
})();
