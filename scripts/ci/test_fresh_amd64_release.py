"""Offline fresh cross-build ARM package preservation receipt."""
import importlib.util,json,tempfile,unittest
from unittest.mock import patch
from pathlib import Path
spec=importlib.util.spec_from_file_location("amd",Path(__file__).with_name("fresh_amd64_release.py"))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
b=m.boundary
class NativePackages(unittest.TestCase):
    def test_dynamic_native_receipt(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d).resolve();src=root/"src";arm=src/"out/arm64-release";arm.mkdir(parents=True)
            (src/"build/config").mkdir(parents=True);gclient=src/"build/config/gclient_args.gni";gclient.write_text("pinned")
            dev=root.stat().st_dev;tree="4d3c2fd302469c3e7a99d70e4e6a927f91caf7c1"
            overlay=root/".antimony-source-overlay-43.json";overlay.write_text(json.dumps({"overlay":tree}))
            owner={"target":"chrome-release","version":m.VERSION,"out":str(arm),"device":dev,"inode":arm.stat().st_ino,"toolchain":{"schema":"fresh-native-seal-v1","overlay":tree,"toolchain_receipts":{overlay.name:b.digest(overlay,dev),"metagen":"a"*64}}}
            (arm/b.OWNER).write_text(json.dumps(owner))
            gn={"plan_sha256":b.digest(arm/b.OWNER,dev),"gclient_args_sha256":b.digest(gclient,dev)}
            for key,n in (("args_sha256","args.gn"),("build_ninja_sha256","build.ninja"),("toolchain_ninja_sha256","toolchain.ninja")):
                (arm/n).write_text("test");gn[key]=b.digest(arm/n,dev)
            (arm/b.GN).write_text(json.dumps(gn))
            inner=arm/"chrome.stripped";inner.write_bytes(b"browser");inside=b.digest(inner,dev)
            entries={}
            for kind,n in b.PACKAGES.items():
                p=arm/n;p.write_text(kind)
                meta={"Package":"antimony-stable","Version":m.VERSION+"-1","Architecture":"arm64"} if kind=="deb" else {"name":"antimony-stable","version":m.VERSION,"release":"1","arch":"aarch64"}
                entries[n]={"bytes":p.stat().st_size,"sha256":b.digest(p,dev),"metadata":meta,"inner_chrome_sha256":inside}
            real=b.digest
            def fixture_digest(p,dev):
                if p.name=="provenance_chip_view.cc":return "f31acb9dca401ea4756cbbe71d11d6d77930f64c84fa102d3e64b056aab71634"
                return real(p,dev)
            with patch.object(b,"digest",side_effect=fixture_digest),patch.object(m.pkg,"check_elf",return_value=inside):
                derived=b.base(arm,dev)
                built=dict(derived,packages={n:{"bytes":p["bytes"],"sha256":p["sha256"]} for n,p in entries.items()})
                (arm/b.COMPLETE).write_text(json.dumps(built))
                verified=dict(derived,version=m.VERSION,build_receipt_sha256=real(arm/b.COMPLETE,dev),packages=entries)
                proof=arm/".antimony-arm64-packages-verified.json";proof.write_text(json.dumps(verified))
                self.assertEqual(m.check_arm(arm,dev)["receipt_sha256"],real(proof,dev))
                (arm/b.PACKAGES["deb"]).write_text("bad") # same size, changed bytes
                with self.assertRaises(ValueError):m.check_arm(arm,dev)
if __name__=="__main__":unittest.main()
