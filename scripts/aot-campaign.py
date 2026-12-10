#!/usr/bin/env python3
"""Validate and compare the same source-generated client under JIT/AOT plus Rust."""
import argparse
import datetime as dt
import hashlib
import gzip
import fcntl
import json
import os
from pathlib import Path
import random
import shutil
import signal
import time
import subprocess
import threading

ROOT = Path(__file__).resolve().parents[1]
VARIANTS = ['jit-default','jit-zero','aot-default','aot-zero','rust']


def schedule(blocks):
    rng=random.Random(20261206)
    orders=[]
    for block in range(blocks):
        if block%2==0:
            order=VARIANTS.copy(); rng.shuffle(order)
        else:
            order=list(reversed(orders[-1]))
        orders.append(order)
    return orders


def check_manifest(root, expected):
    actual={str(f.relative_to(root)):sha(f) for f in root.rglob('*')
            if f.is_file() and f.name!='SHA256SUMS.json'}
    if actual != expected:
        raise RuntimeError('Frozen files changed: '+str(root))


def compress_samples(folder):
    for file in folder.glob('*.samples.csv'):
        original=sha(file)
        target=file.with_suffix(file.suffix+'.gz')
        with file.open('rb') as src, gzip.open(target,'wb',compresslevel=1) as dst:
            shutil.copyfileobj(src,dst)
        with gzip.open(target,'rb') as check:
            if hashlib.file_digest(check,'sha256').hexdigest()!=original:
                raise RuntimeError('Raw sample compression failed verification.')
        save(file.with_suffix(file.suffix+'.integrity.json'),
             dict(raw_sha256=original,raw_bytes=file.stat().st_size,gzip_sha256=sha(target)))
        file.unlink() # The verified, lossless compressed raw stream is retained.



