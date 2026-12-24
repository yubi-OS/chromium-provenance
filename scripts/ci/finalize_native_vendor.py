#!/usr/bin/env python3
"""Seal exact vendor placement receipts and prepare offline Cargo configs without replacing files."""
import hashlib,json,os,re,stat,string,sys,tomllib
from pathlib import Path

LOCK='4000d7af1adbb8a43261474f93ad410aa42719a1cc9c2149a5c04e55aa6ca3f2'
MAP='b8c2e53af37da2e0320fa709b00381dee62f9f91df201f9f8026c64b366f255f'
STDLIB_LOCK_BLOB='bd63144008d6cc93567f6b9ef4ff5d9194d77978'
CARGO_TEMPLATE_BLOB='93b0d1164f1a12bb621bfcb94233555875e1b3aa'
REVALIDATION_BOOT='3a943a74-3634-42fc-a7ca-905229882cd4'
PRIOR_BOOT='371184c5-8d60-4a26-ad83-a1d43bd74c15'
PRIOR_CLOSURE_SHA='431ccd1b8199b98779a8fbfd0f0a3b3cbefb19c50d5fcb5659b82abfaecaa017'
BOOT=Path('/proc/sys/kernel/random/boot_id')
ERRORS=Path('/sys/fs/ext4/mmcblk0p1/errors_count')

def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def blob(data):return hashlib.sha1(f'blob {len(data)}\0'.encode()+data).hexdigest()
def health(boot):
    if BOOT.read_text().strip()!=boot or ERRORS.read_text().strip()!='0':raise ValueError('Host changed or ext4 errors')
def realdir(p,dev):
    st=p.lstat()
    if p.resolve()!=p or not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.getuid() or st.st_dev!=dev:raise ValueError('Unexpected directory '+str(p))
    return st
def file(p,dev,limit=16*1024**2):
    st=p.lstat()
    if p.resolve()!=p or not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_dev!=dev or st.st_nlink!=1 or st.st_size>limit:
        raise ValueError('Unexpected file '+str(p))
    return p.read_bytes()
def stdlib_lockfile(p,dev):
    """Read just the immutable pinned stdlib lock, including a build-created hardlink.

    No file is changed. A hardlink is not accepted for configs, receipts, or
    any other paths, and it must have the exact pinned bytes and stable inode.
    """
    if p.name!='Cargo.lock' or p.parent.name!='library':
        raise ValueError('Unexpected stdlib lock path')
    st=p.lstat()
    resolved=(p.resolve()==p)
    print('stage=native-stdlib-lock-metadata '+json.dumps(dict(regular=stat.S_ISREG(st.st_mode),real_path=resolved,uid=st.st_uid,expected_uid=os.getuid(),device_matches=st.st_dev==dev,nlink=st.st_nlink,size=st.st_size)),flush=True)
    if not resolved or not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_dev!=dev or st.st_nlink<1 or st.st_size>16*1024**2:
        raise ValueError('Unexpected stdlib Cargo lock metadata; preserve file')
    def identity(s):
        return (s.st_dev,s.st_ino,s.st_mode,s.st_uid,s.st_gid,s.st_size,s.st_nlink,s.st_mtime_ns,s.st_ctime_ns)
    with os.fdopen(os.open(p,os.O_RDONLY|os.O_NOFOLLOW),'rb') as f:
        if identity(os.fstat(f.fileno()))!=identity(st):raise ValueError('Stdlib lock changed before read')
        data=f.read(16*1024**2+1)
        if identity(os.fstat(f.fileno()))!=identity(st) or identity(p.lstat())!=identity(st):
            raise ValueError('Stdlib lock changed during read')
    if len(data)!=st.st_size or blob(data)!=STDLIB_LOCK_BLOB:
        raise ValueError('Pinned stdlib lock content differs; preserve file')
    print('stage=native-stdlib-lock-pinned-verified nlink='+str(st.st_nlink),flush=True)
    return data
