#!/usr/bin/env python3
from run import Run,Server,ROOT,SEED,check,dump,pixels,ppm
import argparse
import hashlib
import json
import os
import signal
import time

def descriptor(job_id,w,h,op='gray',user='alice'):
    return {'id':job_id,'width':w,'height':h,'operation':op,'user':user,'priority':'normal','seed':SEED}

def admission(run):
    rejection=ppm(385,259,pixels(385,259))
    s=Server(run,'admission',disk_mb=2,delay=400).start()
    primary=s.job(127,125)
    active=next(w for w in s.state()['workers'] if w['job']==primary['id'])
    os.kill(active['pid'],signal.SIGSTOP)
    deadline=time.monotonic()+1
    while time.monotonic()<deadline and not 'T'==open(f"/proc/{active['pid']}/status").read().split('State:')[1].strip()[0]:time.sleep(.01)
    before=s.state()['fs']
    for _ in range(5):
        code,response=s.request('POST','/api/jobs?op=gray&priority=normal','bob',rejection)
        check(code==507 and 'reservations' in response['error'],'job without output space was admitted')
    after=s.state()
    check(before['free']==after['fs']['free'] and before['inodes']==after['fs']['inodes'],'rejected jobs changed disk allocation')
    check([j['id'] for j in after['jobs']]==[primary['id']],'rejected job became visible')
    os.kill(active['pid'],signal.SIGCONT);s.wait({primary['id']});s.verify(primary)
    check(s.request('GET','/api/fs/check','admin')[1]['ok'],'admission fsck')
    dump(run.evidence/'admission.json',{'before':before,'after_rejections':after})
    s.stop();run.passed('five source-fit/output-unfit jobs rejected without changing allocation; existing paused job completes')

def enospc_stages(run):
    modes=[('source','/jobs/job_2/source.ppm',2,1),('tile','/jobs/job_2/tiles/tile_0.bin',2,1),
           ('metadata','/jobs/job_2/job.meta',0,2),('final','/jobs/job_2/final.bmp',2,1)]
    for name,path,after,occurrence in modes:
        env={'OSLAB_TEST_ALLOC_FAIL_PATH':path,'OSLAB_TEST_ALLOC_FAIL_AFTER':str(after),'OSLAB_TEST_ALLOC_FAIL_OCCURRENCE':str(occurrence)}
        s=Server(run,'enospc-'+name,delay=200,environment=env).start()
        primary=s.job(127,125)
        if name=='source':
            code,_=s.request('POST','/api/jobs?op=gray&priority=normal','bob',ppm(129,129,pixels(129,129)))
            check(code==507,'source allocation failure not reported')
        else:
            target=s.job(129,129,user='bob')
            deadline=time.monotonic()+20
            while time.monotonic()<deadline:
                state=s.state();j=next(j for j in state['jobs'] if j['id']==target['id'])
                if j['status']=='FAILED':break
                time.sleep(.02)
            check(j['status']=='FAILED','failed persistence stage marked successful')
        s.wait({primary['id']});s.verify(primary)
        state=s.state();xray=s.request('GET','/api/fs/xray','admin')[1];files={f['path'] for f in xray['files']}
        if name=='source':
            check(not any(p.startswith('/jobs/job_2') for p in files),'rejected source left orphan files')
            next_job=s.job(129,129,user='bob');check(next_job['id']==2,'failed submission advanced durable ID counter');s.wait({2});s.verify(next_job)
        else:
            check('/jobs/job_2/final.bmp' not in files,'failed job exposed final image')
            j=next(j for j in state['jobs'] if j['id']==2)
            for tile in j['tiles']:
                exists=f"/jobs/job_2/tiles/tile_{tile['id']}.bin" in files
                check(exists==(tile['state']=='COMPLETED'),'tile file and job checkpoint disagree after ENOSPC')
        check(state['fs']['cache_free']==0,'failed transaction retained cache entries for free blocks')
        check(s.request('GET','/api/fs/check','admin')[1]['ok'],'post-ENOSPC fsck')
        dump(run.evidence/f'enospc-{name}-state.json',s.state());s.stop()
        run.passed('HTTP '+name+' allocation failure: rollback, truthful job state, unaffected peer, fsck')

