#!/usr/bin/env python3
import hashlib,json,os,platform,subprocess
from pathlib import Path
root=Path(__file__).resolve().parents[1];snap=root/'snapshot';har=root/'harness';art=root/'artifacts'
commands=[(['make','-j2','all','build/unit','build/oslab-asan','build/unit-asan','contracts'],snap),
(['g++','-std=c++17','-O2','-g','-Wall','-Wextra','-Wpedantic','-Werror','-pthread','-Isnapshot/include','-D_GNU_SOURCE','harness/fs_driver.cpp','snapshot/src/common.cpp','snapshot/src/fs/fs.cpp','-o','harness/fs_driver'],root),
(['gcc','-shared','-fPIC','-Wall','-Wextra','-Werror','harness/interpose.c','-ldl','-o','harness/interpose.so'],root),
(['g++','-std=c++17','-O1','-g','-Wall','-Wextra','-Wpedantic','-Werror','-pthread','-Isnapshot/include','-D_GNU_SOURCE','-fsanitize=address,undefined','-fno-omit-frame-pointer','-fno-pie','harness/fault_worker.cpp','snapshot/src/common.cpp','snapshot/src/image/image.cpp','-fsanitize=address,undefined','-no-pie','-o','harness/fault_worker'],root)]
record={'node':platform.node(),'kernel':platform.release(),'python':platform.python_version(),'commands':[],'compiler':subprocess.check_output(['g++','--version'],text=True),'started':__import__('datetime').datetime.now().astimezone().isoformat()}
with (art/'build.log').open('w') as log:
    for args,cwd in commands:
        item={'argv':args,'cwd':str(cwd)};record['commands'].append(item)
        log.write(json.dumps(item)+'\n');log.flush()
        p=subprocess.run(args,cwd=cwd,stdout=log,stderr=subprocess.STDOUT);item['exit']=p.returncode
        (art/'build.json').write_text(json.dumps(record,indent=2))
        if p.returncode:raise SystemExit(p.returncode)
record['binary_sha256']={str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in list((snap/'build').iterdir())+list(har.iterdir()) if p.is_file() and (p.parent.name=='build' or p.suffix in ('.so',) or p.name in ('fs_driver','fault_worker'))}
(art/'build.json').write_text(json.dumps(record,indent=2));print('BUILD PASS',flush=True)
