from __future__ import annotations
import csv,json,shutil
from pathlib import Path
from esg_pipeline.geo_approval import run_phase11
ROOT=Path(__file__).resolve().parents[1]
DDL=ROOT/'database/registry.sql'; SP=ROOT/'policies/structural_policy_v1.json'; TP=ROOT/'policies/taxonomy_policy_v1.json'; TREF=ROOT/'references/taxonomy_current_prod_20260930/taxonomy_reference_v1.csv'; DP=ROOT/'policies/dadata_policy_v1.json'; CP=ROOT/'policies/company_resolution_policy_v1.json'; GP=ROOT/'policies/geo_evidence_policy_v1.json'; GNP=ROOT/'policies/geo_location_normalization_policy_v1.json'; RREF=ROOT/'references/regions_current_20260930/regions_reference_v1.csv'; GSP=ROOT/'policies/geo_semantic_resolution_policy_v1.json'; GGATE=ROOT/'policies/geo_candidate_gate_policy_v2.json'; P10=ROOT/'policies/spark_geo_completion_policy_v1.json'; AP=ROOT/'policies/geo_approval_policy_v1.json'; SR=ROOT/'policies/geo_source_registry_v1.json'
HEADER='Sector,Industry,Subindustry,CompanyName,CompanyNameOfficial,INN,RegionRegistration,RegionHeadOffice,RegionOperation,Description,URL,Source\n'; S='Агропродовольственный сектор'; I='Сельское хозяйство'; U='Птицеводство и яичное производство'
def input_csv(p): p.write_text(HEADER+f'{S},{I},{U},Test,ООО «Тест»,1234567890,Вологодская область,,,D,,src\n',encoding='utf-8-sig'); return p
def dadata(p,address):
 payload={"suggestions":[{"value":"ООО Тест","data":{"inn":"1234567890","name":{"full_with_opf":"ООО Тест"},"address":{"unrestricted_value":address,"geo_lat":"59.0","geo_lon":"39.0"},"state":{"status":"ACTIVE"},"okved":"01.47"}}]}; p.write_text(json.dumps({'inn':'1234567890','provider_status':'SUCCESS','payload':payload},ensure_ascii=False)+'\n',encoding='utf-8'); return p
def spark(p,address,region='Вологодская область',code='35',city='Вологда',lat='59.0',lon='39.0'):
 fields=['INN','SparkID','SparkSourceFile','SparkReportActualDate','SparkExtractionStatus','SparkExtractionConfidence','SparkRegion','SparkRegionCode','SparkCity','SparkAddress','SparkLatitude','SparkLongitude']; row={'INN':'1234567890','SparkID':'SP1','SparkSourceFile':'report.xml','SparkReportActualDate':'2026-09-30','SparkExtractionStatus':'ok','SparkExtractionConfidence':'high','SparkRegion':region,'SparkRegionCode':code,'SparkCity':city,'SparkAddress':address,'SparkLatitude':lat,'SparkLongitude':lon};
 with p.open('w',encoding='utf-8-sig',newline='') as f: w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerow(row)
 return p
def run(name,runtime,input_path,d=None,s=None):
 return run_phase11(input_path,runtime,DDL,structural_policy_path=SP,taxonomy_policy_path=TP,taxonomy_reference_path=TREF,dadata_policy_path=DP,response_bundle_path=d,company_resolution_policy_path=CP,geo_evidence_policy_path=GP,geo_normalization_policy_path=GNP,region_reference_path=RREF,geo_semantic_policy_path=GSP,geo_gate_policy_path=GGATE,spark_geo_bundle_path=s,spark_geo_completion_policy_path=P10,approval_policy_path=AP,source_registry_path=SR,notes=f'Phase11 calibration: {name}')
def summ(r):
 p=r['phase11']; return {'run_id':p['run_id'],'stage_status':p['stage_status'],'approval_summary':p['geo_approval'],'qg_total':len(p['quality_checks']),'qg_pass':sum(q['status']=='PASS' for q in p['quality_checks']),'qg_failed':[q['check_name'] for q in p['quality_checks'] if q['status']!='PASS']}
def main():
 user=ROOT/'validation_runtime_phase11_user'; cases=ROOT/'validation_runtime_phase11_cases'
 for p in (user,cases):
  if p.exists(): shutil.rmtree(p)
  p.mkdir(parents=True)
 user_result=run('user_sample_3_no_verified_geo',user,ROOT.parent/'examples/user_sample_3.csv')
 inp=input_csv(cases/'case_input.csv'); a='160000, Вологодская обл., г Вологда, ул Тестовая, д 1'; b='160000, Вологодская обл., г Вологда, ул Б, д 2'; spb='190000, г Санкт-Петербург, Невский пр-кт, д 1'
 cases_in=[('dadata_only',dadata(cases/'d1.jsonl',a),None),('dadata_spark_agreement',dadata(cases/'d2.jsonl',a),spark(cases/'s2.csv',a)),('same_region_address_review',dadata(cases/'d3.jsonl',a),spark(cases/'s3.csv',b)),('verified_region_conflict',dadata(cases/'d4.jsonl',a),spark(cases/'s4.csv',spb,'г. Санкт-Петербург','78','Санкт-Петербург','59.9','30.3')),('source_only_no_verified',None,None)]
 results={n:summ(run(n,cases,inp,d,s)) for n,d,s in cases_in}
 out={'user':summ(user_result),'cases':results,'historical_173_expected':{'basis':'Phase09 V2 frozen historical regression + Phase10 historical verification summary','companies':173,'registration_verified_candidates':141,'registration_expected_approved_shadow':141,'registration_manual_verification':32,'headquarters_unknown':173,'operation_unknown':173,'verified_conflicts_auto_resolved':0,'note':'Derived expectation only; raw historical Phase10 verified snapshot is not present in the recovered package, so no fresh historical Phase11 rerun is claimed.'}}
 (ROOT.parent/'baseline/phase11_calibration_summary.json').write_text(json.dumps(out,ensure_ascii=False,indent=2,sort_keys=True)+'\n',encoding='utf-8'); print(json.dumps(out,ensure_ascii=False,indent=2))
if __name__=='__main__': main()
