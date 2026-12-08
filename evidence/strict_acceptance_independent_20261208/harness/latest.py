#!/usr/bin/env python3
import csv,http.client,json,os,shutil,sys,time,traceback
import strict as st
import extended as ex
o=st.original

def business():
    run=o.Run('strict-business-v2');executed=False
    try:
        for ipc in ('socket','shm'):
            baseline=st.IOServer(run,name=ipc+'-baseline',workers=1,ipc=ipc).start()
            job=baseline.job(127,125,'invert');baseline.wait({job['id']});baseline.verify(job);baseline.stop()
            trace=list(csv.reader(baseline.io_trace.read_text().splitlines()))
            headers=[i for i,r in enumerate(trace) if r[1]=='pwrite' and int(r[2])==67*4096 and int(r[4])==0x4a4e4c32]
            assert len(headers)>=3
            boundaries=[]
            for label,head in zip(('submission','tile_and_metadata','final_and_completed_metadata'),headers[-3:]):
                clear=next(i for i in range(head+1,len(trace)) if trace[i][1]=='pwrite' and int(trace[i][2])==67*4096 and int(trace[i][4])==0)
                synced=next(i for i in range(clear+1,len(trace)) if trace[i][1]=='fdatasync')
                boundaries.extend([(label+'-before-header',int(trace[head][0]),'before'),(label+'-after-header',int(trace[head][0]),'after'),(label+'-transaction-complete',int(trace[synced][0]),'after')])
            st.save(run.evidence/(ipc+'-cut-points.json'),boundaries)
            for label,point,phase in boundaries:
                s=st.IOServer(run,name=ipc+'-'+label,workers=1,ipc=ipc,cut=point);s.cut_phase=phase
                try:
                    s.start()
                    job={'id':1,'width':127,'height':125,'operation':'invert','user':'alice','priority':'normal','seed':o.SEED}
                    (run.evidence/(s.name+'-job1-input.ppm')).write_bytes(o.ppm(127,125,o.pixels(127,125,o.SEED)))
                    disconnected=False
                    try:job=s.job(127,125,'invert')
                    except (http.client.RemoteDisconnected,ConnectionResetError):disconnected=True
                    end=time.monotonic()+10
                    while s.proc.poll() is None and time.monotonic()<end:time.sleep(.005)
                    assert s.proc.poll()==90,('cut did not trigger',point,s.proc.poll())
                    actual_trace=list(csv.reader(s.io_trace.read_text().splitlines()))
                    assert int(actual_trace[-1][0])==point and actual_trace[-1][5]==phase
                    assert actual_trace[-1][1:5]==trace[point-1][1:5],('nondeterministic cut location',actual_trace[-1],trace[point-1])
                    s.stop(crash=True);s.cut=None;s.io_trace=run.evidence/(s.name+'-recovery-io.csv');s.start()
                    submission_not_committed=label=='submission-before-header'
                    if submission_not_committed:
                        state=s.assert_pool_stable();assert not state['jobs'],'uncommitted submission became visible'
                        xr=s.request('GET','/api/fs/xray','admin')[1]
                        assert not any(f['path'].startswith('/jobs/job_1') for f in xr['files']),'uncommitted submission left paths'
                        job=s.job(127,125,'invert');assert job['id']==1,'uncommitted submission consumed ID'
                    state=s.wait({job['id']});s.verify(job);st.save(run.evidence/(s.name+'-recovered.json'),state)
                    bad=[{'job':j['id'],'tile':t['id'],'attempts':t['attempts']} for j in state['jobs'] for t in j['tiles'] if sum(a['outcome']=='COMMITTED' for a in t['attempts'])!=1]
                    ck=s.request('GET','/api/fs/check','admin')[1]
                    details={'cut':point,'phase':phase,'http_interrupted_by_injected_crash':disconnected,'bad_commit_histories':bad,'fsck':ck}
                    ok=not bad and ck['ok'];st.result(f'business-v2/{ipc}/{label}',ok,details)
                    if not ok:st.persist_failure(run,s.name,s.disk,details)
                except Exception as e:
                    details={'error':str(e),'traceback':traceback.format_exc()};st.result(f'business-v2/{ipc}/{label}',False,details);st.persist_failure(run,s.name,s.disk,details)
                finally:s.stop()
        executed=True
    finally:run.finish(executed)

