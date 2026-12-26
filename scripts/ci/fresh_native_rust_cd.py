#!/usr/bin/env python3
"""Initial auxiliary build stages for a verified fresh native Rust/LLVM chain."""
import collections,ctypes,hashlib,importlib,io,json,os,platform,re,shutil,stat,subprocess,sys,tempfile,tomllib
from pathlib import Path,PurePosixPath

ROOT='/srv/chromium-ci/chromium-build/src'
TRIPLE='aarch64-unknown-linux-gnu'
MAP='b8c2e53af37da2e0320fa709b00381dee62f9f91df201f9f8026c64b366f255f'
LOCK='4000d7af1adbb8a43261474f93ad410aa42719a1cc9c2149a5c04e55aa6ca3f2'
CRUBIT='6cdbd6b427cbaf539e32c84d8df42a4830981304'
ABSEIL='5650e9cf76d3be4318d5fa3af38ee483ddfd5e4a'
BINDGEN='73c69d681eec90b84ffba4f993b5fb2f19580781'
NCURSES='bcd421bfc1e9f17c95eb886c277a6a36820818eb79d3d4134bde9fcc3d915729'
NCURSES_LIB='f2f584882a5c5fc101135db7e196cc170ce4f64e5f5768a5c685c982a454706c'
SYSROOT='308e23faba3174bd01accfe358467b8a40fad4db4c49ef629da30219f65a275f'
SOURCES={
 'tools/rust/build_crubit.py':'eeb4916c4e4799c4fd93e99b0c661aebea489c41',
 'tools/rust/build_bindgen.py':'b92e5678a1413d25f43d64bae9e2d72990b2e306',
 'tools/rust/host_tools.py':'d2991c099f86ae54e3e3b73be929d829db5c4f10',
 'tools/rust/build_rust.py':'5b94b642f9b922404b0902bd9df463a37b968e28',
 'tools/rust/update_rust.py':'43e270c12fb115d025e28fb420d86350af2b259b',
 'tools/clang/scripts/build.py':'37f3216ad044ea8e934330229ed86fd719caf596',
 'tools/clang/scripts/update.py':'14a51945c313a9eb5d01b2a14963535552fa58e8',
 'tools/clang/scripts/package.py':'ac9468ee88af386d9a942cfeb109d96b9496be14',
}
BOOT=Path('/proc/sys/kernel/random/boot_id')
ERRORS=Path('/sys/fs/ext4/mmcblk0p1/errors_count')
BINS=['cc_bindings_from_rs','rs_bindings_from_cc']

def canonical(v):return json.dumps(v,sort_keys=True,separators=(',',':')).encode()
def content_sha(d):return hashlib.sha256(d).hexdigest()
def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def blob(d):return hashlib.sha1(f'blob {len(d)}\0'.encode()+d).hexdigest()
def health(boot):
    if BOOT.read_text().strip()!=boot or ERRORS.read_text().strip()!='0':raise ValueError('Host reboot or ext4 errors')
def realdir(p,dev):
    s=p.lstat()
    if not stat.S_ISDIR(s.st_mode) or p.resolve()!=p or s.st_dev!=dev or s.st_uid!=os.getuid():raise ValueError('Unexpected directory '+str(p))
    return s
def regular(p,dev):
    s=p.lstat()
    if not stat.S_ISREG(s.st_mode) or p.resolve()!=p or s.st_dev!=dev or s.st_uid!=os.getuid() or s.st_nlink!=1:raise ValueError('Unexpected regular file '+str(p))
    return s
def read(p,dev,limit=32*1024**2):
    if regular(p,dev).st_size>limit:raise ValueError('Oversized config/source '+str(p))
    return p.read_bytes()
def jread(p,dev):return json.loads(read(p,dev))
def put(p,data,dev):
    if os.path.lexists(p):
        if read(p,dev)!=data:raise ValueError('Existing file differs: '+str(p))
    else:
        with p.open('xb') as out:out.write(data);out.flush();os.fsync(out.fileno())
def mkdir(p,dev):
    if not os.path.lexists(p):p.mkdir(mode=0o700)
    return realdir(p,dev)
def output(cmd,env=None,timeout=60):
    return subprocess.check_output(cmd,env=env,text=True,timeout=timeout).strip()
def run(cmd,boot,env=None,cwd=None):
    health(boot);subprocess.run(cmd,env=env,cwd=cwd,check=True);health(boot)
