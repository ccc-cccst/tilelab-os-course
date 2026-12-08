#!/usr/bin/env python3
"""Restore archived experiment runtime to a fresh registered private cache."""
import hashlib,json,os,tarfile,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];ART=ROOT/'artifacts';env=json.loads((ART/'vm-environment.json').read_text());inventory=json.loads((ART/'vm-runtime-inventory.json').read_text())
archive=ART/Path(env.get('runtime_archive','vm-runtime.tar.gz')).name;assert hashlib.sha256(archive.read_bytes()).hexdigest()==inventory['archive_sha256']
cache=Path(tempfile.mkdtemp(prefix='oslab-supplement-vm-',dir='/tmp')).resolve()
(ART/'runtime-restore-progress.json').write_text(json.dumps({'owned_temp':str(cache),'status':'EXTRACTING','purpose':'verify persisted runtime can be restored and booted','cleanup_trigger':'after restore smoke test, compare archive inventory and run dedicated cleanup'},indent=2))
with tarfile.open(archive,'r:gz') as tf:
    links=[]
    for m in tf:
        rel=Path(m.name);assert not rel.is_absolute() and '..' not in rel.parts
        out=cache/rel
        if m.isdir():out.mkdir(parents=True,exist_ok=True)
        elif m.isfile():
            out.parent.mkdir(parents=True,exist_ok=True)
            with tf.extractfile(m) as inp,out.open('wb') as dst:
                import shutil;shutil.copyfileobj(inp,dst)
            out.chmod(m.mode);assert hashlib.sha256(out.read_bytes()).hexdigest()==inventory['files'][m.name]
        elif m.issym():links.append((out,m.linkname))
    for out,target in links:
        resolved=(cache/target.lstrip('/')).resolve() if target.startswith('/') else (out.parent/target).resolve()
        if not resolved.is_relative_to(cache):continue
        out.parent.mkdir(parents=True,exist_ok=True);out.symlink_to(os.path.relpath(resolved,out.parent))
old=env['owned_temp']
def remap(value):
    if isinstance(value,dict):return {k:remap(v) for k,v in value.items()}
    if isinstance(value,list):return [remap(v) for v in value]
    if isinstance(value,str):return value.replace(old,str(cache))
    return value
restored=remap(env);restored.update({'status':'RESTORED_READY','owned_temp':str(cache),'cleanup_trigger':'rerun archive_and_clean_vm.py after the final VM user completes and evidence is persistent'})
(ART/'vm-environment-before-restore.json').write_text(json.dumps(env,indent=2));(ART/'vm-environment.json').write_text(json.dumps(restored,indent=2));print(str(cache),flush=True)
