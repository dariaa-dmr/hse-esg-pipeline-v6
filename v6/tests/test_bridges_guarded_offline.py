"""Pure, synthetic, offline regression checks for pinned Stage46F bridges.

No provider calls, real company records, reference fixtures or database writes.
This tests quarantine and GEO support authorization, not FULL E2E readiness.
"""
from copy import deepcopy
import json

import pytest

from esg_pipeline.evidence_policy import build_snapshot
from esg_pipeline.snapshot_geo_bridge import bridge
from esg_pipeline.spark_fin_staff_bridge import RAW_TYPES, merge_raw_spark_bundle


RAW_METRICS = [list(x) for x in RAW_TYPES.values()]


def financial_inputs():
    native = dict(run_id="RUN_NATIVE", as_of_date="2026-11-20T20:00:00+03:00",
                  cohort=["C1"], metrics=[["revenue", "ANNUAL_REVENUE",
                                        "LEGAL_ENTITY_UNCONSOLIDATED", "RUB"]],
                  observations=[], search=[], description_fields=[])
    raw = dict(run_id="SPARK_DIAGNOSTIC", as_of_date="2026-11-20T20:00:00+03:00",
               cohort=["C1"], metrics=deepcopy(RAW_METRICS), observations=[],
               search=[dict(company_id="C1", dimension=list(d), plan=["SPARK"],
                            executions={"SPARK": "FOUND"}) for d in RAW_METRICS])
    for i, (etype, dimension) in enumerate(RAW_TYPES.items(), 1):
        oid = f"SPARK_RAW_{i}"
        obs = dict(observation_id=oid, company_id="C1", metric=dimension[0],
                   measurement_semantics=dimension[1], entity_scope=dimension[2],
                   unit=dimension[3], source="SPARK", evidence_type=etype,
                   reference_year=2025, value="0" if i == 3 else str(100 * i),
                   origin="SOURCE", quality_status="REVIEW", evidence_ids=[oid],
                   validation=dict(successful_read=True, metric_established=True,
                                   period_established=True,
                                   measurement_semantics_established=False,
                                   entity_established=True, value_valid=True),
                   source_record=dict(xml_sha256="a" * 64, raw_value="0" if i == 3 else str(100 * i),
                                      source_observation_id=oid,
                                      company_candidate_id="C1", canonical_fact=False,
                                      budibase_publishable=False,
                                      evidence_policy_capability="NOT_ASSERTED",
                                      source_field={
                                          "SPARK_RAW_FINANCE_LINE_2110_UNVALIDATED": "FINANCE_2110_2025",
                                          "SPARK_RAW_FTS_INCOME_UNVALIDATED": "FTS_INCOME_2025",
                                          "SPARK_RAW_FTS_STAFF_UNVALIDATED": "FTS_STAFF_2025",
                                      }[etype],
                                      unit_in_xml="PERSONS_INFERRED" if i == 3 else "NOT_EXPLICIT"))
        raw["observations"].append(obs)
    return native, raw


def test_spark_quarantine_crosses_native_policy_without_promotion():
    native, raw = financial_inputs()
    native_before, raw_before = deepcopy(native), deepcopy(raw)
    merged = merge_raw_spark_bundle(native, raw)
    assert native == native_before and raw == raw_before
    assert merged["run_id"] == "RUN_NATIVE"  # diagnostic run ID is not substituted
    assert merged["spark_raw_input_run_id"] == "SPARK_DIAGNOSTIC"
    assert len(merged["observations"]) == 3
    policy = build_snapshot(merged)
    assert policy["budibase_writes"] == 0
    assert policy["release_status"] == "NOT_AUTHORIZED"
    assert len(policy["source_records"]) == 3
    assert all(o["trust"] == "QUARANTINED" for o in policy["observations"])
    views = [m for m in policy["companies"][0]["metrics"] if
             m["dimension"] in RAW_METRICS]
    assert len(views) == 3
    assert all(m["latest_verified"]["value"] is None and
               m["latest_source_reported"]["value"] is None and
               not m["description"]["authorized"] for m in views)


@pytest.mark.parametrize("mutation,exception", [
    (lambda b: b["observations"][0].update(quality_status="READY"),
     "SPARK_RAW_TRUST_PROMOTION_FORBIDDEN"),
    (lambda b: b["observations"][0]["source_record"].update(canonical_fact=True),
     "SPARK_RAW_PROVENANCE_OR_DISPOSITION_INVALID"),
    (lambda b: b["observations"][0].update(company_id="OTHER"),
     "SPARK_RAW_IDENTITY_INVALID"),
    (lambda b: b["observations"][0].update(value="999"),
     "SPARK_RAW_PROVENANCE_OR_DISPOSITION_INVALID"),
    (lambda b: b["observations"][0]["source_record"].update(xml_sha256="z" * 64),
     "SPARK_RAW_PROVENANCE_OR_DISPOSITION_INVALID"),
    (lambda b: b["observations"].append(deepcopy(b["observations"][0])),
     "SPARK_RAW_DUPLICATE_OBSERVATION"),
    (lambda b: b["search"].pop(), "SPARK_RAW_SEARCH_SCOPE_INCOMPLETE"),
])
def test_spark_bridge_rejects_noncompliant_raw_input(mutation, exception):
    native, raw = financial_inputs()
    mutation(raw)
    with pytest.raises(ValueError, match=exception):
        merge_raw_spark_bundle(native, raw)


