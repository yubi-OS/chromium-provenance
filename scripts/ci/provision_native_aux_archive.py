#!/usr/bin/env python3
"""Complete all reviewed auxiliary archive stages; reuse only byte-verified outputs."""
import hashlib,importlib.util,json,os,re,stat,subprocess,sys,time
from pathlib import Path

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location("aux_archive",HERE/"stage_native_aux_archive.py")
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
def digest(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def read(p,dev,limit=1024**2):
    st=p.lstat()
    if not stat.S_ISREG(st.st_mode) or p.resolve()!=p or st.st_uid!=os.getuid() or st.st_dev!=dev or st.st_nlink!=1 or st.st_size>limit:
        raise ValueError("Unexpected auxiliary receipt "+str(p))
    return json.loads(p.read_bytes())
def owned_build(root,dest,dev):
    """Generated libxml2 output is allowed only under the exact fresh A2 plan."""
    build=dest/"build";base.realdir(build,dev)
    inter=root/"src/third_party/rust-toolchain-intermediate"
    plan=inter/".antimony-a2-fresh-plan.json"
    read(plan,dev)
    owner=read(build/".antimony-a2-owner.json",dev)
    expected={"plan":digest(plan),"lane":"libxml2","path":str(build),"source":str(dest),"prefix":str(build/"install")}
    if owner!=expected:raise ValueError("Unowned libxml2 build output preserved")
def verify(root,boot,key):
    profile=base.PROFILES[key];dest=root/"src/third_party/llvm-build-tools"/profile["name"];dev=root.stat().st_dev
    st=base.realdir(dest,dev);base.health(boot)
    receipt=read(dest/".antimony-archive-receipt.json",dev)
    marker=dest/".antimony-parts";base.realdir(marker,dev)
    groups=(profile["members"]-1+399)//400 if key=="libxml2" else 1
    token={"sha256":profile["sha"],"device":dev,"inode":st.st_ino,"groups":groups}
    if (receipt.get("profile"),receipt.get("sha256"),receipt.get("members"),receipt.get("files"))!=(key,profile["sha"],profile["members"],profile["files"]) or read(marker/"plan.json",dev)!=token:
        raise ValueError("Completed auxiliary archive receipt/owner differs")
    if {p.name for p in marker.iterdir()}!={"plan.json"}|{f"group-{i:03}.json" for i in range(groups)}:
        raise ValueError("Auxiliary group receipt inventory differs")
    done=[];names=set()
    for i in range(groups):
        r=read(marker/f"group-{i:03}.json",dev)
        if r.get("token")!=token or r.get("index")!=i or not isinstance(r.get("receipts"),list):
            raise ValueError("Auxiliary archive group receipt differs")
        for name,kind,value in r["receipts"]:
            if base.safe_name(name)!=name or name in names or name.startswith(".antimony-") or name=="build" or name.startswith("build/"):
                raise ValueError("Unexpected archived source member")
            names.add(name);p=dest/name;base.realdir(p.parent,dev)
            if kind=="file":
                s=p.lstat()
                if not stat.S_ISREG(s.st_mode) or p.resolve()!=p or s.st_uid!=os.getuid() or s.st_dev!=dev or s.st_nlink!=1 or digest(p)!=value:
                    raise ValueError("Auxiliary source file differs: "+name)
            elif kind=="link":
                if not p.is_symlink() or os.readlink(p)!=value or not p.resolve(strict=False).is_relative_to(dest):
                    raise ValueError("Auxiliary source symlink differs: "+name)
                base.link_target(name,value)
            else:raise ValueError("Unexpected archive receipt type")
            done.append([name,kind,value])
        base.health(boot)
    if (sum(v[1]=="file" for v in done)!=profile["files"] or sum(v[1]=="link" for v in done)!=profile["links"]
        or hashlib.sha256(json.dumps(done,separators=(",",":")).encode()).hexdigest()!=receipt.get("manifest_sha256")):
        raise ValueError("Auxiliary source manifest differs")
    # Reject extra files, except generated output under its verified fresh owner.
    actual=set()
    for dp,dirs,files in os.walk(dest,followlinks=False):
        p=Path(dp);base.realdir(p,dev)
        if p==dest:
            dirs.remove(".antimony-parts")
            if "build" in dirs:
                if key!="libxml2":raise ValueError("Unexpected auxiliary build path")
                owned_build(root,dest,dev);dirs.remove("build")
        for name in dirs+files:
            q=p/name
            if q==dest/".antimony-archive-receipt.json":continue
            if q.is_symlink() or not q.is_dir():actual.add(q.relative_to(dest).as_posix())
            else:base.realdir(q,dev)
    if actual!=names:raise ValueError("Auxiliary archive unexpected content")
    base.health(boot);return receipt
def progress(key,code,output):
    if code!=0:raise ValueError("Auxiliary group failed; preserve staged files")
    if any(line.startswith(f"stage=native-aux-archive-placed profile={key} ") for line in output.splitlines()):
        return "complete"
    markers=[line for line in output.splitlines() if line.startswith(f"stage=native-aux-group-verified profile={key} ")]
    if key!="libxml2" or len(markers)!=1 or not re.search(r" remaining=\d+$",markers[0]):
        raise ValueError("No verified auxiliary deferral marker")
    return "deferred"
def main(root,boot,key):
    if key not in base.PROFILES:raise ValueError("Unknown auxiliary archive")
    dest=root/"src/third_party/llvm-build-tools"/base.PROFILES[key]["name"]
    if os.path.lexists(dest):
        verify(root,boot,key);print("stage=native-aux-archive-reused profile="+key,flush=True);return
    # libxml2 has twelve measured groups and one final promotion. Each
    # successful return must explicitly attest one group or placement.
    for _ in range(14 if key=="libxml2" else 1):
        base.health(boot)
        r=subprocess.run(["timeout","--kill-after=10s","210s","nice","-n","19","ionice","-c3",sys.executable,"-I","-B",str(HERE/"stage_native_aux_archive.py"),str(root),boot,key],text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        print(r.stdout,flush=True)
        if progress(key,r.returncode,r.stdout)=="complete":
            verify(root,boot,key);return
        time.sleep(5)
    raise ValueError("Auxiliary stage did not complete within measured group count")
if __name__=="__main__":main(Path(sys.argv[1]),sys.argv[2],sys.argv[3])
