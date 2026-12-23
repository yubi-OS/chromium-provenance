#!/usr/bin/env python3
"""Stage one exact measured build archive, without executing archive contents."""
import ctypes, hashlib, json, os, posixpath, stat, sys, tarfile, tempfile, time, urllib.parse, urllib.request, zipfile
from pathlib import Path, PurePosixPath

PROFILES = {
    'libxml2': dict(url='https://commondatastorage.googleapis.com/chromium-browser-clang/tools/libxml2-v2.9.12.tar.gz?generation=1638978584658102',
                    sha='98bfa7a9a5e2a75638422050740448ee9f02bf4dc2075c9822d7747d5ff9e617', size=5233674, total=36747104,
                    members=4777, files=4666, dirs=109, links=2, name='libxml2-v2.9.12', format='tar'),
    'ncursesw': dict(url='https://chrome-infra-packages.appspot.com/dl/infra/3pp/static_libs/ncursesw/linux-arm64/+/vNQhv8Hp8XyV64hsJ3pqNoIIGOt509QTS96fzD2RVykC',
                     sha='bcd421bfc1e9f17c95eb886c277a6a36820818eb79d3d4134bde9fcc3d915729', size=9454060, total=52458741,
                     members=35, files=31, dirs=0, links=4, name='ncursesw', format='zip'),
}
RATE=3*1024**2
BOOT=Path('/proc/sys/kernel/random/boot_id')
ERRORS=Path('/sys/fs/ext4/mmcblk0p1/errors_count')

def health(boot):
    if BOOT.read_text().strip()!=boot or ERRORS.read_text().strip()!='0':
        raise ValueError('Host boot/filesystem health changed')

def safe_name(name):
    if not name or len(name)>1024 or name.startswith('/') or any(x in ('..','.git') for x in name.split('/')):
        raise ValueError('Unsafe archive path')
    path=PurePosixPath(name)
    if str(path) in ('','.'): raise ValueError('Empty archive path')
    return str(path)

def link_target(name,target):
    if not target or len(target)>4096 or target.startswith('/') or '\x00' in target:
        raise ValueError('Unsafe link target')
    normalized=posixpath.normpath(posixpath.join(posixpath.dirname(name), target))
    if normalized=='..' or normalized.startswith('../'): raise ValueError('Escaping archive symlink')
    return target

def realdir(path,dev):
    s=path.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_dev!=dev or s.st_uid!=os.getuid() or path.resolve()!=path:
        raise ValueError('Unsafe directory path')
    return s

def download(profile, output):
    class Redirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            u=urllib.parse.urlsplit(newurl)
            if profile['format']!='zip' or u.scheme!='https' or u.hostname not in {'storage.googleapis.com','chrome-infra-packages.appspot.com'}:
                raise ValueError('Unexpected redirect origin')
            return super().redirect_request(req,fp,code,msg,headers,newurl)
    h=hashlib.sha256(); size=0
    with urllib.request.build_opener(Redirect).open(profile['url'],timeout=30) as response:
        if response.status!=200 or int(response.headers.get('Content-Length','-1'))!=profile['size']:
            raise ValueError('Archive size/status differs from measurement')
        if profile['format']=='tar' and response.headers.get('x-goog-generation')!='1638978584658102':
            raise ValueError('Archive generation differs')
        for block in iter(lambda:response.read(262144),b''):
            size+=len(block)
            if size>profile['size']: raise ValueError('Archive exceeds measured bound')
            h.update(block);output.write(block)
    if size!=profile['size'] or h.hexdigest()!=profile['sha']: raise ValueError('Archive digest differs')
    output.seek(0)

