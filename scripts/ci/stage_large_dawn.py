#!/usr/bin/env python3
"""Resume measured large Git checkouts without replacing the Chromium placeholder until verified."""
import ctypes
import hashlib
import json
import os
import posixpath
import re
import resource
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import NamedTuple

PIN = "0538bada48babf48af3401c0a34706536fd46a3d"
ROOT_PIN = "320e043c27115e490236803d38a3bac84239eff5"
REMOTE = "https://dawn.googlesource.com/dawn.git"
MIB = 1024 * 1024
EXPECTED = (272728064, 86185, 44834447, 66)
MAX_CHUNK_BYTES = 64 * MIB
MAX_CHUNK_FILES = 12000
RATE = 3 * MIB
RELPATH = "third_party/dawn"
SLUG = "dawn"
PACK_LIMIT = 48 * MIB
META_LIMIT = 64 * MIB
SPLIT_FINAL = False
OBJECT = re.compile(b"[0-9a-f]{40}")
OVERSIZED = ()
PARENT = None
NATIVE = False
# Hosted 51273503730: thirteen exact .gitmodules origins and measured trees.
RUST_SUBMODULE_PROFILES = {
    "rust-src-doc-embedded-book": ("0789b0f29e73ecb91213cac10ad0eec1b9333770", "https://github.com/rust-embedded/book.git", (871890, 63, 259494, 0), "src/doc/embedded-book", 4, 9, False),
    "rust-src-doc-nomicon": ("b0bb569883a3e65ab19d4f1adf1b8dbc1629d0a6", "https://github.com/rust-lang/nomicon.git", (365393, 73, 37893, 0), "src/doc/nomicon", 4, 9, False),
    "rust-src-tpde": ("9779acf4ada3736e779391da1e4b3369dba08024", "https://github.com/rust-lang/tpde.git", (5110357, 395, 353956, 5), "src/tpde", 4, 9, False),
    "rust-src-tools-cargo": ("31d3246e0e8d3a80d4a90b54aa48ff180adb408b", "https://github.com/rust-lang/cargo.git", (18123432, 3078, 2449408, 0), "src/tools/cargo", 8, 13, False),
    "rust-src-doc-edition-guide": ("ab8544aeed7b792984366aa122ac19bd47ad9a2f", "https://github.com/rust-lang/edition-guide.git", (218214, 64, 14238, 0), "src/doc/edition-guide", 4, 9, False),
    "rust-src-tools-enzyme": ("2922ff278865782e3ce665876873f6d4316abe7d", "https://github.com/rust-lang/enzyme.git", (15473956, 2020, 1420805, 0), "src/tools/enzyme", 6, 11, False),
    "rust-library-backtrace": ("d902726a1dcdc1e1c66f73d1162181b5423c645b", "https://github.com/rust-lang/backtrace-rs.git", (358116, 102, 22162, 0), "library/backtrace", 4, 9, False),
    "rust-src-gcc": ("37ea7cd851f04ee6a313c5067c9fde9328f876aa", "https://github.com/rust-lang/gcc.git", (855469934, 163360, 16919895, 0), "src/gcc", 192, 224, True),
    "rust-src-doc-book": ("1500248d8f230566e4ec9f27fcbb8fe9e2898ab1", "https://github.com/rust-lang/book.git", (10473199, 2653, 1065770, 0), "src/doc/book", 9, 14, False),
    "rust-src-doc-rust-by-example": ("dcc14f912bf8790792a2df082eddc82ab2539229", "https://github.com/rust-lang/rust-by-example.git", (3021803, 217, 737121, 0), "src/doc/rust-by-example", 4, 9, False),
    "rust-src-doc-reference": ("2dafab96d919d6ab2884488e970bf95610ff83eb", "https://github.com/rust-lang/reference.git", (1603203, 213, 74833, 0), "src/doc/reference", 4, 9, False),
    "rust-src-llvm-project": ("f738f3b0ed65c01edcb44a504a77edc12a82c319", "https://github.com/rust-lang/llvm-project.git", (2246847857, 180643, 25784677, 0), "src/llvm-project", 336, 384, True),
    "rust-src-tools-rustc-perf": ("208d929efe770996eb02cd3d2712623ea48b7646", "https://github.com/rust-lang/rustc-perf.git", (140713543, 15026, 4783119, 0), "src/tools/rustc-perf", 28, 34, True),
    "rust-tpde-args": ("cc2368ca0d8a962862c96c00fe919e1480050f51", "https://github.com/Taywee/args.git", (1047555, 34, 657891, 0), "src/tpde/deps/args", 4, 9, False),
    "rust-tpde-disarm": ("2d13d3f410a52daff1c5d8ef07d623332f372560", "https://github.com/aengelke/disarm.git", (3589285, 43, 974908, 0), "src/tpde/deps/disarm", 4, 9, False),
    "rust-tpde-doxygen-awesome-css": ("9760c30014131f4eacb8e96f15f3869c7bc5dd8c", "https://github.com/jothepro/doxygen-awesome-css.git", (6243520, 36, 5614878, 0), "src/tpde/deps/doxygen-awesome-css", 9, 14, False),
    "rust-tpde-fadec": ("3994d89500985491b1a7ccc17827a22058b3de49", "https://github.com/aengelke/fadec.git", (784490, 22, 230424, 0), "src/tpde/deps/fadec", 4, 9, False),
    "rust-tpde-spdlog": ("27cb4c76708608465c413f6d0e6b8d99a4d84302", "https://github.com/gabime/spdlog.git", (1155220, 172, 164588, 0), "src/tpde/deps/spdlog", 4, 9, False),
}
GROUPS_PER_JOB = 2
TREE_LIMIT = 20 * MIB
FETCH_TIMEOUT = 95

