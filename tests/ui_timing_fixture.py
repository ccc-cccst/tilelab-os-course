#!/usr/bin/env python3
"""Owned real-server fixture for legacy and interrupted-attempt UI checks."""
import ctypes,time
from run import Run,Server,ROOT,check,dump
from timing_regressions import image_command,stamp_contract

check(ctypes.CDLL(None).prctl(36,1,0,0,0)==0,'subreaper setup')
run=Run('ui-timing');server=Server(run,'timing-browser',delay=200);server.port=8084
stop=run.evidence/'stop';ok=False
try:
    server.start();old=server.job(127,125);server.wait({old['id']})
    active=server.job(385,259,'blur');time.sleep(.24)
    before=server.state();check(any(j['id']==active['id'] and j['done']>0 and j['status']=='RUNNING' for j in before['jobs']),'running checkpoint fixture missing')
    server.stop(crash=True);image_command(run,'legacy',server,old);image_command(run,'foreign_boot',server,active)
    server.start();after=server.wait({old['id'],active['id']});stamp_contract(after)
    server.verify(old);server.verify(active);dump(run.evidence/'recovered-state.json',after)
    dump(ROOT/'evidence/ui-timing-control.json',{'url':'http://127.0.0.1:8084','stop_file':str(stop),'evidence':str(run.evidence)})
    print('UI timing fixture ready',flush=True);deadline=time.monotonic()+900
    while not stop.exists() and time.monotonic()<deadline:time.sleep(.2)
    check(stop.exists(),'browser timing fixture timed out')
    check(server.request('GET','/api/fs/check','admin')[1]['ok'],'browser timing fsck')
    dump(run.evidence/'final-state.json',server.assert_pool_stable())
    run.passed('legacy and foreign-boot UI fixture: exact outputs, clock contract and fsck');ok=True
finally:run.finish(ok)
