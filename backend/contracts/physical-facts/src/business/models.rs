use serde::{Deserialize, Serialize};

pub const CONTRACT: &str = "hmu.flow.physical.v1-draft.1";
fn required_option<'de, D, T>(d: D) -> Result<Option<T>, D::Error>
where
    D: serde::Deserializer<'de>,
    T: Deserialize<'de>,
{
    Option::<T>::deserialize(d)
}

pub const MAX_G: u64 = 99_999_999_999_999;

/// Mengharuskan map pada batas JSON tanpa buffering ke Value. Ini menjaga token
/// integer dan duplicate-key detection pada decoder turunan.
fn read_object<'de, D, T>(d: D) -> Result<T, D::Error>
where
    D: serde::Deserializer<'de>,
    T: Deserialize<'de>,
{
    struct ObjectVisitor<T>(std::marker::PhantomData<T>);
    impl<'de, T: Deserialize<'de>> serde::de::Visitor<'de> for ObjectVisitor<T> {
        type Value = T;
        fn expecting(&self, f: &mut std::fmt::Formatter) -> std::fmt::Result {
            f.write_str("a JSON object")
        }
        fn visit_map<M: serde::de::MapAccess<'de>>(self, map: M) -> Result<T, M::Error> {
            T::deserialize(serde::de::value::MapAccessDeserializer::new(map))
        }
    }
    d.deserialize_map(ObjectVisitor(std::marker::PhantomData))
}

// Satu deklarasi field menghasilkan model publik dan helper deserialize privat.
// Tidak ada inherent deserialize publik yang dapat melewati read_object.
macro_rules! contract_object {
    (pub struct $name:ident { $( $(#[$attr:meta])* pub $field:ident : $ty:ty ),* $(,)? }) => {
        #[derive(Clone, Debug, PartialEq, Eq, Serialize)]
        pub struct $name { $( $(#[$attr])* pub $field: $ty, )* }
        impl<'de> Deserialize<'de> for $name {
            fn deserialize<D: serde::Deserializer<'de>>(d: D) -> Result<Self,D::Error> {
                #[derive(Deserialize)]
                #[serde(deny_unknown_fields)]
                struct Fields { $( $(#[$attr])* $field: $ty, )* }
                let f: Fields = read_object(d)?;
                Ok(Self { $( $field: f.$field, )* })
            }
        }
    };
}

contract_object! {
    pub struct Scope {
    /// Namespace milik pemilik fakta, bukan ID perusahaan yang disamakan antarapp.
    pub issuer_instance: String,
    pub company_ref: String,
    pub room_ref: String,
    }
}
contract_object! {
    pub struct EntityRef {
    pub namespace: String,
    pub instance: String,
    pub key: String,
    }
}
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub enum Actor {
    Human {
        subject: EntityRef,
    },
    Service {
        subject: EntityRef,
    },
    /// Hanya catatan historis tanpa aktor yang dapat dipastikan.
    LegacyUnknown {},
}

impl<'de> Deserialize<'de> for Actor {
    fn deserialize<D: serde::Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        #[derive(Deserialize)]
        #[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
        enum Fields {
            Human { subject: EntityRef },
            Service { subject: EntityRef },
            LegacyUnknown {},
        }
        Ok(match read_object::<D, Fields>(d)? {
            Fields::Human { subject } => Self::Human { subject },
            Fields::Service { subject } => Self::Service { subject },
            Fields::LegacyUnknown {} => Self::LegacyUnknown {},
        })
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Stage {
    Open,
    Provisional,
    Final,
}
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Family {
    Incoming,
}
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum Mode {
    TwoReading,
    Partai,
}
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum ObservationRole {
    First,
    Second,
    Partai,
}
contract_object! {
    pub struct Observation {
    pub id: String,
    pub role: ObservationRole,
    /// Gram dari bacaan tersimpan Numeric(14,3), bukan pembulatan ulang alat.
    pub mass_g: u64,
    /// Null dipertahankan untuk waktu sistem historis yang memang tidak ada.
    #[serde(deserialize_with = "required_option")]
    pub recorded_at_ms: Option<i64>,
    pub actor: Actor,
    }
}
contract_object! {
    pub struct ResultSnapshot {
    /// Semua kolom resmi disalin masing-masing. Jangan hitung ulang dari kolom
    /// yang sudah dibulatkan: 10000,13,9988 adalah tuple sah.
    pub bridge_net_g: u64,
    pub tare_total_g: u64,
    pub goods_net_g: u64,
    #[serde(deserialize_with = "required_option")]
    pub reference_g: Option<u64>,
    #[serde(deserialize_with = "required_option")]
    pub difference_g: Option<i64>,
    pub calculation_ref: String,
    }
}
contract_object! {
    pub struct PhysicalFact {
    pub contract: String,
    pub family: Family,
    pub scope: Scope,
    pub ticket: EntityRef,
    /// Nomor resmi yang sudah disimpan pemilik. Modul ini tidak menjatah nomor.
    pub ticket_number: String,
    /// Null untuk siklus historis yang belum memiliki pemetaan otoritatif.
    #[serde(deserialize_with = "required_option")]
    pub physical_cycle_ref: Option<String>,
    pub event_id: String,
    pub version: String,
    pub sequence: u64,
    #[serde(deserialize_with = "required_option")]
    pub predecessor: Option<String>,
    pub published_at_ms: i64,
    pub actor: Actor,
    pub stage: Stage,
    pub mode: Mode,
    pub observations: Vec<Observation>,
    /// Dua kali: first lalu second. Partai: baris yang dipakai, bukan dedup bobot.
    pub selected_observation_ids: Vec<String>,
    #[serde(deserialize_with = "required_option")]
    pub result: Option<ResultSnapshot>,
    #[serde(deserialize_with = "required_option")]
    pub correction_reason: Option<String>,
    }
}

macro_rules! string_enum_decode {
    ($name:ident { $($wire:literal => $variant:ident),+ $(,)? }) => {
        impl<'de> Deserialize<'de> for $name {
            fn deserialize<D: serde::Deserializer<'de>>(d:D) -> Result<Self,D::Error> {
                let value=String::deserialize(d)?;
                match value.as_str() {
                    $( $wire => Ok(Self::$variant), )*
                    _ => Err(<D::Error as serde::de::Error>::unknown_variant(&value,&[$($wire),*])),
                }
            }
        }
    };
}
string_enum_decode!(Stage {"open"=>Open,"provisional"=>Provisional,"final"=>Final});
string_enum_decode!(Family {"incoming"=>Incoming});
string_enum_decode!(Mode {"two_reading"=>TwoReading,"partai"=>Partai});
string_enum_decode!(ObservationRole {"first"=>First,"second"=>Second,"partai"=>Partai});
