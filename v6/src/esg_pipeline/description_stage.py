"""Existing Foundation stage/Artifact lineage; no Snapshot or Release mutations."""
import argparse
import hashlib
import json
from pathlib import Path
from .foundation import Foundation
from .rfsd import digest
from .util import atomic_write_text, file_sha256
from .description_builder import DescriptionInputBuilder, CONTRACT
from .description_authorization import POLICY_VERSION, POLICY_DIGEST
from .description_generator import generate_description, PROMPT_VERSION, VALIDATOR_VERSION


def append_descriptions(run_id, runtime, ddl_path, *, client=None, snapshot_artifact_id=None):
    runtime = Path(runtime).resolve(); f = Foundation(runtime, ddl_path); stage = None
    try:
        run = f.registry.query_one('SELECT * FROM pipeline_runs WHERE run_id=?', (run_id,))
        if not run or run['status'] not in {'SUCCEEDED', 'SUCCEEDED_WITH_REVIEW'}:
            raise ValueError('successful input run required')
        inputs = []
        def load(stage_row, role):
            a = f.registry.query_one('SELECT a.* FROM artifacts a JOIN stage_outputs o ON a.artifact_id=o.artifact_id WHERE o.stage_run_id=? AND o.output_role=?', (stage_row['stage_run_id'], role))
            if not a: raise ValueError('missing description upstream artifact: ' + role)
            a = dict(a); p = Path(a['path']); p = p if p.is_absolute() else runtime / p
            data = p.read_bytes()
            if hashlib.sha256(data).hexdigest() != a['sha256']: raise ValueError('description upstream hash mismatch')
            inputs.append((a, p))
            return data, dict(artifact_id=a['artifact_id'], sha256=a['sha256'])
        if snapshot_artifact_id is None:
            latest = f.registry.query_one("SELECT * FROM stage_runs WHERE run_id=? AND stage_name='company_snapshot_candidate' ORDER BY attempt DESC LIMIT 1", (run_id,))
        else:
            latest = f.registry.query_one(
                "SELECT s.* FROM stage_runs s JOIN stage_outputs o ON s.stage_run_id=o.stage_run_id "
                "JOIN artifacts a ON a.artifact_id=o.artifact_id "
                "WHERE a.artifact_id=? AND s.run_id=? AND s.stage_name='company_snapshot_candidate' "
                "AND o.output_role='snapshot' AND a.artifact_type='SNAPSHOT_SNAPSHOT' "
                "AND a.created_by_stage_run_id=s.stage_run_id",
                (snapshot_artifact_id, run_id))
        if not latest or latest['status'] not in {'SUCCEEDED', 'SUCCEEDED_WITH_REVIEW'}:
            raise ValueError('successful selected snapshot stage required')
        raw, snapshot_ref = load(latest, 'snapshot')
        if snapshot_artifact_id is not None and snapshot_ref['artifact_id'] != snapshot_artifact_id:
            raise ValueError('selected snapshot artifact mismatch')
        rows = [json.loads(s) for s in raw.decode().splitlines() if s.strip()]
        if not rows or len({r['company_candidate_id'] for r in rows}) != len(rows):
            raise ValueError('empty or duplicate snapshot cohort')
        refs = {tuple(sorted(r[n]['policy_artifact'].items())) for r in rows for n in ('revenue', 'employees') if 'dimensions' in r[n]}
        if len(refs) != 1: raise ValueError('single pinned policy artifact required')
        policy_ref = dict(next(iter(refs)))
        if not f.registry.query_one('SELECT 1 FROM stage_inputs WHERE stage_run_id=? AND artifact_id=?', (latest['stage_run_id'], policy_ref['artifact_id'])):
            raise ValueError('snapshot policy artifact is not in registered ancestry')
        pa = f.registry.query_one('SELECT * FROM artifacts WHERE artifact_id=?', (policy_ref['artifact_id'],))
        ps = f.registry.query_one('SELECT * FROM stage_runs WHERE stage_run_id=?', (pa['created_by_stage_run_id'],)) if pa else None
        if not ps or ps['run_id'] != run_id or ps['stage_name'] != 'evidence_policy_v1_1_shadow' or ps['status'] not in {'SUCCEEDED', 'SUCCEEDED_WITH_REVIEW'}:
            raise ValueError('pinned policy producer invalid')
        policy_raw, actual_ref = load(ps, 'policy_snapshot')
        if actual_ref != policy_ref: raise ValueError('pinned policy artifact mismatch')
        bundle_raw, _ = load(ps, 'input_bundle')
        policy, source_bundle = json.loads(policy_raw), json.loads(bundle_raw)
        if policy['run_id'] != run_id or source_bundle['run_id'] != run_id or set(source_bundle['cohort']) != {r['company_candidate_id'] for r in rows}:
            raise ValueError('description run/cohort mismatch')
        builder = DescriptionInputBuilder(policy, source_bundle, snapshot_ref, policy_ref)
        bundles = [builder.build(r) for r in sorted(rows, key=lambda x: x['company_candidate_id'])]
        code_names = ['description_capabilities.py','description_authorization.py','description_realization.py','description_builder.py', 'description_generator.py', 'description_stage.py', 'gpt_gateway.py', 'legacy_description/yandexgpt_client.py', 'legacy_description/quality.py', 'legacy_description/paths.py']
        config = dict(contract=CONTRACT, description_policy_version=POLICY_VERSION, description_policy_digest=POLICY_DIGEST, prompt_version=PROMPT_VERSION, validator_version=VALIDATOR_VERSION,
                      snapshot=snapshot_ref, policy=policy_ref,
                      code_hashes={n:file_sha256(Path(__file__).parent/n) for n in code_names},
                      model=None if client is None else dict(backend=getattr(client, 'backend', 'YANDEX'), model_uri=client.cfg.model_uri, temperature=client.cfg.temperature, max_tokens=client.cfg.max_tokens))
        stage = f.start_stage(run_id, 'snapshot_descriptions', code_version='description-authorization-v2', config_hash=digest(config), policy_version=CONTRACT)
        for a, _ in inputs: f.attach_input(stage, a['artifact_id'], 'upstream')
        directory = f.stage_dir(stage); outputs = {}
        def save(role, data):
            p = directory/'outputs'/(role+'.jsonl')
            atomic_write_text(p, ''.join(json.dumps(x, ensure_ascii=False, sort_keys=True)+'\n' for x in data))
            aid = f.register_existing_artifact(p, 'DESCRIPTION_'+role.upper(), stage_run_id=stage, row_count=len(data))
            f.attach_output(stage, aid, role); outputs[role] = str(p)
            return dict(artifact_id=aid, sha256=file_sha256(p))
        bundle_ref = save('input_bundles', bundles)
        artifacts = [generate_description(b, client=client) for b in bundles]
        # Link registered bundle file separately: content IDs stay deterministic across attempts.
        links = [dict(description_artifact_id=a['description_artifact_id'], input_bundle_id=a['input_bundle_id'], input_bundle_artifact=bundle_ref) for a in artifacts]
        description_ref = save('artifacts', artifacts); save('bundle_links', links)
        f.add_quality_check('ARTIFACT', description_ref['artifact_id'], 'DESCRIPTION_TEXT_ACCEPTANCE', 'REVIEW',
                            dict(approved=0, reason='Generated prose requires semantic review; blocked inputs remain blocked.'))
        unchanged = all(file_sha256(p) == a['sha256'] for a, p in inputs)
        f.add_quality_check('STAGE_RUN', stage, 'DESCRIPTION_UPSTREAM_IMMUTABLE', 'PASS' if unchanged else 'FAIL', {})
        if not unchanged: raise ValueError('description upstream changed during execution')
        from collections import Counter
        summary = dict(companies=len(rows), eligible_inputs=sum(b['status']=='READY' for b in bundles),
                       statuses=dict(Counter(a['status'] for a in artifacts)), generated_responses=sum(bool(a['raw_response']) for a in artifacts),
                       approved=0, snapshot_modified=False, release_created=False, budibase_writes=0)
        save('summary', [summary])
        atomic_write_text(directory/'stage_manifest.json', json.dumps(dict(config=config, outputs=outputs, input_bundle_artifact=bundle_ref), ensure_ascii=False, indent=2))
        f.finish_stage(stage, 'SUCCEEDED_WITH_REVIEW'); f.set_run_status(run_id, 'SUCCEEDED_WITH_REVIEW')
        return dict(stage_run_id=stage, outputs=outputs, summary=summary)
    except Exception:
        if stage:
            f.fail_stage(stage, 'DESCRIPTION_STAGE_FAILED'); f.set_run_status(run_id, 'FAILED')
        raise
    finally:
        f.registry.close()


def main():
    p = argparse.ArgumentParser(description='Snapshot V2 descriptions; offline by default, no publication.')
    p.add_argument('--run-id', required=True); p.add_argument('--runtime', required=True); p.add_argument('--ddl', required=True)
    p.add_argument('--generate-live', action='store_true'); p.add_argument('--config')
    p.add_argument('--snapshot-artifact-id', help='Pin a registered Snapshot V2 artifact; omitted means latest attempt.')
    args = p.parse_args(); client = None
    if args.generate_live:
        p.error('YANDEX_EMERGENCY_DISABLED: separate written approval, agreement and preflight required')
    print(json.dumps(append_descriptions(args.run_id, args.runtime, args.ddl, client=client, snapshot_artifact_id=args.snapshot_artifact_id), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
