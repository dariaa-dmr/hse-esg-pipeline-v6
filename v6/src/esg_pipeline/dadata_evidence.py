from __future__ import annotations
import csv, hashlib, json, re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PROVIDER_STATUSES=("SUCCESS","NOT_FOUND","NOT_CHECKED","TRANSIENT_ERROR","PERMANENT_ERROR")
DADATA_FIELDS=("INN_dadata","CompanyName_dadata","Address_dadata","lat_dadata","lon_dadata","status_dadata","OKVED_dadata")

@dataclass(frozen=True)
class ResponseRecord:
    inn:str
    provider_status:str
    http_status:int|None
    error:str
    payload:dict[str,Any]
    response_id:str
    payload_sha256:str
    extracted:dict[str,str]
    company_legal_status:str


def normalize_inn(value:object)->str:
    digits="".join(ch for ch in str(value or "") if ch.isdigit())
    return digits if len(digits) in {10,12} else ""


def parse_dadata_payload(payload:dict[str,Any])->dict[str,str]:
    suggestions=payload.get("suggestions") or []
    if not suggestions:
        return {k:"" for k in DADATA_FIELDS}
    item=suggestions[0] or {}; data=item.get("data") or {}; name=data.get("name") or {}; address=data.get("address") or {}; state=data.get("state") or {}
    # Real DaData responses expose coordinates under address.data.geo_lat/geo_lon.
    # Keep a complete coordinate pair together; never combine two levels, and
    # preserve explicit numeric zero. The existing top-level format still works.
    nested = address.get("data") if isinstance(address.get("data"), dict) else {}
    top_pair = (address.get("geo_lat"), address.get("geo_lon"))
    nested_pair = (nested.get("geo_lat"), nested.get("geo_lon"))
    present = lambda v: v is not None and str(v).strip() != ""
    if all(present(v) for v in top_pair):
        coords = top_pair
    elif all(present(v) for v in nested_pair):
        coords = nested_pair
    else:
        coords = top_pair if any(present(v) for v in top_pair) else nested_pair
    return {
        "INN_dadata":str(data.get("inn") or ""),
        "CompanyName_dadata":str(name.get("full_with_opf") or item.get("value") or ""),
        "Address_dadata":str(address.get("unrestricted_value") or address.get("value") or ""),
        "lat_dadata":str(coords[0]) if present(coords[0]) else "",
        "lon_dadata":str(coords[1]) if present(coords[1]) else "",
        "status_dadata":str(state.get("status") or ""),
        "OKVED_dadata":str(data.get("okved") or ""),
    }


