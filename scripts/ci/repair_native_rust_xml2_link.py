#!/usr/bin/env python3
"""Expose the exact existing native A2 libxml2 archive to Rust's LLVM link."""
import ctypes, hashlib, json, os, re, stat, subprocess, sys, tempfile, time
from pathlib import Path

ROOT=Path('/srv/chromium-ci/chromium-build/src')
PLAN='1690ea08b4f8072e03ebe18ff85055ea7979c9189a879fcf8a94e621af6aaf5c'
ARCHIVE_RECEIPT='98bfa7a9a5e2a75638422050740448ee9f02bf4dc2075c9822d7747d5ff9e617'
BPLAN='31e71b12791ae88880c9eceb9409bfc94b779cd780e0a7e939c73504f88588f5'
LIMIT=32*1024**2
BOOT=Path('/proc/sys/kernel/random/boot_id')
ERRORS=Path('/sys/fs/ext4/mmcblk0p1/errors_count')

def health(boot):
    if BOOT.read_text().strip()!=boot or ERRORS.read_text().strip()!='0':
        raise ValueError('Host reboot or ext4 errors')

def directory(p,dev):
    s=p.lstat()
    if not stat.S_ISDIR(s.st_mode) or p.resolve()!=p or s.st_dev!=dev or s.st_uid!=os.getuid():
        raise ValueError('Unexpected directory '+str(p))

def regular(p,dev,limit=LIMIT):
    s=p.lstat()
    if not stat.S_ISREG(s.st_mode) or p.resolve()!=p or s.st_dev!=dev or s.st_uid!=os.getuid() or s.st_nlink!=1 or s.st_size>limit:
        raise ValueError('Unexpected regular file '+str(p))
    return s

def small(p,dev,limit=8192):
    regular(p,dev,limit);return p.read_bytes()

def digest(p,dev):
    regular(p,dev)
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def archive_count(p,dev):
    size=regular(p,dev).st_size;count=0
    with p.open('rb') as f:
        if f.read(8)!=b'!<arch>\n':raise ValueError('Not a regular archive')
        while f.tell()<size:
            h=f.read(60)
            if len(h)!=60 or h[58:60]!=b'`\n':raise ValueError('Malformed archive header')
            n=int(h[48:58].decode().strip());start=f.tell();name=h[:16].decode().strip()
            if n<0 or start+n>size:raise ValueError('Archive bounds')
            if name not in ('/','//','/SYM64/') and not name.startswith('__.SYMDEF'):
                if name.startswith('#1/'):
                    skip=int(name[3:])
                    if skip<0 or skip+20>n:raise ValueError('Invalid extended archive name')
                    f.seek(start+skip)
                if f.tell()+20>start+n:raise ValueError('Short archive object')
                e=f.read(20)
                if len(e)!=20 or e[:6]!=b'\x7fELF\x02\x01' or int.from_bytes(e[18:20],'little')!=183:
                    raise ValueError('Non-ARM64 archive member')
                count+=1
            f.seek(start+n+(n&1))
        if f.tell()!=size or count<1:raise ValueError('Malformed or empty archive')
    return count

def cache_values(p,dev):
    return {l.split(':',1)[0]:l.split('=',1)[1] for l in small(p,dev,16*1024**2).decode().splitlines() if '=' in l and ':' in l.split('=',1)[0]}

def replace_none(a,b):
    fn=ctypes.CDLL(None,use_errno=True).renameat2
    fn.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint]
    fn.restype=ctypes.c_int
    if fn(-100,os.fsencode(a),-100,os.fsencode(b),1):
        e=ctypes.get_errno();raise OSError(e,os.strerror(e),str(b))

def place(source,target,sha,dev,boot):
    if os.path.lexists(target):
        if digest(target,dev)!=sha:raise ValueError('Existing different linker archive preserved '+str(target))
        return False
    with tempfile.TemporaryDirectory(dir=target.parent,prefix='.antimony-xml2-') as td:
        tmp=Path(td)/'file';start=time.monotonic();written=0
        with source.open('rb') as a,tmp.open('xb') as b:
            for block in iter(lambda:a.read(262144),b''):
                if written+len(block)>LIMIT:raise ValueError('Archive exceeds bound')
                time.sleep(max(0,(written+len(block))/(3*1024**2)-(time.monotonic()-start)))
                if b.write(block)!=len(block):raise IOError('Short write')
                written+=len(block)
            b.flush();os.fsync(b.fileno())
        os.chmod(tmp,0o644)
        if digest(tmp,dev)!=sha:raise ValueError('Archive candidate differs')
        health(boot);replace_none(tmp,target)
    if digest(target,dev)!=sha:raise ValueError('Placed archive differs')
    return True

