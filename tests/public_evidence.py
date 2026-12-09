#!/usr/bin/env python3
"""Check the small public evidence subset independently of local raw archives."""
import hashlib,json,subprocess,sys
from pathlib import Path
root=Path(__file__).resolve().parents[1]
manifest=json.loads((root/'evidence/public-summary-files.json').read_text(encoding='utf-8'))
for name,sha in manifest['files'].items():
    path=root/name
    if not path.is_file() or hashlib.sha256(path.read_bytes().replace(b'\r\n',b'\n')).hexdigest()!=sha:
        raise SystemExit('Public evidence missing or changed: '+name)
print(json.dumps({'ok':True,'scope':'public text summaries only; does not verify excluded raw experiment assets','files':len(manifest['files'])}))