def plan(archive,profile):
    result=[]; size=0
    for m in (archive.getmembers() if profile['format']=='tar' else archive.infolist()):
        if profile['format']=='tar':
            n=safe_name(m.name)
            if n==profile['name'] and m.isdir(): 
                result.append(('', 'dir',0,0o755,None,m));continue
            prefix=profile['name']+'/'
            if not n.startswith(prefix): raise ValueError('Unexpected tar root')
            n=n[len(prefix):]
            if m.isdir(): kind='dir'
            elif m.isfile(): kind='file'
            elif m.issym(): kind='link'
            else: raise ValueError('Unexpected tar member')
            amount=m.size if kind=='file' else 0
            mode=0o755 if m.mode & 0o111 else 0o644
            target=link_target(n,m.linkname) if kind=='link' else None
        else:
            n=safe_name(m.filename); mode=m.external_attr>>16
            if m.is_dir(): kind='dir'
            elif stat.S_ISLNK(mode): kind='link'
            elif not stat.S_IFMT(mode) or stat.S_ISREG(mode): kind='file'
            else: raise ValueError('Unexpected ZIP member')
            amount=m.file_size
            if kind=='link':
                if amount>4096: raise ValueError('Oversized link')
                target=link_target(n,archive.read(m).decode('utf-8'))
            else: target=None
            mode=0o755 if mode & 0o111 else 0o644
        if amount<0 or amount>64*1024**2: raise ValueError('Member size invalid')
        size+=amount
        result.append((n,kind,amount,mode,target,m))
    count={k:sum(x[1]==k for x in result) for k in ('file','dir','link')}
    if (len(result),size,count['file'],count['dir'],count['link'])!=(profile['members'],profile['total'],profile['files'],profile['dirs'],profile['links']):
        raise ValueError('Archive member inventory differs')
    names={x[0]:x[1] for x in result}
    if len(names)!=len(result) or '.antimony-archive-receipt.json' in names: raise ValueError('Duplicate/reserved paths')
    for n, k in names.items():
        for p in PurePosixPath(n).parents:
            if str(p) != '.' and str(p) in names and names[str(p)]!='dir':
                raise ValueError('Archive path traverses non-directory')
    return result

def verify_ar(name, data):
    if not data.startswith(b'!<arch>\n'): raise ValueError('Invalid static archive')
    i=8; elf=0
    while i<len(data):
        hdr=data[i:i+60]
        if len(hdr)!=60 or hdr[58:60]!=b'`\n': raise ValueError('Invalid ar header')
        size=int(hdr[48:58].decode('ascii').strip()); pos=i+60
        if size<0 or pos+size>len(data): raise ValueError('Invalid ar member length')
        field=hdr[:16].decode('ascii').strip()
        if field.startswith('#1/'):
            skip=int(field[3:]); pos+=skip
            if skip>size: raise ValueError('Malformed BSD ar member')
        if data[pos:pos+4]==b'\x7fELF':
            if data[pos+4:pos+6]!=b'\x02\x01' or int.from_bytes(data[pos+18:pos+20],'little')!=183:
                raise ValueError('Non-ARM64 object in static library')
            elf+=1
        elif field not in ('/','//','/SYM64/') and not field.startswith('__.SYMDEF'):
            raise ValueError('Unrecognized non-ELF archive member')
        i=i+60+size+(size&1)
    if i!=len(data) or not elf: raise ValueError('No native ELF objects')
    print(f'stage=native-static-archive-verified file={name} objects={elf}',flush=True)

