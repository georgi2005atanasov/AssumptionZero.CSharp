#!/usr/bin/env python3
"""Describe a completed schema-2 campaign, preserving paired work differences."""
import argparse
import json
from pathlib import Path
import statistics


def describe(values):
    values = [v for v in values if v is not None]
    return None if not values else {'n': len(values), 'median': statistics.median(values), 'minimum': min(values), 'maximum': max(values)}


def analyze(root):
    campaign = json.loads((root / 'closed-loop-comparison.json').read_text())
    if campaign['schema_version'] < 2:
        raise ValueError('This analysis requires measurement-window work counters (schema 2).')
    records = []
    for run in campaign['runs']:
        if run['mode'] != 'async':
            continue
        data = json.loads((root / run['file']).read_text())
        if not data['completed'] or data['sample_buffers']['growth_detected']:
            raise ValueError('Incomplete run or sample-buffer growth: ' + run['file'])
        record = {'label': run['label'], 'language': run['language'], 'instrumented': data['instrumented'],
                  'cpu_seconds': data['cpu_nanoseconds'] / 1e9, 'rss_mib': data['resident_bytes'] / 1048576,
                  'allocated_bytes': data['allocated_bytes'], 'gc_pause_ms': data.get('gc', {}).get('total_pause_ns', 0) / 1e6 if 'gc' in data else None,
                  'voluntary': data['scheduling']['voluntary'], 'involuntary': data['scheduling']['involuntary'],
                  'threads_start': data['scheduling']['start']['os_threads'], 'threads_end': data['scheduling']['end']['os_threads'],
                  'measured_work': data['measured_work'], 'total_work': data['total_work'],
                  'frame_p99_us': data['processing_ns']['p99'] / 1000 if data['instrumented'] else None,
                  'response_p99_us': data['command_creation_to_response_apply_ns']['p99'] / 1000 if data['instrumented'] else None}
        records.append(record)
    metrics = ['cpu_seconds', 'rss_mib', 'allocated_bytes', 'gc_pause_ms', 'voluntary', 'involuntary',
               'threads_start', 'threads_end', 'frame_p99_us', 'response_p99_us']
    groups = {}
    for language in ['CSharp', 'Rust']:
        for instrumented in [False, True]:
            selected = [r for r in records if r['language'] == language and r['instrumented'] == instrumented]
            if selected:
                groups[f'{language}-' + ('timed' if instrumented else 'timing-disabled')] = {m: describe([r[m] for r in selected]) for m in metrics}
    pairs = campaign['paired_measured_work_differences']
    paired_summary = {key: describe([p['values'][key] for p in pairs]) for key in pairs[0]['values']} if pairs else {}
    output = {'schema_version': 1, 'dataset_sha256': campaign['dataset_sha256'], 'messages': campaign['messages'],
              'target_seconds': campaign['target_seconds'], 'affinity': campaign['client_affinity'],
              'interpretation': 'Descriptive pilot/campaign summaries; differences are Rust minus CSharp within pairs. Deterministic equivalence does not imply equal asynchronous work. Timing-disabled and timed sessions are separate groups.',
              'groups': groups, 'paired_measured_work_summary': paired_summary, 'paired_measured_work_differences': pairs, 'runs': records}
    (root / 'analysis.json').write_text(json.dumps(output, indent=2))
    lines = ['# Closed-loop campaign analysis', '',
             f"{campaign['messages']:,} frames per session; {campaign['target_seconds']} seconds; client CPUs {campaign['client_affinity']}.", '',
             'All table values are medians within the stated group. Full ranges and individual runs are retained in analysis.json.', '',
             '| Group | Runs | CPU s | RSS MiB | Voluntary switches | Involuntary switches | OS threads at start |',
             '|---|---:|---:|---:|---:|---:|---:|']
    for group, values in groups.items():
        def median(key, fmt='.0f'):
            return 'unavailable' if values[key] is None else format(values[key]['median'], fmt)
        lines.append(f"| {group} | {values['cpu_seconds']['n']} | {median('cpu_seconds','.3f')} | {median('rss_mib','.2f')} | {median('voluntary')} | {median('involuntary')} | {median('threads_start')} |")
    lines += ['', 'Measured-window work differences (Rust minus C#), paired by run number:', '',
              '| Counter | Median paired difference | Minimum | Maximum |', '|---|---:|---:|---:|']
    for key, value in paired_summary.items():
        lines.append(f"| {key} | {value['median']:g} | {value['minimum']} | {value['maximum']} |")
    lines += ['', 'These values describe the recorded configuration and workload. CPU ratios do not establish equal-work language speedups. RSS includes reserved sample buffers; compare it with the timing-disabled sessions. GC pause time is not GC CPU time.', '']
    (root / 'analysis.md').write_text('\n'.join(lines))
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    result = analyze(args.directory.resolve())
    print('Analyzed', len(result['runs']), 'paced sessions; outputs: analysis.json and analysis.md')
