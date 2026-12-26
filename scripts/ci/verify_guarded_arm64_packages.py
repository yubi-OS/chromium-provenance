#!/usr/bin/env python3
"""Verify exact ARM64 release packages without publishing or extracting to SD."""
import hashlib,json,os,re,stat,subprocess,sys,tarfile,tempfile
from pathlib import Path

OUT=Path('/srv/chromium-ci/chromium-build/src/out/arm64-release')
VERSION='159.0.8154.112'
LIMIT=1024**3
TOTAL=4*1024**3
BOOT=Path('/proc/sys/kernel/random/boot_id')
ERRORS=Path('/sys/fs/ext4/mmcblk0p1/errors_count')

def health(boot):
    if BOOT.read_text().strip()!=boot or ERRORS.read_text().strip()!='0':raise ValueError('Host or filesystem state changed')
def regular(p,dev):
    s=p.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_dev!=dev or s.st_uid!=os.getuid() or p.resolve()!=p or s.st_nlink!=1:
        raise ValueError('Unexpected package or receipt file '+str(p))
    return s
def hashfile(p,dev):
    regular(p,dev)
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def cmd(a):return subprocess.check_output(a,text=True,timeout=30).strip()
def unique(out,pattern,dev):
    files=sorted(out.glob(pattern))
    if len(files)!=1:raise ValueError('Expected exactly one package matching '+pattern)
    s=regular(files[0],dev)
    if not 0<s.st_size<=LIMIT:raise ValueError('Unexpected package size')
    return files[0]
def name_ok(n):
    # Accept only the expected inner file, not an arbitrary archive path.
    n=n.removeprefix('./').lstrip('/')
    return n == 'opt/antimony/chrome'
def read_n(f,n):
    b=f.read(n)
    if len(b)!=n:raise ValueError('Short package payload')
    return b
def transfer(f,n,out=None):
    if n<0 or n>TOTAL:raise ValueError('Package payload too large')
    while n:
        b=read_n(f,min(n,262144));n-=len(b)
        if out is not None and out.write(b)!=len(b):raise IOError('Short scratch write')
def inner_deb(p,target):
    proc=subprocess.Popen(['/usr/bin/dpkg-deb','--fsys-tarfile',str(p)],stdout=subprocess.PIPE)
    count=0;total=0
    try:
        with tarfile.open(fileobj=proc.stdout,mode='r|*') as tar:
            for m in tar:
                total+=m.size
                if total>TOTAL:raise ValueError('DEB expansion exceeds bound')
                if name_ok(m.name):
                    if not m.isfile() or not 20<=m.size<=LIMIT or count:raise ValueError('Ambiguous inner chrome in DEB')
                    with tar.extractfile(m) as f,target.open('xb') as o:transfer(f,m.size,o)
                    count+=1
        # Consume remainder to allow upstream decompressor to finish.
        while proc.stdout.read(262144):pass
        if proc.wait(timeout=30)!=0 or count!=1:raise ValueError('DEB inner chrome verification failed')
    finally:
        if proc.poll() is None:proc.kill();proc.wait()
        proc.stdout.close()
def inner_rpm(p,target):
    proc=subprocess.Popen(['/usr/bin/rpm2cpio',str(p)],stdout=subprocess.PIPE)
    f=proc.stdout;total=0;count=0;entries=0
    try:
        while True:
            head=read_n(f,110)
            if head[:6] not in (b'070701',b'070702'):raise ValueError('Invalid RPM cpio header')
            vals=[int(head[i:i+8],16) for i in range(6,110,8)]
            mode,size,namesize=vals[1],vals[6],vals[11]
            if not 1<=namesize<=8192:raise ValueError('Invalid cpio name length')
            raw=read_n(f,namesize)
            if raw[-1:]!=b'\0':raise ValueError('Malformed cpio name')
            name=raw[:-1].decode('utf-8','strict')
            read_n(f,(-110-namesize)%4)
            if name=='TRAILER!!!':
                if size!=0:raise ValueError('Nonempty cpio trailer')
                break
            total+=size;entries+=1
            if total>TOTAL or entries>500000:raise ValueError('RPM expansion exceeds bound')
            if name_ok(name):
                if not stat.S_ISREG(mode) or not 20<=size<=LIMIT or count:raise ValueError('Ambiguous inner chrome in RPM')
                with target.open('xb') as o:transfer(f,size,o)
                count+=1
            else:transfer(f,size)
            read_n(f,(-size)%4)
        while f.read(262144):pass
        if proc.wait(timeout=30)!=0 or count!=1:raise ValueError('RPM inner chrome verification failed')
    finally:
        if proc.poll() is None:proc.kill();proc.wait()
        f.close()
