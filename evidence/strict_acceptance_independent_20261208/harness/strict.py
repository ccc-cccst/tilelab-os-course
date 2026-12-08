#!/usr/bin/env python3
import argparse, collections, csv, ctypes, hashlib, http.client, importlib.util, json, os
from pathlib import Path
import shutil, signal, subprocess, sys, time, traceback
sys.dont_write_bytecode=True
ROOT=Path(__file__).resolve().parents[1]
SNAP=ROOT/'snapshot';ART=ROOT/'artifacts';HAR=ROOT/'harness'
os.environ['OSLAB_BIN']=str(SNAP/'build/oslab-asan')
os.environ['OSLAB_UNIT']=str(SNAP/'build/unit-asan')
sys.path.insert(0,str(SNAP/'tests'))
import run as original
ctypes.CDLL(None).prctl(36,1,0,0,0)
ASAN=subprocess.check_output(['g++','-print-file-name=libasan.so'],text=True).strip()
RESULTS=[]
ACTIVE_PHASE='cases'

def save(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2))
def result(name,ok,details=None):
    row={'case':name,'pass':bool(ok),'details':details};RESULTS.append(row)
    save(ART/(ACTIVE_PHASE+'-results.json'),RESULTS)
    print(('PASS ' if ok else 'FAIL ')+name,flush=True)
    return row
def command(args,**kwargs):return subprocess.run([str(x) for x in args],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=kwargs.pop('timeout',30),**kwargs)
def driver(mode,image,cache=0,extra=None):
    env={**os.environ,**(extra or {})}
    if not extra:
        for k in list(env):
            if k.startswith('STRICT_') or k=='LD_PRELOAD':env.pop(k)
    p=command([HAR/'fs_driver',mode,image,cache],env=env)
    try:d=json.loads(p.stdout)
    except Exception:d={'stdout':p.stdout,'stderr':p.stderr}
    return p.returncode,d
def equal_state(actual,expected):return actual==expected
def persist_failure(run,name,image,details):
    out=run.evidence/'failures'/name;out.mkdir(parents=True,exist_ok=True)
    if image.exists():shutil.copyfile(image,out/'disk.img')
    save(out/'details.json',details)

