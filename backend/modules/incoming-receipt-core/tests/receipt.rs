use padiflow_incoming_receipt_core::*;

#[derive(Clone, Debug, PartialEq, Eq)]
struct OwnerSnapshot {
    observations: Vec<(&'static str, u64)>,
    result: Option<(u64, u64, u64)>,
    owner_actor: Actor,
}
type Core = Receiver<OwnerSnapshot>;
type Event = Fact<OwnerSnapshot>;

fn key() -> SourceKey {
    SourceKey {
        namespace: "teraflow.ticket".into(),
        instance: "tf-fixture".into(),
        company: "source-company-A".into(),
        room: "source-room-A".into(),
        ticket: "ticket-A".into(),
    }
}
fn binding() -> Binding {
    Binding {
        local_company: "PF-company-A".into(),
        pair: "pair-A".into(),
        source: key(),
    }
}
fn host() -> HostContext {
    HostContext {
        local_company: "PF-company-A".into(),
        pair: "pair-A".into(),
        source_scope: key(),
        actor: Actor::Service("PF-receiver-fixture".into()),
        allowed: true,
        actor_active: true,
        received_at_ms: 100,
    }
}
fn event(sequence: u64, version: &str, predecessor: Option<&str>) -> Event {
    Fact {
        source: key(),
        event: format!("event-{sequence}"),
        version: version.into(),
        sequence,
        predecessor: predecessor.map(str::to_owned),
        stage: Stage::Open,
        correction_reason: None,
        snapshot: OwnerSnapshot {
            observations: vec![("raw-first", 20_000)],
            result: None,
            owner_actor: Actor::Human("TF-human-fixture".into()),
        },
    }
}
fn core() -> Core {
    Core::new(binding()).unwrap()
}
fn record(c: &mut Core, h: &HostContext, f: Event) {
    match c.plan(h, f).unwrap() {
        Decision::Record(p) => c.commit_model(p).unwrap(),
        Decision::Replay { .. } => panic!("expected new record"),
    }
}

#[test]
fn first_event_has_one_receipt_and_explicit_service_audit() {
    let mut c = core();
    let f = event(1, "opaque-alpha", None);
    record(&mut c, &host(), f.clone());
    assert_eq!(c.current(), Some(&f));
    assert_eq!(c.receipts().len(), 1);
    assert_eq!(c.receipts()[0].received_by, host().actor);
}
#[test]
fn exact_retry_replays_original_receipt_not_new_timestamp() {
    let mut c = core();
    let f = event(1, "alpha", None);
    record(&mut c, &host(), f.clone());
    let mut later = host();
    later.received_at_ms = 999;
    let Decision::Replay { receipt, current } = c.plan(&later, f.clone()).unwrap() else {
        panic!("expected replay");
    };
    assert_eq!(receipt.received_at_ms, 100);
    assert_eq!(current, f);
    assert_eq!(c.receipts().len(), 1);
}
#[test]
fn same_event_changed_snapshot_is_conflict_without_mutation() {
    let mut c = core();
    let mut f = event(1, "alpha", None);
    record(&mut c, &host(), f.clone());
    let before = c.clone();
    f.snapshot.observations[0].1 += 1;
    assert_eq!(c.plan(&host(), f), Err(Reject::EventConflict));
    assert_eq!(c, before);
}
#[test]
fn same_version_under_new_event_is_conflict() {
    let mut c = core();
    record(&mut c, &host(), event(1, "alpha", None));
    let mut next = event(2, "alpha", Some("alpha"));
    next.event = "new-event".into();
    assert_eq!(c.plan(&host(), next), Err(Reject::VersionConflict));
    assert_eq!(c.receipts().len(), 1);
}
#[test]
fn lost_ack_old_replay_returns_historical_receipt_and_current() {
    let mut c = core();
    let old = event(1, "alpha", None);
    record(&mut c, &host(), old.clone());
    let mut new = event(2, "beta", Some("alpha"));
    new.stage = Stage::Final;
    new.snapshot.observations.push(("raw-second", 10_000));
    new.snapshot.result = Some((10_000, 13, 9_988));
    new.correction_reason = Some("owner-confirmed".into());
    record(&mut c, &host(), new.clone());
    let Decision::Replay { receipt, current } = c.plan(&host(), old.clone()).unwrap() else {
        panic!("expected replay");
    };
    assert_eq!(receipt.fact, old);
    assert_eq!(current, new);
    assert_eq!(c.current(), Some(&new));
    assert_eq!(c.receipts().len(), 2);
}
#[test]
fn physical_owner_values_are_preserved_not_rederived() {
    let mut c = core();
    let mut f = event(1, "alpha", None);
    f.stage = Stage::Final;
    f.snapshot.observations.push(("raw-second", 10_000));
    // Separate stored rounding: bridge - rounded tare != stored goods.
    f.snapshot.result = Some((10_000, 13, 9_988));
    record(&mut c, &host(), f.clone());
    assert_eq!(c.current().unwrap().snapshot, f.snapshot);
    assert_eq!(
        c.current().unwrap().snapshot.result,
        Some((10_000, 13, 9_988))
    );
}
#[test]
fn missing_first_predecessor_is_held_without_success_receipt() {
    let c = core();
    assert_eq!(
        c.plan(&host(), event(2, "beta", Some("alpha"))),
        Err(Reject::MissingPredecessor)
    );
    assert!(c.receipts().is_empty());
}
#[test]
fn out_of_order_and_wrong_predecessor_are_held() {
    let mut c = core();
    record(&mut c, &host(), event(1, "alpha", None));
    let before = c.clone();
    assert_eq!(
        c.plan(&host(), event(3, "gamma", Some("beta"))),
        Err(Reject::MissingPredecessor)
    );
    assert_eq!(
        c.plan(&host(), event(2, "beta", Some("wrong"))),
        Err(Reject::MissingPredecessor)
    );
    assert_eq!(c, before);
}
#[test]
fn new_event_cannot_rewind_current_sequence() {
    let mut c = core();
    record(&mut c, &host(), event(1, "alpha", None));
    record(&mut c, &host(), event(2, "beta", Some("alpha")));
    let mut old = event(1, "different-version", None);
    old.event = "late".into();
    assert_eq!(c.plan(&host(), old), Err(Reject::Stale));
}
#[test]
fn two_plans_on_same_generation_commit_only_once_in_reference_model() {
    let mut c = core();
    let f = event(1, "alpha", None);
    let Decision::Record(a) = c.plan(&host(), f.clone()).unwrap() else {
        panic!()
    };
    let Decision::Record(b) = c.plan(&host(), f.clone()).unwrap() else {
        panic!()
    };
    assert_eq!(a.expected_generation(), 0);
    c.commit_model(a).unwrap();
    assert_eq!(c.commit_model(b), Err(Reject::GenerationChanged));
    assert!(matches!(
        c.plan(&host(), f).unwrap(),
        Decision::Replay { .. }
    ));
    assert_eq!(c.receipts().len(), 1);
}
#[test]
fn equal_length_fork_cannot_accept_prepared_change_from_other_history() {
    let mut a = core();
    let mut b = core();
    record(&mut a, &host(), event(1, "alpha", None));
    record(&mut b, &host(), event(1, "fork", None));
    let Decision::Record(p) = a.plan(&host(), event(2, "beta", Some("alpha"))).unwrap() else {
        panic!()
    };
    assert_eq!(b.commit_model(p), Err(Reject::GenerationChanged));
    assert_eq!(b.current().unwrap().version, "fork");
}
#[test]
fn denied_and_revoked_context_cannot_even_replay() {
    let mut c = core();
    let f = event(1, "alpha", None);
    record(&mut c, &host(), f.clone());
    let mut h = host();
    h.allowed = false;
    assert_eq!(c.plan(&h, f.clone()), Err(Reject::Denied));
    h.allowed = true;
    h.actor_active = false;
    assert_eq!(c.plan(&h, f), Err(Reject::ActorRevoked));
    assert_eq!(c.receipts().len(), 1);
}
#[test]
fn historical_unknown_actor_is_not_allowed_to_execute_new_receipt() {
    let c = core();
    let mut h = host();
    h.actor = Actor::LegacyUnknown;
    assert_eq!(
        c.plan(&h, event(1, "alpha", None)),
        Err(Reject::InvalidActor)
    );
}
#[test]
fn scope_requires_local_company_pair_and_full_source_binding() {
    let c = core();
    let f = event(1, "alpha", None);
    for field in 0..7 {
        let mut h = host();
        match field {
            0 => h.local_company = "PF-company-B".into(),
            1 => h.pair = "pair-B".into(),
            2 => h.source_scope.instance = "other-instance".into(),
            3 => h.source_scope.company = "source-company-B".into(),
            4 => h.source_scope.room = "other-room".into(),
            5 => h.source_scope.ticket = "other-ticket".into(),
            _ => h.source_scope.namespace = "other-namespace".into(),
        }
        assert_eq!(c.plan(&h, f.clone()), Err(Reject::ScopeMismatch));
    }
}
#[test]
fn source_body_scope_cannot_replace_server_binding() {
    let c = core();
    let mut f = event(1, "alpha", None);
    f.source.company = "source-company-B".into();
    assert_eq!(c.plan(&host(), f), Err(Reject::ScopeMismatch));
}
#[test]
fn two_distinct_tickets_keep_distinct_receipts_even_equal_weights() {
    let mut a = core();
    let mut binding_b = binding();
    binding_b.source.ticket = "ticket-B".into();
    let mut b = Core::new(binding_b.clone()).unwrap();
    let f_a = event(1, "alpha", None);
    let mut f_b = f_a.clone();
    f_b.source = binding_b.source.clone();
    f_b.event = "event-B1".into();
    let mut h_b = host();
    h_b.source_scope = binding_b.source;
    record(&mut a, &host(), f_a);
    record(&mut b, &h_b, f_b);
    assert_eq!(a.receipts().len(), 1);
    assert_eq!(b.receipts().len(), 1);
    assert_ne!(a.current().unwrap().source, b.current().unwrap().source);
}
#[test]
fn restore_valid_journal_preserves_replay_after_restart() {
    let mut c = core();
    let f = event(1, "alpha", None);
    record(&mut c, &host(), f.clone());
    let restored = Core::restore(binding(), c.receipts().to_vec()).unwrap();
    assert_eq!(restored, c);
    assert!(matches!(
        restored.plan(&host(), f),
        Ok(Decision::Replay { .. })
    ));
}
#[test]
fn restore_rejects_gap_and_duplicate_event() {
    let mut c = core();
    record(&mut c, &host(), event(1, "alpha", None));
    let mut broken = c.receipts().to_vec();
    broken[0].fact.sequence = 2;
    assert_eq!(
        Core::restore(binding(), broken),
        Err(Reject::CorruptHistory)
    );
    let mut duplicate = c.receipts().to_vec();
    duplicate.push(duplicate[0].clone());
    assert_eq!(
        Core::restore(binding(), duplicate),
        Err(Reject::CorruptHistory)
    );
}
#[test]
fn whitespace_and_sentinelless_identity_validation() {
    let mut b = binding();
    b.local_company.clear();
    assert_eq!(Core::new(b), Err(Reject::InvalidIdentity));
    let c = core();
    let mut f = event(1, " version ", None);
    assert_eq!(c.plan(&host(), f.clone()), Err(Reject::InvalidIdentity));
    f.version = "alpha".into();
    f.sequence = 0;
    assert_eq!(c.plan(&host(), f), Err(Reject::InvalidIdentity));
}
#[test]
fn projection_manual_standalone_received_skips_peer() {
    assert_eq!(read_plan(Mode::Standalone, false), ReadPlan::SkipPeer);
    let p = project(
        Mode::Standalone,
        &LocalIntake::ManualRecorded {
            receipt: "local-A".into(),
        },
        PeerRead::NotRequested,
        false,
    )
    .unwrap();
    assert_eq!(p.placement, Placement::Received);
    assert_eq!(p.action, NextAction::None);
    assert!(!p.physical_final_available);
}
#[test]
fn projection_eligible_open_ticket_waits_without_final_result() {
    let p = project(
        Mode::Integrated,
        &LocalIntake::Unrecorded,
        PeerRead::Known {
            source: key(),
            eligible: true,
            stage: Stage::Open,
            version: "alpha".into(),
        },
        false,
    )
    .unwrap();
    assert_eq!(p.placement, Placement::Waiting);
    assert!(!p.physical_final_available);
    assert_eq!(p.action, NextAction::ExistingReceivingFlow);
}
#[test]
fn projection_provisional_recorded_is_received_not_waiting_even_on_outage() {
    let local = LocalIntake::Recorded {
        receipt: "intake-A".into(),
        provisional_weight: true,
        source_version: Some("alpha".into()),
        review_pending: false,
    };
    let p = project(Mode::Integrated, &local, PeerRead::Unavailable, true).unwrap();
    assert_eq!(p.placement, Placement::Received);
    assert!(p.provisional_weight);
    assert!(!p.physical_final_available);
}
#[test]
fn projection_final_after_provisional_requests_existing_receipt_review_not_new_receiving() {
    let local = LocalIntake::Recorded {
        receipt: "intake-A".into(),
        provisional_weight: true,
        source_version: Some("alpha".into()),
        review_pending: false,
    };
    let p = project(
        Mode::Integrated,
        &local,
        PeerRead::Known {
            source: key(),
            eligible: false,
            stage: Stage::Final,
            version: "beta".into(),
        },
        true,
    )
    .unwrap();
    assert_eq!(p.placement, Placement::Received);
    assert_eq!(p.action, NextAction::ReviewExistingReceipt);
    assert!(p.provisional_weight); // Only canonical own writer may reconcile it.
}
#[test]
fn projection_unknown_peer_does_not_hide_integrated_queue_as_empty() {
    for state in [PeerRead::Unavailable, PeerRead::NotRequested] {
        let p = project(Mode::Integrated, &LocalIntake::Unrecorded, state, false).unwrap();
        assert_eq!(p.placement, Placement::Unavailable);
    }
    let p = project(
        Mode::Integrated,
        &LocalIntake::Unrecorded,
        PeerRead::AuthenticatedMissing,
        false,
    )
    .unwrap();
    assert_eq!(p.placement, Placement::Hidden);
}
#[test]
fn projection_stopping_integration_with_active_link_requires_recovery_same_receipt() {
    assert_eq!(
        read_plan(Mode::Standalone, true),
        ReadPlan::RecoverLinkedFlow
    );
    let local = LocalIntake::Recorded {
        receipt: "unchanged-local-ID".into(),
        provisional_weight: false,
        source_version: Some("alpha".into()),
        review_pending: false,
    };
    let p = project(Mode::Standalone, &local, PeerRead::Unavailable, true).unwrap();
    assert_eq!(p.placement, Placement::Received);
    assert_eq!(p.action, NextAction::RecoverLinkedFlow);
    let p = project(
        Mode::Standalone,
        &LocalIntake::Unrecorded,
        PeerRead::Unavailable,
        true,
    )
    .unwrap();
    assert_eq!(p.placement, Placement::Unavailable);
    assert_eq!(p.action, NextAction::RecoverLinkedFlow);
}

#[test]
fn projection_final_correction_on_already_recorded_requires_existing_receipt_review() {
    let local = LocalIntake::Recorded {
        receipt: "same-intake".into(),
        provisional_weight: false,
        source_version: Some("alpha".into()),
        review_pending: false,
    };
    let p = project(
        Mode::Integrated,
        &local,
        PeerRead::Known {
            source: key(),
            eligible: false,
            stage: Stage::Final,
            version: "beta".into(),
        },
        true,
    )
    .unwrap();
    assert_eq!(p.placement, Placement::Received);
    assert_eq!(p.action, NextAction::ReviewExistingReceipt);
}
#[test]
fn projection_same_final_version_does_not_request_duplicate_processing() {
    let local = LocalIntake::Recorded {
        receipt: "same-intake".into(),
        provisional_weight: false,
        source_version: Some("beta".into()),
        review_pending: false,
    };
    let p = project(
        Mode::Integrated,
        &local,
        PeerRead::Known {
            source: key(),
            eligible: false,
            stage: Stage::Final,
            version: "beta".into(),
        },
        true,
    )
    .unwrap();
    assert_eq!(p.action, NextAction::None);
}
#[test]
fn projection_unknown_historical_version_is_not_assumed_current() {
    let local = LocalIntake::Recorded {
        receipt: "historical-intake".into(),
        provisional_weight: false,
        source_version: None,
        review_pending: false,
    };
    let p = project(
        Mode::Integrated,
        &local,
        PeerRead::Known {
            source: key(),
            eligible: false,
            stage: Stage::Final,
            version: "beta".into(),
        },
        true,
    )
    .unwrap();
    assert_eq!(p.action, NextAction::ReviewExistingReceipt);
}

#[test]
fn review_restore_keeps_local_company_and_pair_custody() {
    let mut c = core();
    record(&mut c, &host(), event(1, "alpha", None));
    let mut other_company = binding();
    other_company.local_company = "PF-company-B".into();
    assert_eq!(
        Core::restore(other_company, c.receipts().to_vec()),
        Err(Reject::CorruptHistory)
    );
    let mut other_pair = binding();
    other_pair.pair = "pair-B".into();
    assert_eq!(
        Core::restore(other_pair, c.receipts().to_vec()),
        Err(Reject::CorruptHistory)
    );
}
#[test]
fn review_converged_head_cannot_append_event_used_in_different_prefix() {
    let mut a = core();
    let mut b = core();
    let mut first_b = event(1, "alpha", None);
    first_b.event = "prefix-B".into();
    record(&mut a, &host(), event(1, "alpha", None));
    record(&mut b, &host(), first_b);
    let second = event(2, "beta", Some("alpha"));
    record(&mut a, &host(), second.clone());
    record(&mut b, &host(), second);
    let mut third = event(3, "gamma", Some("beta"));
    third.event = "prefix-B".into();
    let Decision::Record(p) = a.plan(&host(), third).unwrap() else {
        panic!()
    };
    let before = b.clone();
    assert_eq!(b.commit_model(p), Err(Reject::EventConflict));
    assert_eq!(b, before);
    assert!(Core::restore(binding(), b.receipts().to_vec()).is_ok());
}
#[test]
fn review_converged_head_cannot_append_version_used_in_different_prefix() {
    let mut a = core();
    let mut b = core();
    record(&mut a, &host(), event(1, "alpha-A", None));
    record(&mut b, &host(), event(1, "alpha-B", None));
    // Two valid chains can converge to identical owner snapshot metadata.
    let second_a = event(2, "beta", Some("alpha-A"));
    let second_b = event(2, "beta", Some("alpha-B"));
    record(&mut a, &host(), second_a);
    record(&mut b, &host(), second_b);
    // One further shared event makes complete heads equal despite different prefixes.
    let third = event(3, "gamma", Some("beta"));
    record(&mut a, &host(), third.clone());
    record(&mut b, &host(), third);
    let Decision::Record(p) = a.plan(&host(), event(4, "alpha-B", Some("gamma"))).unwrap() else {
        panic!()
    };
    let before = b.clone();
    assert_eq!(b.commit_model(p), Err(Reject::VersionConflict));
    assert_eq!(b, before);
}
#[test]
fn review_standalone_unlinked_provisional_ignores_cached_peer_final() {
    let local = LocalIntake::Recorded {
        receipt: "standalone-local".into(),
        provisional_weight: true,
        source_version: None,
        review_pending: false,
    };
    let p = project(
        Mode::Standalone,
        &local,
        PeerRead::Known {
            source: key(),
            eligible: false,
            stage: Stage::Final,
            version: "stale-peer".into(),
        },
        false,
    )
    .unwrap();
    assert_eq!(p.placement, Placement::Received);
    assert_eq!(p.action, NextAction::None);
    assert!(!p.physical_final_available);
    assert!(p.provisional_weight);
}
#[test]
fn review_manual_receipt_never_infers_physical_final_from_peer_cache() {
    let local = LocalIntake::ManualRecorded {
        receipt: "manual-local".into(),
    };
    let p = project(
        Mode::Integrated,
        &local,
        PeerRead::Known {
            source: key(),
            eligible: false,
            stage: Stage::Final,
            version: "unrelated-peer".into(),
        },
        false,
    )
    .unwrap();
    assert_eq!(p.placement, Placement::Received);
    assert_eq!(p.action, NextAction::None);
    assert!(!p.physical_final_available);
}
