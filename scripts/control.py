#!/usr/bin/env python3
from pathlib import Path
import argparse,json,sys,os,subprocess
ROOT=Path(__file__).resolve().parents[1]
venv=ROOT/'.venv'/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
if venv.is_file() and Path(sys.prefix).resolve()!=venv.parent.parent.resolve():
    # Wait for the child interpreter and propagate its actual process exit status.
    raise SystemExit(subprocess.call([str(venv),*sys.argv]))
sys.path.insert(0,str(ROOT/'v6/src'))
from esg_pipeline.productization import initialize,replay,verify_baseline,run_existing_shadow
from esg_pipeline.operations import exclusive_lock,reconcile,diagnostics
from esg_pipeline.control_read import Reader

def main():
    p=argparse.ArgumentParser(description='V6 R3 local offline control; no generation/publication/real bulk')
    p.add_argument('command',choices=['init','verify','replay','csv-shadow','diagnostics','reconcile','inspect','e2e','prescale','import','geo-enrichment','cohort-shadow','training','retry','qg','release-candidate','projection-dry-run','cohort-run','provider-status','secrets','live-training','description-test'])
    p.add_argument('--input',type=Path);p.add_argument('--parent-run-id');p.add_argument('--run-id');p.add_argument('--reason',default='');
    p.add_argument('--cohort',type=Path);p.add_argument('--shadow',action='store_true');p.add_argument('--target',choices=['DEV','PROD'],default='PROD');p.add_argument('--target-year',type=int,default=2025)
    p.add_argument('--expected-count',type=int);p.add_argument('--preflight-only',action='store_true');p.add_argument('--release-id');p.add_argument('--source-reference',default='User supplied local file');p.add_argument('--simulate-failure',action='store_true')
    for key in ['dadata-bundle','spark-geo','rfsd-catalog','employees-policy']:p.add_argument('--'+key,type=Path)
    p.add_argument('secret_action',nargs='?',choices=['init','set','status']);p.add_argument('secret_name',nargs='?')
    p.add_argument('--spark',type=Path,action='append',default=[]);p.add_argument('--offline',action='store_true');p.add_argument('--request-revision',default='default');p.add_argument('--synthetic-only',action='store_true')
    a=p.parse_args()
    if a.command=='verify':r=verify_baseline(ROOT)
    elif a.command=='diagnostics':r=diagnostics(ROOT)
    elif a.command=='inspect':r=Reader(ROOT).run(a.run_id) if a.run_id else Reader(ROOT).runs()
    else:
        with exclusive_lock(ROOT/'runtime/operator.lock'):
            if a.command in {'cohort-run','provider-status','secrets','live-training','description-test'}:
                from esg_pipeline import live_workflow as live
                from esg_pipeline.live_providers import secrets,ProviderStore
                if a.command=='secrets':r=secrets(ROOT,a.secret_action,a.secret_name)
                elif a.command=='provider-status':r=live.provider_status(ROOT,True)
                elif a.command=='live-training':r=live.training(ROOT,shadow=a.shadow)
                elif a.command=='description-test':
                    if not a.run_id:p.error('requires --run-id')
                    r=live.description_test(ROOT,a.run_id,shadow=a.shadow)
                else:
                    if not a.input:p.error('requires --input')
                    r=live.run(ROOT,a.input,sparks=a.spark,target_year=a.target_year,shadow=a.shadow,parent=a.parent_run_id,preflight_only=a.preflight_only,revision=a.request_revision,store=ProviderStore(ROOT,allow_live=False,revision=a.request_revision) if a.offline else None)
            elif a.command in {'import','geo-enrichment','cohort-shadow','training','retry','qg','release-candidate','projection-dry-run'}:
                from esg_pipeline import operator_service as op
                if a.command=='import':
                    if not a.input:p.error('import requires --input')
                    r=op.register_future(ROOT,a.input,a.source_reference)
                elif a.command=='training':r=op.training(ROOT,shadow=a.shadow,simulate_failure=a.simulate_failure)
                elif a.command in {'geo-enrichment','cohort-shadow'}:
                    if not a.input:p.error('requires --input')
                    sources={k:getattr(a,k) for k in ['dadata_bundle','spark_geo','rfsd_catalog','employees_policy'] if getattr(a,k)}
                    fn=op.preflight if a.preflight_only else op.run
                    r=fn(ROOT,a.command,a.input,a.cohort,shadow=a.shadow,target=a.target,expected_count=a.expected_count,parent=a.parent_run_id,sources=sources,target_year=a.target_year)
                elif a.command=='projection-dry-run':
                    if not a.release_id:p.error('requires --release-id')
                    r=op.projection(ROOT,a.release_id,shadow=a.shadow)
                else:
                    if not a.run_id:p.error('requires --run-id')
                    r=op.quality(ROOT,a.run_id) if a.command=='qg' else (op.retry if a.command=='retry' else op.candidate)(ROOT,a.run_id,shadow=a.shadow)
            elif a.command=='init':r=initialize(ROOT)
            elif a.command=='reconcile':
                if not a.run_id or not a.reason:p.error('reconcile requires --run-id and --reason; inspect first and stop all external operators')
                r=reconcile(ROOT,a.run_id,a.reason)
            else:
                if a.parent_run_id:
                    parent=Reader(ROOT).run(a.parent_run_id)
                    if parent['status'] in {'RUNNING','PENDING'}:p.error('PARENT_INCOMPLETE_RECONCILE_FIRST')
                if a.command=='replay':r=replay(ROOT,a.parent_run_id)
                elif a.command=='prescale':
                    from esg_pipeline.prescale import run
                    r=run(ROOT,historical=not a.synthetic_only)
                elif a.command=='e2e':
                    from esg_pipeline.operational_exercise import exercise
                    r=exercise(ROOT)
                else:
                    allowed=(ROOT/'validation/operational').resolve()
                    if not a.input or not a.input.resolve().is_relative_to(allowed):p.error('R2 csv-shadow accepts only explicitly synthetic validation/operational inputs')
                    r=run_existing_shadow(ROOT,a.input,a.parent_run_id)
    print(json.dumps(r,ensure_ascii=False,indent=2))
    if r.get('status') in {'FAILED','BLOCKED','FAIL'} if isinstance(r,dict) else False:sys.exit(1)
if __name__=='__main__':
    try:main()
    except Exception as exc:
        from esg_pipeline.live_providers import ProviderError
        from hse_v6_secrets.errors import SecretVaultError
        if isinstance(exc,(ProviderError,SecretVaultError)):
            print('BLOCKED: '+exc.code,file=sys.stderr);sys.exit(1)
        raise
