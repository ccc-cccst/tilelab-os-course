#!/usr/bin/env python3
"""Final evidence audit; coverage completion is separate from the four failures."""
import datetime,gzip,hashlib,json,os,subprocess,sys,time,zipfile
from pathlib import Path,PureWindowsPath
sys.dont_write_bytecode=True
ROOT=Path(__file__).resolve().parents[1];ART=ROOT/'artifacts';SNAP=ROOT/'snapshot'
def load(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2))
def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        while data:=f.read(1024*1024):h.update(data)
    return h.hexdigest()
def now():return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat()
phase_summary=[];rows=[]
for phase,count in [('controls',2),('filesystem',48),('filesystem_writeback',48),('reboots',8)]:
    data=load(ART/(phase+'-results.json'));assert len(data)==count and len({r['case'] for r in data})==count,(phase,len(data))
    phase_summary.append({'phase':phase,'passed':sum(r['pass'] for r in data),'failed':sum(not r['pass'] for r in data)});rows+=data
assert all(r['pass'] for r in rows if not r['case'].endswith('/timing'))
timing=[r for r in rows if r['case'].endswith('/timing')];assert len(timing)==4 and all(not r['pass'] for r in timing)
assert load(ART/'current-unit-results.json')['pass'];assert load(ART/'runtime-restore-results.json')['pass']
soaks=[];job_counts={};round_counts={};fault_counts={};memory={}
for ipc in ('socket','shm'):
    r=load(ART/(ipc+'-soak-results.json'));assert r['pass'] and r['elapsed_seconds']>=3600 and r['server_restarts']==0,r
    assert r['initial_resources']['server_pid']==r['same_server_pid']==r['final_resources']['server_pid']
    assert r['initial_resources']['fd_count']==r['final_resources']['fd_count'];assert r['confirmed_faults']>=50
    ev=Path(r['evidence']);assert ev.resolve().is_relative_to((SNAP/'evidence').resolve())
    manifest=load(ev/'fixtures/manifest.json');fixtures={x['key']:x for x in manifest}
    for f in manifest:
        assert digest(ev/'fixtures'/(f['key']+'.reference.bmp'))==f['sha256']
        assert digest(ev/'fixtures'/(f['key']+'.actual.bmp'))==f['sha256']
    count=0;keys=set()
    with (ev/'jobs.jsonl').open() as source:
        for line in source:
            j=json.loads(line);assert j['match'] and j['max_pixel_diff']==0 and j['sha256']==j['reference_sha256']==fixtures[j['fixture']]['sha256']
            key=(j['round'],j['job'],j['owner']);assert key not in keys;keys.add(key);count+=1
    assert count==r['jobs_verified']==4*r['rounds'];job_counts[ipc]=count
    count_states=0
    with gzip.open(ev/'batch-states.jsonl.gz','rt',encoding='utf-8') as source:
        for line in source:
            batch=json.loads(line);assert batch['round']==count_states
            assert batch['resources']['server_pid']==r['same_server_pid'] and len(batch['resources']['kernel_children'])==4
            count_states+=1
    assert count_states==r['rounds'];round_counts[ipc]=count_states
    faults=load(ev/'faults.json');assert len(faults)==r['confirmed_faults']
    assert all(f['confirmed_kernel_stop'] and f['exit_events'] for f in faults);fault_counts[ipc]=len(faults)
    resources=load(ev/'resources.json');assert len(resources)==r['rounds']
    memory[ipc]={'server_rss_min_kib':min(x['rss_kib'] for x in resources),'server_rss_max_kib':max(x['rss_kib'] for x in resources),'fd_min':min(x['fd_count'] for x in resources),'fd_max':max(x['fd_count'] for x in resources),'samples':len(resources)}
    progress=load(ART/(ipc+'-soak-progress.json'));progress.update({'status':'PASS','updated':r['finished'],'completed_jobs':r['jobs_verified'],'elapsed_seconds':r['elapsed_seconds'],'finished':True});save(ART/(ipc+'-soak-progress.json'),progress)
    phase_summary.append({'phase':'soak-'+ipc,'passed':1,'failed':0});soaks.append(r)
for _ in range(20):
    if (ART/'worker-resource-summary.json').exists():break
    time.sleep(1)
observer=load(ART/'worker-resource-summary.json')
with (ART/'worker-resource-samples.jsonl').open() as source:
    observer_rows=sum(1 for _ in source)
assert observer_rows==observer['samples']
manifest=load(ROOT/'manifest.json');snapshot_verified=0;runtime_changes=[]
live=Path('/mnt/d')/PureWindowsPath(manifest['source']).relative_to('D:\\')
for name,expected in manifest['source_sha256'].items():
    p=Path(name.replace('\\','/'));assert digest(SNAP/p)==expected,('snapshot changed',name);snapshot_verified+=1
    if p.parts[0] in ('src','include','web') and digest(live/p)!=expected:runtime_changes.append(name)
for folder in ('src','include','web'):
    expected={name.replace('\\','/') for name in manifest['source_sha256'] if name.startswith(folder+'\\')}
    actual={str(p.relative_to(live)) for p in (live/folder).rglob('*') if p.is_file()}
    runtime_changes.extend(sorted(actual.symmetric_difference(expected)))
