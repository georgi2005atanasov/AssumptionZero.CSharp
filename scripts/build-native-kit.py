#!/usr/bin/env python3
"""Package shallow, exact Git checkouts and the replay; no benchmark runs or remote access."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
RECORDING_HASH = 'ff2e9b133633028334f844ea75e7f7846cb003656cad2079085706ef1b9245bf'

def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):h.update(block)
    return h.hexdigest()

def git(repo,*args):
    return subprocess.check_output(['git','-C',str(repo),*args],text=True).strip()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rust-root',type=Path,required=True)
    parser.add_argument('--recording-file',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args();out=args.out.resolve()
    if out.exists():raise RuntimeError('Choose a new output directory; existing packages are never overwritten.')
    if sha(args.recording_file)!=RECORDING_HASH:raise RuntimeError('Unexpected recording hash.')
    for repo in [ROOT,args.rust_root]:
        if git(repo,'status','--porcelain','--untracked-files=no'):raise RuntimeError(f'Commit intended tracked changes before packaging: {repo}')
    out.mkdir(parents=True)
    revisions={}
    for name,repo,url in [('csharp',ROOT,'https://github.com/georgi2005atanasov/AssumptionZero.CSharp.git'),('rust',args.rust_root.resolve(),'https://github.com/georgi2005atanasov/assumption_zero.git')]:
        revision=git(repo,'rev-parse','HEAD');branch=git(repo,'branch','--show-current')
        if not branch:raise RuntimeError('A named source branch is required.')
        dest=out/name
        subprocess.run(['git','-c','core.autocrlf=false','clone','--no-local','--depth','1','--branch',branch,repo.as_uri(),str(dest)],check=True)
        if git(dest,'rev-parse','HEAD')!=revision:raise RuntimeError('Source changed during packaging.')
        for key,value in [('core.autocrlf','false'),('core.filemode','false'),('core.longpaths','true'),('remote.origin.url',url)]:git(dest,'config',key,value)
        shutil.rmtree(dest/'.git/hooks',ignore_errors=True)
        revisions[name]=revision
    shutil.copy2(out/'csharp/scripts/native-campaign.py',out/'start.py')
    shutil.copy2(out/'csharp/docs/native-campaign-setup.txt',out/'START-HERE.txt')
    shutil.copy2(out/'csharp/docs/reviewer-measurement-plan.txt',out/'REVIEW-PLAN.txt')
    shutil.copy2(args.recording_file,out/'original-recording.azr')
    (out/'global.json').write_text(json.dumps({'sdk':{'version':'10.0.401','rollForward':'disable','allowPrerelease':False}},indent=2)+'\n')
    (out/'start-windows.cmd').write_bytes(b'@echo off\r\npy -3 "%~dp0start.py" %*\r\nexit /b %errorlevel%\r\n')
    (out/'start-mac.sh').write_text('#!/usr/bin/env bash\nset -euo pipefail\nexec python3 "$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/start.py" "$@"\n')
    (out/'machine-notes.txt').write_text('Machine model:\nCPU / chip:\nRAM:\nOS version:\nPower mode:\nConnected to power: yes / no\nOther active workloads:\nNotes or interruptions:\n')
    files={}
    for name in revisions:
        for rel in git(out/name,'ls-files').splitlines():files[name+'/'+rel]=sha(out/name/rel)
    for name in ['start.py','START-HERE.txt','REVIEW-PLAN.txt','global.json','start-windows.cmd','start-mac.sh','original-recording.azr']:files[name]=sha(out/name)
    (out/'kit-manifest.json').write_text(json.dumps({'format':1,'revisions':revisions,'recording_file_sha256':RECORDING_HASH,'files':files},indent=2)+'\n')
    print('Staged exact-source kit:',out)
    print('Validate this staging folder, add kit-validation.json, then use pack-native-kit.py to produce the ZIP.')

if __name__=='__main__':main()