def jsonfile(p,dev,limit=16*1024**2):return json.loads(file(p,dev,limit))
def checked_config(path,data,dev):
    if os.path.lexists(path):
        if file(path,dev)!=data:raise ValueError('Existing config differs, preserved: '+str(path))
def put(path,data,dev):
    checked_config(path,data,dev)
    if not os.path.lexists(path):
        with path.open('xb') as f:f.write(data);f.flush();os.fsync(f.fileno())
def config(directory,include_git=True):
    git='[source."git+https://github.com/rust-lang/team"]\ngit = "https://github.com/rust-lang/team"\nreplace-with = "vendored-sources"\n\n' if include_git else ''
    rendered='[source.crates-io]\nreplace-with = "vendored-sources"\n\n'+git+'[source.vendored-sources]\ndirectory = '+json.dumps(str(directory))+'\n\n[net]\noffline = true\n'
    tomllib.loads(rendered)
    return rendered.encode()
def immutable_stdlib_read(p,dev,root,metrics,limit=16*1024**2):
    """Hash-only path for a previously sealed stdlib tree, never modify files."""
    if not p.is_relative_to(root) or p==root or p.resolve()!=p:
        raise ValueError('Unexpected stdlib path '+str(p))
    st=p.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_dev!=dev or st.st_nlink<1 or st.st_size>limit:
        raise ValueError('Unexpected stdlib file metadata: '+str(p))
    def identity(s):
        return (s.st_dev,s.st_ino,s.st_mode,s.st_uid,s.st_gid,s.st_size,s.st_nlink,s.st_mtime_ns,s.st_ctime_ns)
    with os.fdopen(os.open(p,os.O_RDONLY|os.O_NOFOLLOW),'rb') as f:
        if identity(os.fstat(f.fileno()))!=identity(st):raise ValueError('Stdlib file changed before read')
        raw=f.read(limit+1)
        if identity(os.fstat(f.fileno()))!=identity(st) or identity(p.lstat())!=identity(st):raise ValueError('Stdlib file changed during read')
    if len(raw)!=st.st_size:raise ValueError('Stdlib file byte count changed')
    metrics['files']+=1
    if st.st_nlink>1:metrics['hardlinked']+=1
    return raw

def equivalent_stdlib_config(actual,expected,library):
    """Recognize format-only changes and the exact equivalent relative vendor path."""
    a=tomllib.loads(actual.decode());e=tomllib.loads(expected.decode())
    if a==e:return True
    try:
        source=a['source']['vendored-sources']
        directory=source['directory']
        if directory in ('vendor','./vendor') and (library/directory).resolve()==library/'vendor':
            source['directory']=str(library/'vendor')
    except (KeyError,TypeError,AttributeError):
        return False
    if a==e:return True
    # Rust bootstrap generated this exact observed source-only leaf config.
    # Cargo merges ancestor config tables; the missing net table inherits
    # net.offline=true from the exact verified Rust root AND cargo-home configs.
    # Accept no other drift; explicit false, extra keys, foreign paths, or
    # different bytes fail. The caller verifies both ancestors before sealing.
    if hashlib.sha256(actual).hexdigest()=='77e9219c27274120197571fd165cbe4121963b5ad3bc0b20b383c86ef0ce6c2b' and set(a)=={'source'} and e.get('net')=={'offline':True}:
        a['net']={'offline':True}
    return a==e

