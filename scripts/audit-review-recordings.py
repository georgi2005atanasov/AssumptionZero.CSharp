#!/usr/bin/env python3
"""Read-only raw audit of corrected campaigns; write derived evidence elsewhere.
Requires numpy and pandas. Run after measurements, never during them.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd

METRICS = {'frame_processing':'processing_ns', 'report_application':'report_application_ns',
           'report_delivery_and_apply':'report_delivery_and_apply_ns',
           'command_creation_to_response_apply':'command_creation_to_response_apply_ns'}
Q = np.array([.5,.9,.99,.999])
CURVE = np.unique(np.r_[np.linspace(.01,.9,30), 1-np.geomspace(.1,.0001,45),Q])

def require(ok, message):
    if not ok: raise ValueError(message)

def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def nearest(values,q):
    values=np.sort(values)
    require(len(values)>0,'Empty latency series')
    return values[np.maximum(0,np.ceil(np.array(q)*len(values)).astype(int)-1)]

def audit_run(job):
    phase, folder, item=job
    p=Path(folder)/item['file'];raw=p.with_name(p.name+'.samples.csv')
    d=json.loads(p.read_text());require(d['completed'],str(p))
    frame=pd.read_csv(raw,dtype={'metric':'category',**{k:'int64' for k in ['index','nanoseconds','start_monotonic_ns','end_monotonic_ns']}})
    require(list(frame.columns)==['metric','index','nanoseconds','start_monotonic_ns','end_monotonic_ns'],'Unexpected CSV schema '+str(raw))
    require(set(frame.metric)==set(METRICS),'Missing/unexpected raw series '+str(raw))
    rec=dict(phase=phase,run=int(item['label'].split('-')[1]),language=item['language'],
             json_file=p.name,json_sha256=sha(p),csv_sha256=sha(raw),csv_bytes=raw.stat().st_size,rows=len(frame),
             cpu_s=d['cpu_nanoseconds']/1e9,rss_mib=d['resident_bytes']/2**20,
             duration_s=d['measured_duration_ns']/1e9,voluntary=d['scheduling']['voluntary'],involuntary=d['scheduling']['involuntary'],
             threads_start=d['scheduling']['start']['os_threads'],threads_end=d['scheduling']['end']['os_threads'],
             gc_pause_ms=d.get('gc',{}).get('total_pause_ns'),allocated_bytes=d['allocated_bytes'],
             measured_work=d['measured_work'],total_work=d['total_work'],metrics={},blocks=[])
    if rec['gc_pause_ms'] is not None:rec['gc_pause_ms']/=1e6
    for metric,part in frame.groupby('metric',observed=True,sort=False):
        v=part.nanoseconds.to_numpy();start=part.start_monotonic_ns.to_numpy();end=part.end_monotonic_ns.to_numpy()
        require(np.array_equal(part['index'],np.arange(len(v))),f'Non-contiguous index {raw} {metric}')
        require(np.all(v>=0) and np.all(start>0) and np.all(end-start==v),f'Timestamp/duration mismatch {raw} {metric}')
        orig=d[METRICS[metric]]
        require(len(v)==orig['count'] and nearest(v,[.5,.99,.999,1]).tolist()==[orig[k] for k in ['p50','p99','p999','maximum']],f'Raw/summary mismatch {raw} {metric}')
        rec['metrics'][metric]=dict(count=len(v),p4_us=(nearest(v,Q)/1000).tolist(),curve_us=(nearest(v,CURVE)/1000).tolist())
        if metric=='frame_processing':
            require(len(v)==450000,'Wrong measured frame count')
            rec['blocks']=[(nearest(block,Q)/1000).tolist() for block in v.reshape(18,25000)]
        if metric in ['report_application','report_delivery_and_apply']:
            require(len(v)==d['measured_work']['reports'],'Report sample/work count mismatch')
    require(rec['metrics']['command_creation_to_response_apply']['count']<=d['measured_work']['commands'], 'Too many command response samples')
    return rec

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('campaign',type=Path);parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--workers',type=int,default=3)
    args=parser.parse_args();out=args.out.resolve();out.mkdir(parents=True,exist_ok=True)
    require(not (out/'raw-run-summaries.jsonl').exists(),'Output already audited or partially audited; choose a fresh output folder.')
    spec=importlib.util.spec_from_file_location('protocol',Path(__file__).with_name('review-protocol.py'))
    protocol=importlib.util.module_from_spec(spec);spec.loader.exec_module(protocol)
    jobs=[];summary={};evidence={};baselines=[];provenances={}
    for phase,count,affinity in [('single-cpu-50',50,'2'),('whole-core-500',500,'2,3')]:
        folder=args.campaign.resolve()/phase
        summary[phase]=protocol.native.validate_results(folder,count,affinity=affinity)
        campaign=json.loads((folder/'closed-loop-comparison.json').read_text())
        require(campaign['exact_deterministic_equivalence'] and campaign['baseline_repetitions']==5,'Protocol mismatch')
        expected=[('correctness','CSharp'),('correctness','Rust'),('repeat-correctness','Rust'),('repeat-correctness','CSharp')]
        for prefix,n in [('baseline',5),('run',count)]:
            for i in range(1,n+1):expected.extend((f'{prefix}-{i}',lang) for lang in (['CSharp','Rust'] if i%2 else ['Rust','CSharp']))
        require([(r['label'],r['language']) for r in campaign['runs']]==expected,'Non-alternating run order')
        results={}
        for item in campaign['runs']:
            p=folder/item['file'];d=json.loads(p.read_text());results[item['label'],item['language']]=d
            protocol.validate_telemetry(d,len(affinity.split(',')))
            require(d['language']==item['language'] and d['mode']==item['mode'],'Result identity mismatch')
            if item['mode']=='async':
                ex=json.loads(p.with_name(p.stem+'-exchange.json').read_text())
                for k in ['accepted','rejected','fills','cancels']:require(ex[k]==d['total_work'][k],'Exchange/client count mismatch')
            if item['label'].startswith('run-'):jobs.append((phase,str(folder),item))
            if item['label'].startswith('baseline-'):
                baselines.append(dict(phase=phase,language=item['language'],label=item['label'],cpu_s=d['cpu_nanoseconds']/1e9,rss_mib=d['resident_bytes']/2**20,
                                      gc_pause_ms=d['gc']['total_pause_ns']/1e6 if 'gc' in d else None,measured_work=d['measured_work'],
                                      voluntary=d['scheduling']['voluntary'],involuntary=d['scheduling']['involuntary']))
        for i,diff in enumerate(campaign['paired_measured_work_differences'],1):
            require(diff==dict(pair=i,direction='Rust minus CSharp',values={k:results[f'run-{i}','Rust']['measured_work'][k]-results[f'run-{i}','CSharp']['measured_work'][k] for k in protocol.native.EXPECTED}),'Paired work mismatch')
        prov=json.loads((folder/'provenance.json').read_text());provenances[phase]=prov
        require(prov['exit_code']==0 and prov['recording_file_sha256']==protocol.RECORDING,'Provenance/input mismatch')
        require(prov['app_cpus']==list(map(int,affinity.split(','))) and prov['simulator_cpus']==protocol.SIMULATOR_CPUS,'Affinity mismatch')
        require(prov['simulator_revision']==prov['csharp_revision']==campaign['simulator_revision'] and prov['simulator_binary_sha256']==campaign['simulator_sha256'],'Simulator provenance mismatch')
        for edge in ['start','end']:protocol.validate_policy(prov['cpu_policy_'+edge],[2,3,*protocol.SIMULATOR_CPUS])
        for p in sorted(folder.iterdir()):
            if p.is_file() and not p.name.endswith('.samples.csv'):evidence[phase+'/'+p.name]=sha(p)
    before,after=[provenances[p] for p in ['single-cpu-50','whole-core-500']]
    for key in ['sources','artifacts','csharp_revision','rust_revision','dotnet_info','rust_build','runtime_environment','recording_file_sha256']:
        require(before[key]==after[key],'Changed between phases: '+key)
    # Compare observed power-policy settings at all four endpoints, not instantaneous frequency.
    snapshots=[p['cpu_policy_'+edge] for p in provenances.values() for edge in ['start','end']]
    for cpu in [2,3,*protocol.SIMULATOR_CPUS]:
        for field in ['scaling_governor','scaling_min_freq','scaling_max_freq','energy_performance_preference']:
            values=[p['cpus'][str(cpu)].get('cpufreq/'+field) for p in snapshots]
            require(all(v==values[0] for v in values),'Power policy changed across snapshots')
    # Hash the measured files still present locally before introducing analysis changes.
    for key in ['sources','artifacts']:
        for name,digest in after[key].items():require(sha(Path(name))==digest,'Measured source/binary changed: '+name)
    (out/'metadata-validation.json').write_text(json.dumps(dict(phases=summary,identical_sources_and_binaries=True,source_and_binary_hashes_still_match=True,
        all_sessions_have_required_telemetry=True,exchange_counts_reconcile=True,power_policy_unchanged_at_four_snapshots=True,
        caveat='Snapshots do not establish continuous policy, thermal, frequency or competing-workload stability.'),indent=2))
    (out/'baseline-sessions.json').write_text(json.dumps(baselines,indent=2))
    (out/'evidence-sha256.json').write_text(json.dumps(evidence,indent=2))
    total=0;rows=0;bytes_read=0
    with ProcessPoolExecutor(max_workers=args.workers) as pool, (out/'raw-run-summaries.jsonl').open('w') as f:
        for r in pool.map(audit_run,jobs,chunksize=1):
            f.write(json.dumps(r)+'\n');f.flush();total+=1;rows+=r['rows'];bytes_read+=r['csv_bytes']
            if total%25==0:print(f'Raw audit: {total}/{len(jobs)} runs, {rows:,} rows validated',flush=True)
    (out/'raw-validation.json').write_text(json.dumps(dict(timed_runs=total,rows=rows,csv_bytes=bytes_read,
        all_four_series_validated=True,checked=['metric set','contiguous indices','nonnegative durations','end minus start equals duration','counts','nearest-rank P50/P99/P99.9/maximum','report counts match measured work','SHA256 per CSV and JSON'],
        warmup_samples_available=False,percentiles='Nearest rank within each run; no pooling of individual samples across runs.',q_curve=CURVE.tolist()),indent=2))
    print('Raw audit COMPLETE',total,rows,flush=True)

if __name__=='__main__':main()
