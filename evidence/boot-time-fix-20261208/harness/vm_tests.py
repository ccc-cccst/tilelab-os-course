#!/usr/bin/env python3
import hashlib,json,os,queue,shutil,signal,subprocess,sys,threading,time,traceback,gzip
from pathlib import Path
sys.dont_write_bytecode=True
from nbd_cache import Device
ROOT=Path(__file__).resolve().parents[1];ART=ROOT/'artifacts';HAR=ROOT/'harness';ENV=json.loads((ART/'vm-environment.json').read_text());CACHE=Path(ENV['owned_temp']);EVID=ART/'vm';EVID.mkdir(exist_ok=True)
RESULTS=[]
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2))
def result(case,ok,details):
    RESULTS.append({'case':case,'pass':bool(ok),'details':details});save(ART/(sys.argv[1]+'-results.json'),RESULTS);print(('PASS ' if ok else 'FAIL ')+case,flush=True)
class VM:
    def __init__(self,folder,backing,kernel=0,name='boot'):
        self.folder=folder;folder.mkdir(parents=True,exist_ok=True);self.name=name;self.backing=backing;self.inbox=queue.Queue();self.serial_time=None;self.command_id=0
        socket=CACHE/('nbd-'+str(os.getpid())+'-'+str(time.monotonic_ns()%1000000000))
        self.device=Device(backing,socket,folder/(name+'-device.jsonl'))
        tools=CACHE/'tools';bios=next((tools/'usr/share/seabios').glob('bios-256k.bin'))
        cmd=[ENV['qemu'],'-machine','pc,accel=kvm','-cpu','host','-smp','2','-m','768','-nodefaults','-no-reboot','-display','none','-monitor','none','-serial','stdio','-L',str(tools/'usr/share/qemu'),'-bios',str(bios),'-kernel',ENV['kernels'][kernel]['vmlinuz'],'-initrd',ENV['initramfs'],'-append','console=ttyS0 rdinit=/init panic=-1 loglevel=3','-drive',f'file=nbd:unix:{socket},format=raw,if=none,id=lab,cache=writeback','-device','virtio-blk-pci,drive=lab,write-cache=on,logical_block_size=512,physical_block_size=4096']
        save(folder/(name+'-command.json'),{'argv':cmd,'env':{'LD_LIBRARY_PATH':ENV['library_path']},'backing':str(backing)})
        self.process=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',bufsize=1,env={**os.environ,'LD_LIBRARY_PATH':ENV['library_path']})
        save(folder/(name+'-pid.json'),{'pid':self.process.pid,'started_monotonic_ns':time.monotonic_ns(),'executable':ENV['qemu']})
        self.closed=False;self.reader=threading.Thread(target=self.read,daemon=True);self.reader.start()
        try:self.info=self.wait_ready();save(folder/(name+'-boot.json'),self.info)
        except BaseException:self.close();raise
    def read(self):
        with (self.folder/(self.name+'-serial.log')).open('w') as log:
            for line in self.process.stdout:
                log.write(line);log.flush()
                if '@@LAB@@' in line:
                    try:self.inbox.put(('reply',json.loads(line.split('@@LAB@@',1)[1])))
                    except ValueError:pass
                elif '@@CUT@@' in line:self.serial_time=time.monotonic_ns();self.inbox.put(('cut',line.strip()))
        self.inbox.put(('eof',self.process.poll()))
    def event(self,limit):
        try:return self.inbox.get(timeout=max(.01,limit))
        except queue.Empty:raise TimeoutError('guest response deadline')
    def wait_ready(self):
        deadline=time.monotonic()+60
        while time.monotonic()<deadline:
            typ,data=self.event(deadline-time.monotonic())
            if typ=='reply' and data.get('ready'):
                assert data['binary_sha256']==ENV['guest_binary_sha256'];return data
            if typ=='eof':raise RuntimeError('guest exited before ready: '+(self.folder/(self.name+'-serial.log')).read_text()[-5000:])
        raise TimeoutError('guest boot')
    def send(self,**arg):
        self.command_id+=1;arg['id']=self.command_id;self.process.stdin.write(json.dumps(arg)+'\n');self.process.stdin.flush();return self.command_id
    def command(self,timeout=60,**arg):
        ident=self.send(**arg);deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            typ,data=self.event(deadline-time.monotonic())
            if typ=='reply' and data.get('id')==ident:
                if not data['ok']:raise AssertionError(data)
                return data['result']
            if typ=='eof':raise RuntimeError('guest exited during command')
        raise TimeoutError(arg)
    def wait_cut(self,point):
        deadline=time.monotonic()+60
        while time.monotonic()<deadline:
            typ,data=self.event(deadline-time.monotonic())
            if typ=='cut':assert data.endswith(point),data;return data
            if typ=='reply' and data.get('ok') is False:raise AssertionError(data)
            if typ=='eof':raise RuntimeError('guest exited without cut marker')
        raise TimeoutError(point)
    def abrupt(self,policy='drop'):
        os.kill(self.process.pid,signal.SIGSTOP)
        for _ in range(200):
            if Path(f'/proc/{self.process.pid}/status').read_text().split('State:')[1].split()[0]=='T':break
            time.sleep(.001)
        else:raise RuntimeError('QEMU did not freeze')
        stopped=time.monotonic_ns();summary=self.device.cut(policy);self.process.kill();self.process.wait(timeout=10);self.reader.join(5);self.device.close();self.closed=True
        summary.update({'qemu_exit':self.process.returncode,'guest_RAM_discarded':True,'normal_shutdown':False,'cut_marker_to_guest_freeze_ns':None if self.serial_time is None else stopped-self.serial_time});save(self.folder/(self.name+'-cut.json'),summary);return summary
    def graceful(self):
        self.send(op='poweroff');code=self.process.wait(timeout=20);self.reader.join(5);assert code==0,code
        summary=self.device.cut('drop');self.device.close();self.closed=True
        assert summary['pending_sectors_before_cut']==0,summary
        save(self.folder/(self.name+'-graceful.json'),summary);return summary
    def close(self):
        if not self.closed:
            if self.process.poll() is None:self.abrupt('drop')
            else:self.reader.join(5);self.device.close();self.closed=True
