"""Offline target std metadata and receipt fixture."""
import importlib.util,json,tempfile,unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location("std",Path(__file__).with_name("fresh_amd64_rust_std.py"))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class TargetStd(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve();self.final=self.root/"final";self.work=self.root/"work"
        (self.final/"lib").mkdir(parents=True);self.work.mkdir()
        self.owner={"schema":1,"target":m.TRIPLE,"closure_content_sha256":"a"*64}
        (self.work/"owner.json").write_text(json.dumps(self.owner))
        probe=self.work/"probe-rust";probe.write_bytes(b"\x7fELF\x02\x01"+bytes(12)+(62).to_bytes(2,"little"))
        hashes={};total=0
        for stem in ("std","core","alloc","compiler_builtins","panic_abort","panic_unwind"):
            for ext in ("rlib","rmeta"):
                p=self.final/"lib"/("lib"+stem+"-abcd."+ext);p.write_text(ext)
                hashes[p.name]=m.sha(p);total+=p.stat().st_size
        self.receipt=dict(self.owner,origin_boot="11111111-2222-3333-4444-555555555555",rlibs=hashes,bytes=total,rust_probe_sha256=m.sha(probe))
        (self.final/".antimony-amd64-std.json").write_text(json.dumps(self.receipt))
    def verify(self):
        return m.verify_artifacts(self.final,self.work,self.owner,self.root.stat().st_dev)
    def test_exact_receipt(self):self.assertEqual(self.verify(),self.receipt)
    def test_missing_metadata(self):
        (self.final/"lib/libstd-abcd.rmeta").unlink()
        with self.assertRaises(ValueError):self.verify()
    def test_changed_bytes(self):
        (self.final/"lib/libstd-abcd.rlib").write_text("fake")
        with self.assertRaises(ValueError):self.verify()
    def test_changed_probe(self):
        (self.work/"probe-rust").write_text("wrong arch")
        with self.assertRaises(ValueError):self.verify()
if __name__=="__main__":unittest.main()
