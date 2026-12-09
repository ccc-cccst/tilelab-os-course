#!/usr/bin/env python3
"""Current-version lifecycle, service failure, codecs and group-commit gates."""
import argparse,ctypes,hashlib,os,shutil,struct,subprocess,time,traceback,zlib
from run import Run,Server,ROOT,check,dump,ppm,pixels,bmp,reference

def driver(run,mode,path,cap=64,point=None):
    cmd=[str(ROOT/'build/fs_lifecycle'),mode,str(path),str(cap)]
    env={**os.environ,**({'OSLAB_CRASH_AT':point} if point else {})}
    result=subprocess.run(cmd,cwd=ROOT,env=env,capture_output=True,text=True,timeout=20)
    check(result.returncode==(90 if point else 0),f'{mode} {point}: {result.stdout} {result.stderr}')
    return result.stdout

def storage(run):
    points=['before_data_flush','after_data_flush','journal_records','journal_committed','home_first','home_half','home_applied','journal_cleared']
    rows=[]
    for cap in (0,1,64):
        for point in ['format_intent','format_sized',*points]:
            path=run.temp/'format.img';path.unlink(missing_ok=True)
            driver(run,'empty',path,cap,point);driver(run,'empty',path,cap)
            rows.append({'operation':'format','cache':cap,'cut':point,'pass':True})
        base=run.temp/'base.img';base.unlink(missing_ok=True);driver(run,'init',base,cap)
        for mode in ('delete','group'):
            for i,point in enumerate(points):
                path=run.temp/'cut.img';shutil.copyfile(base,path);driver(run,mode,path,cap,point)
                actual=driver(run,'verify',path,cap);expected=('deleted' if mode=='delete' else 'new') if i>=3 else 'old'
                check(actual==expected,'partial tree deletion or partial grouped write')
                rows.append({'operation':mode,'cache':cap,'cut':point,'result':actual,'pass':True})
        full=run.temp/'full.img';shutil.copyfile(ROOT/'tests/fixtures/full-v2.img',full)
        driver(run,'full-delete',full,cap)
    damaged=run.temp/'damaged.img';damaged.write_bytes(bytes([37])*2097152);sha=hashlib.sha256(damaged.read_bytes()).hexdigest()
    result=subprocess.run([str(ROOT/'build/fs_lifecycle'),'empty',str(damaged),'0'],capture_output=True)
    check(result.returncode!=0 and hashlib.sha256(damaged.read_bytes()).hexdigest()==sha,'corrupt existing image was reformatted')
    dump(run.evidence/'storage-lifecycle.json',rows)
    run.passed('78 format/group/delete crash windows; full-disk tree deletion cache=0/1/64; corrupted images preserved')

def services(run):
    for ipc in ('socket','shm'):
        s=Server(run,'delete-'+ipc,ipc=ipc,delay=100).start();before=s.state()['fs']
        j=s.job(129,129);check(s.request('POST',f'/api/jobs/delete?job={j["id"]}','alice',b'')[0]==409,'running job deleted')
        s.wait({j['id']});s.verify(j)
        check(s.request('POST',f'/api/jobs/delete?job={j["id"]}','bob',b'')[0]==403,'cross-user deletion')
        check(s.request('POST',f'/api/jobs/delete?job={j["id"]}','alice',b'')[0]==200,'owner deletion failed')
        check(not s.state()['jobs'] and s.state()['fs']['free']==before['free'],'deletion did not restore allocation')
        s.stop();s.start();check(not s.state()['jobs'],'deleted job recovered')
        next_job=s.job(127,125,user='bob');check(next_job['id']>j['id'],'deleted job ID reused')
        s.wait({next_job['id']});check(s.request('POST',f'/api/jobs/delete?job={next_job["id"]}','admin',b'')[0]==200,'admin delete failed');s.stop()
    control=run.temp/'sync-fault';preload=str(ROOT/'build/service_fault.so')
    if os.environ.get('OSLAB_BIN','').endswith('-asan'):
        preload=subprocess.check_output(['g++','-print-file-name=libasan.so'],text=True).strip()+':'+preload
    s=Server(run,'health-failure',environment={'LD_PRELOAD':preload,'OSLAB_TEST_SYNC_FAULT_FILE':str(control)}).start()
    j=s.job(127,125);s.wait({j['id']});control.touch()
    check(s.request('POST','/api/backup','admin',b'')[0]==500,'fault did not reach persistence')
    # backup's preliminary fs.sync fails before a transaction; arm a mutating transaction.
    control.touch();s.request('POST','/api/jobs','alice',ppm(127,125,pixels(127,125)))
    code,health=s.request('GET','/api/health');check(code==503 and not health['ready'] and health['needs_remount'],'unhealthy readiness')
    check(s.state()['fs']['needs_remount'],'diagnostic state unavailable')
    for method,path in [('GET','/api/result?job=1'),('POST','/api/jobs/delete?job=1'),('POST','/api/restore')]:
        check(s.request(method,path,'admin',b'' if method=='POST' else None,raw=True)[0]==503,'poisoned service operation allowed')
    dump(run.evidence/'health-failure.json',{'health':health,'state':s.state()});s.stop();s.start();s.verify(j);s.stop()
    run.passed('dual-IPC owner/admin deletion, active-job rejection, free space/ID persistence; real EIO readiness 503 and recovery')

