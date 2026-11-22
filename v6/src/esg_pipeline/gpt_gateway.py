"""Explicit, offline GPT handoff for V6 description authorization.

No API calls. This bridge only exports authorization-checked prompts, imports
operator-provided responses, and runs the existing V6 description validator.
It never approves prose, mutates Snapshot/Policy or publishes to Budibase.
"""
from __future__ import annotations
import hashlib
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

from .description_generator import prompts, validate_description, PROMPT_VERSION, VALIDATOR_VERSION
from .rfsd import digest
from .util import file_sha256

CONTRACT = 'V6_GPT_MANUAL_HANDOFF_V1'
MAX_RESPONSE_CHARS = 100000

class GatewayError(ValueError):
    pass


def _safe_read_jsonl(path):
    with path.open('r', encoding='utf-8-sig') as handle:
        for n, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except (TypeError, ValueError) as exc:
                raise GatewayError(f'INVALID_JSONL_LINE_{n}') from exc
            if not isinstance(obj, dict):
                raise GatewayError(f'NON_OBJECT_JSONL_LINE_{n}')
            yield obj


def _checked_bundles(workspace, run_id):
    workspace = Path(workspace).resolve()
    runtime = workspace / 'runtime'
    db = runtime / 'pipeline_registry.sqlite'
    if not db.is_file():
        raise GatewayError('V6_REGISTRY_NOT_FOUND')
    # Open read-only, no initialization, no registry mutations.
    with sqlite3.connect(db.resolve().as_uri() + '?mode=ro', uri=True) as conn:
        conn.row_factory = sqlite3.Row
        run = conn.execute('SELECT run_id, status FROM pipeline_runs WHERE run_id=?', (run_id,)).fetchone()
        if not run or run['status'] not in ('SUCCEEDED', 'SUCCEEDED_WITH_REVIEW'):
            raise GatewayError('SUCCESSFUL_RUN_REQUIRED')
        row = conn.execute('''
            SELECT a.path, a.sha256, a.artifact_id, s.stage_run_id
            FROM stage_runs s
            JOIN stage_outputs o ON o.stage_run_id=s.stage_run_id
            JOIN artifacts a ON a.artifact_id=o.artifact_id
            WHERE s.run_id=? AND s.stage_name='snapshot_descriptions'
              AND s.status IN ('SUCCEEDED','SUCCEEDED_WITH_REVIEW')
              AND o.output_role='input_bundles' AND a.created_by_stage_run_id=s.stage_run_id
            ORDER BY s.attempt DESC LIMIT 1
        ''', (run_id,)).fetchone()
    if not row:
        raise GatewayError('DESCRIPTION_INPUT_BUNDLES_NOT_REGISTERED')
    # On Windows, Path understands backslashes; copied package reports may not.
    p = Path(row['path'])
    if not p.is_absolute():
        p = runtime / p
    p = p.resolve()
    if not p.is_relative_to(runtime.resolve()) or not p.is_file():
        raise GatewayError('DESCRIPTION_BUNDLE_PATH_INVALID')
    if file_sha256(p) != row['sha256']:
        raise GatewayError('DESCRIPTION_BUNDLE_HASH_MISMATCH')
    bundles = list(_safe_read_jsonl(p))
    if not bundles:
        raise GatewayError('EMPTY_DESCRIPTION_INPUT_BUNDLES')
    if len({b.get('input_bundle_id') for b in bundles}) != len(bundles):
        raise GatewayError('DUPLICATE_DESCRIPTION_INPUT_BUNDLES')
    for b in bundles:
        # Performs existing strict integrity + authorization / whitelist checks.
        prompts(b)
    return bundles, {'artifact_id': row['artifact_id'], 'sha256': row['sha256']}


def _request(b, run_id):
    system, user = prompts(b)
    prompt_sha256 = digest({'system': system, 'user': user})
    return {
        'contract': CONTRACT,
        'request_id': 'GQ_' + digest({'run_id': run_id, 'input_bundle_id': b['input_bundle_id'], 'prompt_sha256': prompt_sha256}),
        'run_id': run_id,
        'company_candidate_id': b['company_candidate_id'],
        'input_bundle_id': b['input_bundle_id'],
        'prompt_sha256': prompt_sha256,
        'prompt_version': PROMPT_VERSION,
        'validator_version': VALIDATOR_VERSION,
        'system': system,
        'user': user,
    }


def _expected(workspace, run_id):
    bundles, ref = _checked_bundles(workspace, run_id)
    ready = [b for b in bundles if b['status'] == 'READY' and b.get('facts')]
    return {r['request_id']: r for r in (_request(b, run_id) for b in ready)}, bundles, ref


