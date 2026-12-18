#!/usr/bin/env python3
"""Run selected Chromium DEPS hooks after `gclient sync --nohooks`.

The HIGH-MEM runner syncs with --nohooks (no x86-64 clang/Rust downloads, no
siso configuration). gn gen and the compile still need the files a few
arch-neutral Python hooks generate, so this script reads the hook actions from
src/DEPS and runs only the named ones, exactly as DEPS spells them, from the
gclient root. Reading the action from DEPS keeps the arguments in step with the
pinned revision.

Default hooks (all pure Python, all hosts):
  lastchange         build/util/LASTCHANGE (+ LASTCHANGE.committime)
  gpu_lists_version  gpu/config/gpu_lists_version.h
  lastchange_skia    skia/ext/skia_commit_hash.h
  lastchange_dawn    gpu/webgpu/dawn_commit_hash.h
"""

import argparse
import os
import subprocess
import sys

DEFAULT_HOOKS = ['lastchange', 'gpu_lists_version', 'lastchange_skia', 'lastchange_dawn']


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--root', required=True, help='gclient root (contains src/)')
    ap.add_argument('--hook', action='append', help='hook name (repeatable)')
    args = ap.parse_args()
    wanted = args.hook or DEFAULT_HOOKS

    scope = {'Var': lambda n: '{%s}' % n, 'Str': str, '__builtins__': {}}
    local = {}
    deps_path = os.path.join(args.root, 'src', 'DEPS')
    with open(deps_path, encoding='utf-8') as f:
        exec(compile(f.read(), deps_path, 'exec'), scope, local)
    hooks = {h['name']: h for h in local.get('hooks', [])}

    missing = [name for name in wanted if name not in hooks]
    if missing:
        print(f'::error::DEPS has no hook named {", ".join(missing)}', file=sys.stderr)
        return 1
    for name in wanted:
        action = list(hooks[name]['action'])
        if any('{' in part for part in action):
            print(f'::error::hook {name} uses DEPS vars; not supported here: {action}',
                  file=sys.stderr)
            return 1
        if action[0] in ('python3', 'vpython3'):
            action[0] = sys.executable
        print(f'hook {name}: {" ".join(action)}', flush=True)
        subprocess.run(action, cwd=args.root, check=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
