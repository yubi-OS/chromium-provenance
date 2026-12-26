#!/usr/bin/env python3
"""Initial native Rust lane for the verified fresh LLVM/source chain."""
import contextlib,ctypes,hashlib,importlib.util,json,os,platform,re,stat,string,subprocess,sys,tempfile,tomllib
from pathlib import Path

CHROMIUM='/srv/chromium-ci/chromium-build/src'
RUST_BASE='96a18bf5ffa2b24f9cf3d1c731a9eb121c1acad9'
RUST_HEAD='41b321963cf979d564d4bb447d9a09347664659f'
LOCK='4000d7af1adbb8a43261474f93ad410aa42719a1cc9c2149a5c04e55aa6ca3f2'
MAP='b8c2e53af37da2e0320fa709b00381dee62f9f91df201f9f8026c64b366f255f'
TRIPLE='aarch64-unknown-linux-gnu'
BOOT=Path('/proc/sys/kernel/random/boot_id')
ERRORS=Path('/sys/fs/ext4/mmcblk0p1/errors_count')
SOURCES={
 'tools/rust/build_rust.py':'5b94b642f9b922404b0902bd9df463a37b968e28',
 'tools/rust/update_rust.py':'43e270c12fb115d025e28fb420d86350af2b259b',
 'tools/clang/scripts/build.py':'37f3216ad044ea8e934330229ed86fd719caf596',
 'tools/clang/scripts/update.py':'14a51945c313a9eb5d01b2a14963535552fa58e8',
 'tools/clang/scripts/package.py':'ac9468ee88af386d9a942cfeb109d96b9496be14',
 'tools/rust/config.toml.template':'94abc788e4b5f636d5e7f1c32e7020dae65f6f4e',
 'tools/rust/cargo-config.toml.template':'93b0d1164f1a12bb621bfcb94233555875e1b3aa',
 'third_party/rust-src/src/version':'f19e66773133d57aeb419c661ee908894e8d76a1',
}
BETA={
 'cargo-beta-aarch64-unknown-linux-gnu.tar.xz':(10562532,'69eae56c755c9d90a1e35d38e22d43b46e204913d237c5c2ea9001906a273db5'),
 'rust-std-beta-aarch64-unknown-linux-gnu.tar.xz':(31541608,'e991bfc2818af00b53cfac0535d094135712339b8f1289186a6d0f8d209ff351'),
 'rustc-beta-aarch64-unknown-linux-gnu.tar.xz':(69388928,'ecc23a873a11fcbe2b81e47763204f93a1f91e551c0fa8766262ffa2cc3d0538'),
}
TARGETS=['library/proc_macro','library/std','src/tools/cargo','src/tools/clippy','src/tools/rustfmt']

def canonical(v):return json.dumps(v,sort_keys=True,separators=(',',':')).encode()
def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def blob(data):return hashlib.sha1(f'blob {len(data)}\0'.encode()+data).hexdigest()
def health(boot):
    if BOOT.read_text().strip()!=boot or ERRORS.read_text().strip()!='0':raise ValueError('Host reboot or ext4 errors')
def realdir(p,dev):
    s=p.lstat()
    if not stat.S_ISDIR(s.st_mode) or p.resolve()!=p or s.st_uid!=os.getuid() or s.st_dev!=dev:raise ValueError('Unexpected directory '+str(p))
    return s
def regular(p,dev):
    s=p.lstat()
    if not stat.S_ISREG(s.st_mode) or p.resolve()!=p or s.st_uid!=os.getuid() or s.st_dev!=dev or s.st_nlink!=1:raise ValueError('Unexpected file '+str(p))
    return s
def small(p,dev,limit=16*1024**2):
    if regular(p,dev).st_size>limit:raise ValueError('Unexpected file size '+str(p))
    return p.read_bytes()
def datafile(p,dev):return json.loads(small(p,dev))
def identical(p,data,dev):
    if os.path.lexists(p):
        if small(p,dev)!=data:raise ValueError('Existing different file preserved '+str(p))
        return True
    return False
def put(p,data,dev):
    if not identical(p,data,dev):
        with p.open('xb') as f:f.write(data);f.flush();os.fsync(f.fileno())