def backing(name):
    path=CACHE/(name+'.img');shutil.copyfile(ENV['base_ext4'],path);return path
def failure(folder,path,error):
    save(folder/'failure.json',{'error':str(error),'traceback':traceback.format_exc()})
    with path.open('rb') as inp,gzip.open(folder/'failure-device.img.gz','wb',compresslevel=3) as out:shutil.copyfileobj(inp,out,1024*1024)
def remove(path):
    assert path.resolve().is_relative_to(CACHE.resolve()) and path.parent==CACHE and not path.is_symlink();path.unlink()
def smoke():
    folder=EVID/'smoke';path=backing('smoke');vm=None
    try:
        vm=VM(folder,path);print(json.dumps(vm.info),flush=True);vm.command(op='start',ipc='socket');j=vm.command(op='job',fixture='small');v=vm.command(op='verify',jobs=[j['job']],references=[{'job':j['job'],'fixture':'small'}]);save(folder/'verified.json',v);vm.graceful();result('smoke',True,vm.info)
    except BaseException as e:
        if vm:vm.close()
        failure(folder,path,e);result('smoke',False,{'error':str(e)})
    finally:
        if vm:vm.close()
        remove(path)
def controls():
    for synced in (False,True):
        name='control-'+('synced' if synced else 'volatile');folder=EVID/name;path=backing(name);vm=None
        try:
            vm=VM(folder,path,name='before');vm.command(op='raw',byte=17,sync=True);vm.command(op='raw',byte=34,sync=synced);cut=vm.abrupt('drop')
            assert cut['counts'].get('FLUSH_DURABLE',0)+cut['counts'].get('FUA_DURABLE',0)>0
            if not synced:assert cut['sectors_discarded']>=8,cut
            vm=VM(folder,path,kernel=1,name='after');raw=vm.command(op='raw_read');expected=34 if synced else 17
            assert raw['uniform'] and raw['first_byte']==expected,(cut,raw)
            vm.graceful();result(name,True,{'cut':cut,'after':raw})
        except BaseException as e:
            if vm:vm.close()
            failure(folder,path,e);result(name,False,{'error':str(e)})
        finally:
            if vm:vm.close()
            remove(path)
