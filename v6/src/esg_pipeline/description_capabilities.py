"""Read-only adapters over pinned upstream registries; no provider activation.

Registry files are loaded once at module initialization. Authorization itself is
pure and accepts no caller-supplied registry overrides or external evidence.
"""
from pathlib import Path
import hashlib
import json
from .evidence_policy import CAPABILITIES, CONTRACT as FINANCIAL_POLICY_VERSION
from .rfsd import digest

_GEO_PINS = {
    'GEO_SOURCE_REGISTRY_V1': ('geo_source_registry_v1.json', 'bf53b80a1595a7cd65c20624bb42ce4ff12a81ad6b9944c9e9f554eebb01976d'),
    'GEO_SOURCE_REGISTRY_V2': ('geo_source_registry_v2.json', '0236fe6b4a979f5b4f72b3cf3e378d5aa986917bc147234638b4c5d0f4238f71'),
}

def _read_pinned_registries():
    result={}
    for version,(filename,sha) in _GEO_PINS.items():
        raw=(Path(__file__).resolve().parents[2]/'policies'/filename).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=sha:
            raise ValueError('description upstream registry pin mismatch')
        registry=json.loads(raw)
        if registry.get('registry_version')!=version:
            raise ValueError('description upstream registry version mismatch')
        # Keep immutable bytes internally; a caller cannot activate a provider in-place.
        result[version]=raw
    return result

_GEO_REGISTRIES = _read_pinned_registries()
_FINANCIAL_CAPABILITIES = tuple(CAPABILITIES)
REGISTRY_REFERENCES = tuple((version,sha) for version,(_,sha) in sorted(_GEO_PINS.items()))
FINANCIAL_CAPABILITIES_DIGEST=digest(_FINANCIAL_CAPABILITIES)


def financial_capability(observation):
    key=tuple(observation.get(k) for k in ('source','evidence_type','metric','measurement_semantics','entity_scope','unit'))
    matches=[c for c in _FINANCIAL_CAPABILITIES if c[:-1]==key]
    ref=dict(registry_version=FINANCIAL_POLICY_VERSION,registry_digest=FINANCIAL_CAPABILITIES_DIGEST,
             source=key[0],evidence_type=key[1],dimension=list(key[2:]))
    if len(matches)!=1:return 'CAPABILITY_NOT_REGISTERED',ref
    ref['trust']=matches[0][-1]
    return (None if matches[0][-1]=='VERIFIED' else 'SOURCE_REPORTED_NOT_AUTHORIZED'),ref


def geo_capability(version,provider,evidence_type,role):
    """Exact upstream mapping; V1 and V2 are never upgraded or interchanged."""
    ref=dict(registry_version=version,provider=provider,evidence_type=evidence_type,semantic_role=role)
    if version not in _GEO_REGISTRIES:return 'CAPABILITY_UNRESOLVED',ref
    ref['registry_sha256']=_GEO_PINS[version][1]
    registry=json.loads(_GEO_REGISTRIES[version])
    sources=[s for s in registry['sources'] if s['source_id']==provider]
    if len(sources)!=1:return 'CAPABILITY_NOT_REGISTERED',ref
    source=sources[0]
    if source.get('active') is not True:return 'CAPABILITY_INACTIVE',ref
    if source.get('trust_tier')!='VERIFIED':return 'NOT_AUTHORIZED',ref
    if not evidence_type:return 'CAPABILITY_UNRESOLVED',ref
    if version=='GEO_SOURCE_REGISTRY_V1':
        valid=evidence_type in source.get('evidence_types',[]) and role in source.get('role_capabilities',[])
    else:
        valid=any(c['evidence_type']==evidence_type and role in c['allowed_roles'] for c in source.get('evidence_capabilities',[]))
    return (None if valid else 'CAPABILITY_NOT_REGISTERED'),ref


def geo_evidence_capabilities(fact,row):
    """Resolve only explicitly linked, typed records already embedded in Snapshot.

    Native approved facts without embedded typed support remain unresolved. IDs,
    provider names, approval prose or a GEO role never imply an evidence type.
    """
    def ids(value):
        try: v=json.loads(value) if isinstance(value,str) else value
        except (TypeError,ValueError):return []
        return sorted(set(v)) if isinstance(v,list) and all(isinstance(x,str) and x for x in v) else []
    eids=ids(fact.get('support_evidence_ids_json'))
    sids=ids(fact.get('support_source_record_ids_json'))
    providers=ids(fact.get('support_providers_json'))
    version=fact.get('source_registry_version');role=fact.get('semantic_role')
    if version not in _GEO_REGISTRIES:return ['CAPABILITY_UNRESOLVED'],[]
    # An inactive provider is denied even before its absent evidence is considered.
    errors=[];refs=[]
    for provider in providers:
        code,ref=geo_capability(version,provider,None,role)
        if code in {'CAPABILITY_INACTIVE','CAPABILITY_NOT_REGISTERED','NOT_AUTHORIZED'}:
            errors.append(code);refs.append(ref)
    if not eids or not sids or not providers:return sorted(set(errors+['CAPABILITY_UNRESOLVED'])),refs
    selected_providers=set()
    for eid in eids:
        matches=[(i,s) for i,s in enumerate(row.get('source_records',[]))
                 if s.get('source_record_id') in sids and s.get('evidence_id')==eid]
        if len(matches)!=1:
            errors.append('CAPABILITY_UNRESOLVED');continue
        i,e=matches[0];provider=e.get('source');etype=e.get('evidence_type')
        if e.get('company_candidate_id')!=row['company_candidate_id'] or e.get('semantic_role')!=role or provider not in providers:
            errors.append('CONFLICT');continue
        selected_providers.add(provider)
        if e.get('status')!='VERIFIED':
            status=e.get('status')
            errors.append('SOURCE_REPORTED_NOT_AUTHORIZED' if status=='SOURCE_REPORTED' else
                          status if status in {'REVIEW','UNKNOWN','CONFLICT','REJECTED','DEFERRED'} else 'NOT_AUTHORIZED')
        code,ref=geo_capability(version,provider,etype,role)
        ref.update(evidence_id=eid,snapshot_pointer=f'/source_records/{i}')
        refs.append(ref)
        if code:errors.append(code)
    if selected_providers!=set(providers):errors.append('CAPABILITY_UNRESOLVED')
    return sorted(set(errors)),sorted(refs,key=digest)
