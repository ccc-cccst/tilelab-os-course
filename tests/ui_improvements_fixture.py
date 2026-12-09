#!/usr/bin/env python3
import ctypes,time
from run import Run,Server,ROOT,check,dump
check(ctypes.CDLL(None).prctl(36,1,0,0,0)==0,'subreaper')
run=Run('ui-improvements');arm=run.temp/'sync-arm';stop=run.evidence/'stop';ok=False
s=Server(run,'ui-improvements',environment={'LD_PRELOAD':str(ROOT/'build/service_fault.so'),'OSLAB_TEST_SYNC_FAULT_FILE':str(arm)});s.port=8084
try:
    s.start();j=s.job(127,125);s.wait({j['id']});s.verify(j)
    dump(ROOT/'evidence/ui-improvements-control.json',{'evidence':str(run.evidence),'stop':str(stop),'arm':str(arm),'url':'http://127.0.0.1:8084'})
    print('UI improvements ready',flush=True);deadline=time.monotonic()+1200
    while not stop.exists() and time.monotonic()<deadline:time.sleep(.2)
    check(stop.exists(),'browser test timed out');dump(run.evidence/'final-state.json',s.state());ok=True
    run.passed('real UI fixture, independent reference; browser checks separately retained')
finally:run.finish(ok)
