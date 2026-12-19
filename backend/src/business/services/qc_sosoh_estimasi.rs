//! Exact read-only projection of the source-locked Native QC estimator.
//! Integer allocation uses decimal weights of the same IEEE-754 durations;
//! missing totals and missing lab fields remain absent, never invented zero.
use num_bigint::BigInt;
use num_traits::{One,Signed,ToPrimitive,Zero};
use serde::{Deserialize,Serialize};
use std::collections::{BTreeMap,HashMap,HashSet};
use time::{OffsetDateTime,format_description::well_known::Rfc3339};
pub const SOURCE:&str="3a72ceef7bebbfa4a3f71d7681de791d2ba477c2777e07605e466fc78c200904";
const WORK_LIMIT:usize=5_000_000;
const FIELDS:[&str;5]=["kadar_air","broken_persen","md","transparant","whiteness"];
const DEFAULTS:[(&str,&str);5]=[("premium","Premium"),("medsuper","Medium Super"),("medium","Medium"),("sayur","Ekonomis"),("beras_b","Beras B")];
#[derive(Debug)]pub enum Error{Invalid,Limit}
type Result<T>=std::result::Result<T,Error>;
#[derive(Deserialize)]#[serde(deny_unknown_fields)]pub struct Input{
 pub contract:u8,pub source:String,pub process_id:i64,pub kode:String,
 pub mulai:Option<String>,pub sampai:String,pub catalog:Vec<(String,String)>,
 pub samples:Vec<Sample>,pub outputs:Vec<Output>,pub pauses:Vec<(String,String)>,
}
#[derive(Clone,Deserialize)]#[serde(deny_unknown_fields)]pub struct Sample{
 pub id:i64,pub jenis:String,pub waktu:String,pub cancelled:bool,pub has_result:bool,
 pub lab:[Option<String>;5],
}
#[derive(Deserialize)]#[serde(deny_unknown_fields)]pub struct Output{pub jenis:String,pub waktu:String,pub kg:String}
#[derive(Serialize)]pub struct Average{pub component:&'static str,pub value:String,pub count:usize}
#[derive(Serialize)]pub struct Session{
 pub nomor:usize,pub jenis:String,pub sample_ids:Vec<i64>,
 pub teramati_mulai:String,pub teramati_sampai:String,pub estimasi_mulai:String,pub estimasi_sampai:String,
 pub durasi_detik:f64,pub berat_estimasi_kg:Option<String>,pub rata:Vec<Average>,
 pub batas_awal:Option<(String,String)>,pub batas_akhir:Option<(String,String)>,
}
#[derive(Serialize)]pub struct Total{pub jenis:String,pub berat_kg:Option<String>,pub sesi:Vec<usize>,pub belum_dipetakan_kg:String}
#[derive(Serialize)]pub struct Allocation{pub id:i64,pub sesi:usize,pub berat_estimasi_kg:String,pub estimasi_mulai:String,pub estimasi_sampai:String}
#[derive(Serialize)]pub struct Projection{pub sesi:Vec<Session>,pub hasil:Vec<Total>,pub alokasi:Vec<Allocation>,pub belum_dipetakan:Vec<i64>,pub catatan:Vec<String>}
fn stamp(s:&str)->Result<i64>{let d=OffsetDateTime::parse(s,&Rfc3339).map_err(|_|Error::Invalid)?;let n=d.unix_timestamp_nanos();if n%1000!=0{return Err(Error::Invalid)}i64::try_from(n/1000).map_err(|_|Error::Invalid)}
fn date(n:i64)->Result<String>{OffsetDateTime::from_unix_timestamp_nanos(n as i128*1000).map_err(|_|Error::Invalid)?.format(&Rfc3339).map_err(|_|Error::Invalid)}
fn power(n:usize)->Result<BigInt>{if n>400{return Err(Error::Limit)}Ok(BigInt::from(10).pow(n as u32))}
fn decimal(s:&str)->Result<(BigInt,i32)>{
 if s.len()>128||s.is_empty()||s.trim()!=s{return Err(Error::Invalid)}
 let mut parts=s.split(['e','E']);let m=parts.next().ok_or(Error::Invalid)?;let exp=parts.next().map(|v|v.parse::<i32>().map_err(|_|Error::Invalid)).transpose()?.unwrap_or(0);if parts.next().is_some()||!(-350..=350).contains(&exp){return Err(Error::Invalid)}
 let sign=if m.starts_with('-'){-1}else{1};let m=m.strip_prefix(['-','+']).unwrap_or(m);let mut digits=String::new();let mut dot=false;let mut scale=0i32;
 for c in m.chars(){if c=='.'&&!dot{dot=true}else if c.is_ascii_digit(){digits.push(c);if dot{scale+=1}}else{return Err(Error::Invalid)}}
 if digits.is_empty(){return Err(Error::Invalid)}let n=BigInt::parse_bytes(digits.as_bytes(),10).ok_or(Error::Invalid)?*sign;Ok((n,scale-exp))
}
fn quantize_cents(s:&str,half_up:bool)->Result<BigInt>{
 let (n,scale)=decimal(s)?;if scale<=2{return Ok(n*power((2-scale) as usize)?)}let divisor=power((scale-2) as usize)?;round_ratio(n,divisor,half_up)
}
fn round_ratio(n:BigInt,d:BigInt,half_up:bool)->Result<BigInt>{
 if d<=BigInt::zero(){return Err(Error::Invalid)}let sign=n.signum();let a=n.abs();let q=&a/&d;let rem=&a%&d;let twice=rem*2;let add=twice>d||(twice==d&&(half_up||(&q%2u8)==BigInt::one()));Ok((q+if add{BigInt::one()}else{BigInt::zero()})*sign)
}
fn kg(c:&BigInt)->String{let a=c.abs();let sign=if c.is_negative(){"-"}else{""};format!("{sign}{}.{:02}",&a/100u8,(&a%100u8).to_u8().expect("remainder"))}
fn proportional(units:&BigInt,weights:&[f64])->Result<Vec<BigInt>>{
 if units.is_negative()||weights.iter().any(|x|!x.is_finite()||*x<0.){return Err(Error::Invalid)}
 let values=weights.iter().map(|v|decimal(&v.to_string())).collect::<Result<Vec<_>>>()?;let scale=values.iter().map(|(_,s)|*s).max().unwrap_or(0);
 let values=values.into_iter().map(|(n,s)|Ok(n*power((scale-s) as usize)?)).collect::<Result<Vec<_>>>()?;let sum:BigInt=values.iter().sum();if sum.is_zero(){return Ok(vec![BigInt::zero();weights.len()])}
 let shares=values.iter().map(|w|units*w).collect::<Vec<_>>();let mut result=shares.iter().map(|n|n/&sum).collect::<Vec<_>>();let remainder=units-result.iter().sum::<BigInt>();let count=remainder.to_usize().ok_or(Error::Invalid)?;if count>result.len(){return Err(Error::Invalid)}
 let mut order=(0..result.len()).collect::<Vec<_>>();order.sort_by(|a,b|(&shares[*b]%&sum).cmp(&(&shares[*a]%&sum)).then(a.cmp(b)));for i in order.into_iter().take(count){result[i]+=1u8}Ok(result)
}
// CPython timedelta.total_seconds correctly rounds the integer microseconds
// ratio once. Converting a large integer to f64 before division can round twice.
fn seconds(n:i64)->f64{
 if n==0{return 0.}let a=n.unsigned_abs() as u128;let mut exponent=(127-a.leading_zeros() as i32)-19;
 if if exponent>=0{a<(1_000_000u128<<exponent)}else{(a<<(-exponent))<1_000_000}{exponent-=1}
 let scaled=a<<(52-exponent);let mut significand=scaled/1_000_000;let rest=scaled%1_000_000;
 if rest*2>1_000_000||(rest*2==1_000_000&&significand%2!=0){significand+=1}
 if significand==(1u128<<53){significand>>=1;exponent+=1}
 let sign=if n<0{1u64<<63}else{0};f64::from_bits(sign|(((exponent+1023) as u64)<<52)|((significand as u64)-(1u64<<52)))
}
fn active(start:i64,end:i64,pauses:&[(i64,i64)])->f64{
 let mut intervals=pauses.iter().filter(|(a,b)|*a<end&&*b>start).map(|(a,b)|(start.max(*a),end.min(*b))).collect::<Vec<_>>();intervals.sort();let (mut withheld,mut edge)=(0f64,start);
 for (a,b) in intervals{let a=a.max(edge);if b>a{withheld+=seconds(b-a);edge=b}}
 ((seconds(end-start))-withheld).max(0.)
}
fn midpoint(a:i64,b:i64)->Result<i64>{let n=b.checked_sub(a).ok_or(Error::Invalid)?;if n<0{return Err(Error::Invalid)}let q=n/2;let half=q+if n%2!=0&&q%2!=0{1}else{0};a.checked_add(half).ok_or(Error::Invalid)}
fn average(qs:&[&Sample])->Result<Vec<Average>>{
 let mut result=vec![];for (i,key) in FIELDS.iter().enumerate(){let mut sum=BigInt::zero();let mut count=0usize;
  for q in qs{if q.has_result{if let Some(s)=&q.lab[i]{let (n,scale)=decimal(s)?;if scale>2||scale<0{return Err(Error::Invalid)}sum+=n*power((2-scale) as usize)?;count+=1}}}
  if count>0{let d=BigInt::from(count);let max=if i<2{BigInt::from(10000u32)}else{BigInt::from(999999999999u64)};if sum.is_negative()||sum>&max*&d{return Err(Error::Invalid)}let value=round_ratio(sum,d,true)?;result.push(Average{component:key,value:kg(&value),count})}
 }Ok(result)
}
struct WorkSession{kind:String,qs:Vec<usize>,a:i64,b:i64,weight:Option<BigInt>}
pub fn calculate(input:Input)->Result<Projection>{
 if input.contract!=1||input.source!=SOURCE||input.process_id<=0||input.kode.is_empty()||input.kode.len()>200||input.catalog.len()>2048{return Err(Error::Invalid)}
 let cutoff=stamp(&input.sampai)?;let began=input.mulai.as_deref().map(stamp).transpose()?;let pauses=input.pauses.iter().map(|(a,b)|Ok((stamp(a)?,stamp(b)?))).collect::<Result<Vec<_>>>()?;
 let mut qs=input.samples.iter().filter(|q|!q.cancelled).map(|q|Ok((stamp(&q.waktu)?,q))).collect::<Result<Vec<_>>>()?;qs.sort_by_key(|(t,q)|(*t,q.id));let mut ids=HashSet::new();for (_,q) in &qs{if q.id<=0||!ids.insert(q.id)||q.jenis.len()>64{return Err(Error::Invalid)}}
 if qs.len().saturating_add(input.outputs.len()).saturating_mul(pauses.len().max(1))>WORK_LIMIT{return Err(Error::Limit)}
 let catalog=input.catalog.iter().cloned().collect::<HashMap<_,_>>();if catalog.len()!=input.catalog.len()||catalog.iter().any(|(k,v)|k.len()>64||v.len()>256){return Err(Error::Invalid)}
 let mut labels=DEFAULTS.iter().map(|(k,v)|(k.to_string(),v.to_string())).collect::<Vec<_>>();
 for kind in qs.iter().map(|(_,q)|&q.jenis).chain(input.outputs.iter().map(|o|&o.jenis)){
  if DEFAULTS[..4].iter().any(|(k,_)|*k==kind)||catalog.contains_key(kind)||kind.starts_with("spek_"){
   let name=catalog.get(kind).filter(|s|!s.is_empty()).cloned().unwrap_or_else(||DEFAULTS.iter().find(|(k,_)|*k==kind).map(|(_,v)|v.to_string()).unwrap_or_else(||kind.clone()));
   if let Some(pair)=labels.iter_mut().find(|(k,_)|k==kind){pair.1=name}else{labels.push((kind.clone(),name))}
  }
 }
 let mut sessions:Vec<WorkSession>=vec![];let mut sorted_pauses=pauses.clone();sorted_pauses.sort();
 for (i,(t,q)) in qs.iter().enumerate(){let split=sessions.last().map(|s|{let previous=qs[*s.qs.last().expect("sample")].0;sorted_pauses.iter().rev().any(|(a,b)|previous<*a&&a<b&&*b<=*t)}).unwrap_or(false);
  if sessions.last().map_or(true,|s|s.kind!=q.jenis||split){sessions.push(WorkSession{kind:q.jenis.clone(),qs:vec![],a:*t,b:cutoff,weight:None})}sessions.last_mut().expect("session").qs.push(i);
 }
 for i in 0..sessions.len(){sessions[i].b=if i+1<sessions.len(){sessions[i+1].a}else{cutoff}}
 let mut totals:HashMap<String,BigInt>=HashMap::new();let mut groups:BTreeMap<(String,i64),BigInt>=BTreeMap::new();
 for o in &input.outputs{if labels.iter().any(|(k,_)|*k==o.jenis){let cents=quantize_cents(&o.kg,false)?;*totals.entry(o.jenis.clone()).or_default()+=&cents;*groups.entry((o.jenis.clone(),stamp(&o.waktu)?)).or_default()+=cents}}
 let effort=sessions.len().saturating_mul(groups.len()).saturating_mul(pauses.len().max(1));if effort>WORK_LIMIT{return Err(Error::Limit)}
 let mut recap=vec![];let mut allocations=vec![];let mut notes=vec![];
 for (kind,label) in labels{
  let indices=sessions.iter().enumerate().filter_map(|(i,s)|if s.kind==kind{Some(i)}else{None}).collect::<Vec<_>>();let mut previous=began.or_else(||qs.first().map(|q|q.0));
  for ((_,t),cents) in groups.range((kind.clone(),i64::MIN)..=(kind.clone(),i64::MAX)){let prev=previous.unwrap_or(*t);let weights=indices.iter().map(|i|{let s=&sessions[*i];let a=prev.max(s.a);let b=(*t).min(s.b);if a<b{active(a,b,&pauses)}else{0.}}).collect::<Vec<_>>();
   if weights.iter().sum::<f64>()!=0.{let shares=proportional(&cents.abs(),&weights)?;for (i,part) in indices.iter().zip(shares){let s=&mut sessions[*i];if !part.is_zero()||(cents.is_zero()&&s.weight.is_some()){let signed=if cents.is_negative(){-part}else{part};*s.weight.get_or_insert_with(BigInt::zero)+=signed}}}previous=Some(prev.max(*t));
  }
  let total=totals.get(&kind).cloned().unwrap_or_default();if indices.is_empty()&&total.is_zero(){continue}
  let assigned:BigInt=indices.iter().filter_map(|i|sessions[*i].weight.as_ref()).sum();let missing=&total-assigned;
  recap.push(Total{jenis:kind.clone(),berat_kg:totals.get(&kind).map(kg),sesi:indices.iter().map(|i|i+1).collect(),belum_dipetakan_kg:kg(&missing)});
  if indices.is_empty(){notes.push(format!("{label}: hasil timbang ada, tetapi belum ada sampel untuk mengestimasi waktu garapannya."));continue}
  for i in indices{let s=&sessions[i];if let Some(cents)=&s.weight{let mut bounds=vec![s.a];for pair in s.qs.windows(2){bounds.push(midpoint(qs[pair[0]].0,qs[pair[1]].0)?)}bounds.push(s.b);let weights=bounds.windows(2).map(|p|active(p[0],p[1],&pauses)).collect::<Vec<_>>();let parts=proportional(&cents.abs(),&if weights.iter().sum::<f64>()!=0.{weights}else{vec![1.;s.qs.len()]})?;
   for (j,(qi,part)) in s.qs.iter().zip(parts).enumerate(){allocations.push(Allocation{id:qs[*qi].1.id,sesi:i+1,berat_estimasi_kg:kg(&if cents.is_negative(){-part}else{part}),estimasi_mulai:date(bounds[j])?,estimasi_sampai:date(bounds[j+1])?})}
  }}
  if !missing.is_zero(){notes.push(format!("{label}: {} kg belum dapat dipetakan; belum ada durasi QC yang sesuai dalam rentang pencatatannya.",kg(&missing)))}
 }
 let mapped=allocations.iter().map(|a|a.id).collect::<HashSet<_>>();let unmapped=qs.iter().filter_map(|(_,q)|if !mapped.contains(&q.id){Some(q.id)}else{None}).collect();let mut result=vec![];
 for (i,s) in sessions.iter().enumerate(){let refs=s.qs.iter().map(|q|qs[*q].1).collect::<Vec<_>>();let first=qs[s.qs[0]].0;let last=qs[*s.qs.last().expect("sample")].0;result.push(Session{nomor:i+1,jenis:s.kind.clone(),sample_ids:refs.iter().map(|q|q.id).collect(),teramati_mulai:date(first)?,teramati_sampai:date(last)?,estimasi_mulai:date(s.a)?,estimasi_sampai:date(s.b)?,durasi_detik:active(s.a,s.b,&pauses),berat_estimasi_kg:s.weight.as_ref().map(kg),rata:average(&refs)?,batas_awal:if i>0{Some((date(qs[*sessions[i-1].qs.last().expect("sample")].0)?,date(first)?))}else{None},batas_akhir:if i+1<sessions.len(){Some((date(last)?,date(sessions[i+1].a)?))}else{None}})}
 Ok(Projection{sesi:result,hasil:recap,alokasi:allocations,belum_dipetakan:unmapped,catatan:notes})
}

