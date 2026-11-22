"""Raw-only SPARK inventory. No semantic projection or fact promotion."""
from pathlib import Path, PurePosixPath
from collections import Counter
import csv,hashlib,io,json,re,stat,zipfile
import xml.etree.ElementTree as ET
from .productization import canonical,initialize,register_import,Orchestrator
from .spark_structure import _method_hint, _reports, normalize_inn

METHODS=('CompanyStructure','ExtendedReport')
MAX_FILE=128*1024*1024
MAX_TOTAL=4*1024*1024*1024

def safe_name(name):
    p=PurePosixPath(name)
    if '\\' in name or p.is_absolute() or '..' in p.parts or ':' in name:raise ValueError('UNSAFE_MEMBER_PATH')
    return str(p)

def members(source):
    source=Path(source);total=0
    if source.is_dir():
        for p in sorted(source.rglob('*')):
            if p.is_symlink():raise ValueError('SYMLINK_INPUT')
            if not p.is_file():continue
            if p.stat().st_size>MAX_FILE:raise ValueError('FILE_TOO_LARGE')
            total+=p.stat().st_size
            if total>MAX_TOTAL:raise ValueError('DELIVERY_TOO_LARGE')
            yield safe_name(p.relative_to(source).as_posix()),p.read_bytes()
    else:
        with zipfile.ZipFile(source) as z:
            for info in sorted(z.infolist(),key=lambda i:(i.filename,i.header_offset)):
                safe_name(info.filename)
                if stat.S_ISLNK(info.external_attr>>16):raise ValueError('SYMLINK_INPUT')
                if info.is_dir():continue
                if info.file_size>MAX_FILE:raise ValueError('FILE_TOO_LARGE')
                total+=info.file_size
                if total>MAX_TOTAL:raise ValueError('DELIVERY_TOO_LARGE')
                yield info.filename,z.read(info)

def read_cohort(path,expected_count=1628):
    with Path(path).open(encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f)
        if not reader.fieldnames or 'inn' not in reader.fieldnames:raise ValueError('COHORT_REQUIRES_INN_COLUMN')
        inns=[row['inn'].strip() for row in reader]
    if any(not re.fullmatch(r'[0-9]{10}|[0-9]{12}',x) for x in inns):raise ValueError('INVALID_COHORT_INN_NO_PADDING')
    if len(set(inns))!=len(inns):raise ValueError('DUPLICATE_COHORT_INN')
    if len(inns)!=expected_count:raise ValueError('COHORT_COUNT_MISMATCH')
    return sorted(inns)

def write_csv(path,rows,fields):
    with path.open('x',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields,lineterminator='\n');w.writeheader();w.writerows(rows)

