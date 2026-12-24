use padiflow_incoming_receipt_core as pf;
use pf::owner_adapter::{self as adapter, EventClaim, HistoryView};
use teraflow_physical_facts::business::{models as owner, services as rules};

type Core = pf::Receiver<owner::PhysicalFact>;
fn row(name: &str) -> (Vec<owner::PhysicalFact>, owner::PhysicalFact) {
    let rows: serde_json::Value = serde_json::from_str(include_str!(
        "../../../../contracts/flow/incoming-physical-v1.vectors.json"
    ))
    .unwrap();
    let row = rows
        .as_array()
        .unwrap()
        .iter()
        .find(|r| r["name"] == name)
        .unwrap();
    (
        serde_json::from_value(row["journal"].clone()).unwrap(),
        serde_json::from_value(row["event"].clone()).unwrap(),
    )
}
fn setup(f: &owner::PhysicalFact) -> (Core, pf::HostContext) {
    let source = pf::SourceKey {
        namespace: f.ticket.namespace.clone(),
        instance: f.scope.issuer_instance.clone(),
        company: f.scope.company_ref.clone(),
        room: f.scope.room_ref.clone(),
        ticket: f.ticket.key.clone(),
    };
    let c = Core::new(pf::Binding {
        local_company: "PF-synthetic-A".into(),
        pair: "synthetic-pair-A".into(),
        source: source.clone(),
    })
    .unwrap();
    let h = pf::HostContext {
        local_company: "PF-synthetic-A".into(),
        pair: "synthetic-pair-A".into(),
        source_scope: source,
        actor: pf::Actor::Service("PF-synthetic-receiver".into()),
        allowed: true,
        actor_active: true,
        received_at_ms: 1_000,
    };
    (c, h)
}
fn deliver(
    c: &mut Core,
    h: &pf::HostContext,
    journal: &mut Vec<owner::PhysicalFact>,
    f: owner::PhysicalFact,
) -> adapter::AdaptedDecision {
    let claim = journal.iter().find(|old| {
        old.scope.issuer_instance == f.scope.issuer_instance && old.event_id == f.event_id
    });
    let d = adapter::plan(
        c,
        h,
        HistoryView {
            ticket_chain: journal,
            event_claim: claim.map(EventClaim::Claimed).unwrap_or(EventClaim::Absent),
        },
        f.clone(),
    )
    .unwrap();
    if let pf::Decision::Record(p) = d.receipt_decision.clone() {
        c.commit_model(p).unwrap();
        journal.push(f);
    }
    d
}
fn seed(
    journal: Vec<owner::PhysicalFact>,
    f: &owner::PhysicalFact,
) -> (Core, pf::HostContext, Vec<owner::PhysicalFact>) {
    let (mut c, h) = setup(f);
    let mut accepted = Vec::new();
    for prior in journal {
        deliver(&mut c, &h, &mut accepted, prior);
    }
    (c, h, accepted)
}

