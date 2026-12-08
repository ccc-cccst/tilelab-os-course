#!/usr/bin/env python3
"""Read-only final resource/evidence audit, with a persistent audit receipt."""
from pathlib import Path
import hashlib
import json
import os
import platform
import subprocess
import time

ROOT=Path(__file__).resolve().parents[1]
records=[]
for path in sorted((ROOT/"evidence").glob("stage*/run.json")):
    run=json.loads(path.read_text());cleanup_path=path.parent/"cleanup.json"
    cleanup=json.loads(cleanup_path.read_text()) if cleanup_path.exists() else None
    resolution_path=path.parent/'resolution.json'
    resolution=json.loads(resolution_path.read_text()) if resolution_path.is_file() else None
    resolved=bool(resolution and resolution.get('verified_by') and all(
        (ROOT/e/'run.json').is_file() and json.loads((ROOT/e/'run.json').read_text())['status']=='PASS'
        for e in resolution['verified_by']))
    records.append({"evidence":str(path.parent.relative_to(ROOT)),"status":run["status"],
                    "checks":len(run.get("checks",[])),"cache_exists":Path(run["owned_temp"]).exists(),
                    "cleanup_record":cleanup is not None,"shutdown_errors":run.get("shutdown_errors",[]),
                    "resolution":resolution,"closed":run['status']=='PASS' or (run['status'] in ('FAIL','ABORTED') and resolved)})
leftovers=[];unattributed=[]
owned_paths={json.loads(p.read_text())['owned_temp'] for p in (ROOT/'evidence').glob('stage*/run.json')}
for path in Path("/tmp").iterdir():
    if path.name.startswith("oslab-stage"):
        item={"path":str(path),"uid":path.stat().st_uid,"entries":[p.name for p in path.iterdir()] if path.is_dir() else None}
        if str(path) in owned_paths:leftovers.append(item)
        else:
            item['retention_reason']='No manifest in this project proves ownership or dependent-task closure; left untouched.'
            unattributed.append(item)
processes=[]
for path in Path("/proc").iterdir():
    if not path.name.isdigit():continue
    try:
        executable=(path/"exe").resolve()
        if executable in (ROOT/"build/oslab",ROOT/"build/oslab-asan",ROOT/"build/ipc_bench",ROOT/"build/cache_bench",ROOT/"build/fs_audit",ROOT/"build/fs_audit-asan"):
            processes.append({"pid":int(path.name),"executable":str(executable)})
    except (OSError,RuntimeError):continue
named_shm=[p.name for p in Path("/dev/shm").iterdir() if p.name.startswith("oslab")]
hashes={}
for directory in ("include","src","web","tests"):
    for path in (ROOT/directory).rglob("*"):
        if path.is_file() and path.suffix in (".h",".c",".cpp",".js",".css",".html",".py"):
            hashes[str(path.relative_to(ROOT))]=hashlib.sha256(path.read_bytes()).hexdigest()
for name in ("Makefile","start.ps1","README.md"):
    hashes[name]=hashlib.sha256((ROOT/name).read_bytes()).hexdigest()
record={"node":platform.node(),"time":time.strftime("%Y-%m-%dT%H:%M:%S%z"),"kernel":platform.release(),
        "runs":records,"leftover_temp":leftovers,"unattributed_temp_retained":unattributed,"active_project_processes":processes,"named_shm":named_shm,
        "source_sha256":hashes,"report":"deferred by explicit user request"}
record["audit_scope"]="Registered-run closure, file fingerprints and owned-resource cleanup only. Unattributed directories remain untouched. ok does not certify exhaustive functional acceptance."
record["binary_sha256"]={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT/"build").iterdir() if p.is_file() and p.name in ("oslab","oslab-asan","unit","unit-asan","ipc_bench","cache_bench","fs_audit","fs_audit-asan","fs_faults.so")}
record['formal_fixture_sha256']={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT/'tests/fixtures').iterdir() if p.is_file()}
observations=ROOT/'evidence/unattributed-temp-observations.json'
if observations.is_file():record['earlier_unattributed_observations']=json.loads(observations.read_text())
record["ok"]=all(r["closed"] and not r["cache_exists"] and r["cleanup_record"] and not r["shutdown_errors"] for r in records) and not leftovers and not processes and not named_shm
(ROOT/"evidence/final-audit.json").write_text(json.dumps(record,ensure_ascii=False,indent=2))
(ROOT/'evidence'/('resource-audit-'+time.strftime('%Y%m%d-%H%M%S')+'.json')).write_text(json.dumps(record,ensure_ascii=False,indent=2))
print(json.dumps({k:v for k,v in record.items() if k not in ("runs","source_sha256")},ensure_ascii=False,indent=2))
print("Audited completed runs:",len(records))
if not record["ok"]:raise SystemExit(1)
