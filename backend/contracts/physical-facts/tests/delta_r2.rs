use serde_json::Value;
use teraflow_physical_facts::business::{models::*, services::*};
fn cases() -> Vec<Value> {
    serde_json::from_str(include_str!(
        "../../../../contracts/flow/incoming-physical-v1.delta-r2.json"
    ))
    .unwrap()
}
#[test]
fn targeted_review_deltas() {
    for v in cases() {
        let parsed = serde_json::from_value::<PhysicalFact>(v["event"].clone());
        let expected = v["expected"].as_str().unwrap();
        if expected == "ParseError" {
            assert!(parsed.is_err(), "{}", v["name"]);
            continue;
        }
        let fact = parsed.unwrap();
        let scope: Scope = serde_json::from_value(v["scope"].clone()).unwrap();
        let journal: Vec<PhysicalFact> = serde_json::from_value(v["journal"].clone()).unwrap();
        let actual = match assess(&scope, &journal, &fact) {
            Ok(d) => format!("{d:?}"),
            Err(e) => format!("{e:?}"),
        };
        assert_eq!(actual, expected, "{}", v["name"]);
    }
}
#[test]
fn lexical_integer_tokens_are_not_normalized_before_decode() {
    let v: Vec<Value> = serde_json::from_str(include_str!(
        "../../../../contracts/flow/incoming-physical-v1.lexical-r2.json"
    ))
    .unwrap();
    for case in v {
        assert!(
            serde_json::from_str::<PhysicalFact>(case["raw_json"].as_str().unwrap()).is_err(),
            "{}",
            case["name"]
        );
    }
}
#[test]
fn canonical_receipt_replay_does_not_invent_legacy_actor() {
    let v = cases()
        .into_iter()
        .find(|v| v["name"] == "new_correction_unknown_actor")
        .unwrap();
    let f: PhysicalFact = serde_json::from_value(v["event"].clone()).unwrap();
    assert_eq!(assess(&f.scope, &[f.clone()], &f), Ok(Decision::Replay));
}
