use serde_json::{Value, json};
use teraflow_physical_facts::business::models::*;
fn good() -> Value {
    serde_json::from_str(include_str!(
        "../../../../contracts/flow/incoming-physical-v1.example.json"
    ))
    .unwrap()
}
fn positional(v: &Value, keys: &[&str]) -> Value {
    Value::Array(keys.iter().map(|k| v[*k].clone()).collect())
}
#[test]
fn contract_objects_reject_positional_arrays_from_raw_json() {
    let source = good();
    let cases = [
        ("/scope", vec!["issuer_instance", "company_ref", "room_ref"]),
        ("/ticket", vec!["namespace", "instance", "key"]),
        ("/actor/subject", vec!["namespace", "instance", "key"]),
        (
            "/observations/0",
            vec!["id", "role", "mass_g", "recorded_at_ms", "actor"],
        ),
        (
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
    ];
    for (pointer, fields) in cases {
        let mut bad = source.clone();
        let array = positional(source.pointer(pointer).unwrap(), &fields);
        *bad.pointer_mut(pointer).unwrap() = array;
        assert!(
            serde_json::from_slice::<PhysicalFact>(&serde_json::to_vec(&bad).unwrap()).is_err(),
            "{pointer}"
        );
    }
    let fields = [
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
    let root = positional(&source, &fields);
    assert!(serde_json::from_slice::<PhysicalFact>(&serde_json::to_vec(&root).unwrap()).is_err());
}
#[test]
fn actor_enum_and_both_subject_variants_are_object_only() {
    let source = good();
    for kind in ["human", "service"] {
        let mut bad = source.clone();
        let subject = positional(
            &source["actor"]["subject"],
            &["namespace", "instance", "key"],
        );
        bad["actor"] = json!({"kind":kind,"subject":subject});
        assert!(
            serde_json::from_slice::<PhysicalFact>(&serde_json::to_vec(&bad).unwrap()).is_err(),
            "{kind}"
        );
    }
    for pointer in ["/actor", "/observations/0/actor", "/observations/1/actor"] {
        let mut bad = source.clone();
        *bad.pointer_mut(pointer).unwrap() = json!(["legacy_unknown"]);
        assert!(
            serde_json::from_slice::<PhysicalFact>(&serde_json::to_vec(&bad).unwrap()).is_err(),
            "{pointer}"
        );
    }
    let mut bad = source;
    bad["stage"] = json!(["final"]);
    assert!(serde_json::from_slice::<PhysicalFact>(&serde_json::to_vec(&bad).unwrap()).is_err());
}
#[test]
fn duplicate_keys_are_rejected_before_any_normalization() {
    let raw = serde_json::to_string(&good()).unwrap();
    for member in [
        "\"event_id\":\"evt-final-A\"",
        "\"company_ref\":\"demo-A\"",
        "\"kind\":\"human\"",
        "\"key\":\"demo-operator\"",
        "\"mass_g\":15000000",
        "\"goods_net_g\":9990000",
    ] {
        assert!(raw.contains(member));
        let duplicate = raw.replacen(member, &format!("{member},{member}"), 1);
        assert!(
            serde_json::from_slice::<PhysicalFact>(duplicate.as_bytes()).is_err(),
            "{member}"
        );
    }
}
#[test]
fn canonical_objects_and_real_arrays_preserve_all_values() {
    let raw =
        include_bytes!("../../../../contracts/flow/incoming-physical-v1.precision-example.json");
    let fact: PhysicalFact = serde_json::from_slice(raw).unwrap();
    assert_eq!(fact.observations.len(), 2);
    assert_eq!(fact.selected_observation_ids, vec!["read-1", "read-2"]);
    let result = fact.result.as_ref().unwrap();
    assert_eq!(
        (result.bridge_net_g, result.tare_total_g, result.goods_net_g),
        (10000, 13, 9988)
    );
    assert_eq!(
        serde_json::to_value(fact).unwrap(),
        serde_json::from_slice::<Value>(raw).unwrap()
    );
}
#[test]
fn unknown_fields_stay_rejected_by_private_object_helpers() {
    for pointer in [
        "/scope",
        "/ticket",
        "/actor",
        "/actor/subject",
        "/observations/0",
        "/observations/0/actor",
        "/result",
    ] {
        let mut bad = good();
        bad.pointer_mut(pointer)
            .unwrap()
            .as_object_mut()
            .unwrap()
            .insert("unexpected".into(), json!(true));
        assert!(
            serde_json::from_slice::<PhysicalFact>(&serde_json::to_vec(&bad).unwrap()).is_err(),
            "{pointer}"
        );
    }
    for field in ["reference_g", "difference_g"] {
        let mut bad = good();
        bad["result"].as_object_mut().unwrap().remove(field);
        assert!(
            serde_json::from_slice::<PhysicalFact>(&serde_json::to_vec(&bad).unwrap()).is_err(),
            "{field}"
        );
    }
}

#[test]
fn string_enums_reject_externally_tagged_maps() {
    let source = good();
    for (pointer, variant) in [
        ("/family", "incoming"),
        ("/mode", "two_reading"),
        ("/stage", "final"),
        ("/observations/0/role", "first"),
    ] {
        let mut bad = source.clone();
        *bad.pointer_mut(pointer).unwrap() = json!({variant: null});
        assert!(
            serde_json::from_slice::<PhysicalFact>(&serde_json::to_vec(&bad).unwrap()).is_err(),
            "{pointer}"
        );
    }
}

#[test]
fn string_enums_round_trip_every_variant() {
    fn check<T: serde::Serialize + serde::de::DeserializeOwned + std::fmt::Debug + PartialEq>(
        value: T,
        wire: &str,
    ) {
        let json = serde_json::to_value(&value).unwrap();
        assert_eq!(json, Value::String(wire.into()));
        let decoded: T = serde_json::from_value(json).unwrap();
        assert_eq!(decoded, value);
    }
    check(Stage::Open, "open");
    check(Stage::Provisional, "provisional");
    check(Stage::Final, "final");
    check(Family::Incoming, "incoming");
    check(Mode::TwoReading, "two_reading");
    check(Mode::Partai, "partai");
    check(ObservationRole::First, "first");
    check(ObservationRole::Second, "second");
    check(ObservationRole::Partai, "partai");
}
