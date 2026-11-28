#!/usr/bin/env python3
"""Paired inference and descriptive diagnostics from independently audited recordings."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import numpy as np
import pandas as pd

QUANTILES=[50,90,99,99.9]
LABELS={'frame_processing':'Frame processing','report_application':'Report application',
        'report_delivery_and_apply':'Delivery and apply','command_creation_to_response_apply':'Command to response'}
SEED=20261127
REPS=2000

def summary(v):
    if all(x is None for x in v):return None
    assert all(x is not None for x in v), 'Mixed available/unavailable observations'
    return dict(n=len(v),median=float(np.median(v)),p5=float(np.quantile(v,.05)),p95=float(np.quantile(v,.95)),minimum=float(np.min(v)),maximum=float(np.max(v)))

def hl(d):
    i,j=np.triu_indices(len(d));return float(np.median((d[i]+d[j])/2))

def paired(c,r,indices):
    d=r-c;i,j=np.triu_indices(len(d));ci={}
    for length,ix in indices.items():
        boot=[]
        for start in range(0,len(ix),16):
            b=d[ix[start:start+16]]
            walsh=(b[:,i]+b[:,j])/2
            boot.extend(np.median(walsh,axis=1,overwrite_input=True))
        ci[str(length)]=np.quantile(boot,[.025,.975]).tolist()
    lag=float(np.corrcoef(d[:-1],d[1:])[0,1]) if np.std(d)>0 else None
    drift=float(pd.Series(np.arange(len(d))).rank().corr(pd.Series(d).rank())) if np.std(d)>0 else None
    return dict(csharp=summary(c),rust=summary(r),hl=hl(d),median_paired=float(np.median(d)),ci=ci,
                change_pct=100*(float(np.median(r))/float(np.median(c))-1),rust_lower=int((d<0).sum()),ties=int((d==0).sum()),
                lag1=lag,spearman_order=drift)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('audit',type=Path);args=p.parse_args();out=args.audit
    audit=json.loads((out/'raw-validation.json').read_text())
    raw=out/'raw-run-summaries.jsonl';records=[json.loads(line) for line in raw.read_text().splitlines()]
    assert len(records)==audit['timed_runs']
    phases=[]
    for phase in sorted({r['phase'] for r in records}):
        rows=[r for r in records if r['phase']==phase]
        assert len(rows)%2==0
        n=len(rows)//2
        if n>=50:phases.append((phase,n))
    assert phases, 'No full campaign phases (at least 50 pairs)'
    baselines=json.loads((out/'baseline-sessions.json').read_text())
    metrics=[('cpu_s','Process CPU','s'),('rss_mib','Resident memory','MiB')]+[(f'{key}.{q}',label+f' P{percent}','µs') for key,label in LABELS.items() for q,percent in enumerate(QUANTILES)]
    def value(rec,key):
        if '.' not in key:return rec[key]
        metric,q=key.split('.');return rec['metrics'][metric]['p4_us'][int(q)]
    result=dict(seed=SEED,replicates=REPS,interval='95% percentile',estimator='Paired Hodges–Lehmann median of Walsh averages including diagonal',
                resampling='Resample paired differences in recorded pair order; circular blocks of 10 primary; IID and shorter/longer block sensitivity.',
                source_raw_summary_sha256=hashlib.sha256(raw.read_bytes()).hexdigest(),phases={})
    path=out/'paired-statistics.json'
    if path.exists():
        old=json.loads(path.read_text());assert old['source_raw_summary_sha256']==result['source_raw_summary_sha256'];result=old
    for phase,n in phases:
        rows=[r for r in records if r['phase']==phase];by={(r['language'],r['run']):r for r in rows}
        assert len(by)==2*n
        rng=np.random.default_rng(SEED+n);indices={}
        for length in ([1,5,10] if n==50 else [1,10,50]):
            starts=rng.integers(0,n,(REPS,math.ceil(n/length)))
            indices[length]=((starts[:,:,None]+np.arange(length))%n).reshape(REPS,-1)[:,:n]
        phaseout=result['phases'].setdefault(phase,dict(pairs=n,metrics={}))
        for key,label,unit in metrics:
            if key in phaseout['metrics']:continue
            c=np.array([value(by['CSharp',i],key) for i in range(1,n+1)])
            r=np.array([value(by['Rust',i],key) for i in range(1,n+1)])
            phaseout['metrics'][key]=dict(label=label,unit=unit,**paired(c,r,indices))
            path.write_text(json.dumps(result,indent=2,allow_nan=False))
            print('Paired statistics:',phase,label,flush=True)
        phaseout['resources']={lang:{key:summary([r[key] for r in rows if r['language']==lang]) for key in ['cpu_s','rss_mib','duration_s','voluntary','involuntary','threads_start','threads_end']+(['gc_pause_ms','allocated_bytes'] if lang=='CSharp' else [])} for lang in ['CSharp','Rust']}
        phaseout['work']={key:dict(csharp=summary([by['CSharp',i]['measured_work'][key] for i in range(1,n+1)]),rust=summary([by['Rust',i]['measured_work'][key] for i in range(1,n+1)]),paired=summary([by['Rust',i]['measured_work'][key]-by['CSharp',i]['measured_work'][key] for i in range(1,n+1)])) for key in rows[0]['measured_work']}
        phaseout['timing_disabled']={}
        for lang in ['CSharp','Rust']:
            b=[r for r in baselines if r['phase']==phase and r['language']==lang]
            phaseout['timing_disabled'][lang]={}
            for key in ['cpu_s','rss_mib','voluntary','involuntary']+(['gc_pause_ms'] if lang=='CSharp' else []):
                resource=phaseout['resources'][lang][key];off=summary([r[key] for r in b])
                if resource is None and off is None:
                    phaseout['timing_disabled'][lang][key]=None
                    continue
                assert resource is not None and off is not None
                timed=resource['median']
                phaseout['timing_disabled'][lang][key]=dict(off=off,timed_median=timed,median_change_pct=100*(timed/off['median']-1),interpretation='Separate groups; five disabled runs at start, not a paired causal overhead estimate.')
        # Descriptive checks for ordering and runtime variation, without fitting a causal model.
        phaseout['chronology']={}
        for lang in ['CSharp','Rust']:
            phaseout['chronology'][lang]={}
            for key,_,_ in metrics:
                seq=np.array([value(by[lang,i],key) for i in range(1,n+1)])
                q=max(1,n//4)
                first=float(np.median(seq[:q]));last=float(np.median(seq[-q:]))
                phaseout['chronology'][lang][key]=dict(first_quarter_median=first,last_quarter_median=last,change_pct=100*(last/first-1),spearman_order=float(pd.Series(seq).rank().corr(pd.Series(np.arange(n)).rank())))
        path.write_text(json.dumps(result,indent=2,allow_nan=False))
    table=[]
    for phase,pdata in result['phases'].items():
        for key,s in pdata['metrics'].items():
            table.append(dict(phase=phase,metric=key,label=s['label'],unit=s['unit'],pairs=pdata['pairs'],
                csharp_median=s['csharp']['median'],csharp_p5=s['csharp']['p5'],csharp_p95=s['csharp']['p95'],
                rust_median=s['rust']['median'],rust_p5=s['rust']['p5'],rust_p95=s['rust']['p95'],
                hl_rust_minus_csharp=s['hl'],ci_low_block10=s['ci']['10'][0],ci_high_block10=s['ci']['10'][1],median_paired=s['median_paired'],
                change_pct_ratio_of_medians=s['change_pct'],pairs_rust_lower=s['rust_lower'],ties=s['ties'],lag1=s['lag1'],spearman_order=s['spearman_order']))
    def writecsv(name,rows):
        with (out/name).open('w',newline='') as f:w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    writecsv('paired-effects.csv',table)
    writecsv('per-run-quantiles.csv',[dict(phase=r['phase'],language=r['language'],run=r['run'],**{key:value(r,key) for key,_,_ in metrics}) for r in records])
    work=[]
    for phase,n in phases:
        by={(r['language'],r['run']):r for r in records if r['phase']==phase}
        for i in range(1,n+1):work.append(dict(phase=phase,pair=i,**{k:by['Rust',i]['measured_work'][k]-by['CSharp',i]['measured_work'][k] for k in by['Rust',i]['measured_work']}))
    writecsv('paired-work.csv',work)
    print('Statistics COMPLETE',flush=True)

if __name__=='__main__':main()
