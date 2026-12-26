"""Offline fresh package/compile resume evidence tests."""
import importlib.util,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
spec=importlib.util.spec_from_file_location("boundary",Path(__file__).with_name("guarded_release_package_boundary.py"))
b=importlib.util.module_from_spec(spec);spec.loader.exec_module(b)
class Resume(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve();self.src=self.root/"src";self.out=self.src/"out/arm64-release";self.out.mkdir(parents=True);self.dev=self.root.stat().st_dev
        self.args=self.src/"build/config/gclient_args.gni";self.args.parent.mkdir(parents=True);self.args.write_bytes(b"test")
        tree="4d3c2fd302469c3e7a99d70e4e6a927f91caf7c1";overlay=self.root/".antimony-source-overlay-43.json";overlay.write_text(json.dumps({"overlay":tree}))
        owner={"target":"chrome-release","version":"159.0.8154.112","out":str(self.out),"device":self.dev,"inode":self.out.stat().st_ino,
               "toolchain":{"schema":"fresh-native-seal-v1","overlay":tree,"toolchain_receipts":{overlay.name:b.digest(overlay,self.dev),"metagen":"a"*64}}}
        (self.out/b.OWNER).write_text(json.dumps(owner))
        effective={"target_cpu":'target_cpu = "arm64"',"is_official_build":"is_official_build = true","use_siso":"use_siso = false","use_thin_lto":"use_thin_lto = true","is_cfi":"is_cfi = false","linux_debian_pkg_xz_nthreads":"linux_debian_pkg_xz_nthreads = 1"}
        gn={"plan_sha256":b.digest(self.out/b.OWNER,self.dev),"gclient_args_sha256":b.digest(self.args,self.dev),"effective_args":effective}
        for key,n in (("args_sha256","args.gn"),("build_ninja_sha256","build.ninja"),("toolchain_ninja_sha256","toolchain.ninja")):
            p=self.out/n;p.write_text("fixture");gn[key]=b.digest(p,self.dev)
        (self.out/b.GN).write_text(json.dumps(gn))
        real=b.digest
        def fixture(p,dev):
            if p.name=="provenance_chip_view.cc":return "f31acb9dca401ea4756cbbe71d11d6d77930f64c84fa102d3e64b056aab71634"
            return real(p,dev)
        self.patch=patch.object(b,"digest",side_effect=fixture);self.patch.start();self.addCleanup(self.patch.stop)
        self.expected=b.base(self.out,self.dev)
        chrome=self.out/"chrome";chrome.write_bytes(b"\x7fELF\x02\x01"+bytes(12)+(183).to_bytes(2,"little"))
        (self.out/b.CHROME).write_text(json.dumps(dict(self.expected,chrome_sha256=b.digest(chrome,self.dev))))
    def package(self,kind):
        p=self.out/b.PACKAGES[kind];p.write_text(kind)
        r=dict(self.expected,package=p.name,**b.pkg_record(self.out,kind,self.dev))
        (self.out/(".antimony-arm64-"+kind+"-complete.json")).write_text(json.dumps(r))
    def test_config_and_build(self):
        self.assertEqual(b.fresh_resume_status(self.out,"configure"),"reuse")
        self.assertEqual(b.fresh_resume_status(self.out,"build"),"reuse")
        (self.out/"chrome").write_text("tampered")
        with self.assertRaises(ValueError):b.fresh_resume_status(self.out,"build")
    def test_package_finalize(self):
        self.assertEqual(b.fresh_resume_status(self.out,"deb"),"run")
        self.package("deb");self.assertEqual(b.fresh_resume_status(self.out,"deb"),"reuse")
        self.package("rpm");self.assertEqual(b.fresh_resume_status(self.out,"rpm"),"reuse")
        self.assertTrue((self.out/b.COMPLETE).is_file())
        self.assertEqual(b.fresh_resume_status(self.out,"rpm"),"reuse")
        (self.out/b.PACKAGES["deb"]).write_text("bad")
        with self.assertRaises(ValueError):b.fresh_resume_status(self.out,"rpm")
    def test_changed_gn(self):
        (self.out/"build.ninja").write_text("bad")
        with self.assertRaises(ValueError):b.fresh_resume_status(self.out,"configure")
if __name__=="__main__":unittest.main()
