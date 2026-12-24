//! Adapter to the single pinned owner domain contract. No transport/host/SQL.
use super::*;
use teraflow_physical_facts::business::{models as owner, services as rules};

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Error {
    Decode,
    Local(Reject),
    Owner(rules::Error),
    HistoryUnavailable,
    InconsistentHistory,
}

/// Result of an authoritative own event-index lookup, not a guess from an
/// empty response. The future admitted repository must fence this with append.
pub enum EventClaim<'a> {
    Absent,
    Claimed(&'a owner::PhysicalFact),
    Unavailable,
}

/// Own accepted source facts for this ticket, in receipt order, plus one lookup
/// by (issuer_instance, event_id) across tickets/rooms. Never load every row.
pub struct HistoryView<'a> {
    pub ticket_chain: &'a [owner::PhysicalFact],
    pub event_claim: EventClaim<'a>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct AdaptedDecision {
    pub owner_decision: rules::Decision,
    pub receipt_decision: Decision<owner::PhysicalFact>,
}

fn adapt(f: owner::PhysicalFact) -> Fact<owner::PhysicalFact> {
    Fact {
        source: SourceKey {
            namespace: f.ticket.namespace.clone(),
            instance: f.scope.issuer_instance.clone(),
            company: f.scope.company_ref.clone(),
            room: f.scope.room_ref.clone(),
            ticket: f.ticket.key.clone(),
        },
        event: f.event_id.clone(),
        version: f.version.clone(),
        sequence: f.sequence,
        predecessor: f.predecessor.clone(),
        stage: match f.stage {
            owner::Stage::Open => Stage::Open,
            owner::Stage::Provisional => Stage::Provisional,
            owner::Stage::Final => Stage::Final,
        },
        correction_reason: f.correction_reason.clone(),
        snapshot: f,
    }
}

/// Decode raw input exactly once with the owner's strict type. Do not parse and
/// reserialize incoming JSON before this boundary. No body-derived auth here.
pub fn decode_and_plan(
    receiver: &Receiver<owner::PhysicalFact>,
    host: &HostContext,
    history: HistoryView<'_>,
    raw: &[u8],
) -> Result<AdaptedDecision, Error> {
    let fact = serde_json::from_slice(raw).map_err(|_| Error::Decode)?;
    plan(receiver, host, history, fact)
}

pub fn plan(
    receiver: &Receiver<owner::PhysicalFact>,
    host: &HostContext,
    history: HistoryView<'_>,
    incoming: owner::PhysicalFact,
) -> Result<AdaptedDecision, Error> {
    // Local host decisions first; this does not create a new authorization path.
    let receipt_decision = receiver
        .plan(host, adapt(incoming.clone()))
        .map_err(Error::Local)?;
    let binding = receiver.binding();
    let expected_scope = owner::Scope {
        issuer_instance: binding.source.instance.clone(),
        company_ref: binding.source.company.clone(),
        room_ref: binding.source.room.clone(),
    };
    // Both journals represent ONE canonical own transaction. A partial commit
    // or incomplete reader must hold, not manufacture a second receipt.
    if receiver.receipts().len() != history.ticket_chain.len() {
        return Err(Error::InconsistentHistory);
    }
    for (receipt, fact) in receiver.receipts().iter().zip(history.ticket_chain) {
        // Trusted accepted history is not resubmitted as a NEW correction under
        // a later actor policy. Preserve legacy-unknown actors; never invent one.
        if receipt.fact.snapshot != *fact
            || adapt(fact.clone()) != receipt.fact
            || rules::validate(fact).is_err()
        {
            return Err(Error::InconsistentHistory);
        }
    }
    let owner_decision = match history.event_claim {
        EventClaim::Unavailable => return Err(Error::HistoryUnavailable),
        EventClaim::Absent => {
            if history
                .ticket_chain
                .iter()
                .any(|f| f.event_id == incoming.event_id)
            {
                return Err(Error::InconsistentHistory);
            }
            rules::assess(&expected_scope, history.ticket_chain, &incoming).map_err(Error::Owner)?
        }
        EventClaim::Claimed(claim) => {
            if rules::validate(claim).is_err()
                || claim.scope.issuer_instance != incoming.scope.issuer_instance
                || claim.event_id != incoming.event_id
            {
                return Err(Error::InconsistentHistory);
            }
            if let Some(existing) = history
                .ticket_chain
                .iter()
                .find(|f| f.event_id == claim.event_id)
            {
                if existing != claim {
                    return Err(Error::InconsistentHistory);
                }
                rules::assess(&expected_scope, history.ticket_chain, &incoming)
                    .map_err(Error::Owner)?
            } else {
                // Owner checks issuer-wide event uniqueness across ticket/room.
                // No cloning or replaying every history prefix is required.
                rules::assess(&expected_scope, std::slice::from_ref(claim), &incoming)
                    .map_err(Error::Owner)?
            }
        }
    };
    if matches!(owner_decision, rules::Decision::Replay)
        != matches!(receipt_decision, Decision::Replay { .. })
    {
        return Err(Error::InconsistentHistory);
    }
    Ok(AdaptedDecision {
        owner_decision,
        receipt_decision,
    })
}
