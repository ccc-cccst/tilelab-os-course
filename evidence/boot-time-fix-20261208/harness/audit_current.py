#!/usr/bin/env python3
"""Audit this repair's saved evidence, without relabeling historical failures."""
import argparse,datetime,gzip,hashlib,json,os,sys
from pathlib import Path
sys.dont_write_bytecode=True
CAMPAIGN=Path(__file__).resolve().parents[1];ROOT=CAMPAIGN.parents[1];ART=CAMPAIGN/'artifacts'
def read(p):return json.loads(p.read_text(encoding='utf-8'))
def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        while part:=f.read(1024*1024):h.update(part)
    return h.hexdigest()
def require(ok,message):
    if not ok:raise AssertionError(message)
def relative(p):return p.relative_to(ROOT).as_posix()
RUNS={
 'functional_asan':'stageall-20261208-133804-3642',
 'timing_release':'stagetiming-domains-20261208-132823-372',
 'timing_asan':'stagetiming-domains-20261208-134133-5551',
 'http_asan':'stageboundary-patches-20261208-134143-5738',
 'storage':'stagestrict-storage-20261208-134151-5522',
 'storage_asan':'stagestrict-storage-20261208-134433-11237',
 'chaos_asan':'stageall-chaos-20261208-134416-10950',
 'chaos_release_20261207':'stageall-chaos-20261208-145302-494',
 'chaos_release_42':'stageall-chaos-20261208-145318-545',
 'benchmarks':'stage2-benchmarks-locality-aging-20261208-134406-10596',
 'ui_timing':'stageui-timing-20261208-141541-18623',
 'ui_4k':'stageui-boundary-patches-20261208-141838-19949',
 'performance':'stageboundary-patches-20261208-142008-20613',
 'unit_release':'stagefs-boundaries-20261208-142018-20717',
 'ipc_metrics':'stage3-ipc-metrics-20261208-142617-23326'}

