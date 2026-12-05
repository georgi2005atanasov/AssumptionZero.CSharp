#!/usr/bin/env python3
"""Wrap only timed diagnostic clients. perf attaches to a stopped user-owned child.

sudo, when necessary, elevates perf alone; no benchmark runs as root and no kernel
settings are changed. All profile numbers remain separate from benchmark results.
"""
import json
import csv
import os
from pathlib import Path
import select
import re
import shutil
import signal
import subprocess
import sys
import time


def main():
    cmd = sys.argv[1:]
    if os.environ.get('SIM_MEASURE') != 'true':
        os.execvpe(cmd[0], cmd, os.environ)
    output = Path(os.environ['SIM_OUTPUT'])
    folder = output.with_suffix('.profile')
    folder.mkdir()
    kind = os.environ['AZ_PROFILE_KIND']
    metadata = dict(kind=kind, client_command=cmd, uid=os.getuid(), clock='CLOCK_MONOTONIC',
                    scope='Diagnostic whole-process collection; measured-window perf report uses saved client boundaries.')
    if kind == 'dotnet':
        tool = [os.environ['DOTNET_HOST_PATH'], '--roll-forward', 'Major', os.environ['AZ_DOTNET_TRACE']]
        command = [*tool, 'collect', '--profile', 'dotnet-sampled-thread-time,dotnet-common',
                   '--providers', 'AssumptionZero-Diagnostics:0xFFFFFFFFFFFFFFFF:4',
                   '--buffersize', '256', '--show-child-io', '--output', str(folder/'runtime.nettrace'), '--', *cmd]
        metadata['command'] = command
        metadata['scope'] = 'EventPipe sampled thread time, GC/JIT/threading events; sampled stacks are not CPU accounting.'
        (folder/'collection.json').write_text(json.dumps(metadata, indent=2))
        subprocess.run(command, env=dict(os.environ,SIM_PROFILE_MARKERS='true'),check=True)
        subprocess.run([os.environ['DOTNET_HOST_PATH'],os.environ['AZ_TRACE_AUDIT'],
                        str(folder/'runtime.nettrace'),str(output),str(folder/'trace-audit.json')],check=True)
        with (folder/'sampled-thread-time-top.txt').open('w') as f:
            subprocess.run([*tool, 'report', str(folder/'runtime.nettrace'), 'topN', '-n', '50'], stdout=f, stderr=subprocess.STDOUT, check=True)
        return
    perf = shutil.which('perf')
    prefix = ['sudo', '-n'] if os.environ.get('AZ_PERF_SUDO') == 'true' else []
    # The shell stops after exec has closed Popen's startup pipe, before the client starts.
    child = subprocess.Popen(['/bin/sh', '-c', 'kill -STOP $$; exec "$@"', 'az-profile-gate', *cmd])
    profiler = None
    ctl = ack = None
    try:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            status = Path(f'/proc/{child.pid}/status').read_text()
            if '\nState:\tT' in status:
                break
            if child.poll() is not None:
                raise RuntimeError('Client gate exited before profiler attachment')
            time.sleep(.02)
        else:
            raise RuntimeError('Client gate failed to stop')
        for name in ['control', 'ack']:
            os.mkfifo(folder/name, 0o600)
        ctl = os.open(folder/'control', os.O_RDWR | os.O_NONBLOCK)
        ack = os.open(folder/'ack', os.O_RDWR | os.O_NONBLOCK)
        control = ['--delay=-1', '--control', f'fifo:{folder}/control,{folder}/ack']
        if kind == 'perf':
            destination = folder/'perf.data'
            destination.touch(mode=0o600)
            command = [*prefix, perf, 'record', '--no-buildid-cache', '--clockid', 'mono',
                       '-e', 'cpu-clock:u', '-F', '99', '--call-graph', 'dwarf,16384',
                       '-o', str(destination), '-p', str(child.pid), *control]
        elif kind == 'stat':
            destination = folder/'perf-stat.csv'
            destination.touch(mode=0o600)
            events = os.environ.get('AZ_PERF_STAT_EVENTS', 'task-clock,context-switches,cpu-migrations,page-faults,cycles:u,instructions:u')
            command = [*prefix, perf, 'stat', '-x', ',', '-o', str(destination), '-e', events,
                       '-p', str(child.pid), *control]
            metadata['scope'] = 'Whole-process counters including startup, warmup, drain and export; not measured-window totals.'
        else:
            raise ValueError('Unknown profile kind: ' + kind)
        metadata.update(command=command, pid=child.pid, effective_client_uid=os.getuid())
        (folder/'collection.json').write_text(json.dumps(metadata, indent=2))
        with (folder/'profiler.log').open('w') as log:
            profiler = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
            os.write(ctl, b'enable\n')
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                if select.select([ack], [], [], .1)[0] and b'ack' in os.read(ack, 4096):
                    break
                if profiler.poll() is not None:
                    raise RuntimeError('Profiler could not attach; see ' + str(folder/'profiler.log'))
            else:
                raise RuntimeError('Profiler did not acknowledge attachment')
            os.kill(child.pid, signal.SIGCONT)
            code = child.wait()
            if code:
                raise RuntimeError(f'Profiled client failed: {code}')
            profiler.wait(timeout=45)
            if profiler.returncode:
                raise RuntimeError(f'Profiler failed: {profiler.returncode}')
        for pattern in [f'perf-{child.pid}.map', f'jit-{child.pid}.dump', f'perfinfo-{child.pid}.map']:
            p = Path('/tmp')/pattern
            if p.is_file():
                shutil.copy2(p, folder/p.name)
        if kind == 'perf':
            report = json.loads(output.read_text())
            window = report['measurement_window']
            seconds = lambda n: f'{n//1000000000}.{n%1000000000:09d}'
            interval = seconds(window['start_monotonic_ns']) + ',' + seconds(window['end_monotonic_ns'])
            (folder/'measurement-window.json').write_text(json.dumps(window, indent=2))
            for name, extra in [('whole-process', []), ('measured-window', ['--time', interval])]:
                args = [perf, 'report', '--stdio', '--no-children', '--percent-limit', '0.1',
                        '--sort', 'comm,dso,symbol', '-i', str(destination), *extra]
                with (folder/(name+'.txt')).open('w') as f:
                    subprocess.run(args, stdout=f, stderr=subprocess.STDOUT, check=True)
            with (folder/'measured-window-stacks.txt').open('w') as f:
                subprocess.run([perf, 'script', '--ns', '-i', str(destination), '--time', interval],
                               stdout=f, stderr=subprocess.STDOUT, check=True)
            count=0
            with (folder/'measured-window-stacks.txt').open() as f:
                for line in f:
                    if re.search(r'\d+\.\d+:.*cpu-clock',line):
                        count+=1
            if count==0:
                raise RuntimeError('No user-mode CPU samples found inside the measured window')
            (folder/'profile-validation.json').write_text(json.dumps(dict(status='samples_present',
                measured_window_samples=count,scope='User-mode CPU-clock samples; kernel CPU is outside this sample set.'),indent=2))
        elif kind == 'stat':
            with destination.open() as f:
                rows=list(csv.reader(f))
            clocks=[r for r in rows if len(r)>2 and 'task-clock' in r[2]]
            if not clocks or not any(float(r[0].strip())>0 for r in clocks):
                raise RuntimeError('perf stat did not retain a positive task-clock count')
            (folder/'profile-validation.json').write_text(json.dumps(dict(status='task_clock_present',
                scope='Whole-process counts; unsupported hardware events remain explicit in the CSV.'),indent=2))
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
        if profiler is not None and profiler.poll() is None:
            # perf exits automatically when its sole attached process is gone.
            try:
                profiler.wait(timeout=20)
            except subprocess.TimeoutExpired:
                profiler.terminate()
        for fd in [ctl, ack]:
            if fd is not None:
                os.close(fd)
        for name in ['control', 'ack']:
            (folder/name).unlink(missing_ok=True)


if __name__ == '__main__':
    main()
