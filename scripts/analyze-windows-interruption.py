#!/usr/bin/env python3
"""Post-hoc sensitivity to the reported Windows interruption and update overlaps.

Read-only for returned evidence. Primary estimates remain unchanged. Resampling
is conditional on the observed segment lengths; it cannot remove confounding.
"""
import argparse
import csv
import datetime as dt
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import statistics

import numpy as np

SPEC = importlib.util.spec_from_file_location(
    'paired_analysis', Path(__file__).with_name('analyze-review-recordings.py'))
STATS = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(STATS)
SEED = 20261128
REPS = 2000
BLOCK = 10


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def value(record, key):
    if '.' not in key:
        return record[key]
    metric, q = key.split('.')
    return record['metrics'][metric]['p4_us'][int(q)]


def segmented_indices(segments, rng):
    """Overlapping moving blocks, no wrapping or crossing segment boundaries."""
    result = []
    offset = 0
    for segment in segments:
        n = len(segment)
        assert n >= BLOCK
        starts = rng.integers(0, n - BLOCK + 1, (REPS, math.ceil(n / BLOCK)))
        ix = (starts[:, :, None] + np.arange(BLOCK)).reshape(REPS, -1)[:, :n]
        assert ix.min() >= 0 and ix.max() < n
        result.append(ix + offset)
        offset += n
    return np.concatenate(result, axis=1)


