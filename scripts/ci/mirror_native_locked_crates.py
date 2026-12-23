#!/usr/bin/env python3
"""Mirror locked crate archives on a hosted runner without extracting or executing them."""
import hashlib, json, re, sys, urllib.request
from pathlib import Path

EXPECTED = '4000d7af1adbb8a43261474f93ad410aa42719a1cc9c2149a5c04e55aa6ca3f2'
CAP = 512 * 1024 * 1024
FILE_CAP = 128 * 1024 * 1024

def main(manifest, batch, output):
    blob=manifest.read_bytes()
    if hashlib.sha256(blob).hexdigest()!=EXPECTED: raise ValueError('Manifest differs')
    data=json.loads(blob); rows=data['registry']
    if len(rows)!=1622 or len({(p['name'],p['version']) for p in rows})!=1622 or not 0<=batch<26:
        raise ValueError('Wrong batch or closure')
    rows=rows[batch*64:(batch+1)*64]
    output.mkdir(mode=0o700)
    total=0; records=[]
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args): raise ValueError('Unexpected crate download redirect')
    opener=urllib.request.build_opener(NoRedirect)
    for p in rows:
        name,version,sha=(p[x] for x in ('name','version','checksum'))
        if not re.fullmatch(r'[A-Za-z0-9_-]+',name) or not re.fullmatch(r'[A-Za-z0-9.+-]+',version) or not re.fullmatch(r'[0-9a-f]{64}',sha):
            raise ValueError('Invalid locked package metadata')
        filename=f'{name}-{version}.crate'
        path=output/filename
        h=hashlib.sha256();size=0
        with opener.open(f'https://static.crates.io/crates/{name}/{filename}',timeout=120) as response, path.open('xb') as f:
            if response.status!=200: raise ValueError('Unexpected HTTP status')
            while chunk:=response.read(256*1024):
                size+=len(chunk);total+=len(chunk)
                if size>FILE_CAP or total>CAP: raise ValueError('Batch size bound exceeded')
                h.update(chunk);f.write(chunk)
        if h.hexdigest()!=sha:raise ValueError(f'Locked crate checksum differs: {filename}')
        with path.open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!=sha:raise ValueError('Readback differs')
        records.append({'name':name,'version':version,'sha256':sha,'bytes':size})
    receipt={'manifest_sha256':EXPECTED,'batch':batch,'files':len(records),'bytes':total,'crates':records}
    with (output/'receipt.json').open('x') as f: json.dump(receipt,f,sort_keys=True,separators=(',',':'))
    print(f'stage=locked-native-crate-batch-verified batch={batch} files={len(records)} bytes={total} manifest={EXPECTED}')
if __name__=='__main__':
    if len(sys.argv)!=4: raise SystemExit('Usage: manifest batch output')
    main(Path(sys.argv[1]),int(sys.argv[2]),Path(sys.argv[3]))
