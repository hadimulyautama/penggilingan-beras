/* Satu GET native memeriksa lot/lokasi; PDF dan aksi tidak ditebak dari asal. */
(function(){
 'use strict';
 function mulai(){
  const root=document.querySelector('[data-pengeringan-report-shell]');if(!root||root.dataset.drReady)return;root.dataset.drReady='1';
  const address=location.pathname+location.search,context=root.dataset.drContext,cap=document.documentElement.dataset.versi,token=document.getElementById('formulir-sesi')?.dataset.token||'',status=root.querySelector('#dr-baca-status'),retry=root.querySelector('[data-dr-retry]');
  let sequence=0,request=null,done=false;
  function valid(n){return !done&&root.isConnected&&n===sequence&&location.pathname+location.search===address&&document.documentElement.dataset.versi===cap&&document.querySelector('.bingkai')?.dataset.pindahKonteks===context&&(document.getElementById('formulir-sesi')?.dataset.token||'')===token;}
  function stop(){sequence++;request?.abort();observer.disconnect();}
  const observer=new MutationObserver(()=>{if(!root.isConnected)stop();});observer.observe(document.body,{childList:true,subtree:true});
  function install(doc){
   const next=doc.querySelector('[data-pengeringan-report-native]'),frame=doc.querySelector('.bingkai'),pdf=address+'.pdf',viewer=next?.querySelector('iframe'),download=next?.querySelector('a[href="'+pdf+'?unduh=1"]'),heading=next?.querySelector('h2');
   const controls=root.closest('.laporan-riwayat')?.querySelector('[data-laporan-kontrol]'),freshControls=next?.closest('.laporan-riwayat')?.querySelector('[data-laporan-kontrol]');
   if(!next||next.querySelector('form')||!heading||!viewer||!download||!next.querySelector('#status-bagikan')||!next.querySelector('#bagikan-pdf')||!controls||controls.dataset.bolehAlamat!==freshControls?.dataset.bolehAlamat||window.PadiLaporanPengeringan?.versi!==1||next.dataset.pdf!==pdf||viewer.getAttribute('src')!==pdf||!next.dataset.kode||doc.documentElement.dataset.versi!==cap||frame?.dataset.pindahKonteks!==context||frame.dataset.pindahAlamat!==address||doc.getElementById('formulir-sesi')?.dataset.token!==token||doc.querySelector('script[src="/static/laporan-pengeringan-kontrol.js?v='+cap+'"]')===null)throw Error('Konteks atau struktur laporan berubah. Muat ulang untuk memeriksa akses.');
   const focus=document.activeElement;
   if(window.PINDAH&&!PINDAH.selaraskanChrome(doc))throw Error('Konteks navigasi berubah. Muat ulang halaman.');
   root.querySelector('h2').textContent=heading.textContent;
   const link=root.querySelector('[data-dr-unduh]');link.setAttribute('href',download.getAttribute('href'));link.removeAttribute('aria-disabled');link.removeAttribute('aria-describedby');
   root.querySelector('#bagikan-pdf').removeAttribute('aria-describedby');
   const print=controls.querySelector('[data-lk-cetak]');if(print){print.disabled=false;print.removeAttribute('aria-describedby');}
   const target=root.querySelector('iframe');target.title=viewer.title;target.setAttribute('src',pdf);
   root.dataset.kode=next.dataset.kode;root.dataset.pdf=pdf;root.setAttribute('data-pengeringan-report-native','');root.dataset.drLoaded='1';root.querySelector('[data-dr-state]').remove();done=true;observer.disconnect();
   root.querySelector('#status-bagikan').textContent=next.querySelector('#status-bagikan').textContent;
   window.PadiLaporanPengeringan.mulai();
   if(focus?.isConnected&&document.activeElement!==focus)focus.focus({preventScroll:true});
  }
  async function read(){
   request?.abort();request=new AbortController();const active=request,n=++sequence;status.textContent='Memeriksa akses dan membaca laporan pengeringan…';retry.hidden=true;const timer=setTimeout(()=>active.abort(),20000);
   try{
    const response=await fetch(address,{credentials:'same-origin',cache:'no-store',signal:active.signal,headers:{'X-Pindah':'1','Accept':'text/html'}});if(!valid(n))return;
    if(response.redirected||!response.ok)throw Error([401,403].includes(response.status)?'Sesi atau hak baca laporan berubah. Muat ulang untuk memeriksa akses.':response.status===404?'Laporan selesai belum tersedia. Kembali ke riwayat untuk memilih lot.':'Laporan belum dapat dibaca. Coba lagi hanya mengulang pembacaan.');
    const body=await response.text();if(valid(n))install(new DOMParser().parseFromString(body,'text/html'));
   }catch(e){if(valid(n)){status.textContent=e.name==='AbortError'?'Pembacaan laporan terlalu lama. Coba lagi hanya membaca.':e.message;retry.hidden=false;}}
   finally{clearTimeout(timer);if(request===active)request=null;}
  }
  retry.addEventListener('click',read);
  if(window.PINDAH)PINDAH.pasang(document,'click',e=>{const a=e.target.closest?.('a[href]');if(a&&!e.button&&!a.target&&!e.defaultPrevented&&!e.metaKey&&!e.ctrlKey&&!e.shiftKey&&!e.altKey&&new URL(a.href,location.href).pathname+new URL(a.href,location.href).search!==address)stop();});
  read();
 }
 if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',mulai,{once:true});else mulai();
})();
