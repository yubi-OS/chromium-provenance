#!/usr/bin/env python3
"""Stage one immutable vendor payload in bounded, resumable, no-replace groups."""
import ctypes, hashlib, json, lzma, os, re, stat, sys, tarfile, tempfile, time, zipfile
from pathlib import Path, PurePosixPath

LOCK_SHA='4000d7af1adbb8a43261474f93ad410aa42719a1cc9c2149a5c04e55aa6ca3f2'
MAP_SHA='b8c2e53af37da2e0320fa709b00381dee62f9f91df201f9f8026c64b366f255f'
BOOT=Path('/proc/sys/kernel/random/boot_id')
ERRORS=Path('/sys/fs/ext4/mmcblk0p1/errors_count')
MAX_BYTES=160*1024**2
MAX_FILES=4000
RATE=3*1024**2
FILES_RATE=350
FILE_CAP=128*1024**2

def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def canonical(obj):
    return json.dumps(obj,sort_keys=True,separators=(',',':')).encode()

def read_exact(path,sha):
    data=path.read_bytes()
    if hashlib.sha256(data).hexdigest()!=sha:raise ValueError('Input manifest digest mismatch')
    return json.loads(data)

def health(boot):
    if BOOT.read_text().strip()!=boot or ERRORS.read_text().strip()!='0':
        raise ValueError('Host reboot or ext4 error')

def safe(path):
    if not path or len(path)>2048 or path.startswith('/') or '\\' in path or '\x00' in path or any(x in ('','.', '..','.git') for x in path.split('/')):
        raise ValueError('Unsupported vendor path')
    return path

def realdir(path,dev):
    st=path.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_dev!=dev or st.st_uid!=os.getuid() or path.resolve()!=path:
        raise ValueError('Unexpected directory preserved: '+str(path))
    return st

def regular(path,dev):
    st=path.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_dev!=dev or st.st_uid!=os.getuid() or st.st_nlink!=1 or path.resolve()!=path:
        raise ValueError('Unexpected file preserved: '+str(path))
    return st

def record(path,value,dev):
    data=canonical(value)
    if os.path.lexists(path):
        st=regular(path,dev)
        if st.st_size!=len(data) or path.read_bytes()!=data:raise ValueError('Receipt differs: '+str(path))
    else:
        with path.open('xb') as f:f.write(data);f.flush();os.fsync(f.fileno())

def mkdir(path,dev):
    if not os.path.lexists(path):path.mkdir(mode=0o700)
    return realdir(path,dev)

def owner_dirs(inter,profile,expected,boot):
    dev=inter.stat().st_dev;realdir(inter,dev)
    base=inter/'native-vendor';control=inter/'.native-vendor-control'
    if not os.path.lexists(control):
        if os.path.lexists(base):raise ValueError('Existing unrelated vendor root preserved')
        control.mkdir(mode=0o700)
        base.mkdir(mode=0o700)
        v=realdir(base,dev);c=realdir(control,dev)
        record(control/'owner.json',{'map_sha256':MAP_SHA,'lock_sha256':LOCK_SHA,'device':dev,'vendor_inode':v.st_ino,'control_inode':c.st_ino},dev)
    v=realdir(base,dev);c=realdir(control,dev)
    wanted={'map_sha256':MAP_SHA,'lock_sha256':LOCK_SHA,'device':dev,'vendor_inode':v.st_ino,'control_inode':c.st_ino}
    if not os.path.lexists(control/'owner.json'):raise ValueError('Unowned native vendor directory preserved')
    record(control/'owner.json',wanted,dev)
    marker=control/('batch-'+profile);stage=marker/'payload'
    if not os.path.lexists(marker):
        marker.mkdir(mode=0o700);stage.mkdir(mode=0o700)
        p=realdir(stage,dev)
        record(marker/'plan.json',{'map':MAP_SHA,'tar':expected['tar_sha256'],'inode':p.st_ino,'device':dev,'profile':profile},dev)
    realdir(marker,dev);p=realdir(stage,dev)
    if not os.path.lexists(marker/'plan.json'):raise ValueError('Unowned partial batch preserved')
    record(marker/'plan.json',{'map':MAP_SHA,'tar':expected['tar_sha256'],'inode':p.st_ino,'device':dev,'profile':profile},dev)
    health(boot)
    return base,marker,stage,dev