#[cfg(test)]
mod estimation_tests {
 use super::*;
 #[test] fn midpoint_preserves_microsecond_ties_even(){
  assert_eq!(midpoint(0,1).unwrap(),0);assert_eq!(midpoint(0,3).unwrap(),2);assert_eq!(midpoint(0,5).unwrap(),2);assert_eq!(midpoint(0,7).unwrap(),4);
 }
 #[test] fn output_half_even_and_lab_half_up_remain_distinct(){
  assert_eq!(quantize_cents("1.005",false).unwrap(),BigInt::from(100));
  assert_eq!(quantize_cents("1.015",false).unwrap(),BigInt::from(102));
  assert_eq!(quantize_cents("-1.005",false).unwrap(),BigInt::from(-100));
  assert_eq!(round_ratio(BigInt::from(201),BigInt::from(2),true).unwrap(),BigInt::from(101));
 }
 #[test] fn largest_remainder_tie_goes_to_earlier_sample(){
  assert_eq!(proportional(&BigInt::from(101),&[1.,1.,1.]).unwrap(),vec![34.into(),34.into(),33.into()]);
  assert_eq!(proportional(&BigInt::from(1),&[0.,0.]).unwrap(),vec![0.into(),0.into()]);
 }
 #[test] fn absent_lab_is_not_zero_and_zero_is_counted(){
  let q=Sample{id:1,jenis:"premium".into(),waktu:"2026-01-01T00:00:00Z".into(),cancelled:false,has_result:true,lab:[Some("0.00".into()),None,Some("101.00".into()),None,None]};
  let a=average(&[&q]).unwrap();assert_eq!(a.len(),2);assert_eq!(a[0].component,"kadar_air");assert_eq!(a[0].value,"0.00");assert_eq!(a[0].count,1);assert_eq!(a[1].value,"101.00");
 }
 #[test] fn decimal_limits_reject_nonfinite_and_extreme_exponents(){
  for v in ["NaN","Infinity","1e-2147483648","1e351",""]{assert!(decimal(v).is_err());}
 }
 #[test] fn empty_projection_has_no_invented_totals(){
  let i=Input{contract:1,source:SOURCE.into(),process_id:1,kode:"SYNTH-QC".into(),mulai:None,sampai:"2026-01-01T00:00:00Z".into(),catalog:vec![],samples:vec![],outputs:vec![],pauses:vec![]};
  let v=calculate(i).unwrap();assert!(v.sesi.is_empty()&&v.hasil.is_empty()&&v.alokasi.is_empty()&&v.catatan.is_empty());
 }
}
