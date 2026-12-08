#!/usr/bin/env python3
"""A >=3600s real-time run per IPC. Never restarts the server to hide degradation."""
import concurrent.futures,ctypes,datetime,gzip,hashlib,json,os,signal,subprocess,sys,time,traceback
from pathlib import Path
sys.dont_write_bytecode=True
ROOT=Path(__file__).resolve().parents[1];SNAP=ROOT/'snapshot';ART=ROOT/'artifacts'
os.environ['OSLAB_BIN']=str(SNAP/'build/oslab');sys.path.insert(0,str(SNAP/'tests'));import run as o
ctypes.CDLL(None).prctl(36,1,0,0,0)
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8')
def stamp():return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat()
def sha(b):return hashlib.sha256(b).hexdigest()
def stats(s):
    p=Path(f'/proc/{s.proc.pid}');v={x.split(':',1)[0]:x.split(':',1)[1].strip() for x in (p/'status').read_text().splitlines() if ':' in x}
    return {'server_pid':s.proc.pid,'fd_count':len(list((p/'fd').iterdir())),'rss_kib':int(v['VmRSS'].split()[0]),'kernel_children':[int(x) for x in (p/'task'/str(s.proc.pid)/'children').read_text().split()]}
def freeze(s):
    for _ in range(50):
        before=s.state();busy=[w for w in before['workers'] if w['state']=='BUSY']
        if not busy:time.sleep(.002);continue
        w=busy[0];pid=w['pid']
        try:
            os.kill(pid,signal.SIGSTOP)
            for _ in range(50):
                if (Path(f'/proc/{pid}/status').read_text().split('State:')[1].split()[0])=='T':break
                time.sleep(.001)
            now=s.state();same=next((x for x in now['workers'] if x==w),None)
            if same:return w
            os.kill(pid,signal.SIGCONT)
        except ProcessLookupError:pass
    raise AssertionError('cannot confirm live attempt for injection')
