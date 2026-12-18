#!/usr/bin/env python3
"""Check that every host-platform CIPD package in a Chromium DEPS resolves on linux-arm64.

gclient expands `${{platform}}` / `${{arch}}` / `${{os}}` to the *host* platform
(linux-arm64 on the HIGH-MEM runner). A package without a linux-arm64 instance
makes `gclient sync` fail. This script finds every CIPD entry whose condition can
be true on an aarch64 Linux host, resolves the exact pinned version on
linux-arm64 through the public CIPD API, and reports the result as JSON.

Why not `.gclient` `custom_deps: {"<path>": None}`: in depot_tools,
`CipdDependency.run()` calls `_CreatePackageIfNecessary()` after the URL
override, so a CIPD package whose URL a custom_dep sets to None is still added
to the CIPD root's ensure file and still fetched. Dropping a CIPD entry needs
its DEPS condition to be false, or the entry removed from DEPS.

Modes:
  (default)        report only; exit 0 when every active package resolves.
  --fix            remove the DEPS entries whose path is listed with
                   --allow-drop and that have no linux-arm64 instance, then
                   mark DEPS assume-unchanged. Any other missing package
                   exits 2 (a human must decide on a host substitute).

Exit codes: 0 ok, 2 unresolved package without an allowed drop, 3 network/API
error, 64 usage error.

At Chromium 159.0.8154.112 (320e043c) every active package resolves, so this
is a no-op there; it stays as a guard for future pins.
"""

import argparse
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request

CIPD_RESOLVE = (
    'https://chrome-infra-packages.appspot.com/prpc/cipd.Repository/ResolveVersion'
)
PLATFORM = 'linux-arm64'
ARCH = 'arm64'
OS = 'linux'


class _Str(str):
    pass


def load_deps(path):
    scope = {'Var': lambda name: '{%s}' % name, 'Str': _Str, '__builtins__': {}}
    local = {}
    with open(path, encoding='utf-8') as f:
        exec(compile(f.read(), path, 'exec'), scope, local)  # DEPS is Python syntax.
    return local


def builtin_vars(target_cpus):
    cpus = set(target_cpus) | {ARCH}
    return {
        'host_os': 'linux',
        'host_cpu': ARCH,
        'target_os': 'linux',
        'checkout_linux': True,
        'checkout_android': False,
        'checkout_chromeos': False,
        'checkout_fuchsia': False,
        'checkout_ios': False,
        'checkout_mac': False,
        'checkout_win': False,
        'checkout_arm': 'arm' in cpus,
        'checkout_arm64': 'arm64' in cpus,
        'checkout_x86': 'x86' in cpus,
        'checkout_x64': 'x64' in cpus,
        'checkout_mips': False,
        'checkout_mips64': False,
        'checkout_ppc': False,
        'checkout_s390': False,
        'checkout_riscv64': False,
        'checkout_loong64': False,
    }


def evaluate(condition, env):
    """Returns True, False, or None when the condition names an unknown var."""
    if not condition:
        return True
    try:
        return bool(eval(condition, {'__builtins__': {}}, dict(env)))
    except NameError:
        return None


def expand(text, deps_vars):
    for _ in range(4):
        new = re.sub(
            r'\{(\w+)\}',
            lambda m: str(deps_vars[m.group(1)]) if m.group(1) in deps_vars else m.group(0),
            text,
        )
        if new == text:
            break
        text = new
    return text


def resolve(package, version):
    body = json.dumps({'package': package, 'version': version}).encode()
    req = urllib.request.Request(
        CIPD_RESOLVE,
        data=body,
        headers={'Content-Type': 'application/json', 'Accept': 'application/json'},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            payload = json.loads(resp.read().decode().split('\n', 1)[1])
            return True, payload['instance']['hexDigest']
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors='replace')
        if e.code in (400, 404) or 'no such' in detail:
            return False, detail.strip().splitlines()[-1][:200]
        raise


def drop_entries(deps_path, paths):
    with open(deps_path, encoding='utf-8') as f:
        text = f.read()
    for path in paths:
        pattern = re.compile(
            r"\n  '%s': \{\n.*?\n  \},\n" % re.escape(path), re.DOTALL
        )
        text, count = pattern.subn('\n', text, count=1)
        if count != 1:
            raise SystemExit(f'could not locate DEPS entry {path!r} to drop')
    with open(deps_path, 'w', encoding='utf-8') as f:
        f.write(text)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--deps', required=True, help='path to src/DEPS')
    ap.add_argument('--target-cpu', action='append', default=[],
                    help='extra .gclient target_cpu values (repeatable)')
    ap.add_argument('--json-out', help='write the report as JSON here')
    ap.add_argument('--fix', action='store_true')
    ap.add_argument('--allow-drop', action='append', default=[],
                    help='DEPS path that --fix may remove when unresolved')
    args = ap.parse_args()

    deps = load_deps(args.deps)
    deps_vars = {k: (v if isinstance(v, bool) else str(v))
                 for k, v in deps.get('vars', {}).items()}
    env = dict(deps_vars)
    env.update(builtin_vars(args.target_cpu))

    rows = []
    try:
        for path, dep in deps.get('deps', {}).items():
            if not isinstance(dep, dict) or dep.get('dep_type') != 'cipd':
                continue
            active = evaluate(dep.get('condition'), env)
            if active is False:
                continue
            for pkg in dep.get('packages', []):
                raw = pkg['package']
                if not re.search(r'\$\{\{(platform|arch|os)\}\}', raw):
                    continue
                name = expand(raw, deps_vars)
                name = (name.replace('${{platform}}', PLATFORM)
                            .replace('${{arch}}', ARCH)
                            .replace('${{os}}', OS))
                version = expand(pkg.get('version', ''), deps_vars)
                ok, info = resolve(name, version)
                rows.append({
                    'path': path,
                    'condition': dep.get('condition'),
                    'condition_active': 'unknown-var' if active is None else active,
                    'package': name,
                    'version': version,
                    'linux_arm64': ok,
                    'detail': info,
                })
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        print(f'CIPD API error: {e}', file=sys.stderr)
        return 3

    missing = [r for r in rows if not r['linux_arm64']]
    report = {
        'deps': args.deps,
        'checked': len(rows),
        'missing': [r['path'] for r in missing],
        'rows': rows,
    }
    if args.json_out:
        with open(args.json_out, 'w', encoding='utf-8') as f:
            json.dump(report, f, indent=2)
    for r in rows:
        state = 'OK     ' if r['linux_arm64'] else 'MISSING'
        print(f"{state} {r['package']} @ {r['version']}  [{r['path']}]")
    print(f'{len(rows)} host-platform CIPD packages checked, {len(missing)} missing linux-arm64')

    if not missing:
        return 0
    not_allowed = [r['path'] for r in missing if r['path'] not in args.allow_drop]
    if not args.fix or not_allowed:
        for p in not_allowed or [r['path'] for r in missing]:
            print(f'::error::no linux-arm64 CIPD instance for DEPS entry {p}', file=sys.stderr)
        return 2
    to_drop = sorted({r['path'] for r in missing})
    drop_entries(args.deps, to_drop)
    subprocess.run(
        ['git', '-C', __import__('os').path.dirname(args.deps) or '.',
         'update-index', '--assume-unchanged', 'DEPS'],
        check=True,
    )
    print('dropped from DEPS (assume-unchanged): ' + ', '.join(to_drop))
    return 0


if __name__ == '__main__':
    sys.exit(main())
