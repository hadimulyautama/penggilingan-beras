use serde_json::{Value, json};
use teraflow_physical_facts::business::{models::*, services::*};

fn vectors() -> Vec<Value> {
    serde_json::from_str(include_str!(
        "../../../../contracts/flow/incoming-physical-v1.vectors.json"
    ))
    .unwrap()
}
#[test]
fn shared_contract_vectors() {
    for v in vectors() {
        let name = v["name"].as_str().unwrap();
        let expected = v["expected"].as_str().unwrap();
        let parsed = serde_json::from_value::<PhysicalFact>(v["event"].clone());
        if expected == "ParseError" {
            assert!(parsed.is_err(), "{name}");
            continue;
        }
        let event = parsed.unwrap_or_else(|e| panic!("{name}: {e}"));
        let scope: Scope = serde_json::from_value(v["scope"].clone()).unwrap();
        let journal: Vec<PhysicalFact> = serde_json::from_value(v["journal"].clone()).unwrap();
        let decision = assess(&scope, &journal, &event);
        let actual = match decision {
            Ok(d) => format!("{d:?}"),
            Err(e) => format!("{e:?}"),
        };
        assert_eq!(actual, expected, "{name}");
    }
}
#[test]
fn typed_round_trip_preserves_canonical_snapshot() {
    for v in vectors() {
        if let Ok(event) = serde_json::from_value::<PhysicalFact>(v["event"].clone()) {
            let encoded = serde_json::to_value(&event).unwrap();
            assert_eq!(encoded, v["event"], "{}", v["name"]);
        }
    }
}
#[test]
fn rounded_snapshot_is_never_recomputed() {
    let v = vectors()
        .into_iter()
        .find(|v| v["name"] == "rounded_independent_results")
        .unwrap();
    let f: PhysicalFact = serde_json::from_value(v["event"].clone()).unwrap();
    assert_eq!(f.observations[0].mass_g - f.observations[1].mass_g, 10000);
    let r = f.result.unwrap();
    assert_eq!(
        (r.bridge_net_g, r.tare_total_g, r.goods_net_g),
        (10000, 13, 9988)
    );
    assert_ne!(r.bridge_net_g - r.tare_total_g, r.goods_net_g);
}
#[test]
fn semantic_replay_ignores_json_object_key_order() {
    let v = vectors()
        .into_iter()
        .find(|v| v["name"] == "initial_open")
        .unwrap();
    let f: PhysicalFact = serde_json::from_value(v["event"].clone()).unwrap();
    let reversed: Value =
        serde_json::from_str(&serde_json::to_string(&v["event"]).unwrap()).unwrap();
    let replay: PhysicalFact = serde_json::from_value(reversed).unwrap();
    assert_eq!(
        assess(&f.scope, &[f.clone()], &replay),
        Ok(Decision::Replay)
    );
}
#[test]
fn unknown_nested_metadata_is_not_silently_accepted() {
    let v = vectors()
        .into_iter()
        .find(|v| v["name"] == "initial_open")
        .unwrap();
    for key in ["scope", "ticket", "actor"] {
        let mut bad = v["event"].clone();
        bad[key]["unexpected"] = json!(true);
        assert!(
            serde_json::from_value::<PhysicalFact>(bad).is_err(),
            "{key}"
        );
    }
}
#[test]
fn no_cross_feed_event_reuse() {
    let v = vectors()
        .into_iter()
        .find(|v| v["name"] == "initial_open")
        .unwrap();
    let old: PhysicalFact = serde_json::from_value(v["event"].clone()).unwrap();
    let mut other = old.clone();
    other.ticket.key = "different-ticket".into();
    assert_eq!(
        assess(&old.scope, &[old.clone()], &other),
        Err(Error::ImmutableConflict)
    );
}
#[test]
fn every_nullable_field_is_required_by_decoder() {
    let v = vectors()
        .into_iter()
        .find(|v| v["name"] == "initial_open")
        .unwrap();
    for key in [
        "physical_cycle_ref",
        "predecessor",
        "result",
        "correction_reason",
    ] {
        let mut bad = v["event"].clone();
        bad.as_object_mut().unwrap().remove(key);
        assert!(
            serde_json::from_value::<PhysicalFact>(bad).is_err(),
            "{key}"
        );
    }
    let mut bad = v["event"].clone();
    bad["observations"][0]
        .as_object_mut()
        .unwrap()
        .remove("recorded_at_ms");
    assert!(serde_json::from_value::<PhysicalFact>(bad).is_err());
}