def add_document_summary(result, primary):
    def direction(interval):
        return -1 if interval[1] < 0 else 1 if interval[0] > 0 else 0

    changes = {
        name: [key for key, metric in scenario['metrics'].items()
               if direction(metric['ci']['10']) != direction(primary[key]['ci']['10'])]
        for name, scenario in result['scenarios'].items()
    }
    result['interval_classification_changes_vs_primary'] = changes
    if any(changes.values()):
        conclusion = 'Some interval zero-inclusion conclusions differ from the primary analysis; see the metric-level sensitivity results.'
    else:
        conclusion = ('All 18 interval zero-inclusion conclusions agree with the primary analysis in every sensitivity. '
                      'Command-response P50 still includes zero; the observed CPU/memory and latency-tail rankings persist.')
    pre = result['scenarios']['before_gap']['metrics']['report_application.2']['hl']
    post = result['scenarios']['after_gap']['metrics']['report_application.2']['hl']
    result['document_summary'] = (
        conclusion + f' Effect sizes vary: the report-application P99 difference is {pre:.2f} µs before '
        f'and {post:.2f} µs after the gap. These exploratory comparisons do not identify an interruption or update effect.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('audit', type=Path)
    parser.add_argument('campaign', type=Path)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    raw = args.audit / 'raw-run-summaries.jsonl'
    rows = [json.loads(line) for line in raw.read_text().splitlines()]
    by = {(r['language'], r['run']): r for r in rows if r['phase'] == 'windows-full'}
    assert len(by) == 1000
    primary_path = args.audit / 'paired-statistics.json'
    primary = json.loads(primary_path.read_text())['phases']['windows-full']['metrics']
    assert len(primary) == 18
    chronology = []
    for i in range(1, 501):
        path = args.campaign / f'run-{i}-CSharp.json'
        assert digest(path) == by['CSharp', i]['json_sha256']
        data = json.loads(path.read_text())
        ticks = data['gc']['measurement_end_utc_ticks']
        end = dt.datetime(1, 1, 1, tzinfo=dt.timezone.utc) + dt.timedelta(microseconds=ticks // 10)
        chronology.append(dict(pair=i, end_utc=end.isoformat(), end_ticks=ticks,
                               measured_duration_s=data['measured_duration_ns'] / 1e9))
    gaps = [(chronology[i]['end_ticks'] - chronology[i-1]['end_ticks']) / 1e7
            for i in range(1, 500)]
    assert min(gaps) > 0
    largest = int(np.argmax(gaps))
    assert chronology[largest]['pair'] == 118
    scenarios = {
        'all_segmented': [list(range(1, 119)), list(range(119, 501))],
        'before_gap': [list(range(1, 119))],
        'after_gap': [list(range(119, 501))],
        'exclude_update_pairs': [list(range(1, 119)), list(range(119, 198)),
                                 list(range(199, 371)), list(range(372, 398)),
                                 list(range(399, 501))],
    }
    result = dict(
        seed=SEED, replicates=REPS, block_pairs=BLOCK,
        method='Paired HL; 95% percentile bootstrap; non-circular overlapping moving blocks within each contiguous segment, preserving its observed length. No block crosses the interruption or an omitted pair. Conditional post-hoc sensitivity, not a causal correction.',
        update_evidence='Author-supplied post-run notes dated 2026-11-28. Underlying Windows update/power/SMBIOS logs not supplied with this supplement.',
        update_pairs_excluded=[198, 371, 398],
        sources_sha256={raw.name: digest(raw), primary_path.name: digest(primary_path)},
        chronology=chronology,
        gap=dict(before=chronology[largest], after=chronology[largest+1],
                 measurement_end_to_end_s=gaps[largest],
                 next_largest_end_to_end_s=sorted(gaps)[-2],
                 scope='Embedded C# measurement-window ends, not file completion times; includes the next session and intervening overhead. Cause unknown.'),
        scenarios={})
    table = []
    for scenario_number, (name, segments) in enumerate(scenarios.items()):
        ids = [i for segment in segments for i in segment]
        assert len(ids) == len(set(ids))
        indices = segmented_indices(segments, np.random.default_rng(SEED + scenario_number))
        scenario = dict(pairs=len(ids), pair_segments=[[s[0], s[-1]] for s in segments], metrics={})
        for key, reference in primary.items():
            c = np.array([value(by['CSharp', i], key) for i in ids])
            r = np.array([value(by['Rust', i], key) for i in ids])
            estimate = STATS.paired(c, r, {BLOCK: indices})
            # Independent scalar construction verifies every reported HL point.
            differences = (r-c).tolist()
            alternative = statistics.median([(x+y)/2 for i, x in enumerate(differences)
                                              for y in differences[i:]])
            assert math.isclose(estimate['hl'], alternative, abs_tol=1e-10)
            if name == 'all_segmented':
                assert math.isclose(estimate['hl'], reference['hl'], abs_tol=1e-10)
            lo, hi = estimate['ci'][str(BLOCK)]
            estimate.update(label=reference['label'], unit=reference['unit'],
                            primary_hl=reference['hl'], hl_change=estimate['hl']-reference['hl'])
            scenario['metrics'][key] = estimate
            table.append(dict(scenario=name, pairs=len(ids), metric=key,
                              label=reference['label'], unit=reference['unit'],
                              csharp_median=estimate['csharp']['median'], rust_median=estimate['rust']['median'],
                              hl=estimate['hl'], ci_low=lo, ci_high=hi,
                              rust_lower=estimate['rust_lower'], primary_hl=reference['hl'],
                              hl_change=estimate['hl_change']))
            print(name, key, f'HL={estimate["hl"]:.6g} CI=[{lo:.6g},{hi:.6g}]', flush=True)
        scenario['work'] = {k: {language: STATS.summary([by[language, i]['measured_work'][k] for i in ids])
                                for language in ['CSharp', 'Rust']}
                            for k in by['CSharp', 1]['measured_work']}
        result['scenarios'][name] = scenario
        (args.out / 'interruption-sensitivity.json').write_text(json.dumps(result, indent=2, allow_nan=False))
    baselines_path = args.audit / 'baseline-sessions.json'
    result['sources_sha256'][baselines_path.name] = digest(baselines_path)
    baselines = [b for b in json.loads(baselines_path.read_text()) if b['phase'] == 'windows-full']
    result['baseline_sensitivity'] = {
        'interpretation': 'Author reports an update during the first Rust baseline. Omit baseline-1 for BOTH languages as a descriptive sensitivity; original n=5 medians remain primary. Separate chronological groups do not isolate instrumentation cost.',
        'languages': {language: {key: {
            'all_five': STATS.summary([b[key] for b in baselines if b['language'] == language]),
            'without_baseline_1': STATS.summary([b[key] for b in baselines if b['language'] == language and b['label'] != 'baseline-1'])}
            for key in ['cpu_s', 'rss_mib']}
            for language in ['CSharp', 'Rust']}}
    result['checks'] = dict(all_72_hl_points_independently_verified=True,
                            all_segmented_points_equal_primary=True,
                            primary_inputs_unchanged=all(digest(args.audit / name) == sha
                                                         for name, sha in result['sources_sha256'].items()))
    assert result['checks']['primary_inputs_unchanged']
    add_document_summary(result, primary)
    (args.out / 'interruption-sensitivity.json').write_text(json.dumps(result, indent=2, allow_nan=False))
    with (args.out / 'interruption-sensitivity.csv').open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(table[0]))
        writer.writeheader()
        writer.writerows(table)
    print('Sensitivity complete; primary inputs unchanged.', flush=True)


if __name__ == '__main__':
    main()
