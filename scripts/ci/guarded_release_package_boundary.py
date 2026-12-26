#!/usr/bin/env python3
"""Guard reviewed packager inputs and preserve output across serial packaging."""
import hashlib
import json
import os
import pathlib
import stat
import subprocess
import sys

SOURCE = {
    'chrome/installer/installers.gni': 'bb694ffe8a545429a9530e0b4d880e7375d055c9',
    'chrome/installer/linux/BUILD.gn': '9363b4ce4652d0896a371aad559da6abfbb6dfca',
    'chrome/installer/linux/debian/build.py': 'e9d12851e35b38b0cf409dc019b89eba3a7d5028',
    'chrome/installer/linux/rpm/build.py': '874f0cccc5d332309e1bf2cab520ab69a09dd1b9',
    'chrome/installer/linux/common/installer.py': '24e379aba76a0f79a0944ccec79c3716b1a4783e',
}
SCRATCH = ('deb-staging-stable', 'deb-tmp-stable', 'rpm-staging-stable',
           'rpm-tmp-stable', 'rpm-build-stable')
PACKAGES = {'deb': 'antimony-stable_159.0.8154.112-1_arm64.deb',
            'rpm': 'antimony-stable-159.0.8154.112-1.aarch64.rpm'}
OWNER = '.antimony-arm64-release-owner.json'
GN = '.antimony-arm64-gn-verified.json'
CHROME = '.antimony-arm64-chrome-complete.json'
COMPLETE = '.antimony-arm64-release-build-complete.json'


def regular(p, dev):
    s = p.lstat()
    if (not stat.S_ISREG(s.st_mode) or p.resolve() != p or s.st_uid != os.getuid()
            or s.st_nlink != 1 or s.st_dev != dev):
        raise ValueError('Unexpected release file: ' + str(p))
    return s


def digest(p, dev):
    regular(p, dev)
    with p.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def load(p, dev):
    regular(p, dev)
    return json.loads(p.read_text())


def preserve(p, data, dev):
    raw = (json.dumps(data, sort_keys=True, separators=(',', ':')) + '\n').encode()
    if os.path.lexists(p):
        regular(p, dev)
        if p.read_bytes() != raw:
            raise ValueError('Existing receipt differs; preserved: ' + str(p))
    else:
        with p.open('xb') as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
    return hashlib.sha256(raw).hexdigest()


def absent(p):
    if os.path.lexists(p):
        raise ValueError('Existing package or scratch preserved: ' + str(p))


def exact_sources(src):
    for relative, expected in SOURCE.items():
        p = src / relative
        regular(p, src.stat().st_dev)
        actual = subprocess.check_output(
            ['git', '-C', str(src), 'hash-object', '--no-filters', '--', str(p)],
            text=True).strip()
        if actual != expected:
            raise ValueError('Packager source differs: ' + relative)
    print('stage=packager-source-verified', flush=True)


def pkg_record(out, kind, dev):
    path = out / PACKAGES[kind]
    s = regular(path, dev)
    if not 0 < s.st_size <= 1024**3:
        raise ValueError('Unexpected package size')
    return {'sha256': digest(path, dev), 'bytes': s.st_size}


def fresh_base(out, dev, owner, result):
    src=out.parents[1]
    for n in ('.antimony-arm64-chip-source-transition.json',
              '.antimony-arm64-release-node-transition.json',
              '.antimony-arm64-release-pinned-node-transition.json'):
        absent(out/n)
    seal=owner['toolchain'];gn=load(out/GN,dev)
    overlay=src.parent/'.antimony-source-overlay-43.json'
    o=load(overlay,dev);h=digest(overlay,dev)
    if (owner.get('target')!='chrome-release' or owner.get('version')!='159.0.8154.112'
        or owner.get('out')!=str(out) or owner.get('device')!=dev or owner.get('inode')!=out.stat().st_ino
        or seal.get('overlay')!='4d3c2fd302469c3e7a99d70e4e6a927f91caf7c1'
        or o.get('overlay')!=seal['overlay'] or seal['toolchain_receipts'].get(overlay.name)!=h
        or not seal['toolchain_receipts'].get('metagen')
        or gn.get('plan_sha256')!=result['plan_sha256']
        or digest(src/'chrome/browser/ui/views/location_bar/provenance_chip_view.cc',dev)!='f31acb9dca401ea4756cbbe71d11d6d77930f64c84fa102d3e64b056aab71634'):
        raise ValueError('Fresh source/plan/package boundary differs')
    result['source_overlay_receipt_sha256']=h
    return result