def timing(state):
    require(state['timestamp_clock']=='unix_ms','state clock missing')
    jobs=attempts=0
    for j in state['jobs']:
        jobs+=1;closed=bool(j['completed_boot_id'])
        same=closed and j['submitted_boot_id']==j['completed_boot_id'] and bool(j['submitted_boot_id'])
        expected=j['completed_monotonic']-j['submitted_monotonic'] if same else None
        require(j['duration_ms']==expected and (expected is None or expected>=0),'job clock mismatch')
        for t in j['tiles']:
            for a in t['attempts']:
                attempts+=1;same=bool(a['end_boot_id']) and a['start_boot_id']==a['end_boot_id']
                expected=a['end_monotonic']-a['start_monotonic'] if same else None
                require(a['duration_ms']==expected and (expected is None or expected>=0),'attempt clock mismatch')
    return jobs,attempts

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--partial',action='store_true');args=parser.parse_args()
    production={relative(p):digest(p) for d in ('src','include','web') for p in (ROOT/d).rglob('*') if p.is_file()}
    frozen={k.replace('\\','/'):v for k,v in read(CAMPAIGN/'manifest.json')['source_sha256'].items()}
    require(all(frozen.get(k)==v and digest(CAMPAIGN/'snapshot'/k)==v for k,v in production.items()),'production drift from frozen VM/soak version')
    previous=read(ROOT/'evidence/strict-requirements-acceptance-20261208.json')
    requirement_sources=[]
    for name in ('操作系统实训课程指引.pdf','项目分阶段设计思路与开发方案.md'):
        p=ROOT.parent/name;sha=digest(p)
        require(any(s['path'].replace('\\','/').endswith('/'+name) and s['sha256']==sha for s in previous['sources']),'requirement source changed')
        requirement_sources.append({'path':'../'+name,'sha256':sha})
    records={};outputs=[];critical={CAMPAIGN/'manifest.json',ROOT/'Makefile',ROOT/'start.ps1'}
    critical.update(p for p in (CAMPAIGN/'harness').iterdir() if p.suffix in ('.py','.c','.cpp'))
    critical.update(p for p in (ROOT/'tests').iterdir() if p.is_file() and p.suffix in ('.py','.c','.cpp','.js'))
    critical.update(CAMPAIGN/'snapshot'/k for k in production)
    critical.update(ROOT/'build'/n for n in ('oslab','oslab-asan','unit','unit-asan','timing_image','time_clock.so','fs_audit','fs_audit-asan','fs_faults.so','ipc_bench','cache_bench'))
    for name,directory in RUNS.items():
        folder=ROOT/'evidence'/directory;manifest=read(folder/'run.json');hashes=read(folder/'source-sha256.json')
        hashes={k.replace('\\','/'):v for k,v in hashes.items()}
        require(manifest['status']=='PASS' and not manifest.get('shutdown_errors'),name+' did not pass')
        require(all(hashes.get(k)==v for k,v in production.items()),name+' used different production source')
        cleanup=read(folder/'cleanup.json');require(not Path(cleanup['path']).exists() and cleanup.get('dependencies_remaining')==[],name+' cache not closed')
        records[name]={'directory':relative(folder),'binary_sha256':manifest['binary_sha256'],'checks':manifest['checks']}
        critical.update(folder/p for p in ('run.json','source-sha256.json','cleanup.json'))
        for verification in folder.glob('*.verification.json'):
            v=read(verification);stem=verification.name.removesuffix('.verification.json')
            actual=folder/(stem+'.bmp');reference=folder/(stem+'.reference.bmp')
            require(actual.read_bytes()==reference.read_bytes() and digest(actual)==v['sha256']==v['reference_sha256'],'saved independent output mismatch')
            outputs.append(relative(verification));critical.update((actual,reference,verification))
    phases={}
    for phase,count in [('controls',2),('filesystem',48),('filesystem_writeback',48),('reboots',8),('same_kernel',4)]:
        p=ART/(phase+'-results.json');rows=read(p)
        require(len(rows)==count and all(r['pass'] for r in rows),phase+' incomplete/failing')
        phases[phase]={'passed':count,'failed':0};critical.add(p)
    for name in ('runtime-restore-results.json','vm-cache-cleanup.json','vm-restore-cache-cleanup.json','vm-runtime-inventory.json','vm-environment.json'):
        critical.add(ART/name)
    require(read(ART/'runtime-restore-results.json')['pass'],'runtime archive did not boot')
    runtime=ART/'vm-runtime.tar.gz'
    require(digest(runtime)==read(ART/'vm-runtime-inventory.json')['archive_sha256'],'VM runtime archive changed')
    critical.add(runtime)
    for name in ('vm-cache-cleanup.json','vm-restore-cache-cleanup.json'):
        require(not Path(read(ART/name)['path']).exists(),'VM cache retained')
    storage=ROOT/'evidence'/RUNS['storage'];matrix=read(storage/'matrix.json');replay=read(storage/'recovery.json')
    require(len(matrix)==942 and all(x['pass'] for x in matrix),'commit matrix incomplete')
    require(len(replay)==510 and all(x['pass'] for x in replay),'replay matrix incomplete')
    for r in read(storage/'summary.json'):
        require(len(set(r['journal_ids']))==len(r['journal_ids']) and sorted(i for i in r['journal_ids'] if i<67)==r['actual_changed_metadata'],'dirty-page oracle mismatch')
    for name in ('storage','storage_asan'):
        p=ROOT/'evidence'/RUNS[name]/'poison.json';poison=read(p);critical.add(p)
        require(len(poison)==27 and all(all(x['response']['guards'].values()) for x in poison),'EIO guard failure')
    invalid=read(storage/'journal-validation.json')
    require(len(invalid)==8 and all(x['exit']==2 and x['unchanged'] and not x['writes'] for x in invalid),'invalid journal writes')
    critical.update(storage/p for p in ('matrix.json','recovery.json','summary.json','journal-validation.json'))
    for name in ('unit_release','functional_asan'):
        p=ROOT/'evidence'/RUNS[name]/'unit.log';log=p.read_text()
        require('all 67 metadata pages, all 2048 inode slots' in log and 'ALL UNIT CHECKS PASSED' in log,'metadata sweep missing');critical.add(p)
    browser=ROOT/'output/playwright/boot-time-fix-20261208'
    for name in ('timing-gate.json','patch-gate.json'):
        p=browser/name;gate=read(p);require(gate['ok'] and not gate['errors'],'browser failure');critical.add(p)
    critical.update(browser.glob('*.png'))
    for name in ('main-load-sections.bin','snapshot-load-sections.bin'):
        critical.add(ART/name)
    require(digest(ART/'main-load-sections.bin')==digest(ART/'snapshot-load-sections.bin'),'main/frozen executable code differs')
    for folder in (ROOT/'evidence'/RUNS['benchmarks'],ROOT/'evidence'/RUNS['ipc_metrics']):
        critical.update(folder.glob('*.csv'));critical.update(folder.glob('*workload.json'))
    critical.add(ROOT/'evidence'/RUNS['performance']/'performance.json')
    critical.update((CAMPAIGN/'figures').glob('*'))
    soaks={}
    if not args.partial:
        for ipc in ('socket','shm'):
            p=ART/(ipc+'-soak-results.json');result=read(p);critical.add(p)
            require(result['pass'] and result['elapsed_seconds']>=3600 and result['server_restarts']==0,ipc+' soak incomplete')
            folder=Path(result['evidence']);manifest=read(folder/'run.json')
            require(manifest['status']=='PASS' and manifest['acceptance_verdict']=='PASS','soak Run verdict mismatch')
            hashes=read(folder/'source-sha256.json');require(all(hashes.get(k)==v for k,v in production.items()),'soak production mismatch')
            jobs=0
            for line in (folder/'jobs.jsonl').open():
                row=json.loads(line);require(row['match'] and row['max_pixel_diff']==0 and row['sha256']==row['reference_sha256'],'soak job oracle mismatch');jobs+=1
            require(jobs==result['jobs_verified']==4*result['rounds'],'soak count mismatch')
            samples=attempts=job_observations=0
            with gzip.open(folder/'batch-states.jsonl.gz','rt') as stream:
                for line in stream:
                    row=json.loads(line);j,a=timing(row['state']);job_observations+=j;attempts+=a;samples+=1
                    require(row['resources']['server_pid']==result['same_server_pid'],'soak server PID changed')
            require(samples==result['rounds'],'missing saved soak states')
            for f in (folder/'fixtures').glob('*.actual.bmp'):
                require(f.read_bytes()==f.with_name(f.name.replace('.actual.bmp','.reference.bmp')).read_bytes(),'retained fixture mismatch')
            critical.update(p for p in (folder/'fixtures').iterdir() if p.is_file())
            cleanup=read(folder/'cleanup.json');require(not Path(cleanup['path']).exists() and cleanup['dependencies_remaining']==[],'soak cache not closed')
            soaks[ipc]={**result,'state_samples_rechecked':samples,'job_timing_observations':job_observations,'attempt_timing_observations':attempts}
            critical.update(folder/p for p in ('run.json','source-sha256.json','cleanup.json','jobs.jsonl','batch-states.jsonl.gz','resources.json','faults.json','fixtures/manifest.json','final-state.json'))
        require((ART/'worker-resource-summary.json').is_file(),'worker observer not finished')
        critical.update((ART/'worker-resource-summary.json',ART/'worker-resource-samples.jsonl'))
        cleanups=[read(ROOT/entry['directory']/'cleanup.json') for entry in records.values()]
        precursor=ROOT/'evidence/stageall-20261208-132616-373'
        cleanups.append(read(precursor/'cleanup.json'))
        critical.update((precursor/'run.json',precursor/'cleanup.json',ART/'setup-cache-expiry.json'))
        cleanups.extend(read(Path(s['evidence'])/'cleanup.json') for s in soaks.values())
        cleanups.extend(read(ART/name) for name in ('vm-cache-cleanup.json','vm-restore-cache-cleanup.json'))
        failed=ROOT/'evidence/stagetiming-domains-20261208-133825-3924'
        cleanups.append(read(failed/'cleanup.json'));critical.update((failed/'cleanup.json',failed/'resolution.json',ART/'resolved-timing-preload-cache.tar.gz'))
        roots={c['path'] for c in cleanups}
        expired=read(ART/'setup-cache-expiry.json')['previous_cache']
        require(Path(expired).parent==Path('/tmp') and Path(expired).name.startswith('oslab-supplement-vm-'),'unregistered setup cache')
        roots.add(expired)
        for root in roots:require(not Path(root).exists(),'registered cache still present: '+root)
        for p in Path('/proc').iterdir():
            if not p.name.isdigit() or int(p.name)==os.getpid():continue
            try:
                command=(p/'cmdline').read_bytes().decode(errors='replace');maps=(p/'maps').read_text(errors='replace')
                for root in roots:require(root+'/' not in command and root+'/' not in maps,'active cache dependency')
                for item in [p/'cwd',p/'exe',*(p/'fd').iterdir()]:
                    try:target=os.readlink(item)
                    except OSError:continue
                    require(not any(target==r or target.startswith(r+'/') for r in roots),'active cache handle')
            except (FileNotFoundError,ProcessLookupError,PermissionError):continue
        cleanup={'time':datetime.datetime.now().astimezone().isoformat(),'node':os.uname().nodename,'registered_roots':sorted(roots),'all_absent':True,'active_dependencies':[],
            'tmpfs_memory_bytes_released':sum(c.get('tmpfs_memory_bytes_released',0) or 0 for c in cleanups),'disk_bytes_released':sum(c.get('disk_bytes_released',0) or 0 for c in cleanups),
            'items':cleanups,'retained':'frozen sources, tested runtime archive, inputs/oracles/selected actual outputs, per-job results, complete compressed state history, fault/device traces, failed test-injector archive, tool versions, configs and logs are formal evidence',
            'unobserved_release':{'path':expired,'status':'verified absent; no active dependency','reason':'initial restored WSL /tmp cache expired on idle restart before tests; no released bytes inferred'}}
        (ART/'campaign-cleanup.json').write_text(json.dumps(cleanup,ensure_ascii=False,indent=2));critical.add(ART/'campaign-cleanup.json')
    result={'ok':not args.partial,'status':'PARTIAL' if args.partial else 'PASS','time':datetime.datetime.now().astimezone().isoformat(),
        'requirement_sources':requirement_sources,'requirement_review':'preserved four-page visual review, unchanged guide/plan SHA-256; runtime checks rerun on the repair production version',
        'requirement_evidence':{'2.1':['functional_asan','http_asan'],'2.2':['functional_asan','unit_release','ipc_metrics'],'2.3':['storage','storage_asan','unit_release','http_asan'],'2.4':['chaos_asan','functional_asan','soaks'],'2.5':['ui_timing','ui_4k'],'2.6':['benchmarks','functional_asan'],'course_report_and_slides':'DEFERRED_BY_USER'},
        'production_sha256':production,'production_file_count':len(production),'runs':records,'verified_output_records':outputs,'vm_phases':phases,'soaks':soaks,
        'counts':{'vm_powerloss_windows':96,'cross_kernel_scenarios':4,'same_kernel_scenarios':2,'commit_cuts':942,'replay_cuts':510,'eio_cuts_release':27,'eio_cuts_asan':27,'invalid_journals':8},
        'limits':['512-byte sector atomicity model; no physical hardware or host power-loss claim','cross-boot totals and unobserved ends are unknown, not measured elapsed values','one hour per IPC by monotonic clock; wall start/end separately retained','finite fixtures and faults; no claim of flawless or indefinite operation'],
        'critical_evidence_sha256':{relative(p):digest(p) for p in sorted(critical)},'scope':'repair version only; historical 105/4 and failed setup runs remain unchanged'}
    target=ART/('partial-audit.json' if args.partial else 'final-audit.json');target.write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print(json.dumps({'status':result['status'],'vm':phases,'soak_jobs':{k:v['jobs_verified'] for k,v in soaks.items()},'saved_outputs_rechecked':len(outputs),'production_files':len(production),'audit':str(target)},ensure_ascii=False))
if __name__=='__main__':main()