def set_profile(name):
    global PIN, REMOTE, EXPECTED, RELPATH, SLUG, PACK_LIMIT, META_LIMIT, SPLIT_FINAL, MAX_CHUNK_BYTES, OVERSIZED, PARENT, NATIVE, GROUPS_PER_JOB, TREE_LIMIT, FETCH_TIMEOUT
    if name == "dawn":
        return
    if name in RUST_SUBMODULE_PROFILES:
        PIN, REMOTE, EXPECTED, child, pack_mib, meta_mib, SPLIT_FINAL = RUST_SUBMODULE_PROFILES[name]
        SLUG, NATIVE, RELPATH = name, True, "third_party/rust-src/" + child
        PACK_LIMIT, META_LIMIT = pack_mib * MIB, meta_mib * MIB
        GROUPS_PER_JOB = 3
        if name in {"rust-src-llvm-project", "rust-src-gcc"}:
            TREE_LIMIT, FETCH_TIMEOUT = 40 * MIB, 180
        return
    if name in {"rust-native-source", "llvm-native-source", "crubit-native-source", "bindgen-native-source", "crubit-abseil-source"}:
        profile = {
            "rust-native-source": ("96a18bf5ffa2b24f9cf3d1c731a9eb121c1acad9", "https://chromium.googlesource.com/external/github.com/rust-lang/rust", (229485048, 64038, 10044208, 13), "third_party/rust-src", 56, 80),
            "llvm-native-source": ("c3223914b50811fb3be915840f06456acb83d096", "https://chromium.googlesource.com/external/github.com/llvm/llvm-project", (2412981007, 188979, 25784677, 0), "third_party/llvm", 384, 416),
            "bindgen-native-source": ("73c69d681eec90b84ffba4f993b5fb2f19580781", "https://chromium.googlesource.com/external/github.com/rust-lang/rust-bindgen", (9900886, 1414, 4601670, 0), "third_party/rust-toolchain-intermediate/bindgen-src", 6, 12),
            "crubit-abseil-source": ("5650e9cf76d3be4318d5fa3af38ee483ddfd5e4a", "https://chromium.googlesource.com/external/github.com/abseil/abseil-cpp", (11347822, 1594, 163274, 0), "third_party/rust-toolchain-intermediate/crubit-abseil-src", 7, 13),
            "crubit-native-source": ("6cdbd6b427cbaf539e32c84d8df42a4830981304", "https://chromium.googlesource.com/external/github.com/google/crubit", (25770310, 3045, 1383813, 0), "third_party/rust-toolchain-intermediate/crubit", 8, 16),
        }[name]
        PIN, REMOTE, EXPECTED, RELPATH, pack_mib, meta_mib = profile
        SLUG, NATIVE, SPLIT_FINAL = name, True, name not in {"bindgen-native-source", "crubit-abseil-source"}
        PACK_LIMIT, META_LIMIT = pack_mib * MIB, meta_mib * MIB
        GROUPS_PER_JOB = 3
        if name == "llvm-native-source":
            TREE_LIMIT, FETCH_TIMEOUT = 40 * MIB, 180
        return
    if name in {"dawn-egl-registry", "dawn-opengl-registry", "dawn-directx-headers", "dawn-directx-shader-compiler", "dawn-glfw3", "dawn-webgpu-cts", "dawn-webgpu-headers"}:
        profile = {
            "dawn-egl-registry": ("8e56e86e65687697ef54114cdb1afabdfac756bf", "https://chromium.googlesource.com/external/github.com/KhronosGroup/EGL-Registry", (7175594, 393, 516479, 0), "third_party/dawn/third_party/EGL-Registry/src", 4, 8, False),
            "dawn-opengl-registry": ("6af574a14089ccfee87efe230ebcdd8742859813", "https://chromium.googlesource.com/external/github.com/KhronosGroup/OpenGL-Registry", (182913863, 1355, 5520366, 0), "third_party/dawn/third_party/OpenGL-Registry/src", 112, 128, True),
            "dawn-directx-headers": ("980971e835876dc0cde415e8f9bc646e64667bf7", "https://chromium.googlesource.com/external/github.com/microsoft/DirectX-Headers", (2643988, 44, 1093677, 0), "third_party/dawn/third_party/directx-headers/src", 1, 4, False),
            "dawn-directx-shader-compiler": ("189726d8834fb390320dfbc4749d0c64a0e89e83", "https://chromium.googlesource.com/external/github.com/microsoft/DirectXShaderCompiler", (127717449, 18499, 1552384, 3), "third_party/dawn/third_party/directx-shader-compiler/src", 32, 40, True),
            "dawn-glfw3": ("92dcf4ce74f2e2554a98fea09be7c705c17daa5a", "https://chromium.googlesource.com/external/github.com/glfw/glfw", (4861696, 165, 990828, 0), "third_party/dawn/third_party/glfw3/src", 2, 4, False),
            "dawn-webgpu-cts": ("d116bcccd1833369fa3715a6df503c0dd9b0d7fa", "https://chromium.googlesource.com/external/github.com/gpuweb/cts", (57812881, 1330, 5530040, 0), "third_party/dawn/third_party/webgpu-cts", 8, 16, False),
            "dawn-webgpu-headers": ("a1dc77409bb2b8bd80540cbf4b8db219e123e909", "https://chromium.googlesource.com/external/github.com/webgpu-native/webgpu-headers", (782597, 46, 260037, 0), "third_party/dawn/third_party/webgpu-headers/src", 1, 2, False),
        }[name]
        PIN, REMOTE, EXPECTED, RELPATH, pack_mib, meta_mib, SPLIT_FINAL = profile
        SLUG = name
        PACK_LIMIT, META_LIMIT = pack_mib * MIB, meta_mib * MIB
        PARENT = ("third_party/dawn", "0538bada48babf48af3401c0a34706536fd46a3d", "e7c87600bed74a02c153e1fbc0d430fe9386fb92")
        return
    if name == "swiftshader":
        PIN = "cddb5c91b23ff70a1f607ea31610aa0d7f4b5ad5"
        REMOTE = "https://swiftshader.googlesource.com/SwiftShader.git"
        EXPECTED = (1352524302, 14392, 337897177, 9)
        RELPATH, SLUG = "third_party/swiftshader", name
        PACK_LIMIT, META_LIMIT, SPLIT_FINAL = 112 * MIB, 128 * MIB, True
        OVERSIZED = (("tests/regres/testlists/vk-master-NOT_SUPPORTED.txt", "016379ae03701d582062c214b6211801732e5efe", "100644", 337897177),)
        # The oversized object remains one range per dispatch. Ordinary
        # groups use the same proven three-group/3 MiB/s cap as JetStream.
        GROUPS_PER_JOB = 3
        return
    if name == "angle-vk-gl-cts":
        PIN = "dc51d716a70671743b3d339ca283cc66d0e33ec4"
        REMOTE = "https://chromium.googlesource.com/external/github.com/KhronosGroup/VK-GL-CTS"
        EXPECTED = (1706988475, 8539, 78755014, 0)
        RELPATH, SLUG = "third_party/angle/third_party/VK-GL-CTS/src", name
        PARENT = ("third_party/angle", "a7c669049dfa4981aa817c3132148d7e765645e2", "ba604f6dcb9287041e3daaf689d7a24879062f41")
        PACK_LIMIT, META_LIMIT, SPLIT_FINAL = 72 * MIB, 96 * MIB, True
        OVERSIZED = (("android/cts/main/src/vk-main-2024-03-01-part1.txt", "22287910623709be648bfbb3cb7134f0a32a9440", "100644", 78755014), ("android/cts/main/src/vk-main-2024-03-01-part2.txt", "c661342f6bdaf05629190922ca610cff7e79601c", "100644", 67859629))
        # Use the already proven three-group ordinary window; retain range and pace guards.
        GROUPS_PER_JOB = 3
        return
    if name in {"hunspell", "wasm-corpus", "tflite", "catapult", "litert", "jetstream-main", "jetstream-v3"}:
        profile = {
            "hunspell": ("00f6e69c905b30fdf701cdcef6a517582d7e0028", "https://chromium.googlesource.com/chromium/deps/hunspell_dictionaries.git", (291051297, 243, 22310721, 0), "third_party/hunspell_dictionaries", 80, 96),
            "wasm-corpus": ("1df5e50a45db9518a56ebb42cb020a94a090258b", "https://chromium.googlesource.com/v8/fuzzer_wasm_corpus.git", (10908530, 53876, 19809, 0), "testing/libfuzzer/fuzzers/wasm_corpus", 8, 24),
            "tflite": ("961c96e7a721bed97b432b220c91ee567532dd58", "https://chromium.googlesource.com/external/github.com/tensorflow/tensorflow.git", (560321097, 37654, 10349765, 0), "third_party/tflite/src", 128, 160),
            "catapult": ("41561ed5d95bf57917114f37e1523b33c4e031f1", "https://chromium.googlesource.com/catapult.git", (589589078, 8210, 54370856, 1), "third_party/catapult", 192, 224),
            "litert": ("38461529489d6cfb20b152694f05c41d9a566d3e", "https://chromium.googlesource.com/external/github.com/google-ai-edge/LiteRT.git", (359233335, 8057, 49606528, 1), "third_party/litert/src", 160, 192),
            "jetstream-main": ("5fb9b4915f47792e6368d54d79ba3ba85e5600cc", "https://chromium.googlesource.com/external/github.com/WebKit/JetStream.git", (485794303, 962, 67370488, 0), "third_party/jetstream/main", 192, 224),
            "jetstream-v3": ("06785cf861ac44855f168cbbe829278c2802e6de", "https://chromium.googlesource.com/external/github.com/WebKit/JetStream.git", (485754699, 960, 67370488, 0), "third_party/jetstream/v3.0", 192, 224),
        }[name]
        PIN, REMOTE, EXPECTED, RELPATH, pack_mib, meta_mib = profile
        SLUG = name
        PACK_LIMIT, META_LIMIT = pack_mib * MIB, meta_mib * MIB
        SPLIT_FINAL = True
        # JetStream alone has an independently measured 67,370,488-byte blob.
        # Keep the rate/entry limits unchanged; all other profiles remain 64 MiB.
        MAX_CHUNK_BYTES = 65 * MIB if name in {"jetstream-main", "jetstream-v3"} else 64 * MIB
        if name in {"tflite", "catapult", "litert", "jetstream-main", "jetstream-v3"}:
            GROUPS_PER_JOB = 3
        return
    if name != "devtools":
        raise ValueError("Unknown measured large checkout")
    PIN = "40da9a2f224cd64c35cc55d804891e70885339ba"
    REMOTE = "https://chromium.googlesource.com/devtools/devtools-frontend"
    EXPECTED = (398684190, 8874, 19287092, 7)
    RELPATH = "third_party/devtools-frontend/src"
    SLUG = "devtools"
    PACK_LIMIT = 256 * MIB
    META_LIMIT = 256 * MIB
    SPLIT_FINAL = True

