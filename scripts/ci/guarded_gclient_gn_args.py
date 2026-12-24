#!/usr/bin/env python3
"""Reconstruct precisely the one GN input skipped by the staged DEPS recovery."""
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile

ARGS = (
    "android_ndk_version", "build_with_chromium", "checkout_android",
    "checkout_android_prebuilts_build_tools", "checkout_clang_coverage_tools",
    "checkout_copybara", "checkout_fuchsia", "checkout_glic_e2e_tests",
    "checkout_ios_webkit", "checkout_mutter", "checkout_openxr",
    "checkout_src_internal", "checkout_src_internal_infra",
    "checkout_clusterfuzz_data", "cros_boards", "cros_boards_with_qemu_images",
    "generate_location_tags",
)
REL = "src/build/config/gclient_args.gni"
CONFIG = (
    'solutions = [\n'
    '  {\n'
    '    "name": "src",\n'
    '    "url": "https://chromium.googlesource.com/chromium/src.git",\n'
    '    "managed": False,\n'
    '    "custom_deps": {},\n'
    '    "custom_vars": {},\n'
    '  },\n'
    ']\n'
    'target_cpu = ["arm64", "x64"]\n'
).encode()
PINS = {
    "depot_tools/gclient.py": "dac8d4bed3fd8ba11ac8a54de18600d41e221a13",
    "depot_tools/gclient_eval.py": "52ab4cf9610c9739c2f25a257dea3677c0213d83",
    "src/DEPS": "28fd564cb21d0747a8b448ce59fb72045f32912d",
}


