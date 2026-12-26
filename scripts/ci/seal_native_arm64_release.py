#!/usr/bin/env python3
"""Verify and seal only the native ARM64 release inputs, no checkout repair."""
import hashlib,json,os,stat,subprocess,sys,re
from pathlib import Path

ROOT=Path('/srv/chromium-ci/chromium-build/src')
PIN='320e043c27115e490236803d38a3bac84239eff5'
A2='1690ea08b4f8072e03ebe18ff85055ea7979c9189a879fcf8a94e621af6aaf5c'
B='31e71b12791ae88880c9eceb9409bfc94b779cd780e0a7e939c73504f88588f5'
XML2='e26f5309bb55380cb70d53f1c2a6d5982f81cd1b1904ff17146ca2edd47a9c0d'
ARM='aarch64-unknown-linux-gnu'
CD='d3e5b022b9fb874570ec4e246bbe2c72762f8e4496a2d067da7f3584a74a2a46'
B_BUILD_BOOT='371184c5-8d60-4a26-ad83-a1d43bd74c15'
CD_INSTALL_BOOT='11e10278-b2e8-454b-ad75-331d7b319ac4'
BOOT=Path('/proc/sys/kernel/random/boot_id')
ERRORS=Path('/sys/fs/ext4/mmcblk0p1/errors_count')
TOOLS={'gn':'buildtools/linux64/gn','node':'third_party/node/linux/node-linux-x64/bin/node','gperf':'third_party/gperf/cipd/bin/gperf','tsc':'third_party/typescript/linux-amd64/src/lib/tsc'}
FILES={'DEPS':'28fd564cb21d0747a8b448ce59fb72045f32912d','chrome/VERSION':'0dba45350f241a0dad2296459a5b116fba3c7cbf'}
LIMIT=64*1024**2

def health(boot):
    if BOOT.read_text().strip()!=boot or ERRORS.read_text().strip()!='0':raise ValueError('Host or ext4 state changed')

def canonical(d):return json.dumps(d,sort_keys=True,separators=(',',':')).encode()
def sha(data):return hashlib.sha256(data).hexdigest()
def gitblob(data):return hashlib.sha1(f'blob {len(data)}\0'.encode()+data).hexdigest()

def owned_dir(p,dev):
    s=p.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_dev!=dev or s.st_uid!=os.getuid() or p.resolve()!=p:raise ValueError('Unexpected owned directory '+str(p))

def regular(p,dev=None,limit=None):
    s=p.lstat()
    if not stat.S_ISREG(s.st_mode) or p.resolve()!=p or (dev is not None and (s.st_dev!=dev or s.st_uid!=os.getuid())) or (limit is not None and s.st_size>limit):raise ValueError('Unexpected regular file '+str(p))
    return s

def read(p,dev,limit=LIMIT):
    regular(p,dev,limit);return p.read_bytes()
def jread(p,dev):return json.loads(read(p,dev,2*1024**2))

def digest(p,dev=None):
    regular(p,dev)
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def elf(p,root=None,dev=None,execute=False):
    q=p.resolve()
    if root is not None and not q.is_relative_to(root):raise ValueError('Unexpected ELF location '+str(p))
    regular(q,dev)
    if execute and not os.access(q,os.X_OK):raise ValueError('Not executable '+str(p))
    with q.open('rb') as f:h=f.read(20)
    if len(h)<20 or h[:6]!=b'\x7fELF\x02\x01' or int.from_bytes(h[18:20],'little')!=183:raise ValueError('Non ARM64 ELF '+str(p))
    return digest(q,dev)

def command(args,cwd=None):
    return subprocess.check_output(args,cwd=cwd,text=True,timeout=30).strip()

