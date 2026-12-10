#!/usr/bin/env python3
"""Build and freeze an AOT campaign kit without starting a benchmark."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import uuid

ROOT=Path(__file__).resolve().parents[1]
DOTNET=Path(os.environ.get('DOTNET_HOST_PATH',str(Path.home()/'.dotnet/dotnet')))
RUST=Path(os.environ.get('RUST_ROOT',str(Path.home()/'CLionProjects/assumption-zero')))

def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def main():
    out=ROOT/'benchmark-results'/('aot-kit-'+dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid.uuid4().hex[:4])
    out.mkdir(parents=True);(out/'logs').mkdir()
    env={k:v for k,v in os.environ.items() if not k.upper().startswith(('DOTNET_','COMPLUS_','SIM_','AZ_','CARGO_','RUSTFLAGS'))}
    env.update(DOTNET_ROOT=str(DOTNET.parent),DOTNET_HOST_PATH=str(DOTNET),DOTNET_CLI_TELEMETRY_OPTOUT='1')
    def run(name,args,cwd=ROOT):
        with (out/'logs'/name).open('w') as f:
            f.write(json.dumps({'argv':list(map(str,args))})+'\n');f.flush()
            subprocess.run(list(map(str,args)),cwd=cwd,env=env,stdout=f,stderr=subprocess.STDOUT,check=True)
    info=subprocess.check_output([DOTNET,'--info'],text=True,env=env)
    if '10.0.401' not in info or '10.0.12' not in info:
        raise RuntimeError('This protocol pins .NET SDK 10.0.401 / runtime 10.0.12; review a version change before preparing.')
    run('solution-build.log',[DOTNET,'build','AssumptionZero.sln','-c','Release'])
    project=ROOT/'AssumptionZero.NativeBench/AssumptionZero.NativeBench.csproj'
    run('aot-build.log',[DOTNET,'publish',project,'-c','Release','-r','linux-x64','-p:PublishAot=true','-o',out/'aot'])
    run('jit-build.log',[DOTNET,'publish',project,'-c','Release','-r','linux-x64','--self-contained','true','-p:PublishAot=false','-o',out/'jit'])
    run('rust-build.log',['cargo','build','--release','--locked','--offline'],RUST)
    shutil.copytree(ROOT/'AssumptionZero.Simulator/bin/Release/net10.0',out/'simulator')
    (out/'rust/src').mkdir(parents=True)
    shutil.copy2(RUST/'target/release/assumption-zero',out/'rust/assumption-zero')
    shutil.copy2(RUST/'src/symbols.json',out/'rust/src/symbols.json')
    # Freeze the framework-dependent coordinator's host and runtime as well.
    (out/'runtime').mkdir();shutil.copy2(DOTNET,out/'runtime/dotnet')
    for rel in ['host/fxr/10.0.12','shared/Microsoft.NETCore.App/10.0.12','shared/Microsoft.AspNetCore.App/10.0.12']:
        shutil.copytree(DOTNET.parent/rel,out/'runtime'/rel)
    recording=ROOT/'output/performance-fix-2026-11-22/original-recording.azr'
    if sha(recording)!='ff2e9b133633028334f844ea75e7f7846cb003656cad2079085706ef1b9245bf':raise RuntimeError('Recording hash differs.')
    shutil.copy2(recording,out/'original-recording.azr')
    (out/'scripts').mkdir()
    for name in ['aot-campaign.py','analyze-aot.py']:
        shutil.copy2(ROOT/'scripts'/name,out/'scripts'/name)
    # Source snapshots include intentional uncommitted changes, without private or ignored files.
    heads={}
    for language,repo in [('csharp',ROOT),('rust',RUST)]:
        heads[language]=subprocess.check_output(['git','rev-parse','HEAD'],cwd=repo,text=True).strip()
        names=subprocess.check_output(['git','ls-files','-z','--cached','--others','--exclude-standard'],cwd=repo).decode().split('\0')
        with tarfile.open(out/(language+'-source.tar.gz'),'w:gz') as archive:
            for name in sorted(set(names)):
                path=repo/name
                if not name or not path.is_file() or name.startswith(('.idea/','tmp/','output/','benchmark-results/','docs/research/','scripts/__pycache__/')):continue
                if path.suffix in ['.cs','.csproj','.sln','.json','.rs','.toml','.lock','.py','.sh','.md','.txt'] or path.name in ['LICENSE','.gitignore']:
                    archive.add(path,arcname=name,recursive=False)
        (out/(language+'-changes.patch')).write_bytes(subprocess.check_output(['git','diff','--binary','HEAD'],cwd=repo))
    meta=dict(created_utc=dt.datetime.now(dt.timezone.utc).isoformat(),source_heads=heads,dotnet_info=info,
        rustc=subprocess.check_output(['rustc','--version','--verbose'],cwd=RUST,text=True),
        rust_git_status=subprocess.check_output(['git','status','--porcelain'],cwd=RUST,text=True),
        source_contract='Snapshots plus patch include uncommitted AOT work; HEAD alone is not the measured revision.',
        prepared_only=True,full_workload_validated=False,
        gc_listener='Disabled in both C# variants by campaign; collection/pause counters retained.',
        compiler_notice='Pinned ILCompiler 10.0.12 emits NU1903; retained for version matching, local loopback research only. See build log.')
    (out/'build.json').write_text(json.dumps(meta,indent=2)+'\n')
    (out/'SHA256SUMS.json').write_text(json.dumps({str(p.relative_to(out)):sha(p) for p in sorted(out.rglob('*')) if p.is_file()},indent=2)+'\n')
    (ROOT/'benchmark-results/aot-latest-kit.txt').write_text(str(out)+'\n')
    print('Prepared only; no benchmark started.\n'+str(out))

if __name__=='__main__':main()