def checked_file(path, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        s = os.fstat(stream.fileno())
        if (not stat.S_ISREG(s.st_mode) or s.st_uid != os.getuid()
                or s.st_size > limit or path.resolve(strict=True) != path):
            raise ValueError("Unexpected input: " + str(path))
        data = stream.read(limit + 1)
        if len(data) != s.st_size:
            raise ValueError("Input size changed: " + str(path))
        return data


def git_blob(data):
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()


def verify_inputs(root):
    if root.resolve(strict=True) != root:
        raise ValueError("Unexpected root")
    for rel, wanted in PINS.items():
        if git_blob(checked_file(root / rel, 2_000_000)) != wanted:
            raise ValueError("Pinned input differs: " + rel)
    if checked_file(root / ".gclient", 4096) != CONFIG:
        raise ValueError("Unexpected gclient configuration; preserve it")


def derive(root):
    # Use the already-tested root-only parser with no SCM, hook, network,
    # subprocess or write. No sync, dependency traversal, or index mutation.
    verify_inputs(root)
    tempfile.tempdir = "/dev/shm"
    os.chdir(root)
    sys.path.insert(0, str(root / "depot_tools"))

    def read_only(event, args):
        if event == "open" and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
            raise PermissionError("Read-only parser blocked write")
        if event.startswith(("socket.", "subprocess.", "os.exec", "os.spawn")):
            raise PermissionError("Read-only parser blocked network or process")
        if event in {"os.system", "os.remove", "os.rename", "os.mkdir",
                     "os.rmdir", "os.symlink", "os.link", "os.chmod",
                     "os.chown", "os.utime", "os.truncate", "os.posix_spawn",
                     "os.fork", "os.forkpty"}:
            raise PermissionError("Read-only parser blocked mutation")

    sys.addaudithook(read_only)
    import gclient
    import gclient_eval

    def no_scm(*args, **kwargs):
        raise RuntimeError("No SCM calls allowed")

    results = []

    def parse_root_only(client, command, args):
        if results or command != "update" or args:
            raise RuntimeError("Unexpected gclient dispatch")
        (solution,) = client.dependencies
        if (solution.name != "src" or solution.managed
                or solution.deps_file != "DEPS"
                or solution.url != "https://chromium.googlesource.com/chromium/src.git"):
            raise RuntimeError("Unexpected configured solution")
        solution.ParseDepsFile(read_submodule_state=False)
        if (not solution.deps_parsed or solution.git_dependencies_state != "SYNC"
                or len(solution.dependencies) <= 0):
            raise RuntimeError("Unexpected root DEPS result")
        if (solution._gn_args_file != REL or tuple(solution._gn_args) != ARGS
                or solution._use_relative_paths):
            raise ValueError("Unexpected generated GN file declaration")
        # Same conversion and ordering as upstream Dependency.WriteGNArgsFile,
        # with the actual pinned parser's context-aware variables and renderer.
        values = solution.get_vars()
        lines = ["# Generated from 'DEPS'"]
        for name in ARGS:
            value = values[name]
            if isinstance(value, gclient_eval.ConstantString):
                value = value.value
            elif isinstance(value, str):
                value = gclient_eval.EvaluateCondition(value, values)
            lines.append(f"{name} = {gclient.ToGNString(value)}")
        results.append("\n".join(lines))
        return 0

    gclient.GClient.RunOnDeps = parse_root_only
    gclient.GitDependency.CreateSCM = no_scm
    rc = gclient.CMDsync(gclient.OptionParser(), [
        "--nohooks", "--noprehooks", "--no-history", "--jobs", "1",
        "--ignore-dep-type", "cipd", "--ignore-dep-type", "gcs",
    ])
    if rc != 0 or len(results) != 1:
        raise RuntimeError("Root parser did not return exactly one GN result")
    print("GCLIENT_GN_ARGS_JSON=" + json.dumps(results[0]), flush=True)


def validate_data(data):
    if not 0 < len(data) <= 4096 or b"\x00" in data:
        raise ValueError("Unexpected generated length/content")
    lines = data.decode("utf-8").splitlines()
    if not lines or lines[0] != "# Generated from 'DEPS'":
        raise ValueError("Unexpected generated header")
    if tuple(line.split(" = ", 1)[0] for line in lines[1:]) != ARGS:
        raise ValueError("Unexpected generated arg count/order")
    for line in lines[1:]:
        if " = " not in line or not line.split(" = ", 1)[1]:
            raise ValueError("Unexpected empty argument")


def publish(target, data, allow_create):
    """Only the absent, explicitly selected generated input can be created."""
    validate_data(data)
    parent = target.parent
    if (parent.resolve(strict=True) != parent or not parent.is_dir()
            or parent.stat().st_uid != os.getuid()):
        raise ValueError("Unexpected GN input directory")
    if os.path.lexists(target):
        if checked_file(target, 4096) != data or target.stat().st_nlink != 1:
            raise ValueError("Existing differing GN input preserved")
        return "already-identical"
    if not allow_create:
        raise ValueError("GN input missing; run configure first")
    fd, name = tempfile.mkstemp(prefix=".antimony-gclient-args-", dir=parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), 0o644)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        # Atomic no-replacement publication; never truncate an existing file.
        os.link(name, target, follow_symlinks=False)
    finally:
        os.unlink(name)
    dirfd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(dirfd)
    finally:
        os.close(dirfd)
    if checked_file(target, 4096) != data or target.stat().st_nlink != 1:
        raise ValueError("Published GN input did not verify")
    return "created"


def main():
    mode, rootarg = sys.argv[1:]
    root = Path(rootarg)
    if mode == "derive":
        derive(root)
        return
    if mode not in {"configure", "build", "deb", "rpm"}:
        raise ValueError("Unexpected release phase")
    verify_inputs(root)
    proc = subprocess.run(
        [sys.executable, "-I", "-B", str(Path(__file__).resolve()), "derive", str(root)],
        check=True, stdout=subprocess.PIPE, timeout=30,
        env=dict(os.environ, DEPOT_TOOLS_METRICS="0", DEPOT_TOOLS_COLLECT_METRICS="0",
                 DEPOT_TOOLS_UPDATE="0", GIT_OPTIONAL_LOCKS="0"),
    )
    lines = proc.stdout.decode("utf-8").splitlines()
    receipts = [line.removeprefix("GCLIENT_GN_ARGS_JSON=") for line in lines
                if line.startswith("GCLIENT_GN_ARGS_JSON=")]
    if len(receipts) != 1:
        raise ValueError("Missing/ambiguous generation receipt")
    data = json.loads(receipts[0]).encode("utf-8")
    target = root / REL
    state = publish(target, data, mode == "configure")
    print(f"stage=gclient-gn-args-verified count={len(ARGS)} state={state} "
          f"sha256={hashlib.sha256(data).hexdigest()} bytes={len(data)}")


if __name__ == "__main__":
    main()
