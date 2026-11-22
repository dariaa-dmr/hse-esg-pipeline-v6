"""Discover current RFSD partitions, pin revision and published SHA256s."""
import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen
from .rfsd import validate_metadata

ROOT = 'https://huggingface.co'
REPO = 'irlspbru/RFSD'

def fetch(url, network_log=None):
    if network_log is not None:
        network_log.append({"operation": "discovery", "url": url, "status": "ATTEMPTED"})
    with urlopen(url, timeout=60) as response:
        payload = json.load(response)
        if response.headers.get('Link'):
            raise ValueError('paginated discovery requires continuation support; refusing partial catalog')
        return payload

def discover(template, network_log=None):
    request = fetch if network_log is None else lambda url: fetch(url, network_log)
    info = request(ROOT+'/api/datasets/'+REPO)
    revision = info['sha']
    if template.get('expected_dataset_revision') and revision!=template['expected_dataset_revision']:
        raise ValueError('dataset revision changed: refresh metadata and unit evidence before acquisition')
    if not re.fullmatch('[a-f0-9]{40}', revision):
        raise ValueError('unexpected revision')
    tree = request(ROOT+'/api/datasets/'+REPO+'/tree/'+revision+'/RFSD?recursive=true&limit=1000')
    entries = []
    for item in tree:
        match = re.fullmatch(r'RFSD/year=(\d{4})/[^/]+\.parquet', item['path'])
        if item['type'] != 'file' or not match:
            continue
        meta = dict(template, dataset_revision=revision, partition_year=int(match[1]),
            source_url=ROOT+'/datasets/'+REPO+'/tree/'+revision,
            retrieved_at=datetime.now(timezone.utc).isoformat())
        validate_metadata(meta)
        entries.append(dict(format='parquet', sha256=item['lfs']['oid'], size_bytes=item['size'],
            download_url=ROOT+'/datasets/'+REPO+'/resolve/'+revision+'/'+item['path'], metadata=meta))
    if not entries:
        raise ValueError('no partitions discovered')
    return dict(contract='RFSD_CATALOG_V1', discovery_provider=REPO,
        revision=revision, partitions=sorted(entries,key=lambda e:e['download_url']))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--metadata-template', required=True, help='dataset_version, input_unit, unit_evidence')
    p.add_argument('--output',required=True)
    a=p.parse_args()
    result=discover(json.loads(Path(a.metadata_template).read_text(encoding='utf-8')))
    with Path(a.output).open('x',encoding='utf-8') as f:
        json.dump(result,f,ensure_ascii=False,indent=2)

if __name__ == '__main__':
    main()