def invalid_results(run):
    program=ROOT/'tests/fault_worker.py';program.chmod(0o755)
    for mode in ('bad_crc','wrong_attempt','length','partial','duplicate','late'):
        env={'OSLAB_TEST_WORKER_PROGRAM':str(program),'OSLAB_TEST_WORKER_MODE':mode}
        s=Server(run,'invalid-'+mode,delay=0,environment=env).start()
        job=s.job(385,259)
        state=s.wait({job['id']})
        check(sum(t['retries'] for j in state['jobs'] for t in j['tiles'])>=1,'invalid reply was not rejected/retried')
        for j in state['jobs']:
            for tile in j['tiles']:check(sum(a['outcome']=='COMMITTED' for a in tile['attempts'])==1,'invalid/late reply changed contribution count')
        s.verify(job);check(s.request('GET','/api/fs/check','admin')[1]['ok'],'invalid-result fsck')
        dump(run.evidence/f'invalid-{mode}-state.json',state);s.stop();run.passed('server rejects '+mode+' result and finishes bit-exactly')

def first_dispatch_crash(run):
    s=Server(run,'dispatch-crash',delay=400).start();job=s.job(385,259)
    before=s.state();j=before['jobs'][0];check(j['done']==0,'crash probe already committed')
    old={a['id'] for t in j['tiles'] for a in t['attempts']};check(old,'no dispatch observed')
    s.stop(crash=True);s.start();state=s.wait({job['id']})
    new={a['id'] for t in state['jobs'][0]['tiles'] for a in t['attempts']}
    check(not old.intersection(new),'uncheckpointed attempt ID reused after crash')
    s.verify(job);dump(run.evidence/'dispatch-crash.json',{'before':before,'after':state});s.stop()
    run.passed('crash before first result resumes job with a fresh durable attempt epoch')

def performance(run):
    body=ppm(3840,2160,pixels(3840,2160));rows=[]
    for engine in ('socket','shm'):
        for repeat in range(3):
            s=Server(run,f'performance-{engine}-{repeat}',ipc=engine,delay=0).start()
            before=s.state()['fs'];start=time.monotonic()
            code,response=s.request('POST','/api/jobs?op=gray&priority=normal','alice',body);check(code==201,str(response))
            state=s.wait({response['job']});elapsed=(time.monotonic()-start)*1000;after=state['fs']
            delta={k:after[k]-before[k] for k in ('transactions','journal_records','sync_calls')}
            tiles=state['jobs'][0]['total'];check(delta['transactions']<=tiles+5,'dispatch/per-tile extra checkpoint transactions returned')
            check(delta['journal_records']<10*delta['transactions'],'journal still writes the full metadata table')
            code,actual=s.request('GET','/api/result?job=1','alice',raw=True);check(code==200,'4K download')
            digest=hashlib.sha256(actual).hexdigest()
            check(digest=='1c75d4013b5f54ce51f24b395543ce867a43b272bca7feeb29263646f7038eca','4K result changed')
            rows.append({'ipc':engine,'repeat':repeat,'submit_to_completion_ms':elapsed,'server_job_ms':state['jobs'][0]['duration_ms'],
                **delta,'mean_journal_records':delta['journal_records']/delta['transactions'],'sha256':digest})
            s.stop();run.log(f'MEASURE {engine} {repeat}: {elapsed:.1f}ms {delta}')
    dump(run.evidence/'performance.json',{'width':3840,'height':2160,'operation':'gray','workers':4,'cache_blocks':16,'demo_delay_ms':0,'input_generated_before_timer':True,'samples':rows})
    run.passed('4K full path: sparse journal, one tile/checkpoint transaction, six exact output hashes')

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--performance-only',action='store_true');parser.add_argument('--skip-performance',action='store_true');args=parser.parse_args()
    run=Run('boundary-patches');ok=False
    try:
        if not args.performance_only:admission(run);enospc_stages(run);invalid_results(run);first_dispatch_crash(run)
        if not args.skip_performance:performance(run)
        ok=True
    finally:run.finish(ok)

if __name__=='__main__':main()