def elf(p,root,executable=False):
    actual=p.resolve()
    if not actual.is_relative_to(root) or not actual.is_file() or (executable and not os.access(actual,os.X_OK)):raise ValueError('ELF outside expected root or not executable')
    with actual.open('rb') as f:h=f.read(20)
    if len(h)!=20 or h[:6]!=b'\x7fELF\x02\x01' or int.from_bytes(h[18:20],'little')!=183:raise ValueError('Wrong architecture: '+str(p))
    return digest(actual)
def rename(src,dst):
    if ctypes.CDLL(None,use_errno=True).renameat2(-100,os.fsencode(src),-100,os.fsencode(dst),1)!=0:
        e=ctypes.get_errno();raise OSError(e,os.strerror(e))
def archive_objects(p):
    count=0
    with p.open('rb') as f:
        if f.read(8)!=b'!<arch>\n':raise ValueError('Expected regular static archive '+str(p))
        total=p.stat().st_size
        while f.tell()<total:
            h=f.read(60)
            if len(h)!=60 or h[58:60]!=b'`\n':raise ValueError('Malformed static archive')
            size=int(h[48:58].decode().strip());start=f.tell()
            if size<0 or start+size>total:raise ValueError('Truncated archive')
            field=h[:16].decode().strip()
            if field not in ('/','//','/SYM64/') and not field.startswith('__.SYMDEF'):
                if field.startswith('#1/'):
                    skip=int(field[3:])
                    if skip<0 or skip+20>size:raise ValueError('Malformed extended ar member')
                    f.seek(start+skip)
                e=f.read(20)
                if len(e)!=20 or e[:6]!=b'\x7fELF\x02\x01' or int.from_bytes(e[18:20],'little')!=183:raise ValueError('Non ARM64 static object')
                count+=1
            f.seek(start+size+(size&1))
        if f.tell()!=total or not count:raise ValueError('Empty or malformed archive')
    return count

def publish_file(src,dst,dev,boot):
    """Promote an exact copy, never link a mutable build artifact or replace output."""
    realdir(dst.parent,dev);s=regular(src,dev);expected=digest(src);mode=stat.S_IMODE(s.st_mode)&0o777
    if os.path.lexists(dst):
        d=regular(dst,dev)
        if d.st_size!=s.st_size or stat.S_IMODE(d.st_mode)!=mode or digest(dst)!=expected:raise ValueError('Existing different output preserved '+str(dst))
        return expected
    fd,name=tempfile.mkstemp(prefix='.antimony-cd-copy-',dir=dst.parent);tmp=Path(name)
    with os.fdopen(fd,'wb') as out,src.open('rb') as inp:
        shutil.copyfileobj(inp,out,262144);out.flush();os.fsync(out.fileno())
    os.chmod(tmp,mode)
    if tmp.stat().st_size!=s.st_size or digest(tmp)!=expected:raise ValueError('Staged output copy differs')
    health(boot);rename(tmp,dst)
    if digest(dst)!=expected:raise ValueError('Promoted exact output differs')
    return expected

def source_dir(root,dev,pin,files):
    realdir(root,dev)
    if output(['git','-C',str(root),'rev-parse','HEAD'])!=pin:raise ValueError('Pinned dependency HEAD differs: '+str(root))
    for name in files:
        expected=output(['git','-C',str(root),'rev-parse','HEAD:'+name])
        if blob(read(root/name,dev))!=expected:raise ValueError('Pinned dependency manifest differs: '+str(root/name))

def owned_output(p,dev,plan,lane):
    if not os.path.lexists(p):
        p.mkdir(mode=0o700)
        st=realdir(p,dev);put(p/'.antimony-cd-owner.json',canonical({'plan':plan,'lane':lane,'inode':st.st_ino,'device':dev}),dev)
    st=realdir(p,dev)
    if jread(p/'.antimony-cd-owner.json',dev)!={'plan':plan,'lane':lane,'inode':st.st_ino,'device':dev}:raise ValueError('Unowned output preserved')
    return p

def base_env(llvm):
    env={k:os.environ[k] for k in ('HOME','USER','LOGNAME','LANG','LC_CTYPE','SHELL','TERM') if k in os.environ}
    env.update({'PATH':str(llvm/'bin')+':/usr/bin:/bin','LC_ALL':'C.UTF-8','CARGO_BUILD_JOBS':'2','CARGO_NET_OFFLINE':'true','CARGO_INCREMENTAL':'0','CMAKE_BUILD_PARALLEL_LEVEL':'2','NINJAFLAGS':'-j2','MAKEFLAGS':'-j2','PYTHONDONTWRITEBYTECODE':'1','GIT_CONFIG_GLOBAL':'/dev/null','GIT_CONFIG_NOSYSTEM':'1','GIT_TERMINAL_PROMPT':'0'})
    return env

