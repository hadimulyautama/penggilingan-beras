(()=>{'use strict';
for(const root of document.querySelectorAll('[data-stok-sumber-ringkas]')){
 if(root.dataset.ready)continue;root.dataset.ready='1';
 const panel=root.closest('details'),status=root.querySelector('[data-sumber-status]'),body=root.querySelector('[data-sumber-items]');
 let busy=false,loaded=false;
 const el=(tag,text)=>{const e=document.createElement(tag);if(text!=null)e.textContent=text;return e;};
 const number=x=>Number(x).toLocaleString('id-ID',{maximumFractionDigits:2});
 async function load(page=1){if(busy)return;busy=true;status.textContent='Membaca sumber yang masih tersedia…';
 try{
  const r=await fetch(root.dataset.stokSumberRingkas+'?page='+page,{credentials:'same-origin',cache:'no-store'});
  if(!r.ok)throw Error('Sumber belum dapat dibaca.');const d=await r.json();body.replaceChildren();
  for(const row of d.items){const a=el('article');a.className='daftar-standar__baris';a.append(el('strong',row.code),el('p',row.owner+(row.gudang?' · '+row.gudang:'')),el('p',number(row.quantity)+' '+row.unit+(row.unit==='karung'?' · '+number(row.weight)+' kg':'')));
   if(row.url){const link=el('a','Detail sumber');link.className='btn btn--kecil';link.href=row.url+'?kembali_stok='+encodeURIComponent(location.pathname+location.search);a.append(link);}body.append(a);}
  if(!d.items.length)body.append(el('p','Tidak ada sumber dengan sisa tersedia.'));
  if(d.pages>1){const nav=el('nav');nav.setAttribute('aria-label','Halaman sumber stok');for(const [label,p]of [['Sebelumnya',d.page-1],['Berikutnya',d.page+1]])if(p>=1&&p<=d.pages){const b=el('button',label);b.type='button';b.className='btn btn--kecil';b.onclick=async()=>{await load(p);panel.querySelector('summary').focus({preventScroll:true});};nav.append(b);}body.append(nav);}
  status.textContent=d.total+' sumber tersisa'+(d.pages?' · halaman '+d.page+' / '+d.pages:'');loaded=true;
 }catch(e){status.textContent=e.message+' Stok belum berubah.';body.replaceChildren();const b=el('button','Coba baca lagi');b.type='button';b.className='btn';b.onclick=()=>load(page);body.append(b);}
 finally{busy=false;}}
 panel.addEventListener('toggle',()=>{if(panel.open&&!loaded)load();});if(panel.open)load();
}
})();
