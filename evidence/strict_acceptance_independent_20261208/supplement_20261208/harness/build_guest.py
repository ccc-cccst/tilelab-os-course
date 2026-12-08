#!/usr/bin/env python3
import gzip,hashlib,json,os,re,shutil,stat,struct,subprocess,sys
from pathlib import Path
sys.dont_write_bytecode=True
ROOT=Path(__file__).resolve().parents[1];ART=ROOT/'artifacts';HAR=ROOT/'harness';SNAP=ROOT/'snapshot'
env=json.loads((ART/'vm-environment.json').read_text());cache=Path(env['owned_temp']);guest=cache/'guest-root';guest.mkdir(exist_ok=True)
sys.path.insert(0,str(SNAP/'tests'));import run as original
def save(p,v):p.write_text(json.dumps(v,indent=2))
def copy(source,target,executable=False):
    target=guest/str(target).lstrip('/');target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,target)
    target.chmod(0o755 if executable else 0o644);return target
def libs(elf):
    p=subprocess.run(['ldd',str(elf)],text=True,capture_output=True)
    for line in p.stdout.splitlines():
        m=re.search(r'(?:=> )?(/[^ ]+) \(',line)
        if m:copy(m[1],m[1],True)
with (ART/'guest-build.log').open('w') as log:
    subprocess.run(['g++','-std=c++17','-O2','-g','-Wall','-Wextra','-Wpedantic','-Werror','-pthread','-I'+str(SNAP/'include'),'-D_GNU_SOURCE',str(ROOT.parent/'harness/fs_driver.cpp'),str(SNAP/'src/common.cpp'),str(SNAP/'src/fs/fs.cpp'),'-o',str(HAR/'fs_driver')],check=True,stdout=log,stderr=subprocess.STDOUT)
    subprocess.run(['gcc','-shared','-fPIC','-Wall','-Wextra','-Werror',str(HAR/'power_hook.c'),'-o',str(HAR/'power_hook.so')],check=True,stdout=log,stderr=subprocess.STDOUT)
copy(env['busybox'],'/bin/busybox',True);copy('/usr/bin/python3','/usr/bin/python3',True);libs('/usr/bin/python3')
stdlib=Path('/usr/lib/python'+str(sys.version_info.major)+'.'+str(sys.version_info.minor))
shutil.copytree(stdlib,guest/stdlib.relative_to('/'),dirs_exist_ok=True,ignore=shutil.ignore_patterns('__pycache__','test','tests','turtledemo','idlelib','tkinter','ensurepip'))
for p in (stdlib/'lib-dynload').glob('*.so'):libs(p)
for src,target in [(SNAP/'build/oslab','/lab/oslab'),(HAR/'fs_driver','/lab/fs_driver'),(HAR/'power_hook.so','/lab/power_hook.so')]:copy(src,target,True);libs(src)
copy(HAR/'guest_agent.py','/lab/guest_agent.py');shutil.copytree(SNAP/'web',guest/'lab/web',dirs_exist_ok=True)
assets=ART/'vm-fixtures';assets.mkdir(exist_ok=True)
for name,w,h in [('small',127,125),('odd',385,259),('tall',257,513)]:
    rgb=original.pixels(w,h,20261208);body=original.ppm(w,h,rgb);(assets/(name+'.ppm')).write_bytes(body);copy(assets/(name+'.ppm'),'/lab/fixtures/'+name+'.ppm')
    for op in ('gray','invert','blur'):
        path=assets/(name+'.'+op+'.bmp');path.write_bytes(original.bmp(w,h,original.reference(w,h,rgb,op)));copy(path,'/lab/fixtures/'+path.name)
copy(ROOT.parent/'fixtures/legacy-full.img','/lab/fixtures/legacy-full.img')
for kernel in env['kernels']:
    base=Path(kernel['extracted']);modules=base/'lib/modules';shutil.copytree(modules,guest/'lib/modules',dirs_exist_ok=True)
