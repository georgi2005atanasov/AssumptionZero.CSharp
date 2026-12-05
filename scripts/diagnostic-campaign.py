#!/usr/bin/env python3
"""Prepare immutable builds, run Linux diagnostic experiments, and package evidence."""
import argparse
import concurrent.futures
import contextlib
import datetime as dt
import fcntl
import gzip
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import random
import shutil
import signal
import subprocess
import sys
import tarfile
import threading
import time
import uuid
import zipfile

sys.dont_write_bytecode = True
ROOT = Path(os.environ.get('AZ_DIAGNOSTIC_SOURCE_ROOT', str(Path(__file__).resolve().parents[1])))
RUST = Path('/home/sparrow/CLionProjects/assumption-zero')
KIT_ROOT = ROOT/'benchmark-results/diagnostic-kit'
RECORDING = ROOT/'output/performance-fix-2026-11-22/original-recording.azr'
RECORDING_SHA = 'ff2e9b133633028334f844ea75e7f7846cb003656cad2079085706ef1b9245bf'
DOTNET = Path('/home/sparrow/.dotnet/dotnet')
SIM_CPUS = '0,4,6,8,10,12,14'
SEED = 20261203
MEASURED = {'csharp':'f4ce8316e1dae51cf1a1c470accc951d4e1c0d73','rust':'088747495674dd459a4e77177c2a559571d48f00'}


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(file))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


results = load('diagnostic_results', 'diagnostic-results.py')
require, save = results.require, results.save


def stamp():
    return dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for data in iter(lambda:f.read(1024*1024),b''):
            h.update(data)
    return h.hexdigest()


def manifest(folder):
    return {str(p.relative_to(folder)):digest(p) for p in sorted(folder.rglob('*'))
            if p.is_file() and p.name != 'SHA256SUMS.json'}


def clean_environment():
    prefixes = ('DOTNET_', 'COMPLUS_', 'CARGO_', 'RUST', 'SIM_', 'AZ_')
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith(prefixes) and k not in ['EXECUTION_MODE','APP_CPUS','SIMULATOR_CPUS']}
    env.update(DOTNET_HOST_PATH=str(DOTNET), DOTNET_ROOT=str(DOTNET.parent), DOTNET_ROLL_FORWARD='LatestPatch',
               DOTNET_CLI_TELEMETRY_OPTOUT='1', DOTNET_NOLOGO='1')
    return env


def capture(cmd, cwd=None, env=None):
    return subprocess.check_output(list(map(str,cmd)), cwd=cwd, env=env or clean_environment(), text=True, stderr=subprocess.STDOUT).strip()


def command(cmd, log, cwd=None, env=None, live=False):
    cmd = list(map(str,cmd))
    with log.open('w') as f:
        f.write(json.dumps({'argv':cmd,'cwd':str(cwd),'utc':stamp()})+'\n')
        f.flush()
        # A separate process group supports cancellation while preserving the terminal
        # session used by sudo's credential cache for the optional native profiler.
        child=subprocess.Popen(cmd, cwd=cwd, env=env or clean_environment(), stdout=subprocess.PIPE if live else f,
                               stderr=subprocess.STDOUT, text=True, process_group=0)
        try:
            if live:
                for line in child.stdout:
                    f.write(line);f.flush();print(line,end='',flush=True)
            code=child.wait()
            if code:
                raise RuntimeError(f'Command exited {code}. See {log}')
        except BaseException:
            if child.poll() is None:
                with contextlib.suppress(ProcessLookupError,PermissionError):
                    os.killpg(child.pid,signal.SIGINT)
                try:
                    child.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    with contextlib.suppress(ProcessLookupError,PermissionError):
                        os.killpg(child.pid,signal.SIGKILL)
                    child.wait()
            raise


