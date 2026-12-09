#!/usr/bin/env python3
import sys
sys.dont_write_bytecode=True
from run import Run,Server,ROOT,check,dump
import argparse,ctypes,os,signal,subprocess,time,traceback

def image_command(run,mode,server,job):
    command=[str(ROOT/'build/timing_image'),mode,str(server.disk),str(job['id'])]
    run.manifest['commands'].append(command)
    result=subprocess.run(command,cwd=ROOT,capture_output=True,text=True,timeout=20)
    check(result.returncode==0,result.stdout+result.stderr);return result.stdout

def stamp_contract(state):
    check(state['timestamp_clock']=='unix_ms' and len(state['boot_id'])==36,'clock domain missing')
    for job in state['jobs']:
        if job['submitted_boot_id']==job['completed_boot_id'] and job['completed_boot_id']:
            check(job['duration_ms']==job['completed_monotonic']-job['submitted_monotonic'],'job duration not monotonic')
        else:check(job['duration_ms'] is None,'unknown/cross-boot job duration fabricated')
        for tile in job['tiles']:
            for attempt in tile['attempts']:
                if attempt['end_boot_id'] and attempt['start_boot_id']==attempt['end_boot_id']:
                    check(attempt['duration_ms']==attempt['end_monotonic']-attempt['start_monotonic']>=0,'invalid attempt duration')
                else:check(attempt['duration_ms'] is None,'unknown attempt duration fabricated')

def recover_cases(run):
    for mode in ('same_boot','foreign_boot','legacy'):
        s=Server(run,'timing-'+mode,delay=200).start()
        completed=s.job(127,125);old=s.wait({completed['id']});old_record=old['jobs'][0]
        active=s.job(385,259,'blur');deadline=time.monotonic()+10;before=s.state()
        while time.monotonic()<deadline:
            before=s.state()
            if any(j['id']==active['id'] and j['status']=='RUNNING' and j['done']>0 for j in before['jobs']):break
            time.sleep(.01)
        check(any(j['id']==active['id'] and j['status']=='RUNNING' and j['done']>0 for j in before['jobs']),'checkpointed running fixture missing')
        # Group commit need not checkpoint other in-flight attempts. Persist them
        # explicitly for the foreign/legacy clock-history fixture; same_boot still SIGKILLs.
        s.stop(crash=mode=='same_boot')
        if mode!='same_boot':
            image_command(run,mode,s,completed);image_command(run,mode,s,active)
        s.start();after=s.wait({completed['id'],active['id']});stamp_contract(after)
        finished=next(j for j in after['jobs'] if j['id']==completed['id'])
        resumed=next(j for j in after['jobs'] if j['id']==active['id'])
        if mode=='same_boot':
            check(finished['completed']==old_record['completed'],'completed history was retimestamped')
        elif mode=='foreign_boot':
            check(resumed['timing_status']=='cross_boot' and resumed['duration_ms'] is None,'foreign boot duration compared')
            interrupted=[a for t in resumed['tiles'] for a in t['attempts'] if a['outcome']=='HOST_REBOOT']
            check(interrupted and all(a['end']==0 and a['duration_ms'] is None for a in interrupted),'cross-boot interruption got a fabricated end')
        else:
            check(finished['submitted']==finished['completed']==0 and finished['duration_ms'] is None,'legacy timestamps guessed as UTC')
            check(finished['submitted_monotonic']==9000000000 and finished['completed_monotonic']==8999999000,'legacy evidence lost')
            check(resumed['timing_status']=='legacy_unknown','legacy origin not marked unknown')
        s.verify(completed);s.verify(active)
        dump(run.evidence/(mode+'.json'),{'before':before,'after':after})
        s.stop()
        if mode=='legacy':check(image_command(run,'read',s,completed).startswith('OSJOB2'),'completed legacy metadata rewritten unnecessarily')
        run.passed(mode+': resumed data, explicit timing domains, cold reopen and exact references')

def wall_steps(run):
    preload=str(ROOT/'build/time_clock.so')
    if os.environ.get('OSLAB_BIN','').endswith('-asan'):
        preload=subprocess.check_output(['g++','-print-file-name=libasan.so'],text=True).strip()+':'+preload
    for direction in (-1,1):
        control=run.temp/f'clock-{direction}.txt';control.write_text('0')
        s=Server(run,'wall-'+str(direction),delay=400,timeout=700,environment={'LD_PRELOAD':preload,'OSLAB_CLOCK_OFFSET_FILE':str(control)}).start()
        job=s.job(127,125);before=s.state();worker=next(w for w in before['workers'] if w['job']==job['id'])
        os.kill(worker['pid'],signal.SIGSTOP);control.write_text(str(direction*3600000))
        start=time.monotonic();after=s.wait({job['id']},timeout=10);elapsed=time.monotonic()-start
        stamp_contract(after);check(elapsed<5,'wall clock step affected watchdog deadline')
        record=next(j for j in after['jobs'] if j['id']==job['id'])
        check(any(a['outcome']=='TIMEOUT' for t in record['tiles'] for a in t['attempts']),'stopped worker was not timed out')
        if direction<0:check(record['timing_status']=='wall_clock_adjusted' and record['duration_ms']>0,'wall reversal changed duration semantics')
        s.verify(job);dump(run.evidence/f'wall-{direction}.json',{'before':before,'after':after,'observed_seconds':elapsed})
        s.stop();run.passed(f'wall clock {direction:+d}h: watchdog, sessions, result and monotonic duration')

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--wall-only',action='store_true');args=parser.parse_args()
    check(ctypes.CDLL(None).prctl(36,1,0,0,0)==0,'subreaper setup')
    run=Run('timing-domains');ok=False
    try:
        if not args.wall_only:recover_cases(run)
        wall_steps(run);ok=True
    except BaseException:
        (run.evidence/'failure.log').write_text(traceback.format_exc());raise
    finally:run.finish(ok)
if __name__=='__main__':main()
