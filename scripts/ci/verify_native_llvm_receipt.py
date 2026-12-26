#!/usr/bin/env python3
"""Verify the exact installed A2 host compiler's native-builtins recovery receipt."""
import hashlib, importlib.util, json, os, re, stat, sys
from pathlib import Path

PLAN = '1690ea08b4f8072e03ebe18ff85055ea7979c9189a879fcf8a94e621af6aaf5c'
NATIVE = 'aarch64-unknown-linux-gnu'
ORIGINAL = [NATIVE, 'armv7-unknown-linux-gnueabihf', 'i386-unknown-linux-gnu', 'riscv64-unknown-linux-gnu', 'x86_64-unknown-linux-gnu']
BACKENDS = 'AArch64;ARM;LoongArch;Mips;PowerPC;RISCV;SystemZ;WebAssembly;X86'
ARCHIVE = {'objects': 288, 'path': 'lib/clang/24/lib/aarch64-unknown-linux-gnu/libclang_rt.builtins.a', 'sha256': 'b78d411c931fc3e09e41f9b03a3f699bacbbcbed010a077ae07aa7134ba45fcd'}

def regular(p, dev, limit):
    s = p.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_dev != dev or s.st_uid != os.getuid() or s.st_nlink != 1 or p.resolve() != p or s.st_size > limit:
        raise ValueError('Unexpected LLVM receipt or archive file: '+str(p))
    return p

def verify(dest, archive=ARCHIVE):
    if dest.resolve() != dest or not stat.S_ISDIR(dest.lstat().st_mode) or dest.lstat().st_uid != os.getuid():
        raise ValueError('Unexpected LLVM installation directory')
    dev=dest.stat().st_dev
    fresh=dest/'.antimony-a2-fresh.json'
    if os.path.lexists(fresh):
        if os.path.lexists(dest/'.antimony-a2-native-builtins.json'):
            raise ValueError('Mixed fresh and legacy LLVM proofs preserved')
        spec=importlib.util.spec_from_file_location('fresh_native_llvm',Path(__file__).resolve().with_name('fresh_native_llvm.py'))
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        return module.verify(dest)
    owner=json.loads(regular(dest/'.antimony-a2-owner.json',dev,4096).read_bytes())
    if owner != {'plan': PLAN, 'dest': str(dest)}:
        raise ValueError('LLVM installation owner differs')
    r=json.loads(regular(dest/'.antimony-a2-native-builtins.json',dev,4096).read_bytes())
    expected={'base_plan':PLAN,'original_targets':ORIGINAL,'native_builtins':[NATIVE],'native_runtime_targets':[NATIVE],'all_llvm_backends':BACKENDS,'builtins_archive':archive}
    if set(r)!=set(expected)|{'original_cache_sha256'} or any(r[k]!=v for k,v in expected.items()) or not re.fullmatch('[0-9a-f]{64}',r['original_cache_sha256']):
        raise ValueError('Native-only LLVM repair receipt differs')
    with regular(dest/archive['path'],dev,64*1024**2).open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest() != archive['sha256']:
            raise ValueError('Native builtins archive differs from verified build')
    return r

if __name__ == '__main__':
    result=verify(Path(sys.argv[1]))
    if result.get('schema')==1:
        print('stage=native-llvm-fresh-receipt-verified plan='+result['plan'])
    else:
        print('stage=native-llvm-repair-receipt-verified objects=288')
