#!/usr/bin/env python3
"""Create/verify exact 43-patch fresh source receipt, independently of legacy chip transitions."""
import hashlib,json,os,stat,subprocess,sys,tempfile
from pathlib import Path
ROOT_PIN="320e043c27115e490236803d38a3bac84239eff5"
TREE="4d3c2fd302469c3e7a99d70e4e6a927f91caf7c1"
def check(x,msg):
    if not x:raise ValueError(msg)
def sha(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def canonical(r):return (json.dumps(r,sort_keys=True,separators=(",",":"))+"\n").encode()
def receipt_data(root,patches,tree_lines):
    src=root/"src";dev=src.stat().st_dev
    check(len(patches)==43 and len(set(p.name for p in patches))==43,"Unexpected patch series")
    check(tree_lines==["499a4c36f2d7f6984b7dab568d1bfc47448907a9",TREE],"Overlay verifier returned unexpected tree")
    return {"schema":1,"pin":ROOT_PIN,"overlay":TREE,"patches":{p.name:sha(p) for p in patches},"path":str(src),"device":dev,"inode":src.stat().st_ino}
def validate(root,repo,mode,boot):
    check(mode in ("create","verify"),"Unexpected receipt mode")
    check(root==Path("/srv/chromium-ci/chromium-build") and root.resolve()==root,"Unexpected build root")
    src=root/"src";s=src.lstat()
    check(stat.S_ISDIR(s.st_mode) and src.resolve()==src and s.st_uid==os.getuid(),"Unexpected source directory")
    check(subprocess.check_output(["findmnt","-n","-o","SOURCE,FSTYPE,UUID","-T",src],text=True).strip()=="/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd","Unexpected source backing")
    check(subprocess.check_output(["findmnt","-n","-o","FSTYPE","-T","/dev/shm"],text=True).strip()=="tmpfs","Unexpected proof backing")
    def health():
        check(Path("/proc/sys/kernel/random/boot_id").read_text().strip()==boot and Path("/sys/fs/ext4/mmcblk0p1/errors_count").read_text().strip()=="0","Host boot or filesystem changed")
    health()
    patches=sorted((repo/"patches/patches-159").glob("0*.patch"))
    check(len(patches)==43 and all(p.is_file() and not p.is_symlink() for p in patches),"Unexpected patch inventory")
    with tempfile.TemporaryDirectory(dir="/dev/shm",prefix="fresh-overlay-") as t:
        ev=Path(t)
        subprocess.run(["bash",str(repo/"scripts/ci/verify_guarded_release_overlay_43.sh"),str(src),ROOT_PIN,str(ev),"fresh",*map(str,patches)],check=True,timeout=120)
        raw=canonical(receipt_data(root,patches,(ev/"chip-transition-trees.txt").read_text().splitlines()))
    health();target=root/".antimony-source-overlay-43.json"
    if os.path.lexists(target):
        q=target.lstat()
        check(stat.S_ISREG(q.st_mode) and target.resolve()==target and q.st_nlink==1 and q.st_uid==os.getuid()
              and q.st_dev==s.st_dev and target.read_bytes()==raw,"Existing source receipt differs; preserve it")
    elif mode=="create":
        with target.open("xb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
    else:raise ValueError("Fresh source receipt absent")
    health();print("stage=fresh-source-overlay-verified sha256="+hashlib.sha256(raw).hexdigest(),flush=True)
if __name__=="__main__":validate(Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3],sys.argv[4])