def export_requests(workspace, run_id, destination):
    reqs, bundles, ref = _expected(workspace, run_id)
    dest = Path(destination).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    req_path = dest/'requests.jsonl'
    manifest_path = dest/'manifest.json'
    if req_path.exists() or manifest_path.exists():
        raise GatewayError('HANDOFF_FILES_ALREADY_EXIST_USE_NEW_FOLDER')
    request_bytes = ''.join(json.dumps(r, ensure_ascii=False, sort_keys=True)+'\n' for r in sorted(reqs.values(), key=lambda r:r['request_id'])).encode('utf-8')
    req_path.write_bytes(request_bytes)
    manifest = {
        'contract': CONTRACT, 'run_id':run_id,
        'bundle_artifact':ref,
        'total_companies':len(bundles), 'ready_requests':len(reqs),
        'blocked_inputs':len(bundles)-len(reqs),
        'requests_sha256':hashlib.sha256(request_bytes).hexdigest(),
        'request_ids': sorted(reqs),
        'mode':'OFFLINE_MANUAL', 'publication':'NOT_AUTHORIZED',
        'provider':'GPT_NOT_INVOKED_BY_V6', 'approval':'REVIEW_REQUIRED',
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    template = dest/'responses_TEMPLATE.jsonl'
    template.write_text(''.join(json.dumps({'request_id':r, 'response':''}, ensure_ascii=False)+'\n' for r in sorted(reqs)), encoding='utf-8')
    return {'status':'EXPORTED_READ_ONLY', 'run_id':run_id, 'total_companies':len(bundles), 'ready_requests':len(reqs), 'blocked_inputs':len(bundles)-len(reqs), 'requests':str(req_path), 'manifest':str(manifest_path), 'response_template':str(template), 'publication':'NOT_AUTHORIZED'}


def preflight_import(workspace, run_id, handoff_dir, response_path):
    reqs, bundles, ref = _expected(workspace, run_id)
    folder = Path(handoff_dir).resolve()
    manifest_path = folder/'manifest.json'; requests_path=folder/'requests.jsonl'
    manifest=json.loads(manifest_path.read_text(encoding='utf-8'))
    if manifest.get('contract') != CONTRACT or manifest.get('run_id')!=run_id:
        raise GatewayError('HANDOFF_CONTRACT_OR_RUN_MISMATCH')
    if manifest.get('bundle_artifact') != ref or manifest.get('ready_requests') != len(reqs):
        raise GatewayError('BUNDLE_REF_OR_COHORT_CHANGED')
    if not requests_path.is_file() or file_sha256(requests_path)!=manifest.get('requests_sha256'):
        raise GatewayError('EXPORTED_REQUESTS_CHANGED')
    recorded = list(_safe_read_jsonl(requests_path))
    if len(recorded)!=len(reqs) or {r.get('request_id') for r in recorded}!=set(reqs):
        raise GatewayError('REQUEST_SET_CHANGED')
    for r in recorded:
        if r != reqs[r['request_id']]:
            raise GatewayError('REQUEST_CONTENT_CHANGED')
    responses={}
    for obj in _safe_read_jsonl(Path(response_path)):
        if set(obj) != {'request_id', 'response'}:
            raise GatewayError('RESPONSE_SCHEMA_INVALID')
        request_id=obj['request_id']; response=obj['response']
        if request_id not in reqs or request_id in responses:
            raise GatewayError('UNKNOWN_OR_DUPLICATE_REQUEST_ID')
        if not isinstance(response,str) or not response.strip() or len(response)>MAX_RESPONSE_CHARS:
            raise GatewayError('EMPTY_OR_OVERSIZE_RESPONSE')
        responses[request_id]=response
    if not responses:
        raise GatewayError('NO_RESPONSES_PROVIDED')
    checked={}
    for request_id, response in responses.items():
        b=next(b for b in bundles if b['input_bundle_id']==reqs[request_id]['input_bundle_id'])
        checked[request_id]=validate_description(response,b)
    from collections import Counter
    status_counts=dict(Counter(v['status'] for v in checked.values()))
    return {'status':'READY_FOR_OPERATOR_IMPORT', 'run_id':run_id,
            'responses':len(responses), 'unanswered':len(reqs)-len(responses),
            'validation_statuses':status_counts, 'publication':'NOT_AUTHORIZED'}, responses, reqs


class ManualGPTClient:
    backend='GPT_MANUAL_HANDOFF'
    cfg=SimpleNamespace(model_uri='gpt://manual-gateway/v1', temperature=0, max_tokens=0)
    def __init__(self, responses, requests):
        self._by_prompt={requests[r]['prompt_sha256']:reply for r,reply in responses.items()}
    def complete(self, system, user):
        return self._by_prompt.get(digest({'system':system,'user':user}), '')


def import_responses(workspace, run_id, handoff_dir, response_path):
    preflight, responses, requests = preflight_import(workspace,run_id,handoff_dir,response_path)
    # This is a new shadow description-stage attempt. Never touches the policy or snapshot.
    from .live_workflow import attach_descriptions
    result=attach_descriptions(Path(workspace).resolve(),run_id,client=ManualGPTClient(responses,requests))
    return {**preflight,'status':'IMPORTED_FOR_SEMANTIC_REVIEW', 'description_stage':result.get('stage_run_id'),
            'approval':'REVIEW_REQUIRED','publication':'NOT_AUTHORIZED'}