#[test]
fn adapter_open_raw_second_and_final_use_one_owner_contract() {
    let (prior, final_event) = row("final_after_raw");
    let (mut c, h, mut journal) = seed(prior, &final_event);
    assert_eq!(c.current().unwrap().stage, pf::Stage::Provisional);
    assert!(c.current().unwrap().snapshot.result.is_none());
    let d = deliver(&mut c, &h, &mut journal, final_event.clone());
    assert_eq!(d.owner_decision, rules::Decision::Advance);
    assert_eq!(c.current().unwrap().snapshot, final_event);
    assert_eq!(c.receipts().len(), 3);
}
#[test]
fn adapter_exact_precision_snapshot_survives_without_physical_recalculation() {
    let (prior, f) = row("rounded_independent_results");
    let (mut c, h, mut journal) = seed(prior, &f);
    deliver(&mut c, &h, &mut journal, f.clone());
    let r = c.current().unwrap().snapshot.result.as_ref().unwrap();
    assert_eq!(
        (r.bridge_net_g, r.tare_total_g, r.goods_net_g),
        (10_000, 13, 9_988)
    );
    assert_eq!(c.current().unwrap().snapshot, f);
}
#[test]
fn adapter_old_lost_ack_replay_after_restore_cannot_rewind_current() {
    let (prior, old) = row("historical_exact_replay");
    let (c, h, mut journal) = seed(prior, &old);
    let mut restored = Core::restore(c.binding().clone(), c.receipts().to_vec()).unwrap();
    let current = restored.current().unwrap().clone();
    let d = deliver(&mut restored, &h, &mut journal, old.clone());
    let pf::Decision::Replay {
        receipt,
        current: returned,
    } = d.receipt_decision
    else {
        panic!()
    };
    assert_eq!(receipt.fact.snapshot, old);
    assert_eq!(returned, current);
    assert_eq!(restored.receipts().len(), 3);
}
#[test]
fn adapter_event_id_is_unique_per_issuer_across_tickets_and_rooms() {
    let (_, a) = row("initial_open");
    let mut b = a.clone();
    b.ticket.key = "independent-ticket-B".into();
    b.ticket_number = "synthetic-ticket-B".into();
    b.scope.room_ref = "room-B".into();
    b.physical_cycle_ref = Some("physical-cycle-B".into());
    let (c, h) = setup(&b);
    let result = adapter::plan(
        &c,
        &h,
        HistoryView {
            ticket_chain: &[],
            event_claim: EventClaim::Claimed(&a),
        },
        b,
    );
    assert_eq!(
        result,
        Err(adapter::Error::Owner(rules::Error::ImmutableConflict))
    );
    assert!(c.receipts().is_empty());
}
#[test]
fn adapter_unknown_event_index_holds_instead_of_assuming_absent() {
    let (_, f) = row("initial_open");
    let (c, h) = setup(&f);
    assert_eq!(
        adapter::plan(
            &c,
            &h,
            HistoryView {
                ticket_chain: &[],
                event_claim: EventClaim::Unavailable
            },
            f
        ),
        Err(adapter::Error::HistoryUnavailable)
    );
    assert!(c.receipts().is_empty());
}
#[test]
fn adapter_changed_raw_observation_is_owner_conflict_without_append() {
    let (prior, f) = row("prior_observation_cannot_be_rewritten");
    let (c, h, journal) = seed(prior, &f);
    let before = c.clone();
    assert_eq!(
        adapter::plan(
            &c,
            &h,
            HistoryView {
                ticket_chain: &journal,
                event_claim: EventClaim::Absent
            },
            f
        ),
        Err(adapter::Error::Owner(rules::Error::ObservationChanged))
    );
    assert_eq!(c, before);
}
#[test]
fn adapter_partial_own_journal_is_hold_not_transport_success() {
    let (prior, f) = row("final_after_raw");
    let (c, h, journal) = seed(prior, &f);
    assert_eq!(
        adapter::plan(
            &c,
            &h,
            HistoryView {
                ticket_chain: &journal[..1],
                event_claim: EventClaim::Absent
            },
            f
        ),
        Err(adapter::Error::InconsistentHistory)
    );
}
#[test]
fn adapter_absent_index_cannot_ack_an_existing_receipt() {
    let (prior, f) = row("lost_ack_replay_same_fact");
    let (c, h, journal) = seed(prior, &f);
    assert_eq!(
        adapter::plan(
            &c,
            &h,
            HistoryView {
                ticket_chain: &journal,
                event_claim: EventClaim::Absent
            },
            f
        ),
        Err(adapter::Error::InconsistentHistory)
    );
}
#[test]
fn adapter_host_denial_and_foreign_local_company_do_not_change_receipts() {
    let (_, f) = row("initial_open");
    let (c, mut h) = setup(&f);
    h.allowed = false;
    assert_eq!(
        adapter::plan(
            &c,
            &h,
            HistoryView {
                ticket_chain: &[],
                event_claim: EventClaim::Unavailable
            },
            f.clone()
        ),
        Err(adapter::Error::Local(pf::Reject::Denied))
    );
    h.allowed = true;
    h.local_company = "PF-synthetic-B".into();
    assert_eq!(
        adapter::plan(
            &c,
            &h,
            HistoryView {
                ticket_chain: &[],
                event_claim: EventClaim::Absent
            },
            f
        ),
        Err(adapter::Error::Local(pf::Reject::ScopeMismatch))
    );
    assert!(c.receipts().is_empty());
}
#[test]
fn adapter_raw_integer_grammar_is_not_normalized_before_owner_decoder() {
    let raw = include_str!("../../../../contracts/flow/incoming-physical-v1.example.json");
    let f: owner::PhysicalFact = serde_json::from_str(raw).unwrap();
    let (c, h) = setup(&f);
    let field = raw.find("\"mass_g\"").unwrap();
    let start = field + raw[field..].find(':').unwrap() + 1;
    let start = start + raw[start..].find(|c: char| !c.is_whitespace()).unwrap();
    let end = start + raw[start..].find(|c: char| !c.is_ascii_digit()).unwrap();
    for invalid_number in ["1.0", "1e3", "-1"] {
        let mut invalid = raw.to_owned();
        invalid.replace_range(start..end, invalid_number);
        assert_eq!(
            adapter::decode_and_plan(
                &c,
                &h,
                HistoryView {
                    ticket_chain: &[],
                    event_claim: EventClaim::Absent
                },
                invalid.as_bytes()
            ),
            Err(adapter::Error::Decode)
        );
    }
}

