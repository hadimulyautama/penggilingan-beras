//! One row lock + result + audit. Sample identity, process, outputs and stocks stay intact.
use laravel::db::{self,sqlx::Row};
use serde_json::{Value,json};
use crate::business::services::qc_sosoh_hasil::{self as rules,Input,Error};
pub async fn execute(i:&Input,status:bool)->Result<Value,Error>{
 rules::basic(i)?;let note=rules::note(i)?;let changed=std::sync::atomic::AtomicBool::new(false);
 let result:laravel::Result<Result<Value,Error>>=db::transaction(async |_|{
  let conn=db::default_connection_for::<laravel::db::sqlx::Postgres>()?;
  conn.query("SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ WRITE").statement().await?;
  if !crate::persistence::dao::jeda_kondisi::auth(&i.auth).await?{return Ok(Err(Error::Forbidden))}
  let flags=conn.query("SELECT nilai FROM setelan_pabrik WHERE kunci='fitur_mutu' FOR SHARE").select().await?;
  if flags.first().is_some_and(|r|r.try_get::<String,_>("nilai").ok().as_deref()==Some("0")){return Ok(Err(Error::Bad("Pencatatan mutu sedang dimatikan di Pengaturan.".into())))}
  let sql=if status{"SELECT id,jenis,pemeriksa_id,hasil_pada IS NOT NULL AS filled,dibatalkan_pada IS NOT NULL AS cancelled,kadar_air::text,broken_persen::text,md::text,transparant::text,whiteness::text,catatan_lab FROM sampel_qc_sosoh WHERE id=$1 FOR SHARE"}else{"SELECT id,jenis,pemeriksa_id,hasil_pada IS NOT NULL AS filled,dibatalkan_pada IS NOT NULL AS cancelled,kadar_air::text,broken_persen::text,md::text,transparant::text,whiteness::text,catatan_lab FROM sampel_qc_sosoh WHERE id=$1 FOR UPDATE"};
  let rows=conn.query(sql).bind(i.sampel_id).select().await?;
  let Some(q)=rows.first()else{return Ok(Err(Error::Bad("Sampel QC sosoh tidak ditemukan.".into())))};
  if q.try_get::<bool,_>("cancelled")?{return Ok(Err(Error::Bad("Sampel ini sudah dibatalkan; hasil QC tidak dapat ditambahkan.".into())))}
  let filled=q.try_get::<bool,_>("filled")?;
  if filled&&!status{return Ok(Err(Error::Bad("Hasil sampel ini sudah dicatat. Pengiriman kedua tidak menimpa hasil sebelumnya.".into())))}
  let mut values:Vec<Option<String>>=Vec::new();
  for (idx,v) in i.angka.iter().enumerate(){
   if let Some(v)=v{
    let max=if idx<2{"100"}else{"9999999999.99"};
    let check=conn.query("SELECT ($1::text::numeric>=0 AND $1::text::numeric<=$2::text::numeric) AS valid,round($1::text::numeric,2)::text AS value").bind(v.clone()).bind(max.to_owned()).select().await?;
    if !check[0].try_get::<bool,_>("valid")?{let bound=if idx<2{"antara 0 dan 100%."}else{"angka tidak negatif dalam batas penyimpanan."};return Ok(Err(Error::Bad(format!("{} harus {}",rules::LABELS[idx],bound))))}
    values.push(Some(check[0].try_get("value")?));
   }else{values.push(None)}
  }
  if !values.iter().any(Option::is_some)&&note.is_none(){return Ok(Err(Error::Bad("Isi minimal satu hasil pemeriksaan QC.".into())))}
  let output=json!({"sampel_id":i.sampel_id,"jenis":q.try_get::<String,_>("jenis")?});
  if status{
   if !filled{return Ok(Ok(json!({"state":"absent"})))}
   let same=i64::from(q.try_get::<Option<i32>,_>("pemeriksa_id")?.unwrap_or(0))==i.auth.actor&&q.try_get::<Option<String>,_>("catatan_lab")?==note&&rules::FIELDS.iter().zip(&values).all(|(k,v)|q.try_get::<Option<String>,_>(*k).ok().as_ref()==Some(v));
   return Ok(if same{Ok(json!({"state":"saved","hasil":output}))}else{Err(Error::Conflict("Hasil sampel sudah tercatat dengan pemeriksa atau nilai berbeda. Periksa riwayat QC; jangan menimpa hasil.".into()))})
  }
  conn.query("UPDATE sampel_qc_sosoh SET kadar_air=$1::text::numeric,broken_persen=$2::text::numeric,md=$3::text::numeric,transparant=$4::text::numeric,whiteness=$5::text::numeric,catatan_lab=$6,hasil_pada=clock_timestamp(),pemeriksa_id=$7 WHERE id=$8").bind(values[0].clone()).bind(values[1].clone()).bind(values[2].clone()).bind(values[3].clone()).bind(values[4].clone()).bind(note.clone()).bind(i.auth.actor).bind(i.sampel_id).statement().await?;
  let mut parts=Vec::new();for (idx,v) in values.iter().enumerate(){if let Some(v)=v{parts.push(format!("{} {}{}",rules::LABELS[idx],v.replace('.',","),if idx<2{"%"}else{""}))}}if let Some(n)=&note{parts.push(n.clone())}
  conn.query("INSERT INTO activity_logs(table_name,record_id,action,changed_by,field_name,new_value,gudang) VALUES('sampel_qc_sosoh',$1,'UPDATE',$2,'hasil_qc',$3,'g2')").bind(i.sampel_id).bind(i.auth.actor).bind(parts.join(" · ")).statement().await?;
  changed.store(true,std::sync::atomic::Ordering::Relaxed);Ok(Ok(output))
 }).await;
 if matches!(&result,Ok(Ok(_)))&&changed.load(std::sync::atomic::Ordering::Relaxed){crate::persistence::dao::jeda_kondisi::invalidate_committed_marker(crate::business::services::jeda_kondisi::Kind::Penyosohan)}
 result.unwrap_or(Err(Error::Unavailable))
}
