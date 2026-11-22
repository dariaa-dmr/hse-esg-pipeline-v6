"""Offline synthetic V6 integration exercise; pinned replay is separately labeled."""
from pathlib import Path
import json,socket
from unittest.mock import patch
from .productization import initialize,run_existing_shadow,Orchestrator,description_input_handler,replay,canonical,checked_path
from .control_read import Reader
from .rfsd_collect_stage import append_collection
from .evidence_policy_stage import append_policy_shadow
from .snapshot_stage import append_snapshot
from .util import file_sha256

def exercise(root,*,historical=True):
    root=Path(root);initialize(root);source=root/'validation/operational';source.mkdir(exist_ok=True)
    # Fixed fixture files are inputs, not representations of a real company.
    csv=source/'synthetic_linked.csv'
    value='Sector,Industry,Subindustry,CompanyName,CompanyNameOfficial,INN,RegionRegistration,RegionHeadOffice,RegionOperation,Description,URL,Source\nАгропродовольственный сектор,Сельское хозяйство,Птицеводство и яичное производство,SYNTHETIC R2,ООО SYNTHETIC R2,0274051582,Вологодская область,,,Synthetic test,,synthetic\n'
    if not csv.exists():csv.write_text(value, encoding='utf-8')
    if csv.read_text(encoding='utf-8')!=value:raise ValueError('SYNTHETIC_FIXTURE_CHANGED')
    raw=root/'v6/examples/rfsd/synthetic.csv';meta=json.loads((root/'v6/examples/rfsd/synthetic_metadata.json').read_text(encoding='utf-8'))
    # Copy the declared historical synthetic RFSD fixture; never fetch its metadata URL.
    import shutil
    partition=source/'source.csv'
    if not partition.exists():shutil.copyfile(raw,partition)
    if file_sha256(partition)!=file_sha256(raw):raise ValueError('SYNTHETIC_PARTITION_CHANGED')
    catalog=source/'catalog.json';catalog_data=canonical({'contract':'RFSD_CATALOG_V1','partitions':[{'path':'source.csv','format':'csv','sha256':file_sha256(partition),'metadata':meta}]})
    if not catalog.exists():catalog.write_bytes(catalog_data)
    if catalog.read_bytes()!=catalog_data:raise ValueError('SYNTHETIC_CATALOG_CHANGED')
    calls=[]
    def deny(*a,**k):calls.append('blocked network attempt');raise RuntimeError('E2E_NETWORK_FORBIDDEN')
    reader=Reader(root);runtime=root/'runtime';ddl=root/'v6/database/registry.sql'
    with patch.object(socket.socket,'connect',deny),patch('socket.create_connection',deny):
        run=run_existing_shadow(root,csv)['run_id']
        append_collection(run,runtime,ddl,catalog_path=catalog,target_year=2025,cache=runtime/'cache/r2_synthetic')
        append_policy_shadow(run,runtime,ddl)
        append_snapshot(run,runtime,ddl,target_year=2025)
        refs={}
        for stage,role,key in [('company_snapshot_candidate','snapshot','snapshot'),('evidence_policy_v1_1_shadow','policy_snapshot','policy'),('evidence_policy_v1_1_shadow','input_bundle','bundle')]:
            rows=reader.query('SELECT a.artifact_id FROM artifacts a JOIN stage_outputs o USING(artifact_id) JOIN stage_runs s USING(stage_run_id) WHERE s.run_id=? AND s.stage_name=? AND o.output_role=?',(run,stage,role));refs[key]=rows[-1]['artifact_id']
        o=Orchestrator(root)
        try:
            for a in reader.query('SELECT a.artifact_id FROM artifacts a JOIN stage_runs s ON a.created_by_stage_run_id=s.stage_run_id WHERE s.run_id=?',(run,)):checked_path(o.f,a['artifact_id']).chmod(0o444)
            auth=o.execute([{'name':'description_authorization_input_only','handler':description_input_handler}],refs,run)
        finally:o.close()
        if not historical:return dict(classification='SYNTHETIC_INTEGRATION_ONLY',synthetic_run_id=run,authorization_run_id=auth['run_id'],authorization_status=auth['status'],historical_replay='NOT_RUN',real_445_processing=0,real_1628_processing=0,external_network_attempts=len(calls),release_count=len(reader.query('SELECT * FROM releases')))
        first=replay(root);second=replay(root,first['run_id'])
    a=reader.authorizations(first['run_id']);b=reader.authorizations(second['run_id'])
    result={'classification':'SYNTHETIC_INTEGRATION_AND_SEPARATE_HISTORICAL_REPLAY','synthetic_run_id':run,'authorization_run_id':auth['run_id'],'synthetic_stages':len(reader.run(run)['stages']),'authorization_status':auth['status'],'historical_runs':[first['run_id'],second['run_id']],'historical_companies':len(a),'authorized_historical_companies':sum(bool(x['facts']) for x in a),'deterministic_historical_bundles':canonical(a)==canonical(b),'external_network_attempts':len(calls),'live_llm_calls':0,'real_1628':'NOT_PERFORMED','release_count':len(reader.query('SELECT * FROM releases')),'limitation':'Synthetic values are NOT real-data validation. Missing evidence stays UNKNOWN. Historical replay validates authorization only.'}
    return result
