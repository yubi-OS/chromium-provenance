#!/usr/bin/env python3
"""User-approved Rust B scheduling change; preserve the verified base plan."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys

BASE_SHA = "5b38df9fd33a1284677b844e92e7987f24e36fe04251b592b9c2d8daac8b11ba"
EXPECTED_PLAN = "31e71b12791ae88880c9eceb9409bfc94b779cd780e0a7e939c73504f88588f5"
LIMITS = ('CARGO_BUILD_JOBS', 'CMAKE_BUILD_PARALLEL_LEVEL', 'NINJAFLAGS', 'MAKEFLAGS')


def scheduling(env):
    result = dict(env)
    for key in LIMITS:
        result.pop(key, None)
    return result


def load_base():
    path = Path(__file__).resolve().with_name("guarded_native_rust_b_native_cargo.py")
    if hashlib.sha256(path.read_bytes()).hexdigest() != BASE_SHA:
        raise ValueError("Pinned guarded Rust B wrapper differs")
    spec = importlib.util.spec_from_file_location("guarded_native_rust_b_base", path)
    base = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(base)
    return base


def main(root, boot):
    base = load_base()
    rust, inter, dev, dest, mod, env, plan = base.setup(root, boot, "build")
    if plan != EXPECTED_PLAN:
        raise ValueError("Exact existing native Rust build plan differs")
    receipt = inter / '.antimony-rust-b-build-complete.json'
    if os.path.lexists(dest) or os.path.lexists(receipt):
        raise ValueError("Existing final toolchain or successful build receipt preserved")
    new_env = scheduling(env)
    if any(key in new_env for key in LIMITS) or new_env.get("CARGO_NET_OFFLINE") != "true":
        raise ValueError("Native scheduling or offline environment differs")
    args = ['build', '--build', base.TRIPLE, '--stage', '2'] + base.TARGETS
    available = len(os.sched_getaffinity(0))
    if available < 1:
        raise ValueError("No available native CPU")
    profile = dict(plan=plan, base_wrapper_sha256=BASE_SHA,
                   execution_wrapper_sha256=base.digest(Path(__file__).resolve()),
                   scheduling="native-default", available_cpus=available,
                   removed_job_limits=list(LIMITS), boot=boot, args=args)
    profile_path = inter / f'.antimony-rust-b-host-parallel-{boot}.json'
    base.health(boot)
    base.put(profile_path, base.canonical(profile), dev)
    print('stage=native-rust-b-build-start plan='+plan+' jobs=native-default available_cpus='+str(available), flush=True)
    base.xpy(rust, new_env, args, boot)
    h = base.validate_stage2(rust, new_env)
    base.health(boot)
    base.put(inter / f'.antimony-rust-b-host-parallel-complete-{boot}.json',
             base.canonical(dict(profile_sha256=base.digest(profile_path), plan=plan, stage2_rustc_sha256=h)), dev)
    # Preserve compatibility with the existing exact-plan installation verifier.
    base.put(receipt, base.canonical({'plan': plan, 'stage2_rustc_sha256': h}), dev)
    print('stage=native-rust-b-build-verified plan='+plan+' stage2_rustc_sha256='+h, flush=True)


if __name__ == '__main__':
    main(Path(sys.argv[1]), sys.argv[2])