def verify_exec(path,root,cache=None):
    p=path.resolve()
    if not p.is_relative_to(root) or not p.is_file() or not os.access(p,os.X_OK):raise ValueError('Executable missing or outside owned output '+str(path))
    with p.open('rb') as f:h=f.read(20)
    if len(h)!=20 or h[:6]!=b'\x7fELF\x02\x01' or int.from_bytes(h[18:20],'little')!=183:raise ValueError('Non ARM64 executable '+str(path))
    if cache is not None:
        if p not in cache:cache[p]=digest(p)
        return cache[p]
    return digest(p)
def command(argv,env=None,timeout=30):
    return subprocess.check_output(argv,env=env,text=True,timeout=timeout).strip()

def sibling(name):
    spec=importlib.util.spec_from_file_location(name,Path(__file__).resolve().with_name(name+'.py'))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module

def verified_llvm(root,llvm,dev):
    proof=sibling('verify_native_llvm_receipt').verify(llvm)
    if proof.get('schema')!=1 or not re.fullmatch('[a-f0-9]{64}',proof.get('plan','')):
        raise ValueError('Fresh native LLVM proof required')
    if datafile(llvm/'.antimony-a2-owner.json',dev)!={'plan':proof['plan'],'dest':str(llvm)}:
        raise ValueError('Verified native LLVM owner differs')
    overlay=root/'.antimony-source-overlay-43.json'
    plan_bytes=small(llvm.parent/'.antimony-a2-fresh-plan.json',dev)
    if hashlib.sha256(plan_bytes).hexdigest()!=proof['plan'] or hashlib.sha256(small(overlay,dev)).hexdigest()!=json.loads(plan_bytes).get('overlay_receipt_sha256'):
        raise ValueError('Fresh LLVM/source overlay receipt chain differs')
    return proof['plan'],digest(llvm/'.antimony-a2-fresh.json'),digest(overlay)

def offline_configs(rust,dev,record):
    helper=sibling('finalize_native_vendor')
    root=rust/'.cargo/config.toml';leaf=rust/'library/.cargo/config.toml';home=rust/'cargo-home/config.toml'
    if set(record)!={str(root),str(leaf),str(home)}:
        raise ValueError('Closure config set differs')
    metrics={'files':0,'hardlinked':0}
    canonical_root=helper.config(rust/'vendor')
    raw_root=helper.immutable_stdlib_read(root,dev,rust,metrics)
    raw_home=helper.immutable_stdlib_read(home,dev,rust,metrics)
    if raw_root!=canonical_root or hashlib.sha256(raw_root).hexdigest()!=record[str(root)]:
        raise ValueError('Root offline configuration differs')
    parsed=tomllib.loads(raw_home.decode())
    if (hashlib.sha256(raw_home).hexdigest()!=record[str(home)] or parsed.get('net')!={'offline':True}
        or parsed.get('source')!=tomllib.loads(raw_root.decode())['source']
        or TRIPLE in parsed.get('host',{})):
        raise ValueError('Sealed Cargo home configuration differs')
    raw_leaf=helper.immutable_stdlib_read(leaf,dev,rust,metrics)
    expected_leaf=helper.config(rust/'library/vendor',False)
    leaf_hash=hashlib.sha256(expected_leaf).hexdigest()
    if (record[str(leaf)] not in (leaf_hash,hashlib.sha256(raw_leaf).hexdigest())
        or not helper.equivalent_stdlib_config(raw_leaf,expected_leaf,rust/'library')):
        raise ValueError('Stdlib offline configuration differs')
    # Canonicalize only a validated semantically equivalent leaf config, so
    # bootstrap rewrites do not change the owned plan.
    return dict(record,**{str(leaf):leaf_hash})

