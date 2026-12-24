use serde_json::{Value, json};
use teraflow_physical_facts::business::{models::*, services::*};

fn fixture(name: &str) -> Value {
    let rows: Vec<Value> = serde_json::from_str(include_str!(
        "../../../../contracts/flow/incoming-physical-v1.vectors.json"
    ))
    .unwrap();
    rows.into_iter().find(|v| v["name"] == name).unwrap()
}
#[test]
fn legacy_actor_unknown_fields_rejected_at_both_locations() {
    let good = fixture("initial_open")["event"].clone();
    for pointer in ["/actor", "/observations/0/actor"] {
        let mut bad = good.clone();
        *bad.pointer_mut(pointer).unwrap() = json!({"kind":"legacy_unknown","unexpected":true});
        assert!(
            serde_json::from_value::<PhysicalFact>(bad).is_err(),
            "{pointer}"
        );
    }
}
#[test]
fn empty_legacy_struct_preserves_historical_wire_shape() {
    let mut good = fixture("initial_open")["event"].clone();
    good["actor"] = json!({"kind":"legacy_unknown"});
    let fact: PhysicalFact = serde_json::from_value(good.clone()).unwrap();
    assert!(matches!(fact.actor, Actor::LegacyUnknown {}));
    assert_eq!(serde_json::to_value(fact).unwrap(), good);
}
#[test]
fn refinal_after_reopening_retains_correction_requirements() {
    let case = fixture("correction_append_only_candidate");
    let mut history: Vec<PhysicalFact> = serde_json::from_value(case["journal"].clone()).unwrap();
    let final_fact: PhysicalFact = serde_json::from_value(case["event"].clone()).unwrap();
    let scope = final_fact.scope.clone();
    let mut reopened = final_fact.clone();
    reopened.event_id = "evt-reopen".into();
    reopened.stage = Stage::Provisional;
    reopened.result = None;
    assert_eq!(
        assess(&scope, &history, &reopened),
        Ok(Decision::CorrectionCandidate)
    );
    history.push(reopened.clone());
    let mut refinal = final_fact;
    refinal.event_id = "evt-refinal".into();
    refinal.version = "opaque:five".into();
    refinal.sequence = 5;
    refinal.predecessor = Some(reopened.version);
    refinal.correction_reason = None;
    assert_eq!(
        assess(&scope, &history, &refinal),
        Err(Error::ReasonRequired)
    );
    refinal.correction_reason = Some("Hasil koreksi ditetapkan pemilik".into());
    let actor = refinal.actor.clone();
    refinal.actor = Actor::LegacyUnknown {};
    assert_eq!(
        assess(&scope, &history, &refinal),
        Err(Error::CorrectionActorRequired)
    );
    refinal.actor = actor;
    assert_eq!(
        assess(&scope, &history, &refinal),
        Ok(Decision::CorrectionCandidate)
    );
}
#[test]
fn unrelated_feed_final_is_not_a_previous_finalization() {
    let case = fixture("final_after_raw");
    let mut history: Vec<PhysicalFact> = serde_json::from_value(case["journal"].clone()).unwrap();
    let fact: PhysicalFact = serde_json::from_value(case["event"].clone()).unwrap();
    let mut other = fact.clone();
    other.ticket.key = "another-ticket".into();
    other.ticket_number = "SYNTH-ANOTHER".into();
    other.event_id = "evt-other".into();
    other.version = "opaque:other".into();
    other.sequence = 1;
    other.predecessor = None;
    history.push(other);
    assert_eq!(assess(&fact.scope, &history, &fact), Ok(Decision::Advance));
}
