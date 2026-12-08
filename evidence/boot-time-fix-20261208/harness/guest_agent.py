#!/usr/bin/python3
import ctypes,hashlib,http.client,json,mmap,os,signal,subprocess,sys,time,traceback,urllib.parse
from pathlib import Path
sys.dont_write_bytecode=True
SERVER=None;TOKENS={};RAW=None;RAWBUF=None
def emit(v):print('@@LAB@@'+json.dumps(v,separators=(',',':')),flush=True)
def request(method,path,user=None,body=None):
    c=http.client.HTTPConnection('127.0.0.1',8080,timeout=10)
    try:
        c.request(method,path,body=body,headers={'Authorization':'Bearer '+TOKENS[user]} if user else {})
        r=c.getresponse();b=r.read();return r.status,b
    finally:c.close()
def state():
    code,b=request('GET','/api/state','admin');assert code==200,b;return json.loads(b)
def start(arg):
    global SERVER,TOKENS
    cmd=['/lab/oslab','--disk','/disk/disk.img','--disk-mb','32','--web','/lab/web','--port','8080','--workers','4','--ipc',arg.get('ipc','socket'),'--cache',str(arg.get('cache',64)),'--delay',str(arg.get('delay',300)),'--timeout','3000','--speculative']
    with open('/tmp/server.log','wb') as log:SERVER=subprocess.Popen(cmd,stdout=log,stderr=subprocess.STDOUT)
    for _ in range(200):
        assert SERVER.poll() is None,Path('/tmp/server.log').read_text()
        try:
            if request('GET','/api/health')[0]==200:break
        except (OSError,http.client.HTTPException):pass
        time.sleep(.02)
    else:raise RuntimeError('server readiness timeout: '+Path('/tmp/server.log').read_text())
    TOKENS={}
    for user in ('alice','bob','admin'):
        code,b=request('POST','/api/login',body=urllib.parse.urlencode({'user':user,'password':user+'123'}).encode());assert code==200,b;TOKENS[user]=json.loads(b)['token']
    return {'started_pid':SERVER.pid,'command':cmd,'state':state()}
def stop():
    global SERVER
    if SERVER and SERVER.poll() is None:
        SERVER.send_signal(signal.SIGTERM);assert SERVER.wait(timeout=15)==0
    return {'stopped':True}
def execute(arg):
    global RAW,RAWBUF
    op=arg['op']
    if op=='info':return {'boot_id':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),'kernel':os.uname().release,'uptime':float(Path('/proc/uptime').read_text().split()[0]),'unix_ms':int(time.time()*1000),'monotonic_ms':int(time.monotonic()*1000),'binary_sha256':hashlib.sha256(Path('/lab/oslab').read_bytes()).hexdigest()}
    if op=='start':return start(arg)
    if op=='stop':return stop()
    if op=='state':return state()
    if op=='job':
        f=arg['fixture'];body=Path('/lab/fixtures/'+f+'.ppm').read_bytes();code,b=request('POST','/api/jobs?op='+arg.get('operation','gray')+'&priority='+arg.get('priority','normal'),arg.get('user','alice'),body)
        assert code==201,(code,b);return json.loads(b)
    if op=='verify':
        ids=set(arg['jobs']);deadline=time.monotonic()+40
        while time.monotonic()<deadline:
            s=state();jobs=[j for j in s['jobs'] if j['id'] in ids]
            assert not any(j['status']=='FAILED' for j in jobs),jobs
            if len(jobs)==len(ids) and all(j['status']=='COMPLETED' for j in jobs):break
            time.sleep(.03)
        else:raise RuntimeError('guest completion timeout')
        verified=[]
        for spec in arg['references']:
            code,b=request('GET',f"/api/result?job={spec['job']}",spec.get('user','alice'));expected=Path('/lab/fixtures/'+spec['fixture']+'.'+spec.get('operation','gray')+'.bmp').read_bytes()
            assert code==200 and b==expected,('guest image mismatch',spec,code)
            j=next(x for x in jobs if x['id']==spec['job']);assert all(sum(a['outcome']=='COMMITTED' for a in t['attempts'])==1 for t in j['tiles']),j
            verified.append({'job':spec['job'],'sha256':hashlib.sha256(b).hexdigest(),'max_pixel_diff':0,'submitted':j['submitted'],'completed':j['completed'],'attempts':[a for t in j['tiles'] for a in t['attempts']]})
        code,b=request('GET','/api/fs/check','admin');assert code==200 and json.loads(b)['ok']
        return {'verified':verified,'state':s,'fsck':json.loads(b)}
    if op=='prepare_fs':
        path='/disk/fs.img'
        if Path(path).exists():Path(path).unlink()
        if arg.get('fixture')=='full':
            import shutil;shutil.copyfile('/lab/fixtures/legacy-full.img',path)
        else:subprocess.run(['/lab/fs_driver','init',path,str(arg.get('cache',64))],check=True,stdout=subprocess.PIPE)
        with open(path,'rb') as f:os.fsync(f.fileno())
        fd=os.open('/disk',os.O_RDONLY|os.O_DIRECTORY);os.fsync(fd);os.close(fd)
        return {'prepared':True}
    if op=='fs_cut':
        env={**os.environ,'OSLAB_CRASH_AT':arg['point'],'LD_PRELOAD':'/lab/power_hook.so'}
        if arg.get('force_writeback'):env['OSLAB_FORCE_WRITEBACK']='1'
        p=subprocess.Popen(['/lab/fs_driver',arg.get('operation','batch'),'/disk/fs.img',str(arg.get('cache',64))],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        out,err=p.communicate(timeout=60);raise RuntimeError(('cut hook did not suspend',p.returncode,out.decode(),err.decode()))
    if op=='fs_verify':
        p=subprocess.run(['/lab/fs_driver',arg.get('mode','verify'),'/disk/fs.img',str(arg.get('cache',64))],capture_output=True,text=True);assert p.returncode==0,(p.stdout,p.stderr);return json.loads(p.stdout)
    if op=='raw':
        if RAW is None:RAW=os.open('/dev/vda',os.O_RDWR|os.O_DIRECT);RAWBUF=mmap.mmap(-1,4096)
        RAWBUF[:]=bytes([arg['byte']])*4096;os.pwrite(RAW,RAWBUF,127*1024*1024)
        if arg.get('sync'):os.fsync(RAW)
        return {'raw_written':arg['byte'],'sync':bool(arg.get('sync'))}
    if op=='raw_read':
        fd=os.open('/dev/vda',os.O_RDONLY);b=os.pread(fd,4096,127*1024*1024);os.close(fd);return {'sha256':hashlib.sha256(b).hexdigest(),'first_byte':b[0],'uniform':len(set(b))==1}
    if op=='sync':os.sync();return {'synced':True}
    if op=='sleep':time.sleep(arg['seconds']);return {'slept':arg['seconds']}
    if op=='poweroff':stop();os.sync();emit({'powering_off':True});subprocess.run(['/bin/busybox','poweroff','-f']);return {}
    raise ValueError(op)
emit({'ready':True,**execute({'op':'info'})})
for line in sys.stdin:
    try:
        arg=json.loads(line);value=execute(arg);emit({'id':arg.get('id'),'ok':True,'result':value})
    except BaseException as error:emit({'id':arg.get('id') if 'arg' in globals() else None,'ok':False,'error':str(error),'traceback':traceback.format_exc()})
