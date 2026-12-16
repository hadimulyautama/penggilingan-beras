/* Identitas dibuat hanya setelah klik; intent retry bertahan pada sesi yang sama. */
(function(){'use strict';
const root=document.querySelector('[data-siklus-mulai]');if(!root)return;
const button=root.querySelector('[data-siklus-submit]'),next=root.querySelector('[data-siklus-tujuan]'),status=root.querySelector('[data-siklus-pesan]'),error=root.querySelector('[data-siklus-galat]');
const csrf=document.getElementById('formulir-sesi')?.dataset.token||'';
const storage='siklus-mulai-v2:'+root.dataset.actor+':'+root.dataset.perintah+':'+csrf;
let busy=false;
function session(){if(!window.SESIFORM||!window.SESIFORM.periksa())throw Error('Sesi atau peran berubah. Buka kembali halaman dengan akun yang benar.');}
if(button)button.onclick=async function(){if(busy)return;busy=true;button.disabled=true;error.hidden=true;next.hidden=true;let timer;
try{session();let key=sessionStorage.getItem(storage);if(!key){key=crypto.randomUUID();sessionStorage.setItem(storage,key);if(sessionStorage.getItem(storage)!==key)throw Error('Intent belum dapat disimpan; belum ada permintaan dikirim.');}
const controller=new AbortController();timer=setTimeout(()=>controller.abort(),20000);
const response=await fetch('/api/actions/siklus-timbang/mulai',{method:'POST',credentials:'same-origin',cache:'no-store',signal:controller.signal,headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:JSON.stringify({kunci:key,perintah_id:Number(root.dataset.perintah)})});
let result;try{result=await response.json();}catch(_){throw Error('Balasan belum lengkap. Periksa atau coba ulang dengan intent yang sama.');}session();if(!response.ok)throw Error(typeof result.detail==='string'?result.detail:'Permintaan ditolak; periksa pengiriman terbaru.');
if(!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(result.siklus_id))throw Error('Identitas belum dapat dipastikan; periksa sebelum melanjutkan.');
const base=root.dataset.tera;next.href=result.tiket_id?base+'/timbangan/transaksi/'+encodeURIComponent(result.tiket_id):base+'/timbangan/timbang/PENGIRIMAN?siklus_pengiriman_id='+encodeURIComponent(result.siklus_id);
next.hidden=false;status.textContent='Identitas siklus tersimpan. Lanjutkan siklus yang sama di TeraFlow; jangan membuat tiket pengganti.';
}catch(e){error.textContent=(e.name==='AbortError'?'Status mulai belum dapat dipastikan. Coba lagi dengan intent yang sama; jangan membuat siklus pengganti.':e.message);error.hidden=false;}
finally{clearTimeout(timer);busy=false;button.disabled=false;}};
root.querySelectorAll('[data-siklus-bind]').forEach(bind=>{bind.onclick=async function(){if(busy)return;busy=true;bind.disabled=true;error.hidden=true;next.hidden=true;let timer;
try{session();const slot=storage+':bind:'+bind.dataset.cycle+':'+bind.dataset.ticket+':'+bind.dataset.version;let key=sessionStorage.getItem(slot);if(!key){key=crypto.randomUUID();sessionStorage.setItem(slot,key);if(sessionStorage.getItem(slot)!==key)throw Error('Intent belum tersimpan; belum ada permintaan dikirim.');}
const controller=new AbortController();timer=setTimeout(()=>controller.abort(),20000);
const response=await fetch('/api/actions/siklus-timbang/'+encodeURIComponent(bind.dataset.cycle)+'/tautkan-tiket',{method:'POST',credentials:'same-origin',cache:'no-store',signal:controller.signal,headers:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:JSON.stringify({kunci:key,versi_sumber:Number(bind.dataset.version),tiket_id:Number(bind.dataset.ticket)})});
let result;try{result=await response.json();}catch(_){throw Error('Balasan tautan belum lengkap. Coba ulang intent yang sama.');}session();if(!response.ok)throw Error(typeof result.detail==='string'?result.detail:'Tautan ditolak; baca data terbaru.');
if(result.siklus_id!==bind.dataset.cycle||String(result.tiket_id)!==bind.dataset.ticket)throw Error('Identitas tautan belum cocok. Jangan lanjutkan sebelum diperiksa.');
status.textContent='Tautan identitas terkonfirmasi. Status timbang dan verifikasi tetap mengikuti hasilnya.';next.href=root.dataset.tera+'/timbangan/transaksi/'+encodeURIComponent(result.tiket_id);next.hidden=false;
}catch(e){error.textContent=e.name==='AbortError'?'Status tautan belum dapat dipastikan. Coba ulang dengan intent yang sama.':e.message;error.hidden=false;}
finally{clearTimeout(timer);busy=false;bind.disabled=false;}};});
})();
