"""Offline sysroot identity fixtures."""
import importlib.util,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
spec=importlib.util.spec_from_file_location("fresh_sysroot",Path(__file__).with_name("fresh_amd64_sysroot.py"))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class Sysroot(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
        self.root=Path(self.t.name).resolve();lib=self.root/"usr/lib/x86_64-linux-gnu"
        lib.mkdir(parents=True);(lib/"libc.so.6").write_bytes(b"\x7fELF\x02\x01"+bytes(12)+(62).to_bytes(2,"little"))
        (lib/"copy").write_text("example")
        (lib/"alias").symlink_to("copy")
    def test_tree_change(self):
        before=m.tree(self.root)
        (self.root/"usr/lib/x86_64-linux-gnu/copy").write_text("changed")
        self.assertNotEqual(before,m.tree(self.root))
    def test_escape_rejected(self):
        (self.root/"escape").symlink_to("/etc")
        with self.assertRaises(ValueError):m.tree(self.root)
    def test_existing_receipt(self):
        p={"member_count":5,"file_bytes":20,"largest":20}
        r=m.record(self.root,"1234567890123456",100,p,m.tree(self.root))
        (self.root/m.RECEIPT).write_bytes(m.canonical(r))
        with patch.object(m.base,"check_health",return_value=None):
            self.assertEqual(m.verify(self.root,"fixture"),r)
            (self.root/"usr/lib/x86_64-linux-gnu/copy").write_text("changed")
            with self.assertRaises(ValueError):m.verify(self.root,"fixture")
if __name__=="__main__":unittest.main()
