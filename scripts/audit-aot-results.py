#!/usr/bin/env python3
"""Read-only campaign audit; derived evidence is written to a separate directory."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import gzip
import hashlib
import io
import json
from pathlib import Path
import time

import numpy as np
import pandas as pd

VARIANTS = ['jit-default', 'jit-zero', 'aot-default', 'aot-zero', 'rust']
RAW_KEYS = {'frame_processing': 'processing_ns', 'report_application': 'report_application_ns',
            'command_creation_to_response_apply': 'command_creation_to_response_apply_ns',
            'report_delivery_and_apply': 'report_delivery_and_apply_ns'}


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def manifest(folder, exact=False):
    expected = json.loads((folder/'SHA256SUMS.json').read_text())
    for name, digest in expected.items():
        require(sha(folder/name) == digest, f'Hash mismatch: {folder/name}')
    if exact:
        actual = {str(p.relative_to(folder)) for p in folder.rglob('*')
                  if p.is_file() and p.name != 'SHA256SUMS.json'}
        require(actual == set(expected), f'File set differs: {folder}')
    return len(expected)


def audit_stage(folder):
    folder = Path(folder)
    files = manifest(folder, exact=True)
    variants = [v for v in VARIANTS if folder.name.endswith('-'+v)]
    require(len(variants) == 1, 'Unknown variant')
    variant = variants[0]
    language = 'Rust' if variant == 'rust' else 'CSharp'
    records = []
    for report in sorted(folder.glob('*-'+language+'.json')):
        d = json.loads(report.read_text())
        e = json.loads(report.with_name(report.stem+'-exchange.json').read_text())
        require(d['completed'] and d['frames'] == 500000, 'Incomplete workload')
        require(not d['sample_buffers']['growth_detected'], 'Sample buffer growth')
        require(d['state']['pending'] == 0, 'Pending reservations')
        require(all(float(b['reserved']) == 0 and float(b['locked']) == 0
                    for b in d['state']['balances']), 'Unsettled balances')
        for key in ['accepted', 'rejected', 'fills', 'cancels']:
            require(d['total_work'][key] == e[key], 'Exchange work mismatch: '+key)
        for key, total in d['total_work'].items():
            require(sum(d[p][key] for p in ['warmup_work', 'measured_work', 'drain_work']) == total,
                    'Work partition mismatch: '+key)
        require(d['reports'] == d['total_work']['reports'], 'Report total mismatch')
        require(d['commands'] == d['total_work']['commands'], 'Command total mismatch')
        log = (folder.parent/(folder.name+'.log')).read_text()
        require(f'{report.stem.removesuffix("-"+language)} {language}: 500000 frames' in log
                and 'reconciled.' in log, 'Missing coordinator reconciliation')
        if language == 'CSharp':
            for endpoint in ['start', 'end']:
                runtime = d['runtime_evidence'][endpoint]
                require(runtime['dynamic_code_supported'] == variant.startswith('jit'), 'Wrong dynamic-code status')
                require(runtime['dynamic_code_compiled'] == variant.startswith('jit'), 'Wrong compiler status')
                require(runtime['affinity_list'] == '2-3', 'Wrong affinity')
                require(runtime['processor_count'] == 2, 'Wrong processor count')
                require(not runtime['server_gc'] and runtime['gc_configuration']['ConcurrentGC'], 'Wrong GC mode')
            require(not d['gc']['event_listener_enabled'], 'Unexpected GC event listener')
            require(d['runtime']['threadpool_spin_limit'] == ('0' if variant.endswith('zero') else None), 'Wrong spin request')
            require(not d['classification_enabled'], 'Unexpected classification')
        checks = {}; censoring = None
        if d['mode'] == 'async':
            require(d['processing_ns']['count'] == 450000, 'Wrong measured frame count')
            require(d['measured_work']['decisions'] == 293158 and d['measured_work']['ready_decisions'] == 61730,
                    'Decision count mismatch')
            rawfile = Path(str(report)+'.samples.csv.gz')
            integrity = json.loads(Path(str(report)+'.samples.csv.integrity.json').read_text())
            require(sha(rawfile) == integrity['gzip_sha256'], 'Compressed stream hash mismatch')
            raw = gzip.decompress(rawfile.read_bytes())
            require(len(raw) == integrity['raw_bytes'] and hashlib.sha256(raw).hexdigest() == integrity['raw_sha256'],
                    'Uncompressed stream hash mismatch')
            data = pd.read_csv(io.BytesIO(raw), dtype={'metric': 'category', 'index': 'int64',
                'nanoseconds': 'int64', 'start_monotonic_ns': 'int64', 'end_monotonic_ns': 'int64'})
            require(set(data['metric']) == set(RAW_KEYS), 'Unexpected timing metrics')
            for name, group in data.groupby('metric', observed=True, sort=False):
                values = group['nanoseconds'].to_numpy()
                require(np.array_equal(group['index'].to_numpy(), np.arange(len(group))), 'Broken sample indices')
                require(np.all(values >= 0), 'Negative duration')
                require(np.array_equal(group['end_monotonic_ns']-group['start_monotonic_ns'], values),
                        'Timestamp duration mismatch')
                expected = d[RAW_KEYS[name]]
                observed = {'count': len(values), 'maximum': int(np.max(values))}
                sorted_values = np.sort(values)
                for label, q in [('p50', .5), ('p90', .9), ('p99', .99), ('p999', .999)]:
                    observed[label] = int(sorted_values[int(np.ceil(len(values)*q))-1])
                require(observed == expected, f'Raw percentile mismatch: {folder.name}/{name}: {observed} != {expected}')
                checks[name] = observed
                if name == 'command_creation_to_response_apply':
                    missing = d['measured_work']['commands'] - len(values)
                    # Commands created in-window whose first response arrives in
                    # the excluded drain are deliberately absent from this timer.
                    require(0 <= missing <= d['drain_work']['reports'], 'Unexplained missing first responses')
                    rank = int(np.ceil((len(values)+missing)*.99))-1
                    censoring = dict(missing_at_end=missing,
                        p99_lower_bound_ns=int(sorted_values[max(0,rank-missing)]),
                        p99_upper_bound_ns=int(sorted_values[rank]) if rank < len(values) else None)
            require(d['report_application_ns']['count'] == d['measured_work']['reports'], 'Report sample count')
        records.append(dict(report=report.name, raw_checks=checks, response_window_censoring=censoring, completed=True))
    require(len(records) == (2 if folder.name.startswith('validation-') else 1), 'Wrong number of reports')
    return dict(stage=folder.name, files_verified=files, reports=records, passed=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('campaign', type=Path)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--workers', type=int, default=4)
    a = p.parse_args(); r = a.campaign.resolve(); a.out.mkdir(parents=True, exist_ok=True)
    require(not a.out.resolve().is_relative_to(r), 'Keep derived files outside the original campaign')
    started = time.monotonic()
    root_files = manifest(r)
    status = json.loads((r/'status.json').read_text()); plan = json.loads((r/'plan.json').read_text())
    require(status['state'] == 'complete', 'Primary campaign did not complete')
    require(len(plan['blocks']) == 250, 'Wrong block count')
    expected = {f'block-{b}-{v}' for b in range(1, 251) for v in VARIANTS}
    expected |= {'validation-'+v for v in ['jit-default', 'aot-default', 'rust']}
    require(set(status['completed']) == expected and len(status['completed']) == len(expected), 'Missing/duplicate stages')
    require(not list(r.glob('resume-*.json')) and not (r/'interrupted').exists(), 'Unexpected interruption')
    kit = Path(plan['paths']['aot']).parent.parent
    require(sha(kit/'SHA256SUMS.json') == plan['kit_manifest_sha256'], 'Kit manifest mismatch')
    kit_files = manifest(kit, exact=True)
    for key, path in plan['paths'].items():
        require(sha(Path(path)) == plan['sha256'][key], 'Wrong executable/input: '+key)
    signatures = []
    for v in ['jit-default', 'aot-default', 'rust']:
        lang = 'Rust' if v == 'rust' else 'CSharp'
        for prefix in ['correctness', 'repeat-correctness']:
            d = json.loads((r/('validation-'+v)/(prefix+'-'+lang+'.json')).read_text())
            signatures.append({k:d[k] for k in ['trace_hash', 'state', 'total_work']})
    require(all(s == signatures[0] for s in signatures), 'Deterministic disagreement')
    require(signatures[0]['trace_hash'] == '1a6a1e51f739fb3e2e020a20568c5c58e51300d6cc72db292443d406b524ca2a', 'Historical trace mismatch')
    hosts = [json.loads(line) for line in (r/'host-observations.jsonl').read_text().splitlines()]
    for label in status['completed']:
        boundary = json.loads((r/label/'host-boundaries.json').read_text())
        hosts.extend(boundary.values())
    hosts.extend([plan['initial_host'], status['final_host']])
    require(all(h['boot_id'] == hosts[0]['boot_id'] and h['cpu'] == hosts[0]['cpu'] for h in hosts), 'Host configuration drift')
    require(all(any(v['online'] == '1' for v in h['power'].values() if v['type'] in ['Mains','USB','USB_C']) for h in hosts), 'Observed loss of AC')
    host_summary = dict(observations=len(hosts), stable_boot_and_cpu_policy=True, ac_present=True,
        temperature_c_min=min(int(t)/1000 for h in hosts for t in h['thermal'].values() if t),
        temperature_c_max=max(int(t)/1000 for h in hosts for t in h['thermal'].values() if t),
        load1_max=max(float(h['loadavg'].split()[0]) for h in hosts),
        start_utc=plan['initial_host']['utc'], end_utc=status['final_host']['utc'])
    results = []
    with (a.out/'stage-audit.jsonl').open('w') as stream, ProcessPoolExecutor(max_workers=a.workers) as pool:
        for result in pool.map(audit_stage, [r/label for label in status['completed']]):
            results.append(result);stream.write(json.dumps(result)+'\n');stream.flush()
            if len(results)%50 == 0:
                print(f'Audited {len(results)}/{len(expected)} stages in {time.monotonic()-started:.1f}s', flush=True)
    report = dict(passed=True, campaign=str(r), campaign_manifest_sha256=sha(r/'SHA256SUMS.json'),
        root_files_verified=root_files, kit_files_verified=kit_files, stages=len(results), timed_runs=1250,
        deterministic_runs=6, raw_streams=1250, timing_summary_checks=1250*4,
        total_timing_samples=sum(m['count'] for s in results for d in s['reports'] for m in d['raw_checks'].values()),
        first_responses_excluded_at_end=sum((d['response_window_censoring'] or {}).get('missing_at_end',0)
            for s in results for d in s['reports']),
        host=host_summary, elapsed_seconds=time.monotonic()-started,
        limits='Ledger reconciliation was enforced by the retained coordinator and its success logs; final exchange balances were not separately exported. Host sampling cannot exclude intervening events.')
    (a.out/'audit.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2),flush=True)


if __name__ == '__main__':
    main()