def sibling(name):
    spec=importlib.util.spec_from_file_location(name,Path(__file__).resolve().with_name(name+'.py'))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module

def verified_b(root,boot,inter,dest,dev):
    b=sibling('fresh_native_rust_b')
    original=jread(inter/'.antimony-rust-b-install-complete.json',dev)
    owner=jread(inter/'.antimony-rust-b-owner.json',dev)
    if owner.get('schema')!='fresh-rust-b-v1' or content_sha(canonical(owner))!=original.get('plan'):
        raise ValueError('Fresh Rust B owner/receipt differs')
    # Verify recorded bytes before invoking any installed program.
    if set(original.get('binaries',{}))!={'rustc','cargo','rustdoc','rustfmt','clippy-driver','rust-analyzer'}:
        raise ValueError('Fresh native Rust binary inventory differs')
    for n,h in original['binaries'].items():
        if b.verify_exec(dest/'bin'/n,dest)!=h:raise ValueError('Fresh Rust executable differs: '+n)
    rust,inter2,dev2,dest2,mod,env,plan=b.setup(root,boot,'install')
    if (inter2,dev2,dest2,plan)!=(inter,dev,dest,original['plan']):
        raise ValueError('Fresh Rust plan changed')
    if b.validate_install(dest,env,mod,plan,dev)!=original:
        raise ValueError('Fresh Rust installation receipt differs')
    return original,owner

def native_link_flags(flags,sysroot,llvm):
    old='-Clink-arg=--sysroot='+str(sysroot)
    tokens=flags.split()
    if tokens.count(old)!=1 or sum('sysroot=' in t for t in tokens)!=1:
        raise ValueError('Expected precisely one pinned host link sysroot')
    tokens[tokens.index(old)]='-Clink-arg=--sysroot=/'
    tokens.append('-Clink-arg=-L'+str(llvm/'lib'))
    return ' '.join(tokens)

def rust_driver(dest,dev):
    lib=dest/'lib/rustlib'/TRIPLE/'lib'
    realdir(lib,dev)
    paths=list(lib.glob('librustc_driver-*.so'))
    if len(paths)!=1:raise ValueError('Ambiguous native Rust driver')
    regular(paths[0],dev)
    return paths[0],elf(paths[0],dest)

