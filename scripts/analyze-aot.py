#!/usr/bin/env python3
"""Summarize only complete five-variant blocks; never pool samples across runs."""
import argparse
import csv
import json
from pathlib import Path
import statistics as st

VARIANTS=['jit-default','jit-zero','aot-default','aot-zero','rust']
METRICS={'cpu_seconds':('cpu_nanoseconds',1e9),'rss_mib':('resident_bytes',2**20),
 'frame_p99_us':('processing_ns.p99',1000),'frame_p999_us':('processing_ns.p999',1000),
 'response_p99_us':('command_creation_to_response_apply_ns.p99',1000),
 'response_p999_us':('command_creation_to_response_apply_ns.p999',1000),
 'commands':('measured_work.commands',1),'reports':('measured_work.reports',1),
 'decisions':('measured_work.decisions',1),'ready_decisions':('measured_work.ready_decisions',1)}

def value(d,key,divisor):
    for part in key.split('.'):d=d[part]
    return d/divisor

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('folder',type=Path);a=p.parse_args()
    status=json.loads((a.folder/'status.json').read_text());plan=json.loads((a.folder/'plan.json').read_text())
    rows=[];complete=[]
    for block,order in enumerate(plan['blocks'],1):
        if not all(f'block-{block}-{v}' in status['completed'] for v in VARIANTS):continue
        complete.append(block)
        for variant in VARIANTS:
            lang='Rust' if variant=='rust' else 'CSharp'
            d=json.loads((a.folder/f'block-{block}-{variant}'/f'run-1-{lang}.json').read_text())
            rows.append(dict(block=block,variant=variant,**{k:value(d,*spec) for k,spec in METRICS.items()}))
    if not rows:raise RuntimeError('No complete five-variant block is available.')
    summaries={v:{k:dict(median=st.median(r[k] for r in rows if r['variant']==v),
        minimum=min(r[k] for r in rows if r['variant']==v),maximum=max(r[k] for r in rows if r['variant']==v))
        for k in METRICS} for v in VARIANTS}
    paired={}
    by={(r['block'],r['variant']):r for r in rows}
    for name,left,right in [('aot_minus_jit_default','aot-default','jit-default'),
        ('aot_minus_jit_zero','aot-zero','jit-zero'),('jit_zero_minus_default','jit-zero','jit-default'),
        ('aot_zero_minus_default','aot-zero','aot-default'),('aot_zero_minus_rust','aot-zero','rust')]:
        paired[name]={k:dict(median=st.median(by[b,left][k]-by[b,right][k] for b in complete),
            differences=[by[b,left][k]-by[b,right][k] for b in complete]) for k in METRICS}
    result=dict(state=status['state'],complete_blocks=complete,runs=len(rows),descriptive=True,
        interpretation='Run-level medians and matched block differences; no saturation claim or pooled-sample inference.',
        variants=summaries,paired=paired)
    (a.folder/'summary.json').write_text(json.dumps(result,indent=2)+'\n')
    with (a.folder/'run-summary.csv').open('w') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    print(f'{len(complete)} complete blocks; {len(rows)} runs. Campaign: {status["state"]}.')
    for v in VARIANTS:
        r=summaries[v];print(f'{v:12s} CPU {r["cpu_seconds"]["median"]:.3f} s; RSS {r["rss_mib"]["median"]:.2f} MiB; response P99 {r["response_p99_us"]["median"]:.3f} us')

if __name__=='__main__':main()