def load_artifact(raw,expected,profile,work):
    entries=list(raw.iterdir())
    if len(entries)!=1 or entries[0].is_symlink() or not entries[0].is_file():raise ValueError('Expected one raw artifact ZIP')
    zpath=entries[0]
    if zpath.stat().st_size!=expected['artifact_bytes'] or digest(zpath)!=expected['artifact_sha256']:raise ValueError('Artifact ZIP differs')
    name='git-vendor.tar.xz' if profile=='git' else 'vendor.tar.xz'
    xz=work/name
    with zipfile.ZipFile(zpath) as z:
        if len(z.infolist())!=2 or set(z.namelist())!={'receipt.json',name}:raise ValueError('Artifact names differ')
        for member in z.infolist():
            if member.is_dir() or stat.S_ISLNK(member.external_attr>>16) or member.file_size>(expected['compressed'] if member.filename==name else 1024**2):
                raise ValueError('Artifact member exceeds expected cap')
        receipt=json.loads(z.read('receipt.json'))
        with z.open(name) as inp,xz.open('xb') as out:
            for block in iter(lambda:inp.read(262144),b''):out.write(block)
    if xz.stat().st_size!=expected['compressed'] or digest(xz)!=expected['tar_sha256']:raise ValueError('Normalized tar identity differs')
    if receipt.get('sha256')!=expected['tar_sha256'] or receipt.get('files')!=expected['files'] or receipt.get('expanded_bytes')!=expected['bytes'] or receipt.get('compressed_bytes')!=expected['compressed']:
        raise ValueError('Hosted receipt differs')
    plain=work/'vendor.tar';total=0
    # Only writes to tmpfs; tar record padding and directories have a bounded overhead.
    cap=expected['bytes']+128*1024**2
    with lzma.open(xz,'rb') as inp,plain.open('xb') as out:
        for block in iter(lambda:inp.read(262144),b''):
            total+=len(block)
            if total>cap:raise ValueError('Expanded tar exceeds measured size bound')
            out.write(block)
    return receipt,plain

def inventory(tar,receipt,expected,lock,profile):
    if profile=='git':
        names={'rust_team_data-1.0.0':None}
        if receipt.get('source')!=expected['source']:raise ValueError('Git source differs')
        totals={}
    else:
        batch=int(profile)
        if receipt.get('batch')!=batch or receipt.get('manifest_sha256')!=LOCK_SHA:raise ValueError('Registry source differs')
        names={f"{p['name']}-{p['version']}":p['checksum'] for p in lock['registry'][batch*64:(batch+1)*64]}
        totals={p['crate']:p for p in receipt['packages']}
        if set(totals)!=set(names) or any(totals[n]['package_sha256']!=v for n,v in names.items()) or len(totals)!=expected['packages']:raise ValueError('Package set differs')
    packages={n:{'dirs':set(),'files':{},'checksum':None} for n in names}
    seen=set();size=0;files=0
    for m in tar.getmembers():
        n=safe(m.name.rstrip('/'))
        if n in seen:raise ValueError('Duplicate tar member')
        seen.add(n);crate,_,rel=n.partition('/')
        if crate not in packages:raise ValueError('Unexpected package')
        p=packages[crate]
        if m.isdir():
            if rel:p['dirs'].add(rel)
        elif m.isfile() and rel and 0<=m.size<=FILE_CAP:
            p['files'][rel]=m;size+=m.size;files+=1
        else:raise ValueError('Unsafe tar member')
    if files!=expected['files'] or size!=expected['bytes']:raise ValueError('Tar count/length differs')
    ordered=[]
    for crate,p in sorted(packages.items()):
        cs=p['files'].get('.cargo-checksum.json')
        if not cs or cs.size>16*1024**2:raise ValueError('Missing or oversized Cargo checksum')
        raw=tar.extractfile(cs).read(); cs_sha=hashlib.sha256(raw).hexdigest();checks=json.loads(raw)
        if checks.get('package','missing')!=names[crate] or set(checks['files'])!=set(p['files'])-{'.cargo-checksum.json'}:raise ValueError('Package checksum file inventory differs')
        if profile!='git':
            t=totals[crate]
            if t['files']!=len(p['files']) or t['bytes']!=sum(m.size for m in p['files'].values()) or t['checksum_sha256']!=cs_sha or t['dirs']!=len(p['dirs'])+1:raise ValueError('Package counts differ')
        p['checksum']=cs_sha
        for rel,m in p['files'].items():
            for parent in PurePosixPath(rel).parents:
                parent=str(parent)
                if parent=='.':continue
                if parent in p['files']:raise ValueError('Archive path traverses file')
                p['dirs'].add(parent)
            h=cs_sha if rel=='.cargo-checksum.json' else checks['files'][rel]
            if not isinstance(h,str) or not re.fullmatch('[0-9a-f]{64}',h):raise ValueError('Invalid file SHA')
            ordered.append((crate,rel,m.size,0o755 if m.mode&0o111 else 0o644,h,m))
    ordered.sort(key=lambda r:(r[0],r[1]))
    groups=[];g=[];size=0
    for row in ordered:
        if g and (len(g)>=MAX_FILES or size+row[2]>MAX_BYTES):groups.append(g);g=[];size=0
        g.append(row);size+=row[2]
    if g:groups.append(g)
    return packages,groups

