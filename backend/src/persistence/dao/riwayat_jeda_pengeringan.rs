//! Completed drying-history pauses only. Canonical location precedence and read-only snapshot.
use laravel::db::{self,sqlx::Row};
use crate::business::{services::riwayat_jeda::{self as jeda_service,Input,Output,Pause,Event},use_cases::riwayat_jeda::Error};
pub async fn baca(input:&Input)->Result<Output,Error>{
 let facility="SELECT COALESCE(l.warehouse_id,d.warehouse_id,(SELECT id FROM warehouses WHERE kode_fungsi='g1')) AS warehouse,(p.waktu_selesai_pendinginan IS NOT NULL) AS completed FROM drying_lots p LEFT JOIN lini_produksi l ON l.id=p.lini_produksi_id LEFT JOIN dryers d ON d.id=p.dryer_id WHERE p.id=$1";
 let count_sql="SELECT count(*) AS n FROM jeda_proses WHERE drying_lot_id=$1";
 let page_sql="SELECT j.id,to_char(j.mulai AT TIME ZONE $2,'DD/MM/YYYY HH24:MI:SS') AS mulai,to_char(j.selesai AT TIME ZONE $2,'DD/MM/YYYY HH24:MI:SS') AS selesai,to_char(j.created_at AT TIME ZONE $2,'DD/MM/YYYY HH24:MI:SS') AS dicatat,j.sebab,(j.dibatalkan_pada IS NOT NULL) AS cancelled,u.nama FROM jeda_proses j LEFT JOIN users u ON u.id=j.dicatat_oleh WHERE j.drying_lot_id=$1 ORDER BY j.mulai DESC,j.id DESC LIMIT 20 OFFSET $3";
 let result:laravel::Result<Option<Output>>=db::transaction(async |_| {
  let conn=db::default_connection_for::<laravel::db::sqlx::Postgres>()?;
  conn.query("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY").statement().await?;
  if !crate::persistence::dao::riwayat_navigasi_http::akun_sah_dalam_snapshot(input.account_id,input.actor,input.session_version).await? {return Ok(None)}
  let row=conn.query(facility).bind(input.process_id).select().await?;
  let Some(row)=row.first() else{return Ok(None)};
  let warehouse=row.try_get::<Option<i32>,_>("warehouse")?.map(i64::from);
  if (!input.admin&&(input.warehouse.is_none()||warehouse!=input.warehouse))||(input.warehouse_filter.is_some()&&warehouse!=input.warehouse_filter){return Ok(None)}
  if !row.try_get::<bool,_>("completed")? {return Ok(None)}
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