def host():
    def read(p):
        try:
            return p.read_text().strip()
        except OSError:
            return None
    cpus = {}
    for cpu in [0,2,3,4,6,8,10,12,14]:
        base = Path(f'/sys/devices/system/cpu/cpu{cpu}')
        cpus[str(cpu)] = {k:read(base/k) for k in ['topology/physical_package_id','topology/core_id','topology/thread_siblings_list',
                          'cpufreq/scaling_governor','cpufreq/scaling_cur_freq','cpufreq/scaling_min_freq','cpufreq/scaling_max_freq','cpufreq/energy_performance_preference']}
    power = {p.name:{k:read(p/k) for k in ['type','online','status','capacity']} for p in Path('/sys/class/power_supply').glob('*')}
    thermal = {p.name:{k:read(p/k) for k in ['type','temp']} for p in Path('/sys/class/thermal').glob('thermal_zone*')}
    return dict(utc=dt.datetime.now(dt.timezone.utc).isoformat(), monotonic_ns=time.monotonic_ns(), cpus=cpus,
                controller_affinity=sorted(os.sched_getaffinity(0)),
                power=power, thermal=thermal, loadavg=read(Path('/proc/loadavg')), boot_id=read(Path('/proc/sys/kernel/random/boot_id')),
                perf_event_paranoid=read(Path('/proc/sys/kernel/perf_event_paranoid')), uname=platform.uname()._asdict())


def preflight(kit, free_gib=30, check_power=True):
    require(platform.system()=='Linux', 'This campaign is for the Linux host.')
    require(os.getuid()!=0, 'Run as your normal user; only the native profiler may use sudo.')
    require(RECORDING.is_file() and digest(RECORDING)==RECORDING_SHA, 'Original replay archive is missing or has changed.')
    require(shutil.disk_usage(ROOT).free >= free_gib*2**30, f'At least {free_gib} GiB free space is required.')
    require(set([0,2,3,4,6,8,10,12,14]) <= os.sched_getaffinity(0), 'Required CPU IDs are not allowed.')
    snapshot = host()
    cpus = snapshot['cpus']
    physical = lambda c:(cpus[str(c)]['topology/physical_package_id'],cpus[str(c)]['topology/core_id'])
    require(physical(2)==physical(3) and physical(2) not in {physical(c) for c in [0,4,6,8,10,12,14]}, 'CPU topology no longer matches the original experiment.')
    ac = [p for p in snapshot['power'].values() if p['type'] in ['Mains','USB','USB_C'] and p['online'] is not None]
    if check_power:
        require(not ac or any(p['online']=='1' for p in ac), 'Connect the laptop to mains power before recording.')
    if kit:
        expected = json.loads((kit/'SHA256SUMS.json').read_text())
        require(manifest(kit)==expected, 'Prepared kit changed. Prepare it again before recording.')
        build = json.loads((kit/'build.json').read_text())
        require(capture([DOTNET,'--info'])==build['dotnet_info'], '.NET installation changed since preparation.')
        for path, sha in build['runtime_artifacts'].items():
            require(Path(path).is_file() and digest(Path(path))==sha, 'Runtime file changed: '+path)
    return snapshot


def host_changes(before, after):
    problems=[]
    if before['boot_id'] != after['boot_id']:
        problems.append('Host boot changed')
    ac=[p for p in after['power'].values() if p['type'] in ['Mains','USB','USB_C'] and p['online'] is not None]
    if ac and not any(p['online']=='1' for p in ac):
        problems.append('Mains power disconnected')
    for cpu in before['cpus']:
        for key in ['cpufreq/scaling_governor','cpufreq/scaling_min_freq','cpufreq/scaling_max_freq','cpufreq/energy_performance_preference']:
            if before['cpus'][cpu][key] != after['cpus'][cpu][key]:
                problems.append(f'CPU {cpu} policy changed: {key}')
    return problems


def source_archive(repo, target):
    # Include reviewed tracked files and new task files, excluding caches, reports and private credentials.
    names = capture(['git','ls-files','-z'],cwd=repo).split('\0')
    extras = []
    if repo==ROOT:
        extras = ['scripts/diagnostic-campaign.py','scripts/diagnostic-results.py','scripts/diagnostic-profile.py',
                  'scripts/DiagnosticTraceAudit/DiagnosticTraceAudit.csproj','scripts/DiagnosticTraceAudit/Program.cs',
                  'scripts/run-diagnostics.sh','scripts/test-diagnostic-campaign.py',
                  'AssumptionZero.Infrastructure/Benchmarking/WorkClassification.cs',
                  'AssumptionZero.Infrastructure/Benchmarking/DiagnosticMarkers.cs',
                  'AssumptionZero.Infrastructure/Benchmarking/RuntimeEvidence.cs']
    with tarfile.open(target,'x:gz') as tar:
        for name in sorted(set(names+extras)):
            p=repo/name
            if p.is_file() and p.suffix.lower() in ['.cs','.csproj','.sln','.rs','.toml','.lock','.json','.py','.sh','.md','.txt']:
                tar.add(p,arcname=name,recursive=False)


