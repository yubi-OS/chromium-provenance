#!/usr/bin/env python3
"""Probe the exact built LLVM library's ThinLTO 'all' thread strategy under 2 CPUs."""
import os, shlex, subprocess, sys, tempfile
from pathlib import Path

def main(llvm):
    llvm=Path(llvm).resolve()
    cpus=sorted(os.sched_getaffinity(0))[:2]
    if len(cpus)!=2:
        raise ValueError('Need two available CPUs')
    cpu=','.join(map(str,cpus))
    config=llvm/'bin/llvm-config'
    compiler=llvm/'bin/clang++'
    if not config.resolve().is_relative_to(llvm) or not compiler.resolve().is_relative_to(llvm):
        raise ValueError('Compiler paths outside owned LLVM')
    flags=lambda *args:shlex.split(subprocess.check_output([str(config),*args],text=True,timeout=15))
    with tempfile.TemporaryDirectory(dir=llvm.parent,prefix='.antimony-affinity-') as t:
        t=Path(t);src=t/'probe.cc';exe=t/'probe'
        src.write_text('#include <llvm/Support/Threading.h>\n#include <cstdio>\nint main() { auto count = llvm::heavyweight_hardware_concurrency(llvm::StringRef("all")).compute_thread_count(); std::printf("%u\\n", count); return count == 2 ? 0 : 1; }\n')
        subprocess.run(['/usr/bin/taskset','-c',cpu,str(compiler),*flags('--cxxflags'),str(src),'-o',str(exe),'-fuse-ld=lld',*flags('--ldflags'),*flags('--link-static','--libs','support'),*flags('--link-static','--system-libs')],check=True,timeout=60)
        if subprocess.check_output(['/usr/bin/taskset','-c',cpu,str(exe)],text=True,timeout=15).strip()!='2':
            raise ValueError('Pinned LLVM all strategy does not cap at 2 CPUs')
        print('stage=llvm-affinity-link-cap-verified cpus='+cpu+' threads=2',flush=True)
        print(cpu)
if __name__=='__main__':
    main(sys.argv[1])
