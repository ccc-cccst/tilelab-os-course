#!/usr/bin/env python3
from run import Run, ROOT, UNIT, check
import hashlib
import subprocess

run=Run("fs-boundaries");success=False
try:
    binary=UNIT
    command=[str(binary),str(run.temp/"unit")]
    run.manifest['commands'].append(command)
    run.manifest['unit_binary_sha256']=hashlib.sha256(binary.read_bytes()).hexdigest()
    result=subprocess.run(command,cwd=ROOT,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=180)
    (run.evidence/"unit.log").write_text(result.stdout)
    print(result.stdout,flush=True)
    check(result.returncode==0,"filesystem boundary suite failed; see unit.log")
    run.passed("full disk, reserve, cache rollback, atomic batches and crash-window matrix")
    success=True
finally:run.finish(success)
