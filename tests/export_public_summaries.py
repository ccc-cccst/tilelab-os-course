import hashlib,json,re
from pathlib import Path
root=Path.cwd().resolve();files={};rules=[];missing=[]
for doc in [root/'README.md',*(root/'docs').glob('*.md')]:
    for url in re.findall(r'\[[^\]]*\]\(([^)]+)\)',doc.read_text(encoding='utf-8')):
        if url.startswith(('http:','https:','#')):continue
        path=(doc.parent/url.split('#')[0]).resolve()
        if not path.is_relative_to(root):continue
        if path.is_file() and path.suffix=='.json' and path.stat().st_size<2000000:
            name=path.relative_to(root).as_posix()
            files[name]=hashlib.sha256(path.read_bytes().replace(b'\r\n',b'\n')).hexdigest()
            if '/artifacts/' in name:
                rules.append('!/'+name)
        elif not path.exists():missing.append(str(path.relative_to(root)))
ignore=root/'.gitignore';text=ignore.read_text(encoding='utf-8').split('\n# Public linked summaries\n')[0]
ignore.write_text(text.rstrip()+'\n# Public linked summaries\n'+'\n'.join(sorted(set(rules)))+'\n',encoding='utf-8')
(root/'evidence/public-summary-files.json').write_text(json.dumps({'scope':'linked small JSON records; normalized LF UTF-8 text digests','files':dict(sorted(files.items()))},ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'exported':len(files),'missing_local_links':sorted(set(missing))},ensure_ascii=False))
