//! QC PK Giling: canonical six-component averages, never production writes.
use serde::{Serialize,Deserialize};
use serde_json::Value;
#[cfg(test)]use serde_json::json;
use std::collections::HashSet;
#[derive(Deserialize)]#[serde(deny_unknown_fields)]
pub struct Parameter{pub kode:String,pub all:bool,pub warehouses:Vec<i32>,pub source:String}
#[derive(Clone,Serialize)]
pub struct ScoreRow{pub label:String,pub hasil:String,pub skor:Option<i32>,pub n:usize,pub aturan:Option<String>,pub skala:Option<String>,pub kategori:Option<i32>}
#[derive(Clone,Serialize)]
pub struct Rules{#[serde(rename="Kadar air")]air:Vec<(String,i32)>,#[serde(rename="Butir patah")]broken:Vec<(String,i32)>,#[serde(rename="Susut")]susut:Vec<(String,i32)>}
#[derive(Clone,Serialize)]
pub struct Score{pub rows:Vec<ScoreRow>,pub nilai:Option<String>,pub kelas:Option<String>,pub n:usize,pub total:i32,pub putaran:usize,pub lengkap:bool,pub rumus:String,pub aturan_angka:Rules,pub klasifikasi:Vec<(&'static str,&'static str,i32,i32)>,pub kelas_aturan:Vec<(i32,&'static str)>}
#[derive(Serialize)]
pub struct Data{pub contract:u8,pub source:String,pub rows:Vec<Value>,pub owner:Option<String>,pub warehouse:String,pub suppliers:Vec<String>,pub plates:Vec<String>,pub count:usize,pub combined:Score,pub rounds:Vec<Score>,pub read_only:bool,pub isolation:String}
const CATEGORIES:[(&str,&str,i32,i32);5]=[("bersih","Bersih",0,100),("sedikit","Sedikit",1,80),("sedang","Sedang",2,70),("banyak","Banyak",3,60),("parah","Parah",4,10)];
const CLASSES:[(i32,&str);8]=[(96,"A1"),(91,"A2"),(86,"B1"),(80,"B2"),(76,"C1"),(70,"C2"),(50,"D"),(0,"F")];
const AIR:[(Option<f64>,bool,i32,&str);10]=[(Some(11.),false,0,"< 11%"),(Some(12.),false,50,"11–<12%"),(Some(13.),false,90,"12–<13%"),(Some(14.),false,100,"13–<14%"),(Some(14.5),false,90,"14–<14,5%"),(Some(15.),false,80,"14,5–<15%"),(Some(15.5),false,70,"15–<15,5%"),(Some(16.),false,60,"15,5–<16%"),(Some(16.5),true,50,"16–16,5%"),(None,true,10,"> 16,5%")];
const BROKEN:[(Option<f64>,bool,i32,&str);7]=[(Some(20.),false,100,"< 20%"),(Some(25.),false,90,"20–<25%"),(Some(30.),false,80,"25–<30%"),(Some(35.),false,70,"30–<35%"),(Some(40.),true,60,"35–40%"),(Some(50.),true,50,">40–50%"),(None,true,10,"> 50%")];
const SUSUT:[(Option<f64>,bool,i32,&str);7]=[(Some(12.),true,100,"≤ 12%"),(Some(13.),true,90,">12–13%"),(Some(14.),true,80,">13–14%"),(Some(15.),true,70,">14–15%"),(Some(16.),true,60,">15–16%"),(Some(17.),true,50,">16–17%"),(None,true,10,"> 17%")];
fn fail()->laravel::Error{laravel::Error::msg("QC milling detail contract")}
pub fn valid(p:&Parameter,source:&str)->bool{!p.kode.is_empty()&&p.kode.chars().count()<=200&&p.source==source&&p.warehouses.len()<=1024&&p.warehouses.iter().all(|x|*x>0)&&p.warehouses.iter().collect::<HashSet<_>>().len()==p.warehouses.len()&&(!p.all||p.warehouses.is_empty())}
fn cents(v:&Value)->laravel::Result<Option<i128>>{
 if v.is_null(){return Ok(None)}let s=v.as_str().ok_or_else(fail)?;if s.len()>16{return Err(fail())}
 let sign=if s.starts_with('-'){-1}else{1};let s=s.strip_prefix(['-','+']).unwrap_or(s);let mut a=s.split('.');let i=a.next().ok_or_else(fail)?;let f=a.next().unwrap_or("");
 if a.next().is_some()||i.is_empty()||!i.bytes().all(|c|c.is_ascii_digit())||f.len()>2||!f.bytes().all(|c|c.is_ascii_digit()){return Err(fail())}
 let n=i.parse::<i128>().map_err(|_|fail())?.checked_mul(100).and_then(|v|v.checked_add(if f.is_empty(){0}else{f.parse::<i128>().unwrap_or(i128::MAX)*if f.len()==1{10}else{1}})).ok_or_else(fail)?*sign;
 if n.abs()>99999{return Err(fail())}Ok(Some(n))
}
fn round_even(n:i128,d:i128)->laravel::Result<i128>{if d<=0{return Err(fail())}let sign=n.signum();let a=n.abs();let q=a/d;let rem=a%d;Ok((q+if rem*2>d||(rem*2==d&&q%2!=0){1}else{0})*sign)}
fn power(n:u32)->laravel::Result<i128>{10i128.checked_pow(n).ok_or_else(fail)}
// CPython Decimal context: 28 significant decimal digits, then one f64 conversion.
fn decimal_mean(sum:i128,count:usize)->laravel::Result<f64>{
 if sum==0{return Ok(0.)}let d=(count as i128).checked_mul(100).ok_or_else(fail)?;let n=sum.abs();let mut exponent=n.to_string().len() as i32-d.to_string().len() as i32;
 let lower=if exponent>=0{n<d.checked_mul(power(exponent as u32)?).ok_or_else(fail)?}else{n.checked_mul(power((-exponent) as u32)?).ok_or_else(fail)?<d};if lower{exponent-=1}
 let scale=27-exponent;if !(0..=35).contains(&scale){return Err(fail())}
 let q=round_even(sum.checked_mul(power(scale as u32)?).ok_or_else(fail)?,d)?;
 format!("{q}e-{scale}").parse().map_err(|_|fail())
}
fn ranges(rows:&[(Option<f64>,bool,i32,&str)])->Vec<(String,i32)>{rows.iter().map(|r|(r.3.into(),r.2)).collect()}
pub fn score(log:&[Value])->laravel::Result<Score>{
 let mut rows=vec![];
 for (idx,(label,field)) in [("Kadar air","kadar_air"),("Butir patah","broken_persen"),("Susut","susut_persen"),("Butir kuning","butir_kuning"),("Gabah","gabah"),("Merang","merang")].into_iter().enumerate(){
  let mut sum=0i128;let mut count=0usize;
  for q in log{let n=if idx<3{cents(&q[field])?}else{CATEGORIES.iter().find(|r|Some(r.0)==q[field].as_str()).map(|r|r.2 as i128)};if let Some(n)=n{sum=sum.checked_add(n).ok_or_else(fail)?;count+=1}}
  let(mut skor,mut aturan,mut skala,mut kategori)=(None,None,None,None);
  let hasil=if count==0{"Belum dinilai".into()}else if idx<3{
   let mean=decimal_mean(sum,count)?;let plain=format!("{mean:.1}");let rounded=plain.parse::<f64>().map_err(|_|fail())?;
   let table:&[(Option<f64>,bool,i32,&str)]=match idx{0=>&AIR,1=>&BROKEN,_=>&SUSUT};
   let row=table.iter().find(|(bound,included,_,_)|bound.is_none_or(|b|rounded<b||(*included&&rounded==b))).ok_or_else(fail)?;
   skor=Some(row.2);aturan=Some(row.3.into());format!("{}%",plain.replace('.',","))
  }else{
   let index=(0..5).min_by_key(|k|(((*k as i128)*(count as i128)-sum).abs(),-(*k as i32))).ok_or_else(fail)?;
   let row=CATEGORIES[index];kategori=Some(row.2);skor=Some(row.3);aturan=Some(format!("{} → {}",row.1,row.3));
   let n=round_even(sum.checked_mul(100).ok_or_else(fail)?,count as i128)?;skala=Some(format!("{},{:02}",n/100,n%100));row.1.into()
  };
  rows.push(ScoreRow{label:label.into(),hasil,skor,n:count,aturan,skala,kategori});
 }
 let scores=rows.iter().filter_map(|r|r.skor).collect::<Vec<_>>();let n=scores.len();let total=scores.iter().sum();let nilai=if n==0{None}else{Some(total as f64/n as f64)};let kelas=nilai.map(|v|CLASSES.iter().find(|(n,_)|v>=*n as f64).map(|(_,s)|*s).unwrap_or("F").into());
 Ok(Score{rows,nilai:nilai.map(|v|format!("{v:?}")),kelas,n,total,putaran:log.len(),lengkap:n==6,rumus:scores.iter().map(|v|v.to_string()).collect::<Vec<_>>().join(" + "),aturan_angka:Rules{air:ranges(&AIR),broken:ranges(&BROKEN),susut:ranges(&SUSUT)},klasifikasi:CATEGORIES.to_vec(),kelas_aturan:CLASSES.to_vec()})
}
pub fn summarize(d:&mut Data,kode:&str)->laravel::Result<()>{
 if d.rows.is_empty(){return Err(fail())}let parent=d.rows[0]["parent"].clone();let pid=parent["id"].as_i64().ok_or_else(fail)?;if parent["kode_proses"].as_str()!=Some(kode){return Err(fail())}
 let mut ids=HashSet::new();let mut keyed=vec![];
 for row in d.rows.drain(..){let q=&row["qc"];let id=q["id"].as_i64().ok_or_else(fail)?;if row["parent"]!=parent||q["milling_process_id"].as_i64()!=Some(pid)||!ids.insert(id){return Err(fail())}
 let t=q["waktu"].as_str().ok_or_else(fail)?;let t=time::OffsetDateTime::parse(t,&time::format_description::well_known::Rfc3339).map_err(|_|fail())?.unix_timestamp_nanos();keyed.push((t,id,row));}
 keyed.sort_by_key(|(t,id,_)|(*t,*id));d.rows=keyed.into_iter().map(|(_,_,r)|r).collect();let logs=d.rows.iter().map(|r|r["qc"].clone()).collect::<Vec<_>>();
 d.combined=score(&logs)?;d.rounds=logs.iter().map(|q|score(std::slice::from_ref(q))).collect::<laravel::Result<_>>()?;d.count=logs.len();
 // Native uses sets then Unicode-sorted supplier/plate labels; owner takes precedence.
 d.suppliers.sort();d.suppliers.dedup();d.plates.sort();d.plates.dedup();Ok(())
}
#[cfg(test)]mod tests{use super::*;
 #[test]fn native_golden(){let cases:Value=serde_json::from_str(include_str!("../../../../tests/fixtures/qc_giling_score_v1.json")).unwrap();for case in cases.as_array().unwrap(){let actual=serde_json::to_value(score(case["logs"].as_array().unwrap()).unwrap()).unwrap();assert_eq!(actual,case["expected"],"case {}",case["name"]);}}
 #[test]fn rejects_numeric_corruption(){assert!(score(&[json!({"kadar_air":"NaN"})]).is_err());assert!(score(&[json!({"kadar_air":"1.234"})]).is_err());}
}
