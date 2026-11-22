"""Self-service acquisition adapter over native V6; all output remains shadow."""
import csv,json,tempfile
from pathlib import Path
from . import operator_service as op
from .productization import initialize,register_import,checked_path,Orchestrator,canonical
from .control_read import Reader
from .util import file_sha256
from .live_providers import ProviderStore,ProviderError,KEYS,CachedYandex,credentials,vault_session
from .live_spark import inspect_delivery

def stable_status(root,target_year=2025,catalog_override=None):
    root=Path(root).resolve();catalog=Path(catalog_override) if catalog_override else root/'data/stable/rfsd_catalog.json'
    if not catalog.exists():return {'status':'NOT_AVAILABLE'},None
    try:
        from .rfsd import validate_metadata,REQUIRED
        value=json.loads(catalog.read_text(encoding='utf-8'));entries=value['partitions']
        if not entries:raise ValueError()
        for entry in entries:
            if entry.get('url') or entry.get('download_url') or not entry.get('path'):raise ValueError()
            path=(catalog.parent/entry['path']).resolve()
            if not catalog_override and not path.is_relative_to(root):raise ValueError()
            if file_sha256(path)!=entry['sha256']:raise ValueError()
            validate_metadata(entry['metadata'])
            if entry['format']=='parquet':
                import pyarrow.parquet as pq
                names=pq.ParquetFile(path).schema_arrow.names
            else:
                with path.open(encoding='utf-8-sig',newline='') as h:names=next(csv.reader(h))
            if len(names)!=len(set(names)) or not REQUIRED<=set(names):raise ValueError()
        if target_year not in [e['metadata']['partition_year'] for e in entries]:return {'status':'TARGET_YEAR_NOT_AVAILABLE'},None
        return dict(status='AVAILABLE_READ_ONLY',revision=value.get('revision'),catalog_sha256=file_sha256(catalog),partitions=[dict(year=e['metadata']['partition_year'],sha256=e['sha256']) for e in entries]),catalog
    except Exception:return {'status':'BLOCKED_HASH_OR_CATALOG'},None

def preflight(root,input_file,sparks=(),target_year=2025,store=None,stable=True,catalog_override=None):
    rows,_=op.cohort_rows(input_file,allow_duplicate=True);unique={}
    for row in rows:
        mapped={k:row.get(k,'') for k in op.HEADER};mapped['INN']=row['INN'];mapped['CompanyName']=row.get('CompanyName') or row.get('company name') or row.get('name') or '';mapped['URL']=row.get('URL') or row.get('website') or row.get('site') or ''
        if mapped['INN'] in unique and unique[mapped['INN']]!=mapped:raise ValueError('CONFLICTING_DUPLICATE_INN')
        unique[mapped['INN']]=mapped
    deliveries=[]
    with tempfile.TemporaryDirectory() as t:
        for i,path in enumerate(sparks):
            report=inspect_delivery(path,Path(t)/str(i));report['matched_inns']=sorted(set(report['inns']).intersection(unique));deliveries.append(report)
    local,catalog=stable_status(root,target_year,catalog_override) if stable else ({'status':'DISABLED_SYNTHETIC_TRAINING'},None)
    providers={p:dict(status='CONFIGURED' if store and all(store.values.get(k) for k in keys) else 'CREDENTIALS_NOT_CONFIGURED',live_enabled=bool(store and store.allow_live)) for p,keys in KEYS.items()}
    providers['yandexgpt'].update(status='DISABLED_EMERGENCY_ONLY', live_enabled=False)
    return dict(status='READY_WITH_SOURCE_STATUS',cohort_rows=len(rows),valid_inn=len(unique),duplicate_inn=len(rows)-len(unique),spark=deliveries or [{'status':'NOT_AVAILABLE'}],providers=providers,stable_source=local,employees='SOURCE_NOT_AVAILABLE',target_year=target_year,shadow=True,publication='NOT_AUTHORIZED',estimated_external_requests={p:len(unique)*3 if v['status']=='CONFIGURED' and v['live_enabled'] else 0 for p,v in providers.items()},concurrency=1,estimate_scope='Upper bound before cache and authorization; at most three attempts per request'),list(unique.values()),catalog

def provider_status(root,interactive=False):
    with vault_session(root,interactive) as vault:_,status=credentials(vault)
    status['yandexgpt']='DISABLED_EMERGENCY_ONLY'
    return dict(providers=status,stable_source=stable_status(root)[0],employees='SOURCE_NOT_AVAILABLE',publication='NOT_AUTHORIZED')

