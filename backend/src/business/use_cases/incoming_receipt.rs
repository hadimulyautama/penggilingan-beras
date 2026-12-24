//! Pure PadiFlow receiving decisions, not an endpoint, auth implementation or writer.
//! The host must validate the ONE owner contract before adapting to Fact<S>.
//! No serde/wire format, HTTP, SQL, credentials, physical calculation or stock posting.
use std::collections::BTreeSet;

#[path = "../services/incoming_physical.rs"]
pub mod owner_adapter;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SourceKey {
    pub namespace: String,
    pub instance: String,
    pub company: String,
    pub room: String,
    pub ticket: String,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Binding {
    pub local_company: String,
    pub pair: String,
    pub source: SourceKey,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Actor {
    Human(String),
    Service(String),
    LegacyUnknown,
}

/// Supplied by the admitted host, never deserialized from a request body here.
/// This pure module does not authenticate or issue an entitlement.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct HostContext {
    pub local_company: String,
    pub pair: String,
    pub source_scope: SourceKey,
    pub actor: Actor,
    pub allowed: bool,
    pub actor_active: bool,
    pub received_at_ms: i64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Stage {
    Open,
    Provisional,
    Final,
}

/// Internal adapter input only. S is the complete, owner-validated immutable
/// snapshot, including source actor/observations/results. Never recalculate S.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Fact<S> {
    pub source: SourceKey,
    pub event: String,
    pub version: String,
    pub sequence: u64,
    pub predecessor: Option<String>,
    pub stage: Stage,
    pub correction_reason: Option<String>,
    pub snapshot: S,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Receipt<S> {
    pub binding: Binding,
    pub fact: Fact<S>,
    pub received_by: Actor,
    pub received_at_ms: i64,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Reject {
    InvalidIdentity,
    Denied,
    ActorRevoked,
    InvalidActor,
    ScopeMismatch,
    EventConflict,
    VersionConflict,
    Stale,
    MissingPredecessor,
    CorruptHistory,
    GenerationChanged,
}

/// A transport receipt never grants approval to receive goods or post stock.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Decision<S> {
    Record(PreparedChange<S>),
    Replay {
        receipt: Receipt<S>,
        current: Fact<S>,
    },
}

/// Exact expected generation must be fenced by the canonical transaction later.
/// The in-memory commit below is a specification/CAS model, not PostgreSQL proof.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct PreparedChange<S> {
    binding: Binding,
    expected_generation: usize,
    expected_current: Option<Fact<S>>,
    receipt: Receipt<S>,
}
impl<S> PreparedChange<S> {
    pub fn expected_generation(&self) -> usize {
        self.expected_generation
    }
    pub fn receipt(&self) -> &Receipt<S> {
        &self.receipt
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Receiver<S> {
    binding: Binding,
    receipts: Vec<Receipt<S>>,
}

fn text_valid(s: &str) -> bool {
    !s.is_empty() && s.trim() == s && !s.chars().any(char::is_control)
}
fn key_valid(s: &SourceKey) -> bool {
    [&s.namespace, &s.instance, &s.company, &s.room, &s.ticket]
        .iter()
        .all(|s| text_valid(s))
}
fn actor_valid(actor: &Actor) -> bool {
    match actor {
        Actor::Human(s) | Actor::Service(s) => text_valid(s),
        Actor::LegacyUnknown => true,
    }
}

impl<S: Clone + PartialEq + Eq> Receiver<S> {
    pub fn new(binding: Binding) -> Result<Self, Reject> {
        if !text_valid(&binding.local_company)
            || !text_valid(&binding.pair)
            || !key_valid(&binding.source)
        {
            return Err(Reject::InvalidIdentity);
        }
        Ok(Self {
            binding,
            receipts: Vec::new(),
        })
    }

    /// Rehydrate only a complete ordered, immutable journal from own storage.
    /// Reject broken chains; never fill a gap from a plate/name/date/weight.
    pub fn restore(binding: Binding, receipts: Vec<Receipt<S>>) -> Result<Self, Reject> {
        let mut receiver = Self::new(binding)?;
        let mut events = BTreeSet::new();
        let mut versions = BTreeSet::new();
        for r in receipts {
            let current = receiver.current();
            if r.binding != receiver.binding
                || r.fact.source != receiver.binding.source
                || !text_valid(&r.fact.event)
                || !text_valid(&r.fact.version)
                || !events.insert(r.fact.event.clone())
                || !versions.insert(r.fact.version.clone())
                || !actor_valid(&r.received_by)
                || r.fact.sequence != (receiver.receipts.len() as u64) + 1
                || r.fact.predecessor.as_deref() != current.map(|f| f.version.as_str())
            {
                return Err(Reject::CorruptHistory);
            }
            receiver.receipts.push(r);
        }
        Ok(receiver)
    }

    pub fn binding(&self) -> &Binding {
        &self.binding
    }

    pub fn receipts(&self) -> &[Receipt<S>] {
        &self.receipts
    }
    pub fn current(&self) -> Option<&Fact<S>> {
        self.receipts.last().map(|r| &r.fact)
    }

    pub fn plan(&self, host: &HostContext, incoming: Fact<S>) -> Result<Decision<S>, Reject> {
        // Scope and current entitlement are checked even on an exact retry.
        if !host.allowed {
            return Err(Reject::Denied);
        }
        if !host.actor_active {
            return Err(Reject::ActorRevoked);
        }
        if !actor_valid(&host.actor) || matches!(host.actor, Actor::LegacyUnknown) {
            return Err(Reject::InvalidActor);
        }
        if host.local_company != self.binding.local_company
            || host.pair != self.binding.pair
            || host.source_scope != self.binding.source
            || incoming.source != self.binding.source
        {
            return Err(Reject::ScopeMismatch);
        }
        if !key_valid(&incoming.source)
            || !text_valid(&incoming.event)
            || !text_valid(&incoming.version)
            || incoming.sequence == 0
            || incoming
                .predecessor
                .as_deref()
                .is_some_and(|v| !text_valid(v))
        {
            return Err(Reject::InvalidIdentity);
        }
        if let Some(receipt) = self
            .receipts
            .iter()
            .find(|r| r.fact.event == incoming.event)
        {
            if receipt.fact != incoming {
                return Err(Reject::EventConflict);
            }
            // An old replay returns its immutable receipt AND the latest current.
            return Ok(Decision::Replay {
                receipt: receipt.clone(),
                current: self.current().expect("receipt implies current").clone(),
            });
        }
        if self
            .receipts
            .iter()
            .any(|r| r.fact.version == incoming.version)
        {
            return Err(Reject::VersionConflict);
        }
        if let Some(current) = self.current() {
            if incoming.sequence <= current.sequence {
                return Err(Reject::Stale);
            }
            if incoming.sequence != current.sequence + 1
                || incoming.predecessor.as_deref() != Some(current.version.as_str())
            {
                return Err(Reject::MissingPredecessor);
            }
        } else if incoming.sequence != 1 || incoming.predecessor.is_some() {
            return Err(Reject::MissingPredecessor);
        }
        Ok(Decision::Record(PreparedChange {
            binding: self.binding.clone(),
            expected_generation: self.receipts.len(),
            expected_current: self.current().cloned(),
            receipt: Receipt {
                binding: self.binding.clone(),
                fact: incoming,
                received_by: host.actor.clone(),
                received_at_ms: host.received_at_ms,
            },
        }))
    }

    /// Pure reference-model commit. Actual admission/persistence must perform
    /// the same fence + append in ONE own canonical transaction. No host wired.
    pub fn commit_model(&mut self, prepared: PreparedChange<S>) -> Result<(), Reject> {
        if prepared.binding != self.binding {
            return Err(Reject::ScopeMismatch);
        }
        if prepared.expected_generation != self.receipts.len()
            || prepared.expected_current.as_ref() != self.current()
        {
            return Err(Reject::GenerationChanged);
        }
        // A different prefix can have the same length and current head.
        // Recheck immutable event/version uniqueness at the append boundary.
        if self
            .receipts
            .iter()
            .any(|r| r.fact.event == prepared.receipt.fact.event)
        {
            return Err(Reject::EventConflict);
        }
        if self
            .receipts
            .iter()
            .any(|r| r.fact.version == prepared.receipt.fact.version)
        {
            return Err(Reject::VersionConflict);
        }
        self.receipts.push(prepared.receipt);
        Ok(())
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Mode {
    Standalone,
    Integrated,
}
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum LocalIntake {
    Unrecorded,
    /// Existing own receiving receipt; does not mean final physical weight.
    Recorded {
        receipt: String,
        provisional_weight: bool,
        /// Version accepted by the own receiving decision, NOT latest transport receipt.
        source_version: Option<String>,
        /// Own unresolved review flag. A source fact/replay may never clear it.
        review_pending: bool,
    },
    ManualRecorded {
        receipt: String,
    },
}
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum PeerRead {
    /// Eligibility comes from the canonical own eligibility rules, not stage.
    Known {
        /// Full source identity; opaque version/stage are not globally unique.
        source: SourceKey,
        eligible: bool,
        stage: Stage,
        version: String,
    },
    AuthenticatedMissing,
    Unavailable,
    NotRequested,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Placement {
    Received,
    Waiting,
    Hidden,
    Unavailable,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ReadPlan {
    SkipPeer,
    UseAuthorizedPeer,
    RecoverLinkedFlow,
}
pub fn read_plan(mode: Mode, has_active_link: bool) -> ReadPlan {
    match (mode, has_active_link) {
        (Mode::Standalone, false) => ReadPlan::SkipPeer,
        (Mode::Standalone, true) => ReadPlan::RecoverLinkedFlow,
        (Mode::Integrated, _) => ReadPlan::UseAuthorizedPeer,
    }
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum NextAction {
    None,
    ExistingReceivingFlow,
    ReviewExistingReceipt,
    RecoverLinkedFlow,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Projection {
    pub placement: Placement,
    pub provisional_weight: bool,
    pub physical_final_available: bool,
    pub review_pending: bool,
    pub action: NextAction,
}

/// Projection only; no stock, QC, eligibility rewrite, UI or business approval.
/// An outage must not masquerade as Standalone, Missing or an empty queue.
pub fn project(
    mode: Mode,
    intake: &LocalIntake,
    peer: PeerRead,
    has_active_link: bool,
) -> Result<Projection, Reject> {
    if let LocalIntake::Recorded { receipt, .. } | LocalIntake::ManualRecorded { receipt } = intake
    {
        if !text_valid(receipt) {
            return Err(Reject::InvalidIdentity);
        }
    }
    // Standalone unlinked and manual receipts must ignore a stale peer cache.
    let peer = if (mode == Mode::Standalone && !has_active_link)
        || matches!(intake, LocalIntake::ManualRecorded { .. })
    {
        PeerRead::NotRequested
    } else {
        peer
    };
    let physical_final_available = matches!(
        &peer,
        PeerRead::Known {
            stage: Stage::Final,
            ..
        }
    );
    let peer_version = match &peer {
        PeerRead::Known { version, .. } => {
            if !text_valid(version) {
                return Err(Reject::InvalidIdentity);
            }
            Some(version.as_str())
        }
        _ => None,
    };
    let linked_recovery = mode == Mode::Standalone && has_active_link;
    let (placement, provisional_weight, action) = match intake {
        LocalIntake::ManualRecorded { .. } => (Placement::Received, false, NextAction::None),
        LocalIntake::Recorded {
            provisional_weight,
            source_version,
            review_pending,
            ..
        } => (
            Placement::Received,
            *provisional_weight,
            if linked_recovery {
                NextAction::RecoverLinkedFlow
            } else if *review_pending
                || (physical_final_available
                    && (*provisional_weight || source_version.as_deref() != peer_version))
            {
                NextAction::ReviewExistingReceipt
            } else {
                NextAction::None
            },
        ),
        LocalIntake::Unrecorded if linked_recovery => {
            (Placement::Unavailable, false, NextAction::RecoverLinkedFlow)
        }
        LocalIntake::Unrecorded if mode == Mode::Standalone => {
            (Placement::Hidden, false, NextAction::None)
        }
        LocalIntake::Unrecorded => match peer {
            PeerRead::Known { eligible: true, .. } => {
                (Placement::Waiting, false, NextAction::ExistingReceivingFlow)
            }
            PeerRead::Known {
                eligible: false, ..
            }
            | PeerRead::AuthenticatedMissing => (Placement::Hidden, false, NextAction::None),
            PeerRead::Unavailable | PeerRead::NotRequested => {
                (Placement::Unavailable, false, NextAction::None)
            }
        },
    };
    Ok(Projection {
        placement,
        provisional_weight,
        physical_final_available,
        review_pending: matches!(
            intake,
            LocalIntake::Recorded {
                review_pending: true,
                ..
            }
        ) || action == NextAction::ReviewExistingReceipt,
        action,
    })
}

/// Incoming integration projection from the complete authoritative OWN journal.
/// Does not import history from a payload, authorize a decision, or persist it.
/// The future canonical UOW must preserve the returned pending flag; only an own
/// receiving decision may clear it while accepting the appropriate source version.
pub fn project_with_history<S: Clone + PartialEq + Eq>(
    mode: Mode,
    intake: &LocalIntake,
    peer: PeerRead,
    has_active_link: bool,
    receiver: &Receiver<S>,
) -> Result<Projection, Reject> {
    let mut local = intake.clone();
    if (mode == Mode::Integrated || has_active_link)
        && !matches!(intake, LocalIntake::ManualRecorded { .. })
    {
        if let PeerRead::Known {
            source,
            stage,
            version,
            ..
        } = &peer
        {
            if source != &receiver.binding().source {
                return Err(Reject::ScopeMismatch);
            }
            let current = receiver.current().ok_or(Reject::MissingPredecessor)?;
            if *stage != current.stage || version != &current.version {
                return Err(Reject::Stale);
            }
        }
    }
    // Unlinked standalone and manual receiving do not acquire a peer dependency.
    if mode == Mode::Integrated || has_active_link {
        if let LocalIntake::Recorded {
            source_version,
            review_pending,
            ..
        } = &mut local
        {
            let ever_final = receiver
                .receipts()
                .iter()
                .any(|r| r.fact.stage == Stage::Final);
            let changed = receiver
                .current()
                .is_some_and(|f| Some(f.version.as_str()) != source_version.as_deref());
            *review_pending |= ever_final && changed;
        }
    }
    project(mode, &local, peer, has_active_link)
}
