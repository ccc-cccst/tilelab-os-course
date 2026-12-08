#!/usr/bin/env python3
"""Acceptance-only tests against the immutable production snapshot."""
import concurrent.futures, json, os, random, shutil, signal, sys, time, traceback
from pathlib import Path
sys.dont_write_bytecode=True
import strict as st
o=st.original

def identity(w):return tuple(w[k] for k in ('pid','job','tile','attempt'))

def frozen_busy(s,rng):
    end=time.monotonic()+5
    while time.monotonic()<end:
        state=s.state();busy=[w for w in state['workers'] if w['state']=='BUSY']
        if not busy:time.sleep(.005);continue
        w=rng.choice(busy);pid=w['pid']
        try:
            os.kill(pid,signal.SIGSTOP)
            stopped=False
            for _ in range(50):
                text=Path(f'/proc/{pid}/status').read_text()
                stopped=any(line.startswith('State:') and line.split()[1]=='T' for line in text.splitlines())
                if stopped:break
                time.sleep(.001)
            now=s.state()
            current=next((x for x in now['workers'] if identity(x)==identity(w) and x['state']=='BUSY'),None)
            tile=next(t for j in now['jobs'] if j['id']==w['job'] for t in j['tiles'] if t['id']==w['tile'])
            if stopped and current and tile['state']!='COMPLETED':
                return w,now,Path(f'/proc/{pid}/stat').read_text()
            os.kill(pid,signal.SIGCONT)
        except ProcessLookupError:pass
    raise AssertionError('could not confirm a stopped worker still owns the same live attempt')

def causal():
    for seed in (7,42,20261208,91771,429496729):
        for ipc in ('socket','shm'):
            o.SEED=seed;run=o.Run(f'strict-causal-{ipc}-{seed}');executed=False
            s=o.Server(run,name=ipc,ipc=ipc,delay=180,timeout=1800,speculative=True)
            faults=[]
            try:
                s.start();rng=random.Random(seed)
                with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
                    fs=[pool.submit(s.job,385+(i%2)*128,259,('gray','invert','blur')[i%3],('alice','bob','admin')[i%3], 'high' if i%2 else 'normal',seed+i) for i in range(8)]
                    jobs=[f.result() for f in fs]
                for count in range(10):
                    w,before,kernel=frozen_busy(s,rng)
                    os.kill(w['pid'],signal.SIGKILL)
                    end=time.monotonic()+5;observed=None
                    while time.monotonic()<end:
                        state=s.state()
                        exited=[e for e in state['events'] if e['pid']==w['pid'] and e['job']==w['job'] and e['tile']==w['tile'] and e['attempt']==w['attempt'] and e['action'].startswith('WORKER_EXIT_')]
                        queued=[e for e in state['events'] if e['pid']==w['pid'] and e['job']==w['job'] and e['tile']==w['tile'] and e['attempt']==w['attempt'] and e['action']=='REQUEUED']
                        if exited and queued and not Path(f"/proc/{w['pid']}").exists():
                            observed={'number':count+1,'identity':w,'kernel_before':kernel,'exit':exited,'requeue':queued,'old_pid_gone':True};break
                        time.sleep(.01)
                    assert observed is not None,('kill recovery not confirmed',w)
                    faults.append(observed);st.save(run.evidence/'confirmed-faults.json',faults)
                    print(f'CONFIRMED {ipc} seed={seed} kill={count+1}/10',flush=True)
                _,before,_=frozen_busy(s,rng);st.save(run.evidence/'server-crash-before.json',before)
                committed={(j['id'],t['id']):len(t['attempts']) for j in before['jobs'] for t in j['tiles'] if t['state']=='COMPLETED'}
                s.stop(crash=True)
                assert not any(Path(f'/proc/{p}').exists() for p in s.worker_pids),'old worker survives server crash'
                s.start();after=s.wait({j['id'] for j in jobs},timeout=120)
                st.save(run.evidence/'server-crash-after.json',after)
                for job in jobs:s.verify(job)
                no_rerun=all(len(t['attempts'])==committed[(j['id'],t['id'])] for j in after['jobs'] for t in j['tiles'] if (j['id'],t['id']) in committed)
                histories=[{'job':j['id'],'tile':t['id'],'attempts':t['attempts']} for j in after['jobs'] for t in j['tiles'] if sum(a['outcome']=='COMMITTED' for a in t['attempts'])!=1]
                ck=s.request('GET','/api/fs/check','admin')[1]
                details={'seed':seed,'ipc':ipc,'confirmed_worker_kills':len(faults),'jobs_verified':len(jobs),'tiles_verified':sum(j['total'] for j in after['jobs']),'committed_tiles_not_rerun':no_rerun,'bad_commit_histories':histories,'fsck':ck,'evidence':str(run.evidence)}
                ok=len(faults)==10 and no_rerun and not histories and ck['ok']
                st.result(f'causal/{ipc}/seed={seed}',ok,details)
                if not ok:st.persist_failure(run,ipc,s.disk,details)
                executed=True
            except Exception as e:
                details={'error':str(e),'traceback':traceback.format_exc(),'confirmed_worker_kills':len(faults),'evidence':str(run.evidence)}
                st.result(f'causal/{ipc}/seed={seed}',False,details);st.persist_failure(run,ipc,s.disk,details);executed=True
            finally:run.finish(executed)

