#!/usr/bin/env python3
"""Audit returned native Windows review archives after safe extraction and checksum verification.
Writes derived evidence only. Reuses the exact raw-series audit used for Linux.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
import importlib.util
import json
from pathlib import Path
import sys


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod

raw = load('review_raw', 'audit-review-recordings.py')
native = load('review_native', 'native-campaign.py')
require = raw.require
RECORDING = 'ff2e9b133633028334f844ea75e7f7846cb003656cad2079085706ef1b9245bf'
REVISIONS = {'csharp': 'f4ce8316e1dae51cf1a1c470accc951d4e1c0d73', 'rust': '088747495674dd459a4e77177c2a559571d48f00'}


def telemetry(d):
    runtime, sched = d['runtime'], d['scheduling']
    require(runtime['processor_count'] > 0, 'Missing processor count')
    require(d['measured_duration_ns'] > 0, 'Missing measurement duration')
    for edge in ['start', 'end']:
        s = sched[edge]
        require(s['source'] == 'unavailable' and s['error'] and not s['threads'], 'Unexpected Windows scheduler source')
        require(s['capture_end_ns'] >= s['capture_start_ns'], 'Invalid capture bounds')
        for k in ['voluntary', 'involuntary', 'main_thread_voluntary', 'main_thread_involuntary', 'os_threads']:
            require(s[k] is None, 'Unavailable scheduler observation must remain null')
    for k in ['voluntary', 'involuntary', 'main_thread_voluntary', 'main_thread_involuntary']:
        require(sched[k] is None, 'Unavailable scheduler delta must remain null')
    if d['language'] == 'CSharp':
        require(runtime['server_gc'] is False and runtime['latency_mode_start'] == runtime['latency_mode_end'] == 'Interactive', 'Unexpected GC mode')
        require(runtime['framework'] == '.NET ' + native.RUNTIME and runtime['threadpool_spin_limit'] is None, 'Unexpected runtime configuration')
        require('SocketsHttpHandler' in runtime['tcp_nodelay'], 'Missing socket configuration declaration')
        gc = d['gc']
        require(gc['total_pause_ns'] >= 0 and gc['event_listener_enabled'] == d['instrumented'], 'Invalid GC telemetry')
        require(gc['recorded_pause_count'] == len(gc['pauses']) == sum(g['pauses']['count'] for g in gc['by_generation']), 'GC count mismatch')
        require(gc['measurement_end_monotonic_ns'] > gc['measurement_start_monotonic_ns'], 'GC bounds mismatch')
    else:
        require(runtime['tcp_nodelay'] is True and runtime['executor'] == 'tokio current_thread', 'Unexpected Rust configuration')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('returns', type=Path);p.add_argument('--out', required=True, type=Path);p.add_argument('--workers', type=int, default=3)
    args = p.parse_args();out = args.out.resolve();out.mkdir(parents=True, exist_ok=True)
    require(not (out/'raw-run-summaries.jsonl').exists(), 'Choose a fresh output folder')
    validations = {};provs = {};machines = {};jobs = [];baselines = [];evidence = {};processors = set()
    for stage, pairs in [('prepare', None), ('pilot', 5), ('full', 500)]:
        matches = list(args.returns.glob('*-' + stage + '-*'));require(len(matches) == 1, 'Ambiguous or missing stage')
        folder = matches[0]/'campaign';phase = 'windows-' + stage
        status = json.loads((matches[0]/'status.json').read_text())
        require(status['status'] == 'complete' and status['stage'] == stage, 'Incomplete stage')
        validations[phase] = native.validate_results(folder, pairs)
        c = json.loads((folder/'closed-loop-comparison.json').read_text())
        require(c['exact_deterministic_equivalence'], 'Deterministic equivalence failed')
        expected = [('correctness','CSharp'),('correctness','Rust'),('repeat-correctness','Rust'),('repeat-correctness','CSharp')]
        if pairs:
            require(c['baseline_repetitions'] == 5, 'Wrong disabled count')
            for prefix,n in [('baseline',5),('run',pairs)]:
                for i in range(1,n+1):expected.extend((f'{prefix}-{i}',lang) for lang in (['CSharp','Rust'] if i%2 else ['Rust','CSharp']))
        require([(r['label'],r['language']) for r in c['runs']] == expected, 'Run-order mismatch')
        results = {}
        for item in c['runs']:
            path = folder/item['file'];d = json.loads(path.read_text());telemetry(d)
            processors.add(d['runtime']['processor_count'])
            require(d['language'] == item['language'] and d['mode'] == item['mode'], 'Identity mismatch')
            results[item['label'],item['language']] = d
            if item['mode'] == 'async':
                ex = json.loads(path.with_name(path.stem+'-exchange.json').read_text())
                for k in ['accepted','rejected','fills','cancels']:require(ex[k] == d['total_work'][k], 'Exchange event count mismatch')
            if item['label'].startswith('run-'):jobs.append((phase,str(folder),item))
            if item['label'].startswith('baseline-'):
                baselines.append(dict(phase=phase,language=item['language'],label=item['label'],cpu_s=d['cpu_nanoseconds']/1e9,rss_mib=d['resident_bytes']/2**20,gc_pause_ms=d['gc']['total_pause_ns']/1e6 if 'gc' in d else None,measured_work=d['measured_work'],voluntary=None,involuntary=None))
        if pairs:
            require(len(c['paired_measured_work_differences']) == pairs, 'Missing paired work')
            for i,diff in enumerate(c['paired_measured_work_differences'],1):
                require(diff == dict(pair=i,direction='Rust minus CSharp',values={k:results[f'run-{i}','Rust']['measured_work'][k]-results[f'run-{i}','CSharp']['measured_work'][k] for k in native.EXPECTED}), 'Paired work mismatch')
        prov = json.loads((folder/'provenance.json').read_text());provs[stage] = prov
        machine = json.loads((matches[0]/'machine.json').read_text());machines[stage] = machine
        require(machine['source_revisions'] == REVISIONS, 'Wrong source revisions')
        require(machine['system']['system'] == 'Windows' and machine['system']['machine'] == 'AMD64', 'Wrong native system')
        require('win-x64' in machine['dotnet_info'] and 'x86_64-pc-windows-msvc' in machine['rust'], 'Wrong native toolchain')
        require(prov['exit_code'] == 0 and prov['recording_file_sha256'] == RECORDING, 'Provenance/input mismatch')
        require(prov['app_cpus'] == prov['simulator_cpus'] == [] and prov['requested_threadpool_spin_limit'] is None, 'Unexpected affinity/experiment')
        require(all(v is None for v in prov['runtime_environment'].values()), 'Runtime override detected')
        require(prov['csharp_revision'] == REVISIONS['csharp'] and prov['rust_revision'] == REVISIONS['rust'], 'Wrong provenance revision')
        require(prov['csharp_status'] == prov['rust_status'] == '', 'Dirty measured source')
        require(prov['simulator_revision'] == prov['csharp_revision'] == c['simulator_revision'] and prov['simulator_binary_sha256'] == c['simulator_sha256'], 'Simulator mismatch')
        for path in matches[0].rglob('*'):
            if path.is_file() and not path.name.endswith('.samples.csv'):evidence[str(path.relative_to(args.returns))] = raw.sha(path)
    require(len(processors) == 1, 'Processor count changed')
    for stage in ['pilot','full']:
        for k in ['sources','artifacts','csharp_revision','rust_revision','dotnet_info','rust_build','runtime_environment','recording_file_sha256']:
            require(provs['prepare'][k] == provs[stage][k], 'Provenance changed: '+stage+' '+k)
        require(machines['prepare']['system'] == machines[stage]['system'], 'Machine changed')
    (out/'metadata-validation.json').write_text(json.dumps(dict(phases=validations,processor_count=next(iter(processors)),same_reported_sources_and_binaries_all_stages=True,exchange_counts_reconcile=True,alternating_order=True,windows_scheduler_counters='unavailable; null values verified',machine=machines['full'],limitations=['Windows source and executable files were not included; their reported hashes agree across stages but cannot be rehashed here.', 'Native execution validated flag is a static doctor field, not a measurement success verdict.', 'Power policy and detailed hardware notes were not populated.']),indent=2))
    (out/'baseline-sessions.json').write_text(json.dumps(baselines,indent=2));(out/'evidence-sha256.json').write_text(json.dumps(evidence,indent=2))
    total = rows = size = 0;phases = {}
    with ProcessPoolExecutor(max_workers=args.workers) as pool,(out/'raw-run-summaries.jsonl').open('w') as f:
        for r in pool.map(raw.audit_run,jobs,chunksize=1):
            f.write(json.dumps(r)+'\n');f.flush();total+=1;rows+=r['rows'];size+=r['csv_bytes']
            q=phases.setdefault(r['phase'],dict(timed_runs=0,rows=0,csv_bytes=0));q['timed_runs']+=1;q['rows']+=r['rows'];q['csv_bytes']+=r['csv_bytes']
            if total%25 == 0:print(f'Raw audit {total}/{len(jobs)}; {rows:,} rows validated',flush=True)
    (out/'raw-validation.json').write_text(json.dumps(dict(timed_runs=total,rows=rows,csv_bytes=size,phases=phases,all_four_series_validated=True,warmup_samples_available=False,q_curve=raw.CURVE.tolist(),checked=['metric set','contiguous indices','nonnegative durations','end minus start equals duration','counts','nearest-rank P50/P99/P99.9/maximum','report sample counts match work','SHA256 per CSV and JSON']),indent=2))
    print('Native audit COMPLETE',flush=True)

if __name__ == '__main__':main()