def closure(src,rust,inter,dev,boot):
    control=inter/'.native-vendor-control';vendor=inter/'native-vendor'
    c=realdir(control,dev);v=realdir(vendor,dev)
    if datafile(control/'owner.json',dev)!={'map_sha256':MAP,'lock_sha256':LOCK,'device':dev,'vendor_inode':v.st_ino,'control_inode':c.st_ino}:raise ValueError('Vendor root identity mismatch')
    closure_path=control/f'closure-{boot}.json'
    helper=sibling('fresh_native_vendor_closure')
    if not os.path.lexists(closure_path):
        # Only fresh trees with a verified original baseline may reclose.
        if not os.path.lexists(control/helper.ORIGIN):raise ValueError('Fresh original closure absent')
        with contextlib.redirect_stdout(sys.stderr):
            helper.ensure(src.parent,Path(__file__).resolve().with_name('native-lock-manifest.json'),Path(__file__).resolve().with_name('native-vendor-artifacts.json'),boot)
    r=datafile(closure_path,dev)
    ptr,old=helper.origin(control,vendor,dev)
    origin_boot=helper.compare_revalidation(r,ptr,old,boot)
    if r['boot']!=boot or r['map_sha256']!=MAP or r['lock_sha256']!=LOCK or r['vendor']!=str(vendor) or r['packages']!=1623 or r['library_packages']!=31 or len(r['completion_receipts'])!=27:raise ValueError('Native vendor closure missing or differs')
    vlink=rust/'vendor'
    if not vlink.is_symlink() or os.readlink(vlink)!=str(vendor) or vlink.resolve()!=vendor:raise ValueError('Native vendor link mismatch')
    if set(r['completion_receipts'])!={str(i) for i in range(26)}|{'git'}:
        raise ValueError('Vendor closure profiles differ')
    for profile,h in r['completion_receipts'].items():
        if not re.fullmatch('[a-f0-9]{64}',h):
            raise ValueError('Vendor closure profile differs')
        if hashlib.sha256(small(control/('batch-'+profile)/f'complete-{origin_boot}.json',dev)).hexdigest()!=h:
            raise ValueError('Vendor completion receipt differs')
    hashes=offline_configs(rust,dev,r['config_hashes'])
    return dict({k:r[k] for k in ('map_sha256','lock_sha256','packages','library_packages','package_checksum_index_sha256','library_checksum_index_sha256')},config_hashes=hashes)

def render(src,mod):
    tpl=(src/'tools/rust/config.toml.template').read_text()
    text=string.Template(tpl).substitute(INSTALL_DIR=mod.RUST_TOOLCHAIN_OUT_DIR,LLVM_BIN=str(Path(mod.RUST_HOST_LLVM_INSTALL_DIR)/'bin'),PACKAGE_VERSION=mod.GetRustClangRevision(),CHANGELOG_SEEN='')
    if text.count('[build]')!=1:raise ValueError('Build config header differs')
    text=text.replace('[build]','[build]\nvendor = true\nsubmodules = false',1)
    v=tomllib.loads(text)
    if v['build']['vendor']!=True or v['build']['submodules']!=False or v['build']['locked-deps']!=True or v['llvm']['download-ci-llvm']!=False or v['rust']['download-rustc']!=False:raise ValueError('Guarded Rust config differs')
    if v['target'][TRIPLE]['llvm-config']!=str(Path(mod.RUST_HOST_LLVM_INSTALL_DIR)/'bin/llvm-config') or v['install']['prefix']!=mod.RUST_TOOLCHAIN_OUT_DIR:raise ValueError('Native Rust target or install config differs')
    return text.encode()

