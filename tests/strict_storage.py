#!/usr/bin/env python3
"""Independent syscall cuts and on-disk oracles against the current filesystem."""
import sys
sys.dont_write_bytecode=True
from run import Run,ROOT,check,dump
import argparse,csv,hashlib,json,os,shutil,struct,subprocess,traceback,zlib
from pathlib import Path

DRIVER=Path(os.environ.get('OSLAB_FS_AUDIT',ROOT/'build/fs_audit')).resolve();PRELOAD=ROOT/'build/fs_faults.so'
ASAN_PRELOAD=subprocess.check_output(['g++','-print-file-name=libasan.so'],text=True).strip()+':' if DRIVER.name.endswith('-asan') else ''

def invoke(mode,image,cache=0,env=None,extra=()):
    command=[str(DRIVER),mode,str(image),str(cache),*map(str,extra)]
    result=subprocess.run(command,cwd=ROOT,capture_output=True,text=True,env={**os.environ,**(env or {})},timeout=40)
    try:data=json.loads(result.stdout)
    except ValueError:data={'stdout':result.stdout,'stderr':result.stderr}
    return result.returncode,data

def checked(mode,image,cache=0,**kw):
    code,data=invoke(mode,image,cache,**kw);check(code==0,f'{mode}: {code} {data}');return data

def injection(image,trace,**kw):
    return {'LD_PRELOAD':ASAN_PRELOAD+str(PRELOAD),'STRICT_IMAGE':str(image),'STRICT_TRACE':str(trace),**{k:str(v) for k,v in kw.items()}}

def probe(run):
    rows=[]
    for cache in (0,1,64):
        base=run.temp/f'poison-base-{cache}.img';checked('init',base,cache);old=checked('verify',base,cache)
        image=run.temp/'probe-control.img';shutil.copyfile(base,image)
        trace=run.evidence/f'probe-baseline-{cache}.csv';checked('create',image,cache,env=injection(image,trace));new=checked('verify',image,cache)
        events=list(csv.reader(trace.read_text().splitlines()))
        points={int(r[0]) for r in events if r[1]=='fdatasync' and int(r[0])<len(events)}
        header=next(int(r[0]) for r in events if r[1]=='pwrite' and int(r[2])==67*4096 and int(r[4])==0x4a4e4c32)
        points.update(int(r[0]) for r in events if r[1]=='pwrite' and int(r[2]) in (67*4096,68*4096))
        points.add(next(int(r[0]) for r in events if r[1]=='pwrite' and int(r[0])>header and int(r[2])<67*4096))
        for point in sorted(points):
            image=run.temp/'probe.img';shutil.copyfile(base,image)
            trace=run.evidence/f'poison-{cache}-{point}.csv'
            code,data=invoke('poison',image,cache,env=injection(image,trace,STRICT_CUT=point,STRICT_EIO=1))
            after=checked('verify',image,cache);calls=list(csv.reader(trace.read_text().splitlines()))
            row={'cache':cache,'cut':point,'response':data,'remounted':after,'last_io':calls[-1]}
            rows.append(row);dump(run.evidence/'poison.json',rows)
            check(code==0 and data.get('injected_error_seen')==1,'I/O injection did not execute')
            check(all(data.get(k)==1 for k in ('read_blocked','write_blocked','check_blocked','sync_blocked','needs_remount')) and all(data.get('guards',{}).values()),'poisoned mount exposed uncommitted state or continued I/O')
            check(len(data['guards'])==13 and data['guards'].get('remove_tree')==1 and calls[-1][5]=='eio','public API/destructor continued disk writes after commit error')
            check(after in (old,new),'remount after commit error did not resolve to complete old/new state')
    run.passed(f'{len(rows)} commit EIO cuts: all 17 operational APIs blocked, no later write/sync, remount recovers old/new')

