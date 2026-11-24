#!/usr/bin/env python3
"""Enforce the Linux recording requirements before and after a review campaign."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]

def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

native = load('native', 'native-campaign.py')
launcher = load('launcher', 'closed-loop-benchmark.py')
require = native.require
RECORDING = 'ff2e9b133633028334f844ea75e7f7846cb003656cad2079085706ef1b9245bf'
SIMULATOR_CPUS = [0, 4, 6, 8, 10, 12, 14]


def preflight(rust, recording, output=None):
    require(platform.system() == 'Linux', 'The review affinity campaign requires Linux.')
    clients = launcher.cpu_set('2,3')
    simulator = launcher.cpu_set(','.join(map(str, SIMULATOR_CPUS)))
    require(len(launcher.physical(clients)) == 1 and not launcher.physical(clients) & launcher.physical(simulator),
            'CPU 2 and 3 must be siblings of one physical core, separate from simulator cores.')
    require(native.digest(recording) == RECORDING, 'Replay archive hash differs from the original recording.')
    dotnet = launcher.executable('dotnet', 'DOTNET_HOST_PATH', '.dotnet')
    cargo = launcher.executable('cargo', 'CARGO', '.cargo/bin')
    rustc = str(Path(cargo).parent / 'rustc') if Path(cargo).is_absolute() else 'rustc'
    capture = lambda cmd, cwd: subprocess.check_output(cmd, cwd=cwd, text=True).strip()
    sdk = capture([dotnet, '--version'], ROOT)
    runtimes = capture([dotnet, '--list-runtimes'], ROOT)
    compiler = capture([rustc, '--version', '--verbose'], rust)
    native.check_versions(sdk, runtimes, compiler)
    require(shutil.disk_usage(output or ROOT).free >= 100 * 2**30, 'Reserve at least 100 GiB free for review recordings.')
    revisions = {}
    for name, repo in [('csharp', ROOT), ('rust', rust)]:
        require(not capture(['git', 'status', '--porcelain', '--untracked-files=no'], repo),
                f'{name} has uncommitted tracked changes. Commit the reviewed source before recording.')
        revisions[name] = capture(['git', 'rev-parse', 'HEAD'], repo)
    policy = launcher.cpu_policy()
    validate_policy(policy, [2, 3, *SIMULATOR_CPUS])
    result = dict(protocol='review-linux-50-single-500-whole-v1', revisions=revisions,
                  recording_file_sha256=RECORDING, dotnet_sdk=sdk, dotnet_runtimes=runtimes,
                  rust=compiler, cpu_policy=policy, messages=500000, warmup_messages=50000,
                  replay_seconds=135, timing_disabled_per_language_per_configuration=5,
                  phases=[dict(pairs=50, cpus=[2]), dict(pairs=500, cpus=[2, 3])],
                  removed_environment_variable_names=os.environ.get('AZ_CLEARED_OVERRIDES', '').split(),
                  scope='Corrected-source affinity comparison; B0 remains historical, not an isolated treatment control.')
    if output:
        native.save(output / 'protocol.json', result)
    print('Review prerequisites passed: exact input/tool versions, clean source, sibling CPUs, CPU policy and disk space.')
    return result


def validate_policy(policy, cpus):
    require(policy['status'] == 'snapshot', 'Missing Linux CPU policy snapshot.')
    for cpu in cpus:
        row = policy['cpus'][str(cpu)]
        frequency = row.get('cpufreq/scaling_cur_freq')
        require((frequency is not None and int(frequency) > 0) or row.get('cpufreq/scaling_governor') == 'performance',
                f'Missing CPU {cpu} frequency observation or performance governor.')


def validate_telemetry(data, processors):
    runtime = data['runtime']
    require(runtime['processor_count'] == processors, 'Client processor count does not match affinity.')
    scheduling = data['scheduling']
    for edge in ['start', 'end']:
        snap = scheduling[edge]
        require(snap['error'] is None and snap['os_threads'] > 0 and snap['threads'], 'Missing Linux thread/context-switch telemetry.')
        require('getrusage' in snap['source'] and '/proc/' in snap['source'], 'Unexpected scheduler counter source.')
        require(snap['capture_end_ns'] >= snap['capture_start_ns'], 'Invalid scheduler capture bounds.')
    for key in ['voluntary', 'involuntary', 'main_thread_voluntary', 'main_thread_involuntary']:
        require(scheduling[key] >= 0 and scheduling[key] == scheduling['end'][key] - scheduling['start'][key],
                'Invalid measured-window context-switch delta.')
    require(data['measured_duration_ns'] > 0, 'Missing measured duration.')
    if data['language'] == 'CSharp':
        require(runtime['server_gc'] is False and runtime['latency_mode_start'] == runtime['latency_mode_end'] == 'Interactive',
                'Unexpected GC configuration; keep the reviewed runtime defaults.')
        require(runtime['framework'] == '.NET ' + native.RUNTIME and runtime['threadpool_spin_limit'] is None,
                'Unexpected C# runtime or spin experiment.')
        require('SocketsHttpHandler' in runtime['tcp_nodelay'], 'Missing C# TCP_NODELAY verification description.')
        gc = data['gc']
        require(gc['total_pause_ns'] >= 0 and gc['event_listener_enabled'] == data['instrumented'], 'Missing GC pause telemetry or wrong listener mode.')
        require(gc['recorded_pause_count'] == len(gc['pauses']) == sum(g['pauses']['count'] for g in gc['by_generation']),
                'GC generation counts do not reconcile.')
        require(gc['measurement_end_monotonic_ns'] > gc['measurement_start_monotonic_ns'], 'Invalid GC measurement bounds.')
    else:
        require(runtime['tcp_nodelay'] is True and runtime['executor'] == 'tokio current_thread', 'Unexpected Rust socket/executor configuration.')


def validate(folder, affinity, pairs, previous=None):
    result = native.validate_results(folder, pairs, affinity=affinity)
    summary = json.loads((folder / 'closed-loop-comparison.json').read_text())
    require(summary['exact_deterministic_equivalence'] is True, 'Deterministic equivalence not established.')
    require(summary['baseline_repetitions'] == 5, 'Expected five timing-disabled sessions per language.')
    # The ordered record must alternate the leading language in each pair.
    expected_order = [(label, lang) for label, langs in [('correctness', ['CSharp', 'Rust']), ('repeat-correctness', ['Rust', 'CSharp'])] for lang in langs]
    for prefix, count in [('baseline', 5), ('run', pairs)]:
        for n in range(1, count + 1):
            expected_order.extend((f'{prefix}-{n}', lang) for lang in (['CSharp', 'Rust'] if n % 2 else ['Rust', 'CSharp']))
    require([(r['label'], r['language']) for r in summary['runs']] == expected_order, 'Run order is not the reviewed alternating schedule.')
    runs = {}
    for item in summary['runs']:
        data = json.loads((folder / item['file']).read_text())
        require(data['language'] == item['language'] and data['mode'] == item['mode'], 'Result identity mismatch.')
        require((item['mode'] == 'deterministic') == (item['label'] in ['correctness', 'repeat-correctness']), 'Incorrect deterministic/paced mode.')
        validate_telemetry(data, len(affinity.split(',')))
        runs[item['label'], item['language']] = data
    differences = summary['paired_measured_work_differences']
    require(len(differences) == pairs, 'Missing paired measured-work differences.')
    for n, difference in enumerate(differences, 1):
        expected = {k: runs[f'run-{n}', 'Rust']['measured_work'][k] - runs[f'run-{n}', 'CSharp']['measured_work'][k] for k in native.EXPECTED}
        require(difference == dict(pair=n, direction='Rust minus CSharp', values=expected), 'Paired work differences do not match recorded windows.')
    provenance = json.loads((folder / 'provenance.json').read_text())
    require(provenance['exit_code'] == 0 and provenance['app_cpus'] == list(map(int, affinity.split(','))) and provenance['simulator_cpus'] == SIMULATOR_CPUS,
            'Failed campaign or incorrect affinity provenance.')
    require(provenance['recording_file_sha256'] == RECORDING, 'Incorrect replay provenance.')
    require(provenance['simulator_revision'] == provenance['csharp_revision'] == summary['simulator_revision'] and provenance['simulator_binary_sha256'] == summary['simulator_sha256'],
            'Missing or inconsistent simulator provenance.')
    for edge in ['start', 'end']:
        validate_policy(provenance['cpu_policy_' + edge], [2, 3, *SIMULATOR_CPUS])
    for cpu in [2, 3, *SIMULATOR_CPUS]:
        for field in ['scaling_governor', 'scaling_min_freq', 'scaling_max_freq', 'energy_performance_preference']:
            key = 'cpufreq/' + field
            require(provenance['cpu_policy_start']['cpus'][str(cpu)].get(key) == provenance['cpu_policy_end']['cpus'][str(cpu)].get(key), 'CPU policy changed during the campaign.')
    if previous:
        before = json.loads((previous / 'provenance.json').read_text())
        for key in ['sources', 'artifacts', 'csharp_revision', 'rust_revision', 'dotnet_info', 'rust_build', 'runtime_environment', 'recording_file_sha256']:
            require(before[key] == provenance[key], f'{key} changed between affinity configurations.')
        for cpu in [2, 3, *SIMULATOR_CPUS]:
            for field in ['scaling_governor', 'scaling_min_freq', 'scaling_max_freq', 'energy_performance_preference']:
                key = 'cpufreq/' + field
                require(before['cpu_policy_end']['cpus'][str(cpu)].get(key) == provenance['cpu_policy_start']['cpus'][str(cpu)].get(key), 'CPU policy changed between configurations.')
    result.update(protocol='review-linux-50-single-500-whole-v1', client_affinity=affinity,
                  required_linux_telemetry='passed', alternating_order='passed', paired_measured_work='passed',
                  raw_csv_audit='pending after result return')
    native.save(folder / 'requirements-validation.json', result)
    print('Review recording checks passed:', folder)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['preflight', 'validate'])
    parser.add_argument('--rust-root', type=Path)
    parser.add_argument('--recording-file', type=Path)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--affinity', choices=['2', '2,3'])
    parser.add_argument('--previous', type=Path)
    args = parser.parse_args()
    if args.mode == 'preflight':
        require(args.rust_root and args.recording_file, 'Source and recording paths required.')
        preflight(args.rust_root.resolve(), args.recording_file.resolve(), args.out)
    else:
        require(args.out and args.affinity, 'Results and affinity required.')
        validate(args.out.resolve(), args.affinity, 50 if args.affinity == '2' else 500, args.previous)

if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        raise SystemExit('Review check failed: ' + str(error))
