#!/usr/bin/env python3
"""Close only three diagnosed test-fixture caches after replacement PASS."""
import hashlib,json,os,subprocess,sys,tarfile
from pathlib import Path
sys.dont_write_bytecode=True
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'evidence/improvements-20261209'
targets={'stagetiming-domains-20261209-102733-568':'group commit no longer guarantees checkpointed RUNNING peers; explicitly checkpoint the foreign/legacy fixture',
 'stagestrict-storage-20261209-102906-536':'exact guard count changed from 12 to 13 after adding remove_tree; original final I/O remains EIO',
 'stagestrict-storage-20261209-103016-638':'same exact-count fixture mismatch; replacement checks all 17 operational APIs'}
for directory,reason in targets.items():
    folder=ROOT/'evidence'/directory;r=json.loads((folder/'run.json').read_text());assert r['status']=='FAIL'
    candidates=[]
    for p in (ROOT/'evidence').glob('stage*-20261209-*/run.json'):
        item=json.loads(p.read_text())
        if item['stage']==r['stage'] and item['status']=='PASS':candidates.append(p)
    assert candidates;replacement=sorted(candidates)[-1]
    cache=Path(r['owned_temp']);assert cache.parent==Path('/tmp') and cache.name.startswith('oslab-stage') and cache.resolve()==cache and not cache.is_symlink()
    resolution={'reason':reason,'verified_by':[replacement.parent.relative_to(ROOT).as_posix()],'original_verdict':'FAIL retained'}
    if cache.exists():
        prefix=str(cache)+'/'
        for p in Path('/proc').iterdir():
            if not p.name.isdigit() or int(p.name)==os.getpid():continue
            try:
                assert prefix not in (p/'cmdline').read_bytes().decode(errors='replace')
                assert prefix not in (p/'maps').read_text(errors='replace')
                for item in [p/'cwd',p/'exe',*(p/'fd').iterdir()]:
                    try:value=os.readlink(item)
                    except OSError:continue
                    assert value!=str(cache) and not value.startswith(prefix)
            except (PermissionError,FileNotFoundError,ProcessLookupError):continue
        archive=OUT/(directory+'-cache.tar.gz')
        with tarfile.open(archive,'w:gz',compresslevel=3) as tf:tf.add(cache,arcname=cache.name)
        with tarfile.open(archive) as tf:
            for m in tf:
                if not m.isfile():continue
                with tf.extractfile(m) as f:actual=hashlib.file_digest(f,'sha256').hexdigest()
                assert actual==hashlib.sha256((cache/Path(m.name).relative_to(cache.name)).read_bytes()).hexdigest()
        resolution['archive']=archive.relative_to(ROOT).as_posix();resolution['archive_sha256']=hashlib.sha256(archive.read_bytes()).hexdigest()
    (folder/'resolution.json').write_text(json.dumps(resolution,indent=2))
    subprocess.run([sys.executable,'-B',str(ROOT/'tests/cleanup_owned.py'),str(folder/'run.json')],cwd=ROOT,check=True)