def check_elf(path):
    with path.open('rb') as f:h=f.read(20)
    if len(h)!=20 or h[:6]!=b'\x7fELF\x02\x01' or int.from_bytes(h[18:20],'little')!=183:raise ValueError('Inner chrome not ARM64')
    if re.search(r'\s\.symtab\s',cmd(['/usr/bin/readelf','-SW',str(path)])):
        raise ValueError('Inner chrome still has .symtab')
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def main(out,boot):
    if out!=OUT or out.resolve()!=out:raise ValueError('Wrong release output')
    dev=out.stat().st_dev
    health(boot)
    owner=out/'.antimony-arm64-release-owner.json';proof=out/'.antimony-arm64-gn-verified.json'
    for p in (owner,proof):regular(p,dev)
    plan=json.loads(owner.read_text());gn=json.loads(proof.read_text())
    if plan['target']!='chrome-release' or plan['version']!=VERSION or gn['plan_sha256']!=hashfile(owner,dev):raise ValueError('Release plan or GN receipt differs')
    d=unique(out,'antimony-stable_'+VERSION+'-1_arm64.deb',dev);r=unique(out,'antimony-stable-'+VERSION+'-1.aarch64.rpm',dev)
    deb={k:cmd(['/usr/bin/dpkg-deb','-f',str(d),k]) for k in ('Package','Version','Architecture')}
    if deb['Package'] != 'antimony-stable' or deb['Version'] != VERSION+'-1' or deb['Architecture']!='arm64':raise ValueError('DEB metadata differs')
    fields=cmd(['/usr/bin/rpm','-qp','--qf','%{NAME}\t%{VERSION}\t%{RELEASE}\t%{ARCH}',str(r)]).split('\t')
    if len(fields)!=4 or fields[0] != 'antimony-stable' or fields[1]!=VERSION or fields[2]!='1' or fields[3]!='aarch64':raise ValueError('RPM metadata differs')
    bpath=out/'.antimony-arm64-release-build-complete.json';regular(bpath,dev);built=json.loads(bpath.read_text())
    if built.get('plan_sha256')!=hashfile(owner,dev) or built.get('gn_receipt_sha256')!=hashfile(proof,dev) or set(built.get('packages',{}))!={d.name,r.name}:
        raise ValueError('Verified build completion receipt missing or differs')
    result={'plan_sha256':hashfile(owner,dev),'gn_receipt_sha256':hashfile(proof,dev),'build_receipt_sha256':hashfile(bpath,dev),'version':VERSION,'packages':{}}
    if plan.get('toolchain',{}).get('schema')=='fresh-native-seal-v1':
        import importlib.util
        spec=importlib.util.spec_from_file_location('package_boundary',Path(__file__).resolve().with_name('guarded_release_package_boundary.py'))
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        boundary=module.base(out,dev)
        if any(built.get(k)!=h for k,h in boundary.items()) or any(k in built for k in ('chip_source_transition_sha256','node_transition_sha256','pinned_node_transition_sha256')):
            raise ValueError('Fresh package proof differs from source/owner boundary')
        result['source_overlay_receipt_sha256']=boundary['source_overlay_receipt_sha256']
    else:
        transition=out/'.antimony-arm64-release-node-transition.json'
        if os.path.lexists(transition):
            regular(transition,dev)
            tr=json.loads(transition.read_text())
            if (tr.get('original_plan_sha256')!=result['plan_sha256'] or tr.get('gn_receipt_sha256')!=result['gn_receipt_sha256']
                    or tr.get('old_node_sha256')!='bb1497bdf93ca44251a2eaaff4fd128d3950b2ca433deba0ad9e16fbd7f24ed5'
                    or tr.get('new_node_sha256')!='3e53e5ff5eaa922f1b4308312d50da9091db62d40b87716ad36c60b347e7f984'
                    or built.get('node_transition_sha256')!=hashfile(transition,dev)):
                raise ValueError('Node transition receipt differs from build proof')
            result['node_transition_sha256']=hashfile(transition,dev)
            if result['node_transition_sha256']!='d82e66db41453c13af83055c6b87db8547e93dd4c5345af54bcf7734f41835a4':
                raise ValueError('Prior Node transition receipt differs')
            pinned=out/'.antimony-arm64-release-pinned-node-transition.json'
            regular(pinned,dev)
            ptr=json.loads(pinned.read_text())
            if (ptr.get('original_plan_sha256')!=result['plan_sha256'] or ptr.get('gn_receipt_sha256')!=result['gn_receipt_sha256']
                    or ptr.get('previous_transition_sha256')!=result['node_transition_sha256']
                    or ptr.get('old_node_sha256')!='bb1497bdf93ca44251a2eaaff4fd128d3950b2ca433deba0ad9e16fbd7f24ed5'
                    or ptr.get('previous_node_sha256')!='3e53e5ff5eaa922f1b4308312d50da9091db62d40b87716ad36c60b347e7f984'
                    or ptr.get('new_node_sha256')!='1d85dcfd413b46869a6b34072bdb91e429df128bf8c3381d2dbd57b0f29da225'
                    or built.get('pinned_node_transition_sha256')!=hashfile(pinned,dev)):
                raise ValueError('Pinned Node transition receipt differs from build proof')
            result['pinned_node_transition_sha256']=hashfile(pinned,dev)
        elif 'node_transition_sha256' in built or 'pinned_node_transition_sha256' in built or os.path.lexists(out/'.antimony-arm64-release-pinned-node-transition.json'):
            raise ValueError('Missing Node transition evidence')
        chip=out/'.antimony-arm64-chip-source-transition.json'
        regular(chip,dev)
        chip_record=json.loads(chip.read_text())
        chip_sha=hashfile(chip,dev)
        if (chip_sha!=built.get('chip_source_transition_sha256')
                or chip_record.get('baseline_tree')!='499a4c36f2d7f6984b7dab568d1bfc47448907a9'
                or chip_record.get('plan_sha256')!=result['plan_sha256']
                or chip_record.get('gn_receipt_sha256')!=result['gn_receipt_sha256']
                or chip_record.get('pinned_node_transition_sha256')!=result.get('pinned_node_transition_sha256')
                or chip_record.get('patch_sha256')!='bd2d0bbba1682dbef1516e2e51f91e3e77351d564a936c46b1de78e56e297ce3'
                or chip_record.get('new_blob')!='6c6fc2fc4b8e726f5f91e98237eaef297164b211'
                or hashfile(out.parents[1]/'chrome/browser/ui/views/location_bar/provenance_chip_view.cc',dev)!='f31acb9dca401ea4756cbbe71d11d6d77930f64c84fa102d3e64b056aab71634'):
            raise ValueError('Chip source transition differs from build proof')
        result['chip_source_transition_sha256']=chip_sha
    with tempfile.TemporaryDirectory(dir='/dev/shm',prefix='antimony-package-verify-') as td:
        td=Path(td)
        for p,fn,meta in ((d,inner_deb,deb),(r,inner_rpm,dict(zip(['name','version','release','arch'],fields)))):
            health(boot)
            before=hashfile(p,dev);tmp=td/('chrome-'+p.suffix[1:])
            if built['packages'][p.name]!={'sha256':before,'bytes':p.stat().st_size}:raise ValueError('Package differs from build completion receipt')
            fn(p,tmp);inner=check_elf(tmp)
            if hashfile(p,dev)!=before:raise ValueError('Package changed while verifying')
            result['packages'][p.name]={'sha256':before,'bytes':p.stat().st_size,'metadata':meta,'inner_chrome_sha256':inner}
            tmp.unlink()
    if result['packages'][d.name]['inner_chrome_sha256']!=result['packages'][r.name]['inner_chrome_sha256']:
        raise ValueError('DEB and RPM contain different browser binaries')
    if plan.get('toolchain',{}).get('schema')=='fresh-native-seal-v1':
        stripped=out/'chrome.stripped';regular(stripped,dev)
        if check_elf(stripped)!=result['packages'][d.name]['inner_chrome_sha256']:
            raise ValueError('Fresh package browser differs from guarded stripped output')
    health(boot)
    data=(json.dumps(result,sort_keys=True,separators=(',',':'))+'\n').encode()
    receipt=out/'.antimony-arm64-packages-verified.json'
    if os.path.lexists(receipt):
        regular(receipt,dev)
        if receipt.read_bytes()!=data:raise ValueError('Existing package receipt differs; preserved')
    else:
        with receipt.open('xb') as f:f.write(data);f.flush();os.fsync(f.fileno())
    print('stage=arm64-release-packages-verified '+json.dumps(result,sort_keys=True),flush=True)
if __name__=='__main__':
    main(Path(sys.argv[1]),sys.argv[2])
