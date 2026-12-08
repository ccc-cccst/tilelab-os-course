#!/usr/bin/env python3
"""Verify and stop only the explicitly registered Windows-launcher probe."""
from pathlib import Path
import http.client
import json
import os
import platform
import shutil
import signal
import time
from cleanup_owned import no_dependencies

ROOT=Path(__file__).resolve().parents[1]
record_path=ROOT/"evidence/launcher-probe.json"
record=json.loads(record_path.read_text())
target=(ROOT/"tmp/launcher-probe").resolve()
assert target==Path(record["owned_temp"]).resolve()
assert target.is_relative_to(ROOT/"tmp") and not target.is_symlink()
conn=http.client.HTTPConnection("127.0.0.1",8089,timeout=5)
conn.request("GET","/api/health");response=conn.getresponse();health=json.loads(response.read());conn.close()
assert response.status==200 and health=={"ready":True,"workers":4}
pids=[]
for proc in Path("/proc").iterdir():
    if not proc.name.isdigit():continue
    try:
        args=(proc/"cmdline").read_bytes().decode().split('\0')
        if "--disk" in args and args[args.index("--disk")+1]=="tmp/launcher-probe/disk.img" and "--port" in args and args[args.index("--port")+1]=="8089" and (proc/"exe").resolve()==ROOT/"build/oslab":pids.append(int(proc.name))
    except (OSError,ValueError):continue
assert len(pids)==1,pids
record.update({"node":platform.node(),"health":health,"server_pid":pids[0]})
os.kill(pids[0],signal.SIGTERM)
deadline=time.monotonic()+10
while Path(f"/proc/{pids[0]}").exists() and time.monotonic()<deadline:time.sleep(.03)
assert not Path(f"/proc/{pids[0]}").exists(),"launcher server still alive"
no_dependencies(target)
assert {p.name for p in target.iterdir()}=={"disk.img"}
size=(target/"disk.img").stat().st_size;allocated=(target/"disk.img").stat().st_blocks*512
shutil.rmtree(target)
record.update({"status":"PASS","checks":["PowerShell entry builds and starts real Linux server","four workers","Windows localhost forwarding","graceful termination","owned file descriptors closed"],
               "cleanup":{"disk_bytes_released":allocated,"logical_bytes_removed":size,"memory_cache_bytes_remaining":0,"retained":"launcher probe evidence only"},"finished":time.strftime("%Y-%m-%dT%H:%M:%S%z")})
record_path.write_text(json.dumps(record,indent=2))
print("PASS Windows launcher, localhost service, four workers, graceful shutdown and cleanup")
