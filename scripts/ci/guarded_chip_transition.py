#!/usr/bin/env python3
"""One reviewed M159 compile correction; no generated outputs rewritten."""
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from pathlib import Path

CHIP = 'chrome/browser/ui/views/location_bar/provenance_chip_view.cc'
BASE = '499a4c36f2d7f6984b7dab568d1bfc47448907a9'
OLD = '005c0f6a95736e7690066971ba681be758aea5a7'
NEW = '6c6fc2fc4b8e726f5f91e98237eaef297164b211'
OLD_SHA = '25d5769b57037acd67bff4a6af727ec4b83b75c79eb6f1a1ebfe7c953fa17ebd'
NEW_SHA = 'f31acb9dca401ea4756cbbe71d11d6d77930f64c84fa102d3e64b056aab71634'
PATCH = 'bd2d0bbba1682dbef1516e2e51f91e3e77351d564a936c46b1de78e56e297ce3'
OWNER = '9611b8f3f72d1d0c84eba176394bb547939643ad803fe514e1bd962627d67063'
GN = '3cc62be35e2ccd314a643c147c1dd4dfecd88afe1e7c6e9b1e019a7d190c7a28'
NODE = 'dc3da8790f5c4dde07632a292c67d5cc808e976eb92080e351c1b07d5723ab3c'
RECEIPT = '.antimony-arm64-chip-source-transition.json'

def regular(path, dev):
    s = path.lstat()
    if not stat.S_ISREG(s.st_mode) or path.resolve() != path or s.st_uid != os.getuid() or s.st_dev != dev or s.st_nlink != 1:
        raise ValueError('Unexpected source or receipt: ' + str(path))
    return s

def digest(path,dev):
    regular(path,dev)
    return hashlib.sha256(path.read_bytes()).hexdigest()

def sha(b):
    return hashlib.sha256(b).hexdigest()

def blob(b):
    return hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()

def syncdir(p):
    fd=os.open(p,os.O_DIRECTORY|os.O_RDONLY)
    try: os.fsync(fd)
    finally: os.close(fd)

def verify_or_transition(src, out, phase, trees):
    if phase not in ('build','deb','rpm','verify'):
        raise ValueError('Unknown phase')
    if src.resolve()!=src or out.resolve()!=out or out!=src/'out/arm64-release' or not src.is_dir() or not out.is_dir():
        raise ValueError('Unexpected source/output root')
    dev=src.stat().st_dev
    if out.stat().st_dev!=dev or out.stat().st_uid!=os.getuid():
        raise ValueError('Unexpected output owner/device')
    if (digest(out/'.antimony-arm64-release-owner.json',dev)!=OWNER
        or digest(out/'.antimony-arm64-gn-verified.json',dev)!=GN
        or digest(out/'.antimony-arm64-release-pinned-node-transition.json',dev)!=NODE):
        raise ValueError('Existing release owner/GN/Node receipt differs')
    baseline,derived=trees.read_text().splitlines()
    if baseline!=BASE or not re.fullmatch('[0-9a-f]{40}',derived) or derived==baseline:
        raise ValueError('Unexpected verified source tree transition')
    record={'baseline_tree':BASE,'corrected_tree':derived,'path':CHIP,'old_blob':OLD,'new_blob':NEW,
        'old_sha256':OLD_SHA,'new_sha256':NEW_SHA,'patch_sha256':PATCH,
        'plan_sha256':OWNER,'gn_receipt_sha256':GN,'pinned_node_transition_sha256':NODE}
    data=(json.dumps(record,sort_keys=True,separators=(',',':'))+'\n').encode()
    receipt=out/RECEIPT
    present=os.path.lexists(receipt)
    if present:
        regular(receipt,dev)
        if receipt.read_bytes()!=data:raise ValueError('Existing source transition receipt differs; preserved')
    elif phase!='build':
        raise ValueError('Source correction not yet verified by build')
    p=src/CHIP;s=regular(p,dev)
    if stat.S_IMODE(s.st_mode)!=0o644 or s.st_size>8192:
        raise ValueError('Unexpected chip file mode or size')
    existing=p.read_bytes()
    if sha(existing)==OLD_SHA and blob(existing)==OLD:
        if phase!='build' or present:
            raise ValueError('Unexpected old chip with verified source transition')
        for name in ('.antimony-arm64-chrome-complete.json','.antimony-arm64-release-build-complete.json',
            '.antimony-arm64-deb-complete.json','.antimony-arm64-rpm-complete.json',
            'antimony-stable_159.0.8154.112-1_arm64.deb','antimony-stable-159.0.8154.112-1.aarch64.rpm'):
            if os.path.lexists(out/name): raise ValueError('Existing completion output preserved: '+name)
        old=b'WindowOpenDisposition::NEW_FOREGROUND_TAB'
        if existing.count(old)!=1:raise ValueError('Unexpected enum token count')
        corrected=existing.replace(old,b'WindowOpenDisposition::kNewForegroundTab')
        if sha(corrected)!=NEW_SHA or blob(corrected)!=NEW:raise ValueError('Candidate postimage differs')
        fd,tmp=tempfile.mkstemp(prefix='.antimony-chip-0043-',dir=p.parent)
        try:
            with os.fdopen(fd,'wb') as f:
                os.fchmod(f.fileno(),0o644);f.write(corrected);f.flush();os.fsync(f.fileno())
            now=regular(p,dev)
            if (now.st_ino,now.st_size,now.st_mtime_ns,now.st_ctime_ns)!=(s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns) or p.read_bytes()!=existing:
                raise ValueError('Source changed during staging')
            os.replace(tmp,p);syncdir(p.parent)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)
    elif sha(existing)!=NEW_SHA or blob(existing)!=NEW:
        raise ValueError('Unrecognized chip bytes; preserved')
    if digest(p,dev)!=NEW_SHA:raise ValueError('Corrected file verification failed')
    if not present:
        with receipt.open('xb') as f:f.write(data);f.flush();os.fsync(f.fileno())
        syncdir(out)
    print('stage=arm64-chip-source-transition-verified receipt_sha256='+sha(data)+' tree='+derived,flush=True)

if __name__=='__main__':
    phase,src,out,trees=sys.argv[1:]
    verify_or_transition(Path(src),Path(out),phase,Path(trees))