def prepare():
    preflight(None, free_gib=40, check_power=False)
    kit = KIT_ROOT/('prepared-'+stamp()+'-'+uuid.uuid4().hex[:4])
    kit.mkdir(parents=True)
    (kit/'build-logs').mkdir()
    env=clean_environment()
    print('Building and freezing the original and diagnostic clients...',flush=True)
    command([DOTNET,'build','AssumptionZero.sln','-c','Release','--no-restore'],kit/'build-logs/current-csharp.log',ROOT,env)
    command(['cargo','build','--release','--locked','--offline'],kit/'build-logs/current-rust.log',RUST,env)
    for lang, repo in [('csharp',ROOT),('rust',RUST)]:
        baseline=KIT_ROOT/'baseline'/lang
        if not baseline.exists():
            baseline.mkdir(parents=True)
            raw=subprocess.check_output(['git','archive',MEASURED[lang]],cwd=repo)
            archive=KIT_ROOT/f'baseline-{lang}-source.tar'
            archive.write_bytes(raw)
            with tarfile.open(archive) as tar:
                tar.extractall(baseline,filter='data')
        argv=[DOTNET,'build','AssumptionZero.sln','-c','Release','--no-restore'] if lang=='csharp' else ['cargo','build','--release','--locked','--offline']
        command(argv,kit/f'build-logs/baseline-{lang}.log',baseline,env)
        shutil.copy2(KIT_ROOT/f'baseline-{lang}-source.tar',kit/f'baseline-{lang}-source.tar')
        source_archive(repo,kit/f'diagnostic-{lang}-source.tar.gz')
        (kit/f'{lang}.patch').write_bytes(subprocess.check_output(['git','diff','--binary',MEASURED[lang]],cwd=repo))
    # Debug information only for the profiling Rust build. Normal release builds stay separate.
    profile_env=dict(env,CARGO_TARGET_DIR=str(KIT_ROOT/'profile-target'),CARGO_PROFILE_RELEASE_DEBUG='2')
    command(['cargo','build','--release','--locked','--offline'],kit/'build-logs/profile-rust.log',RUST,profile_env)
    (kit/'cargo-evidence').mkdir()
    for label, target in [('diagnostic',RUST/'target'),('baseline',KIT_ROOT/'baseline/rust/target'),('profile',KIT_ROOT/'profile-target')]:
        for fingerprint in (target/'release/.fingerprint').glob('assumption-zero-*/*.json'):
            shutil.copy2(fingerprint,kit/'cargo-evidence'/(label+'-'+fingerprint.parent.name+'-'+fingerprint.name))
    (kit/'cargo-evidence/metadata.json').write_text(capture(['cargo','metadata','--locked','--offline','--format-version','1'],RUST)+'\n')
    for variant, base in [('diagnostic',ROOT),('baseline',KIT_ROOT/'baseline/csharp')]:
        shutil.copytree(base/'AssumptionZero.App/bin/Release/net10.0',kit/'bin'/variant/'csharp')
    shutil.copytree(ROOT/'AssumptionZero.Simulator/bin/Release/net10.0',kit/'bin/coordinator')
    for variant, file in [('diagnostic',RUST/'target/release/assumption-zero'),
                          ('baseline',KIT_ROOT/'baseline/rust/target/release/assumption-zero'),
                          ('profile',KIT_ROOT/'profile-target/release/assumption-zero')]:
        dest=kit/'bin'/variant/'rust'
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(file,dest)
    (kit/'rust-inputs/src').mkdir(parents=True)
    shutil.copy2(RUST/'src/symbols.json',kit/'rust-inputs/src/symbols.json')
    shutil.copytree(ROOT/'benchmark-results/diagnostic-tools',kit/'tools')
    trace_dir=next((kit/'tools').rglob('dotnet-trace.dll')).parent
    command([DOTNET,'build','scripts/DiagnosticTraceAudit/DiagnosticTraceAudit.csproj','-c','Release',
             '-p:TraceToolDirectory='+str(trace_dir)],kit/'build-logs/trace-audit.log',ROOT,env)
    shutil.copytree(ROOT/'scripts/DiagnosticTraceAudit/bin/Release/net10.0',kit/'bin/trace-audit')
    (kit/'scripts').mkdir()
    for name in ['diagnostic-campaign.py','diagnostic-results.py','diagnostic-profile.py','run-diagnostics.sh','test-diagnostic-campaign.py']:
        shutil.copy2(ROOT/'scripts'/name,kit/'scripts'/name)
    runtime_paths=[DOTNET]
    runtime_paths += list((DOTNET.parent/'shared/Microsoft.NETCore.App/10.0.12').glob('*'))
    runtime_paths += list((DOTNET.parent/'shared/Microsoft.AspNetCore.App/10.0.12').glob('*'))
    runtime_paths += list((DOTNET.parent/'host/fxr/10.0.12').glob('*'))
    runtime_artifacts={str(p):digest(p) for p in sorted(runtime_paths) if p.is_file()}
    build=dict(created_utc=stamp(),dotnet_info=capture([DOTNET,'--info']),rustc=capture(['rustc','--version','--verbose'],RUST),
               cargo=capture(['cargo','--version'],RUST),dotnet_trace=capture([DOTNET,'--roll-forward','Major',next((kit/'tools').rglob('dotnet-trace.dll')),'--version']),
               perf=capture(['perf','--version']),runtime_artifacts=runtime_artifacts,original_commits=MEASURED,
               current_heads={l:capture(['git','rev-parse','HEAD'],p) for l,p in [('csharp',ROOT),('rust',RUST)]},
               recording_sha256=RECORDING_SHA,recording_path=str(RECORDING),host=host(),
               rust_profile={'normal':'release defaults; overflow-checks=false; empty RUSTFLAGS',
                             'profile':'same release settings plus CARGO_PROFILE_RELEASE_DEBUG=2'},
               runtime_scope='The exact runtime modules, runtimeconfig, build logs and requested overrides are retained. Undocumented internal effective values are not invented.')
    save(kit/'build.json',build)
    save(kit/'SHA256SUMS.json',manifest(kit))
    (KIT_ROOT/'latest.txt').write_text(str(kit)+'\n')
    print('Prepared:',kit,flush=True)
    return kit