#[test]
fn adapter_r2_historical_unknown_correction_replays_only_exact_trusted_journal() {
    let (prior, mut legacy) = row("correction_append_only_candidate");
    let (c, h, mut journal) = seed(prior, &legacy);
    legacy.actor = owner::Actor::LegacyUnknown {};
    // Model of an already accepted OWN authoritative row, not a new import or
    // a network payload promoted to trusted history. No real repository wired.
    let mut receipts = c.receipts().to_vec();
    receipts.push(pf::Receipt {
        binding: c.binding().clone(),
        fact: pf::Fact {
            source: c.binding().source.clone(),
            event: legacy.event_id.clone(),
            version: legacy.version.clone(),
            sequence: legacy.sequence,
            predecessor: legacy.predecessor.clone(),
            stage: pf::Stage::Final,
            correction_reason: legacy.correction_reason.clone(),
            snapshot: legacy.clone(),
        },
        received_by: pf::Actor::LegacyUnknown,
        received_at_ms: 1_001,
    });
    let restored = Core::restore(c.binding().clone(), receipts).unwrap();
    journal.push(legacy.clone());
    let d = adapter::plan(
        &restored,
        &h,
        HistoryView {
            ticket_chain: &journal,
            event_claim: EventClaim::Claimed(&legacy),
        },
        legacy.clone(),
    )
    .unwrap();
    assert_eq!(d.owner_decision, rules::Decision::Replay);
    let pf::Decision::Replay { receipt, current } = d.receipt_decision else {
        panic!()
    };
    assert_eq!(receipt.received_by, pf::Actor::LegacyUnknown);
    assert_eq!(current.snapshot.actor, owner::Actor::LegacyUnknown {});
    // A mismatching/unproved journal is held instead of repairing an actor.
    assert_eq!(
        adapter::plan(
            &restored,
            &h,
            HistoryView {
                ticket_chain: &journal[..3],
                event_claim: EventClaim::Claimed(&legacy)
            },
            legacy.clone()
        ),
        Err(adapter::Error::InconsistentHistory)
    );
}
#[test]
fn adapter_r2_new_unknown_actor_correction_cannot_be_accepted_as_history() {
    let (prior, mut new) = row("correction_append_only_candidate");
    let (c, h, journal) = seed(prior, &new);
    let before = c.clone();
    new.actor = owner::Actor::LegacyUnknown {};
    assert_eq!(
        adapter::plan(
            &c,
            &h,
            HistoryView {
                ticket_chain: &journal,
                event_claim: EventClaim::Absent
            },
            new
        ),
        Err(adapter::Error::Owner(rules::Error::CorrectionActorRequired))
    );
    assert_eq!(c, before);
}

fn r3_reopened() -> (Core, pf::HostContext, Vec<owner::PhysicalFact>, String) {
    let (prior, mut reopened) = row("correction_append_only_candidate");
    let baseline = prior.last().unwrap().version.clone();
    let (mut c, h, mut journal) = seed(prior, &reopened);
    reopened.event_id = "synthetic-r3-reopen".into();
    reopened.stage = owner::Stage::Provisional;
    reopened.result = None;
    let d = deliver(&mut c, &h, &mut journal, reopened);
    assert_eq!(d.owner_decision, rules::Decision::CorrectionCandidate);
    (c, h, journal, baseline)
}
fn r3_known(c: &Core) -> pf::PeerRead {
    let f = c.current().unwrap();
    pf::PeerRead::Known {
        source: f.source.clone(),
        eligible: false,
        stage: f.stage,
        version: f.version.clone(),
    }
}

