"""V6-native append-only RFSD side stage; does not participate in GEO approval."""
from __future__ import annotations
import csv
import json
import shutil
from pathlib import Path
from .foundation import Foundation
from .util import file_sha256, atomic_write_text
from .rfsd import CONTRACT, digest, read_rows, observations, reconcile, validate_metadata

STAGE = 'rfsd_source_reported_shadow'
CODE = 'v6-rfsd-source-reported-1.0.0-candidate'


def append_rfsd_shadow(run_id, runtime, ddl_path, *, input_path, metadata_path, target_year=2025, verified_path=None):
    runtime = Path(runtime).resolve()
    source = Path(input_path).resolve()
    meta_path = Path(metadata_path).resolve()
    meta = json.loads(meta_path.read_text(encoding='utf-8'))
    validate_metadata(meta)
    if not source.is_file():
        raise FileNotFoundError(source)
    policy_path = Path(__file__).resolve().parents[2] / 'policies/rfsd_source_reported_policy_v1.json'
    hashes = {str(p): file_sha256(p) for p in [source, meta_path, policy_path]}
    if verified_path:
        hashes[str(Path(verified_path).resolve())] = file_sha256(Path(verified_path))
    config_hash = digest({'input_hashes': hashes, 'target_year': target_year, 'contract': CONTRACT})
    f = Foundation(runtime, ddl_path)
    stage_id = None
    try:
        run = f.registry.query_one('SELECT * FROM pipeline_runs WHERE run_id=?', (run_id,))
        if not run or run['status'] not in {'SUCCEEDED', 'SUCCEEDED_WITH_REVIEW'}:
            raise ValueError('RFSD append requires a successful V6 run')
        art = f.registry.query_one('''SELECT a.*, sr.status AS stage_status FROM artifacts a
            JOIN stage_outputs so ON a.artifact_id=so.artifact_id
            JOIN stage_runs sr ON sr.stage_run_id=so.stage_run_id
            WHERE sr.run_id=? AND sr.stage_name='05_company_resolution_shadow'
            AND so.output_role='candidates' ORDER BY sr.attempt DESC LIMIT 1''', (run_id,))
        if not art or art['stage_status'] not in {'SUCCEEDED', 'SUCCEEDED_WITH_REVIEW'}:
            raise ValueError('successful Phase05 company candidates required')
        company_path = Path(art['path'])
        if not company_path.is_absolute():
            company_path = runtime / company_path
        if file_sha256(company_path) != art['sha256']:
            raise ValueError('upstream company artifact integrity failure')
        with company_path.open(encoding='utf-8-sig', newline='') as h:
            companies = list(csv.DictReader(h))
        stage_id = f.start_stage(run_id, STAGE, code_version=CODE, config_hash=config_hash, policy_version=CONTRACT)
        stage_dir = f.stage_dir(stage_id)
        inputs = stage_dir / 'inputs'
        inputs.mkdir()
        f.attach_input(stage_id, art['artifact_id'], 'company_candidates')
        input_ids = [art['artifact_id']]
        def copy_input(path, name, role):
            path = Path(path).resolve()
            dst = inputs / name
            shutil.copyfile(path, dst)
            if file_sha256(dst) != hashes[str(path)]:
                raise ValueError('input changed during snapshot')
            aid = f.register_existing_artifact(dst, 'RFSD_INPUT', stage_run_id=stage_id)
            f.attach_input(stage_id, aid, role)
            input_ids.append(aid)
            return dst
        raw = copy_input(source, 'rfsd_input' + source.suffix.lower(), 'rfsd_raw')
        copied_meta = copy_input(meta_path, 'source_metadata.json', 'source_metadata')
        copy_input(policy_path, policy_path.name, 'policy')
        # Parse the registered metadata snapshot, not a mutable caller file.
        meta = json.loads(copied_meta.read_text(encoding='utf-8'))
        verified = []
        if verified_path:
            verified_copy = copy_input(verified_path, 'verified_revenue.jsonl', 'verified_revenue')
            verified = [json.loads(line) for line in verified_copy.read_text(encoding='utf-8').splitlines() if line.strip()]
        obs, diagnostics, coverage, counts = observations(
            read_rows(raw, meta.get('partition_year')), companies, meta, file_sha256(raw), target_year)
        comparisons = reconcile(obs, verified)
        review = [{'evidence_id': r['evidence_id'], 'inn': r['inn'], 'reasons': r['reasons']} for r in obs if r['status'] == 'REVIEW']
        review += [{'evidence_id': r['evidence_id'], 'inn': r['inn'], 'reasons': [r['comparison_status']]} for r in comparisons if r['action'] == 'REVIEW']
        checks = {
            'ROW_ACCOUNTING': counts.get('scanned', 0) == sum(counts.get(k, 0) for k in ('matched_rows', 'out_of_scope', 'invalid_identity')),
            'OBSERVATION_IDS_UNIQUE': len(obs) == len({r['evidence_id'] for r in obs}),
            'SOURCE_REPORTED_ONLY': all(r['epistemic_status'] == 'SOURCE_REPORTED' for r in obs),
            'TARGET_YEAR_ONLY_READY': all(r['reference_period'] == target_year for r in obs if r['status'] == 'SOURCE_REPORTED_READY'),
            'UPSTREAM_COMPANIES_IMMUTABLE': file_sha256(company_path) == art['sha256'],
            'INPUT_SNAPSHOTS_IMMUTABLE': all(file_sha256(Path(p)) == h for p, h in hashes.items()),
        }
        for name, ok in checks.items():
            f.add_quality_check('STAGE_RUN', stage_id, name, 'PASS' if ok else 'FAIL', {})
        status = 'FAILED' if not all(checks.values()) else ('SUCCEEDED_WITH_REVIEW' if review or diagnostics else 'SUCCEEDED')
        summary = {'contract_version': CONTRACT, 'run_id': run_id, 'stage_run_id': stage_id,
                   'target_year': target_year, 'counts': counts, 'observations': len(obs), 'review_items': len(review),
                   'source_missing_companies': sum(r['status'] == 'SOURCE_MISSING' for r in coverage),
                   'stage_status': status, 'quality_checks': checks,
                   'verified_snapshot_supplied': verified_path is not None,
                   'verified_fact_writes': 0, 'geo_writes': 0, 'size_decision_writes': 0,
                   'budibase_writes': 0, 'network_calls': 0}
        data = {'observations': obs, 'comparisons': comparisons, 'review_queue': review, 'coverage': coverage, 'diagnostics': diagnostics}
        paths, output_ids = {}, []
        for role, rows in data.items():
            path = stage_dir / 'outputs' / (role + '.jsonl')
            atomic_write_text(path, ''.join(json.dumps(row, ensure_ascii=False, sort_keys=True) + '\n' for row in rows))
            aid = f.register_existing_artifact(path, 'RFSD_' + role.upper(), stage_run_id=stage_id, row_count=len(rows), schema_name='rfsd_' + role, schema_version='1')
            f.attach_output(stage_id, aid, role)
            output_ids.append(aid)
            paths[role] = str(path)
        path = stage_dir / 'outputs/summary.json'
        atomic_write_text(path, json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
        aid = f.register_existing_artifact(path, 'RFSD_SUMMARY', stage_run_id=stage_id, schema_name='rfsd_summary', schema_version='1')
        f.attach_output(stage_id, aid, 'summary')
        paths['summary'] = str(path)
        f.finish_stage(stage_id, status)
        f.set_run_status(run_id, 'FAILED' if status == 'FAILED' else ('SUCCEEDED_WITH_REVIEW' if status == 'SUCCEEDED_WITH_REVIEW' or run['status'] == 'SUCCEEDED_WITH_REVIEW' else 'SUCCEEDED'))
        atomic_write_text(stage_dir / 'stage_manifest.json', json.dumps({'stage_run_id': stage_id, 'code_version': CODE, 'config_hash': config_hash, 'inputs': input_ids, 'outputs': output_ids + [aid], 'summary': summary}, ensure_ascii=False, indent=2) + '\n')
        return {'run_id': run_id, 'stage_run_id': stage_id, 'stage_status': status, 'outputs': paths, 'summary': summary}
    except Exception as exc:
        if stage_id:
            f.fail_stage(stage_id, str(exc))
            f.set_run_status(run_id, 'FAILED')
            atomic_write_text(f.stage_dir(stage_id) / 'reports/error.json', json.dumps({'error_type': type(exc).__name__, 'error': str(exc)}, ensure_ascii=False) + '\n')
        raise
    finally:
        f.registry.close()
