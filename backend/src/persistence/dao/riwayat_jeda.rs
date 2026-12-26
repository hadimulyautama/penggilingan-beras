use laravel::db::{self,sqlx::Row};
use crate::business::{services::riwayat_jeda::{self as jeda_service,Input,Output,Pause,Event},use_cases::riwayat_jeda::Error};
#[derive(Clone,Copy)]
pub enum Jenis {Giling,Sosoh}
pub async fn baca(input:&Input)->Result<Output,Error>{baca_jenis(input,Jenis::Giling).await}
pub async fn baca_sosoh(input:&Input)->Result<Output,Error>{baca_jenis(input,Jenis::Sosoh).await}
pub async fn baca_rest_giling(input:&Input)->Result<Output,Error>{baca_scope(input,Jenis::Giling,true).await}
pub async fn baca_rest_sosoh(input:&Input)->Result<Output,Error>{baca_scope(input,Jenis::Sosoh,true).await}
async fn baca_jenis(input:&Input,jenis:Jenis)->Result<Output,Error>{baca_scope(input,jenis,false).await}
async fn baca_scope(input:&Input,jenis:Jenis,completed_only:bool)->Result<Output,Error>{
 // Closed server-side enum only; no user-controlled SQL identifiers or route kind.
 let (facility,count_sql,page_sql)=match jenis {
  Jenis::Giling=>("SELECT COALESCE(l.warehouse_id,m.warehouse_id,s.warehouse_id,(SELECT id FROM warehouses WHERE kode_fungsi='g1')) AS warehouse FROM milling_process m LEFT JOIN lini_produksi l ON l.id=m.lini_produksi_id LEFT JOIN silos s ON s.id=m.silo_id WHERE m.id=$1","SELECT count(*) AS n FROM jeda_proses WHERE milling_process_id=$1","SELECT j.id,to_char(j.mulai AT TIME ZONE $2,'DD/MM/YYYY HH24:MI:SS') AS mulai,to_char(j.selesai AT TIME ZONE $2,'DD/MM/YYYY HH24:MI:SS') AS selesai,to_char(j.created_at AT TIME ZONE $2,'DD/MM/YYYY HH24:MI:SS') AS dicatat,j.sebab,(j.dibatalkan_pada IS NOT NULL) AS cancelled,u.nama FROM jeda_proses j LEFT JOIN users u ON u.id=j.dicatat_oleh WHERE j.milling_process_id=$1 ORDER BY j.mulai DESC,j.id DESC LIMIT 20 OFFSET $3"),
  Jenis::Sosoh=>("SELECT COALESCE(l.warehouse_id,(SELECT min(s.warehouse_id) FROM silos s JOIN polishing_silo_usage u ON u.silo_id=s.id WHERE u.polishing_process_id=p.id HAVING count(DISTINCT s.warehouse_id)=1),(SELECT id FROM warehouses WHERE kode_fungsi='g2')) AS warehouse FROM polishing_process p LEFT JOIN lini_produksi l ON l.id=p.lini_produksi_id WHERE p.id=$1","SELECT count(*) AS n FROM jeda_proses WHERE polishing_process_id=$1","SELECT j.id,to_char(j.mulai AT TIME ZONE $2,'DD/MM/YYYY HH24:MI:SS') AS mulai,to_char(j.selesai AT TIME ZONE $2,'DD/MM/YYYY HH24:MI:SS') AS selesai,to_char(j.created_at AT TIME ZONE $2,'DD/MM/YYYY HH24:MI:SS') AS dicatat,j.sebab,(j.dibatalkan_pada IS NOT NULL) AS cancelled,u.nama FROM jeda_proses j LEFT JOIN users u ON u.id=j.dicatat_oleh WHERE j.polishing_process_id=$1 ORDER BY j.mulai DESC,j.id DESC LIMIT 20 OFFSET $3"),
 };
 let result:laravel::Result<Option<Output>>=db::transaction(async |_| {
  let conn=db::default_connection_for::<laravel::db::sqlx::Postgres>()?;
  conn.query("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY").statement().await?;
  if !crate::persistence::dao::riwayat_navigasi_http::akun_sah_dalam_snapshot(input.account_id,input.actor,input.session_version).await? {return Ok(None)}
  let row=conn.query(facility).bind(input.process_id).select().await?;
  let Some(row)=row.first() else{return Ok(None)};
  let warehouse=row.try_get::<Option<i32>,_>("warehouse")?.map(i64::from);
  if (!input.admin&&(input.warehouse.is_none()||warehouse!=input.warehouse))||(input.warehouse_filter.is_some()&&warehouse!=input.warehouse_filter){return Ok(None)}
  if completed_only {
   let status_sql=match jenis {Jenis::Giling=>"SELECT status FROM milling_process WHERE id=$1",Jenis::Sosoh=>"SELECT status FROM polishing_process WHERE id=$1"};
   let status=conn.query(status_sql).bind(input.process_id).select().await?;
   if status.first().and_then(|r|r.try_get::<String,_>("status").ok()).as_deref()!=Some("selesai"){return Ok(None)}
  }
  let count=conn.query(count_sql).bind(input.process_id).select().await?;
  let total=count[0].try_get::<i64,_>("n")?;let (page,pages)=jeda_service::page(&input.halaman,total);
  let rows=conn.query(page_sql).bind(input.process_id).bind(input.zone.clone()).bind((page-1)*20).select().await?;
  let mut pauses=Vec::new();let mut ids=Vec::<i32>::new();
  for r in rows {let id=r.try_get::<i32,_>("id")?;ids.push(id);pauses.push(Pause{id:i64::from(id),mulai:r.try_get("mulai")?,selesai:r.try_get("selesai")?,dicatat:r.try_get("dicatat")?,sebab:r.try_get("sebab")?,cancelled:r.try_get("cancelled")?,starter_name:r.try_get("nama")?});}
  let rows=conn.query("SELECT e.jeda_id,e.aksi,to_char(e.waktu_kejadian AT TIME ZONE $2,'DD/MM/YYYY HH24:MI:SS') AS waktu,to_char(e.dicatat_pada AT TIME ZONE $2,'DD/MM/YYYY HH24:MI:SS') AS dicatat,e.sebab,e.catatan,e.alasan_terlambat,(e.dibatalkan_pada IS NOT NULL) AS cancelled,u.nama FROM jeda_catatan e LEFT JOIN users u ON u.id=e.dicatat_oleh WHERE e.jeda_id=ANY($1) ORDER BY e.waktu_kejadian,e.id").bind(ids).bind(input.zone.clone()).select().await?;
  let mut events=Vec::new();for r in rows {events.push(Event{pause:i64::from(r.try_get::<i32,_>("jeda_id")?),aksi:r.try_get("aksi")?,waktu:r.try_get("waktu")?,dicatat:r.try_get("dicatat")?,sebab:r.try_get("sebab")?,catatan:r.try_get("catatan")?,alasan:r.try_get("alasan_terlambat")?,cancelled:r.try_get("cancelled")?,nama:r.try_get("nama")?});}
  Ok(Some(jeda_service::assemble(total,page,pages,pauses,events)))
 }).await;
 match result {Ok(Some(v))=>Ok(v),Ok(None)=>Err(Error::Forbidden),Err(_)=>Err(Error::Unavailable)}
}
