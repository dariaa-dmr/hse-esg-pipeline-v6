import json
from pathlib import Path
import pytest
from test_rfsd import COMPANIES, fact, META, setup_run, BASE
from test_rfsd_collect import sample, catalog
from esg_pipeline.financial_projection import project
from esg_pipeline.rfsd_collect import collect, materialize


def test_freshness_and_trust_are_independent():
    old=fact();old['reference_period']=2023
    p=project(COMPANIES,sample(2024),[old],2025,True)[0]
    assert p['latest_available']['selected_year']==2024
    assert p['latest_verified']['selected_year']==2023
    assert p['latest_source_reported']['status']=='SOURCE_REPORTED'
    assert p['outcome']=='FOUND_HISTORICAL'
    assert p['canonical_fact_writes']==0 and p['description_use']=='NOT_AUTHORIZED'


def test_incomplete_search_retains_found_value():
    p=project(COMPANIES,sample(2024),[],2025,False)[0]
    assert p['outcome']=='SEARCH_INCOMPLETE'
    assert p['latest_available']['value_rub']=='10000'


def test_projection_stable_and_conflict_explicit():
    obs=sample(2024,value='1')+sample(2024,value='2')
    a=project(COMPANIES,obs,[],2025,True)
    assert a==project(COMPANIES,list(reversed(obs)),[],2025,True)
    assert a[0]['outcome']=='CONFLICT'


def test_failed_download_count_and_cache_zero(tmp_path,monkeypatch):
    path,entry=catalog(tmp_path)
    assert collect(path,COMPANIES,[],tmp_path/'cache',2025)['acquisition_network_calls']==0
    entry.pop('path');entry['download_url']='https://example.org/fixture'
    calls=[]
    def failed(*args,**kwargs):raise OSError('offline fixture')
    monkeypatch.setattr('esg_pipeline.rfsd_collect.urlopen',failed)
    with pytest.raises(OSError):materialize(entry,tmp_path/'other',tmp_path,calls)
    assert len(calls)==1 and calls[0]['operation']=='download'
    assert materialize(entry,tmp_path/'cache',tmp_path,calls).is_file()
    assert len(calls)==1


def test_cli_primary_path_and_projection_registration(tmp_path,capsys):
    from esg_pipeline.cli import main
    runtime,run,_,_=setup_run(tmp_path)
    path,_=catalog(tmp_path)
    main(['--runtime',str(runtime),'--ddl',str(BASE/'database/registry.sql'),'rfsd-collect',
          '--run-id',run,'--catalog',str(path),'--target-year','2025','--cache',str(tmp_path/'cache')])
    result=json.loads(capsys.readouterr().out)
    assert result['summary']['acquisition_network_calls']==0
    assert Path(result['outputs']['financial_projection']).is_file()


def test_discovery_failure_keeps_network_attempt(tmp_path,monkeypatch):
    from esg_pipeline.rfsd_collect_stage import append_collection
    runtime,run,_,meta=setup_run(tmp_path)
    def fail(*a,**k):raise OSError('network unavailable')
    monkeypatch.setattr('esg_pipeline.rfsd_discover.urlopen',fail)
    with pytest.raises(OSError):
        append_collection(run,runtime,BASE/'database/registry.sql',metadata_template=meta,target_year=2025,cache=tmp_path/'cache')
    errors=list(runtime.rglob('error.json'))
    assert len(errors)==1
    assert json.loads(errors[0].read_text())['acquisition_network_calls']==1


def test_unsearchable_identity_is_accounted(tmp_path):
    path,_=catalog(tmp_path)
    companies=COMPANIES+[dict(identifier_type='NAME',identifier_value='Unknown company',company_candidate_id='C2')]
    result=collect(path,companies,[],tmp_path/'cache',2025)
    assert result['summary']['identity_excluded']==1
    assert result['identity_exclusions'][0]['company_candidate_id']=='C2'
