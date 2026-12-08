#!/usr/bin/env python3
"""Preserve the diagnosed test-injector failure, then close only its cache."""
import datetime,hashlib,json,os,shutil,subprocess,tarfile
from pathlib import Path
C=Path(__file__).resolve().parents[1];ROOT=C.parents[1]
failed=ROOT/'evidence/stagetiming-domains-20261208-133825-3924'
verified=ROOT/'evidence/stagetiming-domains-20261208-134133-5551'
read=lambda p:json.loads(p.read_text())
assert read(failed/'run.json')['status']=='FAIL' and read(verified/'run.json')['status']=='PASS'
cache=Path(read(failed/'run.json')['owned_temp'])
assert cache.parent==Path('/tmp') and cache.name.startswith('oslab-stagetiming-domains-') and cache.resolve()==cache and not cache.is_symlink()
assert cache.exists(),'already absent; do not claim observed release'
def dependencies():
    prefix=str(cache)+'/'
    for p in Path('/proc').iterdir():
        if not p.name.isdigit() or int(p.name)==os.getpid():continue
        try:
            assert prefix not in (p/'cmdline').read_bytes().decode(errors='replace')
            assert prefix not in (p/'maps').read_text(errors='replace')
            for item in [p/'cwd',p/'exe',*(p/'fd').iterdir()]:
                try:target=os.readlink(item)
                except OSError:continue
                assert target!=str(cache) and not target.startswith(prefix),(p,target)
        except (FileNotFoundError,ProcessLookupError,PermissionError):continue
dependencies();files=[p for p in cache.rglob('*') if p.is_file() and not p.is_symlink()]
logical=sum(p.stat().st_size for p in files);allocated=sum(p.stat().st_blocks*512 for p in files)
archive=C/'artifacts/resolved-timing-preload-cache.tar.gz';assert not archive.exists()
with tarfile.open(archive,'w:gz',compresslevel=3) as tf:tf.add(cache,arcname=cache.name)
with tarfile.open(archive) as tf:
    for member in tf:
        if not member.isfile():continue
        original=cache/Path(member.name).relative_to(cache.name)
        with tf.extractfile(member) as f:assert hashlib.file_digest(f,'sha256').hexdigest()==hashlib.sha256(original.read_bytes()).hexdigest()
mount=subprocess.check_output(['stat','-f','-c','%T',str(cache)],text=True).strip()
dependencies();shutil.rmtree(cache);assert not cache.exists()
resolution={'issue':'test-only clock preload recursively called dlsym during ASan loader initialization','fix':'direct clock_gettime syscall avoids dynamic-loader recursion; production code unchanged','verified_by':[verified.relative_to(ROOT).as_posix()],'retained_archive':archive.relative_to(ROOT).as_posix(),'archive_sha256':hashlib.sha256(archive.read_bytes()).hexdigest()}
(failed/'resolution.json').write_text(json.dumps(resolution,indent=2))
record={'path':str(cache),'node':os.uname().nodename,'time':datetime.datetime.now().astimezone().isoformat(),'dependencies_remaining':[],'filesystem':mount,'logical_bytes_removed':logical,'tmpfs_memory_bytes_released':allocated if mount=='tmpfs' else 0,'disk_bytes_released':0 if mount=='tmpfs' else allocated,'retained':'original FAIL, complete logs/inputs/outputs and verified compressed cache archive; replacement PASS is separate'}
(failed/'cleanup.json').write_text(json.dumps(record,indent=2));print(json.dumps(record))
