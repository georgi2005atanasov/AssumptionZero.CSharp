#!/usr/bin/env python3
"""Separate, reproducible post-campaign estimates for the five-variant AOT study."""
import argparse
import csv
import datetime as dt
import json
from pathlib import Path
import numpy as np

VARIANTS = ['jit-default','jit-zero','aot-default','aot-zero','rust']
METRICS = {'cpu_s': ('cpu_nanoseconds',1e9), 'rss_mib': ('resident_bytes',2**20),
    'duration_s':('measured_duration_ns',1e9), 'allocated_mib':('allocated_bytes',2**20),
    'commands':('measured_work.commands',1), 'reports':('measured_work.reports',1),
    'fills':('measured_work.fills',1), 'accepted':('measured_work.accepted',1),
    'rejected':('measured_work.rejected',1), 'cancels':('measured_work.cancels',1),
    'decisions':('measured_work.decisions',1), 'ready_decisions':('measured_work.ready_decisions',1)}
for prefix,field in [('frame','processing_ns'),('application','report_application_ns'),
                     ('response','command_creation_to_response_apply_ns'),('delivery','report_delivery_and_apply_ns')]:
    for pct in ['p50','p90','p99','p999']:
        METRICS[prefix+'_'+pct+'_us']=(field+'.'+pct,1000)
CONTRASTS = {'aot_minus_jit_default': [('aot-default',1),('jit-default',-1)],
    'aot_minus_jit_zero': [('aot-zero',1),('jit-zero',-1)],
    'jit_zero_minus_default': [('jit-zero',1),('jit-default',-1)],
    'aot_zero_minus_default': [('aot-zero',1),('aot-default',-1)],
    'aot_zero_minus_rust': [('aot-zero',1),('rust',-1)],
    'jit_zero_minus_rust': [('jit-zero',1),('rust',-1)],
    'deployment_spin_interaction': [('aot-zero',1),('aot-default',-1),('jit-zero',-1),('jit-default',1)]}


def get(d,path):
    for key in path.split('.'):d=d[key]
    return d


def describe(x):
    x=np.asarray(x,dtype=float)
    return dict(n=len(x),median=float(np.median(x)),minimum=float(np.min(x)),maximum=float(np.max(x)),
                q25=float(np.quantile(x,.25)),q75=float(np.quantile(x,.75)))