def schedule(mode):
    rows=[]
    def add(name,pairs=1,cpus='2,3',spin=None,classify=False,variant='diagnostic',profile=None,first='CSharp',languages=None):
        rows.append(dict(name=name,pairs=pairs,cpus=cpus,spin=spin,classify=classify,variant=variant,profile=profile,
                         first_language=first,languages=languages or ['CSharp','Rust']))
    if mode=='smoke':
        add('baseline',variant='baseline')
        add('classification-off',first='Rust')
        add('classification-on',classify=True)
        add('zero-spin',spin=0,first='Rust')
        add('single-cpu',cpus='2')
        return rows
    if mode=='trace-smoke':
        add('dotnet-trace',profile='dotnet',languages=['CSharp'])
        return rows
    # Profile first: any access failure is detected before spending days recording.
    add('native-profile-1',profile='perf',variant='profile')
    add('native-profile-2',profile='perf',variant='profile',first='Rust')
    add('native-counters',profile='stat')
    add('dotnet-trace-1',profile='dotnet',languages=['CSharp'])
    add('dotnet-trace-2',profile='dotnet',languages=['CSharp'])
    # Five balanced Latin-cycle blocks, 2 pairs per build/classification condition.
    treatments=[('original','baseline',False),('diagnostic-off','diagnostic',False),('classified','diagnostic',True)]
    rng=random.Random(SEED)
    for block in range(5):
        order=treatments[:]
        rng.shuffle(order)
        for label,variant,classification in order:
            add(f'instrumentation-{block+1}-{label}',2,variant=variant,classify=classification,first='CSharp' if block%2==0 else 'Rust')
    # Four crossover blocks; each spin condition receives 20 pairs in total.
    for block in range(4):
        for spin in ([None,0] if block%2==0 else [0,None]):
            add(f'spin-{block+1}-'+('default' if spin is None else 'zero'),5,spin=spin,first='CSharp' if block%2==0 else 'Rust')
    if mode=='full':
        # Ten blocks PER configuration, 25 pairs each: 250 single + 250 whole-core.
        for block in range(10):
            for cpus in (['2','2,3'] if block%2==0 else ['2,3','2']):
                add(f'affinity-{block+1}-'+('single' if cpus=='2' else 'whole'),25,cpus=cpus,first='CSharp' if block%2==0 else 'Rust')
    return rows