def probe(clang,archive,out,search=False):
    args=[str(clang),'--target=aarch64-unknown-linux-gnu','-fuse-ld=lld','-shared','-Wl,-z,defs','-Wl,--whole-archive']
    if search:args+=['-L'+str(archive.parent),'-lxml2']
    else:args+=[str(archive)]
    args+=['-Wl,--no-whole-archive','-lm','-ldl','-lpthread','-o',str(out)]
    subprocess.run(args,check=True,timeout=45)
    with out.open('rb') as f:h=f.read(20)
    if len(h)!=20 or h[:6]!=b'\x7fELF\x02\x01' or int.from_bytes(h[18:20],'little')!=183:
        raise ValueError('Link probe did not produce native shared ELF')

def main(src,boot):
    if src!=ROOT:raise ValueError('Unexpected source root')
    inter=src/'third_party/rust-toolchain-intermediate';dev=inter.stat().st_dev
    llvm=inter/'llvm-host-install';llvm_build=inter/'llvm-host-build'
    xml=src/'third_party/llvm-build-tools/libxml2-v2.9.12'
    build=xml/'build';install=build/'install';archive=install/'lib/libxml2.a'
    target=llvm/'lib/libxml2.a'
    for p in (inter,llvm,llvm/'lib',llvm_build,xml,build,install,install/'lib'):
        directory(p,dev)
    health(boot)
    verify=Path(__file__).resolve().with_name('verify_native_llvm_receipt.py')
    subprocess.run([sys.executable,'-I','-B',str(verify),str(llvm)],check=True)
    if digest(inter/'.antimony-rust-b-native-cargo-owner.json',dev)!=BPLAN:
        raise ValueError('Rust B native Cargo plan differs')
    r=json.loads(small(xml/'.antimony-archive-receipt.json',dev))
    if r.get('profile')!='libxml2' or r.get('sha256')!=ARCHIVE_RECEIPT or r.get('files')!=4666:
        raise ValueError('Exact libxml2 source receipt differs')
    if json.loads(small(build/'.antimony-a2-owner.json',dev))!={'plan':PLAN,'lane':'libxml2','path':str(build),'source':str(xml),'prefix':str(install)}:
        raise ValueError('Exact libxml2 build owner differs')
    if json.loads(small(install/'.antimony-a2-owner.json',dev))!={'plan':PLAN,'dest':str(install)}:
        raise ValueError('Exact libxml2 install owner differs')
    v=cache_values(llvm_build/'CMakeCache.txt',dev)
    if v.get('LIBXML2_LIBRARY')!=str(archive) or v.get('LLVM_ENABLE_LIBXML2')!='FORCE_ON':
        raise ValueError('Existing LLVM link inputs differ')
    cache=cache_values(build/'CMakeCache.txt',dev)
    if cache.get('CMAKE_HOME_DIRECTORY')!=str(xml) or cache.get('CMAKE_INSTALL_PREFIX')!=str(install) or cache.get('BUILD_SHARED_LIBS')!='OFF':
        raise ValueError('Existing libxml2 build configuration differs')
    count=archive_count(archive,dev);sha=digest(archive,dev)
    if (build/'libxml2.a').is_file() and digest(build/'libxml2.a',dev)!=sha:
        raise ValueError('Installed libxml2 differs from its source build')
    if os.path.lexists(target) and digest(target,dev)!=sha:
        raise ValueError('Existing different LLVM libxml2 preserved')
    print('stage=native-xml2-archive-verified objects='+str(count)+' sha256='+sha,flush=True)
    with tempfile.TemporaryDirectory(dir='/dev/shm',prefix='antimony-xml2-link-') as t:
        t=Path(t);clang=llvm/'bin/clang'
        probe(clang,archive,t/'before.so')
        health(boot)
        print('stage=native-xml2-shared-link-probe-passed',flush=True)
        added=place(archive,target,sha,dev,boot)
        probe(clang,target,t/'after.so',search=True)
        receipt={'a2_plan':PLAN,'rust_b_plan':BPLAN,'source':str(archive),'target':str(target),'sha256':sha,'objects':count}
        data=json.dumps(receipt,sort_keys=True,separators=(',',':')).encode()
        r=t/'receipt';r.write_bytes(data)
        place(r,llvm/'.antimony-native-libxml2-link.json',hashlib.sha256(data).hexdigest(),dev,boot)
    subprocess.run([sys.executable,'-I','-B',str(verify),str(llvm)],check=True)
    health(boot)
    print('stage=native-xml2-link-repaired added='+str(added)+' '+json.dumps(receipt,sort_keys=True),flush=True)

if __name__=='__main__':
    main(Path(sys.argv[1]),sys.argv[2])