def matrix(run):
    rows=[];recoveries=[];summary=[]
    for cache in (0,1,64):
        base=run.temp/f'base-{cache}.img';checked('init',base,cache)
        indexed=run.temp/f'indexed-{cache}.img';shutil.copyfile(ROOT/'tests/fixtures/full-v2.img',indexed)
        checked('indexed_init',indexed,cache);check(checked('indexed_verify',indexed,cache)['free']==0,'indexed fixture not full')
        boundary=run.temp/f'boundary-{cache}.img';shutil.copyfile(ROOT/'tests/fixtures/full-v2.img',boundary)
        checked('indexed_init',boundary,cache,extra=(641,));check(checked('indexed_verify',boundary,cache)['free']==0,'boundary fixture not full')
        operations=[(op,base,'verify') for op in ('create','overwrite','mkdir','remove','batch')]
        operations += [('fullremove',ROOT/'tests/fixtures/full-v2.img','legacyverify'),('indexed_head',indexed,'indexed_verify'),('indexed_tail',indexed,'indexed_verify'),('indexed_boundary',boundary,'indexed_verify')]
        for op,fixture,verification in operations:
            image=run.temp/'cut.img';shutil.copyfile(fixture,image);old=checked(verification,image,cache)
            trace=run.evidence/f'{op}-cache{cache}.csv';checked(op,image,cache,env=injection(image,trace));new=checked(verification,image,cache)
            events=list(csv.reader(trace.read_text().splitlines()))
            header=next(int(r[0]) for r in events if r[1]=='pwrite' and int(r[2])==67*4096 and int(r[4])==0x4a4e4c32)
            payload=next(r for r in events if r[1]=='pwrite' and int(r[2])==68*4096)
            count=int(payload[3])//4100;content=image.read_bytes();ids=[struct.unpack_from('<I',content,68*4096+i*4100)[0] for i in range(count)]
            original=fixture.read_bytes();changed=[i for i in range(67) if original[i*4096:(i+1)*4096]!=content[i*4096:(i+1)*4096]]
            check(len(ids)==len(set(ids)) and sorted(i for i in ids if i<67)==changed,'dirty-page journal does not match actual changed metadata pages')
            check(old['fsck']['ok'] and new['fsck']['ok'],'baseline fsck')
            for point in range(1,len(events)+1):
                for phase in ('before','after'):
                    shutil.copyfile(fixture,image)
                    code,data=invoke(op,image,cache,env=injection(image,run.temp/'cut.csv',STRICT_CUT=point,STRICT_PHASE=phase))
                    status,actual=invoke(verification,image,cache)
                    expected=new if point>header or point==header and phase=='after' else old
                    row={'op':op,'cache':cache,'cut':point,'phase':phase,'exit':code,'pass':code==90 and status==0 and actual==expected}
                    if not row['pass']:
                        row.update(actual=actual,expected=expected,response=data)
                        shutil.copyfile(image,run.evidence/f'failure-{op}-{cache}-{point}-{phase}.img')
                        dump(run.evidence/'matrix.json',rows+[row])
                    rows.append(row);check(row['pass'],f'crash cut failed: {row}')
            # Cut a mount which is replaying an already committed transaction, then mount again.
            shutil.copyfile(fixture,image)
            code,_=invoke(op,image,cache,env=injection(image,run.temp/'prepare.csv',STRICT_CUT=header,STRICT_PHASE='after'))
            check(code==90,'replay fixture not committed');committed=run.temp/'committed.img';shutil.copyfile(image,committed)
            recovery_trace=run.evidence/f'{op}-cache{cache}-replay.csv';checked(verification,image,cache,env=injection(image,recovery_trace))
            recovery_events=list(csv.reader(recovery_trace.read_text().splitlines()))
            for point in range(1,len(recovery_events)+1):
                for phase in ('before','after'):
                    shutil.copyfile(committed,image)
                    code,_=invoke(verification,image,cache,env=injection(image,run.temp/'replay.csv',STRICT_CUT=point,STRICT_PHASE=phase))
                    status,actual=invoke(verification,image,cache)
                    row={'op':op,'cache':cache,'replay_cut':point,'phase':phase,'pass':code==90 and status==0 and actual==new}
                    recoveries.append(row);check(row['pass'],f'repeated recovery failed: {row} {actual}')
            summary.append({'op':op,'cache':cache,'journal_ids':ids,'actual_changed_metadata':changed,'commit_cuts':2*len(events),'replay_cuts':2*len(recovery_events)})
            dump(run.evidence/'matrix.json',rows);dump(run.evidence/'recovery.json',recoveries);dump(run.evidence/'summary.json',summary)
            run.log(f'PASS {op} cache={cache}: {2*len(events)} commit cuts, {2*len(recovery_events)} replay cuts, {count} journal pages')
    run.passed(f'{len(rows)} commit syscall cuts and {len(recoveries)} repeated-recovery cuts; exact metadata/journal dirty-page oracle')

