from __future__ import annotations

import argparse
import getpass
import json
import sys

from .errors import PipelineError
from .vault import SecretVault


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_init = sub.add_parser("init")
    p_init.add_argument("--path", required=True)
    p_set = sub.add_parser("set")
    p_set.add_argument("--path", required=True)
    p_set.add_argument("--name", required=True)
    p_names = sub.add_parser("names")
    p_names.add_argument("--path", required=True)
    args = parser.parse_args()
    try:
        if args.cmd == "init":
            SecretVault.init(args.path)
            print(json.dumps({"status":"PASS","action":"vault-init"}, ensure_ascii=False))
            return 0
        if args.cmd == "set":
            value = getpass.getpass("Secret value: ")
            SecretVault(args.path).set(args.name, value)
            print(json.dumps({"status":"PASS","action":"vault-set","name":args.name}, ensure_ascii=False))
            return 0
        if args.cmd == "names":
            print(json.dumps({"status":"PASS","names":SecretVault(args.path).names()}, ensure_ascii=False))
            return 0
    except PipelineError as exc:
        print(json.dumps({"status":"STOP","error_type":exc.code,"message":exc.message,"details":exc.details}, ensure_ascii=False), file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
