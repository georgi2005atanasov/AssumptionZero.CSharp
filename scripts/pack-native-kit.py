#!/usr/bin/env python3
"""Archive a staged native kit and verify every ZIP entry's checksum after writing."""
import hashlib
import json
from pathlib import Path
import sys
import zipfile

root=Path(sys.argv[1]).resolve()
archive=root.with_suffix('.zip')
files=[]
for p in root.rglob('*'):
    if not p.is_file():continue
    rel=p.relative_to(root)
    if any(x in {'bin','obj','target','__pycache__','results','tools','benchmark-results','.native-campaign.lock'} for x in rel.parts):continue
    if p.name in {'doctor.json','prepare-accepted.json','pilot-accepted.json'}:continue
    files.append(p)
manifest={p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in files if p.name!='PACKAGE-SHA256.json'}
(root/'PACKAGE-SHA256.json').write_text(json.dumps(manifest,indent=2)+'\n')
files=[p for p in files if p.name!='PACKAGE-SHA256.json']+[root/'PACKAGE-SHA256.json']
with zipfile.ZipFile(archive,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
    for p in files:z.write(p,root.name+'/'+p.relative_to(root).as_posix())
with zipfile.ZipFile(archive) as z:
    if z.testzip() is not None:raise RuntimeError('ZIP integrity failure')
    for name,digest in manifest.items():
        if hashlib.sha256(z.read(root.name+'/'+name)).hexdigest()!=digest:raise RuntimeError('ZIP hash mismatch: '+name)
print(json.dumps({'archive':str(archive),'bytes':archive.stat().st_size,'files':len(files),'sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),'integrity':'verified'},indent=2))
