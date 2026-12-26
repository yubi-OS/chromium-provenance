#!/usr/bin/env python3
"""Check immutable locked .crate files and create deterministic directory-source payloads."""
import hashlib, io, json, posixpath, re, stat, sys, tarfile, tempfile, zipfile, shutil
from pathlib import Path, PurePosixPath

LOCK='4000d7af1adbb8a43261474f93ad410aa42719a1cc9c2149a5c04e55aa6ca3f2'
RECEIPT='42955cc3299f5db6ca5dd804bca4bfa0ef3a7ea0fe28017f8775e30d275481aa'
CAP=1536*1024**2
FILE_CAP=128*1024**2

def read_checked(p,digest):
    b=p.read_bytes()
    if hashlib.sha256(b).hexdigest()!=digest:raise ValueError('Input manifest SHA differs')
    return json.loads(b)

def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def safe_path(path):
    if not path or len(path)>2048 or path.startswith('/') or '\\' in path or '\x00' in path or any(v in ('','.', '..') for v in path.split('/')):
        raise ValueError('Unsafe archive path')
    return path

def add(tar,name,mode,body=None):
    ti=tarfile.TarInfo(name);ti.mode=mode;ti.uid=ti.gid=ti.mtime=0;ti.uname=ti.gname=''
    if body is None:
        ti.type=tarfile.DIRTYPE;tar.addfile(ti)
    else:
        ti.size=len(body);tar.addfile(ti,io.BytesIO(body))

def main(lock, artifact_manifest, batch, input_dir, out, current_run=None, current_head=None):
    manifest=read_checked(lock,LOCK); art=read_checked(artifact_manifest,RECEIPT)
    expected=art['batches'][batch]
    if expected['batch']!=batch or expected['manifest']!=LOCK or art['run_id']!=51409706837:raise ValueError('Unexpected artifact receipt')
    rows=manifest['registry'][batch*64:(batch+1)*64]
    names={f"{p['name']}-{p['version']}.crate" for p in rows}
    if len(rows)!=expected['count'] or {p.name for p in input_dir.iterdir()}!=names|{'receipt.json'}:raise ValueError('Batch file names differ')
    receipt=json.loads((input_dir/'receipt.json').read_text())
    if receipt['batch']!=batch or receipt['manifest_sha256']!=LOCK or receipt['files']!=len(rows) or receipt['bytes']!=expected['bytes']:raise ValueError('Mirror receipt differs')
    received={(p['name'],p['version']):p for p in receipt['crates']}
    if len(received)!=len(rows):raise ValueError('Mirror crate count differs')
    out.mkdir(mode=0o700); archive=out/'vendor.tar.xz'
    packages=[];total=files=0
    with tarfile.open(archive,'w:xz',format=tarfile.GNU_FORMAT,preset=2) as result:
        for p in rows:
            name,version,sha=(p[x] for x in ('name','version','checksum'))
            if not re.fullmatch(r'[A-Za-z0-9_-]+',name) or not re.fullmatch(r'[A-Za-z0-9.+-]+',version):raise ValueError('Unexpected crate identity')
            base=f'{name}-{version}'; f=input_dir/(base+'.crate')
            info=received[(name,version)]
            if info['sha256']!=sha or f.is_symlink() or f.stat().st_size!=info['bytes'] or digest(f)!=sha:raise ValueError('Locked crate bytes differ')
            files_by_path={};seen=set();dirs=set();planned=[];crate_bytes=0
            with tarfile.open(f,'r:gz') as source:
                for member in source.getmembers():
                    path=safe_path(member.name.rstrip('/'))
                    if path==base and member.isdir():continue
                    if not path.startswith(base+'/'):raise ValueError('Wrong crate root')
                    rel=path[len(base)+1:]
                    if rel=='.cargo-checksum.json' or rel in seen:raise ValueError('Reserved or duplicate crate member')
                    seen.add(rel)
                    if member.isdir():dirs.add(rel);continue
                    if not member.isfile() or member.size<0 or member.size>FILE_CAP:raise ValueError('Unsupported or oversized crate member')
                    crate_bytes+=member.size
                    if total+crate_bytes>CAP or len(seen)>150000:raise ValueError('Normalized payload exceeds bound')
                    planned.append((rel,member))
                for rel in seen:
                    for parent in PurePosixPath(rel).parents:
                        parent=str(parent)
                        if parent=='.':continue
                        if parent in seen and parent not in dirs:raise ValueError('Crate path traverses non-directory')
                        dirs.add(parent)
                add(result,base,0o755)
                for rel in sorted(dirs):add(result,base+'/'+rel,0o755)
                for rel,member in sorted(planned):
                    with source.extractfile(member) as stream:body=stream.read(FILE_CAP+1)
                    if len(body)!=member.size:raise ValueError('Short crate extraction')
                    files_by_path[rel]=hashlib.sha256(body).hexdigest()
                    add(result,base+'/'+rel,0o755 if member.mode&0o111 else 0o644,body)
            checksum=(json.dumps({'files':files_by_path,'package':sha},sort_keys=True,separators=(',',':'))+'\n').encode()
            add(result,base+'/.cargo-checksum.json',0o644,checksum)
            crate_bytes+=len(checksum)
            count=len(files_by_path)+1
            if 'Cargo.toml' not in files_by_path or total+crate_bytes>CAP:raise ValueError('Incomplete or oversized package')
            total+=crate_bytes;files+=count
            packages.append({'crate':base,'package_sha256':sha,'files':count,'dirs':len(dirs)+1,'bytes':crate_bytes,'checksum_sha256':hashlib.sha256(checksum).hexdigest()})
    result={'batch':batch,'source_run':art['run_id'],'source_artifact_id':expected['artifact_id'],'source_artifact_sha256':expected['artifact_sha256'],'manifest_sha256':LOCK,'packages':packages,'files':files,'expanded_bytes':total,'sha256':digest(archive),'compressed_bytes':archive.stat().st_size}
    if current_run is not None:
        # A hosted mirror and normalizer now share a single trusted job.
        # The pinned manifest's content count/bytes and every locked crate SHA
        # above still apply; only transport provenance is current-run.
        if not isinstance(current_run,int) or current_run<=0 or not re.fullmatch('[0-9a-f]{40}',current_head or ''):
            raise ValueError('Bad current workflow provenance')
        locked=read_checked(Path(__file__).resolve().with_name('native-vendor-artifacts.json'),'b8c2e53af37da2e0320fa709b00381dee62f9f91df201f9f8026c64b366f255f')['registry'][batch]
        if (locked['batch'],locked['packages'],locked['files'],locked['bytes'],locked['compressed'],locked['tar_sha256'])!=(batch,len(packages),files,total,archive.stat().st_size,result['sha256']):
            raise ValueError('Regenerated normalized payload differs from reviewed content lock')
        result.update(source_run=current_run,source_head=current_head,source_artifact_id=None,source_artifact_sha256=None,transport='same-job-locked-mirror')
    (out/'receipt.json').write_text(json.dumps(result,sort_keys=True,separators=(',',':'))+'\n')
    print(f'stage=native-registry-vendor-verified batch={batch} packages={len(packages)} files={files} bytes={total} compressed={archive.stat().st_size} sha256={result["sha256"]}',flush=True)
