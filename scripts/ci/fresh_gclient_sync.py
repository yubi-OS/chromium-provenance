#!/usr/bin/env python3
"""Pinned gclient normal sync with explicit deferral of separately built inputs.

Do not modify .gclient or DEPS; leave every unrelated dependency to upstream.
The filter runs before gclient constructs or cleans GCS output directories.
"""
import hashlib, json, os, stat, subprocess, sys
from pathlib import Path

PIN="320e043c27115e490236803d38a3bac84239eff5"
DEPOT="f16280dcfa3b87960a46ddd57f019f0f6a66c683"
DEPS={
    "src":(PIN,"28fd564cb21d0747a8b448ce59fb72045f32912d"),
    "src/third_party/dawn":("0538bada48babf48af3401c0a34706536fd46a3d","e7c87600bed74a02c153e1fbc0d430fe9386fb92"),
    "src/third_party/devtools-frontend/src":("40da9a2f224cd64c35cc55d804891e70885339ba","bf0100b16ec729bcbfb4697dbaf2def6462a99fd"),
}
# The ordinary jobs supplying each omitted object are deliberately explicit.
RULES={
    "src":{
        "src/build/linux/debian_bullseye_arm64-sysroot":("gcs","host-arm64-sysroot"),
        "src/build/linux/debian_bullseye_amd64-sysroot":("gcs","prepare-sysroot"),
        "src/buildtools/linux64-format":("gcs","native-clang-format"),
        "src/third_party/node/linux":("gcs","host-pinned-node"),
        "src/third_party/node/node_modules":("gcs","host-root-npm"),
        "src/third_party/llvm-build/Release+Asserts":("gcs","host-clang-resources/native-llvm"),
        "src/third_party/rust-toolchain":("gcs","native-rust-install"),
        "src/third_party/llvm-libclang":("gcs","native-metagen"),
        "src/third_party/cpython3/host":("cipd","host-cpython"),
    },
    "src/third_party/dawn":{
        "src/third_party/dawn/tools/golang/linux-arm64":("cipd","host-dawn-go"),
    },
    "src/third_party/devtools-frontend/src":{
        "src/third_party/devtools-frontend/src/third_party/esbuild":("cipd","host-devtools-esbuild"),
        "src/third_party/devtools-frontend/src/node_modules":("gcs","host-devtools-node"),
    },
}
DEPOT_FILES={
    "gclient.py":"dac8d4bed3fd8ba11ac8a54de18600d41e221a13",
    "gclient_eval.py":"52ab4cf9610c9739c2f25a257dea3677c0213d83",
    "gclient_scm.py":"11908e9d0c9d39bf0f8cee8d1a49b48dafb6839b",
    "gclient_utils.py":"0bc9c9f8fce67c3cd3eea1e5ddbb096c1d5a4de3",
    "vpython3":"baf0659275815664e8b2813590ce0dbe8b09ffe7",
    "vpython.toml":"89b9dd44ec8663a40097ef3e4c095a2f7935deb1",
    "vpython.toml.uv.lock":"3980b88b67b2d565750b88155fb0c2d06dc88470",
}
def command(*args):return subprocess.check_output(args,text=True,timeout=30).strip()
def blob(path):
    st=path.lstat()
    if not stat.S_ISREG(st.st_mode) or path.resolve()!=path or st.st_uid!=os.getuid() or st.st_size>2*1024**2:
        raise ValueError("Unexpected pinned parser input "+str(path))
    raw=path.read_bytes()
    return hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
def verify_parent(root,parent):
    pin,expected=DEPS[parent];p=root/parent
    if command("git","-C",str(p),"rev-parse","--verify","HEAD")!=pin or blob(p/"DEPS")!=expected:
        raise ValueError("Pinned dependency parent differs: "+parent)
def filter_deps(parent,deps):
    rules=RULES.get(parent)
    if rules is None:return deps,{}
    if not set(rules)<=set(deps):
        raise ValueError("Pinned dependency declarations missing for "+parent)
    for name,(kind,_) in rules.items():
        if not isinstance(deps[name],dict) or deps[name].get("dep_type")!=kind:
            raise ValueError("Deferred dependency type differs: "+name)
    return {n:v for n,v in deps.items() if n not in rules},{n:{"type":kind,"stage":stage} for n,(kind,stage) in rules.items()}
def verify_depot(root):
    depot=root/"depot_tools"
    if command("git","-C",str(depot),"rev-parse","HEAD")!=DEPOT:raise ValueError("Depot tools pin differs")
    for name,h in DEPOT_FILES.items():
        if blob(depot/name)!=h:raise ValueError("Depot tools source differs: "+name)
    return depot
def main():
    root=Path(sys.argv[1])
    if root!=Path("/srv/chromium-ci/chromium-build") or root.resolve()!=root:
        raise ValueError("Unexpected sync root")
    depot=verify_depot(root);verify_parent(root,"src");os.chdir(root)
    sys.path.insert(0,str(depot))
    import gclient
    original=gclient.Dependency._deps_to_objects
    observed={}
    def select(self,deps,use_relative_paths):
        parent=self.name
        if parent in RULES:
            verify_parent(root,parent)
            retained,omitted=filter_deps(parent,deps)
            observed[parent]=omitted
            print("stage=fresh-gclient-deferred "+json.dumps({"parent":parent,"entries":omitted},sort_keys=True),flush=True)
            return original(self,retained,use_relative_paths)
        return original(self,deps,use_relative_paths)
    gclient.Dependency._deps_to_objects=select
    # Single worker/normal upstream sync; no force, no deletion option and no
    # disable-all-CIPD/GCS shortcut. All selected inputs have dedicated later jobs.
    result=gclient.CMDsync(gclient.OptionParser(),["--nohooks","--noprehooks","--no-history","--jobs","1"])
    if result or set(observed)!=set(RULES):raise ValueError("Ordinary dependency sync or exact deferral coverage incomplete")
    for parent in observed:verify_parent(root,parent)
    print("FRESH_GCLIENT_DEFERRED_JSON="+json.dumps(observed,sort_keys=True,separators=(",",":")),flush=True)
if __name__=="__main__":main()
