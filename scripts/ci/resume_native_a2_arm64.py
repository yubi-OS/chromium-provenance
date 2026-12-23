#!/usr/bin/env python3
"""Continue the existing A2 host build after the missing non-native sysroot failure."""
import hashlib,json,os,re,runpy,stat,subprocess,sys
from pathlib import Path
PLAN='1690ea08b4f8072e03ebe18ff85055ea7979c9189a879fcf8a94e621af6aaf5c'
PATCHED='a1549d2841716eb6fcbde165d504fa5131415d38'
NATIVE='aarch64-unknown-linux-gnu'
ORIGINAL=[NATIVE,'armv7-unknown-linux-gnueabihf','i386-unknown-linux-gnu','riscv64-unknown-linux-gnu','x86_64-unknown-linux-gnu']
TARGETS='AArch64;ARM;LoongArch;Mips;PowerPC;RISCV;SystemZ;WebAssembly;X86'
BOOT=Path('/proc/sys/kernel/random/boot_id');ERRORS=Path('/sys/fs/ext4/mmcblk0p1/errors_count')

def health(boot):
    if BOOT.read_text().strip()!=boot or ERRORS.read_text().strip()!='0':raise ValueError('Host changed or ext4 errors')
def realdir(p,dev):
    s=p.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_dev!=dev or s.st_uid!=os.getuid() or p.resolve()!=p:raise ValueError('Unexpected directory '+str(p))
    return s
def read(p,dev,limit=16*1024**2):
    s=p.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.getuid() or s.st_dev!=dev or s.st_nlink!=1 or p.resolve()!=p or s.st_size>limit:raise ValueError('Unexpected file '+str(p))
    return p.read_bytes()
def put(p,data,dev):
    if os.path.lexists(p):
        if read(p,dev)!=data:raise ValueError('Existing different file preserved '+str(p))
    else:
        with p.open('xb') as f:f.write(data);f.flush();os.fsync(f.fileno())
def cache_values(data):
    return {l.split(':',1)[0]:l.split('=',1)[1] for l in data.decode().splitlines() if '=' in l and ':' in l.split('=',1)[0]}
def classify(v,src,inter):
    wanted={'CMAKE_HOME_DIRECTORY':str(src/'third_party/llvm/llvm'),'CMAKE_INSTALL_PREFIX':str(inter/'llvm-host-install'),'CMAKE_C_COMPILER':'/usr/bin/clang','CMAKE_CXX_COMPILER':'/usr/bin/clang++','LLVM_TARGETS_TO_BUILD':TARGETS,'LLVM_ENABLE_PROJECTS':'clang;lld','CMAKE_SYSROOT':str(src/'third_party/llvm-build-tools/debian_bullseye_arm64_sysroot')}
    if any(v.get(k)!=x for k,x in wanted.items()):raise ValueError('Existing CMake plan differs')
    targets=lambda k:[x for x in v.get(k,'').split(';') if x]
    builtins=targets('LLVM_BUILTIN_TARGETS');runtimes=targets('LLVM_RUNTIME_TARGETS')
    if builtins==ORIGINAL and runtimes==ORIGINAL:return 'original'
    if builtins==[NATIVE] and runtimes==[NATIVE]:return 'native'
    raise ValueError('Unexpected CMake cross-builtins configuration preserved')
def verify_native_builtins(dest):
    clang=dest/'bin/clang'
    p=Path(subprocess.check_output([str(clang),f'--target={NATIVE}','--rtlib=compiler-rt','-print-libgcc-file-name'],text=True,timeout=20).strip()).resolve()
    if not p.is_file() or not p.is_relative_to(dest) or 'builtins' not in p.name:raise ValueError('Installed native compiler builtins missing')
    with p.open('rb') as f:
        if f.read(8)!=b'!<arch>\n':raise ValueError('Unexpected native builtins archive format')
        total=p.stat().st_size;count=0
        while f.tell()<total:
            h=f.read(60)
            if len(h)!=60 or h[58:60]!=b'`\n':raise ValueError('Malformed archive')
            size=int(h[48:58].decode().strip());start=f.tell();name=h[:16].decode().strip()
            if size<0 or start+size>total:raise ValueError('Archive bounds')
            if name not in ('/','//','/SYM64/') and not name.startswith('__.SYMDEF'):
                if name.startswith('#1/'):
                    skip=int(name[3:])
                    if skip<0 or skip+20>size:raise ValueError('Malformed extended native archive')
                    f.seek(start+skip)
                e=f.read(20)
                if len(e)!=20 or e[:6]!=b'\x7fELF\x02\x01' or int.from_bytes(e[18:20],'little')!=183:raise ValueError('Non-ARM64 builtin member')
                count+=1
            f.seek(start+size+(size&1))
        if f.tell()!=total or count<1:raise ValueError('Empty or malformed native archive')
    with p.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
    return {'path':str(p.relative_to(dest)),'sha256':digest,'objects':count}

