#!/usr/bin/env python3
"""Stage Chromium's pinned ARM64 Node v24.12.0 before GN; no historical owner required."""
import hashlib, importlib.util, os, stat, subprocess, sys, tarfile, tempfile
from pathlib import Path
spec=importlib.util.spec_from_file_location("pinned_node",Path(__file__).resolve().with_name("guarded_pinned_node_arm64.py"))
p=importlib.util.module_from_spec(spec);spec.loader.exec_module(p)
X64_SHA="bdebee276e58d0ef5448f3d5ac12c67daa963dd5e0a9bb621a53d1cefbc852fd"
ORIGIN="https://nodejs.org/dist/v24.12.0/"
def need(c,msg):
    if not c:raise ValueError(msg)
def x64_executable_sha(archive):
    need(0<archive.stat().st_size<=64*1024**2 and p.sha(archive)==X64_SHA,"Official x64 archive mismatch")
    key="node-v24.12.0-linux-x64/bin/node";matched=[]
    with tarfile.open(archive,"r|xz") as tar:
        for entry in tar:
            if entry.name!=key:continue
            need(not matched and entry.isfile() and 20<entry.size<160*1024**2,"Unexpected x64 Node executable")
            with tar.extractfile(entry) as f:
                head=f.read(20)
                need(head[:6]==b"\x7fELF\x02\x01" and int.from_bytes(head[18:20],"little")==62,"Wrong x64 ELF")
                h=hashlib.sha256(head)
                for block in iter(lambda:f.read(256*1024),b""):h.update(block)
            matched.append(h.hexdigest())
    need(len(matched)==1,"Official x64 executable absent")
    return matched[0]
def health(boot):
    need(Path("/proc/sys/kernel/random/boot_id").read_text().strip()==boot
         and Path("/sys/fs/ext4/mmcblk0p1/errors_count").read_text().strip()=="0","Runner rebooted or filesystem errors")
def download(name,path,limit):
    subprocess.run(["curl","--fail","--silent","--show-error","--location","--max-redirs","2",
                    "--proto","=https","--proto-redir","=https","--max-filesize",str(limit),"--max-time","120",
                    "-o",str(path),ORIGIN+name],check=True)
def alias(npm,archive,boot):
    linux=npm/"linux";dev=linux.stat().st_dev
    native=linux/"node-linux-arm64-v24.12.0/bin/node"
    old=linux/"node-linux-x64/bin/node";backup=old.with_name("node.antimony-original-pinned-x64-v24.12.0")
    p.directory(old.parent.parent,dev,True);p.directory(old.parent,dev,True)
    p.regular(native,dev,p.NODE_SIZE,p.NODE_SHA,0o755)
    if old.is_symlink():
        need(old.resolve(strict=True)==native,"Unexpected existing alias preserved; use scoped repair")
        return
    target=os.path.relpath(native,old.parent)
    if not os.path.lexists(old):
        need(not os.path.lexists(backup),"Orphan backup preserved; use scoped repair")
        health(boot);os.symlink(target,old);p.sync_dirs({old.parent})
    else:
        need(archive is not None,"Missing upstream archive proof for x64 executable")
        expected=x64_executable_sha(archive);s=old.lstat()
        need(stat.S_ISREG(s.st_mode) and old.resolve()==old and s.st_uid==os.getuid()
             and s.st_dev==dev and 0<s.st_size<160*1024**2 and p.sha(old)==expected,"Unknown existing x64 binary preserved")
        if os.path.lexists(backup):
            b=backup.lstat();need(stat.S_ISREG(b.st_mode) and not backup.is_symlink() and (b.st_dev,b.st_ino)==(s.st_dev,s.st_ino)
                                 and s.st_nlink==2,"Unexpected backup preserved")
        else:
            need(s.st_nlink==1,"Unexpected x64 hardlink")
            os.link(old,backup,follow_symlinks=False);p.sync_dirs({old.parent})
        with tempfile.TemporaryDirectory(prefix=".pinned-node-alias-",dir=old.parent) as td:
            candidate=Path(td)/"link";os.symlink(target,candidate)
            health(boot);now=old.lstat()
            need((now.st_ino,now.st_dev)==(s.st_ino,s.st_dev) and p.sha(old)==expected,"x64 Node changed before alias")
            os.replace(candidate,old);p.sync_dirs({old.parent})
        need(p.sha(backup)==expected,"Preserved x64 executable differs")
    need(old.is_symlink() and old.resolve(strict=True)==native and p.sha(old)==p.NODE_SHA,"Pinned alias differs")
