#!/usr/bin/env python3
"""Build only clang-format from the owned native A2 LLVM tree; preserve outputs."""
import hashlib, json, os, pathlib, runpy, stat, subprocess, sys, tempfile, time, ctypes
from pathlib import Path

PLAN='1690ea08b4f8072e03ebe18ff85055ea7979c9189a879fcf8a94e621af6aaf5c'
BOOT=Path('/proc/sys/kernel/random/boot_id')
ERRORS=Path('/sys/fs/ext4/mmcblk0p1/errors_count')
LIMIT=128*1024**2

def health(boot):
    if BOOT.read_text().strip()!=boot or ERRORS.read_text().strip()!='0':
        raise ValueError('Host reboot or ext4 errors')

def directory(p,dev,create=False):
    if create and not os.path.lexists(p):
        p.mkdir(mode=0o755)
    s=p.lstat()
    if not stat.S_ISDIR(s.st_mode) or p.resolve()!=p or s.st_dev!=dev or s.st_uid!=os.getuid():
        raise ValueError('Unexpected directory '+str(p))

def regular(p,dev,limit=LIMIT):
    s=p.lstat()
    if not stat.S_ISREG(s.st_mode) or p.resolve()!=p or s.st_dev!=dev or s.st_uid!=os.getuid() or s.st_nlink!=1 or s.st_size>limit:
        raise ValueError('Unexpected regular file '+str(p))
    return s

def digest(p,dev):
    regular(p,dev)
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def executable(p,owner,dev):
    real=p.resolve()
    if not real.is_relative_to(owner):
        raise ValueError('Executable outside owned toolchain')
    s=regular(real,dev)
    if not s.st_mode&0o111:
        raise ValueError('Not executable')
    with real.open('rb') as f:h=f.read(20)
    if len(h)!=20 or h[:6]!=b'\x7fELF\x02\x01' or int.from_bytes(h[18:20],'little')!=183:
        raise ValueError('Not native ARM64 executable')
    return real,digest(real,dev)

def replace_none(a,b):
    fn=ctypes.CDLL(None,use_errno=True).renameat2
    fn.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint]
    fn.restype=ctypes.c_int
    if fn(-100,os.fsencode(a),-100,os.fsencode(b),1):
        e=ctypes.get_errno()
        raise OSError(e,os.strerror(e),str(b))

def copy_exact(source,target,sha,dev,boot,mode):
    if os.path.lexists(target):
        if digest(target,dev)!=sha:
            raise ValueError('Existing different output preserved '+str(target))
        if stat.S_IMODE(regular(target,dev).st_mode)!=mode:
            raise ValueError('Existing output mode differs; preserved')
        return False
    with tempfile.TemporaryDirectory(dir=target.parent,prefix='.antimony-clang-format-') as td:
        p=Path(td)/'candidate'
        start=time.monotonic();written=0
        with source.open('rb') as a,p.open('xb') as b:
            for block in iter(lambda:a.read(262144),b''):
                if written+len(block)>LIMIT:raise ValueError('Output too large')
                time.sleep(max(0,(written+len(block))/(3*1024**2)-(time.monotonic()-start)))
                if b.write(block)!=len(block):raise IOError('Short write')
                written+=len(block)
            b.flush();os.fsync(b.fileno())
        os.chmod(p,mode)
        if digest(p,dev)!=sha:raise ValueError('Candidate digest differs')
        health(boot);replace_none(p,target)
    if digest(target,dev)!=sha:raise ValueError('Installed digest differs')
    return True

def main(src,boot):
    inter=src/'third_party/rust-toolchain-intermediate'
    dev=inter.stat().st_dev;directory(inter,dev)
    build=inter/'llvm-host-build';install=inter/'llvm-host-install'
    directory(build,dev);directory(install,dev);health(boot)
    here=Path(__file__).resolve().parent
    verifier=here/'verify_native_llvm_receipt.py'
    subprocess.run([sys.executable,'-I','-B',str(verifier),str(install)],check=True)
    r=runpy.run_path(str(here/'resume_native_a2_arm64.py'),run_name='verify_a2_config')
    owner=json.loads((build/'.antimony-a2-owner.json').read_text()) if regular(build/'.antimony-a2-owner.json',dev,4096) else None
    if owner!={'plan':PLAN,'lane':'llvm','path':str(build),'source':str(src/'third_party/llvm/llvm'),'prefix':str(install)}:
        raise ValueError('LLVM build owner differs')
    cache=build/'CMakeCache.txt';regular(cache,dev,16*1024**2)
    if r['classify'](r['cache_values'](cache.read_bytes()),src,inter)!='native':
        raise ValueError('Native repaired cache differs')
    receipt=install/'.antimony-a2-native-builtins.json';regular(receipt,dev,4096)
    evidence=json.loads(receipt.read_bytes());previous=build/'CMakeCache.before-native-only-builtins.txt'
    if digest(previous,dev)!=evidence['original_cache_sha256']:
        raise ValueError('Original cache evidence differs')
    out=src/'buildtools/linux64-format';directory(src/'buildtools',dev)
    if os.path.lexists(out):directory(out,dev)
    target=out/'clang-format'
    # Never replace a foreign existing formatter. Verify it can be identical before any install.
    if os.path.lexists(target):
        executable(target,out,dev)
    installed=install/'bin/clang-format'
    built=build/'bin/clang-format'
    if os.path.lexists(installed):
        source,sha=executable(installed,install,dev)
    else:
        regular(build/'build.ninja',dev)
        if not os.path.lexists(built):
            subprocess.run(['/usr/bin/ninja','-C',str(build),'-j2','-l','8','clang-format'],check=True)
        health(boot)
        source,sha=executable(built,build,dev)
    version=subprocess.check_output([str(source),'--version'],text=True,timeout=20).strip()
    if not version.startswith('clang-format version 24.'):
        raise ValueError('Unexpected clang-format version')
    directory(out,dev,create=True);health(boot)
    placed=copy_exact(source,target,sha,dev,boot,0o755)
    _,got=executable(target,out,dev)
    if got!=sha or subprocess.check_output([str(target),'--version'],text=True,timeout=20).strip()!=version:
        raise ValueError('Placed clang-format differs')
    info={'plan':PLAN,'source':str(source),'sha256':sha,'version':version,'target':str(target)}
    evidence_path=install/'.antimony-native-clang-format.json'
    data=json.dumps(info,sort_keys=True,separators=(',',':')).encode()
    with tempfile.TemporaryDirectory(dir='/dev/shm') as td:
        f=Path(td)/'receipt';f.write_bytes(data)
        copy_exact(f,evidence_path,hashlib.sha256(data).hexdigest(),dev,boot,0o644)
    subprocess.run([sys.executable,'-I','-B',str(verifier),str(install)],check=True)
    health(boot)
    print('stage=native-clang-format-verified placed='+str(placed)+' '+json.dumps(info,sort_keys=True),flush=True)

if __name__=='__main__':
    main(Path(sys.argv[1]),sys.argv[2])
