#!/usr/bin/env python3
"""Read-only worker RSS/FD/memfd sampling alongside the long runs."""
import datetime,json,os,sys,time
from pathlib import Path
sys.dont_write_bytecode=True
ROOT=Path(__file__).resolve().parents[1];ART=ROOT/'artifacts'
def sample(pid):
    p=Path('/proc')/str(pid)
    try:
        status={line.split(':',1)[0]:line.split(':',1)[1].strip() for line in (p/'status').read_text().splitlines() if ':' in line}
        handles=[]
        for fd in (p/'fd').iterdir():
            try:handles.append(os.readlink(fd))
            except OSError:pass
        return {'pid':pid,'state':status['State'],'parent':int(status['PPid']),'rss_kib':int(status.get('VmRSS','0 kB').split()[0]),'fd_count':len(handles),'memfd_count':sum('memfd:oslab-worker' in h for h in handles),'maps':len((p/'maps').read_text().splitlines())}
    except (FileNotFoundError,ProcessLookupError,PermissionError):return None
start=time.monotonic();samples=0;peaks={};first={};last={}
with (ART/'worker-resource-samples.jsonl').open('w') as output:
    while True:
        entries=[]
        for ipc in ('socket','shm'):
            progress=ART/(ipc+'-soak-progress.json')
            if not progress.exists():continue
            try:data=json.loads(progress.read_text())
            except (ValueError,OSError):continue
            p=Path('/proc')/str(data['server_pid'])
            try:children=[int(x) for x in (p/'task'/str(data['server_pid'])/'children').read_text().split()]
            except FileNotFoundError:children=[]
            procs=[x for pid in [data['server_pid'],*children] if (x:=sample(pid)) is not None]
            entries.append({'ipc':ipc,'processes':procs})
            if procs:
                first.setdefault(ipc,procs);last[ipc]=procs
                for proc in procs:
                    key=ipc+('-server' if proc['pid']==data['server_pid'] else '-worker');peaks[key]=max(peaks.get(key,0),proc['rss_kib'])
        output.write(json.dumps({'elapsed_seconds':time.monotonic()-start,'wall_time':datetime.datetime.now().astimezone().isoformat(),'entries':entries})+'\n');output.flush();samples+=1
        if all((ART/(ipc+'-soak-results.json')).exists() for ipc in ('socket','shm')):break
        time.sleep(10)
result={'duration_seconds':time.monotonic()-start,'samples':samples,'rss_peak_kib':peaks,'first':first,'last':last,'purpose':'worker/server resource sampling; observer begins after the main soak started, while soak itself samples Server RSS/FD for the full hour'}
(ART/'worker-resource-summary.json').write_text(json.dumps(result,indent=2));print(json.dumps(result),flush=True)