def setup(root,boot):
    src=root/'src';rust=src/'third_party/rust-src';inter=src/'third_party/rust-toolchain-intermediate';dest=src/'third_party/rust-toolchain';dev=inter.stat().st_dev
    if str(src)!=ROOT or platform.machine()!='aarch64' or sys.platform!='linux':raise ValueError('Wrong native host')
    for p in (src,rust,inter,dest):realdir(p,dev)
    health(boot)
    for name,expected in SOURCES.items():
        if blob(read(src/name,dev))!=expected:raise ValueError('Source file differs: '+name)
    llvm=inter/'llvm-host-install';realdir(llvm,dev)
    llvm_proof=sibling('verify_native_llvm_receipt').verify(llvm)
    if llvm_proof.get('schema')!=1 or jread(llvm/'.antimony-a2-owner.json',dev)!={'plan':llvm_proof['plan'],'dest':str(llvm)}:
        raise ValueError('Fresh LLVM owner differs')
    if not output([str(llvm/'bin/llvm-config'),'--version']).startswith('24.'):raise ValueError('Unexpected LLVM version')
    rust_b,b_owner=verified_b(root,boot,inter,dest,dev)
    if b_owner['llvm_plan']!=llvm_proof['plan'] or b_owner['llvm_receipt_sha256']!=digest(llvm/'.antimony-a2-fresh.json'):
        raise ValueError('Rust B LLVM receipt chain differs')
    driver,driver_sha=rust_driver(dest,dev)
    if not re.fullmatch('[0-9a-f]{64}',rust_b['plan']) or jread(dest/'.antimony-rust-b-owner.json',dev)!={'plan':rust_b['plan'],'final':str(dest)}:raise ValueError('Rust B owner differs')
    for n in ('cargo','rustc','rustfmt'):
        if elf(dest/'bin'/n,dest,True)!=rust_b['binaries'][n]:raise ValueError('Rust B binary differs')
    if digest(dest/'VERSION')!=rust_b['version_stamp_sha256']:raise ValueError('Rust B Chromium version stamp differs')
    vcontrol=inter/'.native-vendor-control';vendor=inter/'native-vendor';realdir(vcontrol,dev);realdir(vendor,dev)
    closure=jread(vcontrol/f'closure-{boot}.json',dev)
    if closure['boot']!=boot or closure['lock_sha256']!=LOCK or closure['map_sha256']!=MAP or closure['packages']!=1623 or closure['vendor']!=str(vendor):raise ValueError('Current boot vendor closure differs')
    config=rust/'.cargo/config.toml'
    cfg=read(config,dev)
    if content_sha(cfg)!=closure['config_hashes'][str(config)]:raise ValueError('Offline config differs')
    parsed=tomllib.loads(cfg.decode())
    if parsed['net']['offline']!=True or Path(parsed['source']['vendored-sources']['directory']).resolve()!=vendor:raise ValueError('Cargo source config must remain offline')
    crubit=inter/'crubit';abseil=inter/'crubit-abseil-src';bindgen=inter/'bindgen-src'
    source_dir(crubit,dev,CRUBIT,('Cargo.toml','Cargo.lock','MODULE.bazel'))
    source_dir(abseil,dev,ABSEIL,('CMakeLists.txt',))
    source_dir(bindgen,dev,BINDGEN,('Cargo.toml','Cargo.lock'))
    if blob(read(crubit/'Cargo.lock',dev))!='45a24a507324cab5227baaecf09478c43a7e45aa' or blob(read(bindgen/'Cargo.lock',dev))!='e4ab2492dbc71dacb2107d8badfd29217828eead':raise ValueError('Vendor-linked Cargo lock differs')
    sysroot=src/'third_party/llvm-build-tools/debian_bullseye_arm64_sysroot'
    if read(sysroot/'stamp',dev).decode().strip()!=SYSROOT:raise ValueError('Native sysroot receipt differs')
    ncurses=src/'third_party/llvm-build-tools/ncursesw';realdir(ncurses,dev)
    nc=jread(ncurses/'.antimony-archive-receipt.json',dev)
    if nc.get('profile')!='ncursesw' or nc.get('sha256')!=NCURSES or nc.get('files')!=31:raise ValueError('Exact native ncurses receipt differs')
    lib=ncurses/'lib/libncursesw.a'
    if digest(lib)!=NCURSES_LIB or archive_objects(lib)!=167:raise ValueError('Native ncurses library differs')
    # Import only verified Chromium modules; do not invoke any generic main, checkout or cleanup helpers.
    sys.path[:0]=[str(src/'tools/clang/scripts'),str(src/'tools/rust')]
    cr=importlib.import_module('build_crubit');bg=importlib.import_module('build_bindgen');host=importlib.import_module('host_tools');build=importlib.import_module('build')
    if cr.CRUBIT_BINS!=BINS or cr.CRUBIT_SRC_DIR!=str(crubit) or cr.ABSEIL_SRC_DIR!=str(abseil) or bg.BINDGEN_SRC_DIR!=str(bindgen) or host.GetHostDebianSysroot()!=str(sysroot):raise ValueError('Pinned native source helper contract differs')
    cr.CheckDependencyVersion('abseil-cpp',cr.ABSEIL_VERSION)
    plan_data={'wrapper':digest(Path(__file__).resolve()),'sources':SOURCES,'rust_b':rust_b['plan'],'rust_b_binaries':rust_b['binaries'],'schema':'fresh-native-cd-v1','llvm_plan':llvm_proof['plan'],'llvm_receipt_sha256':digest(llvm/'.antimony-a2-fresh.json'),'rust_b_receipt_sha256':digest(inter/'.antimony-rust-b-install-complete.json'),'rust_driver_sha256':driver_sha,'xml2_sha256':llvm_proof['libxml2']['sha256'],'native_libc':output(['/usr/bin/getconf','GNU_LIBC_VERSION']),'sysroot':SYSROOT,'ncurses':NCURSES_LIB,'crubit':CRUBIT,'abseil':ABSEIL,'bindgen':BINDGEN,'vendor_map':MAP,'vendor_checksum_index':closure['package_checksum_index_sha256'],'cargo_config_sha':content_sha(cfg),'jobs':2}
    plan=content_sha(canonical(plan_data))
    cdir=owned_output(inter/'native-cd',dev,plan,'native-cd');home=owned_output(cdir/'cargo-home',dev,plan,'cargo-home')
    put(cdir/'fresh-plan.json',canonical(plan_data),dev)
    put(home/'config.toml',cfg,dev)
    safe_env=base_env(llvm)
    safe_env['PATH']=str(dest/'bin')+':'+safe_env['PATH']
    safe_env['RUSTFMT']=str(dest/'bin/rustfmt')
    old=dict(os.environ)
    try:
        os.environ.clear();os.environ.update(safe_env)
        env=dict(host.GetHostCargoEnv(cargo_home=str(home)))
    finally:os.environ.clear();os.environ.update(old)
    if env['RUSTC']!=str(dest/'bin/rustc') or host.CARGO_BIN!=str(dest/'bin/cargo') or env['CARGO_HOME']!=str(home):raise ValueError('Native Cargo tool contract differs')
    health(boot)
    return src,inter,dest,llvm,ncurses,sysroot,cdir,dev,cr,bg,host,build,env,safe_env,plan

