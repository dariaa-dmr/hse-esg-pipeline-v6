# Operations — local, safe workflow

The following commands describe the documented launcher-based V6 workspace. Run them from the repository root after checking the Python and Node requirements of the actual checked-out revision.

```powershell
py -3.11 scripts/start.py --setup
py -3.11 scripts/start.py
```

The intended local interface uses `http://127.0.0.1:5173`, with a local API on `127.0.0.1:8000`. Do not expose these interfaces to the public internet by changing the listener without a separate security design.

### Inspection and synthetic tests

```powershell
py -3.11 scripts/control.py verify
py -3.11 scripts/control.py diagnostics
py -3.11 scripts/control.py inspect
py -3.11 scripts/control.py e2e
```

The `e2e` exercise processes **synthetic** input and historical validation material. It is not a live bulk ingest. Actual commands may depend on the deployed checkpoint; consult the installed code and help output before executing them.

### Operational safeguards

1. Back up source and registry artifacts before a change.
2. Run read-only preflight, stage inventory and checksums.
3. Treat a failed or uncertain write outcome as **reconciliation required**, never as permission to retry blindly.
4. Never change real DEV/PROD data without a separate authorization.
5. Preserve source files, operation journals and original error evidence.

For Budibase validation boundaries, see [Local validation](LOCAL_VALIDATION.md).