class Entry(NamedTuple):
    mode: str
    oid: str
    size: int
    name: str

def git(repo, *args, **options):
    return subprocess.run(["git", "-C", str(repo), "-c", "core.preloadIndex=false",
                           "-c", "index.threads=1", "-c", "pack.threads=1",
                           "-c", "http.followRedirects=false", *args],
                          check=True, **options)

def health(boot):
    if (Path("/proc/sys/kernel/random/boot_id").read_text().strip() != boot
            or Path("/sys/fs/ext4/mmcblk0p1/errors_count").read_text().strip() != "0"):
        raise ValueError("Unexpected host reboot or filesystem errors")

def fetch(repo):
    repo.mkdir()
    git(repo, "init", "-q", "--template=", timeout=8)
    def bound():
        resource.setrlimit(resource.RLIMIT_FSIZE, (PACK_LIMIT, PACK_LIMIT))
    git(repo, "-c", "fetch.unpackLimit=1", "-c", "gc.auto=0", "fetch",
        "--depth=1", "--no-tags", REMOTE, PIN, timeout=FETCH_TIMEOUT, preexec_fn=bound)
    head = git(repo, "rev-parse", "--verify", "FETCH_HEAD^{commit}", timeout=5,
               stdout=subprocess.PIPE).stdout.strip()
    if head.decode("ascii") != PIN:
        raise ValueError("Fetch did not yield exact reviewed commit")
    (repo / ".git/HEAD").write_text(PIN + "\n")
    git(repo, "read-tree", PIN, timeout=20)

