"""Shared executable JSON-schema gates for new integration contracts."""
import json
from pathlib import Path
from functools import lru_cache
from jsonschema import Draft202012Validator

@lru_cache(maxsize=None)
def schema(name):
    if name not in {'financial_projection_v1','company_snapshot_candidate_v1','company_snapshot_candidate_v2'}:
        raise ValueError('unknown contract')
    value=json.loads((Path(__file__).resolve().parents[2]/'schemas'/(name+'.schema.json')).read_text(encoding='utf-8'))
    Draft202012Validator.check_schema(value)
    return Draft202012Validator(value)

def validate(name, value):
    schema(name).validate(value)