def journal_validation(run):
    base=run.temp/'journal-base.img';checked('init',base)
    image=run.temp/'journal.img';shutil.copyfile(base,image)
    trace=run.evidence/'journal-control.csv';checked('create',image,env=injection(image,trace))
    expected=checked('verify',image);events=list(csv.reader(trace.read_text().splitlines()))
    point=next(int(r[0]) for r in events if r[1]=='pwrite' and int(r[2])==67*4096 and int(r[4])==0x4a4e4c32)
    shutil.copyfile(base,image)
    code,_=invoke('create',image,env=injection(image,run.temp/'prepare.csv',STRICT_CUT=point,STRICT_PHASE='after'))
    check(code==90,'committed journal fixture not prepared')
    committed=image.read_bytes();(run.evidence/'valid-committed-journal.img').write_bytes(committed)
    header=67*4096;payload=68*4096;count=struct.unpack_from('<I',committed,header+4)[0]
    check(struct.unpack_from('<I',committed,header+12)[0]==zlib.crc32(committed[header:header+12]),'independent header CRC oracle mismatch')
    check(struct.unpack_from('<I',committed,header+8)[0]==zlib.crc32(committed[payload:payload+count*4100]),'independent records CRC oracle mismatch')
    check(checked('verify',image)==expected,'valid control journal failed recovery')
    cases=('header_crc','payload_crc','magic','zero_count','oversized_count','duplicate_target','journal_target','out_of_range_target')
    rows=[]
    for case in cases:
        damaged=bytearray(committed)
        if case=='header_crc':damaged[header+12]^=1
        elif case=='payload_crc':damaged[payload+100]^=1
        else:
            if case=='magic':struct.pack_into('<I',damaged,header,0xdeadbeef)
            elif case=='zero_count':struct.pack_into('<I',damaged,header+4,0)
            elif case=='oversized_count':struct.pack_into('<I',damaged,header+4,131)
            else:
                target={'duplicate_target':struct.unpack_from('<I',committed,payload)[0],'journal_target':67,'out_of_range_target':len(committed)//4096}[case]
                struct.pack_into('<I',damaged,payload+(count-1)*4100,target)
                struct.pack_into('<I',damaged,header+8,zlib.crc32(damaged[payload:payload+count*4100]))
            struct.pack_into('<I',damaged,header+12,zlib.crc32(damaged[header:header+12]))
        image.write_bytes(damaged);digest=hashlib.sha256(damaged).hexdigest();trace=run.evidence/f'invalid-{case}.csv'
        code,data=invoke('verify',image,env=injection(image,trace))
        expected_error='journal checksum mismatch' if case=='payload_crc' else 'journal target mismatch' if case.endswith('target') else 'invalid committed journal header'
        row={'case':case,'exit':code,'response':data,'sha256':digest,'unchanged':hashlib.sha256(image.read_bytes()).hexdigest()==digest,'writes':trace.read_text() if trace.exists() else ''}
        rows.append(row);dump(run.evidence/'journal-validation.json',rows)
        check(code==2 and data.get('code')==5 and data.get('error')==expected_error and row['unchanged'] and not row['writes'],f'invalid journal was applied or misclassified: {row}')
    run.passed('eight malformed committed journals rejected before any home write; independent CRC and unchanged-image hashes')

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--probe-only',action='store_true');parser.add_argument('--journal-only',action='store_true');args=parser.parse_args()
    run=Run('strict-storage');ok=False
    run.manifest['audit_binary_sha256']={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in (DRIVER,PRELOAD)}
    run.manifest['commands'].append([sys.executable,'-B','tests/strict_storage.py',*(['--probe-only'] if args.probe_only else ['--journal-only'] if args.journal_only else [])])
    try:
        if not args.journal_only:probe(run)
        if not args.probe_only:
            if not args.journal_only:matrix(run)
            journal_validation(run)
        ok=True
    except BaseException:
        (run.evidence/'failure.log').write_text(traceback.format_exc());raise
    finally:run.finish(ok)

if __name__=='__main__':main()
