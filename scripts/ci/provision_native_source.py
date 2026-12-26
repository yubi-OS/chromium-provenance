#!/usr/bin/env python3
"""Drive one reviewed native-source profile to completion; do not enter repair mode."""
import hashlib, importlib.util, json, os, stat, subprocess, sys, time
from pathlib import Path

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location("measured_source",HERE/"stage_large_dawn.py")
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
RUST_PREPARED="41b321963cf979d564d4bb447d9a09347664659f"
RUST_PREPARED_TREE="d4617340246e3c71b77684125731f2152f4d9185"
BASES=("rust-native-source","llvm-native-source","crubit-native-source","bindgen-native-source","crubit-abseil-source")
def require(cond,msg):
    if not cond:raise ValueError(msg)
def allowed_prepared(profile,actual,allow_prepared):
    return allow_prepared and profile=='rust-native-source' and actual==RUST_PREPARED
def head(path):
    return subprocess.check_output(["git","-C",str(path),"rev-parse","--verify","HEAD"],text=True,timeout=10).strip()
def checked_dir(p,dev):
    s=p.lstat()
    require(stat.S_ISDIR(s.st_mode) and p.resolve()==p and s.st_uid==os.getuid() and s.st_dev==dev,"Unexpected source directory "+str(p))
    return s
def persist(p,data,dev):
    raw=(json.dumps(data,sort_keys=True,separators=(",",":"))+"\n").encode()
    if os.path.lexists(p):
        s=p.lstat()
        require(stat.S_ISREG(s.st_mode) and not p.is_symlink() and s.st_uid==os.getuid()
                and s.st_dev==dev and s.st_nlink==1 and p.read_bytes()==raw,"Existing source receipt differs: "+str(p))
    else:
        with p.open("xb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
def progress(profile,rel,pin,returncode,output):
    require(returncode==0,"Native source staging failed; do not retry without diagnosis")
    marker=f"stage=dependency-placed-and-verified path=src/{rel} pin={pin}"
    lines=output.splitlines()
    if marker in lines:return "complete"
    deferred=(f"stage={profile}-deferred ",f"stage={profile}-metadata-deferred ",f"stage={profile}-oversize-range-verified ",f"stage={profile}-oversize-file-verified ")
    require(any(line.startswith(deferred) for line in lines),"No verified deferred-progress marker")
    return "deferred"
def main(root,profile):
    require(profile in BASES or profile in m.RUST_SUBMODULE_PROFILES,"Not a normal native source profile")
    m.set_profile(profile)
    require(root==Path("/srv/chromium-ci/chromium-build") and root.resolve()==root,"Wrong source root")
    require(os.environ.get("RUNNER_NAME")=="ubuntu" and os.uname().machine=="aarch64","Wrong runner")
    dev=root.stat().st_dev
    require(subprocess.check_output(["findmnt","-n","-o","SOURCE,FSTYPE,UUID","-T",root],text=True).strip()
            =="/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd","Wrong build volume")
    require(subprocess.check_output(["findmnt","-n","-o","FSTYPE","-T","/dev/shm"],text=True).strip()=="tmpfs","Wrong scratch volume")
    src=root/"src";checked_dir(src,dev)
    require(head(src)==m.ROOT_PIN,"Wrong Chromium source revision")
    require(subprocess.check_output(["git","-C",src,"hash-object","--no-filters","DEPS"],text=True,timeout=15).strip()=="28fd564cb21d0747a8b448ce59fb72045f32912d","Wrong dependency manifest")
    boot=Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    m.health(boot)
    receipts=root/".antimony-native-source-receipts"
    if not os.path.lexists(receipts):receipts.mkdir(mode=0o700)
    checked_dir(receipts,dev);dest=src/m.RELPATH;receipt=receipts/(profile+".json")
    def evidence(allow_prepared=False):
        s=checked_dir(dest,dev)
        actual=head(dest)
        if actual!=m.PIN:
            require(allowed_prepared(profile,actual,allow_prepared),
                    "Native source HEAD differs")
            require(subprocess.check_output(["git","-C",dest,"rev-parse","HEAD^{tree}"],text=True,timeout=10).strip()==RUST_PREPARED_TREE,
                    "Prepared Rust source tree differs")
            require(subprocess.run(["git","-C",dest,"merge-base","--is-ancestor",m.PIN,RUST_PREPARED],timeout=10).returncode==0,
                    "Prepared Rust source has no original pinned ancestor")
        # The already-owned base checkout receipt remains immutable. Only the
        # exact reviewed later Rust commit/tree may satisfy a resume, never
        # a different HEAD, and never a fresh receipt without an existing one.
        tree=subprocess.check_output(["git","-C",dest,"rev-parse",m.PIN+"^{tree}"],text=True,timeout=10).strip()
        return {"profile":profile,"pin":m.PIN,"tree":tree,"device":dev,"inode":s.st_ino,
                "path":m.RELPATH,"root_pin":m.ROOT_PIN}
    if os.path.lexists(receipt):
        # Receipts are same-owned installed source proofs, not permission to adopt an unrelated tree.
        persist(receipt,evidence(allow_prepared=True),dev);m.health(boot)
        print("stage=native-source-receipt-verified",profile,flush=True);return
    if os.path.lexists(dest):
        checked_dir(dest,dev)
        if any(dest.iterdir()):
            raise ValueError("Existing nonempty native source without normal receipt preserved; use approved legacy resume or clean owned checkout")
    # Existing verified chunk writer sets the measured groups/rate and exact Git object bounds.
    # Only a successful explicit deferred marker permits another bounded stage.
    for attempt in range(1,49):
        m.health(boot)
        result=subprocess.run(["timeout","--kill-after=10s","420s","nice","-n","19","ionice","-c3",sys.executable,"-I","-B",str(HERE/"stage_large_dawn.py"),str(root),boot,profile],
                              text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        print(result.stdout,flush=True)
        state=progress(profile,m.RELPATH,m.PIN,result.returncode,result.stdout)
        m.health(boot)
        if state=="complete":
            persist(receipt,evidence(),dev)
            print("stage=native-source-receipt-created",profile,flush=True);return
        time.sleep(5)
    raise ValueError("Native source staging reached 48 successful bounded stages without completion; preserve progress")
if __name__=="__main__":main(Path(sys.argv[1]),sys.argv[2])
