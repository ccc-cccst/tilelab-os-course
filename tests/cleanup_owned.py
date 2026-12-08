#!/usr/bin/env python3
"""Release only a completed/diagnosed run's explicitly registered cache directory."""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import time

ROOT=Path(__file__).resolve().parents[1]

def no_dependencies(root):
    prefix=str(root)+"/"
    for process in Path("/proc").iterdir():
        if not process.name.isdigit():continue
        try:
            for fd in (process/"fd").iterdir():
                try:target=os.readlink(fd)
                except OSError:continue
                if target.startswith(prefix):raise RuntimeError(f"cache still open by PID {process.name}: {target}")
        except (PermissionError,FileNotFoundError):continue

def main():
    parser=argparse.ArgumentParser();parser.add_argument("manifest",nargs="?");parser.add_argument("--initial-unit",action="store_true")
    args=parser.parse_args()
    if args.initial_unit:
        root=(ROOT/"tmp/unit-stage1").resolve()
        if "ALL UNIT CHECKS PASSED" not in (ROOT/"evidence/unit-stage1.log").read_text():raise RuntimeError("persistent unit result missing")
        permitted={"unit.img","unit.bak","full.img","bad.bak"}
        if any(p.name not in permitted or not p.is_file() or p.is_symlink() for p in root.iterdir()):raise RuntimeError("unexpected initial fixture contents")
        audit=ROOT/"evidence/cleanup-initial-unit.json"
    else:
        manifest=Path(args.manifest).resolve()
        if not manifest.is_relative_to(ROOT/"evidence"):raise RuntimeError("manifest outside evidence")
        record=json.loads(manifest.read_text());root=Path(record["owned_temp"])
        if record['status']=='RUNNING':raise RuntimeError('run is still registered as running')
        if record['status']!='PASS':
            resolution_path=manifest.parent/'resolution.json'
            if not resolution_path.is_file():raise RuntimeError('failed run has no verified resolution')
            resolution=json.loads(resolution_path.read_text())
            for evidence in resolution['verified_by']:
                verification=ROOT/evidence/'run.json'
                if not verification.is_relative_to(ROOT/'evidence') or json.loads(verification.read_text())['status']!='PASS':
                    raise RuntimeError('resolution does not link a passing replacement run')
            if not resolution['verified_by']:raise RuntimeError('replacement evidence missing')
        if root.parent!=Path("/tmp") or not root.name.startswith("oslab-stage"):raise RuntimeError("unregistered temporary root")
        audit=manifest.parent/"cleanup.json"
    if root.is_symlink() or root.resolve()!=root:raise RuntimeError("cache path is symlinked")
    no_dependencies(root)
    if not root.exists():
        previous=json.loads(audit.read_text()) if audit.is_file() else None
        if previous and previous.get('dependencies_remaining')==[] and previous.get('path')==str(root):
            print('ALREADY CLOSED',root);return
        audit.write_text(json.dumps({'node':platform.node(),'time':time.strftime('%Y-%m-%dT%H:%M:%S%z'),
            'path':str(root),'status':'verified absent','dependencies_remaining':[],
            'disk_bytes_released':None,'tmpfs_memory_bytes_released':None,
            'reason':'registered directory was already absent at closure; release quantity was not observed',
            'previous_record':previous,'retained':'original failure and replacement verification evidence'},indent=2))
        print('VERIFIED ABSENT',root);return
    files=[p for p in root.rglob("*") if p.is_file() and not p.is_symlink()]
    allocated=sum(p.stat().st_blocks*512 for p in files);logical=sum(p.stat().st_size for p in files)
    mount=subprocess.check_output(["stat","-f","-c","%T",str(root)],text=True).strip()
    shutil.rmtree(root)
    audit.write_text(json.dumps({"node":platform.node(),"time":time.strftime("%Y-%m-%dT%H:%M:%S%z"),"path":str(root),"logical_bytes_removed":logical,
         "disk_bytes_released":0 if mount=="tmpfs" else allocated,"tmpfs_memory_bytes_released":allocated if mount=="tmpfs" else 0,
         "dependencies_remaining":[],"retained":"persistent evidence, source and configurations"},indent=2))
    print("CLEANUP",root,logical,"logical bytes")

if __name__=="__main__":main()