def run(ipc,seconds):
    run=o.Run('supplement-soak-'+ipc);s=o.Server(run,name=ipc,ipc=ipc,delay=100,timeout=1800,speculative=True)
    result={'ipc':ipc,'required_seconds':seconds,'started':stamp(),'pass':False,'evidence':str(run.evidence),'workload':'four concurrent users/jobs, three operators, fixed independently computed fixtures, backup/restore every eight batches, alternating confirmed SIGKILL and watchdog/SIGSTOP about every sixty seconds'}
    completed=0;rounds=0;restores=0;faults=[];samples=[];executed=False
    fixtures=[];asset=run.evidence/'fixtures';asset.mkdir()
    try:
        for i in range(12):
            w,h=((257,259),(385,259),(259,257),(129,257))[i%4];op=('gray','invert','blur')[i%3];seed=20261208+i
            rgb=o.pixels(w,h,seed);body=o.ppm(w,h,rgb);expected=o.bmp(w,h,o.reference(w,h,rgb,op));key=f'{i}-{op}-{w}x{h}'
            (asset/(key+'.ppm')).write_bytes(body);(asset/(key+'.reference.bmp')).write_bytes(expected)
            fixtures.append({'id':i,'width':w,'height':h,'operation':op,'seed':seed,'body':body,'expected':expected,'sha256':sha(expected),'key':key})
        save(asset/'manifest.json',[{k:v for k,v in f.items() if k not in ('body','expected')} for f in fixtures])
        s.start();initial_pid=s.proc.pid;initial=stats(s);assert s.request('POST','/api/backup','admin',b'')[0]==200
        start=time.monotonic();next_fault=start+60
        with (run.evidence/'jobs.jsonl').open('w') as joblog,gzip.open(run.evidence/'batch-states.jsonl.gz','wt',encoding='utf-8') as states:
            while time.monotonic()-start<seconds:
                chosen=[fixtures[(rounds*4+i)%12] for i in range(4)]
                def submit(item):
                    i,f=item;user=('alice','bob','admin','alice')[i];priority='high' if i==1 else 'normal'
                    code,r=s.request('POST',f"/api/jobs?op={f['operation']}&priority={priority}",user,f['body']);assert code==201,(code,r)
                    return {'id':r['job'],'user':user,'fixture':f,'priority':priority}
                batch_start=time.monotonic()
                with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:jobs=list(pool.map(submit,enumerate(chosen)))
                injected=None
                if time.monotonic()>=next_fault:
                    w=freeze(s);kind='SIGKILL' if len(faults)%2==0 else 'SIGSTOP_WATCHDOG'
                    if kind=='SIGKILL':os.kill(w['pid'],signal.SIGKILL)
                    injected={'kind':kind,'before':w,'seconds':time.monotonic()-start,'confirmed_kernel_stop':True}
                    next_fault+=60
                state=s.wait({j['id'] for j in jobs},timeout=30)
                assert s.proc.pid==initial_pid and s.proc.poll() is None,'server restarted or exited'
                for j in jobs:
                    f=j['fixture'];code,actual=s.request('GET',f"/api/result?job={j['id']}",j['user'],raw=True)
                    if code!=200 or actual!=f['expected']:
                        (run.evidence/f"mismatch-round{rounds}-job{j['id']}.bmp").write_bytes(actual);raise AssertionError('independent image mismatch')
                    record=next(x for x in state['jobs'] if x['id']==j['id'])
                    assert all(sum(a['outcome']=='COMMITTED' for a in t['attempts'])==1 for t in record['tiles']),'commit history mismatch'
                    joblog.write(json.dumps({'round':rounds,'job':j['id'],'fixture':f['key'],'owner':j['user'],'priority':j['priority'],'sha256':sha(actual),'reference_sha256':f['sha256'],'match':True,'max_pixel_diff':0,'done':record['done'],'total':record['total'],'latency_ms':(time.monotonic()-batch_start)*1000,'elapsed_seconds':time.monotonic()-start})+'\n');completed+=1
                    sample_path=asset/(f['key']+'.actual.bmp')
                    if not sample_path.exists():sample_path.write_bytes(actual)
                if injected:
                    w=injected['before'];ev=[e for e in state['events'] if e['pid']==w['pid'] and e['job']==w['job'] and e['tile']==w['tile'] and e['attempt']==w['attempt'] and e['action'].startswith('WORKER_EXIT_')]
                    assert ev and not Path(f"/proc/{w['pid']}").exists(),('fault recovery not observed',injected)
                    injected['exit_events']=ev;faults.append(injected);save(run.evidence/'faults.json',faults)
                sample=stats(s);sample.update({'elapsed_seconds':time.monotonic()-start,'completed_jobs':completed,'rounds':rounds+1,'restores':restores,'faults':len(faults),'free_blocks':state['fs']['free']})
                assert sample['fd_count']<=initial['fd_count']+2,('fd accumulation',initial,sample)
                assert len(sample['kernel_children'])==4
                states.write(json.dumps({'round':rounds,'state':state,'resources':sample})+'\n')
                samples.append(sample);rounds+=1
                if rounds%8==0:
                    assert s.request('GET','/api/fs/check','admin')[1]['ok']
                    assert s.request('POST','/api/restore','admin',b'')[0]==200
                    assert not s.assert_pool_stable()['jobs'];restores+=1
                if rounds%10==0 or injected:
                    joblog.flush();states.flush();save(run.evidence/'resources.json',samples)
                    save(ART/(ipc+'-soak-progress.json'),{'status':'RUNNING','updated':stamp(),**sample,'evidence':str(run.evidence)})
                    print(json.dumps({'ipc':ipc,**sample}),flush=True)
        elapsed=time.monotonic()-start;assert elapsed>=seconds
        final=s.assert_pool_stable();assert s.request('GET','/api/fs/check','admin')[1]['ok'];save(run.evidence/'final-state.json',final);save(run.evidence/'resources.json',samples)
        result.update({'pass':True,'elapsed_seconds':elapsed,'same_server_pid':initial_pid,'server_restarts':0,'jobs_verified':completed,'rounds':rounds,'backup_restores':restores,'confirmed_faults':len(faults),'initial_resources':initial,'final_resources':samples[-1],'rss_peak_kib':max(x['rss_kib'] for x in samples),'finished':stamp()});executed=True
    except BaseException as e:
        result.update({'error':str(e),'traceback':traceback.format_exc(),'jobs_verified':completed,'rounds':rounds,'backup_restores':restores,'confirmed_faults':len(faults),'finished':stamp()})
        if s.disk.exists():
            import shutil
            with s.disk.open('rb') as inp,gzip.open(run.evidence/'failure-disk.img.gz','wb',compresslevel=3) as out:shutil.copyfileobj(inp,out)
        executed=True
    finally:
        save(ART/(ipc+'-soak-results.json'),result);run.manifest['acceptance_verdict']='PASS' if result['pass'] else 'FAIL';run.finish(executed)
    print(json.dumps(result),flush=True)
if __name__=='__main__':run(sys.argv[1],int(sys.argv[2]) if len(sys.argv)>2 else 3600)