def crate_location(base,stage,crate,dev):
    src=stage/crate; dst=base/crate
    if os.path.lexists(dst):
        realdir(dst,dev)
        if os.path.lexists(src):raise ValueError('Both staged and final package exist; preserving')
        return dst,True
    return src,False

def make_parents(path,root,dev):
    rel=path.relative_to(root)
    current=root
    for part in rel.parts:
        current=current/part
        if not os.path.lexists(current):current.mkdir(mode=0o755)
        realdir(current,dev)

def verify_file(path,row,dev):
    st=regular(path,dev)
    if st.st_size!=row[2] or stat.S_IMODE(st.st_mode)!=row[3] or digest(path)!=row[4]:raise ValueError('Verified file changed: '+str(path))

def write_file(tar,row,base,stage,dev,start,stats,boot):
    crate,rel,size,mode,sha,member=row;root,final=crate_location(base,stage,crate,dev)
    if final:
        verify_file(root/rel,row,dev);return
    if not os.path.lexists(root):root.mkdir(mode=0o755)
    realdir(root,dev);path=root/rel;make_parents(path.parent,root,dev)
    existing=0
    if os.path.lexists(path):
        st=regular(path,dev)
        if st.st_size>size or stat.S_IMODE(st.st_mode) not in (mode,0o600,0o640,0o644,0o660,0o664):
            raise ValueError('Existing unexpected file preserved: '+str(path))
        existing=st.st_size
    count=0;h=hashlib.sha256()
    with tar.extractfile(member) as src:
        if os.path.lexists(path):
            with path.open('rb') as inp:
                while count<existing:
                    block=src.read(min(262144,existing-count))
                    if not block or inp.read(len(block))!=block:raise ValueError('Unexpected prefix preserved: '+str(path))
                    count+=len(block);h.update(block)
        if not os.path.lexists(path) or count<size:
            with path.open('ab' if os.path.lexists(path) else 'xb') as out:
                for block in iter(lambda:src.read(262144),b''):
                    count+=len(block);stats[0]+=len(block)
                    if count>size:raise ValueError('Archive member exceeded length')
                    h.update(block);out.write(block)
                    time.sleep(max(0,stats[0]/RATE-(time.monotonic()-start)))
                out.flush()
        if src.read(1):raise ValueError('Trailing member bytes')
    if count!=size or h.hexdigest()!=sha:raise ValueError('Vendor member checksum differs')
    if stat.S_IMODE(path.stat().st_mode)!=mode:os.chmod(path,mode)
    verify_file(path,row,dev)
    stats[1]+=1
    time.sleep(max(0,stats[1]/FILES_RATE-(time.monotonic()-start)))
    if stats[1]%128==0:health(boot)

def finish_package(base,stage,crate,pkg,dev):
    root,final=crate_location(base,stage,crate,dev);realdir(root,dev)
    for d in sorted(pkg['dirs']):
        if not final:make_parents(root/d,root,dev)
        else:realdir(root/d,dev)
    actual_files=set();actual_dirs=set()
    for directory,children,files in os.walk(root,followlinks=False):
        d=Path(directory)
        for name in children:
            q=d/name;realdir(q,dev);actual_dirs.add(q.relative_to(root).as_posix())
        for name in files:
            q=d/name;st=regular(q,dev);rel=q.relative_to(root).as_posix();actual_files.add(rel)
            if rel not in pkg['files'] or st.st_size!=pkg['files'][rel].size or stat.S_IMODE(st.st_mode)!=(0o755 if pkg['files'][rel].mode&0o111 else 0o644):
                raise ValueError('Unexpected final inventory, preserving '+str(q))
    if actual_files!=set(pkg['files']) or actual_dirs!=pkg['dirs'] or digest(root/'.cargo-checksum.json')!=pkg['checksum']:
        raise ValueError('Final package inventory differs')
    if not final:
        if ctypes.CDLL(None,use_errno=True).renameat2(-100,os.fsencode(root),-100,os.fsencode(base/crate),1)!=0:
            err=ctypes.get_errno();raise OSError(err,os.strerror(err))
    realdir(base/crate,dev)

