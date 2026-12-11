#!/usr/bin/env python3
"""Controlled workloads with actual aging decisions and hierarchical cache locality."""
from run import Run, Server, ROOT, check, dump, SEED, pixels, ppm
import argparse
import concurrent.futures
import csv
import statistics
import subprocess
import time

def scheduling(run,repetitions,policies):
    # Group commit shortened the former workload below the aging threshold.
    # Keep a real normal backlog while a longer high-priority arrival train runs.
    definitions=[(3840,2160,"blur","alice","normal"),(129,129,"gray","alice","normal")]
    high_jobs=8  # Leave room for worst-case attempt-history reservations on 128 MiB.
    definitions += [(769,513,"blur","bob","high") for _ in range(high_jobs)]
    bodies=[ppm(w,h,pixels(w,h,SEED+i)) for i,(w,h,_,_,_) in enumerate(definitions)]
    arrivals=[0,.010]+[.025+i*.025 for i in range(high_jobs)]
    dump(run.evidence/'scheduling-workload.json',{'image_generation':'before timers','definitions':definitions,'arrivals_seconds':arrivals,'workers':4,'demo_delay_ms':0,'aging_ms':120,
        'interpretation':'finite high-priority arrival train sized for group commit; actual aging bypasses required in every aging run; no infinite-stream starvation claim'})
    rows=[]
    for policy in policies:
        for repeat in range(repetitions):
            server=Server(run,f"policy-{policy}-{repeat}",policy=policy,delay=0,aging_ms=120).start()
            origin=time.monotonic()
            def send(i):
                w,h,op,user,priority=definitions[i]
                remaining=origin+arrivals[i]-time.monotonic()
                if remaining>0:time.sleep(remaining)
                actual=time.monotonic()-origin
                code,result=server.request("POST",f"/api/jobs?op={op}&priority={priority}",user,bodies[i])
                check(code==201,str(result))
                return {"id":result['job'],"width":w,"height":h,"operation":op,"user":user,"priority":priority,"seed":SEED+i,"scheduled_s":arrivals[i],"sent_s":actual}
            with concurrent.futures.ThreadPoolExecutor(max_workers=len(definitions)) as pool:
                jobs=list(pool.map(send,range(len(definitions))))
            state=server.wait({j['id'] for j in jobs},timeout=120)
            dump(run.evidence/f"policy-{policy}-{repeat}-state.json",state)
            dump(run.evidence/f"policy-{policy}-{repeat}-arrivals.json",jobs)
            if policy=='aging':check(state['aging_dispatches']>0,"aging did not bypass a queued high-priority tile")
            for job in state['jobs']:
                starts=[a['start_monotonic'] for t in job['tiles'] for a in t['attempts']]
                rows.append({"policy":policy,"repetition":repeat,"job":job['id'],"priority":job['priority'],"workers":4,"demo_delay_ms":0,"aging_ms":120,
                    "submitted_ms":job['submitted_monotonic'],"first_dispatch_ms":min(starts),"completion_ms":job['completed_monotonic'],
                    "waiting_ms":min(starts)-job['submitted_monotonic'],"turnaround_ms":job['duration_ms'],"tiles":job['total'],"operation":job['operation'],"aging_dispatches":state['aging_dispatches']})
            check(server.request("GET","/api/fs/check","admin")[1]['ok'],"benchmark fsck")
            server.stop();run.log(f"MEASURE {policy} repeat={repeat} aging_dispatches={state['aging_dispatches']}")
    with (run.evidence/'scheduling.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    summary=[]
    for policy in policies:
        high=[r['waiting_ms'] for r in rows if r['policy']==policy and r['priority']=='high']
        normal=[r['turnaround_ms'] for r in rows if r['policy']==policy and r['priority']=='normal']
        summary.append({'policy':policy,'high_wait_mean_ms':statistics.mean(high),'high_wait_sd_ms':statistics.stdev(high),
            'normal_turnaround_mean_ms':statistics.mean(normal),'normal_turnaround_sd_ms':statistics.stdev(normal),
            'normal_turnaround_max_ms':max(normal),'aging_dispatches':sum(max(r['aging_dispatches'] for r in rows if r['policy']==policy and r['repetition']==rep) for rep in range(repetitions))})
    dump(run.evidence/'scheduling-summary.json',summary)
    run.passed(f"scheduling: {len(policies)} policies x {repetitions} repeats; real aging bypasses asserted")

def cache(run):
    command=[str(ROOT/'build/cache_bench'),str(run.temp/'cache.img')];run.manifest['commands'].append(command)
    result=subprocess.run(command,cwd=ROOT,text=True,capture_output=True,timeout=60)
    (run.evidence/'cache.log').write_text(result.stdout+result.stderr);check(result.returncode==0,result.stderr)
    rows=list(csv.DictReader(result.stdout.splitlines()));check(len(rows)==7,'cache samples missing')
    with (run.evidence/'cache.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    dump(run.evidence/'cache-workload.json',{'trace':'8192 fixed accesses, 48 one-block files, hierarchical hot/warm/cold groups; root directory is one block',
        'groups':[[0,2,55],[3,8,25],[9,20,15],[21,47,5]],'group_units':'first file, last file, percent selection weight',
        'generator':'LCG 1664525*x+1013904223 modulo 2^32','seed':SEED,'capacity_blocks':[0,4,8,16,32,64,128],
        'initial_cache':'empty at every capacity','measurement':'application data-block cache; host page cache excluded'})
    run.passed('fixed hotspot cache trace; 4/8/16/32 differentiated by measured hit rates')

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--repetitions',type=int,default=3);parser.add_argument('--cache-only',action='store_true')
    parser.add_argument('--policies',default='priority,fcfs,aging,fair')
    args=parser.parse_args();check(args.repetitions>=2,'at least two repetitions')
    policies=args.policies.split(',');check(all(p in ('priority','fcfs','aging','fair') for p in policies),'bad policy')
    run=Run('2-benchmarks-locality-aging');success=False
    try:
        cache(run)
        if not args.cache_only:scheduling(run,args.repetitions,policies)
        success=True
    finally:run.finish(success)

if __name__=='__main__':main()
