#!/usr/bin/env python3
"""Native replication kit entry point. Only the Python standard library is required."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import uuid

SDK = '10.0.401'
RUNTIME = '10.0.12'
RUST = '1.98.1'
TRACE = '1a6a1e51f739fb3e2e020a20568c5c58e51300d6cc72db292443d406b524ca2a'
DATASET = 'ef1d6c12aa3100693bdb1d6cf6cb82dfef676d3d285c940388ccb710a38941dc'
EXPECTED = dict(commands=109052, reports=183687, accepted=75801, fills=74634,
                rejected=10828, cancels=22424, decisions=327306, ready_decisions=80495)


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2), encoding='utf-8')


def capture(command, cwd, env):
    return subprocess.check_output(command, cwd=cwd, env=env, text=True, encoding='utf-8', errors='replace').strip()


def clean_environment(original, dotnet, cargo):
    env = dict(original)
    removed = []
    for key in list(env):
        if (key.upper().startswith(('DOTNET_', 'COMPLUS_', 'CARGO_PROFILE_')) or key in
                {'APP_CPUS', 'SIMULATOR_CPUS', 'RUSTFLAGS', 'CARGO_ENCODED_RUSTFLAGS',
                 'RUSTC', 'RUSTC_WRAPPER', 'RUSTC_WORKSPACE_WRAPPER', 'CARGO_TARGET_DIR',
                 'CARGO_BUILD_TARGET', 'RUSTUP_TOOLCHAIN', 'CARGO'}):
            removed.append(key)
            del env[key]
    env.update(DOTNET_HOST_PATH=str(dotnet), DOTNET_ROOT=str(Path(dotnet).parent),
               DOTNET_ROLL_FORWARD='LatestPatch', DOTNET_CLI_TELEMETRY_OPTOUT='1',
               DOTNET_NOLOGO='1', DOTNET_CLI_UI_LANGUAGE='en-US',
               RUSTUP_TOOLCHAIN=RUST, CARGO=str(cargo))
    return env, sorted(removed)


def check_versions(sdk, runtimes, rust):
    require(sdk.strip() == SDK, f'.NET SDK {SDK} required; selected {sdk}. See START-HERE.txt.')
    for framework in ('Microsoft.NETCore.App', 'Microsoft.AspNetCore.App'):
        versions = re.findall(r'^' + re.escape(framework) + r' (10\.0\.\d+) ', runtimes, re.M)
        require(versions and max(versions, key=lambda x: tuple(map(int, x.split('.')))) == RUNTIME,
                f'{framework} must select {RUNTIME}. Use the isolated tools/dotnet installation in START-HERE.txt.')
    require(re.search(r'^rustc ' + re.escape(RUST) + r'\b', rust), f'Rust {RUST} required. Run: rustup toolchain install {RUST} --profile minimal')


def native_architecture(machine):
    return {'amd64': 'x64', 'x86_64': 'x64', 'arm64': 'arm64', 'aarch64': 'arm64'}.get(machine.lower())


def verify_kit(kit):
    manifest = json.loads((kit / 'kit-manifest.json').read_text(encoding='utf-8'))
    for name, expected in manifest['files'].items():
        path = (kit / name).resolve()
        require(path.is_relative_to(kit.resolve()), 'Invalid manifest path')
        require(path.is_file() and digest(path) == expected, f'Package file changed or missing: {name}. Extract a fresh kit.')
    return manifest


def doctor(kit, explicit_dotnet=None):
    require(sys.version_info >= (3, 11), 'Python 3.11 or newer is required.')
    system = platform.system()
    require(system in {'Windows', 'Darwin', 'Linux'}, 'Supported hosts: Windows, macOS and native Linux.')
    require('microsoft' not in platform.release().lower(), 'Use native Windows, not WSL, for Windows replication.')
    if system == 'Darwin':
        translated = subprocess.run(['sysctl', '-in', 'sysctl.proc_translated'], capture_output=True, text=True)
        require(translated.stdout.strip() != '1', 'Run native Python/Terminal on Apple Silicon, not Rosetta.')
    require(not os.environ.get('PROCESSOR_ARCHITEW6432'), 'Use native 64-bit Python rather than an emulated/32-bit shell.')
    require(sys.maxsize > 2**32, '64-bit Python is required.')
    manifest = verify_kit(kit)
    ext = '.exe' if system == 'Windows' else ''
    local = kit / 'tools/dotnet' / ('dotnet' + ext)
    home = Path.home() / '.dotnet' / ('dotnet' + ext)
    dotnet = explicit_dotnet or (str(local) if local.is_file() else str(home) if home.is_file() else shutil.which('dotnet'))
    cargo = shutil.which('cargo')
    rustc = shutil.which('rustc')
    require(dotnet and cargo and rustc and shutil.which('git'), 'Install Git, .NET SDK, Rust/rustup and reopen your terminal.')
    env, removed = clean_environment(os.environ, Path(dotnet).absolute(), cargo)
    cs = kit / 'csharp'
    sdk = capture([dotnet, '--version'], cs, env)
    runtimes = capture([dotnet, '--list-runtimes'], cs, env)
    rust = capture([rustc, '--version', '--verbose'], kit / 'rust', env)
    check_versions(sdk, runtimes, rust)
    info = capture([dotnet, '--info'], cs, env)
    arch = native_architecture(platform.machine())
    require(arch is not None, 'Only native x64 and ARM64 are supported by this kit.')
    require(re.search(r'Architecture:\s+' + arch + r'\b', info), '.NET host architecture differs from Python/host architecture.')
    target = ('x86_64' if arch == 'x64' else 'aarch64') + {'Windows': '-pc-windows-msvc', 'Darwin': '-apple-darwin', 'Linux': '-unknown-linux-gnu'}[system]
    require('host: ' + target in rust, f'Rust must use the native {target} toolchain.')
    for name, revision in manifest['revisions'].items():
        require(capture(['git', 'rev-parse', 'HEAD'], kit / name, env) == revision, f'{name} revision changed.')
        require(not capture(['git', 'status', '--porcelain', '--untracked-files=no'], kit / name, env), f'{name} tracked files changed.')
    metadata = dict(system=platform.uname()._asdict(), python=sys.version, dotnet_info=info,
                    dotnet_runtimes=runtimes, rust=rust, source_revisions=manifest['revisions'],
                    policy='native OS, unrestricted CPU affinity, runtime defaults; compare within host first',
                    cleared_environment_variable_names=removed, disk_free_bytes=shutil.disk_usage(kit).free,
                    native_execution_validated=False)
    notes = kit / 'machine-notes.txt'
    if notes.is_file():
        metadata['machine_notes'] = notes.read_text(encoding='utf-8')
    return env, metadata


@contextmanager
def locked(kit):
    lock = kit / '.native-campaign.lock'
    try:
        lock.mkdir()
    except FileExistsError:
        raise RuntimeError('Another operation or interrupted run owns .native-campaign.lock. See START-HERE.txt.')
    save(lock / 'owner.json', {'pid': os.getpid(), 'host': platform.node()})
    try:
        yield
    finally:
        shutil.rmtree(lock)


@contextmanager
def keep_awake():
    """Hold a temporary system-sleep request; restore it when this process exits."""
    if platform.system() == 'Windows':
        import ctypes
        function = ctypes.windll.kernel32.SetThreadExecutionState
        function.argtypes = [ctypes.c_uint]
        function.restype = ctypes.c_uint
        previous = function(0x80000001)
        require(previous != 0, 'Could not keep Windows awake. Check power settings.')
        try:
            yield
        finally:
            function(previous)
    elif platform.system() == 'Darwin':
        process = subprocess.Popen(['/usr/bin/caffeinate', '-i', '-w', str(os.getpid())])
        try:
            yield
        finally:
            process.terminate()
            process.wait()
    else:
        yield


def run_logged(command, cwd, env, log):
    print('Running:', ' '.join(map(str, command)), flush=True)
    with log.open('w', encoding='utf-8') as stream:
        proc = subprocess.Popen(command, cwd=cwd, env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace')
        try:
            for line in proc.stdout:
                print(line, end='', flush=True)
                stream.write(line)
                stream.flush()
            require(proc.wait() == 0, f'Command failed. Retain {log} and the failed results; no subsequent stage was started.')
        except BaseException:
            if proc.poll() is None:
                # Ctrl+C is also delivered to the foreground child; allow its cleanup first.
                try:
                    proc.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    proc.terminate()
            raise


def validate_results(folder, pairs=None, *, affinity=None):
    summary = json.loads((folder / 'closed-loop-comparison.json').read_text(encoding='utf-8'))
    require(summary['dataset_sha256'] == DATASET, 'Recording content hash mismatch.')
    require(summary['messages'] == 500000 and summary['warmup_messages'] == 50000, 'Workload size mismatch.')
    require(summary['target_seconds'] == 135 and summary['client_affinity'] == affinity, 'Duration/affinity policy mismatch.')
    require(summary['requested_threadpool_spin_limit'] is None, 'Unexpected runtime experiment.')
    expected_keys = {(label, lang) for label in ['correctness', 'repeat-correctness'] for lang in ['CSharp', 'Rust']}
    if pairs is not None:
        expected_keys |= {(f'{prefix}-{n}', lang) for prefix, count in [('baseline', 5), ('run', pairs)] for n in range(1, count + 1) for lang in ['CSharp', 'Rust']}
    actual = [(r['label'], r['language']) for r in summary['runs']]
    require(set(actual) == expected_keys and len(actual) == len(expected_keys), 'Missing, duplicate or unexpected runs.')
    for item in summary['runs']:
        path = (folder / item['file']).resolve()
        require(path.parent == folder.resolve(), 'Invalid result path.')
        data = json.loads(path.read_text(encoding='utf-8'))
        require(data['completed'] and data['frames'] == 500000 and data['schema_version'] >= 2, f'Incomplete result: {path.name}')
        require(not data['sample_buffers']['growth_detected'], 'Sample buffers grew.')
        require(data['resident_bytes'] > 0 and data['cpu_nanoseconds'] > 0, 'Missing native memory/CPU observation.')
        for key, count in data['total_work'].items():
            require(sum(data[part][key] for part in ['warmup_work', 'measured_work', 'drain_work']) == count, 'Work-window counters do not sum.')
        if item['mode'] == 'deterministic':
            require(data['trace_hash'] == TRACE and data['total_work'] == EXPECTED, 'Deterministic result differs from the validated original recording.')
        else:
            measured = item['label'].startswith('run-')
            require(data['instrumented'] == measured, 'Timing mode mismatch.')
            if measured:
                require(data['processing_ns']['count'] == 450000, 'Missing frame samples.')
                for key in ['processing_ns', 'report_application_ns', 'report_delivery_and_apply_ns', 'command_creation_to_response_apply_ns']:
                    stats = data[key]
                    require(0 <= stats['p50'] <= stats['p99'] <= stats['p999'] <= stats['maximum'], 'Invalid latency summary.')
                require(path.with_name(path.name + '.samples.csv').is_file(), 'Missing raw samples.')
        if item['language'] == 'CSharp':
            require(data['gc']['dropped_pauses'] == 0 if data['instrumented'] else data['gc']['dropped_pauses'] in (None, 0), 'GC pauses were dropped.')
    return {'accepted_runs': len(actual), 'timed_pairs': pairs or 0, 'trace': TRACE,
            'scope': 'Summary, work, native CPU/memory and expected trace checks; raw CSV audit follows result return.'}


def collect(folder):
    require(folder.is_dir(), 'Results directory does not exist.')
    files = sorted(p for p in folder.rglob('*') if p.is_file() and p.name != 'SHA256SUMS' and p.suffixes[-2:] != ['.tar', '.gz'])
    require(all(not p.is_symlink() for p in files), 'Results must not contain symbolic links.')
    (folder / 'SHA256SUMS').write_text(''.join(f'{digest(p)}  {p.relative_to(folder).as_posix()}\n' for p in files), encoding='utf-8')
    archive = folder.with_name(folder.name + '-return.tar.gz')
    with tarfile.open(archive, 'x:gz') as tar:
        for p in [*files, folder / 'SHA256SUMS']:
            tar.add(p, arcname=str(Path(folder.name) / p.relative_to(folder)), recursive=False)
    print('RETURN THIS FILE:', archive, flush=True)
    print('SHA-256:', digest(archive), flush=True)
    return archive


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['doctor', 'prepare', 'pilot', 'full', 'collect'])
    parser.add_argument('--kit', type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument('--dotnet', help='Exact native dotnet executable, when not installed in tools/dotnet')
    parser.add_argument('--results', type=Path, help='For collect: directory to archive, including failed results')
    args = parser.parse_args()
    kit = args.kit.resolve()
    if args.mode == 'collect':
        require(args.results is not None, 'Use collect --results PATH.')
        collect(args.results.resolve())
        return
    with locked(kit), keep_awake():
        env, metadata = doctor(kit, args.dotnet)
        if args.mode == 'doctor':
            save(kit / 'doctor.json', metadata)
            print('Prerequisites and package checks passed. Native builds/correctness still require prepare.')
            return
        free_gib = shutil.disk_usage(kit).free / 2**30
        require(free_gib >= (100 if args.mode == 'full' else 15), 'Reserve at least 100 GiB for full, or 15 GiB for preparation/pilot.')
        stamp = kit / 'csharp/benchmark-results/closed-loop-prepared.json'
        if args.mode in {'pilot', 'full'}:
            acceptance = kit / ('pilot-accepted.json' if args.mode == 'full' else 'prepare-accepted.json')
            require(acceptance.is_file() and stamp.is_file(), 'Run prepare, then pilot successfully before full.')
            previous = json.loads(acceptance.read_text(encoding='utf-8'))
            require(previous['prepared_sha256'] == digest(stamp) and previous['system'] == metadata['system'] and previous['dotnet_info'] == metadata['dotnet_info'] and previous['rust'] == metadata['rust'], 'Machine/build/toolchain changed since acceptance. Repeat prepare and pilot.')
        stage = kit / 'results' / (datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + args.mode + '-' + uuid.uuid4().hex[:6])
        stage.mkdir(parents=True)
        save(stage / 'machine.json', metadata)
        status = dict(stage=args.mode, status='running')
        save(stage / 'status.json', status)
        launch = [sys.executable, str(kit / 'csharp/scripts/closed-loop-benchmark.py')]
        common = ['--rust-root', str(kit / 'rust'), '--recording-file', str(kit / 'original-recording.azr'),
                  '--max-messages', '500000', '--target-duration-seconds', '135', '--baseline-repetitions', '5']
        try:
            if args.mode == 'prepare':
                run_logged(launch + ['prepare', '--rust-root', str(kit / 'rust')], kit / 'csharp', env, stage / 'build.log')
                mode, pairs = 'check', None
            else:
                mode, pairs = 'run', 5 if args.mode == 'pilot' else 500
            command = launch + [mode] + common + ['--out', str(stage / 'campaign')]
            if pairs is not None:
                command += ['--repetitions', str(pairs)]
            run_logged(command, kit / 'csharp', env, stage / 'campaign.log')
            validation = validate_results(stage / 'campaign', pairs)
            save(stage / 'validation.json', validation)
            if pairs is not None:
                run_logged([sys.executable, str(kit / 'csharp/scripts/analyze-closed-loop.py'), str(stage / 'campaign')], kit, env, stage / 'analysis.log')
            status.update(status='complete', validation=validation)
            save(stage / 'status.json', status)
            if args.mode in {'prepare', 'pilot'}:
                save(kit / (args.mode + '-accepted.json'), dict(prepared_sha256=digest(stamp), system=metadata['system'], dotnet_info=metadata['dotnet_info'], rust=metadata['rust'], results=str(stage)))
            collect(stage)
        except BaseException as error:
            status.update(status='failed', error=str(error))
            save(stage / 'status.json', status)
            print('Stopped. Keep this directory:', stage, '\nUse collect --results PATH to package it.', flush=True)
            raise


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        print('ERROR:', error, file=sys.stderr)
        sys.exit(1)