def abseil_phase(cdir,dev,cr,host,build,sysroot,env,plan,boot):
    builddir=owned_output(cdir/'abseil-build',dev,plan,'abseil-build');install=cdir/'abseil-install';info=cdir/'abseil-receipt.json'
    cc,cxx,_=host.GetHostCcTools()
    args=build.GetThirdPartyCMakeArgs(cc,cxx,str(sysroot),build.DEFAULT_MACOSX_DEPLOYMENT_TARGET)+['-DCMAKE_INSTALL_PREFIX='+str(install),'-DCMAKE_CXX_STANDARD=20','-DCMAKE_CXX_STANDARD_REQUIRED=ON','-DBUILD_SHARED_LIBS=OFF','-DCMAKE_EXE_LINKER_FLAGS=-fuse-ld=lld','-DCMAKE_MAKE_PROGRAM=/usr/bin/ninja'] 
    cache=builddir/'CMakeCache.txt'
    if os.path.lexists(cache):
        lines=read(cache,dev).decode().splitlines();values={x.split(':',1)[0]:x.split('=',1)[1] for x in lines if '=' in x and ':' in x.split('=',1)[0]}
        needed={'CMAKE_HOME_DIRECTORY':cr.ABSEIL_SRC_DIR,'CMAKE_INSTALL_PREFIX':str(install),'CMAKE_C_COMPILER':cc,'CMAKE_CXX_COMPILER':cxx,'CMAKE_SYSROOT':str(sysroot)}
        if any(values.get(k)!=v for k,v in needed.items()):raise ValueError('Existing CMake configuration differs')
    if not os.path.lexists(install):
        run(['/usr/bin/cmake','-GNinja',*args,'-S',cr.ABSEIL_SRC_DIR,'-B',str(builddir)],boot,env)
        run(['/usr/bin/ninja','-C',str(builddir),'-j2'],boot,env)
        staging=Path(tempfile.mkdtemp(prefix='.antimony-abseil-install-',dir=cdir))
        run(['/usr/bin/ninja','-C',str(builddir),'-j2','install'],boot,dict(env,DESTDIR=str(staging)))
        placed=staging/str(install).lstrip('/');realdir(placed,dev)
        libs=validate_abseil(placed,dev);put(placed/'.antimony-abseil-owner.json',canonical({'plan':plan,'dest':str(install)}),dev)
        health(boot);rename(placed,install)
    if jread(install/'.antimony-abseil-owner.json',dev)!={'plan':plan,'dest':str(install)}:raise ValueError('Abseil installed owner differs')
    libs=validate_abseil(install,dev)
    put(info,canonical({'plan':plan,'archives':libs,'cmake_args':args}),dev)
    print('stage=native-abseil-verified plan='+plan+' archives='+str(len(libs)),flush=True)

def validate_abseil(root,dev):
    realdir(root,dev);lib=root/'lib';realdir(lib,dev)
    if not (root/'include/absl/base/config.h').is_file():raise ValueError('Missing Abseil headers')
    rows={}
    for p in sorted(lib.glob('libabsl_*.a')):
        regular(p,dev);rows[p.name]={'sha256':digest(p),'objects':archive_objects(p)}
    if not rows:raise ValueError('Missing static Abseil archives')
    return rows

def abseil_ready(cdir,dev,plan):
    install=cdir/'abseil-install';receipt=jread(cdir/'abseil-receipt.json',dev)
    if receipt['plan']!=plan or jread(install/'.antimony-abseil-owner.json',dev)!={'plan':plan,'dest':str(install)} or validate_abseil(install,dev)!=receipt['archives']:raise ValueError('Abseil verified output differs')
    return install