def tree_plan(raw):
    if not 0 < len(raw) <= TREE_LIMIT:
        raise ValueError("Large Git tree metadata bound exceeded")
    seen = set()
    entries = []
    totals = [0, 0, 0, 0]
    for line in raw.split(b"\0"):
        if not line:
            continue
        header, tab, key = line.partition(b"\t")
        if not tab:
            raise ValueError("Malformed git tree record")
        mode, kind, sha, size = header.split()
        name = key.decode("utf-8", errors="strict")
        if (not name or len(name) > 1024 or name in seen or not OBJECT.fullmatch(sha)
                or any(p in {"", ".", "..", ".git"} for p in name.split("/"))):
            raise ValueError("Unsafe or duplicate git tree path")
        seen.add(name)
        if mode == b"160000" and kind == b"commit" and size == b"-":
            amount = 0
            totals[3] += 1
        elif mode in (b"100644", b"100755", b"120000") and kind == b"blob" and size.isdigit():
            amount = int(size)
            if amount > EXPECTED[2] or (mode == b"120000" and amount > 4096):
                raise ValueError("Blob exceeds exact verified bound")
            totals[0] += amount
            totals[1] += 1
            totals[2] = max(totals[2], amount)
        else:
            raise ValueError("Unexpected Large Git tree object")
        entries.append(Entry(mode.decode(), sha.decode(), amount, name))
    if tuple(totals) != EXPECTED:
        raise ValueError(f"Large Git tree size/entry counts differ from hosted evidence: {totals}")
    return entries

def groups(entries):
    current = []
    data = 0
    for entry in entries:
        if entry.size > MAX_CHUNK_BYTES:
            raise ValueError("A single blob exceeds the reviewed per-group bound")
        if current and (data + entry.size > MAX_CHUNK_BYTES or len(current) >= MAX_CHUNK_FILES):
            yield current
            current, data = [], 0
        current.append(entry)
        data += entry.size
    if current:
        yield current

def safe_dir(path, dev, create=True):
    if create and not os.path.lexists(path):
        try:
            path.mkdir(mode=0o755)
        except FileExistsError:
            pass
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_dev != dev:
        raise ValueError("Recovery path is not an owned real same-device directory")
    return info

def blob_hash(data):
    return hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()

def safe_link(entry, raw):
    value = os.fsdecode(raw)
    target = posixpath.normpath(posixpath.join(posixpath.dirname(entry.name), value))
    if not value or "\0" in value or value.startswith("/") or target == ".." or target.startswith("../"):
        raise ValueError("Large Git symlink escapes recovery root")
    return value

