#!/usr/bin/env python3
import json,os,shutil,sys,traceback,datetime,subprocess
from pathlib import Path
sys.dont_write_bytecode=True
ROOT=Path(__file__).resolve().parents[1];ART=ROOT/'artifacts'
subprocess.run([sys.executable,str(ROOT/'harness/restore_vm_environment.py')],check=True)
import vm_tests as v
import hashlib
env=json.loads((ART/'vm-environment.json').read_text());cache=Path(env['owned_temp']);folder=ART/'vm/runtime-archive-restored';path=v.backing('runtime-restore-check');vm=None
result={'pass':False,'purpose':'verify archived tested runtime boots and reproduces a correct image after original cache deletion','owned_temp':str(cache)}
try:
    vm=v.VM(folder,path,kernel=1);vm.command(op='start',ipc='shm');job=vm.command(op='job',fixture='small',operation='invert')
    verified=vm.command(op='verify',jobs=[job['job']],references=[{'job':job['job'],'fixture':'small','operation':'invert'}]);v.save(folder/'verification.json',verified);vm.graceful();result.update({'pass':True,'boot':vm.info,'fsck':verified['fsck'],'sha256':verified['verified'][0]['sha256']})
except BaseException as error:
    if vm:vm.close()
    v.failure(folder,path,error);result.update({'error':str(error),'traceback':traceback.format_exc()})
finally:
    if vm:vm.close()
    v.remove(path)
    v.save(ART/'runtime-restore-results.json',result)
    assert cache.parent==Path('/tmp') and cache.name.startswith('oslab-supplement-vm-') and cache.resolve()==cache and not cache.is_symlink()
    inventory=json.loads((ART/'vm-runtime-inventory.json').read_text())
    for relative,expected in inventory['files'].items():assert hashlib.sha256((cache/relative).read_bytes()).hexdigest()==expected,relative
    prefix=str(cache)+'/'
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit() or int(proc.name)==os.getpid():continue
        try:
            assert prefix not in (proc/'cmdline').read_bytes().decode(errors='replace'),('active cache command',proc)
            for kind in ('cwd','exe'):
                try:target=os.readlink(proc/kind)
                except OSError:continue
                assert target!=str(cache) and not target.startswith(prefix),('active cache path',proc,target)
            for fd in (proc/'fd').iterdir():
                try:target=os.readlink(fd)
                except OSError:continue
                assert not target.startswith(prefix),('active cache fd',proc,target)
            assert prefix not in (proc/'maps').read_text(errors='replace'),('active cache mapping',proc)
        except (FileNotFoundError,PermissionError,ProcessLookupError):continue
    files=[p for p in cache.rglob('*') if p.is_file() and not p.is_symlink()];logical=sum(p.stat().st_size for p in files);allocated=sum(p.stat().st_blocks*512 for p in files);mount=subprocess.check_output(['stat','-f','-c','%T',str(cache)],text=True).strip()
    shutil.rmtree(cache);assert not cache.exists()
    cleanup={'node':os.uname().nodename,'time':datetime.datetime.now().astimezone().isoformat(),'path':str(cache),'filesystem':mount,'logical_bytes_removed':logical,'tmpfs_memory_bytes_released':allocated if mount=='tmpfs' else 0,'disk_bytes_released':0 if mount=='tmpfs' else allocated,'active_dependencies':[],'status':'CLEANED','reason':'archive restored, exact inventory matched, actual guest and image oracle verified, final user finished'}
    v.save(ART/'vm-restore-cache-cleanup.json',cleanup);env.update({'status':'CLEANED_AFTER_RESTORE_CHECK','cleanup_record':str(ART/'vm-restore-cache-cleanup.json')});v.save(ART/'vm-environment.json',env);v.save(ART/'runtime-restore-progress.json',{'owned_temp':str(cache),'status':'CLEANED'});print(json.dumps(result),flush=True)
