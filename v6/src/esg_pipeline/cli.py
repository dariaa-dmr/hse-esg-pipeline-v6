from __future__ import annotations
import argparse
from pathlib import Path
import json

from .foundation import Foundation
from .phase01 import run_phase01
from .phase02 import run_phase02, append_phase02_shadow
from .phase03 import run_phase03, append_phase03_shadow
from .phase04 import run_phase04, append_phase04_shadow
from .phase05 import run_phase05, append_phase05_shadow
from .phase06 import run_phase06, append_phase06_shadow
from .phase07 import run_phase07, append_phase07_shadow
from .phase08 import run_phase08, append_phase08_shadow
from .phase09 import run_phase09, append_phase09_shadow
from .phase10 import run_phase10, append_phase10_shadow, append_phase10_shadow_v2
from .geo_approval import run_phase11, append_phase11_shadow


def foundation(args):
    root = Path(args.runtime).resolve()
    ddl = Path(args.ddl).resolve()
    return Foundation(root, ddl)


def main(argv=None):
    p = argparse.ArgumentParser(prog='esg-v6')
    p.add_argument('--runtime', default='runtime')
    p.add_argument('--ddl', default='database/registry.sql')
    sub = p.add_subparsers(dest='cmd', required=True)

    sp = sub.add_parser('enrich-snapshot', help='Run repeatable RFSD then assemble unpublished snapshot')
    sp.add_argument('--run-id', required=True)
    sp.add_argument('--target-year', required=True, type=int)
    sp.add_argument('--cache', required=True)
    group=sp.add_mutually_exclusive_group(required=True)
    group.add_argument('--catalog')
    group.add_argument('--metadata-template')
    sp.add_argument('--verified-revenue')
    sp.add_argument('--employees')

    sp = sub.add_parser('snapshot-build', help='Assemble an unpublished company snapshot candidate')
    sp.add_argument('--run-id', required=True)
    sp.add_argument('--target-year', type=int, required=True)
    sp.add_argument('--employees')

    sp = sub.add_parser('rfsd-collect', help='Primary RFSD path: repeatable discovery, collection and financial projection')
    sp.add_argument('--run-id', required=True)
    sp.add_argument('--target-year', required=True, type=int)
    sp.add_argument('--cache', required=True)
    group = sp.add_mutually_exclusive_group(required=True)
    group.add_argument('--catalog')
    group.add_argument('--metadata-template')
    sp.add_argument('--verified-revenue')

    sp = sub.add_parser('rfsd-append', help='Compatibility only: offline single-file RFSD append')
    sp.add_argument('--run-id', required=True)
    sp.add_argument('--input', required=True)
    sp.add_argument('--source-metadata', required=True)
    sp.add_argument('--target-year', type=int, default=2025)
    sp.add_argument('--verified-revenue')

    sp = sub.add_parser('phase01-run', help='Run immutable intake + v5.5-compatible parsing/source identity')
    sp.add_argument('--input', required=True)
    sp.add_argument('--parent-run-id')
    sp.add_argument('--notes')

    sp = sub.add_parser('phase02-run', help='Run Phase01 plus non-gating structural validation shadow stage')
    sp.add_argument('--input', required=True)
    sp.add_argument('--policy')
    sp.add_argument('--parent-run-id')
    sp.add_argument('--notes')

    sp = sub.add_parser('phase02-append', help='Append Phase02 shadow validation to an existing successful Phase01 run')
    sp.add_argument('--run-id', required=True)
    sp.add_argument('--policy')

    sp = sub.add_parser('phase03-run', help='Run through Phase03 non-gating taxonomy validation shadow stage')
    sp.add_argument('--input', required=True)
    sp.add_argument('--structural-policy')
    sp.add_argument('--taxonomy-policy')
    sp.add_argument('--taxonomy-reference')
    sp.add_argument('--parent-run-id')
    sp.add_argument('--notes')

    sp = sub.add_parser('phase03-append', help='Append Phase03 taxonomy shadow validation to an existing Phase02 run')
    sp.add_argument('--run-id', required=True)
    sp.add_argument('--taxonomy-policy')
    sp.add_argument('--taxonomy-reference')


    sp = sub.add_parser('phase04-run', help='Run through Phase04 offline non-gating Dadata evidence shadow stage')
    sp.add_argument('--input', required=True)
    sp.add_argument('--structural-policy')
    sp.add_argument('--taxonomy-policy')
    sp.add_argument('--taxonomy-reference')
    sp.add_argument('--dadata-policy')
    sp.add_argument('--response-bundle')
    sp.add_argument('--parent-run-id')
    sp.add_argument('--notes')

    sp = sub.add_parser('phase04-append', help='Append Phase04 offline Dadata evidence shadow validation to an existing Phase03 run')
    sp.add_argument('--run-id', required=True)
    sp.add_argument('--dadata-policy')
    sp.add_argument('--response-bundle')

    sp = sub.add_parser('phase05-run', help='Run through Phase05 non-gating company resolution shadow stage')
    sp.add_argument('--input', required=True)
    sp.add_argument('--structural-policy')
    sp.add_argument('--taxonomy-policy')
    sp.add_argument('--taxonomy-reference')
    sp.add_argument('--dadata-policy')
    sp.add_argument('--response-bundle')
    sp.add_argument('--company-resolution-policy')
    sp.add_argument('--parent-run-id')
    sp.add_argument('--notes')

    sp = sub.add_parser('phase05-append', help='Append Phase05 company resolution shadow stage to an existing Phase04 run')
    sp.add_argument('--run-id', required=True)
    sp.add_argument('--company-resolution-policy')

    sp = sub.add_parser('phase06-run', help='Run through Phase06 non-gating GEO evidence shadow stage')
    sp.add_argument('--input', required=True)
    sp.add_argument('--structural-policy')
    sp.add_argument('--taxonomy-policy')
    sp.add_argument('--taxonomy-reference')
    sp.add_argument('--dadata-policy')
    sp.add_argument('--response-bundle')
    sp.add_argument('--company-resolution-policy')
    sp.add_argument('--geo-evidence-policy')
    sp.add_argument('--parent-run-id')
    sp.add_argument('--notes')

    sp = sub.add_parser('phase06-append', help='Append Phase06 GEO evidence shadow stage to an existing Phase05 run')
    sp.add_argument('--run-id', required=True)
    sp.add_argument('--geo-evidence-policy')

    sp = sub.add_parser('phase07-run', help='Run through Phase07 non-gating GEO location normalization shadow stage')
    sp.add_argument('--input', required=True)
    sp.add_argument('--structural-policy')
    sp.add_argument('--taxonomy-policy')
    sp.add_argument('--taxonomy-reference')
    sp.add_argument('--dadata-policy')
    sp.add_argument('--response-bundle')
    sp.add_argument('--company-resolution-policy')
    sp.add_argument('--geo-evidence-policy')
    sp.add_argument('--geo-normalization-policy')
    sp.add_argument('--region-reference')
    sp.add_argument('--parent-run-id')
    sp.add_argument('--notes')

    sp = sub.add_parser('phase07-append', help='Append Phase07 GEO location normalization shadow stage to an existing Phase06 run')
    sp.add_argument('--run-id', required=True)
    sp.add_argument('--geo-normalization-policy')
    sp.add_argument('--region-reference')

    sp = sub.add_parser('phase08-run', help='Run through Phase08 non-gating GEO semantic resolution shadow stage')
    sp.add_argument('--input', required=True)
    sp.add_argument('--structural-policy')
    sp.add_argument('--taxonomy-policy')
    sp.add_argument('--taxonomy-reference')
    sp.add_argument('--dadata-policy')
    sp.add_argument('--response-bundle')
    sp.add_argument('--company-resolution-policy')
    sp.add_argument('--geo-evidence-policy')
    sp.add_argument('--geo-normalization-policy')
    sp.add_argument('--region-reference')
    sp.add_argument('--geo-semantic-policy')
    sp.add_argument('--parent-run-id')
    sp.add_argument('--notes')

    sp = sub.add_parser('phase08-append', help='Append Phase08 GEO semantic resolution shadow stage to an existing Phase07 run')
    sp.add_argument('--run-id', required=True)
    sp.add_argument('--geo-semantic-policy')

    sp = sub.add_parser('phase09-run', help='Run through Phase09 GEO candidate gate/adjudication shadow stage')
    sp.add_argument('--input', required=True)
    sp.add_argument('--structural-policy')
    sp.add_argument('--taxonomy-policy')
    sp.add_argument('--taxonomy-reference')
    sp.add_argument('--dadata-policy')
    sp.add_argument('--response-bundle')
    sp.add_argument('--company-resolution-policy')
    sp.add_argument('--geo-evidence-policy')
    sp.add_argument('--geo-normalization-policy')
    sp.add_argument('--region-reference')
    sp.add_argument('--geo-semantic-policy')
    sp.add_argument('--geo-gate-policy')
    sp.add_argument('--parent-run-id')
    sp.add_argument('--notes')

    sp = sub.add_parser('phase09-append', help='Append Phase09 GEO candidate gate/adjudication shadow stage to an existing Phase08 run')
    sp.add_argument('--run-id', required=True)
    sp.add_argument('--geo-gate-policy')

    sp = sub.add_parser('phase10-run', help='Run through Phase10 offline SPARK GEO evidence completion shadow stage')
    sp.add_argument('--input', required=True)
    sp.add_argument('--structural-policy')
    sp.add_argument('--taxonomy-policy')
    sp.add_argument('--taxonomy-reference')
    sp.add_argument('--dadata-policy')
    sp.add_argument('--response-bundle')
    sp.add_argument('--company-resolution-policy')
    sp.add_argument('--geo-evidence-policy')
    sp.add_argument('--geo-normalization-policy')
    sp.add_argument('--region-reference')
    sp.add_argument('--geo-semantic-policy')
    sp.add_argument('--geo-gate-policy')
    sp.add_argument('--spark-geo-bundle')
    sp.add_argument('--spark-geo-completion-policy')
    sp.add_argument('--spark-structure-bundle')
    sp.add_argument('--spark-geo-completion-policy-v2')
    sp.add_argument('--parent-run-id')
    sp.add_argument('--notes')

    sp = sub.add_parser('phase10-append', help='Append Phase10 offline SPARK GEO evidence completion to an existing Phase09 run')
    sp.add_argument('--run-id', required=True)
    sp.add_argument('--spark-geo-bundle')
    sp.add_argument('--spark-geo-completion-policy')
    sp.add_argument('--spark-structure-bundle')
    sp.add_argument('--spark-geo-completion-policy-v2')
    sp.add_argument('--region-reference')

    sp = sub.add_parser('phase11-run', help='Run Phase01-10 plus GEO approval policy and approved-facts shadow')
    sp.add_argument('--input', required=True)
    sp.add_argument('--structural-policy')
    sp.add_argument('--taxonomy-policy')
    sp.add_argument('--taxonomy-reference')
    sp.add_argument('--dadata-policy')
    sp.add_argument('--response-bundle')
    sp.add_argument('--company-resolution-policy')
    sp.add_argument('--geo-evidence-policy')
    sp.add_argument('--geo-normalization-policy')
    sp.add_argument('--region-reference')
    sp.add_argument('--geo-semantic-policy')
    sp.add_argument('--geo-gate-policy')
    sp.add_argument('--spark-geo-bundle')
    sp.add_argument('--spark-geo-completion-policy')
    sp.add_argument('--spark-structure-bundle')
    sp.add_argument('--spark-geo-completion-policy-v2')
    sp.add_argument('--geo-approval-policy')
    sp.add_argument('--geo-source-registry')
    sp.add_argument('--temporal-evidence')
    sp.add_argument('--parent-run-id')
    sp.add_argument('--notes')

    sp = sub.add_parser('phase11-append', help='Append GEO approval shadow to an existing Phase10 run')
    sp.add_argument('--run-id', required=True)
    sp.add_argument('--geo-approval-policy')
    sp.add_argument('--geo-source-registry')
    sp.add_argument('--temporal-evidence')

    sp = sub.add_parser('create-run')
    sp.add_argument('--code-version', required=True)
    sp.add_argument('--config-hash', required=True)
    sp.add_argument('--parent-run-id')

    sp = sub.add_parser('ingest')
    sp.add_argument('--run-id', required=True)
    sp.add_argument('--file', required=True)

    sp = sub.add_parser('start-stage')
    sp.add_argument('--run-id', required=True)
    sp.add_argument('--stage', required=True)
    sp.add_argument('--code-version', required=True)
    sp.add_argument('--config-hash', required=True)
    sp.add_argument('--policy-version')

    sp = sub.add_parser('finish-stage')
    sp.add_argument('--stage-run-id', required=True)
    sp.add_argument('--status', default='SUCCEEDED')

    sp = sub.add_parser('status')
    sp.add_argument('--run-id')

    sp = sub.add_parser('verify-artifacts')
    sp.add_argument('--run-id', required=True)

    sp = sub.add_parser('approve-release')
    sp.add_argument('--release-id', required=True)

    sp = sub.add_parser('rollback')
    sp.add_argument('--release-id', required=True)

    args = p.parse_args(argv)
    if args.cmd == 'enrich-snapshot':
        from .rfsd_collect_stage import append_collection
        from .snapshot_stage import append_snapshot
        rfsd=append_collection(args.run_id,args.runtime,args.ddl,catalog_path=args.catalog,
            metadata_template=args.metadata_template,verified_path=args.verified_revenue,
            target_year=args.target_year,cache=args.cache)
        if rfsd['stage_status']=='FAILED':
            print(json.dumps({'rfsd':rfsd,'snapshot':'NOT_RUN'},ensure_ascii=False,indent=2))
            raise SystemExit(2)
        snapshot=append_snapshot(args.run_id,args.runtime,args.ddl,target_year=args.target_year,employees_path=args.employees)
        print(json.dumps({'rfsd':rfsd,'snapshot':snapshot},ensure_ascii=False,indent=2))
        return
    if args.cmd == 'snapshot-build':
        from .snapshot_stage import append_snapshot
        result=append_snapshot(args.run_id,args.runtime,args.ddl,target_year=args.target_year,employees_path=args.employees)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        return
    if args.cmd == 'rfsd-collect':
        from .rfsd_collect_stage import append_collection
        result = append_collection(args.run_id, Path(args.runtime), Path(args.ddl),
            catalog_path=args.catalog, metadata_template=args.metadata_template,
            verified_path=args.verified_revenue, target_year=args.target_year, cache=args.cache)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if result['stage_status'] == 'FAILED':
            raise SystemExit(2)
        return
    if args.cmd == 'rfsd-append':
        from .rfsd_stage import append_rfsd_shadow
        result = append_rfsd_shadow(args.run_id, Path(args.runtime), Path(args.ddl), input_path=Path(args.input), metadata_path=Path(args.source_metadata), target_year=args.target_year, verified_path=Path(args.verified_revenue) if args.verified_revenue else None)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    if args.cmd == 'phase01-run':
        result = run_phase01(Path(args.input), Path(args.runtime), Path(args.ddl), parent_run_id=args.parent_run_id, notes=args.notes)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    if args.cmd == 'phase02-run':
        result = run_phase02(Path(args.input), Path(args.runtime), Path(args.ddl), policy_path=Path(args.policy) if args.policy else None, parent_run_id=args.parent_run_id, notes=args.notes)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    if args.cmd == 'phase02-append':
        result = append_phase02_shadow(args.run_id, Path(args.runtime), Path(args.ddl), policy_path=Path(args.policy) if args.policy else None)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    if args.cmd == 'phase03-run':
        result = run_phase03(Path(args.input), Path(args.runtime), Path(args.ddl), structural_policy_path=Path(args.structural_policy) if args.structural_policy else None, taxonomy_policy_path=Path(args.taxonomy_policy) if args.taxonomy_policy else None, reference_path=Path(args.taxonomy_reference) if args.taxonomy_reference else None, parent_run_id=args.parent_run_id, notes=args.notes)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    if args.cmd == 'phase03-append':
        result = append_phase03_shadow(args.run_id, Path(args.runtime), Path(args.ddl), policy_path=Path(args.taxonomy_policy) if args.taxonomy_policy else None, reference_path=Path(args.taxonomy_reference) if args.taxonomy_reference else None)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return


    if args.cmd == 'phase04-run':
        result = run_phase04(Path(args.input), Path(args.runtime), Path(args.ddl), structural_policy_path=Path(args.structural_policy) if args.structural_policy else None, taxonomy_policy_path=Path(args.taxonomy_policy) if args.taxonomy_policy else None, taxonomy_reference_path=Path(args.taxonomy_reference) if args.taxonomy_reference else None, dadata_policy_path=Path(args.dadata_policy) if args.dadata_policy else None, response_bundle_path=Path(args.response_bundle) if args.response_bundle else None, parent_run_id=args.parent_run_id, notes=args.notes)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    if args.cmd == 'phase04-append':
        result = append_phase04_shadow(args.run_id, Path(args.runtime), Path(args.ddl), policy_path=Path(args.dadata_policy) if args.dadata_policy else None, response_bundle_path=Path(args.response_bundle) if args.response_bundle else None)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    if args.cmd == 'phase05-run':
        result = run_phase05(Path(args.input), Path(args.runtime), Path(args.ddl), structural_policy_path=Path(args.structural_policy) if args.structural_policy else None, taxonomy_policy_path=Path(args.taxonomy_policy) if args.taxonomy_policy else None, taxonomy_reference_path=Path(args.taxonomy_reference) if args.taxonomy_reference else None, dadata_policy_path=Path(args.dadata_policy) if args.dadata_policy else None, response_bundle_path=Path(args.response_bundle) if args.response_bundle else None, company_resolution_policy_path=Path(args.company_resolution_policy) if args.company_resolution_policy else None, parent_run_id=args.parent_run_id, notes=args.notes)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    if args.cmd == 'phase05-append':
        result = append_phase05_shadow(args.run_id, Path(args.runtime), Path(args.ddl), policy_path=Path(args.company_resolution_policy) if args.company_resolution_policy else None)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    if args.cmd == 'phase06-run':
        result = run_phase06(Path(args.input), Path(args.runtime), Path(args.ddl), structural_policy_path=Path(args.structural_policy) if args.structural_policy else None, taxonomy_policy_path=Path(args.taxonomy_policy) if args.taxonomy_policy else None, taxonomy_reference_path=Path(args.taxonomy_reference) if args.taxonomy_reference else None, dadata_policy_path=Path(args.dadata_policy) if args.dadata_policy else None, response_bundle_path=Path(args.response_bundle) if args.response_bundle else None, company_resolution_policy_path=Path(args.company_resolution_policy) if args.company_resolution_policy else None, geo_evidence_policy_path=Path(args.geo_evidence_policy) if args.geo_evidence_policy else None, parent_run_id=args.parent_run_id, notes=args.notes)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    if args.cmd == 'phase06-append':
        result = append_phase06_shadow(args.run_id, Path(args.runtime), Path(args.ddl), policy_path=Path(args.geo_evidence_policy) if args.geo_evidence_policy else None)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    if args.cmd == 'phase07-run':
        result = run_phase07(
            Path(args.input), Path(args.runtime), Path(args.ddl),
            structural_policy_path=Path(args.structural_policy) if args.structural_policy else None,
            taxonomy_policy_path=Path(args.taxonomy_policy) if args.taxonomy_policy else None,
            taxonomy_reference_path=Path(args.taxonomy_reference) if args.taxonomy_reference else None,
            dadata_policy_path=Path(args.dadata_policy) if args.dadata_policy else None,
            response_bundle_path=Path(args.response_bundle) if args.response_bundle else None,
            company_resolution_policy_path=Path(args.company_resolution_policy) if args.company_resolution_policy else None,
            geo_evidence_policy_path=Path(args.geo_evidence_policy) if args.geo_evidence_policy else None,
            geo_normalization_policy_path=Path(args.geo_normalization_policy) if args.geo_normalization_policy else None,
            region_reference_path=Path(args.region_reference) if args.region_reference else None,
            parent_run_id=args.parent_run_id, notes=args.notes,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    if args.cmd == 'phase07-append':
        result = append_phase07_shadow(
            args.run_id, Path(args.runtime), Path(args.ddl),
            policy_path=Path(args.geo_normalization_policy) if args.geo_normalization_policy else None,
            region_reference_path=Path(args.region_reference) if args.region_reference else None,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    if args.cmd == 'phase08-run':
        result = run_phase08(
            Path(args.input), Path(args.runtime), Path(args.ddl),
            structural_policy_path=Path(args.structural_policy) if args.structural_policy else None,
            taxonomy_policy_path=Path(args.taxonomy_policy) if args.taxonomy_policy else None,
            taxonomy_reference_path=Path(args.taxonomy_reference) if args.taxonomy_reference else None,
            dadata_policy_path=Path(args.dadata_policy) if args.dadata_policy else None,
            response_bundle_path=Path(args.response_bundle) if args.response_bundle else None,
            company_resolution_policy_path=Path(args.company_resolution_policy) if args.company_resolution_policy else None,
            geo_evidence_policy_path=Path(args.geo_evidence_policy) if args.geo_evidence_policy else None,
            geo_normalization_policy_path=Path(args.geo_normalization_policy) if args.geo_normalization_policy else None,
            region_reference_path=Path(args.region_reference) if args.region_reference else None,
            geo_semantic_policy_path=Path(args.geo_semantic_policy) if args.geo_semantic_policy else None,
            parent_run_id=args.parent_run_id, notes=args.notes,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    if args.cmd == 'phase08-append':
        result = append_phase08_shadow(
            args.run_id, Path(args.runtime), Path(args.ddl),
            policy_path=Path(args.geo_semantic_policy) if args.geo_semantic_policy else None,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    if args.cmd == 'phase09-run':
        result = run_phase09(
            Path(args.input), Path(args.runtime), Path(args.ddl),
            structural_policy_path=Path(args.structural_policy) if args.structural_policy else None,
            taxonomy_policy_path=Path(args.taxonomy_policy) if args.taxonomy_policy else None,
            taxonomy_reference_path=Path(args.taxonomy_reference) if args.taxonomy_reference else None,
            dadata_policy_path=Path(args.dadata_policy) if args.dadata_policy else None,
            response_bundle_path=Path(args.response_bundle) if args.response_bundle else None,
            company_resolution_policy_path=Path(args.company_resolution_policy) if args.company_resolution_policy else None,
            geo_evidence_policy_path=Path(args.geo_evidence_policy) if args.geo_evidence_policy else None,
            geo_normalization_policy_path=Path(args.geo_normalization_policy) if args.geo_normalization_policy else None,
            region_reference_path=Path(args.region_reference) if args.region_reference else None,
            geo_semantic_policy_path=Path(args.geo_semantic_policy) if args.geo_semantic_policy else None,
            geo_gate_policy_path=Path(args.geo_gate_policy) if args.geo_gate_policy else None,
            parent_run_id=args.parent_run_id, notes=args.notes,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    if args.cmd == 'phase09-append':
        result = append_phase09_shadow(
            args.run_id, Path(args.runtime), Path(args.ddl),
            policy_path=Path(args.geo_gate_policy) if args.geo_gate_policy else None,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    if args.cmd == 'phase10-run':
        result = run_phase10(
            Path(args.input), Path(args.runtime), Path(args.ddl),
            structural_policy_path=Path(args.structural_policy) if args.structural_policy else None,
            taxonomy_policy_path=Path(args.taxonomy_policy) if args.taxonomy_policy else None,
            taxonomy_reference_path=Path(args.taxonomy_reference) if args.taxonomy_reference else None,
            dadata_policy_path=Path(args.dadata_policy) if args.dadata_policy else None,
            response_bundle_path=Path(args.response_bundle) if args.response_bundle else None,
            company_resolution_policy_path=Path(args.company_resolution_policy) if args.company_resolution_policy else None,
            geo_evidence_policy_path=Path(args.geo_evidence_policy) if args.geo_evidence_policy else None,
            geo_normalization_policy_path=Path(args.geo_normalization_policy) if args.geo_normalization_policy else None,
            region_reference_path=Path(args.region_reference) if args.region_reference else None,
            geo_semantic_policy_path=Path(args.geo_semantic_policy) if args.geo_semantic_policy else None,
            geo_gate_policy_path=Path(args.geo_gate_policy) if args.geo_gate_policy else None,
            spark_geo_bundle_path=Path(args.spark_geo_bundle) if args.spark_geo_bundle else None,
            spark_geo_completion_policy_path=Path(args.spark_geo_completion_policy) if args.spark_geo_completion_policy else None,
            spark_structure_bundle_path=Path(args.spark_structure_bundle) if args.spark_structure_bundle else None,
            spark_geo_completion_policy_v2_path=Path(args.spark_geo_completion_policy_v2) if args.spark_geo_completion_policy_v2 else None,
            parent_run_id=args.parent_run_id, notes=args.notes,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    if args.cmd == 'phase10-append':
        if args.spark_structure_bundle:
            result = append_phase10_shadow_v2(
                args.run_id, Path(args.runtime), Path(args.ddl),
                spark_geo_bundle_path=Path(args.spark_geo_bundle) if args.spark_geo_bundle else None,
                spark_structure_bundle_path=Path(args.spark_structure_bundle),
                policy_path=Path(args.spark_geo_completion_policy_v2) if args.spark_geo_completion_policy_v2 else None,
                region_reference_path=Path(args.region_reference) if args.region_reference else None,
            )
        else:
            result = append_phase10_shadow(
                args.run_id, Path(args.runtime), Path(args.ddl),
                spark_geo_bundle_path=Path(args.spark_geo_bundle) if args.spark_geo_bundle else None,
                policy_path=Path(args.spark_geo_completion_policy) if args.spark_geo_completion_policy else None,
                region_reference_path=Path(args.region_reference) if args.region_reference else None,
            )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    if args.cmd == 'phase11-run':
        result = run_phase11(
            Path(args.input), Path(args.runtime), Path(args.ddl),
            structural_policy_path=Path(args.structural_policy) if args.structural_policy else None,
            taxonomy_policy_path=Path(args.taxonomy_policy) if args.taxonomy_policy else None,
            taxonomy_reference_path=Path(args.taxonomy_reference) if args.taxonomy_reference else None,
            dadata_policy_path=Path(args.dadata_policy) if args.dadata_policy else None,
            response_bundle_path=Path(args.response_bundle) if args.response_bundle else None,
            company_resolution_policy_path=Path(args.company_resolution_policy) if args.company_resolution_policy else None,
            geo_evidence_policy_path=Path(args.geo_evidence_policy) if args.geo_evidence_policy else None,
            geo_normalization_policy_path=Path(args.geo_normalization_policy) if args.geo_normalization_policy else None,
            region_reference_path=Path(args.region_reference) if args.region_reference else None,
            geo_semantic_policy_path=Path(args.geo_semantic_policy) if args.geo_semantic_policy else None,
            geo_gate_policy_path=Path(args.geo_gate_policy) if args.geo_gate_policy else None,
            spark_geo_bundle_path=Path(args.spark_geo_bundle) if args.spark_geo_bundle else None,
            spark_geo_completion_policy_path=Path(args.spark_geo_completion_policy) if args.spark_geo_completion_policy else None,
            spark_structure_bundle_path=Path(args.spark_structure_bundle) if args.spark_structure_bundle else None,
            spark_geo_completion_policy_v2_path=Path(args.spark_geo_completion_policy_v2) if args.spark_geo_completion_policy_v2 else None,
            approval_policy_path=Path(args.geo_approval_policy) if args.geo_approval_policy else None,
            source_registry_path=Path(args.geo_source_registry) if args.geo_source_registry else None,
            temporal_evidence_path=Path(args.temporal_evidence) if args.temporal_evidence else None,
            parent_run_id=args.parent_run_id, notes=args.notes,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    if args.cmd == 'phase11-append':
        result = append_phase11_shadow(
            args.run_id, Path(args.runtime), Path(args.ddl),
            policy_path=Path(args.geo_approval_policy) if args.geo_approval_policy else None,
            source_registry_path=Path(args.geo_source_registry) if args.geo_source_registry else None,
            temporal_evidence_path=Path(args.temporal_evidence) if args.temporal_evidence else None,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    f = foundation(args)
    try:
        if args.cmd == 'create-run':
            print(f.create_run(code_version=args.code_version,config_hash=args.config_hash,parent_run_id=args.parent_run_id))
        elif args.cmd == 'ingest':
            print(f.ingest_file(args.run_id,Path(args.file)))
        elif args.cmd == 'start-stage':
            print(f.start_stage(args.run_id,args.stage,code_version=args.code_version,config_hash=args.config_hash,policy_version=args.policy_version))
        elif args.cmd == 'finish-stage':
            f.finish_stage(args.stage_run_id,args.status); print('OK')
        elif args.cmd == 'status':
            if args.run_id:
                run = f.registry.query_one('SELECT * FROM pipeline_runs WHERE run_id=?',(args.run_id,))
                rows=f.registry.query_all('SELECT * FROM stage_runs WHERE run_id=? ORDER BY started_at,attempt',(args.run_id,))
                print(json.dumps({'run':dict(run) if run else None,'stages':[dict(r) for r in rows]},ensure_ascii=False,indent=2))
            else:
                rows=f.registry.query_all('SELECT * FROM pipeline_runs ORDER BY created_at DESC')
                print(json.dumps([dict(r) for r in rows],ensure_ascii=False,indent=2))
        elif args.cmd == 'verify-artifacts':
            from .util import file_sha256
            rows = f.registry.query_all('''SELECT DISTINCT a.* FROM artifacts a
                LEFT JOIN stage_outputs so ON so.artifact_id=a.artifact_id
                LEFT JOIN stage_runs sr ON sr.stage_run_id=so.stage_run_id
                WHERE sr.run_id=? OR a.path LIKE ?''',(args.run_id,f'runs/{args.run_id}/%'))
            checks=[]
            ok=True
            for r in rows:
                path = f.runtime / r['path'] if not Path(r['path']).is_absolute() else Path(r['path'])
                exists=path.exists()
                actual=file_sha256(path) if exists else None
                same=exists and actual==r['sha256']
                ok &= same
                checks.append({'artifact_id':r['artifact_id'],'path':r['path'],'exists':exists,'sha256_ok':same})
            print(json.dumps({'run_id':args.run_id,'status':'PASS' if ok else 'FAIL','artifacts':checks},ensure_ascii=False,indent=2))
        elif args.cmd == 'approve-release':
            f.approve_release(args.release_id); print('OK')
        elif args.cmd == 'rollback':
            f.rollback_to_release(args.release_id); print('OK')
    finally:
        f.registry.close()

if __name__ == '__main__':
    main()