def verify_crubit_link(cdir,dev,plan,binaries):
    stable=jread(cdir/'crubit-fresh-link.json',dev)
    if stable.get('plan')!=plan or stable.get('binaries')!=binaries or not re.fullmatch('[0-9a-f-]{36}',stable.get('boot','')):
        raise ValueError('Fresh Crubit link evidence differs')
    boot=stable['boot']
    profile_path=cdir/f'crubit-native-link-profile-{boot}.json'
    profile=jread(profile_path,dev)
    completion=jread(cdir/f'crubit-native-link-complete-{boot}.json',dev)
    if (stable.get('profile_sha256')!=digest(profile_path)
        or profile.get('plan')!=plan or profile.get('boot')!=boot
        or completion!={'plan':plan,'profile_sha256':stable['profile_sha256'],'binaries':binaries}):
        raise ValueError('Fresh Crubit link profile/completion differs')
    return stable

def crubit_build(cdir,dev,cr,host,env,plan,boot):
    target=owned_output(cdir/'crubit-target',dev,plan,'crubit-target')
    install=abseil_ready(cdir,dev,plan)
    receipt=cdir/'crubit-build-receipt.json'
    if os.path.lexists(receipt):
        binaries={n:elf(target/'release'/n,target,True) for n in BINS}
        if jread(receipt,dev)!={'plan':plan,'binaries':binaries}:raise ValueError('Completed Crubit binaries differ')
        verify_crubit_link(cdir,dev,plan,binaries)
        print('stage=native-crubit-build-reused plan='+plan,flush=True)
        return
    cargo_env=collections.defaultdict(str,env)
    cr.SetUpCargoEnv(cargo_env,str(install))
    cargo_env['RUSTFLAGS']+=' '+' '.join(cr.GetCrubitRustFlags())
    if cargo_env.get('CARGO_ENCODED_RUSTFLAGS') or cargo_env.get('CARGO_NET_OFFLINE')!='true':
        raise ValueError('Unexpected Cargo flags or offline environment')
    src=Path(ROOT);dest=src/'third_party/rust-toolchain';llvm=cdir.parent/'llvm-host-install'
    sysroot=src/'third_party/llvm-build-tools/debian_bullseye_arm64_sysroot'
    proof=jread(cdir/'fresh-plan.json',dev);driver,driver_sha=rust_driver(dest,dev)
    xml2=llvm/'lib/libxml2.a'
    if driver_sha!=proof['rust_driver_sha256'] or digest(xml2)!=proof['xml2_sha256']:
        raise ValueError('Fresh native driver/libxml2 differs')
    original=cargo_env['RUSTFLAGS']
    cargo_env['RUSTFLAGS']=native_link_flags(original,sysroot,llvm)
    # Host tools link against native libc from the first build, not the browser sysroot.
    with tempfile.TemporaryDirectory(prefix='.antimony-crubit-link-probe-',dir=cdir) as tmp:
        p=Path(tmp);c=p/'link.c';exe=p/'link'
        c.write_text('int main(void){return 0;}\n')
        run([str(llvm/'bin/clang'),'--sysroot=/','-fuse-ld=lld',str(c),
             '-Wl,--no-as-needed',str(driver),'-Wl,--no-allow-shlib-undefined',
             '-L'+str(llvm/'lib'),'-lxml2','-lz','-ldl','-lm','-pthread','-l:libstdc++.a',
             '-Wl,-rpath,'+str(driver.parent),'-o',str(exe)],boot,base_env(llvm))
        run([str(exe)],boot,base_env(llvm))
    args=[host.CARGO_BIN,'build','--release','--verbose','--locked','--offline','-j','2']
    for n in BINS:args+=['-p',n,'--bin',n]
    args+=['--target-dir',str(target),'--manifest-path',str(Path(cr.CRUBIT_SRC_DIR)/'Cargo.toml')]
    profile={'plan':plan,'boot':boot,'libc':proof['native_libc'],'driver_sha256':driver_sha,
             'xml2_sha256':proof['xml2_sha256'],'original_rustflags':original,
             'rustflags':cargo_env['RUSTFLAGS'],'args':args}
    profile_path=cdir/f'crubit-native-link-profile-{boot}.json'
    put(profile_path,canonical(profile),dev)
    run(args,boot,cargo_env,cwd=cr.CRUBIT_SRC_DIR)
    binaries={n:elf(target/'release'/n,target,True) for n in BINS}
    for n in BINS:
        run([str(target/'release'/n),cr.SMOKE_TEST_ARGS[n]],boot,dict(base_env(llvm),LD_LIBRARY_PATH=str(driver.parent)))
    completion={'plan':plan,'profile_sha256':digest(profile_path),'binaries':binaries}
    put(cdir/f'crubit-native-link-complete-{boot}.json',canonical(completion),dev)
    put(cdir/'crubit-fresh-link.json',canonical(dict(completion,boot=boot)),dev)
    put(cdir/'crubit-build-receipt.json',canonical({'plan':plan,'binaries':binaries}),dev)
    print('stage=native-crubit-binaries-verified plan='+plan,flush=True)