def _payload_hash(payload:dict[str,Any])->str:
    b=json.dumps(payload,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode("utf-8")
    return hashlib.sha256(b).hexdigest()


def infer_provider_status(obj:dict[str,Any])->str:
    explicit=str(obj.get("provider_status") or "").strip().upper()
    if explicit:
        if explicit not in PROVIDER_STATUSES or explicit=="NOT_CHECKED":
            raise ValueError(f"unsupported response-bundle provider_status: {explicit}")
        return explicit
    http=obj.get("http_status")
    payload=obj.get("payload") if isinstance(obj.get("payload"),dict) else obj
    if isinstance(http,int):
        if http==429 or http>=500: return "TRANSIENT_ERROR"
        if 400<=http<500: return "PERMANENT_ERROR"
    if payload.get("_error"):
        return "TRANSIENT_ERROR"
    suggestions=payload.get("suggestions") or []
    return "SUCCESS" if suggestions else "NOT_FOUND"


def load_response_bundle(path:Path|None)->dict[str,ResponseRecord]:
    if path is None: return {}
    out:dict[str,ResponseRecord]={}
    with Path(path).open(encoding="utf-8-sig") as f:
        for lineno,line in enumerate(f,1):
            if not line.strip(): continue
            obj=json.loads(line); inn=normalize_inn(obj.get("inn",""))
            if not inn: raise ValueError(f"response bundle line {lineno}: invalid INN")
            if inn in out: raise ValueError(f"response bundle duplicate INN: {inn}")
            status=infer_provider_status(obj)
            payload=obj.get("payload") if isinstance(obj.get("payload"),dict) else obj
            suggestions=payload.get("suggestions") or []
            if status=="SUCCESS" and not suggestions:
                raise ValueError(f"response bundle line {lineno}: SUCCESS requires at least one suggestion")
            if status=="NOT_FOUND" and suggestions:
                raise ValueError(f"response bundle line {lineno}: NOT_FOUND must not contain suggestions")
            ph=_payload_hash(payload)
            rid="DRESP_"+hashlib.sha256((inn+"|"+status+"|"+ph).encode()).hexdigest()[:24]
            extracted=parse_dadata_payload(payload) if status=="SUCCESS" else {k:"" for k in DADATA_FIELDS}
            legal=extracted.get("status_dadata","") if status=="SUCCESS" else ""
            out[inn]=ResponseRecord(inn,status,obj.get("http_status") if isinstance(obj.get("http_status"),int) else None,str(obj.get("error") or payload.get("_error") or ""),payload,rid,ph,extracted,legal)
    return out


def _severity_outcome(rule_ids:list[str],provider_status:str,policy:dict)->str:
    if "DADATA_INPUT_INN_INVALID" in rule_ids: return policy["rules"]["invalid_inn_outcome"]
    if "DADATA_INN_MISMATCH" in rule_ids: return policy["rules"]["inn_mismatch_outcome"]
    if provider_status in {"TRANSIENT_ERROR","PERMANENT_ERROR"}: return policy["rules"]["provider_error_outcome"]
    if provider_status=="NOT_CHECKED": return policy["rules"]["not_checked_outcome"]
    if provider_status=="NOT_FOUND": return policy["rules"]["not_found_outcome"]
    return policy["rules"]["success_outcome"]


def assess_rows(rows:list[dict[str,str]],bundle:dict[str,ResponseRecord],policy:dict)->tuple[list[dict[str,str]],list[dict[str,str]],list[dict[str,Any]]]:
    links=[]; findings=[]; responses=[]
    used=set()
    for row in rows:
        inn=normalize_inn(row.get("INN","")); rules=[]; resp=bundle.get(inn) if inn else None
        if not inn:
            provider="NOT_CHECKED"; rules.append("DADATA_INPUT_INN_INVALID")
            extracted={k:"" for k in DADATA_FIELDS}; response_id=""; ph=""; err=""; legal=""
        elif resp is None:
            provider="NOT_CHECKED"; rules.append("DADATA_NOT_CHECKED_OFFLINE")
            extracted={k:"" for k in DADATA_FIELDS}; response_id=""; ph=""; err=""; legal=""
        else:
            provider=resp.provider_status; extracted=resp.extracted; response_id=resp.response_id; ph=resp.payload_sha256; err=resp.error; legal=resp.company_legal_status
            if provider=="NOT_FOUND": rules.append("DADATA_NOT_FOUND")
            elif provider=="TRANSIENT_ERROR": rules.append("DADATA_TRANSIENT_ERROR")
            elif provider=="PERMANENT_ERROR": rules.append("DADATA_PERMANENT_ERROR")
            if provider=="SUCCESS" and extracted.get("INN_dadata") and extracted.get("INN_dadata")!=inn: rules.append("DADATA_INN_MISMATCH")
            if response_id and response_id not in used:
                used.add(response_id); responses.append({
                    "dadata_response_id":response_id,"inn_query":inn,"provider_status":provider,
                    "company_legal_status_dadata":legal,"http_status":"" if resp.http_status is None else str(resp.http_status),
                    "error":err,"payload_sha256":ph,**extracted,"raw_payload":json.dumps(resp.payload,ensure_ascii=False,sort_keys=True)
                })
        outcome=_severity_outcome(rules,provider,policy)
        link=dict(row); link.update({
            "inn_query":inn,"dadata_response_id":response_id,"provider_status":provider,
            "company_legal_status_dadata":legal,"dadata_outcome_shadow":outcome,
            "dadata_rule_ids":"|".join(rules),"dadata_findings_count":str(len(rules)),"dadata_payload_sha256":ph,
            **extracted,
        }); links.append(link)
        for rule in rules:
            msg={
                "DADATA_INPUT_INN_INVALID":"Input INN is not a 10/12-digit Dadata query candidate.",
                "DADATA_NOT_CHECKED_OFFLINE":"No offline Dadata response supplied; company is NOT_CHECKED, not inactive.",
                "DADATA_NOT_FOUND":"Dadata returned no company suggestion for this INN.",
                "DADATA_TRANSIENT_ERROR":"Dadata transport/provider failure is transient and must not become a company-status fact.",
                "DADATA_PERMANENT_ERROR":"Dadata request failed permanently; this is provider state, not company legal status.",
                "DADATA_INN_MISMATCH":"Returned Dadata INN differs from the query INN; evidence requires review.",
            }[rule]
            findings.append({"source_record_id":row.get("source_record_id",""),"INN":row.get("INN",""),"inn_query":inn,"rule_id":rule,"provider_status":provider,"dadata_response_id":response_id,"message":msg})
    return links,findings,responses


def summarize(links:list[dict[str,str]],responses:list[dict[str,Any]],bundle:dict[str,ResponseRecord],policy:dict)->dict:
    ps={k:0 for k in PROVIDER_STATUSES}; outcomes={"PASS":0,"REVIEW":0,"FAIL":0}
    unique=set()
    for r in links:
        ps[r["provider_status"]]+=1; outcomes[r["dadata_outcome_shadow"]]+=1
        if r.get("inn_query"): unique.add(r["inn_query"])
    legal={}
    for r in links:
        s=r.get("company_legal_status_dadata","")
        if s: legal[s]=legal.get(s,0)+1
    return {
        "policy_id":policy.get("policy_id"),"mode":"shadow","gating":False,"network_calls":0,"routing_changed":False,
        "rows":len(links),"unique_inn":len(unique),"offline_bundle_unique_inn":len(bundle),"materialized_response_records":len(responses),
        "provider_status_counts":ps,"company_legal_status_counts":legal,"shadow_outcomes":outcomes,
        "critical_semantic_rule":"provider_status and company_legal_status are independent; NOT_CHECKED/ERROR never imply INACTIVE"
    }


def write_csv(path:Path,rows:list[dict[str,Any]]):
    path.parent.mkdir(parents=True,exist_ok=True)
    fields=[]
    for r in rows:
        for k in r:
            if k not in fields: fields.append(k)
    with path.open("w",encoding="utf-8-sig",newline="") as f:
        if not fields: return
        w=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore"); w.writeheader(); w.writerows(rows)


def write_jsonl(path:Path,rows:list[dict[str,Any]]):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("w",encoding="utf-8") as f:
        for r in rows: f.write(json.dumps(r,ensure_ascii=False,sort_keys=True)+"\n")