#[test]
fn adapter_r3_reopen_retains_receiving_review_without_final_result() {
    let (c, _, _, accepted) = r3_reopened();
    let local = pf::LocalIntake::Recorded {
        receipt: "same-local-intake".into(),
        provisional_weight: false,
        source_version: Some(accepted),
        review_pending: false,
    };
    let before_intake = local.clone();
    let p = pf::project_with_history(pf::Mode::Integrated, &local, r3_known(&c), true, &c).unwrap();
    assert_eq!(p.placement, pf::Placement::Received);
    assert!(p.review_pending);
    assert_eq!(p.action, pf::NextAction::ReviewExistingReceipt);
    assert!(!p.physical_final_available);
    assert_eq!(c.receipts().len(), 4); // Source receipts, not four receiving/stock writes.
    assert_eq!(local, before_intake); // No own receiving or stock mutation.
}
#[test]
fn adapter_r3_refinal_needs_owner_reason_actor_and_own_receiving_resolution() {
    let (mut c, h, mut journal, accepted) = r3_reopened();
    let (_, mut final_fact) = row("correction_append_only_candidate");
    final_fact.event_id = "synthetic-r3-refinal".into();
    final_fact.sequence = 5;
    final_fact.version = "opaque:five".into();
    final_fact.predecessor = Some(c.current().unwrap().version.clone());
    final_fact.correction_reason = None;
    let before = c.clone();
    assert_eq!(
        adapter::plan(
            &c,
            &h,
            HistoryView {
                ticket_chain: &journal,
                event_claim: EventClaim::Absent
            },
            final_fact.clone()
        ),
        Err(adapter::Error::Owner(rules::Error::ReasonRequired))
    );
    final_fact.correction_reason = Some("Synthetic owner correction".into());
    let actor = final_fact.actor.clone();
    final_fact.actor = owner::Actor::LegacyUnknown {};
    assert_eq!(
        adapter::plan(
            &c,
            &h,
            HistoryView {
                ticket_chain: &journal,
                event_claim: EventClaim::Absent
            },
            final_fact.clone()
        ),
        Err(adapter::Error::Owner(rules::Error::CorrectionActorRequired))
    );
    assert_eq!(c, before);
    final_fact.actor = actor;
    let d = deliver(&mut c, &h, &mut journal, final_fact);
    assert_eq!(d.owner_decision, rules::Decision::CorrectionCandidate);
    let local = pf::LocalIntake::Recorded {
        receipt: "same-local-intake".into(),
        provisional_weight: false,
        source_version: Some(accepted),
        review_pending: false,
    };
    let p = pf::project_with_history(pf::Mode::Integrated, &local, r3_known(&c), true, &c).unwrap();
    assert!(p.review_pending);
    assert_eq!(p.placement, pf::Placement::Received);
    assert_eq!(c.receipts().len(), 5);
    // An OWN canonical decision is a separate trusted input. Physical final alone
    // cannot clear pending. No real business writer or authorization is claimed.
    let settled = pf::LocalIntake::Recorded {
        receipt: "same-local-intake".into(),
        provisional_weight: false,
        source_version: Some(c.current().unwrap().version.clone()),
        review_pending: false,
    };
    assert!(
        !pf::project_with_history(pf::Mode::Integrated, &settled, r3_known(&c), true, &c)
            .unwrap()
            .review_pending
    );
    let still_pending = pf::LocalIntake::Recorded {
        receipt: "same-local-intake".into(),
        provisional_weight: false,
        source_version: Some(c.current().unwrap().version.clone()),
        review_pending: true,
    };
    assert!(
        pf::project_with_history(pf::Mode::Integrated, &still_pending, r3_known(&c), true, &c)
            .unwrap()
            .review_pending
    );
}
#[test]
fn adapter_r3_review_survives_outage_restore_and_not_requested() {
    let (c, _, _, accepted) = r3_reopened();
    let restored = Core::restore(c.binding().clone(), c.receipts().to_vec()).unwrap();
    let local = pf::LocalIntake::Recorded {
        receipt: "same-local-intake".into(),
        provisional_weight: false,
        source_version: Some(accepted),
        review_pending: true,
    };
    for state in [pf::PeerRead::Unavailable, pf::PeerRead::NotRequested] {
        let p =
            pf::project_with_history(pf::Mode::Integrated, &local, state, true, &restored).unwrap();
        assert_eq!(p.placement, pf::Placement::Received);
        assert!(p.review_pending);
        assert!(!p.physical_final_available);
    }
}
#[test]
fn adapter_r3_historical_replay_cannot_supply_old_final_to_current_view() {
    let (mut c, h, mut journal, accepted) = r3_reopened();
    let old = journal[2].clone();
    let d = deliver(&mut c, &h, &mut journal, old.clone());
    let pf::Decision::Replay { receipt, current } = d.receipt_decision else {
        panic!()
    };
    assert_eq!(receipt.fact.snapshot, old);
    assert_eq!(current.stage, pf::Stage::Provisional);
    let local = pf::LocalIntake::Recorded {
        receipt: "same-local-intake".into(),
        provisional_weight: false,
        source_version: Some(accepted),
        review_pending: false,
    };
    assert_eq!(
        pf::project_with_history(
            pf::Mode::Integrated,
            &local,
            pf::PeerRead::Known {
                source: receipt.fact.source.clone(),
                eligible: false,
                stage: receipt.fact.stage,
                version: receipt.fact.version
            },
            true,
            &c
        ),
        Err(pf::Reject::Stale)
    );
    assert!(
        pf::project_with_history(pf::Mode::Integrated, &local, r3_known(&c), true, &c)
            .unwrap()
            .review_pending
    );
    assert_eq!(c.receipts().len(), 4);
}
#[test]
fn adapter_r3_prefinal_and_manual_receiving_do_not_acquire_false_review() {
    let (prior, pending) = row("raw_second_pending_tara");
    let accepted = prior[0].version.clone();
    let (mut c, h, mut journal) = seed(prior, &pending);
    deliver(&mut c, &h, &mut journal, pending);
    let local = pf::LocalIntake::Recorded {
        receipt: "provisional-intake".into(),
        provisional_weight: true,
        source_version: Some(accepted),
        review_pending: false,
    };
    let p = pf::project_with_history(pf::Mode::Integrated, &local, r3_known(&c), true, &c).unwrap();
    assert!(!p.review_pending);
    assert!(p.provisional_weight);
    assert_eq!(p.placement, pf::Placement::Received);
    let (final_history, _, _, _) = r3_reopened();
    let manual = pf::LocalIntake::ManualRecorded {
        receipt: "local-manual".into(),
    };
    let p = pf::project_with_history(
        pf::Mode::Standalone,
        &manual,
        r3_known(&final_history),
        false,
        &final_history,
    )
    .unwrap();
    assert!(!p.review_pending);
    assert!(!p.physical_final_available);
    assert_eq!(p.placement, pf::Placement::Received);
    assert_eq!(
        pf::read_plan(pf::Mode::Standalone, false),
        pf::ReadPlan::SkipPeer
    );
}
#[test]
fn adapter_r3_raw_legacy_actor_extra_fields_are_rejected_by_shared_decoder() {
    let (_, f) = row("initial_open");
    let (c, h) = setup(&f);
    for pointer in ["/actor", "/observations/0/actor"] {
        // New synthetic JSON fixture, never normalization of a received payload.
        let mut fixture = serde_json::to_value(&f).unwrap();
        *fixture.pointer_mut(pointer).unwrap() =
            serde_json::json!({"kind":"legacy_unknown","unexpected":true});
        let raw = serde_json::to_vec(&fixture).unwrap();
        assert_eq!(
            adapter::decode_and_plan(
                &c,
                &h,
                HistoryView {
                    ticket_chain: &[],
                    event_claim: EventClaim::Absent
                },
                &raw
            ),
            Err(adapter::Error::Decode)
        );
    }
    assert!(c.receipts().is_empty());
}

