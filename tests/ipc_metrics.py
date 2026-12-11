#!/usr/bin/env python3
from run import Run, Server, ROOT, BIN, SEED, check, dump, pixels, ppm
import csv
import hashlib
import subprocess
import time

def main():
    run=Run("3-ipc-metrics");success=False;rows=[]
    try:
        for mode in ("socket","shm"):
            for workers in (1,2,4,8):
                for repetition in range(3):
                    command=[str(ROOT/"build/ipc_bench"),str(BIN),mode,str(workers),str(repetition)]
                    run.manifest["commands"].append(command)
                    result=subprocess.run(command,cwd=ROOT,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=120)
                    (run.evidence/f"{mode}-{workers}-{repetition}.stderr.log").write_text(result.stderr)
                    check(result.returncode==0,result.stderr)
                    row=next(csv.DictReader(["ipc,workers,repetition,width,height,elapsed_ms,tiles,transport_pixel_bytes,bit_exact",result.stdout.strip()]))
                    rows.append(row);run.log("MEASURE IPC "+result.stdout.strip())
            command=["strace","-f","-c","-e","trace=read,write,sendto,recvfrom,pread64,pwrite64","-o",str(run.evidence/f"strace-{mode}.txt"),str(ROOT/"build/ipc_bench"),str(BIN),mode,"4","trace"]
            result=subprocess.run(command,cwd=ROOT,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=120)
            check(result.returncode==0,result.stderr)
        with (run.evidence/"ipc.csv").open("w",newline="") as f:
            writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
        dump(run.evidence/"ipc-workload.json",{"width":3840,"height":2160,"operation":"blur","kernel":[1,4,6,4,1],"tile_edge":128,"demo_delay_ms":0,
              "input_generator":"byte[i] = (i*71+i/511)%256","timer":"after process creation and serial reference, before first tile dispatch; includes initial exec readiness",
              "includes":["halo extraction","IPC","worker computation","result CRC","stitching"],"excludes":["HTTP","custom filesystem","image codecs","serial reference"],
              "shared_memory":"eliminates socket transfer of pixel payload; user-space memcpy operations remain",
              "strace_limit":"system-call counts/time do not measure kernel copy time directly"})
        # Separately measure the actual complete HTTP/storage path on 4K images.
        body=ppm(3840,2160,pixels(3840,2160,SEED))
        dump(run.evidence/'end-to-end-workload.json',{'input_generated_before_timer':True,'timer':'before POST through observed completion; excludes reference calculation','width':3840,'height':2160,'operation':'gray'})
        end_to_end=[]
        for mode in ("socket","shm"):
            server=Server(run,"e2e-"+mode,ipc=mode,delay=0).start()
            start=time.monotonic()
            code,response=server.request('POST','/api/jobs?op=gray&priority=normal','alice',body);check(code==201,str(response))
            job={'id':response['job'],'width':3840,'height':2160,'operation':'gray','seed':SEED,'user':'alice'}
            server.wait({job["id"]},timeout=120);elapsed=(time.monotonic()-start)*1000
            actual=server.verify(job)
            end_to_end.append({"ipc":mode,"workers":4,"width":3840,"height":2160,"operation":"gray","submit_to_completion_ms":elapsed,"sha256":hashlib.sha256(actual).hexdigest()})
            server.stop()
        check(end_to_end[0]["sha256"]==end_to_end[1]["sha256"],"4K engine result parity")
        dump(run.evidence/"end-to-end.json",end_to_end)
        run.passed("Stage 3 IPC: 4K blur, socket/shared memory, 1/2/4/8 workers × 3, bit-exact serial parity and strace; separate 4K full-path grayscale parity")
        success=True
    finally:run.finish(success)

if __name__=="__main__":main()