def png(width,height,rgb):
    def chunk(tag,data):return struct.pack('>I',len(data))+tag+data+struct.pack('>I',zlib.crc32(tag+data))
    raw=b''.join(b'\0'+rgb[y*width*3:(y+1)*width*3] for y in range(height))
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',width,height,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(raw))+chunk(b'IEND',b'')

def codecs(run):
    s=Server(run,'native-codecs').start();w,h=129,131;rgb=pixels(w,h)
    for name,body,expected in [('png',png(w,h,rgb),bmp(w,h,reference(w,h,rgb,'invert'))),
        ('jpeg',(ROOT/'tests/fixtures/constant-gray.jpg').read_bytes(),bmp(33,31,bytes([168])*(33*31*3)))]:
        (run.evidence/(name+'-input.'+name)).write_bytes(body)
        code,r=s.request('POST','/api/jobs?op=invert','alice',body);check(code==201,'native '+name+' rejected');s.wait({r['job']})
        code,actual=s.request('GET',f'/api/result?job={r["job"]}','alice',raw=True)
        check(code==200 and actual==expected,'native '+name+' output differs from independent fixture')
        (run.evidence/(name+'.actual.bmp')).write_bytes(actual);(run.evidence/(name+'.reference.bmp')).write_bytes(expected)
    check(s.request('POST','/api/jobs','alice',b'\x89PNG\r\n\x1a\ninvalid')[0]==400,'malformed PNG accepted');s.stop()
    run.passed('native PNG/JPEG HTTP upload, independent exact pixels, malformed input rejection')

def performance(run):
    body=ppm(3840,2160,pixels(3840,2160));rows=[]
    for mode in ('socket','shm'):
        for group in (1,4):
            for repeat in range(3):
                s=Server(run,f'perf-{mode}-{group}-{repeat}',ipc=mode,group_tiles=group).start();before=s.state()['fs'];start=time.monotonic()
                code,r=s.request('POST','/api/jobs?op=gray','alice',body);check(code==201,'4K admission');state=s.wait({r['job']});elapsed=(time.monotonic()-start)*1000
                actual=s.request('GET',f'/api/result?job={r["job"]}','alice',raw=True)[1]
                check(hashlib.sha256(actual).hexdigest()=='1c75d4013b5f54ce51f24b395543ce867a43b272bca7feeb29263646f7038eca','4K output mismatch')
                row={'ipc':mode,'group':group,'repeat':repeat,'elapsed_ms':elapsed,'max_batch':state['max_result_batch'],**{k:state['fs'][k]-before[k] for k in ('transactions','journal_records','sync_calls')}}
                if group==1:check(row['transactions']==514 and row['max_batch']==1,'single-tile control was grouped')
                if group==4:check(row['transactions']<300 and row['max_batch']>=2,'results were not grouped')
                rows.append(row);dump(run.evidence/'group-performance.json',rows);run.log(str(row));s.stop()
    run.passed('12 controlled 4K samples: group=1/4, socket/shm, three repeats; exact SHA and reduced barriers')

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--performance-only',action='store_true');args=parser.parse_args()
    check(ctypes.CDLL(None).prctl(36,1,0,0,0)==0,'subreaper setup');run=Run('improvements');ok=False
    try:
        if not args.performance_only:storage(run);services(run);codecs(run)
        if not os.environ.get('OSLAB_BIN','').endswith('-asan'):performance(run)
        ok=True
    except BaseException:(run.evidence/'failure.log').write_text(traceback.format_exc());raise
    finally:run.finish(ok)
if __name__=='__main__':main()
