"""Explicit conversion of the legacy RFSD matches report; no quality assumptions."""
import csv
import json
from pathlib import Path
from .util import file_sha256
from .rfsd import FLAGS


def convert(source,output):
    source=Path(source);output=Path(output)
    fields=['inn','year','line_2110',*FLAGS]
    with source.open(encoding='utf-8-sig',newline='') as h:
        reader=csv.DictReader(h)
        required={'INN','RFSD_year','RFSD_line_2110','RFSD_filed','RFSD_imputed','RFSD_outlier'}
        if not required<=set(reader.fieldnames or []):raise ValueError('legacy RFSD matches columns missing')
        rows=[]
        for row in reader:
            if None in row:raise ValueError('malformed legacy CSV')
            rows.append(dict(inn=row['INN'],year=row['RFSD_year'],line_2110=row['RFSD_line_2110'],**{f:row.get('RFSD_'+f,'') for f in FLAGS}))
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('x',encoding='utf-8',newline='') as h:
        writer=csv.DictWriter(h,fieldnames=fields);writer.writeheader();writer.writerows(rows)
    return dict(contract='LEGACY_RFSD_MATCHES_IMPORT_V1',source_sha256=file_sha256(source),output_sha256=file_sha256(output),rows=len(rows),unit_conversion_performed=False,missing_flags='PRESERVED_UNKNOWN',source_format='LEGACY_RFSD_2024_MATCHES')