run_cleanup=[]
for p in (SNAP/'evidence').glob('*/run.json'):
    run=load(p);assert run['status']=='PASS',(p,run['status'])
    root=Path(run['owned_temp']);assert root.parent==Path('/tmp') and root.name.startswith('oslab-stage') and not root.exists(),root
    ck=load(p.parent/'cleanup.json');assert ck['dependencies_remaining']==[];run_cleanup.append(ck)
assert len(run_cleanup)==3,len(run_cleanup)
vm_cleanup=[load(ART/'vm-cache-cleanup.json'),load(ART/'vm-restore-cache-cleanup.json')]
for ck in vm_cleanup:assert ck['active_dependencies']==[] and not Path(ck['path']).exists()
live_owned=[]
for p in Path('/proc').iterdir():
    if not p.name.isdigit():continue
    try:
        exe=os.readlink(p/'exe')
        if exe.startswith(str(SNAP/'build')+'/'):live_owned.append({'pid':int(p.name),'exe':exe})
    except (FileNotFoundError,PermissionError,OSError):continue
assert not live_owned,live_owned
inventory=load(ART/'vm-runtime-inventory.json');archive=ART/Path(load(ART/'vm-environment.json')['runtime_archive']).name;assert digest(archive)==inventory['archive_sha256']
cleanup={'time':now(),'node':os.uname().nodename,'registered_owned_directories':len(run_cleanup)+len(vm_cleanup),'all_registered_owned_directories_absent':True,'tmpfs_memory_bytes_released':sum(x.get('tmpfs_memory_bytes_released',0) for x in run_cleanup+vm_cleanup),'disk_bytes_released':sum(x.get('disk_bytes_released',0) for x in run_cleanup+vm_cleanup),'active_dependencies':[],'vm_cache_records':['artifacts/vm-cache-cleanup.json','artifacts/vm-restore-cache-cleanup.json'],'run_cache_records':[str(p.relative_to(ROOT)) for p in (SNAP/'evidence').glob('*/cleanup.json')],'anonymous_shm':'Server and all worker processes reaped by each run; memfd references and mappings released; no named /dev/shm resources were created','retained':'source snapshots, fixture oracles, all per-job records, states, logs, boot proofs, device traces, failed timing examples, controlled VM runtime archive'}
save(ART/'supplement-cleanup.json',cleanup)
power=[r for r in rows if 'point' in r['details']];wb=[r for r in power if r['details'].get('force_kernel_writeback_without_flush',False)]
audit={'time':now(),'coverage_status':'COMPLETE_WITH_RECORDED_FAILURES','verdict':'FAIL','scope':'user confirmed VM power-loss semantics; no physical host power interruption','physical_powercut':'not performed by agreed scope','frozen_source_capture':manifest['captured'],'snapshot_files_verified':snapshot_verified,'runtime_matches_current_workspace':not runtime_changes,'runtime_changed_files':runtime_changes,'phases':phase_summary+[{'phase':'current-unit','passed':1,'failed':0}],'grouped_checks':len(rows)+3,'passed':sum(r['pass'] for r in rows)+3,'failed':sum(not r['pass'] for r in rows),'failed_cases':[r['case'] for r in timing],'power_window_cases':len(power),'device_controls':2,'cross_kernel_data_recovery_cases':4,'cross_kernel_timing_failures':4,'device_pending_sectors_exercised':sum(r['details']['cut']['pending_sectors_before_cut'] for r in wb),'device_discarded_sectors':sum(r['details']['cut']['sectors_discarded'] for r in wb),'device_partially_persisted_sectors':sum(r['details']['cut']['sectors_persisted_at_cut'] for r in wb),'soak_duration_seconds':{r['ipc']:r['elapsed_seconds'] for r in soaks},'soak_jobs_verified':job_counts,'soak_rounds':round_counts,'soak_confirmed_faults':fault_counts,'soak_memory':memory,'worker_observer':observer,'runtime_archive_restore_check':load(ART/'runtime-restore-results.json'),'cache_cleanup':cleanup,'environment_controls_excluded':['artifacts/smoke-control-lo-down-results.json','artifacts/controls-control-module-setup-results.json'],'uncovered':'physical media/controller behavior, torn bytes inside atomic-sector model, host Windows/NTFS power loss, initial-format interruption, continuous retention without periodic restore, longer than the measured hour'}
save(ART/'supplement-final-audit.json',audit)
subprocess.run([sys.executable,str(ROOT/'harness/write_report.py'),'--final'],check=True)
codehash={str(p.relative_to(ROOT)):digest(p) for p in (ROOT/'harness').glob('*') if p.is_file() and p.suffix in ('.py','.c','.cpp')};save(ART/'supplement-harness-sha256.json',codehash)
with zipfile.ZipFile(ART/'supplement-reproduction.zip','w',zipfile.ZIP_DEFLATED) as z:
    for p in (ROOT/'harness').glob('*'):
        if p.is_file() and p.suffix in ('.py','.c','.cpp'):z.write(p,p.relative_to(ROOT))
    for p in [ROOT/'manifest.json',ROOT/'PLAN.md',ROOT/'SUPPLEMENT_ACCEPTANCE_2026-12-08.md',ART/'supplement-final-audit.json',ART/'supplement-cleanup.json',ART/'vm-environment.json',ART/'vm-runtime-inventory.json']:z.write(p,p.relative_to(ROOT))
print(json.dumps({k:audit[k] for k in ('coverage_status','verdict','grouped_checks','passed','failed','power_window_cases','soak_jobs_verified','soak_duration_seconds','runtime_matches_current_workspace')},ensure_ascii=False),flush=True)