#[test]
fn adapter_r3_current_view_binds_full_source_even_equal_version_and_stage() {
    let (_, f) = row("initial_open");
    let (mut c, h) = setup(&f);
    let mut journal = Vec::new();
    deliver(&mut c, &h, &mut journal, f);
    let current = c.current().unwrap();
    for field in 0..5 {
        let mut wrong = current.source.clone();
        match field {
            0 => wrong.ticket = "other-ticket".into(),
            1 => wrong.company = "other-company-same-ticket-ID".into(),
            2 => wrong.room = "other-room".into(),
            3 => wrong.instance = "other-issuer-instance".into(),
            _ => wrong.namespace = "other-namespace".into(),
        }
        assert_eq!(
            pf::project_with_history(
                pf::Mode::Integrated,
                &pf::LocalIntake::Unrecorded,
                pf::PeerRead::Known {
                    source: wrong,
                    eligible: false,
                    stage: current.stage,
                    version: current.version.clone()
                },
                false,
                &c
            ),
            Err(pf::Reject::ScopeMismatch)
        );
    }
    let correct = pf::project_with_history(
        pf::Mode::Integrated,
        &pf::LocalIntake::Unrecorded,
        pf::PeerRead::Known {
            source: current.source.clone(),
            eligible: true,
            stage: current.stage,
            version: current.version.clone(),
        },
        false,
        &c,
    )
    .unwrap();
    assert_eq!(correct.placement, pf::Placement::Waiting);
}

