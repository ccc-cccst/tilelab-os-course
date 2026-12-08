#!/usr/bin/env python3
"""Verify and index this frozen acceptance round; do not treat historical PASS as current."""
import hashlib,json,platform,sys,time
from pathlib import Path
sys.dont_write_bytecode=True
ROOT=Path(__file__).resolve().parents[1]
RUNS={
 'storage':'stagestrict-storage-20261208-121825-8671',
 'storage_asan':'stagestrict-storage-20261208-122147-13980',
 'invalid_journal':'stagestrict-storage-20261208-122307-15348',
 'unit_release':'stagefs-boundaries-20261208-122617-17386',
 'functional_asan':'stageall-20261208-121910-12539',
 'http_boundaries_asan':'stageboundary-patches-20261208-121930-12824',
 'chaos_asan':'stageall-chaos-20261208-121939-8416',
 'browser':'stageui-boundary-patches-20261208-122308-15325',
 'benchmarks':'stage2-benchmarks-locality-aging-20261208-122624-17495'}
BROWSER='output/playwright/strict-storage-20261208-122402'

def read(path):return json.loads(path.read_text(encoding='utf-8'))
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def require(condition,message):
    if not condition:raise AssertionError(message)

paths=read(ROOT/'evidence/acceptance-index.json')
if paths.get('current') and '--historical-development' not in sys.argv:
    target=ROOT/paths['current']['summary'];receipt=read(target)
    require(receipt.get('ok') and receipt.get('status')=='PASS','current round is not complete')
    for path,expected in receipt['production_sha256'].items():
        require(digest(ROOT/path)==expected,'production source changed: '+path)
    for path,expected in receipt['critical_evidence_sha256'].items():
        require(digest(ROOT/path)==expected,'saved evidence changed: '+path)
    require((ROOT/paths['entrypoint']).is_file(),'unified acceptance entrypoint missing')
    print(json.dumps({'ok':True,'entrypoint':paths['entrypoint'],'receipt':str(target),
        'production_files':receipt['production_file_count'],'evidence_hashes':len(receipt['critical_evidence_sha256']),
        'scope':'saved repair-version evidence; does not rerun experiments'},ensure_ascii=False,indent=2))
    raise SystemExit(0)

production={p.relative_to(ROOT).as_posix():digest(p) for d in ('src','include','web') for p in (ROOT/d).rglob('*') if p.is_file()}
records={};verified=[]
for name,directory in RUNS.items():
    evidence=ROOT/'evidence'/directory;manifest=read(evidence/'run.json');hashes=read(evidence/'source-sha256.json')
    require(manifest['status']=='PASS',f'{name} did not pass')
    require(all(hashes.get(p)==h for p,h in production.items()),f'{name} used different production sources')
    require(not manifest.get('shutdown_errors'),f'{name} shutdown failure')
    records[name]={'directory':evidence.relative_to(ROOT).as_posix(),'manifest_sha256':digest(evidence/'run.json'),
                   'binary_sha256':manifest['binary_sha256'],'checks':manifest['checks']}
    for verification in evidence.glob('*.verification.json'):
        item=read(verification);stem=verification.name.removesuffix('.verification.json')
        actual=evidence/(stem+'.bmp');reference=evidence/(stem+'.reference.bmp')
        require(actual.read_bytes()==reference.read_bytes(),'independent output/reference mismatch')
        require(digest(actual)==item['sha256']==item['reference_sha256'],'saved output digest mismatch')
        verified.append(verification.relative_to(ROOT).as_posix())

storage=ROOT/records['storage']['directory']
matrix=read(storage/'matrix.json');replay=read(storage/'recovery.json');summary=read(storage/'summary.json')
require(len(summary)==27 and len(matrix)==942 and all(r['pass'] for r in matrix),'incomplete commit matrix')
require(len(replay)==510 and all(r['pass'] for r in replay),'incomplete repeated-recovery matrix')
for r in summary:
    require(len(r['journal_ids'])==len(set(r['journal_ids'])),'duplicate journal page')
    require(sorted(i for i in r['journal_ids'] if i<67)==r['actual_changed_metadata'],'metadata oracle mismatch')
for name in ('storage','storage_asan'):
    poison=read(ROOT/records[name]['directory']/'poison.json')
    require(len(poison)==27 and all(r['last_io'][5]=='eio' and all(r['response']['guards'].values()) and
        all(r['response'][key] for key in ('injected_error_seen','needs_remount','read_blocked','write_blocked','check_blocked','sync_blocked')) for r in poison),'failed-mount isolation incomplete')
invalid=read(ROOT/records['invalid_journal']['directory']/'journal-validation.json')
require(len(invalid)==8 and all(r['exit']==2 and r['unchanged'] and not r['writes'] for r in invalid),'invalid journal applied writes')
for name in ('unit_release','functional_asan'):
    log=(ROOT/records[name]['directory']/'unit.log').read_text()
    require('all 67 metadata pages, all 2048 inode slots' in log and 'ALL UNIT CHECKS PASSED' in log,'metadata boundary sweep not executed')
