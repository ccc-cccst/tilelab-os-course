#!/usr/bin/env python3
"""Export measurement figures from retained raw evidence; no fabricated samples."""
from pathlib import Path
import csv
import argparse
import hashlib
import json
import statistics
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser();parser.add_argument('--policy-evidence',type=Path);parser.add_argument('--ipc-evidence',type=Path);parser.add_argument('--output',type=Path,default=ROOT/'evidence/figures');args=parser.parse_args()
if not args.policy_evidence:
    for candidate in sorted((ROOT/'evidence').glob('stage2-benchmarks-locality-aging-*'),reverse=True):
        if not (candidate/'scheduling.csv').is_file():continue
        with (candidate/'scheduling.csv').open() as f:policies={r['policy'] for r in csv.DictReader(f)}
        if len(policies)==4 and json.loads((candidate/'run.json').read_text(encoding='utf-8'))['status']=='PASS':
            args.policy_evidence=candidate;break
    if not args.policy_evidence:raise RuntimeError('No complete passing four-policy measurements')
POLICY=args.policy_evidence
IPC=args.ipc_evidence or ROOT/"evidence/stage3-ipc-metrics-20261207-224115-374"
OUT=args.output
OUT.mkdir(exist_ok=True)
plt.rcParams.update({"font.family":"DejaVu Sans","font.size":10,"axes.spines.top":False,
                     "axes.spines.right":False,"figure.dpi":160,"savefig.dpi":180})
BLUE,GREEN="#245bcc","#137d67"

def save(fig,name):
    for suffix in ("png","svg"):
        fig.savefig(OUT/f"{name}.{suffix}",bbox_inches="tight",facecolor="white")
    plt.close(fig)

with (POLICY/"cache.csv").open() as f:cache=list(csv.DictReader(f))
fig,ax=plt.subplots(figsize=(7,3.6),layout="constrained")
x=[int(r["capacity_blocks"]) for r in cache];y=[float(r["hit_rate"])*100 for r in cache]
ax.plot(x,y,"o-",color=BLUE,lw=2);ax.set_xscale("symlog",linthresh=4,base=2);ax.set_xticks(x,[str(v) for v in x]);ax.set_ylim(0,108);ax.set_xlabel("Cache capacity (4 KiB blocks)");ax.set_ylabel("Application cache hit rate (%)");ax.set_title("LRU with hot, warm and cold file accesses",loc="left",weight="bold");ax.grid(axis="y",alpha=.2)
for capacity in (4,8,16,32,64):
    i=x.index(capacity);ax.annotate(f'{y[i]:.1f}%',(capacity,y[i]),xytext=(0,10),textcoords='offset points',ha='center')
fig.supxlabel('Same 8,192 accesses, 48 files + root directory; empty cache at each capacity.',fontsize=9);save(fig,"cache-capacity")

with (POLICY/"scheduling.csv").open() as f:rows=list(csv.DictReader(f))
policies=["priority","fcfs","aging","fair"];labels=["Priority","FCFS","Aging","Fair 3:1"]
repeats=sorted({int(r['repetition']) for r in rows})
fig,axes=plt.subplots(1,3,figsize=(13.8,4.2),layout="constrained")
for ax,priority,metric,title,color,aggregate in [(axes[0],"high","waiting_ms","High-priority mean wait",BLUE,statistics.mean),(axes[1],"normal","turnaround_ms","Normal-priority mean turnaround",GREEN,statistics.mean),(axes[2],"normal","turnaround_ms","Slowest normal job per run",'#a46c21',max)]:
    means=[];deviations=[]
    for policy in policies:
        observations=[aggregate(float(r[metric]) for r in rows if r["policy"]==policy and r["priority"]==priority and int(r["repetition"])==repeat) for repeat in repeats]
        means.append(statistics.mean(observations));deviations.append(statistics.stdev(observations))
    bars=ax.bar(labels,means,color=color,width=.6,yerr=deviations,capsize=4);ax.bar_label(bars,fmt="%.1f",padding=6);ax.set_ylabel("Milliseconds");ax.set_title(title,loc="left",weight="bold",fontsize=11);ax.set_ylim(0,max(means)*1.3);ax.grid(axis="y",alpha=.2);ax.set_axisbelow(True)
aging_counts=[max(int(r['aging_dispatches']) for r in rows if r['policy']=='aging' and int(r['repetition'])==rep) for rep in repeats]
fig.supxlabel(f"4 workers, delay 0, aging {rows[0]['aging_ms']} ms; actual aging bypasses per run: {aging_counts}. Error bars: SD of {len(repeats)} run summaries.",fontsize=9);save(fig,"scheduling-policies")

with (IPC/"ipc.csv").open() as f:rows=list(csv.DictReader(f))
fig,axes=plt.subplots(1,2,figsize=(10,3.8),layout="constrained")
for mode,color,marker in [("socket",BLUE,"o"),("shm",GREEN,"s")]:
    means=[];sd=[]
    for count in (1,2,4,8):
        samples=[int(r["elapsed_ms"]) for r in rows if r["ipc"]==mode and int(r["workers"])==count]
        means.append(statistics.mean(samples));sd.append(statistics.stdev(samples))
    axes[0].errorbar([1,2,4,8],means,yerr=sd,label=mode,color=color,marker=marker,capsize=4,lw=1.8)
    axes[1].plot([1,2,4,8],[means[0]/v for v in means],label=mode,color=color,marker=marker,lw=1.8)
axes[0].set_title("4K blur transport and compute time",loc="left",weight="bold",fontsize=11);axes[0].set_ylabel("Milliseconds")
axes[1].set_title("Speedup relative to one worker",loc="left",weight="bold",fontsize=11);axes[1].set_ylabel("Speedup (times)")
for ax in axes:ax.set_xticks([1,2,4,8]);ax.set_xlabel("Real worker processes");ax.grid(alpha=.2);ax.legend(frameon=False)
fig.supxlabel("3840 x 2160, 510 tiles, three runs. This microbenchmark excludes HTTP and filesystem commits.",fontsize=9);save(fig,"ipc-scaling")
sources={'cache':POLICY/'cache.csv','scheduling':POLICY/'scheduling.csv','ipc':IPC/'ipc.csv'}
(OUT/"sources.json").write_text(json.dumps({'sources':{k:{'path':str(p),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for k,p in sources.items()},"generator":"tests/plot_metrics.py","matplotlib":matplotlib.__version__},indent=2))
print("Exported six measurement figures to",OUT)