def submission():
    run=o.Run('strict-submit-boundaries');executed=False
    try:
        template=o.Server(run,name='template');assert st.driver('empty',template.disk)[0]==0
        template.start();baseline=template.job(32,32,'gray');template.wait({baseline['id']});baseline_bytes=template.verify(baseline);template.stop()
        for ipc in ('socket','shm'):
            for free in (17,18,20,21,22,23,24,32,48,64):
                s=o.Server(run,name=f'{ipc}-free{free}',ipc=ipc,delay=80,timeout=2000)
                shutil.copyfile(template.disk,s.disk)
                padding=st.command([st.HAR/'fs_driver','pad',s.disk,16,free]);assert padding.returncode==0,padding.stdout
                details={'initial_free':free,'ipc':ipc}
                try:
                    s.start();initial=s.state();details['mounted_free']=initial['fs']['free'];assert initial['fs']['free']==free
                    code,response=s.request('POST','/api/jobs?op=invert&priority=normal','bob',o.ppm(64,64,o.pixels(64,64,42)))
                    details.update({'submission_http':code,'response':response})
                    if code==201:
                        state,j=st.wait_terminal(s,response['job']);details['job']=j
                        if j['status']=='COMPLETED':
                            s.verify({'id':j['id'],'width':64,'height':64,'operation':'invert','user':'bob','priority':'normal','seed':42})
                        else:assert s.request('GET',f"/api/result?job={j['id']}",'bob',raw=True)[0]==409
                    else:assert code==507,code
                    state=s.assert_pool_stable();st.save(run.evidence/(s.name+'-before-restart.json'),state)
                    xr=s.request('GET','/api/fs/xray','admin')[1];st.save(run.evidence/(s.name+'-xray.json'),xr)
                    known={j['id'] for j in state['jobs']}
                    orphans=[f['path'] for f in xr['files'] if '/job_' in f['path'] and int(f['path'].split('/job_')[1].split('/')[0]) not in known]
                    details['orphan_job_paths']=orphans
                    assert not orphans,orphans
                    assert s.request('GET',f"/api/result?job={baseline['id']}",'alice',raw=True)[1]==baseline_bytes
                    assert s.request('GET','/api/fs/check','admin')[1]['ok']
                    s.stop();s.start();post=s.assert_pool_stable();st.save(run.evidence/(s.name+'-after-restart.json'),post)
                    assert s.request('GET',f"/api/result?job={baseline['id']}",'alice',raw=True)[1]==baseline_bytes
                    assert s.request('GET','/api/fs/check','admin')[1]['ok']
                    assert all(j['status']!='RUNNING' for j in post['jobs']),'restart resurrected a resource-failed job'
                    st.result(f'submission/{ipc}/free={free}',True,details)
                except Exception as e:
                    details.update({'error':str(e),'traceback':traceback.format_exc()});st.result(f'submission/{ipc}/free={free}',False,details);st.persist_failure(run,s.name,s.disk,details)
                finally:s.stop()
        executed=True
    finally:run.finish(executed)

def process_stats(s):
    p=Path(f'/proc/{s.proc.pid}')
    fields={l.split(':',1)[0]:l.split(':',1)[1].strip() for l in (p/'status').read_text().splitlines() if ':' in l}
    return {'fds':len(list((p/'fd').iterdir())),'rss':fields.get('VmRSS'),'workers':sorted(s.worker_pids)}

def steady():
    for ipc in ('socket','shm'):
        run=o.Run('strict-steady-'+ipc);s=o.Server(run,name=ipc,ipc=ipc,delay=120,timeout=2000);executed=False;completed=[];samples=[]
        try:
            s.start();warm=s.job(32,32,'gray');s.wait({warm['id']});s.verify(warm);initial=process_stats(s)
            start=time.monotonic();rounds=0
            while time.monotonic()-start<30:
                with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
                    fs=[pool.submit(s.job,129,127,op,user,'normal',20261208+rounds) for op,user in zip(('gray','invert','blur'),('alice','bob','admin'))]
                    jobs=[f.result() for f in fs]
                state=s.wait({j['id'] for j in jobs})
                for job in jobs:s.verify(job);completed.append(job['id'])
                sample=process_stats(s);sample.update({'seconds':time.monotonic()-start,'jobs_completed':len(completed),'free':state['fs']['free']});samples.append(sample)
                assert sample['fds']<=initial['fds']+2,('server file descriptors accumulated',initial,sample)
                assert len(s.worker_pids)==4,'worker churn without injected fault'
                rounds+=1;time.sleep(.3)
            ck=s.request('GET','/api/fs/check','admin')[1];state=s.assert_pool_stable();st.save(run.evidence/'final-state.json',state);st.save(run.evidence/'resource-samples.json',samples)
            details={'duration_seconds':time.monotonic()-start,'jobs_verified':len(completed)+1,'rounds':rounds,'initial_resources':initial,'final_resources':samples[-1],'fsck':ck,'evidence':str(run.evidence)}
            st.result('steady/'+ipc,ck['ok'],details);executed=True
        except Exception as e:
            details={'error':str(e),'traceback':traceback.format_exc(),'verified_jobs':len(completed)};st.result('steady/'+ipc,False,details);st.persist_failure(run,ipc,s.disk,details);executed=True
        finally:run.finish(executed)

if __name__=='__main__':
    phase=sys.argv[1];assert phase in ('causal','submission','steady');st.ACTIVE_PHASE=phase
    try:globals()[phase]()
    finally:
        st.save(st.ART/(phase+'-results.json'),st.RESULTS)
        print(json.dumps({'phase':phase,'passed':sum(r['pass'] for r in st.RESULTS),'failed':sum(not r['pass'] for r in st.RESULTS)}),flush=True)
