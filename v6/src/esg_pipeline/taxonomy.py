from __future__ import annotations
import csv, json, re, unicodedata
from dataclasses import dataclass, asdict
from pathlib import Path

SEVERITY_RANK={"INFO":0,"WARNING":1,"REVIEW":2,"FAIL":3}

@dataclass(frozen=True)
class TaxonomyFinding:
    rule_id:str; severity:str; field:str; observed:str; canonical_value:str; message:str

@dataclass(frozen=True)
class TaxonomyAssessment:
    row:dict[str,str]; shadow_outcome:str; findings:tuple[TaxonomyFinding,...]
    canonical_sector:str; canonical_industry:str; canonical_subindustry:str
    def output_row(self):
        out=dict(self.row)
        out.update({
            "taxonomy_outcome_shadow":self.shadow_outcome,
            "taxonomy_findings_count":str(len(self.findings)),
            "taxonomy_rule_ids":"|".join(x.rule_id for x in self.findings),
            "canonical_sector_shadow":self.canonical_sector,
            "canonical_industry_shadow":self.canonical_industry,
            "canonical_subindustry_shadow":self.canonical_subindustry,
        })
        return out

def norm(s:str)->str:
    return re.sub(r"\s+"," ",unicodedata.normalize("NFKC",str(s or "")).replace("\xa0"," ")).strip().casefold()

def load_policy(path:Path)->dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))

class TaxonomyReference:
    def __init__(self,path:Path):
        self.path=Path(path)
        with self.path.open(encoding="utf-8-sig",newline="") as f: self.rows=list(csv.DictReader(f))
        self.triples={(r["sector"],r["industry"],r["subindustry"]) for r in self.rows}
        self.sectors={r["sector"] for r in self.rows}; self.industries={r["industry"] for r in self.rows}; self.subindustries={r["subindustry"] for r in self.rows}
        self.industry_sector={}; self.subindustry_parent={}
        for r in self.rows:
            self.industry_sector.setdefault(r["industry"],set()).add(r["sector"])
            self.subindustry_parent.setdefault(r["subindustry"],set()).add((r["industry"],r["sector"]))
        self.norm_sector={}; self.norm_industry={}; self.norm_subindustry={}
        for v in self.sectors: self.norm_sector.setdefault(norm(v),set()).add(v)
        for v in self.industries: self.norm_industry.setdefault(norm(v),set()).add(v)
        for v in self.subindustries: self.norm_subindustry.setdefault(norm(v),set()).add(v)
    def integrity(self):
        return {
          "rows":len(self.rows),"sectors":len(self.sectors),"industries":len(self.industries),"subindustries":len(self.subindustries),
          "industries_with_not_one_sector":sum(len(v)!=1 for v in self.industry_sector.values()),
          "subindustries_with_not_one_parent":sum(len(v)!=1 for v in self.subindustry_parent.values()),
          "normalized_sector_collisions":sum(len(v)>1 for v in self.norm_sector.values()),
          "normalized_industry_collisions":sum(len(v)>1 for v in self.norm_industry.values()),
          "normalized_subindustry_collisions":sum(len(v)>1 for v in self.norm_subindustry.values())}

def _resolve(value:str, exact:set[str], nmap:dict[str,set[str]]):
    if value in exact: return value,"EXACT"
    vals=nmap.get(norm(value),set()) if value else set()
    if len(vals)==1: return next(iter(vals)),"NORMALIZED_EQUIVALENT"
    return "","UNKNOWN"