def audit(source,cohort,out,expected_count=1628):
    expected=read_cohort(cohort,expected_count);out=Path(out);out.mkdir(parents=True,exist_ok=True)
    inventory=[];malformed=[];mismatches=[];unexpected=[];coverage=Counter();paths=Counter();hashes=Counter()
    for number,(name,data) in enumerate(members(source),1):
        sha=hashlib.sha256(data).hexdigest();paths[name]+=1;hashes[sha]+=1
        record={'file_no':number,'path':name,'sha256':sha,'size_bytes':len(data),'method':'','report_inn':'','status':'UNCLASSIFIED'}
        inventory.append(record)
        if name.lower().endswith('.xsd'):
            record['status']='SCHEMA_FILE';continue
        if not name.lower().endswith('.xml'):
            record['status']='UNEXPECTED_FILE';unexpected.append({'path':name,'reason':'NON_XML_FILE'});continue
        try:
            if b'<!DOCTYPE' in data.upper() or b'<!ENTITY' in data.upper():raise ET.ParseError('DTD_ENTITY_NOT_ALLOWED')
            root=ET.fromstring(data)
        except ET.ParseError as e:
            record['status']='MALFORMED';malformed.append({'path':name,'reason':str(e)});continue
        try:reports=_reports(root)
        except ValueError as e:
            record['status']='UNEXPECTED_STRUCTURE';unexpected.append({'path':name,'reason':str(e)});continue
        if len(reports)!=1:
            record['status']='UNEXPECTED_STRUCTURE';unexpected.append({'path':name,'reason':'ONE_REPORT_PER_FILE_REQUIRED'});continue
        report=reports[0];raw=(report.findtext('INN') or '').strip();inn=normalize_inn(raw)
        method=_method_hint(Path(name).name,data)
        # Exact supported layouts; no general descendant-INN lookup.
        cs=report.find('ShortName') is not None
        er=report.find('ShortNameRus') is not None or report.find('StructureInfo') is not None or report.find('LegalAddresses') is not None
        if cs==er or method not in METHODS or (method=='CompanyStructure' and not cs) or (method=='ExtendedReport' and not er):
            record['status']='UNEXPECTED_STRUCTURE';unexpected.append({'path':name,'reason':'METHOD_SCHEMA_UNRESOLVED_OR_CONFLICT'});continue
        record.update(method=method,report_inn=raw)
        if inn is None or raw!=inn:
            record['status']='IDENTITY_MISMATCH';mismatches.append({'path':name,'expected_inn':'','report_inn':raw,'reason':'INVALID_REPORT_INN'});continue
        hints=set(re.findall(r'(?<![0-9])(?:[0-9]{12}|[0-9]{10})(?![0-9])',name))
        if hints and hints!={inn}:
            record['status']='IDENTITY_MISMATCH';mismatches.append({'path':name,'expected_inn':'|'.join(sorted(hints)),'report_inn':inn,'reason':'PATH_REPORT_INN_MISMATCH'});continue
        record['status']='PRESENT' if inn in expected else 'EXTRA_COMPANY'
        coverage[inn,method]+=1
    duplicates=[]
    for r in inventory:
        reasons=[]
        if paths[r['path']]>1:reasons.append('DUPLICATE_PATH')
        if hashes[r['sha256']]>1:reasons.append('DUPLICATE_CONTENT')
        if r['report_inn'] and coverage[r['report_inn'],r['method']]>1:reasons.append('DUPLICATE_COMPANY_METHOD')
        if reasons:duplicates.append({'path':r['path'],'sha256':r['sha256'],'reason':'|'.join(reasons)})
    present={inn for inn,m in coverage};rows=[]
    for inn in sorted(set(expected)|present):
        a,b=(coverage[inn,m] for m in METHODS)
        rows.append({'inn':inn,'expected_member':str(inn in expected).lower(),'CompanyStructure':a,'ExtendedReport':b,'pair_complete':str(a==b==1).lower()})
    missing=[{'inn':inn} for inn in expected if inn not in present]
    extras=sorted(present-set(expected));paired=sum(coverage[i,METHODS[0]]==coverage[i,METHODS[1]]==1 for i in expected)
    metrics={'expected_companies':len(expected),'expected_unique_inn':len(set(expected)),'expected_leading_zero_inn':sum(i.startswith('0') for i in expected),'observed_unique_inn':len(present),'observed_leading_zero_inn':sum(i.startswith('0') for i in present),'files':len(inventory),'CompanyStructure_coverage':sum(coverage[i,METHODS[0]]>0 for i in expected),'ExtendedReport_coverage':sum(coverage[i,METHODS[1]]>0 for i in expected),'complete_method_pairs':paired,'missing_companies':len(missing),'extra_companies':len(extras),'duplicate_files':len(duplicates),'malformed_files':len(malformed),'identity_mismatches':len(mismatches),'unexpected_structure':len(unexpected),'xsd_validation':'NOT_PERFORMED_RAW_SHAPE_ONLY','semantic_apply':False}
    metrics['status']='PASS' if paired==len(expected) and not any([extras,duplicates,malformed,mismatches,unexpected]) else 'FAIL'
    manifest={'contract':'BULK_RAW_INTAKE_R1','cohort_sha256':hashlib.sha256(Path(cohort).read_bytes()).hexdigest(),'files':inventory,'logical_content_sha256':hashlib.sha256(canonical(inventory)).hexdigest(),'scope':'RAW_ONLY_NO_SEMANTIC_APPLY'}
    (out/'raw_manifest.json').write_bytes(canonical(manifest));(out/'intake_metrics.json').write_bytes(canonical(metrics))
    for name,values,fields in [('files_inventory',inventory,list(inventory[0]) if inventory else ['file_no','path','sha256','size_bytes','method','report_inn','status']),('company_method_coverage',rows,['inn','expected_member',*METHODS,'pair_complete']),('missing_inn',missing,['inn']),('duplicate_files',duplicates,['path','sha256','reason']),('malformed_files',malformed,['path','reason']),('identity_mismatches',mismatches,['path','expected_inn','report_inn','reason']),('unexpected_structure',unexpected,['path','reason']),('extra_inn',[{'inn':x} for x in extras],['inn'])]:write_csv(out/(name+'.csv'),values,fields)
    (out/'SHA256SUMS.txt').write_text(''.join(hashlib.sha256(p.read_bytes()).hexdigest()+'  '+p.name+'\n' for p in sorted(out.iterdir()) if p.is_file()), encoding='utf-8')
    return metrics

def run_intake(root,delivery,cohort,expected_count=1628,parent=None):
    root=Path(root).resolve();initialize(root);delivery=Path(delivery)
    if delivery.is_dir():
        # A deterministic raw envelope, not semantic normalization. Original files untouched.
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            envelope=Path(d)/'delivery.zip'
            with zipfile.ZipFile(envelope,'w',zipfile.ZIP_DEFLATED) as z:
                for name,data in members(delivery):
                    info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0));z.writestr(info,data)
            raw=register_import(root,envelope,'RAW_BULK_DELIVERY')
    else:raw=register_import(root,delivery,'RAW_BULK_DELIVERY')
    refs={'delivery':raw,'cohort':register_import(root,cohort,'EXPECTED_COHORT')}
    def handler(paths,out,refs):
        result=audit(paths['delivery'],paths['cohort'],out,expected_count)
        return ('SUCCEEDED' if result['status']=='PASS' else 'FAILED'),{p.name:p for p in out.iterdir()}
    def readiness(paths,out,refs):
        data={'status':'RAW_INTAKE_PASSED_SEMANTIC_APPLY_NOT_AUTHORIZED','input_artifact_refs':refs}
        p=out/'readiness.json';p.write_bytes(canonical(data));return 'SUCCEEDED',{'readiness':p}
    o=Orchestrator(root)
    try:return o.execute([{'name':'bulk_raw_intake','handler':handler},{'name':'bulk_readiness','dependencies':['bulk_raw_intake'],'inputs':['intake_metrics.json'],'handler':readiness}],refs,parent)
    finally:o.close()
