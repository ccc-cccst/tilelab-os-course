#!/usr/bin/env python3
"""Persist the tested runtime, prove no dependencies, remove only owned VM cache."""
import datetime,hashlib,json,os,platform,shutil,subprocess,tarfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];ART=ROOT/'artifacts'
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2))
def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        while part:=f.read(1024*1024):h.update(part)
    return h.hexdigest()
def dependencies(root):
    text=str(root);prefix=text+'/'
    for p in Path('/proc').iterdir():
        if not p.name.isdigit() or int(p.name)==os.getpid():continue
        try:
            args=(p/'cmdline').read_bytes().replace(bytes([0]),b' ').decode(errors='replace');assert prefix not in args,('active command dependency',p,args)
            for field in ('cwd','exe'):
                try:value=os.readlink(p/field)
                except OSError:continue
                assert value!=text and not value.startswith(prefix),('active path',p,value)
            for fd in (p/'fd').iterdir():
                try:value=os.readlink(fd)
                except OSError:continue
                assert not value.startswith(prefix),('active fd',p,value)
            assert prefix not in (p/'maps').read_text(errors='replace'),('active mapping',p)
        except (FileNotFoundError,PermissionError,ProcessLookupError):continue
env=json.loads((ART/'vm-environment.json').read_text());cache=Path(env['owned_temp'])
assert cache.parent==Path('/tmp') and cache.name.startswith('oslab-supplement-vm-') and cache.resolve()==cache and not cache.is_symlink()
if not cache.exists():
    assert env.get('status','').startswith('CLEANED') and (ART/'vm-runtime-inventory.json').exists(),'missing cache without a completion record'
    print(json.dumps({'status':'already_cleaned','path':str(cache),'retained_archive':env.get('runtime_archive')}),flush=True)
    raise SystemExit(0)
for phase,count in [('controls',2),('filesystem',48),('filesystem_writeback',48),('reboots',8)]:
    rows=json.loads((ART/(phase+'-results.json')).read_text());assert len(rows)==count,(phase,len(rows))
    assert all(r['pass'] for r in rows if not r['case'].endswith('/timing')),(phase,'unresolved functional failure')
dependencies(cache)
archive=ART/'vm-runtime.tar.gz';inventory={}
if archive.exists():
    archive=ART/('vm-runtime-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.tar.gz')
    old_inventory=ART/'vm-runtime-inventory.json'
    if old_inventory.exists():shutil.copyfile(old_inventory,ART/('vm-runtime-inventory-'+digest(old_inventory)[:16]+'.json'))
members=[cache/'tools',cache/'guest.cpio.gz',cache/'base-ext4.img']+[Path(k['extracted']) for k in env['kernels']]
for item in members:
    for p in ([item] if item.is_file() else item.rglob('*')):
        if p.is_file() and not p.is_symlink():inventory[str(p.relative_to(cache))]=digest(p)
with tarfile.open(archive,'w:gz',compresslevel=3,dereference=False) as tf:
    for p in members:tf.add(p,arcname=p.relative_to(cache))
with tarfile.open(archive,'r:gz') as tf:
    verified=0
    for member in tf:
        if not member.isfile():continue
        h=hashlib.sha256()
        with tf.extractfile(member) as f:
            while part:=f.read(1024*1024):h.update(part)
        assert h.hexdigest()==inventory[member.name],member.name;verified+=1
assert verified==len(inventory)
save(ART/'vm-runtime-inventory.json',{'archive_sha256':digest(archive),'archive_bytes':archive.stat().st_size,'original_owned_root':str(cache),'files':inventory,'verified_files':verified,'retained':'actual QEMU runtime, both kernels/modules, current tested initramfs, clean outer filesystem image; alternate tested initramfs retained separately in vm-runtime-images'})
files=[p for p in cache.rglob('*') if p.is_file() and not p.is_symlink()];logical=sum(p.stat().st_size for p in files);allocated=sum(p.stat().st_blocks*512 for p in files);mount=subprocess.check_output(['stat','-f','-c','%T',str(cache)],text=True).strip()
dependencies(cache);shutil.rmtree(cache);assert not cache.exists()
record={'node':platform.node(),'time':datetime.datetime.now().astimezone().isoformat(),'path':str(cache),'filesystem':mount,'logical_bytes_removed':logical,'tmpfs_memory_bytes_released':allocated if mount=='tmpfs' else 0,'disk_bytes_released':0 if mount=='tmpfs' else allocated,'active_dependencies':[],'status':'CLEANED','runtime_archive':str(archive),'archive_sha256':digest(archive),'retained':'source, all results, oracles, device traces, serial logs, failure controls, tested runtime archive, package versions/URLs/SHA-256; no common environment or other experiment was deleted'}
save(ART/'vm-cache-cleanup.json',record);env.update({'status':'CLEANED','cleanup_record':str(ART/'vm-cache-cleanup.json'),'runtime_archive':str(archive),'restore_entry':'harness/restore_vm_environment.py'});save(ART/'vm-environment.json',env);print(json.dumps(record,ensure_ascii=False),flush=True)
