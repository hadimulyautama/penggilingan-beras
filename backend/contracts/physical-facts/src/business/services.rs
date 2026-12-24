use super::models::*;
use std::collections::BTreeSet;

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Error {
    UnsupportedContract,
    InvalidIdentity,
    InvalidSequence,
    InvalidObservation,
    InvalidStage,
    InvalidResult,
    ScopeMismatch,
    ImmutableConflict,
    VersionReuse,
    Stale,
    MissingPredecessor,
    IdentityChanged,
    ObservationChanged,
    ReasonRequired,
    CorrectionActorRequired,
}
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Decision {
    /// Bukan ACK transport, penerimaan, verifikasi, persetujuan atau mutasi stok.
    Advance,
    Replay,
    /// Versi fisik sah sesudah final; keputusan bisnis PadiFlow tetap terpisah.
    CorrectionCandidate,
}
fn edge_space(c: char) -> bool {
    matches!(
        c,
        ' ' | '\u{a0}' | '\u{1680}' | '\u{2000}'
            ..='\u{200a}' | '\u{2028}' | '\u{2029}' | '\u{202f}' | '\u{205f}' | '\u{3000}'
    )
}
fn control(c: char) -> bool {
    matches!(c, '\u{0}'..='\u{1f}' | '\u{7f}'..='\u{9f}')
}
fn token(s: &str) -> bool {
    !s.is_empty()
        && s.chars().count() <= 160
        && s.trim_matches(edge_space) == s
        && !s.chars().any(control)
}
fn entity(r: &EntityRef) -> bool {
    token(&r.namespace) && token(&r.instance) && token(&r.key)
}
fn actor(a: &Actor) -> bool {
    match a {
        Actor::Human { subject } | Actor::Service { subject } => entity(subject),
        Actor::LegacyUnknown {} => true,
    }
}
pub fn validate(f: &PhysicalFact) -> Result<(), Error> {
    if f.contract != CONTRACT {
        return Err(Error::UnsupportedContract);
    }
    if !token(&f.scope.issuer_instance)
        || !token(&f.scope.company_ref)
        || !token(&f.scope.room_ref)
        || !entity(&f.ticket)
        || f.ticket.namespace != "teraflow.ticket"
        || f.ticket.instance != f.scope.issuer_instance
        || !token(&f.ticket_number)
        || !token(&f.event_id)
        || !token(&f.version)
        || !actor(&f.actor)
        || f.physical_cycle_ref.as_ref().is_some_and(|x| !token(x))
        || f.correction_reason.as_ref().is_some_and(|x| !token(x))
        || f.published_at_ms <= 0
    {
        return Err(Error::InvalidIdentity);
    }
    if f.sequence == 0
        || (f.sequence == 1) != f.predecessor.is_none()
        || f.predecessor
            .as_ref()
            .is_some_and(|x| !token(x) || x == &f.version)
    {
        return Err(Error::InvalidSequence);
    }
    let mut ids = BTreeSet::new();
    for o in &f.observations {
        if !token(&o.id)
            || !ids.insert(&o.id)
            || o.mass_g == 0
            || o.mass_g > MAX_G
            || !actor(&o.actor)
            || o.recorded_at_ms.is_some_and(|x| x <= 0)
        {
            return Err(Error::InvalidObservation);
        }
    }
    if ids.is_empty() || f.selected_observation_ids.is_empty() {
        return Err(Error::InvalidObservation);
    }
    let mut selected = BTreeSet::new();
    let mut roles = Vec::new();
    for id in &f.selected_observation_ids {
        if !selected.insert(id) {
            return Err(Error::InvalidObservation);
        }
        let o = f
            .observations
            .iter()
            .find(|o| &o.id == id)
            .ok_or(Error::InvalidObservation)?;
        roles.push(&o.role);
    }
    match f.mode {
        Mode::TwoReading => {
            if f.observations
                .iter()
                .any(|o| o.role == ObservationRole::Partai)
                || !matches!(
                    roles.as_slice(),
                    [ObservationRole::First] | [ObservationRole::First, ObservationRole::Second]
                )
            {
                return Err(Error::InvalidObservation);
            }
            if f.stage != Stage::Open && roles.len() != 2 {
                return Err(Error::InvalidStage);
            }
            if f.stage == Stage::Open && roles.len() != 1 {
                return Err(Error::InvalidStage);
            }
        }
        Mode::Partai => {
            if f.observations
                .iter()
                .any(|o| o.role != ObservationRole::Partai)
            {
                return Err(Error::InvalidObservation);
            }
        }
    }
    if (f.stage == Stage::Open && f.result.is_some())
        || (f.stage == Stage::Final && f.result.is_none())
    {
        return Err(Error::InvalidStage);
    }
    if let Some(r) = &f.result {
        if [r.bridge_net_g, r.tare_total_g, r.goods_net_g]
            .iter()
            .any(|n| *n > MAX_G)
            || r.reference_g.is_some_and(|n| n == 0 || n > MAX_G)
            || r.reference_g.is_some() != r.difference_g.is_some()
            || r.difference_g.is_some_and(|n| n.unsigned_abs() > MAX_G)
            || !token(&r.calculation_ref)
        {
            return Err(Error::InvalidResult);
        }
        // Tidak ada persamaan dari angka turunan yang sudah dibulatkan.
        // Pembuktian formula/sumber tetap tugas writer kanonis TeraFlow.
    }
    Ok(())
}
fn same_feed(a: &PhysicalFact, b: &PhysicalFact) -> bool {
    a.scope == b.scope && a.ticket == b.ticket
}
/// Journal adalah input domain dari port terpercaya kelak; ini bukan repository
/// durable, otorisasi, transaksi, lease worker, atau simulator penerimaan produksi.
pub fn assess(
    expected_scope: &Scope,
    journal: &[PhysicalFact],
    next: &PhysicalFact,
) -> Result<Decision, Error> {
    validate(next)?;
    if &next.scope != expected_scope {
        return Err(Error::ScopeMismatch);
    }
    // ID event milik instance penerbit; isi/tenant/tiket tidak boleh berganti.
    if let Some(old) = journal.iter().find(|e| {
        e.scope.issuer_instance == next.scope.issuer_instance && e.event_id == next.event_id
    }) {
        return if old == next {
            Ok(Decision::Replay)
        } else {
            Err(Error::ImmutableConflict)
        };
    }
    if journal
        .iter()
        .any(|e| same_feed(e, next) && e.version == next.version)
    {
        return Err(Error::VersionReuse);
    }
    // Koreksi baru memerlukan aktor yang dapat dipastikan. Receipt lama yang
    // benar-benar identik telah ditangani di atas, bukan diberi aktor rekaan.
    if next.correction_reason.is_some() && matches!(next.actor, Actor::LegacyUnknown {}) {
        return Err(Error::CorrectionActorRequired);
    }
    let head = journal
        .iter()
        .filter(|e| same_feed(e, next))
        .max_by_key(|e| e.sequence);
    let Some(head) = head else {
        return if next.sequence == 1 {
            Ok(Decision::Advance)
        } else {
            Err(Error::MissingPredecessor)
        };
    };
    if next.sequence <= head.sequence {
        return Err(Error::Stale);
    }
    if head.sequence.checked_add(1) != Some(next.sequence)
        || next.predecessor.as_ref() != Some(&head.version)
    {
        return Err(Error::MissingPredecessor);
    }
    if next.ticket_number != head.ticket_number
        || next.physical_cycle_ref != head.physical_cycle_ref
        || next.mode != head.mode
    {
        return Err(Error::IdentityChanged);
    }
    for old in &head.observations {
        if next.observations.iter().find(|o| o.id == old.id) != Some(old) {
            return Err(Error::ObservationChanged);
        }
    }
    // Reopen tidak menghapus fakta bahwa feed pernah final. Semua pengganti
    // sesudah final tetap koreksi, walaupun head saat ini provisional.
    let has_prior_final = journal
        .iter()
        .any(|e| same_feed(e, next) && e.stage == Stage::Final);
    if has_prior_final {
        if next.correction_reason.is_none() {
            return Err(Error::ReasonRequired);
        }
        return Ok(Decision::CorrectionCandidate);
    }
    if head.stage == Stage::Provisional && next.stage == Stage::Open {
        return Err(Error::InvalidStage);
    }
    Ok(Decision::Advance)
}