def main():
    root=Path(sys.argv[1]);need(root==Path("/srv/chromium-ci/chromium-build") and root.resolve()==root,"Wrong build root")
    need(os.environ.get("RUNNER_NAME")=="ubuntu" and os.uname().machine=="aarch64","Wrong runner")
    medium=subprocess.check_output(["findmnt","-n","-o","SOURCE,FSTYPE,UUID","-T",str(root)],text=True).strip()
    need(medium=="/dev/mmcblk0p1 ext4 57efa9d9-e082-4fa7-a7ae-0808b48012bd","Wrong build backing")
    src=root/"src";need(subprocess.check_output(["git","-C",str(src),"rev-parse","HEAD"],text=True).strip()=="320e043c27115e490236803d38a3bac84239eff5","Wrong Chromium pin")
    npm=src/"third_party/node";linux=npm/"linux";dev=src.stat().st_dev
    p.directory(npm,dev);p.directory(linux,dev,True)
    boot=Path("/proc/sys/kernel/random/boot_id").read_text().strip();health(boot)
    native=linux/"node-linux-arm64-v24.12.0/bin/node";old=linux/"node-linux-x64/bin/node"
    partial=native.with_name(".antimony-official-node-v24.12.0.partial")
    tmpfs=subprocess.check_output(["findmnt","-n","-o","FSTYPE","-T","/dev/shm"],text=True).strip();need(tmpfs=="tmpfs","Wrong scratch backing")
    with tempfile.TemporaryDirectory(prefix="chromium-node-initial-",dir="/dev/shm") as td:
        td=Path(td)
        if os.path.lexists(native) and not os.path.lexists(partial):
            p.regular(native,dev,p.NODE_SIZE,p.NODE_SHA,0o755)
        else:
            archive=td/"arm64.tar.xz"
            download("node-v24.12.0-linux-arm64.tar.xz",archive,p.ARCHIVE_SIZE)
            if not os.path.lexists(partial) or partial.lstat().st_size<=p.HALF:
                p.stage(npm,archive,"first");health(boot)
            p.stage(npm,archive,"second");health(boot)
        env=dict(os.environ);env.pop("NODE_OPTIONS",None)
        need(subprocess.check_output([str(native),"--version"],env=env,text=True).strip()=="v24.12.0","Pinned Node version differs")
        subprocess.run([str(native),"-e",'if(!process.features.typescript || typeof require("node:module").registerHooks!=="function") throw Error("runtime capabilities missing")'],env=env,check=True)
        smoke=td/"smoke.ts";smoke.write_text('const x: number = 7; if(x!==7) throw Error("typed test");\n')
        subprocess.run([str(native),str(smoke)],env=env,check=True)
        for file in ("third_party/node/check_version.js","third_party/node/update_node_binaries"):
            raw=subprocess.check_output(["git","-C",str(src),"hash-object","--no-filters",file],text=True).strip()
            expect=subprocess.check_output(["git","-C",str(src),"rev-parse","HEAD:"+file],text=True).strip()
            need(raw==expect,"Pinned Node version-check input changed")
        subprocess.run([str(native),str(npm/"check_version.js"),"--expected_version_file",str(npm/"update_node_binaries")],env=env,check=True)
        archive=None
        if os.path.lexists(old) and not old.is_symlink():
            archive=td/"x64.tar.xz"
            download("node-v24.12.0-linux-x64.tar.xz",archive,64*1024**2)
        alias(npm,archive,boot)
    health(boot)
    print("stage=initial-pinned-node-verified v24.12.0",flush=True)
if __name__=="__main__":main()
