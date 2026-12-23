import type {OperasionalView} from "./types.js";
function Hidden({view}:{view:OperasionalView}){
 return <><input type="hidden" name="_csrf" defaultValue={view.csrf}/><input type="hidden" name="kembali_pengaturan" defaultValue={"/pengaturan/"+view.mode}/></>;
}
function Sebab({view,jenis}:{view:OperasionalView;jenis:string}){
 const values=view.sebab[jenis]??[];
 return <details className="lipat"><summary><span className="lbl" style={{margin:0}}>Sebab berhenti</span><span className="lipat__jml">{values.length}</span></summary>
 <div className="grup daftar-standar" style={{gap:"6px"}}>
 {values.map((value,index)=><div className="baris daftar-standar__baris" key={index}><span>{value}</span><form method="post" action="/pengaturan/sebab-jeda">
 <Hidden view={view}/><input type="hidden" name="jenis" defaultValue={jenis}/><input type="hidden" name="buang" defaultValue={value}/>
 <button className="btn btn--kecil btn--bahaya" type="submit" disabled={values.length<2}>Buang</button></form></div>)}
 <form method="post" action="/pengaturan/sebab-jeda" className="sebaris-borang"><Hidden view={view}/><input type="hidden" name="jenis" defaultValue={jenis}/>
 <input className="fld" name="tambah" type="text" maxLength={120} placeholder="Tambah sebab baru…" aria-label={"Tambah sebab berhenti "+jenis}/><button className="btn btn--kecil" type="submit">Tambah</button></form>
 </div></details>;
}
export function Operasional({view}:{view:OperasionalView}){
 if(view.mode==="sebab-berhenti")return <>{view.proses.map(([jenis,judul])=><div key={jenis}><span className="lbl">{judul}</span><div className="kartu"><Sebab view={view} jenis={jenis}/></div></div>)}</>;
 return <><section className="kartu"><h2>Target kadar air umum</h2><form method="post" action="/pengaturan/target-kadar-air" data-jaga-isian="">
 <Hidden view={view}/><label className="lbl" htmlFor="target_umum">Target (%)</label><input className="fld" id="target_umum" name="nilai" inputMode="decimal" defaultValue={view.target} required/>
 <p className="bantu">Dipakai oleh dryer yang mengikuti target umum. Target khusus setiap dryer tetap terpisah.</p><button className="btn btn--utama">Simpan target umum</button></form></section>
 <div><span className="lbl">Pencatatan mutu</span><div className="kartu"><form method="post" action="/pengaturan/fitur-mutu" className="saklar-borang"><Hidden view={view}/>
 <input type="hidden" name="aktif" defaultValue={view.mutu?"0":"1"}/><button className={"saklar"+(view.mutu?" saklar--nyala":"")} type="submit" role="switch" aria-checked={view.mutu} aria-label="Pencatatan mutu"><span className="saklar__bulat"/></button><span>Catat mutu &amp; QC</span></form>
 <p className="bantu">{view.mutu?"Borang QC tersedia; kartu Stok menyebut kadar air, butir patah, dan susut; layar “Mutu & QC” menagih mutu yang belum diperiksa.":"Borang QC, kartu “mutu belum diperiksa”, dan baris mutu di kartu Stok semuanya disembunyikan. Catatan yang sudah ada tidak dihapus — ia kembali begitu dinyalakan lagi."}</p></div></div></>;
}