def sha(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def save(path, value):
    temporary=path.with_name(path.name+'.tmp')
    temporary.write_text(json.dumps(value, indent=2) + '\n')
    temporary.replace(path)


def prepare_resume(out, orders, status, initial):
    # Preserve the whole unfinished block, including completed variants.
    for block,order in enumerate(orders,1):
        labels=[f'block-{block}-{v}' for v in order]
        if not all(label in status['completed'] for label in labels):
            archive=out/'interrupted'/str(time.time_ns())
            for label in labels:
                for file in [out/label,out/(label+'.log')]:
                    if file.exists():
                        archive.mkdir(parents=True,exist_ok=True)
                        shutil.move(str(file),archive/file.name)
                if label in status['completed']:status['completed'].remove(label)
    for label in status['completed']:
        folder=out/label
        check_manifest(folder,json.loads((folder/'SHA256SUMS.json').read_text()))
    save(out/('resume-'+str(time.time_ns())+'.json'),
         dict(host=initial,retained=status['completed']))


def host():
    def read(path):
        try:
            return path.read_text().strip()
        except OSError:
            return None
    return dict(utc=dt.datetime.now(dt.timezone.utc).isoformat(),
        boot_id=read(Path('/proc/sys/kernel/random/boot_id')),
        power={p.name:{k:read(p/k) for k in ['type','online','capacity','status']}
               for p in Path('/sys/class/power_supply').glob('*')},
        cpu={str(n):{k:read(Path(f'/sys/devices/system/cpu/cpu{n}')/k) for k in
            ['topology/thread_siblings_list','cpufreq/scaling_governor','cpufreq/energy_performance_preference',
             'cpufreq/scaling_min_freq','cpufreq/scaling_max_freq']} for n in [2,3]},
        thermal={p.name:read(p/'temp') for p in Path('/sys/class/thermal').glob('thermal_zone*')},
        loadavg=read(Path('/proc/loadavg')))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['out','jit','aot','simulator','rust','rust-root','recording','dotnet']:
        p.add_argument('--'+name, type=Path, required=True)
    p.add_argument('--blocks',type=int,default=4)
    p.add_argument('--seconds',type=float,default=135)
    p.add_argument('--allow-battery',action='store_true')
    p.add_argument('--resume',action='store_true')
    p.add_argument('--kit',type=Path,required=True)
    p.add_argument('--dry-run',action='store_true',help='Check the kit and print the plan without launching clients.')
    a=p.parse_args()
    if a.blocks < 2 or a.seconds <= 0:
        p.error('At least two blocks and a positive replay duration are required.')
    a.out=a.out.resolve()
    if a.out.exists() != a.resume:
        raise RuntimeError('Use a new output directory, or --resume for an existing campaign.')
    a.kit=a.kit.resolve()
    kit_manifest=json.loads((a.kit/'SHA256SUMS.json').read_text())
    check_manifest(a.kit,kit_manifest)
    lock=(a.kit.parent/'aot-campaign.lock').open('w')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    if shutil.disk_usage(a.out.parent).free < 30*2**30:
        raise RuntimeError('At least 30 GiB free disk space is required.')
    for name in ['jit','aot','simulator','rust','rust_root','recording','dotnet']:
        setattr(a,name,getattr(a,name).resolve())
        if not getattr(a,name).exists():
            raise FileNotFoundError(getattr(a,name))
    if sha(a.recording) != 'ff2e9b133633028334f844ea75e7f7846cb003656cad2079085706ef1b9245bf':
        raise RuntimeError('This protocol requires the original 500000-frame recording.')
    if not {0,2,3,4,6,8,10,12,14} <= os.sched_getaffinity(0):
        raise RuntimeError('Required CPU affinity is unavailable.')
    if a.dry_run:
        print(json.dumps(dict(benchmark_started=False,kit_verified=True,blocks=a.blocks,
            timed_runs=a.blocks*5,replay_hours=a.blocks*5*a.seconds/3600,
            first_blocks=schedule(a.blocks)[:2],current_host=host()),indent=2))
        return
    def interrupted(signum, frame):
        raise InterruptedError('Campaign interrupted by signal '+str(signum))
    for signum in [signal.SIGTERM,signal.SIGHUP]:signal.signal(signum,interrupted)
    def check_power():
        h=host()
        if h['cpu']['2']['topology/thread_siblings_list'] != '2-3':
            raise RuntimeError('CPU 2/3 topology differs from the measured host.')
        ac=[v for v in h['power'].values() if v['type'] in ['Mains','USB','USB_C']]
        if not a.allow_battery and (not ac or not any(v['online']=='1' for v in ac)):
            raise RuntimeError('Connect AC power or explicitly choose --allow-battery.')
        return h
    initial=check_power()
    a.out.mkdir(parents=True,exist_ok=a.resume)
    orders=schedule(a.blocks)
    paths={k:str(getattr(a,k)) for k in ['jit','aot','simulator','rust','recording','dotnet']}
    plan=dict(format=1, purpose='Exploratory matched-source deployment and spin comparison',
        seed=20261206, blocks=orders, messages=500000, excluded_frames=50000, seconds=a.seconds,
        app_cpus='2,3',simulator_cpus='0,4,6,8,10,12,14',allow_battery=a.allow_battery,
        gc_event_listener=False,classification=False,source_generation='Both C# builds',
        paths=paths,sha256={k:sha(v) for k,v in paths.items()},initial_host=initial,
        kit_manifest_sha256=sha(a.kit/'SHA256SUMS.json'),
        limitations=['Pilot has four blocks; full campaign has 250 blocks.',
            'Fixed-rate replay does not estimate saturation throughput.',
            'GC event listener disabled in both builds; runtime total pause and collection counters remain.',
            'Asynchronous operation counts can differ.'])
    if a.resume:
        old=json.loads((a.out/'plan.json').read_text())
        for key in ['blocks','seconds','paths','sha256','kit_manifest_sha256','allow_battery']:
            if old[key]!=plan[key]:raise RuntimeError('Resume configuration differs: '+key)
        plan=old
    else:save(a.out/'plan.json',plan)
    env={k:v for k,v in os.environ.items() if not k.upper().startswith(('DOTNET_','COMPLUS_','SIM_','AZ_','RUST','CARGO_'))}
    env.update(DOTNET_HOST_PATH=str(a.dotnet),DOTNET_ROOT=str(a.dotnet.parent),
        SIM_GC_EVENTS='false',SIM_CLASSIFY='false',DOTNET_CLI_TELEMETRY_OPTOUT='1')
    stop=threading.Event()
    def observe():
        with (a.out/'host-observations.jsonl').open('a') as f:
            while not stop.is_set():
                try:
                    f.write(json.dumps(host())+'\n');f.flush()
                except Exception as e:
                    observation_errors.append(repr(e))
                stop.wait(30)
    observation_errors=[]
    monitor=threading.Thread(target=observe,daemon=True);monitor.start()
    status=json.loads((a.out/'status.json').read_text()) if a.resume else dict(state='running',completed=[])
    if status['state']=='complete':raise RuntimeError('Campaign is already complete.')
    status.update(state='running',resumed_utc=dt.datetime.now(dt.timezone.utc).isoformat())
    if a.resume:
        prepare_resume(a.out,orders,status,initial)

    def run(label,variant,validation):
        if label in status['completed']:return
        before=check_power()
        if shutil.disk_usage(a.out).free < 5*2**30:raise RuntimeError('Less than 5 GiB free space.')
        if (a.out/label).exists():
            archive=a.out/'interrupted'/str(time.time_ns());archive.mkdir(parents=True)
            shutil.move(str(a.out/label),archive/label)
            if (a.out/(label+'.log')).exists():shutil.move(str(a.out/(label+'.log')),archive/(label+'.log'))
        if sha(paths['simulator']) != json.loads((a.out/'plan.json').read_text())['sha256']['simulator']:
            raise RuntimeError('Simulator changed during campaign.')
        binary=a.aot if variant.startswith('aot') else a.jit
        cmd=['taskset','--cpu-list','0,4,6,8,10,12,14',str(a.dotnet),str(a.simulator),'closed-loop',
            '--recording-file',str(a.recording),'--max-messages','500000',
            '--target-duration-seconds',str(a.seconds),'--repetitions','1','--baseline-repetitions','0',
            '--validation-repetitions','2' if validation else '0',
            '--rust-root',str(a.rust_root),'--rust-app',str(a.rust),'--csharp-app',str(binary),
            '--language','Rust' if variant=='rust' else 'CSharp','--app-cpus','2,3',
            '--out',str(a.out/label)]
        if validation:cmd+=['--check-only','true']
        if variant.endswith('zero'):cmd+=['--threadpool-spin-limit','0']
        status['current']=label;save(a.out/'status.json',status)
        print('Starting '+label,flush=True)
        with (a.out/(label+'.log')).open('w') as log:
            log.write(json.dumps({'argv':cmd})+'\n');log.flush()
            child=subprocess.Popen(cmd,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
            try:
                child.wait(timeout=1500)
                if child.returncode:raise RuntimeError(f'{label} exited {child.returncode}; see its log.')
            except BaseException:
                if child.poll() is None:
                    os.killpg(child.pid,signal.SIGINT)
                    try:child.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        os.killpg(child.pid,signal.SIGKILL);child.wait()
                raise
        after=check_power()
        if observation_errors:raise RuntimeError('Host observation failed: '+observation_errors[-1])
        if before['boot_id']!=after['boot_id'] or before['cpu']!=after['cpu']:
            raise RuntimeError('Host boot or checked CPU policy changed during stage.')
        # Any sampled loss of AC invalidates the stage; endpoint checks alone are insufficient.
        for line in (a.out/'host-observations.jsonl').read_text().splitlines():
            h=json.loads(line)
            if before['utc'] <= h['utc'] <= after['utc']:
                if h['boot_id']!=before['boot_id'] or h['cpu']!=before['cpu']:
                    raise RuntimeError('Sampled host boot or CPU policy changed during stage.')
                if not a.allow_battery:
                    ac=[v for v in h['power'].values() if v['type'] in ['Mains','USB','USB_C']]
                    if not any(v['online']=='1' for v in ac):raise RuntimeError('AC disconnected during stage.')
        lang='Rust' if variant=='rust' else 'CSharp'
        if not validation:
            result=json.loads((a.out/label/f'run-1-{lang}.json').read_text())
            if result['processing_ns']['count']!=450000:raise RuntimeError('Missing measured frames.')
            if lang=='CSharp':
                if result['gc']['event_listener_enabled']:raise RuntimeError('GC listener must be off.')
                if (not result['runtime_evidence']['start']['dynamic_code_supported']) != variant.startswith('aot'):
                    raise RuntimeError('Wrong deployment runtime.')
                expected='0' if variant.endswith('zero') else None
                if result['runtime']['threadpool_spin_limit']!=expected:raise RuntimeError('Wrong spin override.')
        compress_samples(a.out/label)
        save(a.out/label/'host-boundaries.json',dict(before=before,after=after))
        save(a.out/label/'SHA256SUMS.json',{str(f.relative_to(a.out/label)):sha(f)
            for f in (a.out/label).rglob('*') if f.is_file() and f.name!='SHA256SUMS.json'})
        status['completed'].append(label);save(a.out/'status.json',status)
        print('Completed '+label,flush=True)
    try:
        signatures=[]
        for variant in ['jit-default','aot-default','rust']:
            label='validation-'+variant;run(label,variant,True)
            lang='Rust' if variant=='rust' else 'CSharp'
            for prefix in ['correctness','repeat-correctness']:
                d=json.loads((a.out/label/(prefix+'-'+lang+'.json')).read_text())
                signatures.append({'trace':d['trace_hash'],'state':d['state'],'work':d['total_work']})
                if lang=='CSharp':
                    native=not d['runtime_evidence']['start']['dynamic_code_supported']
                    if native != variant.startswith('aot'):raise RuntimeError('Unexpected deployment runtime.')
        if any(s!=signatures[0] for s in signatures):raise RuntimeError('Deterministic trace/state/work mismatch.')
        if signatures[0]['trace']!='1a6a1e51f739fb3e2e020a20568c5c58e51300d6cc72db292443d406b524ca2a':
            raise RuntimeError('Trace differs from the original recording validation.')
        save(a.out/'validation.json',dict(passed=True,repetitions=6,signature=signatures[0]))
        for block,order in enumerate(orders,1):
            check_manifest(a.kit,kit_manifest)
            for variant in order:run(f'block-{block}-{variant}',variant,False)
        status['state']='complete';status['final_host']=check_power()
        status.pop('current',None)
    except BaseException as e:
        status.update(state='failed',error=repr(e));raise
    finally:
        stop.set();monitor.join();save(a.out/'status.json',status)
        roots=list(a.out.glob('*'))+[a.out/label/'SHA256SUMS.json' for label in status['completed']]
        save(a.out/'SHA256SUMS.json',{str(f.relative_to(a.out)):sha(f) for f in sorted(roots)
            if f.is_file() and f != a.out/'SHA256SUMS.json'})


if __name__=='__main__':main()