def base(out, dev):
    result = {'plan_sha256': digest(out / OWNER, dev),
              'gn_receipt_sha256': digest(out / GN, dev)}
    owner = load(out / OWNER, dev)
    if owner.get('toolchain',{}).get('schema') == 'fresh-native-seal-v1':
        return fresh_base(out, dev, owner, result)
    transition = out / '.antimony-arm64-release-node-transition.json'
    if os.path.lexists(transition):
        record = load(transition, dev)
        if (record.get('original_plan_sha256') != result['plan_sha256']
                or record.get('gn_receipt_sha256') != result['gn_receipt_sha256']
                or record.get('old_node_sha256') != 'bb1497bdf93ca44251a2eaaff4fd128d3950b2ca433deba0ad9e16fbd7f24ed5'
                or record.get('new_node_sha256') != '3e53e5ff5eaa922f1b4308312d50da9091db62d40b87716ad36c60b347e7f984'):
            raise ValueError('Node transition evidence differs')
        result['node_transition_sha256'] = digest(transition, dev)
        if result['node_transition_sha256'] != 'd82e66db41453c13af83055c6b87db8547e93dd4c5345af54bcf7734f41835a4':
            raise ValueError('Prior Node transition receipt differs')
        pinned = out / '.antimony-arm64-release-pinned-node-transition.json'
        record = load(pinned, dev)
        if (record.get('original_plan_sha256') != result['plan_sha256']
                or record.get('gn_receipt_sha256') != result['gn_receipt_sha256']
                or record.get('previous_transition_sha256') != result['node_transition_sha256']
                or record.get('old_node_sha256') != 'bb1497bdf93ca44251a2eaaff4fd128d3950b2ca433deba0ad9e16fbd7f24ed5'
                or record.get('previous_node_sha256') != '3e53e5ff5eaa922f1b4308312d50da9091db62d40b87716ad36c60b347e7f984'
                or record.get('new_node_sha256') != '1d85dcfd413b46869a6b34072bdb91e429df128bf8c3381d2dbd57b0f29da225'):
            raise ValueError('Pinned Node transition evidence differs')
        result['pinned_node_transition_sha256'] = digest(pinned, dev)
    elif os.path.lexists(out / '.antimony-arm64-release-pinned-node-transition.json'):
        raise ValueError('Missing prior Node transition evidence')
    chip = out / '.antimony-arm64-chip-source-transition.json'
    record = load(chip, dev)
    if (record.get('baseline_tree') != '499a4c36f2d7f6984b7dab568d1bfc47448907a9'
            or record.get('plan_sha256') != result['plan_sha256']
            or record.get('gn_receipt_sha256') != result['gn_receipt_sha256']
            or record.get('pinned_node_transition_sha256') != result.get('pinned_node_transition_sha256')
            or record.get('patch_sha256') != 'bd2d0bbba1682dbef1516e2e51f91e3e77351d564a936c46b1de78e56e297ce3'
            or record.get('new_blob') != '6c6fc2fc4b8e726f5f91e98237eaef297164b211'
            or digest(out.parents[1] / 'chrome/browser/ui/views/location_bar/provenance_chip_view.cc', dev) != 'f31acb9dca401ea4756cbbe71d11d6d77930f64c84fa102d3e64b056aab71634'):
        raise ValueError('Chip source transition receipt differs')
    result['chip_source_transition_sha256'] = digest(chip, dev)
    return result


def require_record(out, kind, expected, dev):
    record = load(out / ('.antimony-arm64-' + kind + '-complete.json'), dev)
    if record != dict(expected, package=PACKAGES[kind], **pkg_record(out, kind, dev)):
        raise ValueError('Earlier package receipt or bytes differ')