def setup(root,boot,phase):
    if str(root/'src')!=CHROMIUM or platform.machine()!='aarch64' or sys.platform!='linux':raise ValueError('Wrong native Rust host')
    src=root/'src';rust=src/'third_party/rust-src';inter=src/'third_party/rust-toolchain-intermediate';dev=inter.stat().st_dev
    for p in (src,rust,inter):realdir(p,dev)
    health(boot)
    for name,sha in SOURCES.items():
        if blob(small(src/name,dev))!=sha:raise ValueError('Unexpected pinned source '+name)
    if command(['git','-C',str(rust),'rev-parse','HEAD'])!=RUST_HEAD:raise ValueError('Rust prepared source head differs')
    if command(['git','-C',str(src),'rev-parse','HEAD'])!='320e043c27115e490236803d38a3bac84239eff5':raise ValueError('Chromium source head differs')
    llvm=inter/'llvm-host-install';realdir(llvm,dev)
    llvm_plan,llvm_receipt,overlay_receipt=verified_llvm(root,llvm,dev)
    llvm_bins={};resolved_hashes={}
    for n in ('llvm-config','clang','clang++','llvm-ar','ld.lld'):
        path=llvm/'bin'/n;llvm_bins[n]=verify_exec(path,llvm,resolved_hashes)
    version=command([str(llvm/'bin/llvm-config'),'--version'])
    if not version.startswith('24.'):raise ValueError('Native LLVM version differs')
    v=closure(src,rust,inter,dev,boot)
    # Import exact reviewed Chromium source without running its generic main or cleanup paths.
    clang_scripts=src/'tools/clang/scripts';rust_scripts=src/'tools/rust'
    sys.path.insert(0,str(clang_scripts));sys.path.insert(1,str(rust_scripts))
    spec=importlib.util.spec_from_file_location('guarded_chromium_rust_source',rust_scripts/'build_rust.py')
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    if mod.CHROMIUM_DIR!=str(src) or mod.RUST_SRC_DIR!=str(rust) or mod.RUST_TOOLCHAIN_OUT_DIR!=str(src/'third_party/rust-toolchain') or mod.RUST_HOST_LLVM_INSTALL_DIR!=str(llvm) or mod.RUST_REVISION!=RUST_BASE or mod.RustTargetTriple()!=TRIPLE or mod.BUILD_TARGETS!=TARGETS:raise ValueError('Source native contract differs')
    mod.VerifyStage0JsonHash()
    build=rust/'build';b=realdir(build,dev)
    cache=build/'cache';realdir(cache,dev);date=cache/'2026-09-29';realdir(date,dev)
    for name,(size,sha) in BETA.items():
        p=date/name
        if regular(p,dev).st_size!=size or digest(p)!=sha:raise ValueError('Stage0 archive differs')
    config=render(src,mod);config_path=rust/'config.toml'
    # Derive compiler environment without inheriting arbitrary caller flags or tokens.
    old_env=dict(os.environ)
    try:
        os.environ.clear()
        os.environ.update({k:v for k,v in old_env.items() if k in ('HOME','USER','LOGNAME','LANG','LC_ALL','LC_CTYPE','SHELL','TERM')})
        os.environ['PATH']=str(llvm/'bin')+':/usr/bin:/bin'
        x=mod.XPy(None,None,None,0) # Exact native 0039 path: system glibc/OpenSSL.
        incoming=dict(x.get_env())
    finally:
        os.environ.clear();os.environ.update(old_env)
    permitted={'HOME','USER','LOGNAME','LANG','LC_ALL','LC_CTYPE','SHELL','TERM','CFLAGS','CXXFLAGS','LDFLAGS','RUSTFLAGS_BOOTSTRAP','RUSTFLAGS_NOT_BOOTSTRAP','RUSTDOCFLAGS','AR','CC','CXX','LD','CARGO_HOME','GITHUB_ACTIONS'}
    env={k:v for k,v in incoming.items() if k in permitted}
    # Do not inherit arbitrary user/compiler flags; the exact reviewed XPy-generated native flags are enforced below.
    if env.get('CC')!=str(llvm/'bin/clang') or env.get('CXX')!=str(llvm/'bin/clang++') or env.get('CARGO_HOME')!=str(rust/'cargo-home'):raise ValueError('Native environment differs')
    if any('--sysroot' in env.get(k,'') for k in ('CFLAGS','CXXFLAGS','LDFLAGS','RUSTFLAGS_BOOTSTRAP','RUSTFLAGS_NOT_BOOTSTRAP')):raise ValueError('Unexpected native old sysroot')
    home=rust/'cargo-home-native-guarded'
    offline=sibling('finalize_native_vendor').config(rust/'vendor')
    env['CARGO_HOME']=str(home)
    env.update({'PATH':str(llvm/'bin')+':/usr/bin:/bin','CARGO_NET_OFFLINE':'true','PYTHONDONTWRITEBYTECODE':'1','GIT_CONFIG_GLOBAL':'/dev/null','GIT_CONFIG_NOSYSTEM':'1','GIT_TERMINAL_PROMPT':'0','LC_ALL':'C.UTF-8'})
    plan={'schema':'fresh-rust-b-v1','native_cargo_config_sha256':hashlib.sha256(offline).hexdigest(),'vendor_verifier_sha256':digest(Path(__file__).resolve().with_name('finalize_native_vendor.py')),'wrapper_sha256':digest(Path(__file__).resolve()),'native_vendor_closure':v,'source':SOURCES,'rust_head':RUST_HEAD,'llvm_plan':llvm_plan,'llvm_receipt_sha256':llvm_receipt,'overlay_receipt_sha256':overlay_receipt,'llvm_binaries':llvm_bins,'config_sha256':hashlib.sha256(config).hexdigest(),'build_inode':b.st_ino,'build_device':dev,'stage0_archives':BETA,'targets':TARGETS,'jobs':'native-default','host':TRIPLE,'compiler_env':{k:env[k] for k in sorted(env) if k not in ('HOME','USER','LOGNAME','LANG','LC_CTYPE','SHELL','TERM')}}
    plan_sha=hashlib.sha256(canonical(plan)).hexdigest()
    owner=inter/'.antimony-rust-b-owner.json'
    dest=Path(mod.RUST_TOOLCHAIN_OUT_DIR)
    if os.path.lexists(inter/'.antimony-rust-b-native-cargo-owner.json'):
        raise ValueError('Mixed legacy/fresh Rust plans preserved')
    if not os.path.lexists(owner):
        if phase!='configure':raise ValueError('Configure must run first')
        if set(p.name for p in build.iterdir())!={'cache'} or set(p.name for p in cache.iterdir())!={'2026-09-29'} or set(p.name for p in date.iterdir())!=set(BETA):raise ValueError('Existing unowned Rust build outputs preserved')
        if os.path.lexists(dest):raise ValueError('Existing Rust toolchain preserved')
        identical(config_path,config,dev)
        if os.path.lexists(home):
            realdir(home,dev)
            if set(p.name for p in home.iterdir())-{'config.toml'}:
                raise ValueError('Existing unowned native Cargo home preserved')
        else:home.mkdir(mode=0o755)
        put(home/'config.toml',offline,dev)
        put(owner,canonical(plan),dev)
    elif small(owner,dev)!=canonical(plan):raise ValueError('Existing B plan differs')
    realdir(home,dev)
    if not identical(home/'config.toml',offline,dev):raise ValueError('Missing exact native Cargo config')
    if phase=='configure':
        put(config_path,config,dev)
    elif not identical(config_path,config,dev):
        raise ValueError('Missing exact B config')
    health(boot)
    return rust,inter,dev,dest,mod,env,plan_sha