def expected(operation,cache):
    path=CACHE/'expected-fs.img';mode='legacyverify' if operation=='fullremove' else 'verify'
    if operation=='fullremove':shutil.copyfile(ROOT/'fixtures/legacy-full.img',path)
    else:subprocess.run([str(HAR/'fs_driver'),'init',str(path),str(cache)],check=True,capture_output=True)
    def invoke(op):
        p=subprocess.run([str(HAR/'fs_driver'),op,str(path),str(cache)],capture_output=True,text=True);assert p.returncode==0,p.stdout;return json.loads(p.stdout)
    old=invoke(mode);invoke(operation);new=invoke(mode);path.unlink();return old,new
def filesystem(force_writeback=False):
    points=('before_data_flush','after_data_flush','journal_records','journal_committed','home_first','home_half','home_applied','journal_cleared')
    for operation,caches in (('batch',(0,64)),('fullremove',(64,))):
        for cache in caches:
            old,new=expected(operation,cache)
            for policy in ('drop','subset'):
                for index,point in enumerate(points):
                    name=('writeback-' if force_writeback else '')+f'{operation}-{cache}-{policy}-{point}';folder=EVID/name;path=backing('fs-case');vm=None
                    try:
                        vm=VM(folder,path,name='before');vm.command(op='prepare_fs',cache=cache,fixture='full' if operation=='fullremove' else 'normal')
                        assert vm.command(op='fs_verify',cache=cache,mode='legacyverify' if operation=='fullremove' else 'verify')==old
                        vm.send(op='fs_cut',point=point,operation=operation,cache=cache,force_writeback=force_writeback);vm.wait_cut(point);before=vm.info;cut=vm.abrupt(policy)
                        vm=VM(folder,path,kernel=1,name='after');actual=vm.command(op='fs_verify',cache=cache,mode='legacyverify' if operation=='fullremove' else 'verify')
                        want=new if index>=3 else old;assert actual==want,(actual,want)
                        assert before['boot_id']!=vm.info['boot_id'] and before['kernel']!=vm.info['kernel']
                        save(folder/'recovered.json',actual);vm.graceful();result(name,True,{'point':point,'force_kernel_writeback_without_flush':force_writeback,'cut':cut,'expected':want,'actual':actual,'before_boot':before,'after_boot':vm.info})
                    except BaseException as e:
                        if vm:vm.close()
                        failure(folder,path,e);result(name,False,{'error':str(e)})
                    finally:
                        if vm:vm.close()
                        remove(path)
