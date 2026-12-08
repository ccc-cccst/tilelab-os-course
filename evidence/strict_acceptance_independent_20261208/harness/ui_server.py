#!/usr/bin/env python3
import json,time
import strict as st
o=st.original
run=o.Run('strict-real-browser');s=o.Server(run,name='browser',delay=300);executed=False
try:
    s.start();control={'url':f'http://127.0.0.1:{s.port}','evidence':str(run.evidence),'stop_file':str(run.evidence/'stop'),'node':'WSL Ubuntu','owned_temp':str(run.temp)}
    st.save(st.ART/'ui-control.json',control);print(json.dumps(control),flush=True)
    end=time.monotonic()+480
    while time.monotonic()<end and not (run.evidence/'stop').exists():time.sleep(.1)
    assert (run.evidence/'stop').exists(),'browser check timeout'
    state=s.state();ids={j['id'] for j in state['jobs']};state=s.wait(ids)
    for j in state['jobs']:
        descriptor={'id':j['id'],'width':j['width'],'height':j['height'],'operation':j['operation'],'user':j['owner'],'priority':j['priority'],'seed':20261208}
        # Uploaded fixtures use this independently persisted generator.
        if j['width']==257 and j['height']==259:s.verify(descriptor)
    st.save(run.evidence/'final-state.json',state);assert s.request('GET','/api/fs/check','admin')[1]['ok'];executed=True
finally:run.finish(executed)