def main(lockpath,mappath,raw,root,profile,boot,transport=None):
    lock=read_exact(lockpath,LOCK_SHA);assets=read_exact(mappath,MAP_SHA)
    if profile!='git' and (not re.fullmatch(r'\d{1,2}',profile) or not 0<=int(profile)<26 or str(int(profile))!=profile):raise ValueError('Invalid profile')
    expected=assets['git'] if profile=='git' else assets['registry'][int(profile)]
    if profile!='git' and expected['batch']!=int(profile):raise ValueError('Wrong profile')
    if transport is not None:
        # The checked-in map pins normalized content; same-run ZIP wrappers
        # have new IDs and digests, validated by the trusted Actions metadata.
        if transport.is_symlink() or not transport.is_file() or transport.stat().st_size>4096:raise ValueError('Invalid transport receipt file')
        t=json.loads(transport.read_text())
        name='chromium-159-native-git-vendor' if profile=='git' else f'chromium-159-native-registry-vendor-{profile}'
        if (t.get('name')!=name or t.get('run_id')!=int(os.environ['GITHUB_RUN_ID'])
                or t.get('head_sha')!=os.environ['GITHUB_SHA']
                or os.environ.get('GITHUB_REPOSITORY')!='yubi-OS/chromium-provenance'
                or type(t.get('artifact_bytes')) is not int or not 0<t['artifact_bytes']<=expected['compressed']+2*1024**2
                or not re.fullmatch(r'[a-f0-9]{64}',t.get('artifact_sha256',''))
                or type(t.get('artifact_id')) is not int or t['artifact_id']<=0):
            raise ValueError('Unexpected current-run artifact transport')
        t_run,t_head=t['run_id'],t['head_sha']
        expected=dict(expected,artifact_bytes=t['artifact_bytes'],artifact_sha256=t['artifact_sha256'])
    inter=root/'src/third_party/rust-toolchain-intermediate'
    health(boot)
    with tempfile.TemporaryDirectory(dir='/dev/shm') as t:
        receipt,plain=load_artifact(raw,expected,profile,Path(t))
        if transport is not None and profile!='git':
            if (receipt.get('source_run')!=t_run or receipt.get('source_head')!=t_head
                    or receipt.get('transport')!='same-job-locked-mirror'):
                raise ValueError('Regenerated registry receipt is not from this run')
        with tarfile.open(plain,'r:') as tar:
            packages,groups=inventory(tar,receipt,expected,lock,profile)
            base,marker,stage,dev=owner_dirs(inter,profile,expected,boot)
            for i,g in enumerate(groups):
                sig=hashlib.sha256(canonical([r[:5] for r in g])).hexdigest()
                value={'profile':profile,'tar':expected['tar_sha256'],'index':i,'group_sha256':sig,'boot':boot,'files':len(g),'bytes':sum(r[2] for r in g)}
                path=marker/f'group-{i:03d}-{boot}.json'
                if os.path.lexists(path):
                    record(path,value,dev);continue
                start=time.monotonic();stats=[0,0]
                prior=list(marker.glob(f'group-{i:03d}-*.json'))
                if prior:
                    # Re-verify every member on a new boot; preserve previous proof.
                    for row in g:
                        pkg,final=crate_location(base,stage,row[0],dev)
                        verify_file(pkg/row[1],row,dev)
                else:
                    for row in g:write_file(tar,row,base,stage,dev,start,stats,boot)
                health(boot);record(path,value,dev)
                print(f'stage=native-vendor-group-verified profile={profile} group={i} groups={len(groups)} files={len(g)} written_bytes={stats[0]} remaining={len(groups)-i-1}',flush=True)
                return
            for crate,pkg in sorted(packages.items()):
                health(boot);finish_package(base,stage,crate,pkg,dev)
            health(boot)
            complete={'profile':profile,'tar':expected['tar_sha256'],'packages':len(packages),'files':expected['files'],'bytes':expected['bytes'],'boot':boot,'groups':len(groups)}
            record(marker/f'complete-{boot}.json',complete,dev)
            print('stage=native-vendor-batch-complete '+json.dumps(complete,sort_keys=True),flush=True)

if __name__=='__main__':
    if len(sys.argv) not in (7,8):raise ValueError('Unexpected arguments')
    main(Path(sys.argv[1]),Path(sys.argv[2]),Path(sys.argv[3]),Path(sys.argv[4]),sys.argv[5],sys.argv[6],Path(sys.argv[7]) if len(sys.argv)==8 else None)
