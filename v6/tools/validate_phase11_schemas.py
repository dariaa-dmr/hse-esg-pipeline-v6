from __future__ import annotations
import csv,json
from pathlib import Path
from jsonschema import validate
ROOT=Path(__file__).resolve().parents[1]
SCHEMAS={
 'geo_approval_decisions.csv':ROOT/'schemas/geo_approval_decision_v1.schema.json',
 'geo_approved_fact_snapshot.csv':ROOT/'schemas/geo_approved_fact_v1.schema.json',
 'geo_approval_review_queue.csv':ROOT/'schemas/geo_approval_queue_v1.schema.json',
 'geo_approval_findings.csv':ROOT/'schemas/geo_approval_finding_v1.schema.json',
}
results={}
for runtime in [ROOT/'validation_runtime_phase11_user',ROOT/'validation_runtime_phase11_cases']:
 for path in runtime.glob('runs/*/11_geo_approval_shadow/attempt_001/outputs/*'):
  if path.name not in SCHEMAS: continue
  schema=json.loads(SCHEMAS[path.name].read_text())
  with path.open(encoding='utf-8-sig',newline='') as f: rows=list(csv.DictReader(f))
  key=str(path)
  for row in rows: validate(row,schema)
  results[key]={'rows':len(rows),'schema':'PASS'}
for runtime in [ROOT/'validation_runtime_phase11_user',ROOT/'validation_runtime_phase11_cases']:
 for path in runtime.glob('runs/*/11_geo_approval_shadow/attempt_001/outputs/*.json'):
  json.loads(path.read_text(encoding='utf-8'))
print(json.dumps({'status':'PASS','files':len(results),'rows':sum(v['rows'] for v in results.values())},indent=2))
(ROOT.parent/'baseline/phase11_schema_validation.json').write_text(json.dumps({'status':'PASS','files':len(results),'rows':sum(v['rows'] for v in results.values())},indent=2)+'\n')