def existing(entry, path, dev):
    if not os.path.lexists(path):
        return False
    info = path.lstat()
    if info.st_dev != dev or info.st_uid != os.getuid():
        raise ValueError("Recovery content crosses ownership or mount boundary")
    if entry.mode == "160000":
        if not stat.S_ISDIR(info.st_mode) or next(path.iterdir(), None) is not None:
            raise ValueError("Nested placeholder was modified")
    elif entry.mode == "120000":
        if not stat.S_ISLNK(info.st_mode):
            raise ValueError("Recovered link was replaced")
        raw = os.fsencode(os.readlink(path))
        safe_link(entry, raw)
        if blob_hash(raw) != entry.oid:
            raise ValueError("Recovered link does not match pinned object")
    else:
        if (not stat.S_ISREG(info.st_mode) or info.st_size != entry.size
                or bool(info.st_mode & stat.S_IXUSR) != (entry.mode == "100755")):
            raise ValueError("Recovered file type/size/mode differs")
        h = hashlib.sha1(f"blob {entry.size}\0".encode())
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            actual = os.fstat(f.fileno())
            if (actual.st_dev, actual.st_ino, actual.st_size) != (info.st_dev, info.st_ino, info.st_size):
                raise ValueError("Recovered file changed before readback")
            for block in iter(lambda: f.read(MIB // 4), b""):
                h.update(block)
        if h.hexdigest() != entry.oid:
            raise ValueError("Recovered file differs from pinned object")
    return True

def destination(ready, name, dev):
    parent = ready
    p = name.split("/")
    for name in p[:-1]:
        parent /= name
        safe_dir(parent, dev)
    return parent / p[-1]

class Pace:
    def __init__(self):
        self.start = time.monotonic()
        self.bytes = self.entries = 0

    def content(self, amount):
        self.bytes += amount
        time.sleep(max(0, self.bytes / RATE - (time.monotonic() - self.start)))

    def entry(self):
        self.entries += 1
        time.sleep(max(0, self.entries / 500 - (time.monotonic() - self.start)))

def readblob(proc, entry, consume):
    proc.stdin.write(entry.oid.encode() + b"\n")
    proc.stdin.flush()
    header = proc.stdout.readline(200).split()
    if header != [entry.oid.encode(), b"blob", str(entry.size).encode()]:
        raise ValueError("Unexpected blob feeder framing")
    remain = entry.size
    h = hashlib.sha1(f"blob {remain}\0".encode())
    while remain:
        data = proc.stdout.read(min(remain, MIB // 4))
        if not data:
            raise IOError("Short pinned blob")
        remain -= len(data)
        h.update(data)
        consume(data)
    if proc.stdout.read(1) != b"\n" or h.hexdigest() != entry.oid:
        raise ValueError("Blob digest/framing differs")

def put(proc, entry, target, dev, pace, temps):
    pace.entry()
    if existing(entry, target, dev):
        return
    if entry.mode == "160000":
        target.mkdir(mode=0o755)
        return
    if entry.mode == "120000":
        acc = bytearray()
        readblob(proc, entry, acc.extend)
        target.symlink_to(safe_link(entry, bytes(acc)))
    else:
        fd, name = tempfile.mkstemp(prefix="blob.", dir=temps)
        try:
            with os.fdopen(fd, "wb") as f:
                def copy(block):
                    pace.content(len(block))
                    if f.write(block) != len(block):
                        raise IOError("Short paced write")
                readblob(proc, entry, copy)
            os.chmod(name, 0o755 if entry.mode == "100755" else 0o644)
            os.link(name, target, follow_symlinks=False)
        finally:
            os.unlink(name)
    if not existing(entry, target, dev):
        raise ValueError("Placed file not visible after write")

def oversize_record(entry, target, info):
    return json.dumps({"pin": PIN, "path": entry.name, "oid": entry.oid,
                       "size": entry.size, "device": info.st_dev,
                       "inode": info.st_ino}, sort_keys=True)

def stage_oversized(repo, entry, ready, scratch, dev, boot):
    """Place at most one verified 64 MiB range per invocation, into owned scratch."""
    target = destination(ready, entry.name, dev)
    marker = scratch / ("oversize-complete-" + entry.oid + ".json")
    part = scratch / ("oversize-" + entry.oid + ".part")
    if os.path.lexists(target):
        info = target.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_dev != dev or
                info.st_uid != os.getuid() or info.st_size != entry.size or
                stat.S_IMODE(info.st_mode) != 0o644):
            raise ValueError("Unexpected oversized file already in staging")
        receipt = oversize_record(entry, target, info)
        if not text_record(marker, receipt):
            if not existing(entry, target, dev):
                raise ValueError("Interrupted oversized placement failed verification")
            write_record(marker, receipt)
        if os.path.lexists(part):
            p = part.lstat()
            if (p.st_dev, p.st_ino) != (info.st_dev, info.st_ino):
                raise ValueError("Unrecognized oversized partial preserved")
            part.unlink()
        return False
    if os.path.lexists(marker):
        raise ValueError("Oversized completion receipt without its file")
    if not os.path.lexists(part):
        fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        os.close(fd)
    info = part.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_dev != dev or stat.S_IMODE(info.st_mode) not in (0o600, 0o644)
            or info.st_nlink != 1 or info.st_size > entry.size
            or (info.st_size != entry.size and info.st_size % MAX_CHUNK_BYTES)):
        raise ValueError("Unrecognized or interrupted oversized partial preserved")
    count = (entry.size + MAX_CHUNK_BYTES - 1) // MAX_CHUNK_BYTES
    current = (info.st_size + MAX_CHUNK_BYTES - 1) // MAX_CHUNK_BYTES
    # Hash the entire immutable blob in tmpfs, retaining only the next range.
    # All earlier receipt digests are independently re-derived from this blob.
    digests = [hashlib.sha256() for _ in range(count)]
    buf = bytearray()
    position = 0
    def consume(block):
        nonlocal position
        while block:
            ix = position // MAX_CHUNK_BYTES
            n = min(len(block), MAX_CHUNK_BYTES - (position % MAX_CHUNK_BYTES))
            segment, block = block[:n], block[n:]
            digests[ix].update(segment)
            if ix == current:
                buf.extend(segment)
            position += n
    proc = subprocess.Popen(["git", "-C", str(repo), "cat-file", "--batch"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        readblob(proc, entry, consume)
    finally:
        proc.stdin.close()
        if proc.wait(timeout=10):
            raise ValueError("Oversized object feeder failed")
    if position != entry.size:
        raise ValueError("Wrong oversized object length")
    def range_receipt(ix):
        return json.dumps({"pin": PIN, "oid": entry.oid, "path": entry.name,
                           "index": ix, "start": ix * MAX_CHUNK_BYTES,
                           "end": min((ix + 1) * MAX_CHUNK_BYTES, entry.size),
                           "sha256": digests[ix].hexdigest(), "inode": info.st_ino,
                           "device": dev}, sort_keys=True)
    def receipt_path(ix):
        return scratch / f"oversize-{entry.oid}-{ix:03d}.json"
    for ix in range(current):
        if not text_record(receipt_path(ix), range_receipt(ix)):
            raise ValueError("Oversized partial lacks a verified range receipt; preserved")
    if current < count:
        if os.path.lexists(receipt_path(current)):
            raise ValueError("Oversized receipt extends beyond verified partial")
        expected = min(MAX_CHUNK_BYTES, entry.size - info.st_size)
        if len(buf) != expected or hashlib.sha256(buf).digest() != digests[current].digest():
            raise ValueError("Oversized range length/hash mismatch")
        health(boot)
        fd = os.open(part, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "r+b") as f:
            now = os.fstat(f.fileno())
            if (now.st_dev, now.st_ino, now.st_size) != (dev, info.st_ino, info.st_size):
                raise ValueError("Oversized partial changed")
            f.seek(info.st_size)
            pace = Pace()
            for i in range(0, len(buf), MIB // 4):
                b = buf[i:i + MIB // 4]
                pace.content(len(b))
                if f.write(b) != len(b):
                    raise IOError("Short oversized range write")
            f.flush()
            os.fsync(f.fileno())
            f.seek(info.st_size)
            h = hashlib.sha256()
            left = expected
            while left:
                b = f.read(min(left, MIB // 4))
                if not b:
                    raise IOError("Oversized range readback short")
                left -= len(b)
                h.update(b)
            if h.digest() != digests[current].digest():
                raise IOError("Oversized range readback checksum differs")
        health(boot)
        write_record(receipt_path(current), range_receipt(current))
        print(f"stage={SLUG}-oversize-range-verified oid={entry.oid} range={current+1}/{count} bytes={expected}", flush=True)
        return True
    # Finalization is deliberately its own read-only verification pass before
    # an exclusive hard link places the complete pinned object in scratch.
    os.chmod(part, 0o644)
    if not existing(entry, part, dev):
        raise ValueError("Oversized final full-object hash failed")
    health(boot)
    os.link(part, target, follow_symlinks=False)
    info = target.lstat()
    write_record(marker, oversize_record(entry, target, info))
    part.unlink()
    print(f"stage={SLUG}-oversize-file-verified oid={entry.oid} path={entry.name} bytes={entry.size}", flush=True)
    return True

def text_record(path, expected):
    if os.path.lexists(path):
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_size > 4096:
            raise ValueError("Unexpected recovery receipt")
        if path.read_text() != expected:
            raise ValueError("Recovery receipt differs from pinned plan")
        return True
    return False

def write_record(path, content):
    fd, name = tempfile.mkstemp(prefix=".receipt.", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.link(name, path, follow_symlinks=False)
    finally:
        os.unlink(name)

def install_git(repo, ready, scratch, dev, boot):
    temp = Path(tempfile.mkdtemp(prefix="git-stage.", dir=scratch))
    paced = Pace()
    def copy(a, b):
        if not stat.S_ISREG(os.stat(a, follow_symlinks=False).st_mode):
            raise ValueError("Unexpected temporary Git file type")
        with open(a, "rb") as source, open(b, "xb") as target:
            for chunk in iter(lambda: source.read(MIB // 4), b""):
                if paced.bytes + len(chunk) > META_LIMIT:
                    raise ValueError("Large Git metadata exceeds measured staging allowance")
                paced.content(len(chunk))
                if target.write(chunk) != len(chunk):
                    raise IOError("Short Git metadata copy")
        return b
    try:
        shutil.copytree(repo / ".git", temp / "data", symlinks=True, copy_function=copy)
        health(boot)
        if os.path.lexists(ready / ".git"):
            raise ValueError("Unexpected preexisting staged Git metadata")
        os.rename(temp / "data", ready / ".git")
    finally:
        shutil.rmtree(temp)
    head = git(ready, "rev-parse", "--verify", "HEAD", stdout=subprocess.PIPE,
               timeout=8).stdout.strip()
    if head.decode("ascii") != PIN:
        raise ValueError("Staged detached HEAD does not match reviewed pin")
    git(ready, "diff-index", "--cached", "--quiet", PIN, "--", timeout=12)
    print(f"stage={SLUG}-git-metadata-verified bytes={paced.bytes}", flush=True)

def main(root, boot):
    src = root / "src"
    dest = src / RELPATH
    if dest.parent.resolve(strict=not NATIVE) != dest.parent:
        raise ValueError("Large checkout target parent resolves through a link")
    dev = src.stat().st_dev
    if NATIVE:
        # Generated source destinations are not Chromium gitlinks. Only exact
        # reviewed version scripts and pinned root may authorize their creation.
        head = git(src, "rev-parse", "--verify", "HEAD", stdout=subprocess.PIPE, timeout=5).stdout.strip()
        if head.decode("ascii") != ROOT_PIN:
            raise ValueError("Native source root HEAD differs")
        for rel, digest in (("tools/clang/scripts/update.py", "14a51945c313a9eb5d01b2a14963535552fa58e8"),
                            ("tools/rust/update_rust.py", "43e270c12fb115d025e28fb420d86350af2b259b")):
            path = src / rel
            if path.resolve(strict=True) != path or not path.is_file() or path.stat().st_dev != dev:
                raise ValueError("Native version script is not a regular checkout file")
            actual = git(src, "hash-object", "--no-filters", "--", rel, stdout=subprocess.PIPE, timeout=5).stdout.strip()
            if actual.decode("ascii") != digest:
                raise ValueError("Native version script does not match reviewed pin")
        safe_dir(src / "third_party", dev, False)
        if SLUG in RUST_SUBMODULE_PROFILES:
            # The generated Rust base must still be the exact pre-cherry-pick
            # checkout. Validate both Git's pinned gitlink and .gitmodules;
            # generated root paths are not Chromium gitlinks.
            parent = src / "third_party/rust-src"
            safe_dir(parent, dev, False)
            base = "96a18bf5ffa2b24f9cf3d1c731a9eb121c1acad9"
            if git(parent, "rev-parse", "--verify", "HEAD", stdout=subprocess.PIPE, timeout=5).stdout.strip() != base.encode():
                raise ValueError("Installed Rust base revision differs")
            manifest = parent / ".gitmodules"
            if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_dev != dev:
                raise ValueError("Rust submodule manifest is not a regular same-device file")
            digest = git(parent, "hash-object", "--no-filters", "--", ".gitmodules", stdout=subprocess.PIPE, timeout=5).stdout.strip()
            if digest != b"bbd05e8b2de2b1f5cef037adeb9adf3ac7dc536f":
                raise ValueError("Rust submodule manifest hash differs")
            if SLUG.startswith("rust-tpde-"):
                # Nested TPDE submodule: anchor its installed parent to the exact
                # Rust root gitlink, then verify TPDE's own pinned manifest.
                tpde_pin = "9779acf4ada3736e779391da1e4b3369dba08024"
                parent_link = git(parent, "ls-tree", "-z", base, "--", "src/tpde",
                                  stdout=subprocess.PIPE, timeout=6).stdout
                if parent_link != f"160000 commit {tpde_pin}\tsrc/tpde\0".encode():
                    raise ValueError("Rust root TPDE gitlink differs")
                parent = parent / "src/tpde"
                safe_dir(parent, dev, False)
                if parent.resolve(strict=True) != parent:
                    raise ValueError("TPDE parent resolves through a link")
                base = tpde_pin
                if git(parent, "rev-parse", "--verify", "HEAD", stdout=subprocess.PIPE, timeout=5).stdout.strip() != base.encode():
                    raise ValueError("Installed TPDE parent revision differs")
                manifest = parent / ".gitmodules"
                if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_dev != dev:
                    raise ValueError("TPDE submodule manifest is not a regular same-device file")
                digest = git(parent, "hash-object", "--no-filters", "--", ".gitmodules", stdout=subprocess.PIPE, timeout=5).stdout.strip()
                if digest != b"d5dc0900c97f85e69456373989cbd3613797cfa1":
                    raise ValueError("TPDE submodule manifest hash differs")
            child = str(dest.relative_to(parent))
            link = git(parent, "ls-tree", "-z", base, "--", child, stdout=subprocess.PIPE, timeout=6).stdout
            if link != f"160000 commit {PIN}\t{child}\0".encode():
                raise ValueError("Rust parent gitlink differs from exact measured pin")
            # The base staging helper creates gitlink placeholders. Do not
            # fabricate a missing child or overwrite an existing repository.
            safe_dir(dest, dev, False)
        if SLUG in {"crubit-native-source", "bindgen-native-source", "crubit-abseil-source"}:
            safe_dir(dest.parent, dev)
        if SLUG == "crubit-abseil-source":
            # Abseil tag 20260526.0 is locked to the exact commit by hosted
            # evidence and pinned independently in the Chromium/Crubit files.
            script = src / "tools/rust/build_crubit.py"
            if script.is_symlink() or not script.is_file() or script.stat().st_dev != dev:
                raise ValueError("Crubit build script is not a regular same-device file")
            digest = git(src, "hash-object", "--no-filters", "--", "tools/rust/build_crubit.py", stdout=subprocess.PIPE, timeout=5).stdout.strip()
            if digest != b"eeb4916c4e4799c4fd93e99b0c661aebea489c41":
                raise ValueError("Crubit build script pin differs")
            crubit = dest.parent / "crubit"
            safe_dir(crubit, dev, False)
            if crubit.resolve(strict=True) != crubit:
                raise ValueError("Crubit source resolves through a link")
            if git(crubit, "rev-parse", "--verify", "HEAD", stdout=subprocess.PIPE, timeout=5).stdout.strip() != b"6cdbd6b427cbaf539e32c84d8df42a4830981304":
                raise ValueError("Crubit source HEAD differs")
            manifest = crubit / "MODULE.bazel"
            if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_dev != dev:
                raise ValueError("Crubit manifest not a regular same-device file")
            digest = git(crubit, "hash-object", "--no-filters", "--", "MODULE.bazel", stdout=subprocess.PIPE, timeout=5).stdout.strip()
            if digest != b"0dfd830f4f3a0cf139c4d64e5390bf09b040d0ae":
                raise ValueError("Crubit Abseil manifest differs")
        safe_dir(dest.parent, dev, False)
        original = safe_dir(dest, dev)
    else:
        safe_dir(dest.parent, dev, False)
        original = safe_dir(dest, dev, False)
    if next(dest.iterdir(), None) is not None:
        raise ValueError("Large checkout destination is not an empty placeholder; preserved")
    if NATIVE:
        rel, link = RELPATH, None
    elif PARENT:
        parent_path, parent_pin, deps_blob = PARENT
        parent = src / parent_path
        safe_dir(parent, dev, False)
        if parent.resolve(strict=True) != parent:
            raise ValueError("Nested parent resolves through a link")
        parent_link = git(src, "ls-tree", "-z", ROOT_PIN, "--", parent_path,
                          stdout=subprocess.PIPE, timeout=6).stdout
        if parent_link != f"160000 commit {parent_pin}\t{parent_path}\0".encode():
            raise ValueError("Root gitlink for nested parent differs")
        head = git(parent, "rev-parse", "--verify", "HEAD", stdout=subprocess.PIPE, timeout=5).stdout.strip()
        if head.decode("ascii") != parent_pin:
            raise ValueError("Installed nested parent pin differs")
        deps = parent / "DEPS"
        if not deps.is_file() or deps.is_symlink():
            raise ValueError("Unexpected nested DEPS type")
        digest = git(parent, "hash-object", "--no-filters", "--", "DEPS", stdout=subprocess.PIPE, timeout=5).stdout.strip()
        if digest.decode("ascii") != deps_blob:
            raise ValueError("Installed nested DEPS hash differs")
        rel = str(Path(RELPATH).relative_to(parent_path))
        link = git(parent, "ls-tree", "-z", parent_pin, "--", rel,
                   stdout=subprocess.PIPE, timeout=6).stdout
    else:
        rel = RELPATH
        link = git(src, "ls-tree", "-z", ROOT_PIN, "--", rel,
                   stdout=subprocess.PIPE, timeout=6).stdout
    if not NATIVE and link != f"160000 commit {PIN}\t{rel}\0".encode():
        raise ValueError("Pinned Git tree disagrees with measured checkout plan")
    scratch = root / f".chromium-{SLUG}-stage-{PIN}"
    if not os.path.lexists(scratch):
        scratch.mkdir(mode=0o700)
    info = safe_dir(scratch, dev, False)
    if stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError("Recovery scratch mode changed")
    ready = scratch / "ready"
    safe_dir(ready, dev)
    if os.path.lexists(ready / ".git"):
        raise ValueError("Previous metadata finalization interrupted; verify before touching")
    health(boot)
    with tempfile.TemporaryDirectory(dir="/dev/shm", prefix=f"chromium-{SLUG}-fetch.") as td:
        repo = Path(td) / SLUG
        fetch(repo)
        raw = git(repo, "ls-tree", "-r", "-l", "-z", PIN, timeout=15,
                  stdout=subprocess.PIPE).stdout
        entries = tree_plan(raw)
        large = [e for e in entries if e.size > MAX_CHUNK_BYTES]
        if tuple((e.name, e.oid, e.mode, e.size) for e in large) != OVERSIZED:
            raise ValueError("Oversized Git blobs do not match exact hosted receipt")
        batch = list(groups(e for e in entries if e.size <= MAX_CHUNK_BYTES))
        stamp = json.dumps({"pin": PIN, "listing": hashlib.sha256(raw).hexdigest(),
                            "device": original.st_dev, "inode": original.st_ino, "chunks": len(batch)}, sort_keys=True)
        if not text_record(scratch / "plan.json", stamp):
            if next(ready.iterdir(), None) is not None:
                raise ValueError("Unrecognized prior recovery data preserved")
            write_record(scratch / "plan.json", stamp)
        for entry in large:
            if stage_oversized(repo, entry, ready, scratch, dev, boot):
                return
        todo = []
        for ix, group in enumerate(batch):
            receipt = json.dumps({"plan": stamp, "index": ix, "entries": len(group),
                                  "bytes": sum(x.size for x in group)}, sort_keys=True)
            path = scratch / f"done-{ix:03d}.json"
            if not text_record(path, receipt):
                todo.append((ix, group, path, receipt))
        print(f"stage={SLUG}-recovery-resume total_chunks={len(batch)} remaining_chunks={len(todo)}", flush=True)
        pace = Pace()
        with tempfile.TemporaryDirectory(dir=scratch, prefix=".attempt.") as temps:
            proc = subprocess.Popen(["git", "-C", str(repo), "cat-file", "--batch"],
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            try:
                for ix, group, receipt_path, receipt in todo[:GROUPS_PER_JOB]:
                    health(boot)
                    for j, entry in enumerate(group):
                        if j % 256 == 0:
                            health(boot)
                        put(proc, entry, destination(ready, entry.name, dev), dev, pace, Path(temps))
                    health(boot)
                    write_record(receipt_path, receipt)
                    print(f"stage={SLUG}-chunk-verified chunk={ix} entries={len(group)} bytes={sum(x.size for x in group)}", flush=True)
            finally:
                proc.stdin.close()
                if proc.wait(timeout=10):
                    raise ValueError("Pinned object feeder failed")
        if len(todo) > GROUPS_PER_JOB:
            print(f"stage={SLUG}-deferred remaining_chunks={len(todo)-GROUPS_PER_JOB} paced_bytes={pace.bytes}", flush=True)
            return
        if SPLIT_FINAL and todo:
            print(f"stage={SLUG}-metadata-deferred paced_bytes={pace.bytes}", flush=True)
            return
        health(boot)
        install_git(repo, ready, scratch, dev, boot)
        now = safe_dir(dest, dev, False)
        if now.st_ino != original.st_ino or next(dest.iterdir(), None) is not None:
            raise ValueError("Large checkout placeholder changed, not replacing it")
        os.rename(ready, dest)
        head = git(dest, "rev-parse", "--verify", "HEAD", stdout=subprocess.PIPE,
                   timeout=8).stdout.strip()
        if head.decode("ascii") != PIN:
            raise ValueError("Placed checkout HEAD differs")
        health(boot)
        print(f"stage=dependency-placed-and-verified path=src/{RELPATH} pin={PIN}", flush=True)

if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        raise SystemExit("Expected root and boot context plus optional measured profile")
    set_profile(sys.argv[3] if len(sys.argv) == 4 else "dawn")
    main(Path(sys.argv[1]), sys.argv[2])
