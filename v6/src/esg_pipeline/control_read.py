"""Read models over V6 artifacts/registry; no evidence decisions here."""
from pathlib import Path
from collections import Counter
import sqlite3,json,hashlib

class Reader:
    def __init__(self,root):self.root=Path(root).resolve();self.runtime=self.root/'runtime'
    def query(self,sql,args=()):
        # Use a properly escaped file URI: '#' and '%' in Windows folder names
        # must not be interpreted as part of SQLite URI syntax.
        registry_uri = (self.runtime / 'pipeline_registry.sqlite').resolve().as_uri() + '?mode=ro'
        with sqlite3.connect(registry_uri, uri=True) as db:
            db.row_factory=sqlite3.Row
            return [dict(r) for r in db.execute(sql,args)]
    def runs(self):return self.query('SELECT * FROM pipeline_runs ORDER BY created_at DESC')
    def run(self,rid):
        rows=self.query('SELECT * FROM pipeline_runs WHERE run_id=?',(rid,))
        if not rows:raise KeyError(rid)
        row=rows[0];row['children']=self.query('SELECT run_id,status,created_at FROM pipeline_runs WHERE parent_run_id=?',(rid,));row['quality_checks']=self.query('SELECT * FROM quality_checks WHERE scope_id=?',(rid,));row['stages']=self.query('SELECT * FROM stage_runs WHERE run_id=? ORDER BY started_at,attempt',(rid,))
        for s in row['stages']:
            sid=s['stage_run_id']
            s['inputs']=self.query('SELECT i.input_role,a.* FROM stage_inputs i JOIN artifacts a USING(artifact_id) WHERE stage_run_id=?',(sid,))
            s['outputs']=self.query('SELECT o.output_role,a.* FROM stage_outputs o JOIN artifacts a USING(artifact_id) WHERE stage_run_id=?',(sid,))
            s['quality_checks']=self.query('SELECT * FROM quality_checks WHERE scope_id=?',(sid,))
        row['live_sources']=self.stage_json(rid,'live_provider_summary','summary') or self.stage_json(rid,'live_operator_request','preflight')
        return row
    def stage_json(self,rid,stage,role):
        rows=self.query('SELECT a.artifact_id FROM artifacts a JOIN stage_outputs o USING(artifact_id) JOIN stage_runs s USING(stage_run_id) WHERE s.run_id=? AND s.stage_name=? AND o.output_role=? ORDER BY s.attempt DESC LIMIT 1',(rid,stage,role))
        if not rows:return None
        try:return json.loads(self.content(rows[0]['artifact_id']))
        except (ValueError,KeyError,OSError):return {'status':'ARTIFACT_UNAVAILABLE'}
    def descriptions(self,rid):
        rows=self.query("SELECT a.artifact_id FROM artifacts a JOIN stage_outputs o USING(artifact_id) JOIN stage_runs s USING(stage_run_id) WHERE s.run_id=? AND s.stage_name='snapshot_derived_descriptions' AND o.output_role='derived_descriptions' ORDER BY s.attempt DESC LIMIT 1",(rid,))
        if not rows:return []
        try:return [json.loads(x) for x in self.content(rows[0]['artifact_id']).decode().splitlines() if x.strip()]
        except (ValueError,KeyError,OSError):return [{'status':'ARTIFACT_UNAVAILABLE'}]
    def artifacts(self):return self.query('SELECT * FROM artifacts ORDER BY created_at DESC')
    def artifact(self,aid):
        rows=self.query('SELECT * FROM artifacts WHERE artifact_id=?',(aid,))
        if not rows:raise KeyError(aid)
        r=rows[0];r['consumers']=self.query('SELECT i.*,s.run_id,s.stage_name,s.status FROM stage_inputs i JOIN stage_runs s USING(stage_run_id) WHERE artifact_id=?',(aid,))
        r['producer']=self.query('SELECT * FROM stage_runs WHERE stage_run_id=?',(r['created_by_stage_run_id'],))
        try:
            p=self.path(r)
            r['integrity_status']='MISSING' if not p.is_file() else 'VERIFIED' if hashlib.sha256(p.read_bytes()).hexdigest()==r['sha256'] else 'HASH_MISMATCH'
        except (OSError,ValueError):r['integrity_status']='UNAVAILABLE'
        r['hash_verified']=r['integrity_status']=='VERIFIED'
        return r
    def path(self,r):
        # SQLite registries created on Windows store relative paths with "\\".
        # Normalize only the separator: never reinterpret an absolute path from
        # another OS as a relative path inside this runtime.
        from pathlib import PureWindowsPath
        raw = str(r['path'])
        if PureWindowsPath(raw).is_absolute() and not Path(raw).is_absolute():
            raise ValueError('ARTIFACT_FOREIGN_ABSOLUTE_PATH')
        p = Path(raw.replace('\\', '/'))
        p = (p if p.is_absolute() else self.runtime/p).resolve()
        if not p.is_relative_to(self.runtime.resolve()):
            raise ValueError('ARTIFACT_OUTSIDE_RUNTIME')
        return p
    def content(self,aid):
        rows=self.query('SELECT * FROM artifacts WHERE artifact_id=?',(aid,))
        if not rows:raise KeyError(aid)
        p=self.path(rows[0]);data=p.read_bytes()
        if hashlib.sha256(data).hexdigest()!=rows[0]['sha256']:raise ValueError('ARTIFACT_HASH_MISMATCH')
        return data
    def snapshot_ref(self,run_id=None):
        if run_id:
            rows=self.query("SELECT a.* FROM stage_inputs i JOIN artifacts a USING(artifact_id) JOIN stage_runs s USING(stage_run_id) WHERE s.run_id=? AND i.input_role='snapshot' ORDER BY s.started_at DESC LIMIT 1",(run_id,))
        else:rows=self.query("SELECT * FROM artifacts WHERE artifact_type='IMPORTED_SNAPSHOT' ORDER BY created_at DESC LIMIT 1")
        if not rows and run_id:
            rows=self.query("SELECT a.* FROM artifacts a JOIN stage_outputs o USING(artifact_id) JOIN stage_runs s USING(stage_run_id) WHERE s.run_id=? AND o.output_role='snapshot' AND a.artifact_type='SNAPSHOT_SNAPSHOT' AND s.status IN ('SUCCEEDED','SUCCEEDED_WITH_REVIEW') ORDER BY s.started_at DESC LIMIT 1",(run_id,))
        return rows[0] if rows else None
    def snapshots(self,run_id=None):
        ref=self.snapshot_ref(run_id)
        return [json.loads(s) for s in self.content(ref['artifact_id']).splitlines()] if ref else []
    def authorizations(self,run_id=None):
        q="SELECT a.* FROM artifacts a JOIN stage_runs s ON a.created_by_stage_run_id=s.stage_run_id WHERE a.artifact_type='DESCRIPTION_INPUTS' AND s.status IN ('SUCCEEDED','SUCCEEDED_WITH_REVIEW')"
        args=()
        if run_id:q+=' AND s.run_id=?';args=(run_id,)
        rows=self.query(q+' ORDER BY s.started_at DESC LIMIT 1',args)
        return [json.loads(s) for s in self.content(rows[0]['artifact_id']).splitlines()] if rows else []
    def companies(self,search='',run_id=None):
        return [{'inn':r['identity']['identifier_value'],'name':r['identity']['preferred_name_candidate'],'company_candidate_id':r['company_candidate_id'],'identity_status':r['identity']['resolution_outcome_shadow'],'blockers':r['blockers'],'snapshot_row_id':r.get('snapshot_row_id')} for r in self.snapshots(run_id) if search.lower() in (r['identity']['identifier_value']+' '+r['identity']['preferred_name_candidate']).lower()]
    def company(self,inn,run_id=None):
        matches=[r for r in self.snapshots(run_id) if r['identity']['identifier_value']==inn]
        if len(matches)!=1:raise KeyError(inn)
        row=matches[0];auth=next((a for a in self.authorizations(run_id) if a['company_candidate_id']==row['company_candidate_id']),None)
        nodes=[]
        def walk(v,path):
            if isinstance(v,dict):
                for k,x in v.items():
                    if k.endswith(('_id','_ids')) or k in {'policy_version','policy_snapshot_digest','sha256'}:nodes.append({'pointer':path+'/'+k,'value':x})
                    walk(x,path+'/'+k)
            elif isinstance(v,list):
                for i,x in enumerate(v):walk(x,path+'/'+str(i))
        walk(row,'/snapshot');walk(auth,'/authorization')
        return {'snapshot':row,'description_authorization':auth,'derived_description':next((d for d in self.descriptions(run_id) if d.get('snapshot_row_id')==row['snapshot_row_id']),None),'provenance':nodes,'artifact':self.snapshot_ref(run_id),'limitation':'Pointers preserve original IDs. Historical external artifacts may be unavailable; no fabricated ID resolution.'}
    def review(self,reason='',status='',category='',run_id=None):
        rows=[];identities={r['company_candidate_id']:r['identity']['identifier_value'] for r in self.snapshots(run_id)}
        for a in self.authorizations(run_id):
            for item in a['excluded']:
                r={'inn':identities.get(a['company_candidate_id']),'company_candidate_id':a['company_candidate_id'],**item}
                if reason and reason not in json.dumps(item.get('reason_codes',[])):continue
                if status and status not in str(item.get('disposition','')):continue
                if category and category not in str(item.get('snapshot_pointer','')+' '+item.get('metric','')):continue
                rows.append(r)
        if run_id and self.query("SELECT 1 FROM stage_runs WHERE run_id=? AND stage_name='operator_run_request'",(run_id,)):
            import csv,io
            arts=self.query("SELECT a.* FROM artifacts a JOIN stage_outputs o USING(artifact_id) JOIN stage_runs s USING(stage_run_id) WHERE s.run_id=? AND o.output_role IN ('completion_queue','review_queue') ORDER BY s.started_at",(run_id,))
            for art in arts:
                for item in csv.DictReader(io.StringIO(self.content(art['artifact_id']).decode('utf-8-sig'))):
                    item=dict(item,inn=item.get('inn') or identities.get(item.get('company_candidate_id')),review_source='NATIVE_GEO',artifact_id=art['artifact_id'])
                    hay=json.dumps(item,ensure_ascii=False)
                    if all(not v or v in hay for v in [reason,status,category]):rows.append(item)
        return rows
    def operator_packages(self):
        rows=self.query("SELECT a.* FROM artifacts a JOIN stage_outputs o USING(artifact_id) WHERE o.output_role='projection_inspection' ORDER BY a.created_at DESC")
        return [dict(artifact=self.artifact(r['artifact_id']),payload=json.loads(self.content(r['artifact_id']))) for r in rows]
    def releases(self):
        rows=self.query('SELECT * FROM releases ORDER BY created_at DESC')
        for r in rows:
            r['artifacts']=[self.artifact(a['artifact_id']) for a in self.query('SELECT artifact_id FROM release_artifacts WHERE release_id=?',(r['release_id'],))]
            r['publication']='NOT_AUTHORIZED'
        return rows
    def dashboard(self):
        runs=self.runs();snapshot=self.snapshot_ref();rows=self.snapshots();a=self.authorizations()
        return {'operator_runs':self.query("SELECT DISTINCT r.* FROM pipeline_runs r JOIN stage_runs s USING(run_id) WHERE s.stage_name='operator_run_request' ORDER BY r.created_at DESC LIMIT 10"),'baseline':json.loads((self.root/'CURRENT_BASELINE.json').read_text(encoding='utf-8')),'current_run':self.run(runs[0]['run_id']) if runs else None,'companies_processed':len(rows),'count_scope':'imported historical Snapshot corpus; not 1628 delivery','identity_status_counts':dict(Counter(r['identity']['resolution_outcome_shadow'] for r in rows)),'geo_status_counts':dict(Counter(g['status'] for r in rows for g in r['geography'].values())),'stage_status_counts':dict(Counter(r['status'] for r in self.query('SELECT status FROM stage_runs'))),'qg_counts':dict(Counter(r['status'] for r in self.query('SELECT status FROM quality_checks'))),'current_snapshot':snapshot,'description_authorization':{'evaluated':len(a),'authorized':sum(bool(x['facts']) for x in a),'blocked':sum(not x['facts'] for x in a)},'release_status':'NOT_AUTHORIZED','budibase':{'status':'NOT_AUTHORIZED','projection':'DRY_RUN_NOT_YET_BUILT','writes':0},'intake_status':self.intake_status(),'generation':'AUTHORIZATION_V2_GATED_UNPUBLISHED'}

    def intake_status(self):
        rows=self.query("SELECT a.artifact_id FROM artifacts a JOIN stage_runs s ON a.created_by_stage_run_id=s.stage_run_id WHERE s.stage_name='bulk_raw_intake' AND a.artifact_type='INTAKE_METRICS.JSON' ORDER BY s.started_at DESC LIMIT 1")
        if not rows:return 'WAITING_FOR_REAL_1628_INPUT'
        metrics=json.loads(self.content(rows[0]['artifact_id']))
        return 'RAW_INTAKE_'+metrics['status']