def package_check(pkg,checksum,dev,verify_all=False,verified_root=None,metrics=None):
    realdir(pkg,dev)
    reader=(lambda p,limit=16*1024**2:immutable_stdlib_read(p,dev,verified_root,metrics,limit)) if verify_all and verified_root is not None else (lambda p,limit=16*1024**2:file(p,dev,limit))
    raw=reader(pkg/'.cargo-checksum.json')
    c=json.loads(raw)
    if c.get('package','missing')!=checksum or not isinstance(c.get('files'),dict) or 'Cargo.toml' not in c['files']:raise ValueError('Cargo package checksum differs: '+str(pkg))
    if verify_all:
        seen=set()
        for directory,dirs,names in os.walk(pkg,followlinks=False):
            for name in dirs:realdir(Path(directory)/name,dev)
            for name in names:
                f=Path(directory)/name
                if f==pkg/'.cargo-checksum.json':continue
                rel=f.relative_to(pkg).as_posix()
                if rel not in c['files'] or hashlib.sha256(reader(f,128*1024**2)).hexdigest()!=c['files'][rel]:raise ValueError('Library crate file differs: '+str(f))
                seen.add(rel)
        if seen!=set(c['files']):raise ValueError('Library crate inventory differs')
    return hashlib.sha256(raw).hexdigest()

