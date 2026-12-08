#!/usr/bin/env python3
import hashlib,json,os,subprocess,sys
from pathlib import Path
sys.dont_write_bytecode=True
ROOT=Path(__file__).resolve().parents[1];os.environ['OSLAB_BIN']=str(ROOT/'snapshot/build/oslab');sys.path.insert(0,str(ROOT/'snapshot/tests'));import run as o
r=o.Run('supplement-current-unit');executed=False
try:
    p=subprocess.run([str(ROOT/'snapshot/build/unit'),str(r.temp/'unit')],cwd=ROOT/'snapshot',capture_output=True,text=True,timeout=120)
    (r.evidence/'unit.log').write_text(p.stdout+p.stderr);result={'pass':p.returncode==0,'exit':p.returncode,'evidence':str(r.evidence),'binary_sha256':hashlib.sha256((ROOT/'snapshot/build/unit').read_bytes()).hexdigest()}
    (ROOT/'artifacts/current-unit-results.json').write_text(json.dumps(result,indent=2));executed=True
finally:r.finish(executed)
