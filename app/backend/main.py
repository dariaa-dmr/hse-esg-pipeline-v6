from pathlib import Path
import os,sqlite3
from fastapi import FastAPI,HTTPException,Query
from fastapi.responses import Response
from esg_pipeline.control_read import Reader

def create_app(root=None):
    reader=Reader(root or os.environ.get('V6_WORKSPACE',Path(__file__).resolve().parents[2]))
    app=FastAPI(title='HSE ESG V6 Control Center',version='R3')
    @app.exception_handler(KeyError)
    async def missing(request,exc):
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=404,content={'detail':'Not found'})
    @app.exception_handler(ValueError)
    async def invalid(request,exc):
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=409,content={'detail':str(exc)})
    @app.exception_handler(sqlite3.Error)
    @app.exception_handler(OSError)
    async def unavailable(request,exc):
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=503,content={'detail':type(exc).__name__+': '+str(exc)})
    @app.get('/api/diagnostics')
    def diagnostics():
        from esg_pipeline.operations import diagnostics
        return diagnostics(reader.root)
    @app.get('/api/health')
    def health():
        reader.query('SELECT 1 FROM pipeline_runs LIMIT 1')
        return {'status':'ok','runtime':'independent','mode':'READ_ONLY','version':'R3'}
    @app.get('/api/dashboard')
    def dashboard():return reader.dashboard()
    @app.get('/api/runs')
    def runs():return reader.runs()
    @app.get('/api/runs/{rid}')
    def run(rid:str):return reader.run(rid)
    @app.get('/api/companies')
    def companies(search:str='',run_id:str|None=None,offset:int=Query(0,ge=0),limit:int=Query(50,ge=1,le=500)):
        rows=reader.companies(search,run_id);return {'total':len(rows),'items':rows[offset:offset+limit]}
    @app.get('/api/companies/{inn}')
    def company(inn:str,run_id:str|None=None):return reader.company(inn,run_id)
    @app.get('/api/review')
    def review(reason:str='',status:str='',category:str='',run_id:str|None=None,offset:int=Query(0,ge=0),limit:int=Query(100,ge=1,le=500)):
        rows=reader.review(reason,status,category,run_id);return {'total':len(rows),'items':rows[offset:offset+limit]}
    @app.get('/api/artifacts')
    def artifacts():return reader.artifacts()
    @app.get('/api/artifacts/{aid}')
    def artifact(aid:str):return reader.artifact(aid)
    @app.get('/api/artifacts/{aid}/content')
    def content(aid:str):
        data=reader.content(aid)
        if len(data)>64*1024*1024:raise HTTPException(413,'Use local registered artifact for large files')
        return Response(data,media_type='application/octet-stream',headers={'Content-Disposition':'attachment; filename="artifact.bin"'})
    @app.get('/api/releases')
    def releases():return {'authorization':'NOT_AUTHORIZED','items':reader.releases()}
    @app.get('/api/budibase')
    def budibase():return {'inspection_packages':reader.operator_packages(),'status':'NOT_AUTHORIZED','projection':'INSPECTION_ONLY' if reader.operator_packages() else 'DRY_RUN_NOT_YET_BUILT','prod_writes':0,'dev_writes':0,'budibase_writes':0,'scope':'This R1 runtime; remote environments not queried'}
    return app
app=create_app()
