/* Kerangka baca pelanggan: hanya label tujuan; data dan izin tetap dari server. */
(() => {
  'use strict';
  const utama = [
    ['ringkasan','Beranda','ringkasan'],['barang-masuk','Barang masuk','masuk'],
    ['barang-saya','Barang saya','stok'],['jasa-saya','Proses berjalan','pekerjaan'],
    ['riwayat-proses','Riwayat proses','riwayat'],['barang-keluar','Pengambilan barang','pengambilan'],
    ['laporan','Dokumen','laporan']
  ];
  function tujuan(url) {
    const u = new URL(url, location.href), path = u.pathname.replace(/\/$/,'');
    if (u.origin !== location.origin) return null;
    const alias={'/pelanggan/pekerjaan':['jasa-saya','Proses berjalan','pekerjaan'],
      '/pelanggan/serah-terima':['laporan','Dokumen','laporan']}[path];
    if(alias)return {template:'/pelanggan/'+alias[0],label:alias[1],key:alias[2]};
    if(path==='/pelanggan/audit')return {template:'detail-audit',label:'Riwayat perubahan',key:'laporan'};
    const menu = utama.find(([p]) => path === '/pelanggan/'+p || (p==='ringkasan' && path==='/pelanggan'));
    if (menu) return { template:'/pelanggan/'+menu[0], label:menu[1], key:menu[2] };
    if (path==='/pelanggan/kabar') return {template:'/pelanggan/kabar',label:'Kabar',key:'ringkasan'};
    const process=/^\/pelanggan\/proses-aktif\/(pengeringan|pendinginan|giling|sosoh)\/[\w-]+$/.exec(path);
    if(process)return {template:'proses-'+process[1],label:{pengeringan:'Pengeringan gabah',pendinginan:'Pendinginan gabah',giling:'Penggilingan gabah',sosoh:'Penyosohan'}[process[1]],key:'pekerjaan'};
    const detail = [
      [/^\/pelanggan\/barang-(?:masuk|keluar)\/\d+\/serah-terima$/, 'dokumen','laporan'],
      [/^\/pelanggan\/barang-masuk\/\d+$/, 'penerimaan','masuk'],
      [/^\/pelanggan\/barang-keluar\/\d+$/, 'pengambilan','pengambilan'],
      [/^\/pelanggan\/retur$/, 'daftar-retur','pengambilan'],
      [/^\/pelanggan\/retur\/tiket\/\d+$/, 'tiket-retur','pengambilan'],
      [/^\/pelanggan\/retur\/(?:\d+|pengajuan\/\d+)$/, 'retur','pengambilan'],
      [/^\/pelanggan\/riwayat-qc\/beras-hasil-sosoh\/[\w-]+$/, 'qc-beras','stok'],
      [/^\/pelanggan\/riwayat-qc\/[\w-]+\/[\w-]+$/, 'qc','stok'],
      [/^\/pelanggan\/riwayat-qc\/[\w-]+$/, 'daftar-mutu','stok'],
      [/^\/pelanggan\/riwayat-(?:giling|sosoh|pengeringan)\/\d+\/laporan$/, 'dokumen','laporan'],
      [/^\/pelanggan\/(riwayat-(?:giling|sosoh|pengeringan|transfer))\/\d+$/, null,'riwayat'],
      [/^\/pelanggan\/riwayat-(?:giling|sosoh|pengeringan|transfer)$/, 'rekap','riwayat'],
      [/^\/pelanggan\/stok(?:\/pk\/detail|-pk-jasa|-produk-jasa(?:\/detail)?|-karung-jasa)?$/, 'stok','stok'],
      [/^\/pelanggan\/jasa\/(?:pelanggan\/)?\d+(?:\/nota)?$/, 'rekap','laporan']
    ].find(([p]) => p.test(path));
    if(!detail)return null;
    const key=detail[1]||detail[0].exec(path)[1];
    const label={penerimaan:'Rincian barang masuk',pengambilan:'Rincian pengambilan barang',retur:'Barang dikembalikan',qc:'Pemeriksaan mutu','qc-beras':'Pemeriksaan mutu beras',stok:'Rincian barang saya',dokumen:'Dokumen barang',rekap:'Rekap barang'}[key]||'Riwayat proses';
    return {template:'detail-'+key,label,key:detail[2]};
  }

  function tandai(key) {
    utama.forEach(([p,,k]) => document.querySelectorAll('.portal-sidebar nav a[href="/pelanggan/'+p+'"],.portal-bawah a[href="/pelanggan/'+p+'"]').forEach(a => {
      if (k===key) a.setAttribute('aria-current','page'); else a.removeAttribute('aria-current');
      if (a.classList.contains('pintu')) a.classList.toggle('pintu--kini', k===key);
    }));
    document.getElementById('menu-pelanggan')?.toggleAttribute('data-current', !['ringkasan','stok','pekerjaan'].includes(key));
  }
  function pasang(main,url,dorong,gulung) {
    const r=tujuan(url);if(!r)return false;
    const template=[...document.querySelectorAll('template[data-portal-tujuan]')].find(t=>t.dataset.portalTujuan===r.template);
    if(!template)return false;
    const fragment=template.content.cloneNode(true),u=new URL(url,location.href);
    if(r.template==='rincian')fragment.querySelector('h1').textContent=r.label;
    fragment.querySelectorAll('[data-portal-detail-tab]').forEach(a=>{
      const key=a.dataset.portalDetailTab,param=a.dataset.portalTabParam,t=new URL(u.href);
      t.searchParams.set(param,key);a.href=t.pathname+t.search;
      const selected=key===(u.searchParams.get(param)||'ringkasan');a.setAttribute('aria-selected',String(selected));a.tabIndex=selected?0:-1;
    });
    if(r.template.startsWith('proses-'))fragment.querySelectorAll('[data-portal-proses-tab]').forEach(a=>{
      const t=new URL(u.href);t.searchParams.set('tab_detail',a.dataset.portalProsesTab);t.hash='panel-'+a.dataset.portalProsesTab;a.setAttribute('href',t.pathname+t.search+t.hash);
    });
    fragment.querySelectorAll('input[name]').forEach(input=>{input.value=u.searchParams.get(input.name)||'';});
    const news=fragment.querySelector('[data-portal-kabar-tabs]');
    if(news)news.querySelectorAll('a').forEach(a=>{
      const target=new URL(a.getAttribute('href'),u);
      if(u.searchParams.get('jenis'))target.searchParams.set('jenis',u.searchParams.get('jenis'));
      a.setAttribute('href',target.pathname+target.search);
      a.toggleAttribute('aria-current',(target.searchParams.get('tab')||'')===(u.searchParams.get('tab')||''));
      if(a.hasAttribute('aria-current'))a.setAttribute('aria-current','page');
    });
    if(dorong && u.pathname+u.search!==location.pathname+location.search) {
      history.replaceState(Object.assign({},history.state,{portalScroll:main.scrollTop}),'',location.pathname+location.search);
      history.pushState({portal:1,portalScroll:0},'',u.pathname+u.search);
    }
    main.inert=false;main.replaceChildren(fragment);main.scrollTop=gulung||0;
    if(!document.body.classList.contains('sidebar-open'))main.focus({preventScroll:true});
    document.title=(fragment.querySelector('h1')?.textContent||main.querySelector('h1')?.textContent||r.label)+' · PadiFlow Pelanggan';tandai(r.key);
    return {historyReady:true};
  }
  // Keep the actual filter controls when data arrives. They stay disabled while
  // loading; options, values, and enabling come only from the fresh response.
  function pertahankanKontrol(main,fresh) {
    if(!main.querySelector('[data-portal-menunggu]'))return;
    const process=main.querySelector('[data-portal-proses][data-portal-menunggu]'),nextProcess=fresh.querySelector('[data-portal-proses]');
    if(process&&nextProcess&&process.dataset.portalProses===nextProcess.dataset.portalProses){
      const oldNav=process.querySelector('.portal-proses-tabs'),nextNav=nextProcess.querySelector('.portal-proses-tabs');
      const oldTabs=[...oldNav?.querySelectorAll('[role=tab]')||[]],nextTabs=[...nextNav?.querySelectorAll('[role=tab]')||[]];
      if(oldTabs.length===4&&nextTabs.length===4&&oldTabs.every((a,i)=>a.id===nextTabs[i].id&&a.getAttribute('aria-controls')===nextTabs[i].getAttribute('aria-controls'))){
        if(oldTabs.includes(document.activeElement))oldNav.portalProsesFocus=document.activeElement;
        oldTabs.forEach((a,i)=>{[...a.attributes].forEach(v=>a.removeAttribute(v.name));[...nextTabs[i].attributes].forEach(v=>a.setAttribute(v.name,v.value));a.replaceChildren(...nextTabs[i].childNodes);});
        oldNav.removeAttribute('aria-describedby');nextNav.replaceWith(oldNav);
      }
      const h=process.querySelector('h1'),nextH=nextProcess.querySelector('h1');if(h&&nextH){h.textContent=nextH.textContent;nextH.replaceWith(h);}
    }
    const oldPanelNav=main.querySelector('.portal-panel-tabs'),nextPanelNav=fresh.querySelector('.portal-panel-tabs');
    if(oldPanelNav&&nextPanelNav){
      const a=[...oldPanelNav.querySelectorAll('[role=tab]')],b=[...nextPanelNav.querySelectorAll('[role=tab]')];
      if(a.length===b.length&&a.every((n,i)=>n.id===b[i].id&&n.getAttribute('aria-controls')===b[i].getAttribute('aria-controls'))){
        const focus=a.includes(document.activeElement)?document.activeElement:null;
        a.forEach((n,i)=>{[...n.attributes].forEach(v=>n.removeAttribute(v.name));[...b[i].attributes].forEach(v=>n.setAttribute(v.name,v.value));n.replaceChildren(...b[i].childNodes);});
        nextPanelNav.replaceWith(oldPanelNav);oldPanelNav.removeAttribute('aria-describedby');
        if(focus)requestAnimationFrame(()=>{if(focus.isConnected)focus.focus({preventScroll:true});});
      }
    }
    const old=main.querySelector('.pelanggan-filter-masuk,.pelanggan-filter-catatan');
    const next=fresh.querySelector('.pelanggan-filter-masuk,.pelanggan-filter-catatan');
    if(old&&next) {
      const a=[...old.querySelectorAll('input,select,button')],b=[...next.querySelectorAll('input,select,button')];
      if(a.length===b.length&&a.every((n,i)=>n.tagName===b[i].tagName&&n.name===b[i].name)) {
        const attrs=(n,f)=>{[...n.attributes].forEach(v=>n.removeAttribute(v.name));[...f.attributes].forEach(v=>n.setAttribute(v.name,v.value));};
        attrs(old,next);
        a.forEach((n,i)=>{const value=b[i].value;attrs(n,b[i]);if(n.tagName==='SELECT')n.replaceChildren(...b[i].childNodes);n.value=value;n.disabled=b[i].disabled;});
        next.replaceWith(old);
      }
    }
    const oldNews=main.querySelector('[data-portal-kabar-tabs]'),nextNews=fresh.querySelector('[data-portal-kabar-tabs]');
    if(oldNews&&nextNews){
      const a=[...oldNews.querySelectorAll('a')],b=[...nextNews.querySelectorAll('a')];
      if(a.length===2&&b.length===2){
        const focus=a.includes(document.activeElement)?document.activeElement:null;
        a.forEach((n,i)=>{[...n.attributes].forEach(v=>n.removeAttribute(v.name));[...b[i].attributes].forEach(v=>n.setAttribute(v.name,v.value));n.replaceChildren(...b[i].childNodes);});
        nextNews.replaceWith(oldNews);
        if(focus)requestAnimationFrame(()=>{if(focus.isConnected&&document.activeElement===document.body)focus.focus({preventScroll:true});});
      }
    }
    const heading=main.querySelector('h1'),nextHeading=fresh.querySelector('h1');
    if(heading&&nextHeading&&heading.textContent===nextHeading.textContent)nextHeading.replaceWith(heading);
  }
  window.PORTAL_KERANGKA={tujuan,pasang,tandai,pertahankanKontrol};
})();
