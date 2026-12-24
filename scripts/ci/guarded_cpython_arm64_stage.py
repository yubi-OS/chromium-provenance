#!/usr/bin/env python3
"""Bounded exact native CPython CIPD placement, no replacements."""
import hashlib
import os
from pathlib import Path, PurePosixPath
import stat
import sys
import tempfile
import time
import zipfile

ARCHIVE_SHA = "0d223051e9fd26a92010266e8508677ea832986d2a0a28015b2b809feecba17b"
ARCHIVE_SIZE = 51136942
EXPANDED = 161957829
ENTRIES = 2217
PYTHON_SHA = "7e9d1e43a7e079286c1edc9d4f47a9df2c5ceac5e727cc10221543786aabc5c9"
BINS = {"bin/python3", "bin/python3.11"}
RATE = 3 * 1024**2
CAP = 65 * 1024**2


def digest(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def inventory(arc):
    members = {}
    all_names = set()
    total = 0
    for f in arc.infolist():
        name = f.filename.rstrip("/")
        p = PurePosixPath(name)
        mode = f.external_attr >> 16
        if (not name or str(p) != name or p.is_absolute() or ".." in p.parts
                or "\\" in name or name in all_names):
            raise ValueError("Invalid archive path " + name)
        all_names.add(name)
        total += f.file_size
        if f.is_dir():
            if f.file_size or stat.S_IFMT(mode) not in (0, stat.S_IFDIR):
                raise ValueError("Unexpected directory " + name)
            continue
        if not stat.S_ISREG(mode):
            raise ValueError("Unexpected archive entry type " + name)
        if name == ".cipdpkg/manifest.json":
            continue
        if p.parts[0] not in {"bin", "lib", "include"}:
            raise ValueError("Unexpected package subtree " + name)
        members[name] = (f, 0o755 if mode & 0o111 else 0o644)
    if (len(all_names) != ENTRIES or total != EXPANDED
            or not BINS <= members.keys()
            or any(members[n][0].file_size != 66358400 for n in BINS)):
        raise ValueError("Archive profile differs")
    for name in BINS:
        with arc.open(members[name][0]) as f:
            head = f.read(20)
            if head[:6] != b"\x7fELF\x02\x01" or int.from_bytes(head[18:20], "little") != 183:
                raise ValueError("Non-ARM64 Python interpreter")
        if name == "bin/python3":
            with arc.open(members[name][0]) as f:
                if digest(f) != PYTHON_SHA:
                    raise ValueError("Unexpected Python binary")
    return members


def ensure_dir(p, dev, create):
    if not os.path.lexists(p):
        if not create:
            raise ValueError("Directory missing " + str(p))
        p.mkdir(mode=0o755)
    s = p.lstat()
    if (not stat.S_ISDIR(s.st_mode) or p.resolve(strict=True) != p
            or s.st_uid != os.getuid() or s.st_dev != dev):
        raise ValueError("Directory boundary differs " + str(p))


def check_file(path, member, mode, arc, dev):
    s = path.lstat()
    if (not stat.S_ISREG(s.st_mode) or s.st_uid != os.getuid()
            or s.st_nlink != 1 or s.st_dev != dev or s.st_size != member.file_size
            or stat.S_IMODE(s.st_mode) != mode or path.resolve(strict=True) != path):
        raise ValueError("Existing different file preserved " + str(path))
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as a, arc.open(member) as b:
        if digest(a) != digest(b):
            raise ValueError("Existing differing content preserved " + str(path))


def stage(root, arc, members, phase):
    third = root / "src/third_party"
    dev = third.stat().st_dev
    ensure_dir(third, dev, False)
    parent = third / "cpython3"
    target = parent / "host"
    create = phase != "verify"
    ensure_dir(parent, dev, create)
    ensure_dir(target, dev, create)
    allowed_dirs = {""}
    for name in members:
        for p in PurePosixPath(name).parents:
            if str(p) != ".":
                allowed_dirs.add(str(p))
    for dp, dirs, files in os.walk(target, followlinks=False):
        directory = Path(dp)
        ensure_dir(directory, dev, False)
        for name in dirs:
            p = directory / name
            if p.relative_to(target).as_posix() not in allowed_dirs:
                raise ValueError("Unexpected existing directory " + str(p))
            ensure_dir(p, dev, False)
        for name in files:
            p = directory / name
            if p.relative_to(target).as_posix() not in members:
                raise ValueError("Unexpected existing file " + str(p))
            s = p.lstat()
            if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1 or s.st_dev != dev or s.st_uid != os.getuid():
                raise ValueError("Unexpected existing entry " + str(p))
    support = sorted(set(members) - BINS)
    if phase == "verify":
        selected = sorted(members)
    elif phase in {"python3", "python3.11"}:
        selected = ["bin/" + phase]
    elif phase in {"support-0", "support-1", "support-2"}:
        n = int(phase[-1])
        selected = support[len(support)*n//3:len(support)*(n+1)//3]
    else:
        raise ValueError("Unknown phase")
    total = sum(members[n][0].file_size for n in selected)
    if create and (total > CAP or len(selected) > 800):
        raise ValueError("Stage exceeds byte or file-count cap")
    # Validate every existing selected file before making any file changes.
    for name in selected:
        member, mode = members[name]
        p = target / name
        if os.path.lexists(p):
            check_file(p, member, mode, arc, dev)
        elif not create:
            raise ValueError("Missing expected package member " + name)
    if phase == "verify":
        print(f"stage=cpython-arm64-verify-verified files={len(selected)} new_files=0 written=0 selected_bytes={total}", flush=True)
        return
    count = written = 0
    touched_dirs = set()
    start = time.monotonic()
    for name in selected:
        p = target / name
        member, mode = members[name]
        if os.path.lexists(p):
            continue
        for ancestor in reversed(p.parents):
            if ancestor == target or target in ancestor.parents:
                ensure_dir(ancestor, dev, True)
        fd, temporary = tempfile.mkstemp(prefix=".antimony-cpython-", dir=p.parent)
        try:
            expected = hashlib.sha256()
            with os.fdopen(fd, "wb") as out, arc.open(member) as inp:
                os.fchmod(out.fileno(), mode)
                for block in iter(lambda: inp.read(128 * 1024), b""):
                    out.write(block)
                    expected.update(block)
                    written += len(block)
                    time.sleep(max(0, written/RATE - (time.monotonic()-start)))
                out.flush()
                os.fsync(out.fileno())
            # No-replacement publication. Never alter an existing destination.
            with open(temporary, "rb") as f:
                if digest(f) != expected.hexdigest():
                    raise ValueError("Staged data mismatch")
            os.link(temporary, p, follow_symlinks=False)
        finally:
            os.unlink(temporary)
        touched_dirs.add(p.parent)
        count += 1
        time.sleep(max(0, count/500 - (time.monotonic()-start)))
    for directory in sorted(touched_dirs):
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    for name in selected:
        check_file(target / name, *members[name], arc, dev)
    print(f"stage=cpython-arm64-{phase}-verified files={len(selected)} "
          f"new_files={count} written={written} selected_bytes={total}", flush=True)


def main():
    root, archive, phase = sys.argv[1:]
    root, archive = Path(root), Path(archive)
    if archive.stat().st_size != ARCHIVE_SIZE:
        raise ValueError("Archive size differs")
    with archive.open("rb") as f:
        if digest(f) != ARCHIVE_SHA:
            raise ValueError("Archive SHA differs")
    with zipfile.ZipFile(archive) as arc:
        stage(root, arc, inventory(arc), phase)


if __name__ == "__main__":
    main()
