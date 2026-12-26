"""Offline fixture tests; never invoke a compiler or runner."""
import hashlib,importlib.util,os,tempfile,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent
def load(name):
    spec=importlib.util.spec_from_file_location(name,HERE/(name+'.py'))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module
b=load('fresh_native_rust_b')
v=load('finalize_native_vendor')
class OfflineConfig(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.rust=Path(self.tmp.name).resolve()
        self.root=self.rust/'.cargo/config.toml'
        self.leaf=self.rust/'library/.cargo/config.toml'
        self.home=self.rust/'cargo-home/config.toml'
        for p in (self.root,self.leaf,self.home):
            p.parent.mkdir(parents=True)
        self.root.write_bytes(v.config(self.rust/'vendor'))
        self.home.write_bytes(self.root.read_bytes())
        self.leaf.write_bytes(v.config(self.rust/'library/vendor',False))
        self.hashes={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in (self.root,self.leaf,self.home)}
    def check(self):
        return b.offline_configs(self.rust,self.rust.stat().st_dev,self.hashes)
    def test_initial_exact(self):
        self.assertEqual(self.check(),self.hashes)
    def test_relative_leaf_equivalent(self):
        self.leaf.write_bytes(self.leaf.read_bytes().replace(str(self.rust/'library/vendor').encode(),b'vendor'))
        self.assertEqual(self.check(),self.hashes)
    def test_online_rejected(self):
        self.leaf.write_bytes(self.leaf.read_bytes().replace(b'offline = true',b'offline = false'))
        with self.assertRaises(ValueError):self.check()
    def test_root_change_rejected(self):
        self.root.write_bytes(self.root.read_bytes()+b'\n')
        with self.assertRaises(ValueError):self.check()
    def test_foreign_path_rejected(self):
        self.leaf.write_bytes(v.config(self.rust/'foreign',False))
        with self.assertRaises(ValueError):self.check()
    def test_linked_leaf_readonly(self):
        os.link(self.leaf,self.rust/'leaf-backup')
        self.assertEqual(self.check(),self.hashes)
        self.assertEqual(self.leaf.stat().st_nlink,2)
if __name__=='__main__':unittest.main()
