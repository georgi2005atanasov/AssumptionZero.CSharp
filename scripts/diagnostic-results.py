#!/usr/bin/env python3
"""Validate complete raw samples, derive class histograms, and account for thread lifetimes."""
import collections
import csv
import gzip
import json
import math
from pathlib import Path


def require(value, message):
    if not value:
        raise ValueError(message)


def save(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + '\n')


def percentile(histogram, q):
    rank = math.ceil(sum(histogram.values()) * q)
    if rank == 0:
        return 0
    count = 0
    for value, n in sorted(histogram.items()):
        count += n
        if count >= rank:
            return value
    raise AssertionError('Percentile rank outside histogram')


def summary(histogram):
    return dict(count=sum(histogram.values()), p50=percentile(histogram, .5), p90=percentile(histogram, .9),
                p99=percentile(histogram, .99), p999=percentile(histogram, .999), maximum=max(histogram, default=0))


def thread_cpu(data):
    scheduling = data['scheduling']
    a, b = scheduling['start'], scheduling['end']
    hz = a.get('clock_ticks_per_second')
    if hz is None:
        return {'status': 'unavailable_in_original_baseline'}
    require(hz > 0 and b['clock_ticks_per_second'] == hz, 'Invalid per-thread CPU clock rate')
    key = lambda t: (t['tid'], t['start_time_ticks'])
    start = {key(t): t for t in a['threads']}
    end = {key(t): t for t in b['threads']}
    records = []
    for identity in sorted(start.keys() | end.keys()):
        before, after = start.get(identity), end.get(identity)
        item = dict(tid=identity[0], start_time_ticks=identity[1], name=(after or before)['name'])
        if before and after:
            user, system = after['user_ticks']-before['user_ticks'], after['system_ticks']-before['system_ticks']
            require(user >= 0 and system >= 0, 'Thread CPU counters regressed')
            item.update(status='observed_at_both_boundaries', user_ticks=user, system_ticks=system,
                        cpu_seconds=(user+system)/hz)
        elif after:
            item.update(status='appeared_by_end', lifetime_user_ticks=after['user_ticks'],
                        lifetime_system_ticks=after['system_ticks'],
                        note='Lifetime counts are not silently treated as a measured-window delta.')
        else:
            item.update(status='absent_at_end', last_observed_user_ticks=before['user_ticks'],
                        last_observed_system_ticks=before['system_ticks'])
        records.append(item)
    return dict(status='boundary_snapshots', clock_ticks_per_second=hz, threads=records,
                matched_thread_cpu_seconds=sum(t.get('cpu_seconds', 0) for t in records),
                process_cpu_seconds=data['cpu_nanoseconds']/1e9,
                unreadable_at_start=a.get('unreadable_thread_ids'), unreadable_at_end=b.get('unreadable_thread_ids'),
                limitations='Non-atomic, clock-tick-quantised snapshots. Threads born and exited between boundaries are absent; unmatched lifetimes are not measured-window deltas. Do not equate their sum with process CPU.')