def copy_support(cr,final,cdir,dev,plan,boot):
    source=Path(cr.CRUBIT_SRC_DIR)
    listing=output(['git','-C',str(source),'ls-tree','-r','HEAD','--','BUILD.gn','LICENSE','crubit.gni','support'])
    rows={}
    for line in listing.splitlines():
        meta,path=line.split('\t',1);mode,typ,sha=meta.split()
        if typ!='blob' or mode not in ('100644','100755') or path.startswith('/') or any(x in ('','.', '..','.git') for x in path.split('/')) or '\\' in path:raise ValueError('Unexpected support source type/path')
        if path in rows:raise ValueError('Duplicate support file')
        rows[path]=(int(mode[-3:],8),sha)
    if not {'BUILD.gn','LICENSE','crubit.gni'}.issubset(rows) or not any(s.startswith('support/') for s in rows):raise ValueError('Support source closure missing')
    if os.path.lexists(final):stage=final;realdir(stage,dev)
    else:stage=Path(tempfile.mkdtemp(prefix='.antimony-crubit-support-',dir=cdir))
    for name,(mode,sha) in rows.items():
        src=source/name;data=read(src,dev)
        if blob(data)!=sha:raise ValueError('Crubit support source differs '+name)
        dst=stage/name
        if stage==final:
            if read(dst,dev)!=data or stat.S_IMODE(dst.stat().st_mode)!=mode:raise ValueError('Existing support differs')
        else:
            dst.parent.mkdir(parents=True,exist_ok=True);put(dst,data,dev);os.chmod(dst,mode)
    actual=set()
    for d,dirs,files in os.walk(stage,followlinks=False):
        for n in dirs:realdir(Path(d)/n,dev)
        for n in files:
            p=Path(d)/n;regular(p,dev);actual.add(p.relative_to(stage).as_posix())
    if actual!=set(rows):raise ValueError('Unexpected support tree inventory')
    if stage!=final:os.chmod(stage,0o755);health(boot);rename(stage,final)
    return content_sha(canonical(rows))

def crubit_install(cdir,dev,cr,dest,env,plan,boot):
    target=owned_output(cdir/'crubit-target',dev,plan,'crubit-target')
    receipt=jread(cdir/'crubit-build-receipt.json',dev)
    if receipt['plan']!=plan or set(receipt['binaries'])!=set(BINS):raise ValueError('Crubit build receipt differs')
    for n in BINS:
        if elf(target/'release'/n,target,True)!=receipt['binaries'][n]:raise ValueError('Crubit binary changed')
    verify_crubit_link(cdir,dev,plan,receipt['binaries'])
    for n in BINS:publish_file(target/'release'/n,dest/'bin'/n,dev,boot)
    p=dest/'lib'/'third_party'
    if not os.path.lexists(p):p.mkdir(mode=0o755)
    realdir(p,dev)
    support=copy_support(cr,p/'crubit',cdir,dev,plan,boot)
    driver,_=rust_driver(dest,dev)
    for n in BINS:run([str(dest/'bin'/n),cr.SMOKE_TEST_ARGS[n]],boot,dict(env,LD_LIBRARY_PATH=str(driver.parent)))
    put(cdir/'crubit-install-receipt.json',canonical({'plan':plan,'binaries':receipt['binaries'],'support_sha256':support}),dev)
    print('stage=native-crubit-install-verified plan='+plan,flush=True)

