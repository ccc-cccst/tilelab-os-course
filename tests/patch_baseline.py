#!/usr/bin/env python3
"""Historical only: use pre-fix sources/binaries to reproduce failures and the baseline.

The retained fixture is an input to current unit tests; do not regenerate it with
the reserve-aware allocator. Pre-fix sources are in evidence/source-before-boundary-fixes.zip.
"""
from run import Run, Server, ROOT, BIN, SEED, pixels, ppm, dump, check
from pathlib import Path
import hashlib
import json
import shutil
import subprocess
import struct
import time

if not (ROOT/'build/generate_full_v2').is_file():
    raise SystemExit('Historical baseline requires the old fixture builder and pre-fix binary; see this script docstring.')
run=Run("patch-baseline");ok=False
try:
    fixture=run.temp/"full-v2.img"; ghost=run.temp/"rollback.img"
    command=[str(ROOT/"build/generate_full_v2"),str(fixture),str(ghost)]
    run.manifest["commands"].append(command)
    result=subprocess.run(command,cwd=ROOT,text=True,capture_output=True,timeout=30)
    (run.evidence/"reproduction.log").write_text(result.stdout+result.stderr)
    check(result.returncode==0,result.stdout+result.stderr)
    target=ROOT/"tests/fixtures/full-v2.img"
    if target.exists():
        original=target.read_bytes()
        check(len(original)==2*1024*1024 and struct.unpack_from('<I',original,0)[0]==0x4f534653 and struct.unpack_from('<I',original,16)[0]==0,
              "existing fixture is not the expected full v2 image; do not replace it")
    else:
        shutil.copyfile(fixture,target)
    blocks=json.loads((run.temp/"rollback.img.xray.json").read_text())
    ghosts=[i for i,b in enumerate(blocks["blocks"]) if b[0]==0 and b[2]]
    check(ghosts,"cache ghost reproduction did not trigger")
    dump(run.evidence/"reproduced-bugs.json",{"full_disk_delete_enospc":True,"rollback_free_cached_blocks":ghosts,
         "fixture_sha256":hashlib.sha256(target.read_bytes()).hexdigest(),"baseline_binary_sha256":hashlib.sha256(BIN.read_bytes()).hexdigest()})
    width,height=3840,2160
    body=ppm(width,height,pixels(width,height,SEED))
    server=Server(run,"baseline-4k",delay=0).start()
    def io():
        return {k:int(v) for k,v in (line.split(':') for line in (Path('/proc')/str(server.proc.pid)/'io').read_text().splitlines())}
    # Input generation is deliberately outside the measured interval.
    before=io();start=time.monotonic()
    code,result=server.request("POST","/api/jobs?op=gray&priority=normal","alice",body)
    check(code==201,str(result));jobid=result["job"]
    state=server.wait({jobid});elapsed=(time.monotonic()-start)*1000;after=io()
    job=next(j for j in state['jobs'] if j['id']==jobid)
    dump(run.evidence/"performance.json",{"width":width,"height":height,"operation":"gray","workers":4,"demo_delay_ms":0,
         "cache_blocks":16,"input_generated_before_timer":True,"submit_to_completion_ms":elapsed,
         "server_job_ms":job['completed']-job['submitted'],"io_delta":{k:after[k]-before[k] for k in before}})
    server.verify({"id":jobid,"width":width,"height":height,"operation":"gray","user":"alice","priority":"normal","seed":SEED})
    server.stop();run.passed("pre-patch full-disk delete and cache ghosts reproduced; comparable 4K baseline persisted")
    ok=True
finally:run.finish(ok)