def reboots(after_kernel=1,kinds=('graceful','powercut'),prefix=''):
    for ipc in ('socket','shm'):
        for kind in kinds:
            name=prefix+f'reboot-{ipc}-{kind}';folder=EVID/name;path=backing(name);vm=None
            try:
                vm=VM(folder,path,name='before');vm.command(op='start',ipc=ipc,delay=400);base=vm.command(op='job',fixture='small');refs=[{'job':base['job'],'fixture':'small'}];vm.command(op='verify',jobs=[base['job']],references=refs)
                vm.command(op='sleep',seconds=12);target=vm.command(op='job',fixture='odd',operation='blur',user='bob',priority='high');refs.append({'job':target['job'],'fixture':'odd','operation':'blur','user':'bob'})
                state=vm.command(op='state');assert next(j for j in state['jobs'] if j['id']==target['job'])['status']=='RUNNING'
                save(folder/'before-state.json',state);old_info=vm.command(op='info')
                cut=vm.graceful() if kind=='graceful' else vm.abrupt('subset')
                vm=VM(folder,path,kernel=after_kernel,name='after');assert vm.info['boot_id']!=old_info['boot_id'] and (vm.info['kernel']!=old_info['kernel'])==(after_kernel!=0) and vm.info['uptime']<old_info['uptime']
                vm.command(op='start',ipc=ipc,delay=100);v=vm.command(op='verify',jobs=[base['job'],target['job']],references=refs);save(folder/'recovered.json',v)
                before_running={a['id'] for j in state['jobs'] if j['id']==target['job'] for t in j['tiles'] for a in t['attempts'] if a['outcome']=='RUNNING'}
                later=[a['id'] for j in v['state']['jobs'] if j['id']==target['job'] for t in j['tiles'] for a in t['attempts'] if a['outcome']=='COMMITTED']
                assert before_running.isdisjoint(later),'old in-flight attempt ID reused after kernel boot'
                negative=[{'job':j['job'],'submitted':j['submitted'],'completed':j['completed'],'negative_attempt_intervals':[a for a in j['attempts'] if a['end'] and a['end']<a['start']]} for j in v['verified'] if j['completed']<j['submitted'] or any(a['end'] and a['end']<a['start'] for a in j['attempts'])]
                problems=[]
                if v['state'].get('boot_id')!=vm.info['boot_id']:problems.append('state boot ID differs from kernel')
                previous_base=next(j for j in state['jobs'] if j['id']==base['job'])
                current_base=next(j for j in v['state']['jobs'] if j['id']==base['job'])
                recovered_job=next(j for j in v['state']['jobs'] if j['id']==target['job'])
                if current_base['completed']!=previous_base['completed']:problems.append('completed history was retimestamped')
                if not (recovered_job.get('submitted_boot_id')==old_info['boot_id'] and recovered_job.get('completed_boot_id')==vm.info['boot_id'] and recovered_job.get('duration_ms') is None and recovered_job.get('timing_status')=='cross_boot'):problems.append('cross-boot job duration was fabricated')
                for job in v['state']['jobs']:
                    for tile in job['tiles']:
                        for a in tile['attempts']:
                            if a.get('start_boot_id')==old_info['boot_id'] and a['outcome']=='HOST_REBOOT':
                                if a['end'] or a.get('duration_ms') is not None:problems.append('interrupted attempt has a fabricated end')
                            elif a.get('end_boot_id'):
                                if a.get('start_boot_id')!=a['end_boot_id'] or a.get('duration_ms')!=a['end_monotonic']-a['start_monotonic']:problems.append('completed attempt duration not from its boot clock')
                vm.graceful();result(name,True,{'before_boot':old_info,'after_boot':vm.info,'data_recovered':True,'fsck':v['fsck'],'attempt_epoch_not_reused':True,'negative_cross_boot_intervals':negative,'cut':cut})
                result(name+'/timing',not negative and not problems,{'negative_cross_boot_intervals':negative,'clock_domain_problems':problems,'completed_history_preserved':current_base['completed']==previous_base['completed'],'recovered_job_timing':{k:recovered_job.get(k) for k in ('submitted','completed','submitted_boot_id','completed_boot_id','duration_ms','timing_status')},'contract_note':'UTC display stamps, boot-scoped monotonic durations; cross-boot totals and unobserved ends are explicitly unknown'})
            except BaseException as e:
                if vm:vm.close()
                failure(folder,path,e);result(name,False,{'error':str(e)})
            finally:
                if vm:vm.close()
                remove(path)
def same_kernel():reboots(after_kernel=0,kinds=('powercut',),prefix='same-kernel-')
if __name__=='__main__':
    phase=sys.argv[1];assert phase in ('smoke','controls','filesystem','filesystem_writeback','reboots','same_kernel')
    try:
        if phase=='filesystem_writeback':filesystem(True)
        else:globals()[phase]()
    finally:save(ART/(phase+'-results.json'),RESULTS);print(json.dumps({'phase':phase,'passed':sum(r['pass'] for r in RESULTS),'failed':sum(not r['pass'] for r in RESULTS)}),flush=True)