def normalize_download(lock, artifact_manifest, batch, raw, out):
    manifest=read_checked(lock,LOCK);art=read_checked(artifact_manifest,RECEIPT)
    expected=art['batches'][batch];rows=manifest['registry'][batch*64:(batch+1)*64]
    names={f"{p['name']}-{p['version']}.crate" for p in rows}|{'receipt.json'}
    found=list(raw.iterdir())
    if len(found)!=1 or not found[0].is_file() or found[0].is_symlink():raise ValueError('Expected one exact raw artifact ZIP')
    f=found[0]
    if f.stat().st_size!=expected['artifact_bytes'] or digest(f)!=expected['artifact_sha256']:raise ValueError('Raw artifact ZIP identity differs')
    with tempfile.TemporaryDirectory(dir=raw.parent) as work:
        d=Path(work)
        with zipfile.ZipFile(f) as z:
            infos=z.infolist()
            if len(infos)!=len(names) or {m.filename for m in infos}!=names:raise ValueError('Artifact ZIP inventory differs')
            total=0
            for m in infos:
                safe_path(m.filename)
                if '/' in m.filename or m.is_dir() or stat.S_ISLNK(m.external_attr>>16) or m.file_size>128*1024**2:raise ValueError('Unsupported artifact member')
                total+=m.file_size
                if total>expected['bytes']+1024**2:raise ValueError('Artifact expanded size cap exceeded')
                with z.open(m) as src,(d/m.filename).open('xb') as dest:shutil.copyfileobj(src,dest,262144)
                if (d/m.filename).stat().st_size!=m.file_size:raise ValueError('Short artifact file')
        main(lock, artifact_manifest, batch, d, out)

if __name__=='__main__':
    if len(sys.argv)==9 and sys.argv[1]=='direct':
        main(Path(sys.argv[2]),Path(sys.argv[3]),int(sys.argv[4]),Path(sys.argv[5]),Path(sys.argv[6]),int(sys.argv[7]),sys.argv[8])
    elif len(sys.argv)==6:
        normalize_download(Path(sys.argv[1]),Path(sys.argv[2]),int(sys.argv[3]),Path(sys.argv[4]),Path(sys.argv[5]))
    else:
        raise ValueError('Invalid normalizer invocation')
