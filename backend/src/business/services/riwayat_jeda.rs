//! Canonical oracle: app/services/riwayat_jeda.py, giling list only (semua=false).
use serde::{Deserialize,Serialize};
#[derive(Clone,Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Input {pub actor:i64,pub account_id:i64,pub session_version:i64,pub process_id:i64,pub halaman:String,pub zone:String,pub admin:bool,pub warehouse:Option<i64>,pub warehouse_filter:Option<i64>}
#[derive(Clone)]
pub struct Pause {pub id:i64,pub mulai:Option<String>,pub selesai:Option<String>,pub dicatat:Option<String>,pub sebab:String,pub cancelled:bool,pub starter_name:Option<String>}
#[derive(Clone)]
pub struct Event {pub pause:i64,pub aksi:String,pub waktu:Option<String>,pub dicatat:Option<String>,pub sebab:String,pub catatan:Option<String>,pub alasan:Option<String>,pub cancelled:bool,pub nama:Option<String>}
#[derive(Serialize,Debug,PartialEq)]
pub struct Item {pub aksi:String,pub petugas:String,pub waktu:String,pub dicatat:String,pub sebab:String,pub catatan:String,pub alasan:String,pub dibatalkan:bool}
#[derive(Serialize,Debug,PartialEq)]
pub struct Output {pub items:Vec<Item>,pub jumlah:i64,pub halaman:i64,pub halaman_total:i64}
pub fn page(raw:&str,total:i64)->(i64,i64) {
 let pages=(total/20+i64::from(total%20!=0)).max(1);
 // Transport uses str(int(...)) from the existing native query parser.
 let n=if raw.starts_with('-'){1}else{raw.trim_start_matches('+').parse::<i64>().unwrap_or_else(|_|if raw.bytes().all(|c|c.is_ascii_digit())&&!raw.is_empty(){i64::MAX}else{1})};
 (n.max(1).min(pages),pages)
}
fn jam(s:&Option<String>)->String {s.clone().unwrap_or("Tidak tercatat".into())}
pub fn assemble(total:i64,page_no:i64,pages:i64,pauses:Vec<Pause>,events:Vec<Event>)->Output {
 let mut items=Vec::new();
 for j in pauses {
  let rows:Vec<_>=events.iter().filter(|e|e.pause==j.id).collect();
  if rows.is_empty() {
   items.push(Item{aksi:"Dihentikan".into(),petugas:format!("Dihentikan oleh: {}",j.starter_name.as_deref().unwrap_or("Tidak dapat dipastikan")),waktu:jam(&j.mulai),dicatat:jam(&j.dicatat),sebab:j.sebab.clone(),catatan:String::new(),alasan:String::new(),dibatalkan:j.cancelled});
   if j.selesai.is_some(){items.push(Item{aksi:"Penutupan lama".into(),petugas:"Dilanjutkan oleh: Tidak dapat dipastikan".into(),waktu:jam(&j.selesai),dicatat:"Waktu pencatatan penutupan tidak diketahui".into(),sebab:j.sebab.clone(),catatan:"Tidak dapat dipastikan apakah mesin dilanjutkan atau proses ditutup.".into(),alasan:String::new(),dibatalkan:false});}
  } else {
   for e in rows {
    let (aksi,prefix)=match e.aksi.as_str(){
     "hentikan"=>("Mesin dihentikan","Dihentikan oleh: "),
     "lanjutkan"=>("Mesin dilanjutkan","Dilanjutkan oleh: "),
     "kondisi"=>("Kondisi berubah; tetap dijeda","Kondisi diperbarui oleh: "),
     "akhir_proses"=>("Proses selesai; mesin tidak dilanjutkan","Ditutup bersama proses oleh: "),
     "penutupan_lama"=>("Penutupan lama; cara penutupan tidak diketahui","Dilanjutkan oleh: "),
     x=>(x,"Dicatat oleh: "),
    };
    let name=e.nama.as_deref().filter(|x|!x.is_empty()).unwrap_or("Tidak dapat dipastikan");
    items.push(Item{aksi:aksi.into(),petugas:format!("{prefix}{name}"),waktu:jam(&e.waktu),dicatat:if e.aksi=="penutupan_lama"{"Tidak dapat dipastikan".into()}else{jam(&e.dicatat)},sebab:e.sebab.clone(),catatan:e.catatan.clone().unwrap_or_default(),alasan:e.alasan.clone().unwrap_or_default(),dibatalkan:e.cancelled||j.cancelled});
   }
  }
 }
 Output{items,jumlah:total,halaman:page_no,halaman_total:pages}
}