def main(root,boot,key):
    profile=PROFILES[key]; parent=root/'src/third_party/llvm-build-tools'; dest=parent/profile['name']
    dev=root.stat().st_dev
    realdir(parent,dev); health(boot)
    if os.path.lexists(dest): raise ValueError('Existing destination preserved; verify independently')
    ready=parent/('.antimony-'+key+'-'+profile['sha'][:16]+'.stage')
    if os.path.lexists(ready):
        if key!='libxml2' or stat.S_IMODE(realdir(ready,dev).st_mode)!=0o700:
            raise ValueError('Previous staging tree preserved; verify before retry')
    with tempfile.TemporaryFile(dir='/dev/shm') as payload:
        download(profile,payload)
        tool=tarfile.open(fileobj=payload, mode='r:*') if profile['format']=='tar' else zipfile.ZipFile(payload)
        with tool:
            rows=plan(tool,profile)
            if key=='libxml2' and not any(n=='CMakeLists.txt' and k=='file' for n,k,*_ in rows):
                raise ValueError('Missing exact CMake source')
            if key=='ncursesw':
                arrow=[x for x in rows if x[0]=='lib/libncursesw.a' and x[1]=='file']
                if len(arrow)!=1: raise ValueError('Missing libncursesw.a')
                arbytes=tool.read(arrow[0][-1])
                if hashlib.sha256(arbytes).hexdigest()!='f2f584882a5c5fc101135db7e196cc170ce4f64e5f5768a5c685c982a454706c':
                    raise ValueError('Static library SHA differs')
                verify_ar('lib/libncursesw.a',arbytes)
            if not os.path.lexists(ready):
                ready.mkdir(mode=0o700)
            rs=realdir(ready,dev)
            ordered=[r for r in sorted(rows,key=lambda r:(r[1]=='link',r[0].count('/'),r[0])) if r[0]]
            groups=[ordered[i:i+400] for i in range(0,len(ordered),400)] if key=='libxml2' else [ordered]
            # Group receipts bind the immutable archive and the original owned stage inode.
            marker=ready/'.antimony-parts'
            if any(n.startswith('.antimony-parts') for n,*_ in ordered):
                raise ValueError('Reserved staging path')
            if not os.path.lexists(marker): marker.mkdir(mode=0o700)
            realdir(marker,dev)
            token={'sha256':profile['sha'],'device':rs.st_dev,'inode':rs.st_ino,'groups':len(groups)}
            def read_record(path):
                if not os.path.lexists(path): return None
                st=path.lstat()
                if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_dev!=dev or st.st_size>1024**2:
                    raise ValueError('Unexpected receipt preserved')
                return json.loads(path.read_text())
            def record(path,value):
                with path.open('x') as f:
                    json.dump(value,f,sort_keys=True); f.flush();os.fsync(f.fileno())
            planpath=marker/'plan.json'
            previous=read_record(planpath)
            if previous is None: record(planpath,token)
            elif previous!=token: raise ValueError('Stage inode/archive does not match prior receipt')
            done=[]; missing=[]
            for i,group in enumerate(groups):
                value=read_record(marker/f'group-{i:03}.json')
                if value is None: missing.append(i)
                else:
                    if value.get('token')!=token or value.get('index')!=i or len(value.get('receipts',[]))!=sum(r[1]!='dir' for r in group):
                        raise ValueError('Prior group receipt differs')
                    done.extend(value['receipts'])
            print(f'stage=native-aux-resume profile={key} groups={len(groups)} remaining={len(missing)}',flush=True)
            if missing:
                i=missing[0]; group=groups[i]; t=time.monotonic(); total=0; files=0; receipts=[]
                for n,kind,amount,mode,target,m in group:
                    health(boot)
                    path=ready/n
                    path.parent.mkdir(parents=True,exist_ok=True)
                    realdir(path.parent,dev)
                    if kind=='dir':
                        path.mkdir(mode=0o755,exist_ok=True); realdir(path,dev);continue
                    if kind=='link':
                        if os.path.lexists(path):
                            if not path.is_symlink() or os.readlink(path)!=target:
                                raise ValueError('Existing different symlink preserved')
                        else: os.symlink(target,path)
                        receipts.append((n,kind,target));continue
                    src=tool.extractfile(m) if profile['format']=='tar' else tool.open(m)
                    h=hashlib.sha256();count=0;existing=0
                    if os.path.lexists(path):
                        st=path.lstat()
                        if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_dev!=dev or st.st_nlink!=1 or st.st_size>amount or stat.S_IMODE(st.st_mode) not in (mode,0o600,0o640,0o644,0o660,0o664):
                            raise ValueError(f'Existing unexpected staged file preserved: {n!r} mode={stat.S_IMODE(st.st_mode):04o} expected={mode:04o} size={st.st_size} expected_max={amount} owned={st.st_uid==os.getuid()} same_dev={st.st_dev==dev} links={st.st_nlink}')
                        existing=st.st_size
                    with src:
                        # Recover only a byte-identical existing prefix. Never truncate or replace.
                        if os.path.lexists(path):
                            with path.open('rb') as f:
                                while count<existing:
                                    block=src.read(min(262144,existing-count))
                                    if not block or f.read(len(block))!=block:
                                        raise ValueError('Unexpected existing file bytes preserved')
                                    count+=len(block);h.update(block)
                        if not os.path.lexists(path) or count<amount:
                            with path.open('ab' if os.path.lexists(path) else 'xb') as f:
                                for block in iter(lambda:src.read(262144),b''):
                                    count+=len(block);total+=len(block)
                                    if count>amount: raise ValueError('File exceeded measured length')
                                    h.update(block);f.write(block)
                                    time.sleep(max(0,total/RATE-(time.monotonic()-t)))
                                f.flush();os.fsync(f.fileno())
                        if src.read(1): raise ValueError('Unexpected trailing data')
                    if stat.S_IMODE(path.stat().st_mode)!=mode: os.chmod(path,mode)
                    if count!=amount: raise ValueError('Truncated file')
                    with path.open('rb') as f:
                        if hashlib.file_digest(f,'sha256').hexdigest()!=h.hexdigest(): raise ValueError('Readback mismatch')
                    files+=1
                    time.sleep(max(0,files/500-(time.monotonic()-t)))
                    receipts.append((n,kind,h.hexdigest()))
                health(boot)
                record(marker/f'group-{i:03}.json',{'token':token,'index':i,'receipts':receipts})
                print(f'stage=native-aux-group-verified profile={key} group={i} entries={len(group)} written_bytes={total} remaining={len(missing)-1}',flush=True)
                if key=='libxml2': return
                done.extend(receipts)
            for n,kind,_,_,target,_ in ordered:
                if kind=='link':
                    resolved=(ready/n).resolve(strict=False)
                    if not resolved.is_relative_to(ready):
                        raise ValueError('Archive link resolves outside staged root')
            # Reject unexpected objects in this exact private staging root, not elsewhere.
            allowed={n for n,*_ in ordered}
            allowed.update(str(p) for n in list(allowed) for p in PurePosixPath(n).parents if str(p)!='.')
            for directory,subdirs,names in os.walk(ready,followlinks=False):
                rel=Path(directory).relative_to(ready)
                if rel==Path('.antimony-parts'): continue
                if rel==Path('.') and '.antimony-parts' in subdirs: subdirs.remove('.antimony-parts')
                for name in subdirs+names:
                    if str(rel/name) not in allowed:
                        raise ValueError('Unexpected staged path preserved')
            files=sum(row[1]=='file' for row in done)
            if files!=profile['files']:
                raise ValueError('Unexpected staged file count')
            health(boot)
            receipt={'profile':key,'sha256':profile['sha'],'boot':boot,'members':profile['members'],'files':files,
                     'manifest_sha256':hashlib.sha256(json.dumps(done,separators=(',',':')).encode()).hexdigest()}
            record(ready/'.antimony-archive-receipt.json',receipt)
            total=sum(r[2] for r in ordered if r[1]=='file')
            realdir(ready,dev);health(boot)
            # Linux renameat2 with RENAME_NOREPLACE preserves any concurrently created destination.
            libc=ctypes.CDLL(None,use_errno=True)
            if libc.renameat2(-100,os.fsencode(ready),-100,os.fsencode(dest),1)!=0:
                err=ctypes.get_errno();raise OSError(err,os.strerror(err))
            realdir(dest,dev);health(boot)
            print(f'stage=native-aux-archive-placed profile={key} path={dest} sha256={profile["sha"]} files={files} bytes={total} manifest={receipt["manifest_sha256"]}',flush=True)

if __name__=='__main__':
    main(Path(sys.argv[1]),sys.argv[2],sys.argv[3])