def disk():
    run=o.Run('strict-http-enospc-v2');executed=False
    try:
        for ipc in ('socket','shm'):
            # Real capacity exhaustion is prevented at admission, including peer reservations.
            s=o.Server(run,name=ipc+'-physical-capacity',ipc=ipc,disk_mb=2,delay=500)
            try:
                s.start();small=s.job(128,256,'gray');before=s.state()['fs']
                statuses=[]
                for w,h in ((1024,512),(640,600),(384,384),(640,500)):
                    code,response=s.request('POST','/api/jobs?op=gray&priority=normal','bob',o.ppm(w,h,o.pixels(w,h)))
                    statuses.append({'width':w,'height':h,'http':code,'response':response});assert code==507
                s.wait({small['id']});actual=s.verify(small);ck=s.request('GET','/api/fs/check','admin')[1];assert ck['ok']
                state=s.state();assert len(state['jobs'])==1
                st.save(run.evidence/(ipc+'-admission-state.json'),state)
                s.stop();s.start();s.assert_pool_stable();assert s.request('GET',f"/api/result?job={small['id']}",'alice',raw=True)[1]==actual
                st.result('capacity-and-peer/'+ipc,True,{'rejections':statuses,'before':before,'fsck':ck})
            except Exception as e:
                details={'error':str(e),'traceback':traceback.format_exc()};st.result('capacity-and-peer/'+ipc,False,details);st.persist_failure(run,s.name,s.disk,details)
            finally:s.stop()
            # Allocator-stage fault hooks are part of the frozen source; each hit is proven.
            for label,path,after,occurrence in [('source','source.ppm',2,1),('tile','tiles/tile_0.bin',2,1),('metadata','job.meta',0,2),('final','final.bmp',2,1)]:
                env={'OSLAB_TEST_ALLOC_FAIL_PATH':'/jobs/job_2/'+path,'OSLAB_TEST_ALLOC_FAIL_AFTER':str(after),'OSLAB_TEST_ALLOC_FAIL_OCCURRENCE':str(occurrence)}
                s=o.Server(run,name=ipc+'-'+label,ipc=ipc,delay=200,environment=env)
                try:
                    s.start();base=s.job(127,125);code,r=s.request('POST','/api/jobs?op=gray&priority=normal','bob',o.ppm(129,129,o.pixels(129,129)))
                    if label=='source':
                        assert code==507 and r['error']=='injected allocation exhaustion',(code,r)
                    else:
                        assert code==201,(code,r)
                        state,j=st.wait_terminal(s,r['job'])
                        assert j['status']=='FAILED' and j['error']=='injected allocation exhaustion',j
                        assert s.request('GET','/api/result?job=2','bob',raw=True)[0]==409
                    s.wait({base['id']});baseline=s.verify(base);state=s.assert_pool_stable()
                    xr=s.request('GET','/api/fs/xray','admin')[1];files={f['path'] for f in xr['files']}
                    if label=='source':assert not any(p.startswith('/jobs/job_2') for p in files)
                    else:
                        j=next(j for j in state['jobs'] if j['id']==2)
                        for t in j['tiles']:assert (f"/jobs/job_2/tiles/tile_{t['id']}.bin" in files)==(t['state']=='COMPLETED')
                        assert '/jobs/job_2/final.bmp' not in files
                    assert state['fs']['cache_free']==0
                    ck=s.request('GET','/api/fs/check','admin')[1];assert ck['ok']
                    st.save(run.evidence/(s.name+'-state.json'),state);st.save(run.evidence/(s.name+'-xray.json'),xr)
                    s.stop();s.environment={};s.start();post=s.assert_pool_stable();st.save(run.evidence/(s.name+'-restarted.json'),post)
                    assert s.request('GET',f"/api/result?job={base['id']}",'alice',raw=True)[1]==baseline
                    if label!='source':assert next(j for j in post['jobs'] if j['id']==2)['status']=='FAILED'
                    assert s.request('GET','/api/fs/check','admin')[1]['ok']
                    st.result(f'allocator-enospc/{ipc}/{label}',True,{'hook':env,'fsck':ck,'restart_verified':True})
                except Exception as e:
                    details={'error':str(e),'traceback':traceback.format_exc(),'hook':env};st.result(f'allocator-enospc/{ipc}/{label}',False,details);st.persist_failure(run,s.name,s.disk,details)
                finally:s.stop()
        executed=True
    finally:run.finish(executed)

def performance():
    import patch_regressions as pr
    # Performance must use the normal optimized binary, with diagnostic hooks disabled.
    o.BIN=st.SNAP/'build/oslab';run=o.Run('strict-performance-v2');executed=False
    try:pr.performance(run);st.result('performance-six-4k-full-path-runs',True,{'evidence':str(run.evidence)});executed=True
    except Exception as e:st.result('performance-six-4k-full-path-runs',False,{'error':str(e),'traceback':traceback.format_exc()});executed=True
    finally:run.finish(executed)

def benchmarks():
    import benchmarks as bn
    p=st.command(['make','build/cache_bench'],cwd=st.SNAP,timeout=120)
    (st.ART/'cache-build.log').write_text(p.stdout+p.stderr);assert p.returncode==0
    o.BIN=st.SNAP/'build/oslab';run=o.Run('strict-benchmark-evidence');executed=False
    try:
        bn.cache(run);bn.scheduling(run,3,['priority','fcfs','aging','fair'])
        summary=json.loads((run.evidence/'scheduling-summary.json').read_text())
        cache=list(csv.DictReader((run.evidence/'cache.csv').read_text().splitlines()))
        rates={int(r['capacity_blocks']):float(r['hit_rate']) for r in cache}
        assert rates[4]<rates[8]<rates[16]<rates[32]
        assert next(x for x in summary if x['policy']=='aging')['aging_dispatches']>0
        st.result('scheduling-and-cache-evidence',True,{'scheduling':summary,'cache':cache,'evidence':str(run.evidence)});executed=True
    except Exception as e:
        st.result('scheduling-and-cache-evidence',False,{'error':str(e),'traceback':traceback.format_exc()});executed=True
    finally:run.finish(executed)

if __name__=='__main__':
    phase=sys.argv[1];assert phase in ('business','disk','performance','submission','benchmarks');st.ACTIVE_PHASE=phase
    try:
        if phase=='submission':ex.submission()
        else:globals()[phase]()
    finally:
        st.save(st.ART/(phase+'-results.json'),st.RESULTS)
        print(json.dumps({'phase':phase,'passed':sum(r['pass'] for r in st.RESULTS),'failed':sum(not r['pass'] for r in st.RESULTS)}),flush=True)
