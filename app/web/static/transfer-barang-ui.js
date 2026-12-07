(() => {
'use strict';
const root=document.querySelector('#transfer-pk');if(!root)return;
const $=s=>root.querySelector(s),panel=$('#tb-panel'),form=$('#tb-form'),search=$('#tb-cari-form');
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const qty=(n,u)=>Number(n||0).toLocaleString('id-ID',{maximumFractionDigits:2})+' '+u;
const loc=l=>[l?.pabrik_nama||'Pabrik belum ditetapkan',l?.gudang_nama].filter(Boolean).join(' → ');
let list=[],warehouses=[],selected=null,position=0,busy=false,key='',pending=null,queued=false,modeAktif='permintaan';
const data=()=>root._transferData||{};
const perintah=()=>modeAktif==='perintah';
function message(t,error=false){$('#tb-pesan').textContent=t;$('#tb-pesan').toggleAttribute('data-galat',error)}
async function api(path,body){
 if(body&&!path.startsWith('/pratinjau'))root.dispatchEvent(new Event('transfer-menulis'));
 const r=await fetch('/api/transfer-barang'+path,{method:body?'POST':'GET',cache:'no-store',headers:body?{'Content-Type':'application/json','x-csrf-token':root.dataset.csrf}:{},body:body?JSON.stringify(body):undefined});
 let d;try{d=await r.json()}catch{throw Error('Balasan belum dapat dibaca. Coba lagi dengan isian yang sama.')}
 if(!r.ok){const e=Error(typeof d.detail==='string'?d.detail:'Periksa sumber, jumlah, dan tujuan.');e.pasti=r.status>=400&&r.status<500;throw e}return d;
}
function options(values){return '<option value="">Pilih…</option>'+values.map(([id,name])=>`<option value="${id}">${esc(name)}</option>`).join('')}
function destinations(){return warehouses.filter(w=>w.company_id===selected.company_id&&w.id!==selected.asal_id&&(perintah()||w.id===data().gudang_kerja?.gudang_id))}
function factories(){
 const names=new Map(destinations().map(w=>[w.pabrik_id,w.pabrik_nama]));
 form.elements.pabrik.innerHTML=options([...names]);if(names.size===1)form.elements.pabrik.value=String([...names.keys()][0]);warehouseOptions();
}
function warehouseOptions(){
 const rows=destinations().filter(w=>String(w.pabrik_id)===form.elements.pabrik.value);
 form.elements.gudang.innerHTML=options(rows.map(w=>[w.id,w.gudang_nama]));if(rows.length===1)form.elements.gudang.value=String(rows[0].id);
 destinationLocation();
}
function destinationLocation(){
 const silo=perintah()&&selected?.jenis==='pk_giling';
 $('#tb-lokasi-label').hidden=silo;$('#tb-tujuan-lokasi-label').hidden=!silo;
 const input=form.elements.tujuan_lokasi;input.disabled=!silo;input.required=silo;
 if(silo){const rows=(data().tujuan_pk||[]).filter(t=>String(t.gudang_id)===form.elements.gudang.value&&t.company_id===selected.company_id);input.innerHTML=rows.map(t=>`<option value="${esc(t.nilai)}">${esc(t.nama)}</option>`).join('')}
 $('#tb-lokasi-tujuan').value=['pk_giling','pk_tumpukan'].includes(selected?.jenis)?'Tumpukan':'Area stok';
}
function units(){
 const pk=selected?.jenis==='pk_giling',bags=pk&&form.elements.cara_pk.value==='karung';
 $('#tb-pk-unit').hidden=!pk;$('#tb-pk-karung').hidden=!bags;$('#tb-kg-label').hidden=bags;
 form.elements.cara_pk.disabled=!pk;form.elements.karung_pk.disabled=!bags;form.elements.curah_pk.disabled=!bags;
 form.elements.karung_pk.setCustomValidity('');
 form.elements.jumlah.readOnly=bags||!!selected?.seluruh;
 form.elements.pabrik.disabled=!perintah();form.elements.gudang.disabled=!perintah();
 form.elements.tujuan_lokasi.disabled=!(perintah()&&pk);
 weight();
}
let previewTimer=null,previewRequest=null,previewRevision=0,preview=null,previewStamp='';
function quantityPayload(){
 if(selected.jenis==='pk_giling'&&form.elements.cara_pk.value==='karung')
  return {cara:'karung',jumlah_karung:Number(form.elements.karung_pk.value||0),berat_curah_kg:form.elements.curah_pk.value||'0'};
 return {jumlah:form.elements.jumlah.value};
}
function quantityStamp(){return JSON.stringify({jenis:selected?.jenis,sumber_id:selected?.id,...quantityPayload()})}
function weight(){
 if(!selected||pending)return;
 clearTimeout(previewTimer);previewRequest?.abort();const revision=++previewRevision;
 preview=null;previewStamp='';$('#tb-simpan').disabled=true;
 const payload={jenis:selected.jenis,sumber_id:selected.id,...quantityPayload()},stamp=JSON.stringify(payload);
 const empty=payload.cara==='karung'?!Number(payload.jumlah_karung)&&!Number(payload.berat_curah_kg):!payload.jumlah;
 if(empty){$('#tb-bobot').textContent='Isi jumlah untuk membaca bobot resmi dari sumber.';return}
 $('#tb-bobot').textContent='Memeriksa jumlah dan bobot sumber…';
 previewTimer=setTimeout(async()=>{
  previewRequest=new AbortController();
  try{
   const r=await fetch('/api/transfer-barang/pratinjau',{method:'POST',cache:'no-store',signal:previewRequest.signal,headers:{'Content-Type':'application/json','x-csrf-token':root.dataset.csrf},body:JSON.stringify(payload)});
   const d=await r.json();if(revision!==previewRevision||!root.isConnected)return;
   if(!r.ok)throw Error(typeof d.detail==='string'?d.detail:'Periksa jumlah dan sumber stok.');
   preview=d;previewStamp=stamp;
   if(payload.cara==='karung')form.elements.jumlah.value=d.jumlah;
   $('#tb-bobot').textContent=d.berat_kg!==null?(selected.jenis==='pk_giling'?'Total ':'Bobot mengikuti sumber: ')+qty(d.berat_kg,'kg')+'.':'Jumlah mengikuti lembar karung kosong.';
   $('#tb-simpan').disabled=!destinations().length;message('');
  }catch(e){if(revision===previewRevision&&e.name!=='AbortError'){$('#tb-bobot').textContent='Bobot belum terkonfirmasi. '+e.message;$('#tb-simpan').disabled=true;}}
 },200);
}

function choose(item){
 selected=item;pending=null;key=crypto.randomUUID().replaceAll('-','');
 $('#tb-pemilih').hidden=true;form.hidden=false;
 $('#tb-barang').textContent=item.label+' · '+item.kode;$('#tb-asal').textContent=loc(item.asal_lokasi);$('#tb-lokasi-asal').textContent=['pk_giling','pk_tumpukan'].includes(item.jenis)?'Tumpukan':'Area stok';$('#tb-pemilik').textContent=item.pemilik;$('#tb-bebas').textContent=qty(item.tersedia,item.satuan);
 $('#tb-jumlah-label').textContent=(item.satuan==='karung'?'Jumlah sak / karung':item.satuan==='kg'?'Berat curah':'Jumlah')+' ('+item.satuan+')';
 const input=form.elements.jumlah;input.inputMode=item.satuan==='kg'?'decimal':'numeric';input.min=item.satuan==='kg'?'0.01':'1';input.step=item.satuan==='kg'?'0.01':'1';input.max=item.tersedia;input.value=item.seluruh?item.tersedia:'';input.readOnly=item.seluruh;
 if(item.jenis==='pk_giling'){form.elements.cara_pk.value='karung';form.elements.karung_pk.value=String(item.unit_pk?.karung??0);form.elements.curah_pk.value=item.unit_pk?.curah_kg??'0'}
 factories();units();message('');
 if(!destinations().length){message('Belum ada tujuan aktif dalam perusahaan sumber yang sesuai gudang kerja. Periksa master atau pilih sumber lain.',true);$('#tb-simpan').disabled=true}
 (item.jenis==='pk_giling'?form.elements.karung_pk:input).focus();
}
async function catalog(append=false){
 if(!root.isConnected)return;
 if(busy){if(!append)queued=true;return}busy=true;message('Memuat stok bebas…');$('#tb-lanjut').disabled=true;
 if(!append){position=0;list=[];$('#tb-sumber').replaceChildren()}
 try{
  const q=new URLSearchParams({jenis:search.elements.jenis.value,cari:search.elements.cari.value,posisi:String(position)});if(search.elements.gudang.value)q.set('gudang_id',search.elements.gudang.value);
  const d=await api('/sumber?'+q);if(!root.isConnected)return;warehouses=d.gudang;position=d.posisi;list.push(...d.items.filter(i=>perintah()||i.asal_id!==data().gudang_kerja?.gudang_id));
  const chosen=search.elements.gudang.value;search.elements.gudang.innerHTML='<option value="">Semua pabrik dan gudang</option>'+warehouses.map(w=>`<option value="${w.id}">${esc(loc(w))}</option>`).join('');search.elements.gudang.value=chosen;
  $('#tb-sumber').innerHTML=list.map((i,n)=>`<article class="tp-form-row"><h3>${esc(i.label)}</h3><p>${esc(i.kode)}</p><p class="tp-meta">${esc(loc(i.asal_lokasi))}<br>${esc(i.pemilik)} · ${esc(qty(i.tersedia,i.satuan))} bebas</p><button class="btn btn--kecil" type="button" data-tb-sumber="${n}">Pilih sumber ini</button></article>`).join('')||'<p class="bantu">Belum ada stok bebas yang cocok. Periksa filter atau sumber berikutnya.</p>';
  $('#tb-lanjut').hidden=!d.lanjut;message(list.length+' sumber tersedia.');
 }catch(e){message(e.message,true)}finally{busy=false;$('#tb-lanjut').disabled=false;if(queued){queued=false;catalog()}}
}
function open(mode,context=null){
 if(busy)return;
 if(mode==='perintah'&&!data().boleh_perintah||mode!=='perintah'&&(!data().gudang_kerja||data().admin))return;
 if(mode!==modeAktif){selected=null;pending=null}modeAktif=mode;
 $('#tb-judul').textContent=perintah()?'Perintah Transfer':'Permintaan ke gudang kerja';
 $('#tb-alur').textContent=perintah()?'Barang dan pemilik mengikuti sumber terpilih. Isi jumlah serta tujuan, lalu terbitkan perintah. Stok tetap sampai operator asal mencatat pelaksanaan.':'Tujuan mengikuti gudang kerja. Admin menyetujui sebelum operator asal mencatat pelaksanaan.';
 $('#tb-simpan').textContent=pending?'Ulangi '+(perintah()?'perintah':'permintaan'):perintah()?'Terbitkan perintah':'Kirim permintaan';
 panel.showModal();
 if(selected){$('#tb-pemilih').hidden=true;form.hidden=false;return}
 form.hidden=true;$('#tb-pemilih').hidden=false;
 if(context){
  busy=true;message('Memuat sumber dari detail…');$('#tb-simpan').disabled=true;
  api('/pilihan?'+new URLSearchParams({jenis:context.jenis,sumber_id:context.id})).then(d=>{
   if(!root.isConnected)return;warehouses=d.gudang;choose(d.sumber);
   // Konteks detail membawa stok bebas yang dipilih. Admin cukup menentukan
   // tujuan; jumlah tetap terlihat dan dapat dikurangi sebelum terbit.
   if(perintah()&&d.sumber.jenis!=='pk_giling'){form.elements.jumlah.value=d.sumber.tersedia;weight()}
  }).catch(e=>{message(e.message+' Tutup untuk kembali ke detail atau pilih sumber lain.',true)}).finally(()=>{busy=false});
 }else catalog();
}

const top=$('#tb-buka');if(top)top.onclick=()=>open('perintah');
$('#tp-minta-konteks').onclick=()=>open('permintaan');
function visibility(d){if(top)top.hidden=!d.boleh_perintah}
let contextOpened=false;
function ready(d){
 visibility(d);if(contextOpened||!Object.keys(d).length)return;
 const q=new URLSearchParams(location.search),jenis=q.get('transfer_jenis'),id=q.get('transfer_sumber');
 if(!jenis||!id)return;contextOpened=true;open(d.boleh_perintah?'perintah':'permintaan',{jenis,id});
}
root.addEventListener('transfer-data',e=>ready(e.detail));ready(data());
$('#tb-lanjut').onclick=()=>catalog(true);search.onsubmit=e=>{e.preventDefault();catalog()};
form.elements.pabrik.onchange=warehouseOptions;form.elements.gudang.onchange=destinationLocation;form.elements.jumlah.oninput=weight;
form.elements.karung_pk.oninput=units;form.elements.curah_pk.oninput=units;
form.elements.cara_pk.onchange=async()=>{
 if(form.elements.cara_pk.value==='karung'&&form.elements.jumlah.value){
  const source=selected,amount=form.elements.jumlah.value;$('#tb-simpan').disabled=true;
  try{const d=await api('/pratinjau',{jenis:source.jenis,sumber_id:source.id,jumlah:amount});
   if(selected!==source||form.elements.cara_pk.value!=='karung')return;
   form.elements.karung_pk.value=String(d.unit_pk.karung);form.elements.curah_pk.value=d.unit_pk.curah_kg;
  }catch(e){message(e.message,true);return}
 }else if(preview)form.elements.jumlah.value=preview.jumlah;
 units();
};
$('#tb-ganti').onclick=()=>{if(!busy&&!pending){form.hidden=true;$('#tb-pemilih').hidden=false;catalog()}};
panel.addEventListener('click',e=>{const b=e.target.closest('[data-tb-sumber]');if(b&&!busy)choose(list[Number(b.dataset.tbSumber)]);if(e.target.closest('[data-tb-tutup]')&&!busy&&!pending)panel.close()});
panel.addEventListener('cancel',e=>{if(busy||pending)e.preventDefault()});
form.onsubmit=async e=>{
 e.preventDefault();if(busy||!selected)return;
 if(perintah()&&!data().boleh_perintah){message('Peran efektif berubah. Buka kembali formulir sesuai peran Anda.',true);return}
 if(!pending&&(!preview||previewStamp!==quantityStamp())){message('Tunggu bobot resmi dari sumber sebelum mengirim.',true);weight();return}
 const body=pending||{jenis:selected.jenis,sumber_id:selected.id,tujuan_id:Number(form.elements.gudang.value),...quantityPayload(),kunci:key,...(perintah()?{asal_id:selected.asal_id,tujuan:selected.jenis==='pk_giling'?form.elements.tujuan_lokasi.value:'gudang:'+form.elements.gudang.value}:{})};
 busy=true;form.querySelectorAll('input,select,button').forEach(x=>x.disabled=true);message('Menyimpan '+(perintah()?'perintah':'permintaan')+'…');
 try{await api(perintah()?'/perintah':'/permintaan',body);pending=null;selected=null;panel.close();root.dispatchEvent(new CustomEvent('transfer-perbarui',{detail:{pesan:perintah()?'Perintah siap dilaksanakan operator asal. Stok berubah saat pelaksanaan dicatat.':'Permintaan dikirim untuk persetujuan Admin.'}}))}
 catch(err){pending=err.pasti?null:body;message(err.message+(pending?' Isian dikunci. Ulangi pengiriman untuk memastikan dokumen yang sama.':' Isian tetap tersedia.'),true)}
 finally{busy=false;form.querySelectorAll('input,select,button').forEach(x=>x.disabled=!!pending);$('#tb-simpan').disabled=false;$('#tb-simpan').textContent=pending?'Ulangi '+(perintah()?'perintah':'permintaan'):perintah()?'Terbitkan perintah':'Kirim permintaan';if(!pending)units()}
};
})();
