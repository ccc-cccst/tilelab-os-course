#!/usr/bin/env python3
"""Audit current-version results, retaining previous versions as history."""
import datetime,hashlib,json,os,sys
from pathlib import Path
sys.dont_write_bytecode=True
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'evidence/improvements-20261209'
def read(p):return json.loads(p.read_text(encoding='utf-8'))
def sha(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        while chunk:=f.read(1048576):h.update(chunk)
    return h.hexdigest()
def check(ok,message):
    if not ok:raise AssertionError(message)
production={p.relative_to(ROOT).as_posix():sha(p) for d in ('include','src','web','third_party') for p in (ROOT/d).rglob('*') if p.is_file()}
all_runs=[];current=[]
for folder in sorted((ROOT/'evidence').glob('stage*-20261209-*')):
    if not (folder/'run.json').exists():continue
    r=read(folder/'run.json');r['directory']=folder.relative_to(ROOT).as_posix();all_runs.append(r)
    hashes=read(folder/'source-sha256.json')
    # The vendor manifest is not executable code; the vendored header is mandatory.
    if r['status']=='PASS' and all(hashes.get(k)==v for k,v in production.items() if not k.endswith('.json')):
        current.append(r)
def latest(stage,asan=False):
    entries=[r for r in current if r['stage']==stage and r['binary'].endswith('-asan')==asan]
    check(entries,'missing current-version '+stage+(' ASan' if asan else ' release'));return entries[-1]
chosen={k:latest(stage,asan) for k,stage,asan in [('functional','all',False),('functional_asan','all',True),('timing','timing-domains',False),('timing_asan','timing-domains',True),('storage','strict-storage',False),('storage_asan','strict-storage',True),('improvements','improvements',False),('improvements_asan','improvements',True),('http','boundary-patches',False),('http_asan','boundary-patches',True),('ui','ui-improvements',False)]}
chaos=[r for r in current if r['stage']=='all-chaos'];check({r['seed'] for r in chaos}>={20261207,20261208,42},'missing chaos seeds')
check(any(r['binary'].endswith('-asan') for r in chaos),'missing ASan chaos')
for i,r in enumerate(chaos):chosen['chaos_'+str(i)]=r
storage=ROOT/chosen['storage']['directory']
for filename,count in [('matrix.json',942),('recovery.json',510)]:
    rows=read(storage/filename);check(len(rows)==count and all(r['pass'] for r in rows),'bad '+filename)
life=None;performance=None
for r in reversed(current):
    p=ROOT/r['directory']
    if life is None and (p/'storage-lifecycle.json').exists():life=read(p/'storage-lifecycle.json')
    if performance is None and (p/'group-performance.json').exists():performance=read(p/'group-performance.json');performance_path=p/'group-performance.json'
check(life is not None and len(life)==78 and all(r['pass'] for r in life),'missing lifecycle windows')
check(performance is not None and len(performance)==12,'missing controlled performance')
for r in performance:
    check((r['group']==1 and r['max_batch']==1 and r['transactions']==514) or (r['group']==4 and r['max_batch']>1 and r['transactions']<300),'invalid group control')
browser=ROOT/'output/playwright/improvements-20261209'
for name in ('delete-gate.json','health-gate.json'):check(read(browser/name)['ok'],'browser failure')
critical={ROOT/'tests/improvement_receipt.py',performance_path,browser/'delete-gate.json',browser/'health-gate.json'}
verified=0
for r in chosen.values():
    p=ROOT/r['directory'];critical.update(p/f for f in ('run.json','source-sha256.json','cleanup.json'))
    for v in p.glob('*.verification.json'):
        data=read(v);stem=v.name.removesuffix('.verification.json');actual=p/(stem+'.bmp');ref=p/(stem+'.reference.bmp')
        check(actual.read_bytes()==ref.read_bytes() and sha(actual)==data['sha256']==data['reference_sha256'],'independent output mismatch');verified+=1
        critical.update((v,actual,ref))
    for actual in p.glob('*.actual.bmp'):
        ref=actual.with_name(actual.name.replace('.actual.bmp','.reference.bmp'))
        check(ref.is_file() and actual.read_bytes()==ref.read_bytes(),'native codec output mismatch')
        critical.update((actual,ref))
    for name in ('matrix.json','recovery.json','poison.json','journal-validation.json','storage-lifecycle.json'):
        if (p/name).exists():critical.add(p/name)
cleanups=[]
for r in all_runs:
    check(r['status']!='RUNNING','active run remains')
    p=ROOT/r['directory'];c=read(p/'cleanup.json');check(not Path(r['owned_temp']).exists(),'cache remains: '+r['owned_temp'])
    check(c.get('dependencies_remaining')==[],'missing cleanup proof: '+r['directory']);cleanups.append(c)
roots={r['owned_temp'] for r in all_runs}
for p in Path('/proc').iterdir():
    if not p.name.isdigit() or int(p.name)==os.getpid():continue
    try:
        cmd=(p/'cmdline').read_bytes().decode(errors='replace');maps=(p/'maps').read_text(errors='replace')
        check(not any(r+'/' in cmd or r+'/' in maps for r in roots),'active cache mapping/command')
        for item in [p/'cwd',p/'exe',*(p/'fd').iterdir()]:
            try:target=os.readlink(item)
            except OSError:continue
            check(not any(target==r or target.startswith(r+'/') for r in roots),'active cache handle')
    except (FileNotFoundError,PermissionError,ProcessLookupError):continue
cleanup={'time':datetime.datetime.now().astimezone().isoformat(),'node':os.uname().nodename,'registered_roots':sorted(roots),'all_absent':True,'active_dependencies':[],'tmpfs_bytes_released':sum(c.get('tmpfs_memory_bytes_released',0) or 0 for c in cleanups),'disk_bytes_released':sum(c.get('disk_bytes_released',0) or 0 for c in cleanups),'retained':'round results, original FAIL and resolutions, inputs/oracles, screenshots and code fingerprints; disappeared failure caches have no inferred release size; formal assets retained'}
(OUT/'cleanup.json').write_text(json.dumps(cleanup,indent=2));critical.add(OUT/'cleanup.json')
receipt={'ok':True,'status':'PASS','time':datetime.datetime.now().astimezone().isoformat(),'production_sha256':production,'production_file_count':len(production),'runs':chosen,'verified_outputs':verified,'format_group_delete_windows':len(life),'commit_cuts':942,'recovery_cuts':510,'performance_source':performance_path.relative_to(ROOT).as_posix(),'performance':performance,'critical_evidence_sha256':{p.relative_to(ROOT).as_posix():sha(p) for p in sorted(critical)},'limits':['current new tests use process cuts and preserve host page cache','96 VM power-loss windows and hour-long soaks belong to the previous frozen source version; not relabeled as current','no arbitrary-byte-tear or real hardware power-loss guarantee','single storage owner/mutex and localhost retained; shm still has user-space copies']}
(OUT/'receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2));print(json.dumps({'ok':True,'runs':len(chosen),'verified_outputs':verified,'roots':len(roots),'receipt':str(OUT/'receipt.json')}))
