"""Offline bounded source dependency tree receipt fixtures."""
import importlib.util,os,shutil,tempfile,unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location("seal",Path(__file__).with_name("fresh_staged_tree.py"))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class Tree(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve();self.unpacked=self.root/"unpacked";self.stage=self.root/"stage";self.target=self.root/"target"
        self.unpacked.mkdir();(self.unpacked/"lib").mkdir();(self.unpacked/"lib/data").write_text("content")
        (self.unpacked/"lib/link").symlink_to("data")
        shutil.copytree(self.unpacked,self.stage,symlinks=True)
        self.archive={"sha256":"a"*64}
    def test_seal_and_promote(self):
        before=m.seal(self.stage,self.unpacked,self.target,self.archive,20,1024)
        self.stage.rename(self.target)
        self.assertEqual(m.verify(self.target,self.archive,20,1024),before)
        (self.target/"lib/data").write_text("changed")
        with self.assertRaises(ValueError):m.verify(self.target,self.archive,20,1024)
    def test_mismatched_stage(self):
        (self.stage/"lib/data").write_text("changed")
        with self.assertRaises(ValueError):m.seal(self.stage,self.unpacked,self.target,self.archive,20,1024)
    def test_escape(self):
        (self.stage/"escape").symlink_to("/etc")
        with self.assertRaises(ValueError):m.tree(self.stage,20,1024)
if __name__=="__main__":unittest.main()