def geo_inputs():
    fact = dict(source_registry_version="GEO_SOURCE_REGISTRY_V2",
                phase09_snapshot_candidate_ids_json='["N1"]',
                candidate_status="VERIFIED_SPARK_ONLY", approval_scope="LEGAL_ADDRESS",
                precision="ADDRESS", support_providers_json='["SPARK"]',
                native_approved_fact={"approval_status": "APPROVED_SHADOW",
                                      "candidate_status": "VERIFIED_SPARK_ONLY"})
    row = dict(company_candidate_id="C1", geography={
        "REGISTRATION": {"facts": [fact]}, "HEADQUARTERS": {"facts": []},
        "OPERATION": {"facts": []}}, source_records=[])
    candidate = dict(geo_verified_candidate_id="N1", company_candidate_id="C1",
                     semantic_role="REGISTRATION", candidate_status="VERIFIED_SPARK_ONLY",
                     verification_scope="LEGAL_ADDRESS", normalized_address="Московская область, адрес",
                     spark_geo_evidence_ids_json='["S1"]',
                     phase09_snapshot_candidate_ids_json="[]")
    evidence = dict(spark_geo_evidence_id="S1", company_candidate_id="C1",
                    semantic_role_claim="REGISTRATION", provider="SPARK",
                    evidence_type="SPARK_LEGAL_ADDRESS", evidence_status="ACCEPTED",
                    normalized_address="Московская область, адрес")
    refs = {"spark_evidence": {"artifact_id": "A1", "sha256": "a" * 64},
            "geo_evidence": {"artifact_id": "A2", "sha256": "b" * 64}}
    return [row], [candidate], [evidence], [], [], refs


def test_geo_v2_exact_typed_legal_address_resolves_and_does_not_modify_input():
    inputs = geo_inputs()
    frozen = deepcopy(inputs)
    result = bridge(*inputs)
    assert inputs == frozen
    row = result[0]
    fact = row["geography"]["REGISTRATION"]["facts"][0]
    assert fact["bridge_status"] == "RESOLVED_NATIVE_V2"
    assert fact["candidate_status"] == "VERIFIED"
    assert json.loads(fact["support_evidence_ids_json"]) == ["S1"]
    assert row["source_records"][0]["source_record_id"] == "GEO_NATIVE_S1"
    assert row["source_records"][0]["evidence_type"] == "SPARK_LEGAL_ADDRESS"


def test_geo_v2_unregistered_evidence_fails_closed():
    rows, candidates, spark, p09, evidence, refs = geo_inputs()
    spark[0]["evidence_type"] = "SPARK_UNSUPPORTED_TYPE"
    result = bridge(rows, candidates, spark, p09, evidence, refs)
    fact = result[0]["geography"]["REGISTRATION"]["facts"][0]
    assert fact["bridge_status"] == "CAPABILITY_UNRESOLVED"
    assert fact["candidate_status"] == "VERIFIED_SPARK_ONLY"  # never promoted
    assert result[0]["source_records"] == []


def test_geo_v2_identity_conflict_raises():
    rows, candidates, spark, p09, evidence, refs = geo_inputs()
    spark[0]["company_candidate_id"] = "OTHER"
    with pytest.raises(ValueError, match="BROKEN_POINTER"):
        bridge(rows, candidates, spark, p09, evidence, refs)


def test_geo_v2_missing_support_raises():
    rows, candidates, spark, p09, evidence, refs = geo_inputs()
    candidates[0]["spark_geo_evidence_ids_json"] = "[]"
    with pytest.raises(ValueError, match="BROKEN_POINTER"):
        bridge(rows, candidates, spark, p09, evidence, refs)


def test_geo_contextual_dadata_coordinates_do_not_become_verified():
    rows, candidates, spark, phase09, evidence, refs = geo_inputs()
    fact = rows[0]["geography"]["REGISTRATION"]["facts"][0]
    fact.update(candidate_status="VERIFIED_REGION_AGREEMENT_ADDRESS_REVIEW",
                approval_scope="REGION", precision="REGION",
                support_providers_json='["DADATA", "SPARK"]',
                native_approved_fact={"approval_status": "APPROVED_SHADOW",
                                      "candidate_status": "VERIFIED_REGION_AGREEMENT_ADDRESS_REVIEW"})
    candidates[0].update(candidate_status="VERIFIED_REGION_AGREEMENT_ADDRESS_REVIEW",
                         support_providers_json='["DADATA", "SPARK"]',
                         support_evidence_contracts_json=json.dumps([
                             {"provider": "DADATA", "evidence_type": "DADATA_LEGAL_ADDRESS"},
                             {"provider": "SPARK", "evidence_type": "SPARK_LEGAL_ADDRESS"}]),
                         phase09_snapshot_candidate_ids_json='["P1"]')
    phase09.append(dict(geo_snapshot_candidate_id="P1", company_candidate_id="C1",
                        semantic_role="REGISTRATION", verification_tier="VERIFIED",
                        precision="REGION", trusted_support_providers_json='["DADATA"]',
                        support_evidence_ids_json='["D1", "D2"]'))
    evidence.extend([
        dict(geo_evidence_id="D1", company_candidate_id="C1", provider="DADATA",
             evidence_type="DADATA_LEGAL_ADDRESS"),
        dict(geo_evidence_id="D2", company_candidate_id="C1", provider="DADATA",
             evidence_type="DADATA_LEGAL_ADDRESS_COORDINATES", latitude="55.7", longitude="37.6")
    ])
    output = bridge(rows, candidates, spark, phase09, evidence, refs)[0]
    f = output["geography"]["REGISTRATION"]["facts"][0]
    assert f["bridge_status"] == "RESOLVED_NATIVE_V2"
    assert json.loads(f["support_evidence_ids_json"]) == ["D1", "S1"]
    assert not any(s["evidence_type"] == "DADATA_LEGAL_ADDRESS_COORDINATES" for s in output["source_records"])
    assert f.get("latitude") in (None, "") and f.get("longitude") in (None, "")
