#!/usr/bin/env python3
"""Install the exact Bindgen binary as an independent copy; preserve original libclang and smoke checks."""
import hashlib
import importlib.util
from pathlib import Path
import sys

PROMOTION_BLOB="237244dab5c060f6b7b65e481c11540562fea26a"

def load_promotion():
    path=Path(__file__).resolve().with_name("guarded_native_crubit_install.py")
    raw=path.read_bytes()
    if hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest()!=PROMOTION_BLOB:
        raise ValueError("Pinned verified independent-copy helper differs")
    spec=importlib.util.spec_from_file_location("guarded_independent_copy",path)
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

def main(root,boot):
    promote=load_promotion()
    if boot!=promote.BOOT:raise ValueError("Unexpected boot; revalidate before promotion")
    base=promote.load_base()
    src,inter,dest,llvm,ncurses,sysroot,cdir,dev,cr,bg,host,build,env,safe_env,plan=base.setup(root,boot)
    if plan!=promote.EXPECTED_PLAN:raise ValueError("Exact C/D plan differs")
    target=base.owned_output(cdir/"bindgen-target",dev,plan,"bindgen-target")
    source=target/base.TRIPLE/"release/bindgen"
    destination=dest/"bin/bindgen"
    receipt=base.jread(cdir/"bindgen-build-receipt.json",dev)
    if receipt!={"plan":plan,"bindgen":base.elf(source,target,True)}:
        raise ValueError("Bindgen build receipt differs")
    promote.source_stat(source,dev)
    original=base.publish_file
    def scoped_publish(p,q,d,b):
        if p==source and q==destination and d==dev and b==boot:
            return promote.copy_verified(base,p,q,d,b,receipt["bindgen"])
        # Preserve the original stricter handler for exactly the libclang copies.
        if p.parent==llvm/"lib" and q.parent==dest/"lib" and p.name==q.name and p.name.startswith("libclang.so") and d==dev and b==boot:
            return original(p,q,d,b)
        raise ValueError("Unexpected promotion outside exact bindgen/libclang paths")
    base.publish_file=scoped_publish
    # Retain the original libclang chain checks, bindgen --version and actual header smoke.
    base.bindgen_install(cdir,dev,bg,dest,llvm,safe_env,plan,boot)
    base.health(boot)
    base.put(cdir/f"bindgen-independent-promotion-{boot}.json",
             base.canonical(dict(plan=plan,bindgen=receipt["bindgen"],wrapper_sha256=base.digest(Path(__file__).resolve()),install_receipt_sha256=base.digest(cdir/"bindgen-install-receipt.json"))),dev)

if __name__=="__main__":
    main(Path(sys.argv[1]),sys.argv[2])