def verify_toolchain(src,boot):
    inter=src/'third_party/rust-toolchain-intermediate';dev=inter.stat().st_dev
    if os.path.lexists(inter/'llvm-host-install/.antimony-a2-fresh.json'):
        import importlib.util
        spec=importlib.util.spec_from_file_location('fresh_native_arm64_seal',Path(__file__).resolve().with_name('fresh_native_arm64_seal.py'))
        mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
        return mod.verify_toolchain(src,boot)
    llvm=inter/'llvm-host-install';rust=src/'third_party/rust-toolchain';cd=inter/'native-cd'
    for p in (src,inter,llvm,rust,cd):owned_dir(p,dev)
    health(boot)
    helper=Path(__file__).resolve().with_name('verify_native_llvm_receipt.py')
    subprocess.run([sys.executable,'-I','-B',str(helper),str(llvm)],check=True)
    digests={}
    xml=jread(llvm/'.antimony-native-libxml2-link.json',dev)
    if xml.get('a2_plan')!=A2 or xml.get('rust_b_plan')!=B or xml.get('sha256')!=XML2 or digest(llvm/'lib/libxml2.a',dev)!=XML2:
        raise ValueError('Native libxml2 repair receipt differs')
    b=jread(inter/'.antimony-rust-b-install-complete.json',dev)
    if b['plan']!=B or jread(rust/'.antimony-rust-b-owner.json',dev)!={'plan':B,'final':str(rust)} or digest(rust/'VERSION',dev)!=b['version_stamp_sha256']:
        raise ValueError('Rust B receipt differs')
    for n,h in b['binaries'].items():
        if n not in ('rustc','cargo','rustdoc','rustfmt','clippy-driver','rust-analyzer') or elf(rust/'bin'/n,rust,dev,True)!=h:raise ValueError('Rust binary differs')
        digests['rust/'+n]=h
    if not {'rust/rustc','rust/cargo','rust/rustfmt','rust/clippy-driver','rust/rustdoc','rust/rust-analyzer'}<=set(digests):raise ValueError('Rust toolchain incomplete')
    rb=jread(inter/'.antimony-rust-b-native-cargo-owner.json',dev)
    if sha(canonical(rb))!=B:raise ValueError('Rust B configured plan differs')
    current=jread(inter/'.native-vendor-control'/f'closure-{boot}.json',dev)
    old=rb['native_vendor_closure']
    keys=('map_sha256','lock_sha256','packages','library_packages','package_checksum_index_sha256','library_checksum_index_sha256')
    if current.get('boot')!=boot or current.get('packages')!=1623 or current.get('library_packages')!=31 or any(current.get(k)!=old.get(k) for k in keys):raise ValueError('Current-boot vendor closure differs')
    rust_src=src/'third_party/rust-src'
    for cfg in (rust_src/'.cargo/config.toml',rust_src/'cargo-home/config.toml'):
        if current['config_hashes'][str(cfg)]!=old['config_hashes'][str(cfg)] or digest(cfg,dev)!=current['config_hashes'][str(cfg)]:raise ValueError('Canonical offline config differs')
    leaf=rust_src/'library/.cargo/config.toml'
    if current['config_hashes'][str(leaf)] not in (old['config_hashes'][str(leaf)],'77e9219c27274120197571fd165cbe4121963b5ad3bc0b20b383c86ef0ce6c2b') or digest(leaf,dev)!=current['config_hashes'][str(leaf)]:raise ValueError('Verified stdlib leaf config differs')
    # Preserve the stable compiler receipt plus its actual execution profile.
    bprof=inter/f'.antimony-rust-b-host-parallel-{B_BUILD_BOOT}.json'
    bdone=inter/f'.antimony-rust-b-host-parallel-complete-{B_BUILD_BOOT}.json'
    bp=jread(bprof,dev);bc=jread(bdone,dev)
    if bp.get('plan')!=B or bp.get('boot')!=B_BUILD_BOOT or bp.get('scheduling')!='native-default' or bc!={'plan':B,'profile_sha256':digest(bprof,dev),'stage2_rustc_sha256':b['binaries']['rustc']}:raise ValueError('Rust B actual execution receipt differs')
    for n,h in rb['llvm_binaries'].items():
        if elf(llvm/'bin'/n,llvm,dev,True)!=h:raise ValueError('Native LLVM binary changed')
    for n in ('clang','clang++','ld.lld','llvm-ar','llvm-nm','llvm-objcopy','llvm-strip','llvm-config'):
        digests['llvm/'+n]=elf(llvm/'bin'/n,llvm,dev,True)
    cr=jread(cd/'crubit-install-receipt.json',dev);bg=jread(cd/'bindgen-install-receipt.json',dev)
    if cr['plan']!=CD or cr['plan']!=bg['plan'] or set(cr['binaries'])!={'cc_bindings_from_rs','rs_bindings_from_cc'}:raise ValueError('C/D plan differs')
    crprof=cd/f'crubit-native-link-profile-{B_BUILD_BOOT}.json'
    crdone=cd/f'crubit-native-link-complete-{B_BUILD_BOOT}.json'
    cp=jread(crprof,dev);cc=jread(crdone,dev)
    if cp.get('plan')!=CD or cp.get('boot')!=B_BUILD_BOOT or cp.get('libc')!='glibc 2.44' or cc!={'plan':CD,'profile_sha256':digest(crprof,dev),'binaries':cr['binaries']}:raise ValueError('Crubit host-link execution receipt differs')
    crp=cd/f'crubit-independent-promotion-{CD_INSTALL_BOOT}.json'
    bgp=cd/f'bindgen-independent-promotion-{CD_INSTALL_BOOT}.json'
    ci=jread(crp,dev);bi=jread(bgp,dev)
    if ci.get('plan')!=CD or ci.get('binaries')!=cr['binaries'] or ci.get('install_receipt_sha256')!=digest(cd/'crubit-install-receipt.json',dev):raise ValueError('Crubit independent install evidence differs')
    if bi.get('plan')!=CD or bi.get('bindgen')!=bg['bindgen'] or bi.get('install_receipt_sha256')!=digest(cd/'bindgen-install-receipt.json',dev):raise ValueError('Bindgen independent install evidence differs')
    for n,h in cr['binaries'].items():
        if elf(rust/'bin'/n,rust,dev,True)!=h:raise ValueError('Crubit binary differs')
        digests['rust/'+n]=h
    if elf(rust/'bin/bindgen',rust,dev,True)!=bg['bindgen']:raise ValueError('Bindgen differs')
    digests['rust/bindgen']=bg['bindgen']
    for n,v in bg['libclang'].items():
        if not re.fullmatch(r'libclang\.so(?:\.\d+)*(?:git)?',n):raise ValueError('Bad libclang receipt name')
        p=rust/'lib'/n
        if isinstance(v,dict):
            if not p.is_symlink() or os.readlink(p)!=v['symlink'] or not p.resolve().is_relative_to(rust/'lib'):raise ValueError('libclang symlink differs')
        elif elf(p,rust,dev)!=v:raise ValueError('libclang archive differs')
    if not bg['libclang']:raise ValueError('libclang missing')
    support=rust/'lib/third_party/crubit'
    orig=inter/'crubit'
    if command(['git','-C',str(orig),'rev-parse','HEAD'])!='6cdbd6b427cbaf539e32c84d8df42a4830981304':raise ValueError('Crubit source differs')
    rows={}
    for line in command(['git','-C',str(orig),'ls-tree','-r','HEAD','--','BUILD.gn','LICENSE','crubit.gni','support']).splitlines():
        meta,name=line.split('\t',1);mode,kind,value=meta.split()
        if kind!='blob' or mode not in ('100644','100755') or any(t in ('','.','..','.git') for t in name.split('/')):raise ValueError('Unexpected support source')
        f=support/name;raw=read(f,dev)
        if gitblob(raw)!=value or stat.S_IMODE(f.stat().st_mode)!=int(mode[-3:],8):raise ValueError('Crubit support differs '+name)
        rows[name]=(int(mode[-3:],8),value)
    actual=set()
    for directory,dirs,names in os.walk(support,followlinks=False):
        for n in dirs:owned_dir(Path(directory)/n,dev)
        for n in names:
            f=Path(directory)/n;regular(f,dev);actual.add(f.relative_to(support).as_posix())
    if actual!=set(rows) or sha(canonical(rows))!=cr['support_sha256']:raise ValueError('Crubit support receipt or inventory differs')
    res=jread(llvm/'.antimony-clang-resource-arm64.json',dev)
    if res['archive_sha256']!='4312432fd57f94766b62264161ec4afabeaca066fc812cf038efa88c154ef4da' or res['target']!=ARM or res['native_builtins_sha256']!='b78d411c931fc3e09e41f9b03a3f699bacbbcbed010a077ae07aa7134ba45fcd':
        raise ValueError('ARM64 Clang resources receipt differs')
    origin=llvm/'.antimony-native-crt-resource-origin.json'
    o=jread(origin,dev)
    crt={f'lib/{ARM}/clang_rt.crtbegin.o':'1821f05c47c18f827f0556693398ce436862223d53dfecda4b1c031cad914533',f'lib/{ARM}/clang_rt.crtend.o':'568ad502edce938d0591fec7cbb02d3795ab9e9c31cd19ebceeeab56fe5bc077'}
    if o.get('plan')!=A2 or o.get('boot')!=CD_INSTALL_BOOT or o.get('archive_sha256')!=res['archive_sha256'] or o.get('resources')!=res['resources'] or set(o.get('native_crt',{}))!=set(crt):raise ValueError('Native CRT origin receipt differs')
    for rel,h in crt.items():
        v=o['native_crt'][rel]
        if v.get('sha256')!=h or res['resources'].get(rel)!=h or not re.fullmatch('[a-f0-9]{64}',v.get('official_sha256','')) or not isinstance(v.get('build_outputs'),list) or not v['build_outputs']:raise ValueError('Exact native CRT provenance differs')
    if digest(llvm/'.antimony-clang-resource-arm64.json',dev)!='93c46f9a368135e58b55b6be8ac3974696720924765bb30c768d1054981fb976' or len(res['resources'])!=15:raise ValueError('Exact resource handoff receipt differs')
    if 'share/cfi_ignorelist.txt' not in res['resources']:raise ValueError('CFI resource absent')
    for rel,h in res['resources'].items():
        if any(x in ('','.','..','.git') for x in rel.split('/')) or not rel.startswith(('share/',f'lib/{ARM}/')) or digest(llvm/'lib/clang/24'/rel,dev)!=h:raise ValueError('ARM resource differs')
    fmt=jread(llvm/'.antimony-native-clang-format.json',dev)
    path=src/'buildtools/linux64-format/clang-format'
    if fmt['plan']!=A2 or fmt['target']!=str(path) or fmt['sha256']!='a502617f6aeb8996c52341e2c74b406acb4012e1c6860a3f35e0170b96c2845d' or elf(path,src,dev,True)!=fmt['sha256']:raise ValueError('Clang-format differs')
    digests['clang-format']=fmt['sha256']
    for name,path in TOOLS.items():
        p=src/path
        # Prior approved native node/gperf may resolve to exact system executables.
        system=Path('/usr/bin')/name
        q=p.resolve()
        if not q.is_relative_to(src) and (name not in ('node','gperf') or q!=system.resolve()):raise ValueError('Host tool location differs '+name)
        digests['host/'+name]=elf(p,None,None,True)
    sysroot=src/'build/linux/debian_bullseye_arm64-sysroot'
    owned_dir(sysroot,dev)
    libc_candidates=[sysroot/'lib/aarch64-linux-gnu/libc.so.6',sysroot/'usr/lib/aarch64-linux-gnu/libc.so.6']
    libc=next((p for p in libc_candidates if p.is_file()),None)
    if libc is None:raise ValueError('Browser ARM64 sysroot libc missing')
    digests['browser-sysroot/libc']=elf(libc,sysroot,dev)
    for name,want in FILES.items():
        raw=read(src/name,dev)
        if gitblob(raw)!=want:raise ValueError('Expected source pin differs '+name)
    if command(['git','rev-parse','HEAD'],cwd=src)!=PIN:raise ValueError('Chromium HEAD differs')
    for path,marker in [('build/util/LASTCHANGE',PIN),('gpu/config/gpu_lists_version.h',PIN),('skia/ext/skia_commit_hash.h','9512aca3e71f1f5b9d8148e3936b43e7213d3c91')]:
        raw=read(src/path,dev)
        if marker.encode() not in raw:raise ValueError('Generated metadata differs '+path)
        digests['metadata/'+path]=sha(raw)
    stamp=read(src/'build/util/LASTCHANGE.committime',dev).decode().strip()
    if not re.fullmatch('[0-9]{9,12}',stamp):raise ValueError('Invalid LASTCHANGE committime')
    digests['metadata/lastchange-committime']=sha(stamp.encode())
    health(boot)
    receipts={p.name:digest(p,dev) for p in [inter/'.antimony-rust-b-install-complete.json',cd/'crubit-install-receipt.json',cd/'bindgen-install-receipt.json',llvm/'.antimony-clang-resource-arm64.json',llvm/'.antimony-native-clang-format.json',llvm/'.antimony-native-libxml2-link.json',bprof,bdone,crprof,crdone,crp,bgp,origin]}
    return {'pin':PIN,'overlay':'499a4c36f2d7f6984b7dab568d1bfc47448907a9','rust_plan':B,'toolchain_receipts':receipts,'hashes':digests}

if __name__=='__main__':
    src=Path(sys.argv[1]);boot=sys.argv[2]
    if src!=ROOT or src.resolve()!=src:raise ValueError('Wrong source root')
    print(canonical(verify_toolchain(src,boot)).decode())