def filesystem():
    run=original.Run('strict-filesystem');executed=False;matrix=[]
    try:
        for cache in (0,64):
            base=run.temp/f'base-{cache}.img';assert driver('init',base,cache)[0]==0
            old=driver('verify',base,cache)[1]
            for operation in ('overwrite','create','remove','mkdir','batch','fullremove'):
                fixture=ROOT/'fixtures/legacy-full.img' if operation=='fullremove' else base
                verification='legacyverify' if operation=='fullremove' else 'verify'
                old=driver(verification,fixture,cache)[1]
                image=run.temp/'cut.img';shutil.copyfile(fixture,image)
                trace=run.evidence/f'{operation}-cache{cache}-baseline.csv'
                env={'LD_PRELOAD':str(HAR/'interpose.so'),'STRICT_IMAGE':str(image),'STRICT_TRACE':str(trace)}
                code,_=driver(operation,image,cache,env);assert code==0
                new=driver(verification,image,cache)[1]
                events=list(csv.reader(trace.read_text().splitlines()))
                committed=next(int(r[0]) for r in events if r[1]=='pwrite' and int(r[2])==67*4096 and int(r[4]) in (0x4a4e4c31,0x4a4e4c32))
                failures=[]
                for point in range(1,len(events)+1):
                    for phase in ('before','after'):
                        shutil.copyfile(fixture,image)
                        cut_trace=run.temp/'cut.csv';cut_trace.unlink(missing_ok=True)
                        env.update({'STRICT_TRACE':str(cut_trace),'STRICT_CUT':str(point),'STRICT_PHASE':phase})
                        code,data=driver(operation,image,cache,env)
                        verify_code,actual=driver(verification,image,cache)
                        expected=new if point>committed or (point==committed and phase=='after') else old
                        ok=code==90 and verify_code==0 and equal_state(actual,expected)
                        row={'operation':operation,'cache':cache,'cut':point,'phase':phase,'cut_exit':code,'mount_exit':verify_code,'expected':expected,'actual':actual,'pass':ok}
                        matrix.append(row)
                        if not ok:
                            failures.append(row);persist_failure(run,f'{operation}-{cache}-{point}-{phase}',image,row)
                    if point%25==0:print(f'PROGRESS crash {operation} cache={cache} {point}/{len(events)}',flush=True)
                result(f'crash-matrix/{operation}/cache={cache}',not failures,{'cut_boundaries':len(events),'cases':len(events)*2,'failures':failures})
                # Return EIO at representative data/journal/metadata/sync boundaries.
                points=sorted({1,2,committed-2,committed-1,committed,committed+1,committed+2,len(events)//2,len(events)-1,len(events)})
                io_failures=[]
                for point in points:
                    if point<1:continue
                    shutil.copyfile(fixture,image);eio_trace=run.temp/'eio.csv';eio_trace.unlink(missing_ok=True)
                    env.update({'STRICT_TRACE':str(eio_trace),'STRICT_CUT':str(point),'STRICT_PHASE':'after','STRICT_EIO':'1'})
                    code,data=driver(operation,image,cache,env);verify_code,actual=driver(verification,image,cache)
                    ok=code in (0,2) and verify_code==0 and actual in (old,new)
                    row={'operation':operation,'cache':cache,'eio_at':point,'exit':code,'response':data,'mount_exit':verify_code,'actual':actual,'pass':ok};matrix.append(row)
                    if not ok:io_failures.append(row);persist_failure(run,f'eio-{operation}-{cache}-{point}',image,row)
                env.pop('STRICT_EIO',None)
                result(f'io-error-recovery/{operation}/cache={cache}',not io_failures,{'points':points,'failures':io_failures})
                shutil.copyfile(fixture,image);env={'LD_PRELOAD':str(HAR/'interpose.so'),'STRICT_IMAGE':str(image),'STRICT_TRACE':str(run.temp/'short.csv'),'STRICT_SHORT_AT':'1'}
                code,_=driver(operation,image,cache,env);verify_code,actual=driver(verification,image,cache)
                result(f'short-pwrite/{operation}/cache={cache}',code==0 and verify_code==0 and actual==new)
        for cache in (0,64):
            image=run.temp/f'full-{cache}.img';shutil.copyfile(ROOT/'fixtures/legacy-full.img',image);code,data=driver('legacyfull',image,cache)
            ok=code==0 and data.get('full_verified') and data.get('delete_success') and data.get('fsck',{}).get('ok')
            result(f'full-disk-delete/cache={cache}',ok,data)
            if not ok:persist_failure(run,f'full-disk-delete-{cache}',image,data)
            image=run.temp/f'reserve-{cache}.img';code,data=driver('reserve',image,cache)
            ok=code==0 and all(data.get(k) for k in ('ordinary_denied','new_metadata_denied','growth_denied','metadata_ok')) and data.get('fsck',{}).get('ok')
            result(f'metadata-reserve/cache={cache}',ok,data)
            if not ok:persist_failure(run,f'metadata-reserve-{cache}',image,data)
        for cache in (8,64):
            image=run.temp/f'rollback-{cache}.img';code,data=driver('rollback',image,cache)
            xray=data.pop('xray',{});ghosts=[i for i,b in enumerate(xray.get('blocks',[])) if b[0]==0 and (b[2] or b[3])]
            save(run.evidence/f'rollback-cache{cache}-xray.json',xray)
            data['free_but_cached_blocks']=ghosts
            ok=code==0 and data.get('enospc') and data.get('old_data_ok') and data.get('before_free')==data.get('after_free') and data.get('fsck',{}).get('ok') and not ghosts
            result(f'rollback-cache-coherence/cache={cache}',ok,data)
            if not ok:persist_failure(run,f'rollback-cache-{cache}',image,data)
        save(run.evidence/'matrix.json',matrix)
        run.manifest['acceptance_failures']=[r['case'] for r in RESULTS if not r['pass']]
        executed=True
    finally:
        save(run.evidence/'matrix.json',matrix);run.finish(executed)
    return str(run.evidence)

class InjectedServer(original.Server):
    def __init__(self,*a,mode='normal',**kw):super().__init__(*a,**kw);self.mode=mode
    def start(self):
        keys=('LD_PRELOAD','STRICT_FAULT_WORKER','STRICT_WORKER_MODE','STRICT_FAULT_LOG')
        saved={k:os.environ.get(k) for k in keys}
        os.environ.update({'LD_PRELOAD':ASAN+':'+str(HAR/'interpose.so'),'STRICT_FAULT_WORKER':str(HAR/'fault_worker'),'STRICT_WORKER_MODE':self.mode,'STRICT_FAULT_LOG':str(self.run.evidence/(self.name+'-injections.csv'))})
        try:return super().start()
        finally:
            for k,v in saved.items():
                if v is None:os.environ.pop(k,None)
                else:os.environ[k]=v

def results_injection():
    run=original.Run('strict-result-injection');executed=False
    try:
        modes=('bad_crc','wrong_attempt','wrong_job','wrong_tile','wrong_magic','oversized','wrong_length','truncated','duplicate','late_previous')
        for ipc in ('socket','shm'):
            for mode in modes:
                s=InjectedServer(run,name=f'{ipc}-{mode}',mode=mode,ipc=ipc,workers=1,timeout=3000)
                try:
                    s.start();job=s.job(256 if mode=='late_previous' else 127,128 if mode=='late_previous' else 125,'invert')
                    state=s.wait({job['id']},timeout=20);s.verify(job)
                    commits=[a for j in state['jobs'] for t in j['tiles'] for a in t['attempts'] if a['outcome']=='COMMITTED']
                    total=next(j['total'] for j in state['jobs'] if j['id']==job['id'])
                    injections=(run.evidence/(s.name+'-injections.csv')).read_text()
                    rejects=[e for e in state['events'] if e['action'].startswith('WORKER_EXIT_')]
                    check= bool(injections) and len(commits)==total and (bool(rejects) or mode=='duplicate')
                    save(run.evidence/(s.name+'-state.json'),state)
                    result(f'server-result/{ipc}/{mode}',check,{'committed_tiles':len(commits),'rejections':rejects,'injection_record':injections})
                except Exception as error:
                    result(f'server-result/{ipc}/{mode}',False,{'error':str(error),'traceback':traceback.format_exc()})
                    persist_failure(run,s.name,s.disk,{'error':str(error)})
                finally:s.stop()
        executed=True
    finally:run.finish(executed)
    return str(run.evidence)

class IOServer(original.Server):
    def __init__(self,*a,cut=None,**kw):super().__init__(*a,**kw);self.cut=cut;self.io_trace=self.run.evidence/(self.name+'-io.csv')
    def start(self):
        keys=('LD_PRELOAD','STRICT_IMAGE','STRICT_TRACE','STRICT_CUT','STRICT_PHASE')
        saved={k:os.environ.get(k) for k in keys}
        os.environ.update({'LD_PRELOAD':ASAN+':'+str(HAR/'interpose.so'),'STRICT_IMAGE':str(self.disk),'STRICT_TRACE':str(self.io_trace)})
        if self.cut is not None:os.environ['STRICT_CUT']=str(self.cut);os.environ['STRICT_PHASE']=getattr(self,'cut_phase','after')
        else:os.environ.pop('STRICT_CUT',None)
        try:return super().start()
        finally:
            for k,v in saved.items():
                if v is None:os.environ.pop(k,None)
                else:os.environ[k]=v

def business():
    run=original.Run('strict-business-crash');executed=False
    try:
        for ipc in ('socket','shm'):
            baseline=IOServer(run,name=ipc+'-baseline',workers=1,ipc=ipc).start()
            job=baseline.job(127,125,'invert');baseline.wait({job['id']});baseline.verify(job);baseline.stop()
            trace=list(csv.reader(baseline.io_trace.read_text().splitlines()))
            headers=[i for i,r in enumerate(trace) if r[1]=='pwrite' and int(r[2])==67*4096 and int(r[4])==0x4a4e4c31]
            assert len(headers)>=4
            boundaries=[]
            for name,header in zip(('tile_saved','job_progress_saved','final_saved','job_complete_saved'),headers[-4:]):
                clear=next(i for i in range(header+1,len(trace)) if trace[i][1]=='pwrite' and int(trace[i][2])==67*4096 and int(trace[i][4])==0)
                synced=next(i for i in range(clear+1,len(trace)) if trace[i][1]=='fdatasync')
                boundaries.append((name,int(trace[synced][0])))
            save(run.evidence/(ipc+'-cut-points.json'),boundaries)
            for name,point in boundaries:
                s=IOServer(run,name=ipc+'-'+name,workers=1,ipc=ipc,cut=point)
                try:
                    s.start();job=s.job(127,125,'invert')
                    end=time.monotonic()+10
                    while s.proc.poll() is None and time.monotonic()<end:time.sleep(.01)
                    assert s.proc.poll()==90,('cut did not trigger',s.proc.poll(),point)
                    s.stop(crash=True);s.cut=None;s.io_trace=run.evidence/(s.name+'-recovery-io.csv');s.start()
                    state=s.wait({job['id']});s.verify(job);save(run.evidence/(s.name+'-recovered.json'),state)
                    bad=[{'job':j['id'],'tile':t['id'],'attempts':t['attempts']} for j in state['jobs'] for t in j['tiles'] if sum(a['outcome']=='COMMITTED' for a in t['attempts'])!=1]
                    result(f'business-crash/{ipc}/{name}',not bad,{'cut_sequence':point,'bad_commit_histories':bad})
                    if bad:persist_failure(run,s.name,s.disk,bad)
                except Exception as error:
                    result(f'business-crash/{ipc}/{name}',False,{'error':str(error)});persist_failure(run,s.name,s.disk,{'error':str(error)})
                finally:s.stop()
        executed=True
    finally:run.finish(executed)
    return str(run.evidence)

def wait_terminal(s,job,limit=30):
    end=time.monotonic()+limit
    while time.monotonic()<end:
        st=s.state();j=next(x for x in st['jobs'] if x['id']==job)
        if j['status'] in ('COMPLETED','FAILED'):return st,j
        time.sleep(.02)
    raise AssertionError('job never reached terminal state')

def disk_paths():
    run=original.Run('strict-http-enospc');executed=False
    try:
        for label,w,h in [('submit',1024,512),('tile',640,600),('final',384,384)]:
            s=original.Server(run,name='enospc-'+label,delay=0)
            assert driver('empty',s.disk,0)[0]==0
            try:
                s.start();base=s.job(32,32,'gray');s.wait({base['id']});baseline=s.verify(base)
                data=original.ppm(w,h,original.pixels(w,h))
                code,response=s.request('POST','/api/jobs?op=gray&priority=normal','alice',data)
                before_restart=None
                if code==201:before_restart,j=wait_terminal(s,response['job'])
                else:j={'status':'REJECTED','response':response}
                baseline_ok=s.request('GET',f"/api/result?job={base['id']}",'alice',raw=True)[1]==baseline
                ck=s.request('GET','/api/fs/check','admin')[1]
                xr=s.request('GET','/api/fs/xray','admin')[1];files=xr['files']
                known={x['id'] for x in s.state()['jobs']}
                orphans=[f['path'] for f in files if f['path'].endswith('/source.ppm') and int(f['path'].split('job_')[1].split('/')[0]) not in known]
                if code==201:
                    bad_result_code=s.request('GET',f"/api/result?job={response['job']}",'alice',raw=True)[0]
                    tiles_written=sum(f['path'].startswith(f"/jobs/job_{response['job']}/tiles/tile_") for f in files)
                    wanted_phase='final' if tiles_written==next(x['total'] for x in s.state()['jobs'] if x['id']==response['job']) else 'tile'
                    phase_covered=wanted_phase==label
                else:bad_result_code=None;tiles_written=0;phase_covered=label=='submit'
                pre=s.state();save(run.evidence/(label+'-state.json'),pre)
                details={'http_status':code,'job':j,'phase_covered':phase_covered,'tiles_persisted':tiles_written,'baseline_preserved':baseline_ok,'fsck':ck,'orphan_sources':orphans,'result_http_status':bad_result_code}
                ok=code in (201,507) and baseline_ok and ck.get('ok') and not orphans and (j['status']!='FAILED' or bad_result_code==409) and phase_covered
                result('http-enospc/'+label,ok,details)
                if not ok:persist_failure(run,'http-'+label,s.disk,details)
                s.stop();s.start();post=s.state();result('http-enospc/'+label+'/restart',s.request('GET',f"/api/result?job={base['id']}",'alice',raw=True)[1]==baseline,{'jobs_after_restart':post['jobs']})
            except Exception as error:
                result('http-enospc/'+label,False,{'error':str(error)});persist_failure(run,'http-'+label,s.disk,{'error':str(error)})
            finally:s.stop()
        # New work must not consume space reserved for an already-running accepted job.
        s=original.Server(run,name='admission-isolation',delay=500,timeout=5000);assert driver('empty',s.disk,0)[0]==0
        try:
            s.start();small=s.job(128,256,'gray');code,r=s.request('POST','/api/jobs?op=gray&priority=normal','bob',original.ppm(640,500,original.pixels(640,500)))
            st,j=wait_terminal(s,small['id']);save(run.evidence/'admission-state.json',st)
            ok=j['status']=='COMPLETED'
            result('admission-preserves-active-job',ok,{'new_job_http':code,'small_job':j})
            if not ok:persist_failure(run,'active-job-exhaustion',s.disk,st)
        finally:s.stop()
        executed=True
    finally:run.finish(executed)
    return str(run.evidence)

def baseline():
    env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'}
    p=command(['make','sanitizer-test'],cwd=SNAP,env=env,timeout=240)
    (ART/'baseline.log').write_text(p.stdout+p.stderr)
    result('existing-full-sanitizer-suite',p.returncode==0,{'exit':p.returncode})

def repeated():
    for seed in (7,42,20261208,91771,429496729):
        original.SEED=seed;run=original.Run('strict-chaos-'+str(seed));executed=False
        try:
            original.resilience(run,True);result('chaos-seed/'+str(seed),True,{'evidence':str(run.evidence)});executed=True
        except Exception as error:
            result('chaos-seed/'+str(seed),False,{'error':str(error)})
            for s in run.processes:
                if s.disk.exists():persist_failure(run,s.name,s.disk,{'error':str(error)})
            executed=True
        finally:run.finish(executed)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('phase',choices=['filesystem','injection','disk','baseline','repeated','business'])
    args=parser.parse_args();global RESULTS,ACTIVE_PHASE
    ACTIVE_PHASE=args.phase
    results_file=ART/(args.phase+'-results.json')
    try:
        output=globals()[{'injection':'results_injection','disk':'disk_paths','repeated':'repeated'}.get(args.phase,args.phase)]()
        if output:print('EVIDENCE '+output,flush=True)
    finally:
        save(results_file,RESULTS)
        print(json.dumps({'phase':args.phase,'passed':sum(r['pass'] for r in RESULTS),'failed':sum(not r['pass'] for r in RESULTS)}),flush=True)
if __name__=='__main__':main()
