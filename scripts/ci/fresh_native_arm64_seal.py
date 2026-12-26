#!/usr/bin/env python3
"""Seal the fresh native ARM64 release inputs and preserve legacy seals separately."""
import hashlib,importlib.util,json,os,stat,subprocess,sys,re
from pathlib import Path

ROOT=Path('/srv/chromium-ci/chromium-build/src')
PIN='320e043c27115e490236803d38a3bac84239eff5'
ARM='aarch64-unknown-linux-gnu'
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

def sibling(name):
    spec=importlib.util.spec_from_file_location(name,Path(__file__).resolve().with_name(name+'.py'))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module

def verify_toolchain(src,boot):
    if src!=ROOT or src.resolve()!=src:raise ValueError('Wrong source root')
    inter=src/'third_party/rust-toolchain-intermediate';dev=inter.stat().st_dev
    llvm=inter/'llvm-host-install';rust=src/'third_party/rust-toolchain';cd=inter/'native-cd'
    for p in (src,inter,llvm,rust,cd):owned_dir(p,dev)
    health(boot)
    proof=sibling('verify_native_llvm_receipt').verify(llvm)
    if proof.get('schema')!=1:raise ValueError('Fresh LLVM proof required')
    a2=proof['plan'];digests={}
    b=jread(inter/'.antimony-rust-b-install-complete.json',dev);rb=jread(inter/'.antimony-rust-b-owner.json',dev)
    if rb.get('schema')!='fresh-rust-b-v1' or sha(canonical(rb))!=b.get('plan') or rb.get('llvm_plan')!=a2 or rb.get('llvm_receipt_sha256')!=digest(llvm/'.antimony-a2-fresh.json',dev):
        raise ValueError('Fresh Rust B receipt differs')
    if jread(rust/'.antimony-rust-b-owner.json',dev)!={'plan':b['plan'],'final':str(rust)} or digest(rust/'VERSION',dev)!=b['version_stamp_sha256']:
        raise ValueError('Fresh Rust installed owner or stamp differs')
    if set(b['binaries'])!={'rustc','cargo','rustfmt','clippy-driver','rustdoc','rust-analyzer'}:
        raise ValueError('Native Rust binary set differs')
    for n,h in b['binaries'].items():
        if elf(rust/'bin'/n,rust,dev,True)!=h:raise ValueError('Fresh Rust binary differs')
        digests['rust/'+n]=h
    bhelper=sibling('fresh_native_rust_b')
    rust_src=src/'third_party/rust-src'
    current=bhelper.closure(src,rust_src,inter,dev,boot)
    if current!=rb['native_vendor_closure']:raise ValueError('Fresh Rust vendor closure differs')
    if digest(rust_src/'cargo-home-native-guarded/config.toml',dev)!=rb['native_cargo_config_sha256']:
        raise ValueError('Fresh Rust native Cargo configuration differs')
    stage2=inter/'.antimony-rust-b-build-complete.json'
    br=jread(stage2,dev)
    if br.get('plan')!=b['plan'] or br.get('stage2_rustc_sha256')!=b['binaries']['rustc'] or elf(rust_src/'build'/ARM/'stage2/bin/rustc',rust_src,dev,True)!=br['stage2_rustc_sha256']:
        raise ValueError('Fresh Rust stage2 receipt differs')
    for n,h in rb['llvm_binaries'].items():
        if elf(llvm/'bin'/n,llvm,dev,True)!=h:raise ValueError('Native LLVM binary changed')
    for n in ('clang','clang++','ld.lld','llvm-ar','llvm-nm','llvm-objcopy','llvm-strip','llvm-config'):
        digests['llvm/'+n]=elf(llvm/'bin'/n,llvm,dev,True)
    cdp=jread(cd/'fresh-plan.json',dev);cdplan=sha(canonical(cdp))
    if (cdp.get('schema')!='fresh-native-cd-v1' or cdp.get('llvm_plan')!=a2 or cdp.get('llvm_receipt_sha256')!=digest(llvm/'.antimony-a2-fresh.json',dev)
        or cdp.get('rust_b')!=b['plan'] or cdp.get('rust_b_receipt_sha256')!=digest(inter/'.antimony-rust-b-install-complete.json',dev)
        or cdp.get('rust_b_binaries')!=b['binaries'] or cdp.get('xml2_sha256')!=proof['libxml2']['sha256']):
        raise ValueError('Fresh C/D dependency receipt differs')
    owner=jread(cd/'.antimony-cd-owner.json',dev)
    if owner!={'plan':cdplan,'lane':'native-cd','inode':cd.stat().st_ino,'device':dev}:
        raise ValueError('Fresh C/D owner differs')
    cdhelper=sibling('fresh_native_rust_cd')
    _,driver_sha=cdhelper.rust_driver(rust,dev)
    if driver_sha!=cdp['rust_driver_sha256']:raise ValueError('Native Rust driver differs')
    cr=jread(cd/'crubit-install-receipt.json',dev);bg=jread(cd/'bindgen-install-receipt.json',dev)
    if cr.get('plan')!=cdplan or bg.get('plan')!=cdplan or set(cr['binaries'])!={'cc_bindings_from_rs','rs_bindings_from_cc'}:
        raise ValueError('Fresh Crubit/Bindgen install receipts differ')
    link=cdhelper.verify_crubit_link(cd,dev,cdplan,cr['binaries'])
    if jread(cd/'crubit-build-receipt.json',dev)!={'plan':cdplan,'binaries':cr['binaries']} or jread(cd/'bindgen-build-receipt.json',dev)!={'plan':cdplan,'bindgen':bg['bindgen']}:
        raise ValueError('Fresh auxiliary build receipt differs')
    link_profile=cd/f"crubit-native-link-profile-{link['boot']}.json"
    lp=jread(link_profile,dev)
    if any(lp.get(k)!=v for k,v in {'driver_sha256':driver_sha,'xml2_sha256':cdp['xml2_sha256'],'libc':cdp['native_libc']}.items()):
        raise ValueError('Crubit actual native-link inputs differ')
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
    if {p.name for p in (rust/'lib').glob('libclang.so*')}!=set(bg['libclang']):
        raise ValueError('Unexpected installed libclang inventory')
    res=sibling('fresh_native_arm64_clang_resources').verify(src,boot)
    fmt=jread(llvm/'.antimony-native-clang-format.json',dev)
    path=src/'buildtools/linux64-format/clang-format'
    if fmt.get('plan')!=a2 or fmt.get('target')!=str(path) or not fmt.get('version','').startswith('clang-format version 24.') or elf(path,src,dev,True)!=fmt.get('sha256'):
        raise ValueError('Fresh clang-format differs')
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
    stage_tree=sibling('fresh_staged_tree')
    if os.path.lexists(src.parent/'.antimony-fresh-checkout.json'):
        stage_tree.receipt(sysroot,{'sha256':'278c36fe3a785d7f89fbe3f46956899a3bd49fe665f68dc667d6f626a951fcd6','generation':'1792192630237696','archive_bytes':18015920},40646,378385280)
        initial=src/'third_party/llvm-build/Release+Asserts/lib/clang/24'
        stage_tree.receipt(initial,{'sha256':'4312432fd57f94766b62264161ec4afabeaca066fc812cf038efa88c154ef4da','generation':'1793384402930380','archive_bytes':58862184},200,24*1024**2)
        digests['browser-sysroot/stage-receipt']=digest(sysroot/stage_tree.RECEIPT,dev)
        digests['initial-clang/stage-receipt']=digest(initial/stage_tree.RECEIPT,dev)
        digests['fresh-gclient/receipt']=digest(src.parent/'.antimony-fresh-gclient.json',dev)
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
    overlay=src.parent/'.antimony-source-overlay-43.json'
    if digest(overlay,dev)!=rb.get('overlay_receipt_sha256'):raise ValueError('Fresh source overlay receipt changed')
    overlay_record=jread(overlay,dev)
    if overlay_record.get('overlay')!='4d3c2fd302469c3e7a99d70e4e6a927f91caf7c1':raise ValueError('Fresh overlay tree differs')
    rows=[overlay,llvm/'.antimony-a2-fresh.json',inter/'.antimony-rust-b-install-complete.json',stage2,
          cd/'fresh-plan.json',cd/'crubit-install-receipt.json',cd/'bindgen-install-receipt.json',
          cd/'crubit-fresh-link.json',link_profile,cd/f"crubit-native-link-complete-{link['boot']}.json",
          llvm/'.antimony-clang-resource-arm64.json',llvm/'.antimony-native-crt-resource-origin.json',
          llvm/'.antimony-native-clang-format.json']
    receipts={p.name:digest(p,dev) for p in rows}
    seal={'schema':'fresh-native-seal-v1','pin':PIN,'overlay':overlay_record['overlay'],'rust_plan':b['plan'],'toolchain_receipts':receipts,'hashes':digests}
    if os.path.lexists(src/'third_party/llvm-libclang/.antimony-metagen-fresh.json'):
        seal['toolchain_receipts']['metagen']=sibling('fresh_metagen_native_libclang').verify(src,seal)
    return seal

if __name__=='__main__':
    print(canonical(verify_toolchain(Path(sys.argv[1]),sys.argv[2])).decode())