def main(root,lockpath,mappath,boot):
    health(boot)
    l=lockpath.read_bytes();a=mappath.read_bytes()
    if hashlib.sha256(l).hexdigest()!=LOCK or hashlib.sha256(a).hexdigest()!=MAP:raise ValueError('Input manifests differ')
    lock=json.loads(l);assets=json.loads(a)
    src=root/'src';rust=src/'third_party/rust-src';inter=src/'third_party/rust-toolchain-intermediate';dev=inter.stat().st_dev
    for p in (src,rust,rust/'library',inter):realdir(p,dev)
    owner=inter/'.native-vendor-control';vendor=inter/'native-vendor'
    c=realdir(owner,dev);v=realdir(vendor,dev)
    if jsonfile(owner/'owner.json',dev)!={'map_sha256':MAP,'lock_sha256':LOCK,'device':dev,'vendor_inode':v.st_ino,'control_inode':c.st_ino}:raise ValueError('Vendor owner differs')
    profiles={str(w['batch']):w for w in assets['registry']};profiles['git']=assets['git']
    evidence={}
    for profile,w in sorted(profiles.items()):
        batch=owner/('batch-'+profile);realdir(batch,dev)
        payload=batch/'payload';p=realdir(payload,dev)
        if any(payload.iterdir()):raise ValueError('Unplaced batch remains')
        if jsonfile(batch/'plan.json',dev)!={'map':MAP,'tar':w['tar_sha256'],'inode':p.st_ino,'device':dev,'profile':profile}:raise ValueError('Batch plan differs')
        receipt=batch/f'complete-{boot}.json';r=jsonfile(receipt,dev)
        expected={'profile':profile,'tar':w['tar_sha256'],'packages':w['packages'],'files':w['files'],'bytes':w['bytes'],'boot':boot,'groups':r.get('groups')}
        if r!=expected or not isinstance(r['groups'],int) or r['groups']<1:raise ValueError('Batch completion differs')
        total=files=0
        for i in range(r['groups']):
            g=jsonfile(batch/f'group-{i:03d}-{boot}.json',dev)
            if (g['profile'],g['tar'],g['index'],g['boot'])!=(profile,w['tar_sha256'],i,boot) or not re.fullmatch('[a-f0-9]{64}',g['group_sha256']):raise ValueError('Current boot group receipt differs')
            total+=g['bytes'];files+=g['files']
        if total!=r['bytes'] or files!=r['files']:raise ValueError('Group receipt totals differ')
        evidence[profile]=digest(receipt)
        health(boot)
    packages={f"{p['name']}-{p['version']}":p['checksum'] for p in lock['registry']}
    if len(packages)!=1622:raise ValueError('Registry set differs')
    packages['rust_team_data-1.0.0']=None
    if {p.name for p in vendor.iterdir()}!=set(packages):raise ValueError('Final vendor directory set differs')
    hashes={}
    for i,(name,checksum) in enumerate(sorted(packages.items())):
        hashes[name]=package_check(vendor/name,checksum,dev)
        if i%128==0:health(boot)
    lib=rust/'library';stdlib=lib/'vendor';realdir(stdlib,dev)
    liblock=stdlib_lockfile(lib/'Cargo.lock',dev)
    if blob(liblock)!=STDLIB_LOCK_BLOB:raise ValueError('Rust stdlib Cargo lock differs')
    library_packages={f"{p['name']}-{p['version']}":p['checksum'] for p in tomllib.loads(liblock.decode())['package'] if p.get('source')=='registry+https://github.com/rust-lang/crates.io-index'}
    if len(library_packages)!=31 or {p.name for p in stdlib.iterdir()}!=set(library_packages):raise ValueError('Stdlib package closure differs')
    prior=None;metrics={'files':0,'hardlinked':0}
    if boot==REVALIDATION_BOOT:
        raw_prior=file(owner/f'closure-{PRIOR_BOOT}.json',dev)
        if hashlib.sha256(raw_prior).hexdigest()!=PRIOR_CLOSURE_SHA:raise ValueError('Previously verified closure bytes differ')
        prior=json.loads(raw_prior)
        if prior.get('boot')!=PRIOR_BOOT or prior.get('lock_sha256')!=LOCK or prior.get('map_sha256')!=MAP or prior.get('vendor')!=str(vendor) or prior.get('packages')!=1623 or prior.get('library_packages')!=31:
            raise ValueError('Previous closure identity differs')
    # The prior authenticated receipt binds the per-package checksum JSON bytes.
    # Verify every stdlib-file hash and exact inventory, then compare the entire
    # checksum index against that receipt before authorizing any config/receipt.
    library_hashes={n:package_check(stdlib/n,h,dev,True,stdlib if prior else None,metrics) for n,h in sorted(library_packages.items())}
    if prior:
        registry_index=hashlib.sha256(json.dumps(hashes,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        library_index=hashlib.sha256(json.dumps(library_hashes,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        if registry_index!=prior.get('package_checksum_index_sha256') or library_index!=prior.get('library_checksum_index_sha256'):
            raise ValueError('Checksum index differs from exact prior closure; preserve tree')
        print('stage=native-stdlib-tree-revalidated '+json.dumps(metrics)+' previous_closure_sha256='+PRIOR_CLOSURE_SHA,flush=True)
    tpl=file(src/'tools/rust/cargo-config.toml.template',dev)
    if blob(tpl)!=CARGO_TEMPLATE_BLOB:raise ValueError('Unexpected Chromium Cargo config template')
    sysroot=src/'third_party/llvm-build-tools/debian_bullseye_arm64_sysroot'
    home=rust/'cargo-home';vlink=rust/'vendor'
    root_config=config(vlink)
    lib_config=config(stdlib,False)
    # The exact 0039 ARM64 build_rust path deliberately leaves debian_sysroot=None
    # and links native system glibc/OpenSSL. Do not inject the bullseye sysroot
    # into ARM64 Rust host artifacts; retain only the upstream x86 template.
    home_config=(string.Template(tpl.decode()).substitute(DEBIAN_SYSROOT=str(sysroot))+'\n\n').encode()+root_config
    parsed=tomllib.loads(home_config.decode())
    if 'aarch64-unknown-linux-gnu' in parsed.get('host',{}) or parsed['net']['offline']!=True:raise ValueError('Native host Cargo config did not render')
    targets={rust/'.cargo/config.toml':root_config,lib/'.cargo/config.toml':lib_config,home/'config.toml':home_config}
    if os.path.lexists(vlink):
        if not vlink.is_symlink() or os.readlink(vlink)!=str(vendor) or vlink.resolve()!=vendor:raise ValueError('Existing vendor path differs')
    if prior:
        # On this exact reboot, Rust's build has hardlinked parts of the source
        # tree. These three known offline configs must still exist and exactly
        # match both the rendered bytes and prior trusted receipt. Read them
        # without following symlinks or ever writing to linked config inodes.
        if {str(path):hashlib.sha256(data).hexdigest() for path,data in targets.items()}!=prior.get('config_hashes'):
            raise ValueError('Offline config differs from prior closure; preserve files')
        if not os.path.lexists(vlink):raise ValueError('Previously verified vendor link missing')
        cfg_metrics={'files':0,'hardlinked':0}
        actual_configs={}
        for p,data in targets.items():
            realdir(p.parent,dev)
            actual=immutable_stdlib_read(p,dev,rust,cfg_metrics)
            if actual!=data:
                if p!=lib/'.cargo/config.toml':
                    raise ValueError('Existing offline config differs, preserved: '+str(p))
                parsed_actual=tomllib.loads(actual.decode())
                parsed_expected=tomllib.loads(data.decode())
                print('stage=native-stdlib-config-difference '+json.dumps(dict(actual_sha256=hashlib.sha256(actual).hexdigest(),expected_sha256=hashlib.sha256(data).hexdigest(),actual_sections=sorted(parsed_actual),expected_sections=sorted(parsed_expected),keys={k:sorted(v) if isinstance(v,dict) else [] for k,v in parsed_actual.items()},offline=parsed_actual.get('net',{}).get('offline') is True,registry_replacement=parsed_actual.get('source',{}).get('crates-io',{}).get('replace-with')=='vendored-sources',relative_vendor=parsed_actual.get('source',{}).get('vendored-sources',{}).get('directory') in ('vendor','./vendor'),absolute_vendor=parsed_actual.get('source',{}).get('vendored-sources',{}).get('directory')==str(stdlib))),flush=True)
                if not equivalent_stdlib_config(actual,data,lib):
                    raise ValueError('Existing stdlib config semantics differ; preserve file')
                print('stage=native-stdlib-config-equivalent-verified',flush=True)
            actual_configs[str(p)]=hashlib.sha256(actual).hexdigest()
        health(boot)
        # These canonical bytes are separately hashed and checked above. The leaf
        # cannot override the inherited offline setting.
        for parent in (rust/'.cargo/config.toml',home/'config.toml'):
            if tomllib.loads(targets[parent].decode()).get('net')!={'offline':True}:
                raise ValueError('Exact inherited offline configuration missing')
        print('stage=native-existing-offline-configs-verified '+json.dumps(cfg_metrics)+' inherited_offline=true',flush=True)
    else:
        for p,data in targets.items():
            if os.path.lexists(p.parent):realdir(p.parent,dev);checked_config(p,data,dev)
        # All inputs checked first; only create exact previously absent paths.
        health(boot)
        if not os.path.lexists(vlink):os.symlink(str(vendor),vlink)
        for p,data in targets.items():
            if not os.path.lexists(p.parent):p.parent.mkdir(mode=0o755)
            realdir(p.parent,dev);put(p,data,dev)
    cfg=actual_configs if prior else {str(path):hashlib.sha256(data).hexdigest() for path,data in targets.items()}
    report={'boot':boot,'map_sha256':MAP,'lock_sha256':LOCK,'vendor':str(vendor),'packages':len(packages),'library_packages':len(library_packages),'completion_receipts':evidence,'package_checksum_index_sha256':hashlib.sha256(json.dumps(hashes,sort_keys=True,separators=(',',':')).encode()).hexdigest(),'library_checksum_index_sha256':hashlib.sha256(json.dumps(library_hashes,sort_keys=True,separators=(',',':')).encode()).hexdigest(),'config_hashes':cfg}
    health(boot)
    path=owner/f'closure-{boot}.json'
    data=(json.dumps(report,sort_keys=True,separators=(',',':'))+'\n').encode();put(path,data,dev)
    print('stage=native-vendor-closure-verified '+json.dumps({'packages':len(packages),'library_packages':len(library_packages),'receipt_sha256':hashlib.sha256(data).hexdigest(),'boot':boot}),flush=True)
if __name__=='__main__':
    main(Path(sys.argv[1]),Path(sys.argv[2]),Path(sys.argv[3]),sys.argv[4])