def xpy(rust,env,cmd,boot):
    health(boot)
    subprocess.run([sys.executable,'x.py']+cmd,cwd=rust,env=env,check=True)
    health(boot)

def validate_stage2(rust,env):
    path=rust/'build'/TRIPLE/'stage2'
    rustc=path/'bin/rustc';h=verify_exec(rustc,path)
    version=command([str(rustc),'--version','--verbose'],env=env)
    if 'release: 1.101.0' not in version or f'host: {TRIPLE}' not in version or 'LLVM version: 24.' not in version:raise ValueError('Stage2 rustc version/host differs')
    return h

def validate_install(dest,env,mod,plan_sha,dev):
    realdir(dest,dev)
    paths={}
    for n in ('rustc','cargo','rustdoc','rustfmt','clippy-driver','rust-analyzer'):
        paths[n]=verify_exec(dest/'bin'/n,dest)
    version=command([str(dest/'bin/rustc'),'--version','--verbose'],env=env)
    if 'release: 1.101.0' not in version or f'host: {TRIPLE}' not in version or 'LLVM version: 24.' not in version:raise ValueError('Installed Rust host/version differs')
    if not any(x in version for x in ('commit-hash: '+RUST_BASE,'commit-hash: '+RUST_HEAD)):raise ValueError('Installed Rust commit identity differs')
    command([str(dest/'bin/cargo'),'--version'],env=env)
    std=dest/'lib/rustlib'/TRIPLE/'lib'
    realdir(std,dev)
    if not any(p.is_file() for p in std.glob('libstd-*.rlib')):raise ValueError('Missing installed stdlib')
    if not (dest/'lib/rustlib/src/rust/library/Cargo.toml').is_file():raise ValueError('Missing installed Rust source')
    stamp=dest/Path(mod.VERSION_SRC_PATH).name
    data=(mod.MakeVersionStamp(RUST_BASE,False,False)+'\n').encode()
    if not identical(stamp,data,dev):raise ValueError('Missing exact Chromium Rust stamp')
    owner=dest/'.antimony-rust-b-owner.json'
    if datafile(owner,dev)!={'plan':plan_sha,'final':mod.RUST_TOOLCHAIN_OUT_DIR}:raise ValueError('Installed output owner differs')
    return {'plan':plan_sha,'binaries':paths,'version':version,'version_stamp_sha256':digest(stamp)}

