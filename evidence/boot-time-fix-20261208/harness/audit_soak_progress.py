#!/usr/bin/env python3
"""Read-only prefix audit; an open gzip stream is not a completed soak."""
import datetime,gzip,json
from audit_current import ART,timing,read,require
rows={}
for ipc in ('socket','shm'):
    progress=read(ART/(ipc+'-soak-progress.json'));folder=__import__('pathlib').Path(progress['evidence'])
    samples=jobs=attempts=0
    try:
        with gzip.open(folder/'batch-states.jsonl.gz','rt') as stream:
            for line in stream:
                j,a=timing(json.loads(line)['state']);samples+=1;jobs+=j;attempts+=a
    except EOFError:
        require(not (ART/(ipc+'-soak-results.json')).exists(),'completed gzip is truncated')
    rows[ipc]={'status':'PREFIX_ONLY','state_samples_rechecked':samples,'job_timing_observations':jobs,'attempt_timing_observations':attempts,'progress_at_start':progress}
result={'time':datetime.datetime.now().astimezone().isoformat(),'scope':'observed completed records in actively written gzip streams; not a final acceptance','results':rows}
(ART/'soak-midpoint-timing-audit.json').write_text(json.dumps(result,indent=2));print(json.dumps({k:{n:v[n] for n in ('status','state_samples_rechecked','job_timing_observations','attempt_timing_observations')} for k,v in rows.items()}))