#[test]
fn adapter_r4_raw_shape_cannot_be_normalized_into_receipt_replay() {
    let (prior, f) = row("lost_ack_replay_same_fact");
    let (c, h, journal) = seed(prior, &f);
    let before = c.clone();
    // Synthetic fixtures ONLY. The production boundary below receives raw
    // bytes directly; it never pre-parses and normalizes received JSON.
    let object = serde_json::to_value(&f).unwrap();
    let canonical = serde_json::to_vec(&f).unwrap();
    let positive = adapter::decode_and_plan(
        &c,
        &h,
        HistoryView {
            ticket_chain: &journal,
            event_claim: EventClaim::Claimed(&f),
        },
        &canonical,
    )
    .unwrap();
    assert!(matches!(
        positive.receipt_decision,
        pf::Decision::Replay { .. }
    ));

    let root_fields = [
        "contract",
        "family",
        "scope",
        "ticket",
        "ticket_number",
        "physical_cycle_ref",
        "event_id",
        "version",
        "sequence",
        "predecessor",
        "published_at_ms",
        "actor",
        "stage",
        "mode",
        "observations",
        "selected_observation_ids",
        "result",
        "correction_reason",
    ];
    let mut invalid: Vec<(&str, Vec<u8>)> = Vec::new();
    invalid.push((
        "root positional array",
        serde_json::to_vec(
            &root_fields
                .iter()
                .map(|key| object[*key].clone())
                .collect::<Vec<_>>(),
        )
        .unwrap(),
    ));
    for (label, pointer, fields) in [
        (
            "scope positional array",
            "/scope",
            vec!["issuer_instance", "company_ref", "room_ref"],
        ),
        (
            "ticket positional array",
            "/ticket",
            vec!["namespace", "instance", "key"],
        ),
        (
            "observation positional array",
            "/observations/0",
            vec!["id", "role", "mass_g", "recorded_at_ms", "actor"],
        ),
        (
            "result positional array",
            "/result",
            vec![
                "bridge_net_g",
                "tare_total_g",
                "goods_net_g",
                "reference_g",
                "difference_g",
                "calculation_ref",
            ],
        ),
    ] {
        let mut bad = object.clone();
        let array = fields
            .iter()
            .map(|key| bad.pointer(pointer).unwrap()[*key].clone())
            .collect();
        *bad.pointer_mut(pointer).unwrap() = serde_json::Value::Array(array);
        invalid.push((label, serde_json::to_vec(&bad).unwrap()));
    }
    for (label, pointer) in [
        ("family tagged map", "/family"),
        ("stage tagged map", "/stage"),
        ("mode tagged map", "/mode"),
        ("observation role tagged map", "/observations/0/role"),
    ] {
        let mut bad = object.clone();
        let wire = bad.pointer(pointer).unwrap().as_str().unwrap().to_owned();
        let mut map = serde_json::Map::new();
        map.insert(wire, serde_json::Value::Null);
        *bad.pointer_mut(pointer).unwrap() = serde_json::Value::Object(map);
        invalid.push((label, serde_json::to_vec(&bad).unwrap()));
    }
    let mut duplicate = String::from_utf8(canonical.clone()).unwrap();
    assert_eq!(duplicate.pop(), Some('}'));
    duplicate.push_str(",\"event_id\":");
    duplicate.push_str(&serde_json::to_string(&f.event_id).unwrap());
    duplicate.push('}');
    invalid.push(("duplicate event field", duplicate.into_bytes()));
    let mass = f.observations[0].mass_g;
    let needle = format!("\"mass_g\":{mass}");
    for (label, number) in [
        ("decimal integer token", format!("{mass}.0")),
        ("exponent integer token", format!("{mass}e0")),
    ] {
        let original = std::str::from_utf8(&canonical).unwrap();
        assert!(original.contains(&needle));
        invalid.push((
            label,
            original
                .replacen(&needle, &format!("\"mass_g\":{number}"), 1)
                .into_bytes(),
        ));
    }
    assert_eq!(invalid.len(), 12);
    for (label, raw) in invalid {
        assert_eq!(
            adapter::decode_and_plan(
                &c,
                &h,
                HistoryView {
                    ticket_chain: &journal,
                    event_claim: EventClaim::Claimed(&f),
                },
                &raw
            ),
            Err(adapter::Error::Decode),
            "{label}"
        );
        assert_eq!(c, before);
    }
    assert_eq!(c.receipts().len(), 3);
}
