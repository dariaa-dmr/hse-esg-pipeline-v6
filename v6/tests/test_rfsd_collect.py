import copy
import csv
import json
import pytest
from esg_pipeline.rfsd import observations
from esg_pipeline.rfsd_collect import collect, select_coverage, materialize, sha
from esg_pipeline import rfsd_discover
from test_rfsd import COMPANIES, META, ROW, fact


def sample(year=2024,value='10',**flags):
    return observations(enumerate([dict(ROW,line_2110=value,**flags)],1),COMPANIES,dict(META,partition_year=year),'a'*64,year)[0]

def test_historical_fallback_keeps_year_and_quality():
    result=select_coverage(COMPANIES,sample(imputed='1'),[],2026,True)[0]
    assert result['selected_year']==2024 and result['age_years']==2
    assert result['status']=='SOURCE_REPORTED_REVIEW' and result['value_rub']=='10000'

def test_current_verified_wins_and_no_mutation():
    facts=[fact()]; before=copy.deepcopy(facts)
    r=select_coverage(COMPANIES,sample(2025),facts,2025,True)[0]
    assert r['status']=='VERIFIED' and r['value_rub']=='1234567' and facts==before

def test_newer_report_does_not_overwrite_older_verified():
    f=fact();f['reference_period']=2023
    r=select_coverage(COMPANIES,sample(2024),[f],2025,True)[0]
    assert r['selected_year']==2024 and r['status']=='SOURCE_REPORTED'
    assert f['reference_period']==2023

def test_missing_zero_and_future_are_distinct():
    assert select_coverage(COMPANIES,sample(value='0'),[],2025,True)[0]['value_rub']=='0'
    assert select_coverage(COMPANIES,sample(2026),[],2025,True)[0]['status']=='NOT_FOUND'
    assert select_coverage(COMPANIES,[],[],2025,False)[0]['status']=='SEARCH_INCOMPLETE'

def test_conflicts_preserved():
    r=select_coverage(COMPANIES,sample(value='1')+sample(value='2'),[],2025,True)[0]
    assert r['status']=='CONFLICT' and r['value_rub'] is None
    assert r['candidate_values']==['1000','2000']

def catalog(tmp_path):
    source=tmp_path/'source.csv'
    with source.open('w') as f:
        w=csv.DictWriter(f,fieldnames=list(ROW));w.writeheader();w.writerow(ROW)
    entry=dict(path='source.csv',format='csv',sha256=sha(source),metadata=dict(META,partition_year=2024))
    path=tmp_path/'catalog.json';path.write_text(json.dumps(dict(contract='RFSD_CATALOG_V1',partitions=[entry])))
    return path,entry

def test_repeatable_cache_and_collection(tmp_path):
    path,entry=catalog(tmp_path)
    first=collect(path,COMPANIES,[],tmp_path/'cache',2025)
    (tmp_path/'source.csv').unlink()
    assert collect(path,COMPANIES,[],tmp_path/'cache',2025)==first
    assert first['summary']['with_value']==1 and first['summary']['historical']==1

def test_failed_acquisition_not_missing(tmp_path):
    path,entry=catalog(tmp_path)
    (tmp_path/'source.csv').write_text('corrupted')
    r=collect(path,COMPANIES,[],tmp_path/'cache',2025)
    assert not r['acquisition_complete'] and r['coverage'][0]['status']=='SEARCH_INCOMPLETE'
    assert list((tmp_path/'cache').glob('*.partial'))==[]

def test_discovery_pins_revision(monkeypatch):
    responses=iter([{'sha':'b'*40},[{'type':'file','path':'RFSD/year=2024/part-0.parquet','size':123,'lfs':{'oid':'a'*64}}]])
    monkeypatch.setattr(rfsd_discover,'fetch',lambda _:next(responses))
    result=rfsd_discover.discover(META)
    assert result['partitions'][0]['metadata']['partition_year']==2024
    assert '/'+ 'b'*40+'/' in result['partitions'][0]['download_url']


def test_foundation_integration_attempts_and_integrity(tmp_path):
    import sqlite3
    from test_rfsd import setup_run, BASE
    from esg_pipeline.rfsd_collect_stage import append_collection
    runtime,run,src,meta=setup_run(tmp_path)
    path,entry=catalog(tmp_path)
    args=dict(catalog_path=path,target_year=2026,cache=tmp_path/'cache')
    a=append_collection(run,runtime,BASE/'database/registry.sql',**args)
    b=append_collection(run,runtime,BASE/'database/registry.sql',**args)
    assert a['stage_status']==b['stage_status']=='SUCCEEDED_WITH_REVIEW'
    assert a['stage_run_id']!=b['stage_run_id']
    assert a['summary']['summary']['historical']==1
    assert __import__('pathlib').Path(a['outputs']['observations']).read_bytes()==__import__('pathlib').Path(b['outputs']['observations']).read_bytes()
    with sqlite3.connect(runtime/'pipeline_registry.sqlite') as c:
        assert c.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        assert c.execute('SELECT COUNT(*) FROM releases').fetchone()[0]==0
        for path,digest in c.execute('SELECT path,sha256 FROM artifacts'):
            assert sha(runtime/path)==digest
