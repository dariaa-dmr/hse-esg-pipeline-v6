#!/usr/bin/env python3
"""External, opt-in CLI for offline ChatGPT/GPT handoff; no API calls."""
import argparse
import json
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'v6/src'))
from esg_pipeline.gpt_gateway import export_requests,preflight_import,import_responses,GatewayError


def main():
    parser=argparse.ArgumentParser(description='V6 GPT manual gateway (offline / shadow / no publication)')
    p=parser.add_subparsers(dest='command',required=True)
    for name in ('export','preflight-import','import'):
        a=p.add_parser(name)
        a.add_argument('--run-id',required=True)
        if name=='export':a.add_argument('--out',type=Path,required=True)
        else:
            a.add_argument('--handoff',type=Path,required=True)
            a.add_argument('--responses',type=Path,required=True)
    args=parser.parse_args()
    try:
        if args.command=='export':result=export_requests(ROOT,args.run_id,args.out)
        elif args.command=='preflight-import':result=preflight_import(ROOT,args.run_id,args.handoff,args.responses)[0]
        else:result=import_responses(ROOT,args.run_id,args.handoff,args.responses)
    except (GatewayError, FileNotFoundError, json.JSONDecodeError) as e:
        print('BLOCKED: '+str(e),file=sys.stderr)
        return 1
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0

if __name__=='__main__':
    raise SystemExit(main())