def perf_access(output):
    with (output/'perf-access.log').open('w') as f:
        code=subprocess.run(['perf','stat','-e','task-clock','--','true'],stdout=f,stderr=subprocess.STDOUT).returncode
    prefix=[]
    if code:
        print('Native CPU profiling needs administrator access. Only perf is elevated; benchmark clients remain your user. No system settings will change.',flush=True)
        subprocess.run(['sudo','-v'],check=True)
        prefix=['sudo','-n']
    with (output/'perf-events.log').open('w') as f:
        events='task-clock,context-switches,cpu-migrations,page-faults,cycles:u,instructions:u'
        code=subprocess.run([*prefix,'perf','stat','-e',events,'--','true'],stdout=f,stderr=subprocess.STDOUT).returncode
        if code:
            events='task-clock,context-switches,cpu-migrations,page-faults'
            subprocess.run([*prefix,'perf','stat','-e',events,'--','true'],stdout=f,stderr=subprocess.STDOUT,check=True)
    return bool(prefix),events


def compress_raw(folder):
    for pattern in ['*.samples.csv','*.classes.csv']:
        for p in folder.glob(pattern):
            target=Path(str(p)+'.gz')
            with p.open('rb') as source,gzip.open(target,'xb',compresslevel=5) as dest:
                shutil.copyfileobj(source,dest,1024*1024)
            p.unlink()


def pack(output):
    archive=output.parent/(output.name+'-return.zip')
    tmp=archive.with_suffix('.partial.zip')
    tmp.unlink(missing_ok=True)
    hashes={}
    raw={}
    for p in sorted(output.rglob('*')):
        if p.is_file():
            name=str(p.relative_to(output))
            if p.name.endswith(('.samples.csv.gz','.classes.csv.gz','.samples.csv','.classes.csv')):
                raw[name]=dict(bytes=p.stat().st_size,sha256=digest(p))
            elif p.name!='RETURN-SHA256SUMS.json':
                hashes[name]=digest(p)
    save(output/'retained-raw-files.json',raw)
    hashes['retained-raw-files.json']=digest(output/'retained-raw-files.json')
    save(output/'RETURN-SHA256SUMS.json',hashes)
    with zipfile.ZipFile(tmp,'w',zipfile.ZIP_DEFLATED,compresslevel=5) as z:
        for name in sorted(hashes):
            z.write(output/name,name)
        z.write(output/'RETURN-SHA256SUMS.json','RETURN-SHA256SUMS.json')
    tmp.replace(archive)
    print('Send back this file:',archive,flush=True)
    print('Keep the results directory too; it contains the full raw latency recordings.',flush=True)
    return archive