def attach_descriptions(root,rid,store=None,client=None):
    from .description_stage import append_descriptions
    root=Path(root);result=append_descriptions(rid,root/'runtime',root/'v6/database/registry.sql',client=client)
    if store is not None:
        store.counts['yandexgpt']['skipped_by_authorization']+=result['summary']['statuses'].get('BLOCKED_NO_AUTHORIZED_FACTS',0)
    f=op.foundation(root)
    try:
        refs={'snapshot':op.output_ref(f,rid,'company_snapshot_candidate','snapshot'),'descriptions':op.output_ref(f,rid,'snapshot_descriptions','artifacts')}
        def handler(paths,out,ids):
            rows=[]
            for line in paths['descriptions'].read_text(encoding='utf-8').splitlines():
                a=json.loads(line);rows.append(dict(contract='SNAPSHOT_DERIVED_DESCRIPTION_V1',company_candidate_id=a['company_candidate_id'],snapshot_row_id=a['snapshot_row_id'],snapshot_artifact_id=ids['snapshot'],description_artifact_id=a['description_artifact_id'],description_file_artifact_id=ids['descriptions'],status='BLOCKED_BY_AUTHORIZATION' if a['status']=='BLOCKED_NO_AUTHORIZED_FACTS' else a['status'],description=a['description'] if a['status']=='NEEDS_REVIEW' else '',validation=a['validation'],kind='DERIVED_OUTPUT',approved=False,publication='UNPUBLISHED'))
            p=out/'derived_descriptions.jsonl';p.write_text(''.join(json.dumps(r,ensure_ascii=False,sort_keys=True)+'\n' for r in rows),encoding='utf-8');c=out/'description_inspection.csv'
            with c.open('w',encoding='utf-8',newline='') as h:
                writer=csv.DictWriter(h,fieldnames=['company_candidate_id','snapshot_row_id','status','description','approved','publication'],extrasaction='ignore');writer.writeheader();writer.writerows(rows)
            return 'SUCCEEDED_WITH_REVIEW',{'derived_descriptions':p,'description_inspection':c}
        return op.stage(f,rid,'snapshot_derived_descriptions',refs,handler)
    finally:f.registry.close()

def run(root,input_file,*,sparks=(),target_year=2025,shadow=False,parent=None,store=None,preflight_only=False,stable=True,revision='default',catalog_override=None):
    op.require_shadow(shadow);root=Path(root).resolve();initialize(root)
    if store is None:
        with vault_session(root,True) as vault:values,_=credentials(vault)
        store=ProviderStore(root,values,allow_live=True,revision=revision)
    report,rows,catalog=preflight(root,input_file,sparks,target_year,store,stable,catalog_override);print(json.dumps(report,ensure_ascii=False))
    if preflight_only:return report
    refs={'cohort':register_import(root,Path(input_file),'LIVE_COHORT_INPUT')};refs.update({'spark_'+str(i):register_import(root,Path(p),'SPARK_RAW_DELIVERY') for i,p in enumerate(sparks)})
    request=dict(refs=refs,target_year=target_year,stable=stable,revision=store.revision,shadow=True)
    def acquire(paths,out,ids):
        bundle=[];statuses=[]
        for row in rows:
            try:
                payload=store.dadata(row['INN']);state='SUCCESS' if payload['suggestions'] else 'NOT_FOUND';bundle.append(dict(inn=row['INN'],payload=payload,provider_status=state,http_status=200));statuses.append(dict(inn=row['INN'],status=state))
            except ProviderError as e:bundle.append(dict(inn=row['INN'],payload={},provider_status='TRANSIENT_ERROR' if e.retryable else 'PERMANENT_ERROR',error=e.code));statuses.append(dict(inn=row['INN'],status=e.code))
        p=out/'dadata_bundle.jsonl';p.write_text(''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in bundle),encoding='utf-8');c=out/'identity.csv'
        with c.open('w',encoding='utf-8',newline='') as h:w=csv.DictWriter(h,fieldnames=op.HEADER);w.writeheader();w.writerows(rows)
        return 'SUCCEEDED_WITH_REVIEW',dict(dadata_bundle=p,identity=c,live_request=op._json(out,'live_request',request),preflight=op._json(out,'preflight',report),acquisition=op._json(out,'acquisition',dict(companies=statuses,counts=store.counts,events=store.events)))
    o=Orchestrator(root)
    try:acquired=o.execute([dict(name='live_acquisition',handler=acquire)],refs,parent)
    finally:o.close()
    if acquired['status'] not in op.SUCCESS:return acquired
    f=op.foundation(root)
    try:
        paths={k:checked_path(f,v) for k,v in acquired['artifacts'].items()};sparkpaths=[checked_path(f,refs[k]) for k in refs if k.startswith('spark_')];sources={'dadata_bundle':paths['dadata_bundle']}
        if catalog:sources['rfsd_catalog']=catalog
        def hook(f,rid):
            native=json.loads(checked_path(f,op.output_ref(f,rid,'operator_run_request','operator_request')).read_text(encoding='utf-8'))
            if native['refs'].get('rfsd_catalog'):request['refs']['rfsd_catalog']=native['refs']['rfsd_catalog']
            op.stage(f,rid,'live_operator_request',{**request['refs'],'acquisition':acquired['artifacts']['acquisition']},lambda p,out,i:('SUCCEEDED',dict(request=op._json(out,'request',request),preflight=op._json(out,'preflight',report))))
        from .live_spark import append
        result=op.run(root,'cohort-shadow',paths['identity'],shadow=True,parent=parent or acquired['run_id'],sources=sources,target_year=target_year,request_hook=hook,geo_adapter=(lambda rid:append(root,rid,sparkpaths)) if sparkpaths else None)
        if result['status'] not in op.SUCCESS:return result
        rid=result['run_id'];attach_descriptions(root,rid,store)
        op.stage(f,rid,'live_provider_summary',{str(i):a for i,a in enumerate(dict.fromkeys(store.refs))},lambda p,out,i:('SUCCEEDED_WITH_REVIEW',{'summary':op._json(out,'summary',dict(preflight=report,counts=store.counts,events=store.events,employees='SOURCE_NOT_AVAILABLE',publication='NOT_AUTHORIZED'))}))
        result.update(status=Reader(root).run(rid)['status'],qg=op.quality(root,rid),providers=store.counts,source_status=report)
        result['release_candidate']=op.candidate(root,rid,shadow=True);result['projection']=op.projection(root,result['release_candidate']['release_id'],shadow=True)
        result.update(external_calls=sum(c['requested'] for c in store.counts.values()) if store.transport is None else 0,llm_calls=store.counts['yandexgpt']['requested'] if store.transport is None else 0,simulated_calls=sum(c['requested'] for c in store.counts.values()) if store.transport else 0)
        return result
    finally:f.registry.close()