def resample_indices(cycles, segment, repetitions=5000):
    # Keep both adjacent, reverse-order blocks together. Resample circular
    # segments of the 125 cycles, then expand back to the original 250 blocks.
    rng=np.random.default_rng(20261210+segment)
    starts=rng.integers(0,cycles,size=(repetitions,int(np.ceil(cycles/segment))))
    selected=((starts[:,:,None]+np.arange(segment))%cycles).reshape(repetitions,-1)[:,:cycles]
    return (selected[:,:,None]*2+np.arange(2)).reshape(repetitions,-1)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('campaign',type=Path);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--earlier',type=Path);a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    if a.out.resolve().is_relative_to(a.campaign.resolve()):raise ValueError('Keep source campaign immutable')
    plan=json.loads((a.campaign/'plan.json').read_text());status=json.loads((a.campaign/'status.json').read_text())
    if status['state']!='complete':raise ValueError('Primary analysis requires a complete campaign')
    rows=[]
    for b,order in enumerate(plan['blocks'],1):
        for variant in VARIANTS:
            label=f'block-{b}-{variant}';lang='Rust' if variant=='rust' else 'CSharp'
            if label not in status['completed']:raise ValueError('Missing stage '+label)
            d=json.loads((a.campaign/label/f'run-1-{lang}.json').read_text())
            e=json.loads((a.campaign/label/f'run-1-{lang}-exchange.json').read_text())
            row=dict(block=b,variant=variant,position=order.index(variant)+1,
                **{k:get(d,path)/div for k,(path,div) in METRICS.items()},sender_lateness_p99_us=e['sender_lateness_p99_ns']/1000,
                gc_pause_ms=d.get('gc',{}).get('total_pause_ns',float('nan'))/1e6,
                voluntary_context_switches=d['scheduling']['voluntary'],involuntary_context_switches=d['scheduling']['involuntary'])
            rows.append(row)
    fields=list(METRICS)+['sender_lateness_p99_us','voluntary_context_switches','involuntary_context_switches']
    by={v:{k:np.array([r[k] for r in rows if r['variant']==v]) for k in fields} for v in VARIANTS}
    summary={v:{k:describe(x) for k,x in values.items()} for v,values in by.items()}
    for v in VARIANTS[:-1]:summary[v]['gc_pause_ms']=describe([r['gc_pause_ms'] for r in rows if r['variant']==v])
    with (a.out/'run-summary.csv').open('w') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    indices={length:resample_indices(len(plan['blocks'])//2,length) for length in [1,5,25]}
    contrasts={}
    for name,terms in CONTRASTS.items():
        contrasts[name]={}
        for metric in fields:
            diff=sum(coefficient*by[variant][metric] for variant,coefficient in terms)
            ci={str(length):np.quantile(np.median(diff[idx],axis=1),[.025,.975]).tolist()
                for length,idx in indices.items()}
            cycle=diff.reshape(-1,2).mean(axis=1)
            acf=float(np.corrcoef(cycle[:-1],cycle[1:])[0,1]) if np.std(cycle)>0 else None
            contrasts[name][metric]=dict(**describe(diff),ci95_by_segment_cycles=ci,
                negative_blocks=int(np.sum(diff<0)),positive_blocks=int(np.sum(diff>0)),
                cycle_mean_lag1_autocorrelation=acf,
                quarter_medians=[float(np.median(x)) for x in np.array_split(diff,4)],differences=diff.tolist())
        if len(terms)==2:
            left,right=terms[0][0],terms[1][0]
            before=np.array([order.index(left)<order.index(right) for order in plan['blocks']])
            for metric in fields:
                diff=by[left][metric]-by[right][metric]
                contrasts[name][metric]['order_strata']={
                    'left_before_right':describe(diff[before]),'left_after_right':describe(diff[~before])}
    earlier=None
    if a.earlier:
        old=json.loads((a.earlier/'status.json').read_text())
        complete=[b for b in range(1,251) if all(f'block-{b}-{v}' in old['completed'] for v in VARIANTS)]
        earlier=dict(path=str(a.earlier.resolve()),state=old['state'],error=old.get('error'),
            complete_blocks=len(complete),included_in_primary=False,
            scope='Separate descriptive comparison of completed reports; earlier raw streams have not undergone the full publication audit.',
            variants={})
        for v in VARIANTS:
            lang='Rust' if v=='rust' else 'CSharp'
            ds=[json.loads((a.earlier/f'block-{b}-{v}'/f'run-1-{lang}.json').read_text()) for b in complete]
            earlier['variants'][v]={k:describe([get(d,path)/div for d in ds])
                for k,(path,div) in METRICS.items()}
    report=dict(campaign=str(a.campaign.resolve()),method={
        'estimand':'Median of within-block differences; group medians are descriptive and their differences need not equal paired medians.',
        'bootstrap':'5000 circular resamples of consecutive reverse-order cycles (two complete five-variant blocks per cycle). Primary segment: five cycles (ten blocks); sensitivity: one and 25 cycles.',
        'intervals':'Exploratory pointwise 95% percentile intervals, not simultaneous, not a population of workloads.',
        'seed_base':20261210,'post_campaign_analysis':True},
        runs=len(rows),blocks=len(plan['blocks']),
        elapsed_hours=(dt.datetime.fromisoformat(status['final_host']['utc'])-dt.datetime.fromisoformat(plan['initial_host']['utc'])).total_seconds()/3600,
        variants=summary,contrasts=contrasts,earlier_attempt=earlier)
    (a.out/'publication-analysis.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
    audit_path=a.out/'stage-audit.jsonl'
    if audit_path.exists():
        bounds={};missing=[]
        for line in audit_path.read_text().splitlines():
            stage=json.loads(line)
            if not stage['stage'].startswith('block-'):continue
            _,block,variant=stage['stage'].split('-',2)
            d=stage['reports'][0];c=d['response_window_censoring'];bounds[int(block),variant]=c
            if c['missing_at_end']:
                missing.append((c['missing_at_end'],c['p99_upper_bound_ns']-
                    d['raw_checks']['command_creation_to_response_apply']['p99']))
        sensitivity=dict(affected_runs=len(missing),excluded_first_responses=sum(x[0] for x in missing),
            maximum_upward_shift_in_run_p99_ns=max((x[1] for x in missing),default=0),paired_median_bounds_us={})
        for spin in ['default','zero']:
            lower=[(bounds[b,'aot-'+spin]['p99_lower_bound_ns']-bounds[b,'jit-'+spin]['p99_upper_bound_ns'])/1000 for b in range(1,251)]
            upper=[(bounds[b,'aot-'+spin]['p99_upper_bound_ns']-bounds[b,'jit-'+spin]['p99_lower_bound_ns'])/1000 for b in range(1,251)]
            sensitivity['paired_median_bounds_us'][spin]=[float(np.median(lower)),float(np.median(upper))]
        (a.out/'response-window-sensitivity.json').write_text(json.dumps(sensitivity,indent=2)+'\n')
    for v in VARIANTS:
        print(v,{k:round(summary[v][k]['median'],4) for k in ['cpu_s','rss_mib','frame_p99_us','response_p99_us','delivery_p999_us','commands','reports']},flush=True)
    for name in CONTRASTS:
        print(name,{k:[round(contrasts[name][k]['median'],5),contrasts[name][k]['ci95_by_segment_cycles']['5']] for k in ['cpu_s','rss_mib','frame_p99_us','response_p99_us']},flush=True)


if __name__=='__main__':main()