def main(src,derivative,boot):
    inter=src/'third_party/rust-toolchain-intermediate';b=inter/'llvm-host-build';dest=inter/'llvm-host-install'
    dev=inter.stat().st_dev
    realdir(inter,dev);realdir(b,dev);health(boot)
    own=json.loads(read(b/'.antimony-a2-owner.json',dev))
    if own!={'plan':PLAN,'lane':'llvm','path':str(b),'source':str(src/'third_party/llvm/llvm'),'prefix':str(dest)}:raise ValueError('Existing LLVM owner differs')
    cache=b/'CMakeCache.txt';previous=b/'CMakeCache.before-native-only-builtins.txt'
    raw=read(cache,dev);mode=classify(cache_values(raw),src,inter)
    if mode=='original':put(previous,raw,dev)
    elif classify(cache_values(read(previous,dev)),src,inter)!='original':raise ValueError('Missing original owned CMake evidence')
    if subprocess.check_output(['git','hash-object','--no-filters','--',str(derivative)],text=True).strip()!=PATCHED:raise ValueError('Reviewed derivative differs')
    os.environ['ANTIMONY_NATIVE_A2_BOOT']=boot;os.environ['ANTIMONY_NATIVE_A2_PLAN']=PLAN
    # Preserve the existing base owner ID and record the narrow native-only scope transition.
    # All backend code generators remain unchanged; only non-native compiler-rt builtins are omitted for this host stage.
    transition={'base_plan':PLAN,'original_targets':ORIGINAL,'native_builtins':[NATIVE],'native_runtime_targets':[NATIVE],'all_llvm_backends':TARGETS,'original_cache_sha256':hashlib.sha256(read(previous,dev)).hexdigest()}
    put(b/'.antimony-a2-native-builtins-transition.json',json.dumps(transition,sort_keys=True,separators=(',',':')).encode(),dev)
    sys.path.insert(0,str(src/'tools/clang/scripts'))
    module=runpy.run_path(str(derivative),run_name='guarded_a2_resume')
    g=module['A2Install'].__globals__
    g['LLVM_BUILD_DIR']=str(b)
    module['A2Health']()
    os.chdir(b)
    if not os.path.lexists(dest):
        if mode=='original':
            subprocess.run(['/usr/bin/cmake','-S',str(src/'third_party/llvm/llvm'),'-B',str(b),'-DLLVM_BUILTIN_TARGETS='+NATIVE+';','-DLLVM_RUNTIME_TARGETS='+NATIVE+';'],check=True)
        if classify(cache_values(read(cache,dev)),src,inter)!='native':raise ValueError('Native-only CMake configuration not applied')
        health(boot)
        print('stage=native-a2-arm64-resume-start plan='+PLAN+' jobs=2',flush=True)
        module['RunCommand'](['ninja'],setenv=True)
        module['VerifyVersionOfBuiltClangMatchesVERSION']()
        module['VerifyZlibSupport']()
        module['A2Install'](str(dest))
    realdir(dest,dev)
    if json.loads(read(dest/'.antimony-a2-owner.json',dev))!={'plan':PLAN,'dest':str(dest)}:raise ValueError('Installed LLVM owner differs')
    if classify(cache_values(read(cache,dev)),src,inter)!='native':raise ValueError('Native-only repaired cache differs')
    verified=verify_native_builtins(dest)
    transition['builtins_archive']=verified
    put(dest/'.antimony-a2-native-builtins.json',json.dumps(transition,sort_keys=True,separators=(',',':')).encode(),dev)
    module['A2WriteStamp'](module['PACKAGE_VERSION'],str(b/module['STAMP_FILENAME']))
    module['A2WriteStamp'](module['PACKAGE_VERSION'],str(inter/module['FORCE_HEAD_REVISION_FILENAME']))
    health(boot)
    print('stage=native-a2-compile-verified plan='+PLAN+' native_builtins='+json.dumps(verified,sort_keys=True),flush=True)
if __name__=='__main__':
    main(Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3])
