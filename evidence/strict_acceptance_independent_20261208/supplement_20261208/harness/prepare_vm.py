#!/usr/bin/env python3
import concurrent.futures,gzip,hashlib,io,json,os,re,subprocess,tarfile,tempfile,urllib.parse,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];ART=ROOT/'artifacts'
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def get(url,path):
    with urllib.request.urlopen(url,timeout=90) as r,path.open('wb') as f:
        while chunk:=r.read(1024*1024):f.write(chunk)
    return path
previous=json.loads((ART/'vm-environment.json').read_text()) if (ART/'vm-environment.json').exists() else None
cache=Path(previous['owned_temp']) if previous and Path(previous['owned_temp']).exists() else Path(tempfile.mkdtemp(prefix='oslab-supplement-vm-',dir='/tmp')).resolve();dl=cache/'downloads';dl.mkdir(exist_ok=True);tools=cache/'tools';tools.mkdir(exist_ok=True)
record={'owned_temp':str(cache),'node':os.uname().nodename,'purpose':'isolated QEMU dependencies, guest kernels/initramfs and disposable backing disks','shared_storage':[],'shm':'QEMU guest RAM only; no named /dev/shm assets','packages':[],'status':'PREPARING'}
save(ART/'vm-environment.json',record)
lists=cache/'apt-lists';(lists/'partial').mkdir(parents=True,exist_ok=True);aptcache=cache/'apt-cache';aptcache.mkdir(exist_ok=True)
options=['-o','Dir::State::lists='+str(lists),'-o','Dir::Cache='+str(aptcache),'-o','Debug::NoLocking=1']
with (ART/'isolated-apt-update.log').open('w') as log:subprocess.run(['apt-get',*options,'update'],stdout=log,stderr=subprocess.STDOUT,check=True)
args=['apt-get',*options,'--print-uris','--download-only','--no-install-recommends','-y','install','qemu-system-x86','busybox-static']
plan=subprocess.check_output(args,text=True,stderr=subprocess.STDOUT);(ART/'dependency-plan.txt').write_text(plan)
packages=[]
for line in plan.splitlines():
    m=re.match(r"'([^']+)' (\S+) (\d+) MD5Sum:([a-f0-9]+)",line)
    if m:packages.append({'url':m[1],'name':urllib.parse.unquote(m[2]),'bytes':int(m[3]),'apt_md5':m[4]})
assert packages
def download(p):
    print('DOWNLOADING',p['url'],flush=True)
    path=dl/p['name']
    if not path.exists() or path.stat().st_size!=p['bytes']:get(p['url'],path)
    assert path.stat().st_size==p['bytes'] and hashlib.md5(path.read_bytes()).hexdigest()==p['apt_md5'];p['sha256']=sha(path)
    return p
with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
    for p in pool.map(download,packages):record['packages'].append(p);save(ART/'vm-environment.json',record);print('DOWNLOADED',p['name'],flush=True)
for p in record['packages']:subprocess.run(['dpkg-deb','-x',str(dl/p['name']),str(tools)],check=True)
for branch in ('v3.23','v3.22'):
    base=f'https://dl-cdn.alpinelinux.org/alpine/{branch}/main/x86_64/'
    index=get(base+'APKINDEX.tar.gz',dl/(branch+'-APKINDEX.tar.gz'))
    with tarfile.open(index,'r:gz',ignore_zeros=True) as tf:
        text=tf.extractfile('APKINDEX').read().decode()
    blocks=[dict(line.split(':',1) for line in x.splitlines() if ':' in line) for x in text.split('\n\n')]
    pkg=next(x for x in blocks if x.get('P')=='linux-virt');name=f"linux-virt-{pkg['V']}.apk";path=get(base+name,dl/(branch+'-'+name))
    kernel=cache/('kernel-'+branch);kernel.mkdir()
    with tarfile.open(path,'r:gz',ignore_zeros=True) as tf:
        for member in tf:
            rel=Path(member.name)
            if '..' in rel.parts or rel.is_absolute():raise RuntimeError('unsafe package path')
            if not member.isfile():continue
            out=kernel/rel;out.parent.mkdir(parents=True,exist_ok=True)
            with tf.extractfile(member) as src,out.open('wb') as dst:
                import shutil;shutil.copyfileobj(src,dst)
            out.chmod(member.mode)
    record.setdefault('kernels',[]).append({'branch':branch,'version':pkg['V'],'url':base+name,'sha256':sha(path),'extracted':str(kernel),'vmlinuz':str(kernel/'boot/vmlinuz-virt')});save(ART/'vm-environment.json',record);print('KERNEL',branch,pkg['V'],flush=True)
qemu=tools/'usr/bin/qemu-system-x86_64';lib=str(tools/'usr/lib/x86_64-linux-gnu')+':'+str(tools/'lib/x86_64-linux-gnu');env={**os.environ,'LD_LIBRARY_PATH':lib}
p=subprocess.run([str(qemu),'--version'],env=env,capture_output=True,text=True);(ART/'qemu-version.txt').write_text(p.stdout+p.stderr);assert p.returncode==0,p.stderr
record.update({'status':'READY','qemu':str(qemu),'library_path':lib,'busybox':str(next(tools.glob('**/bin/busybox'))),'qemu_version':p.stdout.strip(),'kvm':'/dev/kvm opened only by dedicated root QEMU invocation; no device permission changes'})
save(ART/'vm-environment.json',record);print(json.dumps(record,ensure_ascii=False),flush=True)