def samples(folder, item, messages, classification):
    path = folder/item['file']
    data = json.loads(path.read_text())
    require(data['completed'] and data['frames'] == messages, f'Incomplete session: {path.name}')
    require(data['cpu_nanoseconds'] >= 0 and data['drain_cpu_nanoseconds'] >= 0, 'Negative CPU time')
    require(not data['sample_buffers']['growth_detected'], 'Sample buffers grew')
    if item['label'].startswith('run-'):
        require(data.get('classification_enabled', False) == classification, 'Wrong classification setting')
    raw = Path(str(path)+'.samples.csv')
    if not data['instrumented']:
        require(not raw.exists(), 'Timing-disabled session exported latency samples')
        return data, None
    classes_path = Path(str(path)+'.classes.csv')
    require(classes_path.exists() == classification, 'Missing/unexpected class sidecar')
    classes_file = classes_path.open() if classification else None
    classes = iter(csv.DictReader(classes_file)) if classification else None
    indices = collections.Counter()
    hists = collections.defaultdict(collections.Counter)
    groups = collections.defaultdict(collections.Counter)
    class_counts = collections.Counter()
    decisions = commands = 0
    try:
        with raw.open() as f:
            for row in csv.DictReader(f):
                metric, index, ns = row['metric'], int(row['index']), int(row['nanoseconds'])
                require(index == indices[metric], f'Non-sequential {metric} index')
                indices[metric] += 1
                require(ns >= 0 and int(row['end_monotonic_ns'])-int(row['start_monotonic_ns']) == ns, 'Invalid sample time bounds')
                hists[metric][ns] += 1
                if classification and metric in ['frame_processing', 'report_application']:
                    c = next(classes, None)
                    require(c is not None and c['metric'] == metric and int(c['index']) == index, 'Class/sample join mismatch')
                    if metric == 'frame_processing':
                        d, n = int(c['decisions']), int(c['commands'])
                        expected = 'command' if n else 'decision_no_command' if d else 'no_decision'
                        require(d >= 0 and n >= 0 and (not n or d > 0) and c['work_class'] == expected, 'Invalid frame work class')
                        decisions += d
                        commands += n
                        group = expected
                        class_counts[group] += 1
                    else:
                        balances, callbacks, recipients = map(int, [c['balance_entries'], c['balance_callbacks'], c['distinct_runtime_recipients']])
                        require(callbacks == balances*recipients and balances >= 0, 'Invalid report callback count')
                        require(c['duplicate'] in ['0', '1'], 'Invalid duplicate marker')
                        group = '|'.join(c[k] for k in ['event_kind','event_status','balance_entries','balance_callbacks','distinct_runtime_recipients','duplicate'])
                    groups[(metric, group)][ns] += 1
        require(not classification or next(classes, None) is None, 'Unmatched class rows')
    finally:
        if classes_file:
            classes_file.close()
    require(indices['frame_processing'] == messages-messages//10, 'Measured frame count mismatch')
    mapping = {'frame_processing':'processing_ns','report_application':'report_application_ns',
               'command_creation_to_response_apply':'command_creation_to_response_apply_ns',
               'report_delivery_and_apply':'report_delivery_and_apply_ns'}
    for metric, field in mapping.items():
        calculated = summary(hists[metric])
        for key, value in data[field].items():
            require(calculated[key] == value, f'Raw samples disagree with {field}.{key}')
    if classification:
        require(sum(class_counts.values()) == messages-messages//10, 'Classes do not partition measured frames')
        require(decisions == data['measured_work']['decisions'], 'Class decisions do not reconcile')
        require(commands <= data['measured_work']['commands'], 'Frame commands exceed all measured commands')
        target = Path(str(path)+'.class-histograms.csv.gz')
        with gzip.open(target, 'wt', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(['metric','class','nanoseconds','count'])
            for (metric, group), h in sorted(groups.items()):
                writer.writerows((metric, group, ns, count) for ns, count in sorted(h.items()))
    report = dict(file=path.name, raw_samples='verified', latency={k:summary(v) for k,v in hists.items()},
                  thread_cpu=thread_cpu(data), class_counts=dict(class_counts),
                  classes=[dict(metric=k[0], work_class=k[1], **summary(v)) for k,v in sorted(groups.items())],
                  frame_decisions=decisions if classification else None, frame_commands=commands if classification else None,
                  report_class_key='kind|status|balance entries|balance callback invocations|distinct runtime recipients|duplicate',
                  callbacks_scope='Calls into each runtime per applied balance, including callbacks that return without changing state; duplicate events have zero calls.')
    save(Path(str(path)+'.derived.json'), report)
    return data, report


def validate(folder, stage, reference=None):
    comparison = json.loads((folder/'closed-loop-comparison.json').read_text())
    messages = comparison['messages']
    languages = stage.get('languages', ['CSharp','Rust'])
    require(len(comparison['runs']) == len(languages)*(2+stage['pairs']), 'Incorrect run count')
    require(comparison['client_affinity'] == stage['cpus'], 'Incorrect requested affinity')
    require(comparison['first_language'] == stage['first_language'], 'Wrong first language')
    observed = [(r['label'],r['language']) for r in comparison['runs']]
    ordered = languages[:] if languages[0] == stage['first_language'] else list(reversed(languages))
    expected = [('correctness',l) for l in ordered]+[('repeat-correctness',l) for l in reversed(ordered)]
    for n in range(1,stage['pairs']+1):
        expected += [(f'run-{n}',l) for l in (ordered if n%2 else list(reversed(ordered)))]
    require(observed == expected, 'Unbalanced language order')
    if len(languages)==2:
        require(comparison['exact_deterministic_equivalence'], 'Deterministic equivalence not established')
    for item in comparison['runs']:
        data, _ = samples(folder, item, messages, stage['classify'])
        require(data['runtime']['processor_count'] == len(stage['cpus'].split(',')), 'Runtime processor count differs from affinity')
        if data['schema_version'] >= 3:
            require(data['runtime_evidence']['start']['affinity_list'] == ('2-3' if stage['cpus']=='2,3' else '2'), 'Effective affinity differs')
            if item['language']=='CSharp':
                actual = data['runtime']['threadpool_spin_limit']
                require(actual == ('0' if stage['spin']==0 else None), 'C# spin override differs')
        if item['mode']=='deterministic':
            signature = dict(trace=data['trace_hash'], state=data['state'], work=data['total_work'])
            if reference is None:
                reference = signature
            require(signature == reference, 'Deterministic state/trace/work differs across builds or configurations')
    result = dict(status='passed', stage=stage, runs=len(comparison['runs']),
                  validation='Every raw latency sample and summary, class partition, deterministic equivalence, work counts and boundary telemetry checked.')
    save(folder/'diagnostic-validation.json', result)
    return reference
