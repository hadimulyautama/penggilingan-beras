/* Pemilih hanya GET. Penyimpanan editor lama tidak pernah diubah di sini. */
(function(){'use strict';
 const root=document.querySelector('[data-muatan-pemilih]');if(!root||root.dataset.pickerReady)return;root.dataset.pickerReady='1';
 const token=document.getElementById('formulir-sesi')?.dataset.token||'',actor=root.dataset.actor,context=root.dataset.dlContext,cap=root.dataset.dlCap,address=location.pathname+location.search;
 const storage='lembar-muatan-v1:'+actor+':'+token,state=root.querySelector('[data-dl-state]'),retry=root.querySelector('[data-dl-retry]');
 const life=new AbortController();let sequence=0,request,abandoned=false;
 function retained(){try{const raw=sessionStorage.getItem(storage);if(!raw)return false;const s=JSON.parse(raw);if(!s||typeof s!=='object'||Array.isArray(s))return true;if(s.uncertain||s.lastRequest)return true;const entries=Object.entries(s.drafts||{});let changed=false;if(entries.length){const rows=s.data.kiriman.flatMap(k=>k.pelanggan.flatMap(p=>p.barang));changed=entries.some(([id,value])=>{const b=rows.find(x=>String(x.id)===id);return !b||value===''||Number(value)!==b.dimuat;});}return changed||Object.values(s.reasons||{}).some(x=>String(x).trim());}catch(_){return true;}}
 function guard(){const blocked=retained();root.querySelector('[data-muatan-draf]').hidden=!blocked;for(const a of root.querySelectorAll('[data-pilih-kiriman]')){if(blocked){a.setAttribute('aria-disabled','true');a.tabIndex=-1;}else{a.removeAttribute('aria-disabled');a.removeAttribute('tabindex');}}return blocked;}
 root.addEventListener('click',e=>{const a=e.target.closest('[data-pilih-kiriman]');if(!a)return;if(guard()){e.preventDefault();e.stopImmediatePropagation();root.querySelector('[data-muatan-draf]').scrollIntoView({block:'center'});return;}if(e.defaultPrevented||e.button||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;
  // Kembali menuju kelompok server yang memuat kartu terpilih, termasuk
  // tambahan gulir HP. Parameter editor dan draf tidak diubah.
  const rows=[...root.querySelectorAll('[data-dl-row]')],row=a.closest('[data-dl-row]'),index=rows.indexOf(row),u=new URL(location.href);
  const page=Number(root.dataset.dlPage)+Math.floor(index/Number(root.dataset.dlSize));u.searchParams.set('halaman',String(page));u.searchParams.set('posisi_qc',row.dataset.dlRow);history.replaceState(history.state,'',u.pathname+u.search);const frame=root.closest('.bingkai');if(frame)frame.dataset.pindahAlamat=u.pathname+u.search;
 },{capture:true,signal:life.signal});
 new MutationObserver((_,o)=>{if(!root.isConnected){request?.abort();life.abort();o.disconnect();}else guard();}).observe(document.body,{childList:true,subtree:true});
 guard();if(!root.hasAttribute('data-muatan-shell'))return;
 const valid=n=>!abandoned&&root.isConnected&&n===sequence&&location.pathname+location.search===address&&document.getElementById('formulir-sesi')?.dataset.token===token&&document.documentElement.dataset.versi===cap;
 const stop=()=>{abandoned=true;++sequence;request?.abort();};
 document.addEventListener('click',e=>{if(e.defaultPrevented||e.button||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;const a=e.target.closest('a[href]');if(a&&!a.target&&new URL(a.href,location.href).pathname+new URL(a.href,location.href).search!==address)stop();},{capture:true,signal:life.signal});
 window.addEventListener('popstate',stop,{signal:life.signal});
 async function read(){if(abandoned)return;request?.abort();const c=new AbortController();request=c;const n=++sequence,timer=setTimeout(()=>c.abort(),20000);retry.hidden=true;state.textContent='Memeriksa akses dan membaca daftar kiriman…';
  try{const response=await fetch(address,{credentials:'same-origin',cache:'no-store',signal:c.signal,headers:{'X-Pindah':'1','Accept':'text/html'}});if(!valid(n))return;if(!response.ok||response.redirected)throw Error([401,403].includes(response.status)?'Akses atau sesi berubah. Buka kembali halaman yang diizinkan.':'Daftar belum dapat dibaca. Coba lagi.');
   const doc=new DOMParser().parseFromString(await response.text(),'text/html'),fresh=doc.querySelector('[data-muatan-pemilih]:not([data-muatan-shell])');if(!valid(n))return;
   if(!fresh||fresh.dataset.actor!==actor||fresh.dataset.dlContext!==context||fresh.dataset.dlCap!==cap||doc.documentElement.dataset.versi!==cap||doc.getElementById('formulir-sesi')?.dataset.token!==token||doc.querySelector('.bingkai')?.dataset.pindahAlamat!==address||!fresh.querySelector('[data-dl-footer]')||!window.PINDAH?.selaraskanChrome(doc))throw Error('Konteks navigasi berubah. Buka kembali Muatan.');
   const focused=document.activeElement;root.querySelector('[data-muatan-rows]').replaceChildren(...[...fresh.querySelector('[data-muatan-rows]').childNodes].map(x=>document.importNode(x,true)));
   root.querySelector('[data-dl-footer]').replaceChildren(...[...fresh.querySelector('[data-dl-footer]').childNodes].map(x=>document.importNode(x,true)));
   for(const key of ['dlSize','dlPage','dlTotal'])root.dataset[key]=fresh.dataset[key];const form=root.querySelector('[data-dl-filter]'),nf=fresh.querySelector('[data-dl-filter]');for(const field of nf.querySelectorAll('input[type=hidden]'))if(!form.elements[field.name])form.append(field.cloneNode(true));for(const f of form.elements){f.disabled=false;if(f.name&&nf.elements[f.name])f.value=nf.elements[f.name].value;}
   root.removeAttribute('data-muatan-shell');state.textContent='Pilih kiriman yang akan dimuat.';retry.hidden=true;retry.removeEventListener('click',read);root.padiMulaiPemilih();guard();root.dataset.muatanLoaded='1';
   if(focused?.isConnected&&document.activeElement!==focused)focused.focus({preventScroll:true});
  }catch(e){if(valid(n)){state.textContent=e.name==='AbortError'?'Pembacaan terlalu lama. Coba lagi.':e.message;retry.hidden=false;}}
  finally{clearTimeout(timer);}
 }
 retry.addEventListener('click',read);read();
})();