def fresh_resume_status(out, phase):
    """Only completed, content-bound phases may be reused.

    A missing receipt returns 'run'; invalid or conflicting evidence raises.
    No package or build outputs are adopted without their original proof.
    """
    dev=out.stat().st_dev
    for name in SCRATCH:absent(out/name)
    owner=load(out/OWNER,dev)
    if owner.get('toolchain',{}).get('schema')!='fresh-native-seal-v1':
        raise ValueError('Fresh resume requires fresh release owner')
    if phase=='configure' and not os.path.lexists(out/GN):
        return 'run'
    expected=base(out,dev)
    gn=load(out/GN,dev)
    for key,name in (('args_sha256','args.gn'),('build_ninja_sha256','build.ninja'),('toolchain_ninja_sha256','toolchain.ninja')):
        if digest(out/name,dev)!=gn.get(key):raise ValueError('Fresh GN receipt differs: '+name)
    if digest(out.parents[1]/'build/config/gclient_args.gni',dev)!=gn.get('gclient_args_sha256'):
        raise ValueError('Fresh GN input differs')
    args=gn.get('effective_args',{})
    required={'target_cpu':'target_cpu = "arm64"','is_official_build':'is_official_build = true',
              'use_siso':'use_siso = false','use_thin_lto':'use_thin_lto = true',
              'linux_debian_pkg_xz_nthreads':'linux_debian_pkg_xz_nthreads = 1'}
    if any(args.get(k)!=v for k,v in required.items()) or args.get('is_cfi') not in {'is_cfi = true','is_cfi = false'}:
        raise ValueError('Fresh GN effective arguments differ')
    if phase=='configure':return 'reuse'
    if phase not in ('build','deb','rpm'):raise ValueError('Unknown fresh resume phase')
    if phase=='build' and not os.path.lexists(out/CHROME):return 'run'
    chrome=out/'chrome'
    regular(chrome,dev)
    with chrome.open('rb') as f:h=f.read(20)
    if h[:6]!=b'\x7fELF\x02\x01' or int.from_bytes(h[18:20],'little')!=183:
        raise ValueError('Completed Chrome is not ARM64')
    if load(out/CHROME,dev)!=dict(expected,chrome_sha256=digest(chrome,dev)):
        raise ValueError('Fresh completed Chrome receipt differs')
    if phase=='build':return 'reuse'
    kind=phase;proof=out/('.antimony-arm64-'+kind+'-complete.json')
    if not os.path.lexists(proof):return 'run'
    require_record(out,kind,expected,dev)
    if kind=='rpm' or os.path.lexists(out/COMPLETE):
        require_record(out,'deb',expected,dev)
        require_record(out,'rpm',expected,dev)
        complete=dict(expected,packages={PACKAGES[k]:pkg_record(out,k,dev) for k in PACKAGES})
        if os.path.lexists(out/COMPLETE):
            if load(out/COMPLETE,dev)!=complete:raise ValueError('Completed release receipt differs')
        elif kind=='rpm':
            preserve(out/COMPLETE,complete,dev)
    return 'reuse'


def boundary(out, phase):
    dev = out.stat().st_dev
    for name in SCRATCH:
        absent(out / name)
    # No other package-like filenames for this format can be silently adopted.
    expected = base(out, dev)
    if phase == 'build-pre':
        for name in [*PACKAGES.values(), CHROME, COMPLETE,
                     '.antimony-arm64-deb-complete.json', '.antimony-arm64-rpm-complete.json']:
            absent(out / name)
    elif phase == 'build-post':
        for name in PACKAGES.values():
            absent(out / name)
        chrome = out / 'chrome'
        regular(chrome, dev)
        with chrome.open('rb') as f:
            elf = f.read(20)
        if elf[:6] != b'\x7fELF\x02\x01' or int.from_bytes(elf[18:20], 'little') != 183:
            raise ValueError('Chrome is not native ARM64 ELF')
        proof = preserve(out / CHROME, dict(expected, chrome_sha256=digest(chrome, dev)), dev)
        print('stage=arm64-chrome-build-verified receipt_sha256=' + proof)
    elif phase in ('deb-pre', 'deb-post', 'rpm-pre', 'rpm-post'):
        chrome = load(out / CHROME, dev)
        if chrome != dict(expected, chrome_sha256=digest(out / 'chrome', dev)):
            raise ValueError('Chrome receipt or binary differs')
        kind, step = phase.split('-')
        prior = 'deb' if kind == 'rpm' else None
        if prior:
            require_record(out, prior, expected, dev)
        else:
            absent(out / PACKAGES['rpm'])
            absent(out / '.antimony-arm64-rpm-complete.json')
        absent(out / COMPLETE)
        if step == 'pre':
            absent(out / PACKAGES[kind])
            absent(out / ('.antimony-arm64-' + kind + '-complete.json'))
        else:
            proof = preserve(out / ('.antimony-arm64-' + kind + '-complete.json'),
                             dict(expected, package=PACKAGES[kind], **pkg_record(out, kind, dev)), dev)
            print('stage=arm64-' + kind + '-build-verified receipt_sha256=' + proof)
            if kind == 'rpm':
                require_record(out, 'deb', expected, dev)
                require_record(out, 'rpm', expected, dev)
                result = dict(expected, packages={
                    PACKAGES[k]: pkg_record(out, k, dev) for k in PACKAGES})
                proof = preserve(out / COMPLETE, result, dev)
                print('stage=arm64-release-build-complete receipt_sha256=' + proof)
    else:
        raise ValueError('Unknown packaging phase')
    print('stage=package-boundary-verified phase=' + phase, flush=True)


if __name__ == '__main__':
    phase, name = sys.argv[1:]
    p = pathlib.Path(name)
    if p.resolve() != p or not p.is_dir() or p.stat().st_uid != os.getuid():
        raise ValueError('Unexpected working directory')
    if phase == 'source':
        exact_sources(p)
    elif phase.startswith('fresh-resume-'):
        print(fresh_resume_status(p,phase.removeprefix('fresh-resume-')))
    else:
        boundary(p, phase)