def retry(root,rid,*,shadow=False,store=None):
    op.require_shadow(shadow);f=op.foundation(root)
    try:
        request=json.loads(checked_path(f,op.output_ref(f,rid,'live_operator_request','request')).read_text(encoding='utf-8'));paths={k:checked_path(f,v) for k,v in request['refs'].items()}
        return run(root,paths['cohort'],sparks=[paths[k] for k in sorted(paths) if k.startswith('spark_')],target_year=request['target_year'],shadow=True,parent=rid,store=store,stable=request['stable'],revision=request['revision'],catalog_override=paths.get('rfsd_catalog'))
    finally:f.registry.close()

def description_test(root,rid,*,shadow=False):
    op.require_shadow(shadow)
    if len(Reader(root).snapshots(rid))!=1:raise ValueError('ONE_COMPANY_RUN_REQUIRED')
    with vault_session(root,True) as vault:values,_=credentials(vault)
    store=ProviderStore(root,values,allow_live=True);attach_descriptions(root,rid,store);f=op.foundation(root)
    try:op.stage(f,rid,'live_provider_summary',{str(i):a for i,a in enumerate(dict.fromkeys(store.refs))},lambda p,out,i:('SUCCEEDED_WITH_REVIEW',{'summary':op._json(out,'summary',dict(counts=store.counts,events=store.events,scope='ONE_COMPANY_DESCRIPTION_RETEST'))}))
    finally:f.registry.close()
    candidate=op.candidate(root,rid,shadow=True)
    return dict(run_id=rid,providers=store.counts,provider_events=store.events,release_candidate=candidate,projection=op.projection(root,candidate['release_id'],shadow=True))

def training(root,*,shadow=False):
    op.require_shadow(shadow);d=Path(root)/'validation/operator_training'
    for name,sha in json.loads((d/'SHA256SUMS.json').read_text(encoding='utf-8')).items():
        if file_sha256(d/name)!=sha:raise ValueError('TRAINING_FIXTURE_CHANGED')
    rows,_=op.cohort_rows(d/'cohort.csv');names={r['INN']:r.get('CompanyName') or r.get('name') or 'SYNTHETIC' for r in rows}
    def fake(provider,payload,headers):
        if provider=='dadata':
            inn=payload['query'];assert inn in names
            value=dict(suggestions=[dict(value=names[inn],data=dict(inn=inn,name=dict(short_with_opf=names[inn],full_with_opf=names[inn]),state=dict(status='ACTIVE')))])
        else:
            facts=json.loads(payload['messages'][1]['text'])['facts'];response=dict(sentences=[dict(text=f['realization_options'][0],fact_ids=[f['fact_id']]) for f in facts]);value=dict(result=dict(alternatives=[dict(message=dict(text=json.dumps(response,ensure_ascii=False)))]))
        return 200,json.dumps(value,ensure_ascii=False).encode()
    store=ProviderStore(root,{k:'SYNTHETIC_ONLY_'+k for keys in KEYS.values() for k in keys},transport=fake)
    return run(root,d/'cohort.csv',sparks=[d/'spark_training.zip'],shadow=True,store=store,stable=False)