def main(root,boot,phase):
    if phase not in ('configure','build','install'):raise ValueError('Invalid Rust B phase')
    rust,inter,dev,dest,mod,env,plan=setup(root,boot,phase)
    print(f'stage=native-rust-b-{phase}-start plan={plan} jobs=native-default',flush=True)
    if phase=='configure':
        openssl=command(['/usr/bin/pkg-config','--modversion','openssl'],env=env)
        if not openssl:raise ValueError('Native OpenSSL metadata missing')
        print('stage=native-rust-b-system-openssl version='+openssl,flush=True)
        openssl_crate=inter/'native-vendor/openssl-sys-0.9.117'
        checks=datafile(openssl_crate/'.cargo-checksum.json',dev)
        parser=small(openssl_crate/'build/main.rs',dev)
        if hashlib.sha256(parser).hexdigest()!=checks['files'].get('build/main.rs'):
            raise ValueError('Pinned OpenSSL crate parser differs')
        lines=parser.decode().splitlines()
        matches=[(i+1,line.strip()) for i,line in enumerate(lines) if re.search(r'version_error|version >=|version <|unsupported|0x4[_0-9a-fA-F]+',line)]
        for i,line in matches[:40]:print(f'stage=native-rust-openssl-version-rule line={i} {line}')
        print('stage=native-rust-b-configured plan='+plan,flush=True)
        return
    args=['--build',TRIPLE,'--stage','2']
    receipt=inter/'.antimony-rust-b-build-complete.json'
    if phase=='build':
        if os.path.lexists(receipt):
            if datafile(receipt,dev)!={'plan':plan,'stage2_rustc_sha256':validate_stage2(rust,env)}:
                raise ValueError('Existing Rust build receipt differs')
            print('stage=native-rust-b-build-reused plan='+plan,flush=True)
            return
        if os.path.lexists(dest):raise ValueError('Existing final Rust toolchain preserved')
        xpy(rust,env,['build']+args+TARGETS,boot)
        h=validate_stage2(rust,env)
        put(receipt,canonical({'plan':plan,'stage2_rustc_sha256':h}),dev)
        print('stage=native-rust-b-build-verified plan='+plan+' stage2_rustc_sha256='+h,flush=True)
        return
    if datafile(receipt,dev)!={'plan':plan,'stage2_rustc_sha256':validate_stage2(rust,env)}:raise ValueError('Verified Rust stage2 build receipt differs')
    if not os.path.lexists(dest):
        stage=Path(tempfile.mkdtemp(prefix='.antimony-rust-b-install-',dir=inter));realdir(stage,dev)
        install_env=dict(env,DESTDIR=str(stage))
        xpy(rust,install_env,['install']+args,boot)
        placed=stage/str(dest).lstrip('/')
        realdir(placed,dev)
        stamp=placed/Path(mod.VERSION_SRC_PATH).name
        put(stamp,(mod.MakeVersionStamp(RUST_BASE,False,False)+'\n').encode(),dev)
        put(placed/'.antimony-rust-b-owner.json',canonical({'plan':plan,'final':str(dest)}),dev)
        validated=validate_install(placed,env,mod,plan,dev)
        health(boot)
        if ctypes.CDLL(None,use_errno=True).renameat2(-100,os.fsencode(placed),-100,os.fsencode(dest),1)!=0:
            err=ctypes.get_errno();raise OSError(err,os.strerror(err))
    validated=validate_install(dest,env,mod,plan,dev)
    health(boot);put(inter/'.antimony-rust-b-install-complete.json',canonical(validated),dev)
    print('stage=native-rust-b-install-verified '+json.dumps(validated,sort_keys=True),flush=True)
if __name__=='__main__':
    main(Path(sys.argv[1]),sys.argv[2],sys.argv[3])