def bindgen_build(cdir,dev,bg,host,llvm,ncurses,env,plan,boot):
    target=owned_output(cdir/'bindgen-target',dev,plan,'bindgen-target')
    receipt=cdir/'bindgen-build-receipt.json'
    if os.path.lexists(receipt):
        if jread(receipt,dev)!={'plan':plan,'bindgen':elf(target/TRIPLE/'release/bindgen',target,True)}:
            raise ValueError('Completed Bindgen binary differs')
        print('stage=native-bindgen-build-reused plan='+plan,flush=True)
        return
    env=collections.defaultdict(str,env)
    env['LLVM_CONFIG_PATH']=str(llvm/'bin/llvm-config');env['LIBCLANG_PATH']=str(llvm/'lib');env['LIBCLANG_STATIC_PATH']=str(llvm/'lib')
    env['CFLAGS']+=' -I'+str(ncurses/'include');env['CXXFLAGS']+=' -I'+str(ncurses/'include')
    env['LDFLAGS']+=' -L'+str(ncurses/'lib');env['RUSTFLAGS']+=' -Clink-arg=-L'+str(ncurses/'lib')
    args=[host.CARGO_BIN,'build','--target='+TRIPLE,'--no-default-features','--features=logging,static','--release','--bin','bindgen','--locked','--offline','-j','2','--manifest-path='+str(Path(bg.BINDGEN_SRC_DIR)/'Cargo.toml'),'--target-dir='+str(target)]
    run(args,boot,env,cwd=bg.BINDGEN_SRC_DIR)
    sha=elf(target/TRIPLE/'release/bindgen',target,True)
    put(cdir/'bindgen-build-receipt.json',canonical({'plan':plan,'bindgen':sha}),dev)
    print('stage=native-bindgen-binary-verified plan='+plan,flush=True)

def bindgen_install(cdir,dev,bg,dest,llvm,env,plan,boot):
    target=owned_output(cdir/'bindgen-target',dev,plan,'bindgen-target');p=target/TRIPLE/'release/bindgen'
    receipt=jread(cdir/'bindgen-build-receipt.json',dev)
    if receipt!={'plan':plan,'bindgen':elf(p,target,True)}:raise ValueError('Bindgen build receipt differs')
    publish_file(p,dest/'bin/bindgen',dev,boot)
    lib=llvm/'lib';out=dest/'lib';realdir(lib,dev);realdir(out,dev)
    paths={p.name:p for p in lib.glob('libclang.so*')}
    if not paths:raise ValueError('Missing native libclang')
    if {p.name for p in out.glob('libclang.so*')}-set(paths):raise ValueError('Unexpected existing libclang preserved')
    result={}
    for n,p in sorted(paths.items()):
        if p.is_symlink():
            link=os.readlink(p)
            if '/' in link or link not in paths or not p.resolve().is_relative_to(lib):raise ValueError('Unexpected libclang symlink')
        else:
            sha=elf(p,lib);publish_file(p,out/n,dev,boot);result[n]=sha
    for n,p in sorted(paths.items()):
        if p.is_symlink():
            link=os.readlink(p);q=out/n
            if os.path.lexists(q):
                if not q.is_symlink() or os.readlink(q)!=link:raise ValueError('Existing different libclang preserved')
            else:os.symlink(link,q)
            result[n]={'symlink':link}
    for n in paths:elf(out/n,out)
    run([str(dest/'bin/bindgen'),'--version'],boot,env)
    with tempfile.TemporaryDirectory(dir='/dev/shm') as t:
        header=Path(t)/'smoke.h';header.write_text('struct chromium_native_pair { int a; int b; };\n')
        text=output([str(dest/'bin/bindgen'),str(header),'--','-x','c'],env)
        if 'chromium_native_pair' not in text:raise ValueError('Bindgen header smoke output missing')
    put(cdir/'bindgen-install-receipt.json',canonical({'plan':plan,'bindgen':receipt['bindgen'],'libclang':result}),dev)
    print('stage=native-bindgen-install-verified plan='+plan,flush=True)

def main(root,boot,phase):
    if phase not in ('abseil','crubit-build','crubit-install','bindgen-build','bindgen-install'):raise ValueError('Invalid native C/D phase')
    src,inter,dest,llvm,ncurses,sysroot,cdir,dev,cr,bg,host,build,env,safe_env,plan=setup(root,boot)
    print('stage=native-cd-start phase='+phase+' plan='+plan+' jobs=2',flush=True)
    if phase=='abseil':abseil_phase(cdir,dev,cr,host,build,sysroot,safe_env,plan,boot)
    elif phase=='crubit-build':crubit_build(cdir,dev,cr,host,env,plan,boot)
    elif phase=='crubit-install':crubit_install(cdir,dev,cr,dest,safe_env,plan,boot)
    elif phase=='bindgen-build':bindgen_build(cdir,dev,bg,host,llvm,ncurses,env,plan,boot)
    else:bindgen_install(cdir,dev,bg,dest,llvm,safe_env,plan,boot)
    health(boot)
if __name__=='__main__':
    main(Path(sys.argv[1]),sys.argv[2],sys.argv[3])
