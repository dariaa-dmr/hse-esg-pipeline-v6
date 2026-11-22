"""Developer fixture demo; synthetic RFSD values, NOT a 1628-company run."""
import json
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'));sys.path.insert(0,str(ROOT/'tests'))
from test_phase10_spark_structure_v2 import Phase10SparkStructureV2Tests
from test_rfsd_collect import catalog
from esg_pipeline.geo_approval import run_phase11
from esg_pipeline.rfsd_collect_stage import append_collection
from esg_pipeline.snapshot_stage import append_snapshot
from esg_pipeline.util import file_sha256

out=ROOT.parent/'validation_prebulk_demo'
out.mkdir(exist_ok=False)
x=Phase10SparkStructureV2Tests();x.setUp()
try:
    runtime=out/'runtime'
    result=run_phase11(x._input_for_inns(['0274051582']),runtime,x.ddl,**x._common(),spark_structure_bundle_path=x.fixtures,spark_geo_completion_policy_v2_path=x.p10v2)
    before={p:file_sha256(Path(p)) for p in result['phase11']['outputs'].values()}
    source=out/'inputs';source.mkdir();path,_=catalog(source)
    run=result['phase11']['run_id']
    collection=append_collection(run,runtime,x.ddl,catalog_path=path,target_year=2025,cache=runtime/'cache/rfsd')
    snapshot=append_snapshot(run,runtime,x.ddl,target_year=2025)
    summary=dict(fixture_only=True,companies=1,run_id=run,geo_unchanged=all(file_sha256(Path(p))==h for p,h in before.items()),
        collection=collection,snapshot=snapshot,bulk_1628='NOT_RUN')
    (out/'RESULT.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
    print(json.dumps(dict(fixture_only=True,companies=1,geo_unchanged=summary['geo_unchanged']),ensure_ascii=False))
finally:x.tearDown()