def run(kit, mode, resume=None, without_perf=False):
    output=resume or ROOT/'benchmark-results'/('diagnostic-campaign-'+stamp()+'-'+uuid.uuid4().hex[:4])
    if resume:
        mode=json.loads((output/'plan.json').read_text())['mode']
    snapshot=preflight(kit,free_gib=100 if mode=='full' else 30,check_power=mode not in ['smoke','trace-smoke'])
    kit_hash=digest(kit/'SHA256SUMS.json')
    if resume:
        plan=json.loads((output/'plan.json').read_text())
        require(plan['kit_hash']==kit_hash,'Resume requires the original prepared kit.')
        mode=plan['mode']
        rows=plan['stages']
    else:
        output.mkdir(parents=True)
        rows=schedule(mode)
        if without_perf:
            rows=[r for r in rows if r['profile'] not in ['perf','stat']]
        plan=dict(protocol='diagnostic-campaign-linux-v1',mode=mode,seed=SEED,kit=str(kit),kit_hash=kit_hash,
                  recording_sha256=RECORDING_SHA,messages=10000 if mode in ['smoke','trace-smoke'] else 500000,
                  seconds=4 if mode in ['smoke','trace-smoke'] else 135,stages=rows,
                  native_profiles_explicitly_skipped=without_perf,
                  affinity_design='10 crossover blocks per configuration, 25 pairs/block: 250 pairs per configuration; matched block orders and balanced leading languages.',
                  spin_design='4 crossover blocks per setting, 5 pairs/block: 20 pairs per setting.',
                  instrumentation_design='5 seeded permutations of three conditions; 2 pairs per condition/block; exact original source vs added boundary telemetry with classes off vs on.',
                  interpretation='New experiments. Never pool modified, original, profiled or November recordings. Asynchronous work can differ; compare work and class counts.')
        save(output/'plan.json',plan)
        shutil.copytree(kit,output/'kit')
    print('Results:',output,flush=True)
    print('Resume after interruption with: bash '+str(ROOT/'scripts/run-diagnostics.sh')+' --resume '+str(output),flush=True)
    # Keep controller validation, the host monitor and profiler processes off the tested core.
    # Each client receives its own explicit taskset command from the coordinator.
    os.sched_setaffinity(0,set(map(int,SIM_CPUS.split(','))))
    stop=threading.Event()
    sudo_stop=threading.Event()
    workers=[]
    anomalies=[]
    def monitor():
        with (output/'host-observations.jsonl').open('a') as f:
            while not stop.is_set():
                observed=host()
                if mode not in ['smoke','trace-smoke']:
                    anomalies.extend(host_changes(snapshot,observed))
                f.write(json.dumps(observed)+'\n');f.flush();stop.wait(30)
    thread=threading.Thread(target=monitor,daemon=True);thread.start();workers.append(thread)
    state={'status':'running','started_utc':stamp(),'host_start':snapshot,'completed_stages':[]}
    save(output/'status.json',state)
    reference=None
    use_sudo=False
    events=''
    try:
        pending=[r for r in rows if not (output/r['name']/'completed.json').exists()]
        if any(r['profile'] in ['perf','stat'] for r in pending):
            use_sudo,events=perf_access(output)
            if use_sudo:
                def refresh_sudo():
                    while not sudo_stop.wait(45):
                        subprocess.run(['sudo','-n','-v'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                thread=threading.Thread(target=refresh_sudo,daemon=True);thread.start();workers.append(thread)
        for number,stage in enumerate(rows,1):
            folder=output/stage['name']
            completed=folder/'completed.json'
            if completed.exists():
                recorded=json.loads(completed.read_text())
                for name,sha in recorded['files'].items():
                    require(digest(folder/name)==sha,'Completed output changed: '+str(folder/name))
                if reference is None:
                    reference=recorded['deterministic_reference']
                require(reference==recorded['deterministic_reference'],'Resumed deterministic references differ')
                state['completed_stages'].append(stage['name'])
                continue
            if folder.exists():
                attempts=output/'incomplete-attempts';attempts.mkdir(exist_ok=True)
                folder.rename(attempts/(folder.name+'-'+stamp()))
            if stage['profile'] not in ['perf','stat']:
                sudo_stop.set()
            print(f'[{number}/{len(rows)}] {stage["name"]}: {stage["pairs"]} pair(s), CPUs {stage["cpus"]}',flush=True)
            state.update(stage=stage['name'],stage_started_utc=stamp())
            save(output/'status.json',state)
            env=clean_environment()
            env.update(SIM_CLASSIFY=str(stage['classify']).lower(),SIM_SOURCE_REVISION='frozen-kit:'+kit_hash)
            variant=stage['variant']
            cvariant='diagnostic' if variant=='profile' else variant
            cmd=['taskset','--cpu-list',SIM_CPUS,str(DOTNET),str(kit/'bin/coordinator/AssumptionZero.Simulator.dll'),'closed-loop',
                 '--recording-file',str(RECORDING),'--max-messages',str(plan['messages']),'--target-duration-seconds',str(plan['seconds']),
                 '--repetitions',str(stage['pairs']),'--baseline-repetitions','0','--rust-root',str(kit/'rust-inputs'),
                 '--csharp-app',str(kit/'bin'/cvariant/'csharp/AssumptionZero.App.dll'),'--rust-app',str(kit/'bin'/variant/'rust'),
                 '--app-cpus',stage['cpus'],'--first-language',stage['first_language'],'--out',str(folder)]
            if stage['spin'] is not None:
                cmd+=['--threadpool-spin-limit',str(stage['spin'])]
            if len(stage['languages'])==1:
                cmd+=['--language',stage['languages'][0]]
            if stage['profile']:
                cmd+=['--client-wrapper',str(kit/'scripts/diagnostic-profile.py')]
                env.update(AZ_PROFILE_KIND=stage['profile'],AZ_PERF_SUDO=str(use_sudo).lower(),AZ_PERF_STAT_EVENTS=events,
                           AZ_TRACE_AUDIT=str(kit/'bin/trace-audit/DiagnosticTraceAudit.dll'),
                           AZ_DOTNET_TRACE=str(next((kit/'tools').rglob('dotnet-trace.dll'))))
                if stage['profile']=='perf':
                    env.update(DOTNET_PerfMapEnabled='1',DOTNET_PerfMapShowOptimizationTiers='1')
            before=host()
            if mode not in ['smoke','trace-smoke']:
                anomalies.extend(host_changes(snapshot,before))
                require(not anomalies,'Host conditions changed: '+ '; '.join(sorted(set(anomalies))))
            command(cmd,output/(stage['name']+'.log'),ROOT,env,live=True)
            after=host()
            save(folder/'host-boundaries.json',dict(start=before,end=after))
            if mode not in ['smoke','trace-smoke']:
                anomalies.extend(host_changes(snapshot,after))
                require(not anomalies,'Host conditions changed during recording: '+ '; '.join(sorted(set(anomalies))))
            reference=results.validate(folder,stage,reference)
            compress_raw(folder)
            save(completed,dict(stage=stage,deterministic_reference=reference,files=manifest(folder)))
            state['completed_stages'].append(stage['name'])
            save(output/'status.json',state)
        state['status']='complete_with_native_profiles_skipped' if plan.get('native_profiles_explicitly_skipped') else 'complete'
    except BaseException as e:
        state.update(status='interrupted' if isinstance(e,KeyboardInterrupt) else 'failed',error=str(e),error_type=type(e).__name__)
        raise
    finally:
        stop.set();sudo_stop.set()
        for worker in workers:
            worker.join(timeout=3)
        state.update(ended_utc=stamp(),host_end=host(),host_condition_anomalies=sorted(set(anomalies)))
        save(output/'status.json',state)
        pack(output)
    return output


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['prepare','check','run','pack'],nargs='?',default='run')
    parser.add_argument('--mode',choices=['full','diagnostics','smoke','trace-smoke'],default='full')
    parser.add_argument('--resume',type=Path)
    parser.add_argument('--kit',type=Path)
    parser.add_argument('--out',type=Path)
    parser.add_argument('--without-perf',action='store_true',help='Explicitly skip native profiles; output status records the missing evidence.')
    parser.add_argument('--dry-run',action='store_true')
    args=parser.parse_args()
    if args.action=='pack':
        require(args.out,'pack requires --out RESULTS_DIRECTORY')
        pack(args.out.resolve());return
    kit=args.kit
    if args.resume:
        kit=Path(json.loads((args.resume/'plan.json').read_text())['kit'])
    if kit is None and (KIT_ROOT/'latest.txt').exists():
        kit=Path((KIT_ROOT/'latest.txt').read_text().strip())
    if args.dry_run:
        rows=schedule(args.mode)
        print(json.dumps(dict(mode=args.mode,stages=rows,paced_hours=sum(s['pairs']*len(s['languages'])*135 for s in rows)/3600,
                              note='Add deterministic checks and file validation time.'),indent=2));return
    lock=ROOT/'benchmark-results/review-campaign.lock'
    lock.parent.mkdir(exist_ok=True)
    with lock.open('w') as fd:
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('Another recording/preparation launcher is already running.')
        if args.action=='prepare':
            prepare();return
        require(kit and kit.is_dir(),'Run the prepare command before recording.')
        if args.action=='run' and Path(__file__).resolve().parent != kit/'scripts':
            env=dict(os.environ,AZ_DIAGNOSTIC_SOURCE_ROOT=str(ROOT))
            os.execvpe(sys.executable,[sys.executable,str(kit/'scripts/diagnostic-campaign.py'),*sys.argv[1:]],env)
        if args.action=='check':
            preflight(kit,check_power=False)
            print('Prepared kit, exact replay, runtime files, disk space and CPU topology verified. Native profiling permissions are checked interactively at recording start.');return
        run(kit,args.mode,args.resume,args.without_perf)


if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    signal.signal(signal.SIGHUP,lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except (ValueError,RuntimeError,OSError,subprocess.SubprocessError) as error:
        sys.exit('Diagnostic campaign stopped: '+str(error))