def assess_record(row:dict[str,str], ref:TaxonomyReference, policy:dict)->TaxonomyAssessment:
    findings=[]
    values={k:str(row.get(k,"") or "").strip() for k in ("Sector","Industry","Subindustry")}
    resolved={}; states={}
    for field, exact, nmap in [
        ("Sector",ref.sectors,ref.norm_sector),("Industry",ref.industries,ref.norm_industry),("Subindustry",ref.subindustries,ref.norm_subindustry)]:
        v=values[field]
        if not v:
            findings.append(TaxonomyFinding(f"{field.upper()}_MISSING","FAIL",field,v,"",f"{field} is required for taxonomy assignment.")); resolved[field]=""; states[field]="MISSING"; continue
        c,s=_resolve(v,exact,nmap); resolved[field]=c; states[field]=s
        if s=="UNKNOWN": findings.append(TaxonomyFinding(f"{field.upper()}_UNKNOWN","FAIL",field,v,"",f"Value is not present in the audited taxonomy reference."))
        elif s=="NORMALIZED_EQUIVALENT": findings.append(TaxonomyFinding(f"{field.upper()}_NONCANONICAL_FORMATTING","REVIEW",field,v,c,"Value is unambiguously equivalent after Unicode/whitespace/case normalization; no automatic rewrite is performed."))
    s,i,u=resolved.get("Sector",""),resolved.get("Industry",""),resolved.get("Subindustry","")
    if s and i and s not in ref.industry_sector.get(i,set()):
        canonical=sorted(ref.industry_sector.get(i,set()))
        findings.append(TaxonomyFinding("INDUSTRY_SECTOR_MISMATCH","FAIL","Industry",values["Industry"],"|".join(canonical),"Industry exists but does not belong to the supplied Sector."))
    if u and i:
        parents=ref.subindustry_parent.get(u,set())
        if not any(pi==i for pi,ps in parents):
            canonical="|".join(sorted({pi for pi,ps in parents}))
            findings.append(TaxonomyFinding("SUBINDUSTRY_INDUSTRY_MISMATCH","FAIL","Subindustry",values["Subindustry"],canonical,"Subindustry exists but does not belong to the supplied Industry."))
    if u and s:
        parents=ref.subindustry_parent.get(u,set())
        if not any(ps==s for pi,ps in parents):
            canonical="|".join(sorted({ps for pi,ps in parents}))
            findings.append(TaxonomyFinding("SUBINDUSTRY_SECTOR_MISMATCH","FAIL","Subindustry",values["Subindustry"],canonical,"Subindustry exists but its audited hierarchy does not resolve to the supplied Sector."))
    maxrank=max([SEVERITY_RANK[x.severity] for x in findings],default=0)
    outcome="FAIL" if maxrank>=3 else "REVIEW" if maxrank>=2 else "PASS"
    return TaxonomyAssessment(row,outcome,tuple(findings),s,i,u)

def assess_rows(rows,ref,policy): return [assess_record(r,ref,policy) for r in rows]

def assessment_fields(base_fields): return list(base_fields)+["taxonomy_outcome_shadow","taxonomy_findings_count","taxonomy_rule_ids","canonical_sector_shadow","canonical_industry_shadow","canonical_subindustry_shadow"]

def write_assessments(path:Path,assessments):
    path.parent.mkdir(parents=True,exist_ok=True); rows=[a.output_row() for a in assessments]
    fields=list(rows[0].keys()) if rows else ["source_record_id","taxonomy_outcome_shadow"]
    tmp=path.with_name(path.name+".tmp")
    with tmp.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore"); w.writeheader(); w.writerows(rows)
    tmp.replace(path)

def write_findings(path:Path,assessments):
    rows=[]
    for a in assessments:
        for f in a.findings:
            rows.append({"source_record_id":a.row.get("source_record_id",""),"source_file":a.row.get("source_file",""),"source_row_no":a.row.get("source_row_no",""),"taxonomy_outcome_shadow":a.shadow_outcome,**asdict(f)})
    fields=["source_record_id","source_file","source_row_no","taxonomy_outcome_shadow","rule_id","severity","field","observed","canonical_value","message"]
    tmp=path.with_name(path.name+".tmp")
    with tmp.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(rows)
    tmp.replace(path); return len(rows)

def summarize(assessments,ref,policy):
    outcomes={"PASS":0,"REVIEW":0,"FAIL":0}; rules={}
    inns={}
    for a in assessments:
        outcomes[a.shadow_outcome]+=1
        inn=str(a.row.get("INN","") or "").strip(); sub=str(a.row.get("Subindustry","") or "").strip()
        if inn: inns.setdefault(inn,set()).add(sub)
        for f in a.findings: rules[f.rule_id]=rules.get(f.rule_id,0)+1
    return {"policy_id":policy.get("policy_id"),"mode":policy.get("mode"),"gating":bool(policy.get("gating",False)),"records":len(assessments),"shadow_outcomes":outcomes,"finding_rules":dict(sorted(rules.items())),"reference_integrity":ref.integrity(),"observed_unique_inn":len(inns),"observed_inn_with_multiple_subindustries":sum(len(v)>1 for v in inns.values()),"multi_label_is_error":False}