init='''#!/bin/busybox sh
/bin/busybox --install -s /bin
mkdir -p /proc /sys /dev /dev/pts /dev/shm /tmp /disk
mkdir -p /sbin
ln -s /bin/busybox /sbin/modprobe
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t devtmpfs devtmpfs /dev
mkdir -p /dev/pts /dev/shm
mount -t tmpfs tmpfs /dev/shm
mount -t tmpfs tmpfs /tmp
stty -F /dev/ttyS0 raw -echo
ip link set lo up
modprobe virtio_pci
modprobe virtio_blk
modprobe ext4
modprobe crc32c_generic 2>/dev/null || true
for i in 1 2 3 4 5; do [ -b /dev/vda ] && break; sleep 1; done
mount -t ext4 -o rw /dev/vda /disk || { echo GUEST_MOUNT_FAILED; ls -l /dev/vd*; dmesg | tail -40; exec sh; }
export PYTHONDONTWRITEBYTECODE=1
exec /usr/bin/python3 -u /lab/guest_agent.py
'''
(guest/'init').write_text(init);(guest/'init').chmod(0o755)
for name in ('dev','proc','sys','tmp','disk'): (guest/name).mkdir(exist_ok=True)
archive=cache/'guest.cpio.gz'
if archive.exists():
    old_sha=hashlib.sha256(archive.read_bytes()).hexdigest();retained=ART/'vm-runtime-images';retained.mkdir(exist_ok=True)
    shutil.copyfile(archive,retained/('guest-'+old_sha+'.cpio.gz'))
    history=ART/'vm-build-history.json';items=json.loads(history.read_text()) if history.exists() else []
    items.append({'previous_environment':env,'retained_initramfs':str(retained/('guest-'+old_sha+'.cpio.gz'))});save(history,items)
with gzip.open(archive,'wb',compresslevel=3) as output:
    ino=1
    def entry(name,mode,data=b'',rmajor=0,rminor=0):
        global ino
        bname=name.encode()+b'\0';fields=[ino,mode,0,0,1,0,len(data),0,0,rmajor,rminor,len(bname),0];ino+=1
        header=b'070701'+b''.join(f'{v:08x}'.encode() for v in fields);output.write(header+bname);output.write(bytes((-len(header)-len(bname))%4));output.write(data);output.write(bytes((-len(data))%4))
    for p in sorted(guest.rglob('*'),key=lambda p:(len(p.parts),str(p))):
        name=str(p.relative_to(guest));mode=p.lstat().st_mode
        if p.is_dir():entry(name,stat.S_IFDIR|0o755)
        elif p.is_symlink():entry(name,stat.S_IFLNK|0o777,os.readlink(p).encode())
        elif p.is_file():entry(name,stat.S_IFREG|stat.S_IMODE(mode),p.read_bytes())
    entry('dev/console',stat.S_IFCHR|0o600,rmajor=5,rminor=1);entry('dev/null',stat.S_IFCHR|0o666,rmajor=1,rminor=3);entry('dev/ttyS0',stat.S_IFCHR|0o600,rmajor=4,rminor=64);entry('TRAILER!!!',0)
base=cache/'base-ext4.img'
with base.open('wb') as f:f.truncate(128*1024*1024)
subprocess.run(['mkfs.ext4','-q','-F','-b','4096',str(base),'31744'],check=True)
env.update({'initramfs':str(archive),'initramfs_sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),'base_ext4':str(base),'base_ext4_sha256':hashlib.sha256(base.read_bytes()).hexdigest(),'guest_binary_sha256':hashlib.sha256((SNAP/'build/oslab').read_bytes()).hexdigest(),'guest_memory_mib':768,'guest_cpus':2,'filesystem_blocks':31744,'filesystem_block_size':4096,'raw_control_offset':127*1024*1024})
save(ART/'vm-environment.json',env);print(json.dumps({k:env[k] for k in ('initramfs','initramfs_sha256','guest_binary_sha256')}),flush=True)
