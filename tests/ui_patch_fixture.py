#!/usr/bin/env python3
"""Real browser fixture: completed 4K image and controlled slow next submission."""
from run import Run, Server, ROOT, dump, check
import hashlib
import time

run=Run('ui-boundary-patches');server=Server(run,'browser-patches',delay=0);server.port=8080
stop=run.evidence/'stop';ok=False
try:
    server.start();job=server.job(3840,2160,'gray','alice');server.wait({job['id']})
    code,result=server.request('GET',f"/api/result?job={job['id']}",'alice',raw=True)
    digest=hashlib.sha256(result).hexdigest()
    check(code==200 and digest=='1c75d4013b5f54ce51f24b395543ce867a43b272bca7feeb29263646f7038eca','4K fixture output mismatch')
    (run.evidence/'completed-4k.bmp').write_bytes(result)
    check(server.request('POST','/api/config?delay=250','admin',b'')[0]==200,'fixture delay')
    dump(ROOT/'evidence/ui-control.json',{'url':'http://127.0.0.1:8080','stop_file':str(stop),'evidence':str(run.evidence),'completed_job':job['id'],'sha256':digest})
    print('UI patch fixture ready',flush=True)
    end=time.monotonic()+1200
    while not stop.exists() and time.monotonic()<end:time.sleep(.2)
    check(stop.exists(),'browser fixture timed out')
    check(server.request('GET','/api/fs/check','admin')[1]['ok'],'browser fixture fsck')
    dump(run.evidence/'final-state.json',server.assert_pool_stable())
    run.passed('browser fixture: 4K hash, fsck, kernel pool; UI assertions in output/playwright/patch-gate.json')
    ok=True
finally:run.finish(ok)
