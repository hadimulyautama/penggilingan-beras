import type {FasilitasView, Jenis, Lini} from "./types.js";
import {isianUntuk} from "./draft.js";

const status = (aktif:boolean) => aktif ? "Aktif" : "Nonaktif";
function Hidden({name,value}:{name:string;value:string|number}) {
  return <input type="hidden" name={name} value={value}/>;
}
function Formulir({view:v,objek,row}:{view:FasilitasView;objek:"jenis"|"lini";row?:Jenis|Lini|null}) {
  const f = isianUntuk(v,objek,row?.id ?? null);
  const kosong = Object.keys(f).length === 0;
  const l = objek === "lini" && row ? row as Lini : null;
  const kembali = objek === "jenis" ? "/pengaturan/jenis-proses" : row ? `/pengaturan/mesin/${row.id}` : "/pengaturan/mesin";
  return <form method="post" action="/pengaturan/fasilitas" data-jaga-isian="">
    <Hidden name="_csrf" value={v.csrf}/><Hidden name="kembali_pengaturan" value={kembali}/><Hidden name="objek" value={objek}/>
    {row && <><Hidden name="id" value={row.id}/><Hidden name="versi" value={row.versi}/></>}
    <div className="fasilitas-isian">
      <label>Nama <input className="fld" name="nama" defaultValue={f.nama ?? row?.nama ?? ""} required maxLength={100}/></label>
      <label>Kode <input className="fld" name="kode" defaultValue={f.kode ?? row?.kode ?? ""} required maxLength={40} readOnly={!!row && objek === "jenis"}/></label>
      {objek === "lini" && <>
        <label>Gudang <select className="fld" name="warehouse_id" required defaultValue={f.warehouse_id ?? (kosong && l ? String(l.warehouse_id) : undefined)}>
          {v.gudang.map(w=><option key={w.id} value={w.id}>{w.nama_gudang}{!w.aktif && " · tidak aktif"}</option>)}
        </select></label>
        <label>Jenis proses <select className="fld" name="jenis_proses_id" required defaultValue={f.jenis_proses_id ?? (kosong && l ? String(l.jenis_proses_id) : undefined)}>
          {v.jenis.map(j=><option key={j.id} value={j.id}>{j.nama}{!v.penjalan.includes(j.kode) && " · belum ada layanan pelaksana"}</option>)}
        </select></label>
        <label>Dryer terkait (pengeringan) <select className="fld" name="dryer_id" defaultValue={f.dryer_id ?? (kosong && l && l.dryer_id !== null ? String(l.dryer_id) : "")}>
          <option value="">Tidak menggunakan dryer</option>{v.dryer.map(d=><option key={d.id} value={d.id}>{d.nama} · gudang #{d.warehouse_id}</option>)}
        </select></label>
      </>}
      <label className="fasilitas-aktif"><input type="checkbox" name="aktif" defaultChecked={f.aktif === "on" || (kosong && (!row || row.aktif))}/> Aktif</label>
    </div><button className="btn btn--utama" type="submit">{row ? "Simpan perubahan" : "Tambahkan"}</button>
  </form>;
}

/** Presentation only. Mount only after the existing host authorizes the page.
 * No fetch, permission decisions, stock logic, operation IDs or submit interceptors.
 * Server-provided drafts are applied on a new view, not on every input keystroke.
 */
export function FasilitasIsi({view:v}:{view:FasilitasView}) {
  const {detail,pengering:d} = v;
  const punyaDetail = !!detail || !!d;
  const gudangNama = (id:number) => v.gudang.find(w=>w.id === id)?.nama_gudang ?? "Belum tercatat";
  const jenisNama = (id:number, fallback="Belum tercatat") => v.jenis.find(j=>j.id === id)?.nama ?? fallback;
  const f = d ? isianUntuk(v,"dryer-edit",d.id) : {};
  const tambahDryer = isianUntuk(v,"dryer-tambah",null);
  const tambahJenis = isianUntuk(v,"jenis",null);
  const liniDraft = isianUntuk(v,"lini",detail?.id ?? null);
  const kembaliDryer = detail ? `/pengaturan/mesin/${detail.id}` : d ? `/pengaturan/dryer/${d.id}` : "/pengaturan/mesin";
  return <>
    <a className="pg-kembali" href={punyaDetail ? "/pengaturan/mesin" : "/pengaturan"}>← {punyaDetail ? "Mesin & line produksi" : "Pengaturan"}</a>
    <p className="pg-lingkup">Pengaturan / Perusahaan &amp; fasilitas{v.mode === "jenis" && " / Pengaturan lanjutan"}</p>
    <h1>{v.mode === "jenis" ? "Jenis proses" : d?.nama ?? detail?.nama ?? "Mesin & line produksi"}</h1>
    {v.err && <div className="nota nota--buruk" role="alert">{v.err}</div>}
    {(v.pesan || v.tersimpan) && <div className="pesan pesan--ok" role="status">{v.pesan || "Pengaturan tersimpan."}</div>}
    {v.mode === "jenis" ? <>
      <p>Pendaftaran jenis proses tidak otomatis menyediakan alur produksi baru. Pelaksanaan tetap memerlukan dukungan bahan, hasil, stok, QC, dan validasinya.</p>
      {v.jenis.map(j=><details className="kartu" key={j.id} open={Object.keys(isianUntuk(v,"jenis",j.id)).length > 0}>
        <summary>{j.nama} · {j.kode} · {status(j.aktif)}</summary><Formulir view={v} objek="jenis" row={j}/>
      </details>)}
      <details className="kartu" open={Object.keys(tambahJenis).length > 0}><summary>Tambah jenis proses</summary><Formulir view={v} objek="jenis"/></details>
    </> : punyaDetail ? <>
      <div className="kartu"><dl className="fasilitas-fakta">
        <dt>Gudang</dt><dd>{gudangNama(detail ? detail.warehouse_id : d!.warehouse_id)}</dd>
        <dt>Jenis proses</dt><dd>{detail ? jenisNama(detail.jenis_proses_id) : "Pengeringan · line belum ditautkan"}</dd>
        <dt>Status line</dt><dd>{detail ? status(detail.aktif) : "Belum ditautkan"}</dd>
        {d && <><dt>Status dryer</dt><dd>{d.status}</dd></>}
      </dl></div>
      {d && <section className="kartu"><h2>Pengaturan pengering</h2>
        <form method="post" action="/pengaturan/alat/dryer/edit" data-jaga-isian="" data-simpan-alat="">
          <Hidden name="_operasi_alat" value={f._operasi_alat ?? v.operasi.editDryer}/><Hidden name="_csrf" value={v.csrf}/>
          <Hidden name="dryer_id" value={d.id}/><Hidden name="kembali_pengaturan" value={kembaliDryer}/>
          <div className="fasilitas-isian">
            <label>Nama pengering<input className="fld" name="nama" minLength={3} maxLength={50} defaultValue={f.nama ?? d.nama} required/></label>
            <label>Kapasitas (kg)<input className="fld" name="kapasitas_kg" defaultValue={f.kapasitas_kg ?? d.kapasitas_kg} inputMode="decimal" required/></label>
            <label>Target kadar air (%)<input className="fld" name="target_kadar_air" defaultValue={f.target_kadar_air ?? d.target_kadar_air ?? v.target_global} inputMode="decimal" required/></label>
            <label>Nama tungku<input className="fld" name="tungku" maxLength={50} defaultValue={f.tungku ?? v.tungku[d.id] ?? ""}/></label>
          </div>
          <label className="fasilitas-aktif"><input type="checkbox" name="target_umum" value="1" defaultChecked={f.target_umum === "1" || (Object.keys(f).length === 0 && d.target_kadar_air === null)}/> Gunakan target umum ({v.target_global}%)</label>
          <p className="bantu">Target umum mengikuti setelan operasional. Hilangkan centang untuk menetapkan target khusus. Nama tungku yang sama menunjukkan tungku bersama.</p>
          <button className="btn btn--utama">Simpan pengering</button>
        </form>
        <form method="post" action="/pengaturan/alat/dryer/status"><Hidden name="_csrf" value={v.csrf}/><Hidden name="dryer_id" value={d.id}/><Hidden name="kembali_pengaturan" value={kembaliDryer}/><button className="btn">{d.status === "aktif" ? "Nonaktifkan" : "Aktifkan"} dryer</button></form>
        <a href="/pengaturan/sebab-berhenti">Sebab berhenti umum</a>{" · "}<a href="/pengaturan/mutu">Setelan mutu &amp; target umum</a>
      </section>}
      <details className="kartu" open={Object.keys(liniDraft).length > 0}><summary>Hubungan proses &amp; kode</summary><p className="bantu">Identitas line dan lokasi mengikuti relasi tersimpan. Mengubah bagian ini tidak menimpa kapasitas atau target kadar air dryer.</p><Formulir view={v} objek="lini" row={detail}/></details>
    </> : <>
      <p>Pilih mesin untuk mengatur identitas, gudang, dan hubungan prosesnya.</p>
      {v.gudang.map(w=><section className="pg-grup" key={w.id}><header><h2>{w.nama_gudang}{!w.aktif && " · Nonaktif"}</h2></header>
        {v.lini.filter(l=>l.warehouse_id === w.id).map(l=><a className="pg-pintu" href={`/pengaturan/mesin/${l.id}`} key={`l-${l.id}`}>
          <span className="pg-pintu__isi"><strong>{v.dryer.find(p=>p.id === l.dryer_id)?.nama ?? l.nama}</strong><small>{jenisNama(l.jenis_proses_id,"Jenis belum tercatat")} · {status(l.aktif)} · line #{l.id}</small></span><span aria-hidden="true">›</span>
        </a>)}
        {v.dryer.filter(p=>p.warehouse_id === w.id && !v.lini.some(l=>l.dryer_id === p.id)).map(p=><a className="pg-pintu" href={`/pengaturan/dryer/${p.id}`} key={`d-${p.id}`}><strong>{p.nama}</strong><small>Pengeringan · belum ditautkan ke line</small></a>)}
      </section>)}
      <details className="kartu" open={Object.keys(liniDraft).length > 0}><summary>Tambah mesin / line</summary><p>Untuk penggilingan atau penyosohan, tambahkan line. Untuk pengeringan, tambahkan dryer beserta line-nya.</p><Formulir view={v} objek="lini"/></details>
      <details className="kartu" open={!!tambahDryer.kapasitas_kg}><summary>Tambah dryer</summary>
        <form method="post" action="/pengaturan/alat/dryer" data-jaga-isian="" data-simpan-alat="">
          <Hidden name="_operasi_alat" value={tambahDryer._operasi_alat ?? v.operasi.tambahDryer}/><Hidden name="_csrf" value={v.csrf}/><Hidden name="kembali_pengaturan" value="/pengaturan/mesin"/>
          <div className="fasilitas-isian">
            <label>Nama dryer<input className="fld" name="nama" minLength={3} maxLength={50} defaultValue={tambahDryer.nama ?? ""} required/></label>
            <label>Gudang<select className="fld" name="warehouse_id" required defaultValue={tambahDryer.warehouse_id}>{v.gudang.filter(w=>w.aktif).map(w=><option key={w.id} value={w.id}>{w.nama_gudang}</option>)}</select></label>
            <label>Kapasitas (kg)<input className="fld" name="kapasitas_kg" inputMode="decimal" defaultValue={tambahDryer.kapasitas_kg ?? ""} required/></label>
          </div><button className="btn btn--utama">Tambahkan dryer</button>
        </form>
      </details>
    </>}
  </>;
}

export function Fasilitas({view}:{view:FasilitasView}) {return <section data-pengaturan-form="" className="pg pg-fasilitas" data-fasilitas=""><FasilitasIsi view={view}/></section>;}