chaos=ROOT/records['chaos_asan']['directory'];fault_count=0
for ipc in ('socket','shm'):
    faults=read(chaos/f'confirmed-kills-{ipc}.json');require(len(faults)==10,'wrong kill count')
    for fault in faults:
        require(fault['kernel_pid_gone'] and fault['requeue_event']['action']=='REQUEUED','unconfirmed kill')
        require(any(a['outcome']=='COMMITTED' for a in fault['final_attempts']),'killed tile did not finish')
    fault_count+=len(faults)
browser=read(ROOT/BROWSER/'gate.json');require(browser['ok'] and not browser['errors'] and browser['highlight']['wrong']==0,'browser did not pass')
require(browser['initial']['dimensions']==[3840,2160] and browser['transition']['pending']==0,'whole-image path incomplete')
bench=ROOT/records['benchmarks']['directory'];workload=read(bench/'scheduling-workload.json')
require(workload['demo_delay_ms']==0,'benchmark demo delay enabled')

sources=[ROOT.parent/'操作系统实训课程指引.pdf',ROOT.parent/'项目分阶段设计思路与开发方案.md']
receipt={
 'ok':True,'time':time.strftime('%Y-%m-%dT%H:%M:%S%z'),'node':platform.node(),
 'scope':'current production-source fingerprints, executed tests and original saved outputs; no physical power-loss claim',
 'sources':[{'path':str(p),'sha256':digest(p)} for p in sources],
 'requirement_review':{'method':'visual review of all four scanned Chinese guide pages; PDF text extraction was empty','pages':[1,2,3,4]},
 'requirements':[
  {'id':'2.1','pages':[1],'status':'PASS','evidence':['functional_asan','chaos_asan','browser'],'checked':'Linux/C++ core, simultaneous clients, ordinary/admin authorization'},
  {'id':'2.2','pages':[1,2],'status':'PASS','evidence':['functional_asan','chaos_asan'],'checked':'four real workers, FIFO priority dispatch, halo operators, exact independent outputs'},
  {'id':'2.3','pages':[2],'status':'PASS','evidence':['storage','unit_release','functional_asan','http_boundaries_asan'],'checked':'inode storage, paths, allocation/deletion, persistence, concurrent protection, ENOSPC and atomic result visibility'},
  {'id':'2.4','pages':[2],'status':'PASS','evidence':['chaos_asan','http_boundaries_asan'],'checked':'exit/reap/requeue/redispatch, preserved priority, exactly-once valid contributions'},
  {'id':'2.5','pages':[2],'status':'PASS','evidence':['browser'],'checked':'actual painted pixels, real queues/PIDs/attempts, image download, file physical-block selection'},
  {'id':'2.6','pages':[2,3],'status':'PASS','evidence':['benchmarks','functional_asan','chaos_asan'],'checked':'cache replay, consistent backup/restore, server resume, four scheduling policies'},
  {'id':'Stage 4 / course report and slides','status':'DEFERRED_BY_USER'}],
 'fix':{'issue':'commit EIO poisoned mount still allowed uncommitted reads/fsck/sync and late mutation before rejection',
        'reproduction':'evidence/stagestrict-storage-20261208-121222-2583',
        'behavior':'reject all 16 operational APIs before work; stats expose needs_remount; no destructor flush after commit error'},
 'focus_counts':{'commit_crash_cuts':len(matrix),'recovery_crash_cuts':len(replay),'eio_cuts_release':27,'eio_cuts_asan':27,'malformed_journals':len(invalid),'metadata_pages':67,'inode_slots':2048,'confirmed_worker_kills':fault_count},
 'runs':records,'verified_output_records':verified,'browser_evidence':BROWSER,'production_sha256':production,
 'approved_design_differences':['2048 inodes fit 64 table pages','journal/COW replaces temporary-file rename','one recursive filesystem mutex and server owner','BMP/PPM codecs and anonymous memfd','fixed cache locality trace follows subsequent user instruction'],
 'limits':['process exits retain OS page cache; not physical power loss or torn sectors','finite workload and one chaos seed in this round','no claim of indefinite soak stability or leak checking in SIGKILLed processes']}
paths=read(ROOT/'evidence/acceptance-index.json')
entrypoint=ROOT/paths['entrypoint']
require(entrypoint.is_file(),'unified acceptance entrypoint missing')
target=ROOT/next(r['summary'] for r in paths['records'] if r['id']=='development')
receipt['entrypoint']=paths['entrypoint']
target.write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'ok':True,'verified_outputs':len(verified),'counts':receipt['focus_counts'],'entrypoint':str(entrypoint),'receipt':str(target)},ensure_ascii=False,indent=2))
