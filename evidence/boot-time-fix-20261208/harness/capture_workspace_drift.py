#!/usr/bin/env python3
import datetime,difflib,hashlib,json
from pathlib import Path,PureWindowsPath
ROOT=Path(__file__).resolve().parents[1];ART=ROOT/'artifacts';m=json.loads((ROOT/'manifest.json').read_text(encoding='utf-8-sig'));live=Path('/mnt/d')/PureWindowsPath(m['source']).relative_to('D:\\')
def sha(b):return hashlib.sha256(b).hexdigest()
changed=[];out=ART/'workspace-at-closeout';out.mkdir(exist_ok=True)
for name,expected in m['source_sha256'].items():
    p=Path(name.replace('\\','/'))
    if p.parts[0] not in ('src','include','web'):continue
    data=(live/p).read_bytes()
    if sha(data)==expected:continue
    target=out/p;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data);assert (live/p).read_bytes()==data
    old=(ROOT/'snapshot'/p).read_text();new=data.decode('utf-8').replace('\r\n','\n');diff=''.join(difflib.unified_diff(old.splitlines(True),new.splitlines(True),fromfile='frozen/'+p.as_posix(),tofile='workspace/'+p.as_posix()))
    diffpath=target.with_suffix(target.suffix+'.diff');diffpath.write_text(diff)
    changed.append({'file':name,'frozen_sha256':expected,'workspace_sha256':sha(data),'diff':str(diffpath.relative_to(ROOT))})
old_server=(ROOT/'snapshot/src/server/server.cpp').read_text();new_server=(live/'src/server/server.cpp').read_text()
def segment(text,start,end):return text[text.index(start):text.index(end,text.index(start))]
checks={}
for name,start,end in [('recover','void Server::recover() {','void Server::finish(Job &j) {'),('finish','void Server::finish(Job &j) {','void Server::spawn(size_t index) {')]:
    a=segment(old_server,start,end).encode();b=segment(new_server,start,end).encode();checks[name]={'unchanged':a==b,'frozen_sha256':sha(a),'workspace_sha256':sha(b)}
a=(ROOT/'snapshot/src/common.cpp').read_bytes();b=(live/'src/common.cpp').read_bytes();checks['common_clock']={'unchanged':a==b,'frozen_sha256':sha(a),'workspace_sha256':sha(b)}
result={'captured':datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(),'changed_files':changed,'timing_sources':checks,'timing_logic_unchanged':all(x['unchanged'] for x in checks.values()),'review':'later changes add poisoned-filesystem API guards, skip destructor flush after I/O failure, and expose needs_remount; cross-boot timestamp code unchanged','retested_latest_workspace':False,'scope':'All executed tests correspond to the frozen snapshot; captured newer files are review evidence, not an additional hour of validation.'}
(ART/'workspace-drift-review.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps(result,ensure_ascii=False))
