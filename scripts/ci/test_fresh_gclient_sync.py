"""Offline selective gclient filter and checkout-owner checks."""
import importlib.util, pathlib, tempfile, unittest
def load(name):
    p=pathlib.Path(__file__).with_name(name+".py")
    spec=importlib.util.spec_from_file_location(name,p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
g=load("fresh_gclient_sync");c=load("fresh_sync_checkout")
class Selective(unittest.TestCase):
    def test_all_only_exact(self):
        for parent,rules in g.RULES.items():
            deps={n:{"dep_type":k} for n,(k,_) in rules.items()}
            deps["ordinary-git"]={"dep_type":"git"}
            deps["ordinary-cipd"]={"dep_type":"cipd"}
            deps["ordinary-gcs"]={"dep_type":"gcs"}
            kept,omitted=g.filter_deps(parent,deps)
            self.assertEqual(set(omitted),set(rules))
            self.assertEqual(set(kept),{"ordinary-git","ordinary-cipd","ordinary-gcs"})
            self.assertEqual(len(deps),len(rules)+3)
    def test_different_type_or_missing(self):
        rules=g.RULES["src"];deps={n:{"dep_type":k} for n,(k,_) in rules.items()}
        first=next(iter(deps));deps[first]["dep_type"]="git"
        with self.assertRaises(ValueError):g.filter_deps("src",deps)
        deps.pop(first)
        with self.assertRaises(ValueError):g.filter_deps("src",deps)
    def test_other_parent_untouched(self):
        deps={"src/third_party/rust-toolchain":{"dep_type":"gcs"}}
        self.assertEqual(g.filter_deps("src/third_party/unrelated",deps),(deps,{}))
    def test_unowned_checkout_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp).resolve();(root/"src").mkdir()
            with self.assertRaises(ValueError):c.checkout(root,"fixture")
            self.assertFalse((root/c.OWNER).exists())
    def test_owner_bytes_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp).resolve();p=root/c.OWNER;dev=root.stat().st_dev
            c.put(p,b"owned",dev)
            with self.assertRaises(ValueError):c.put(p,b"other",dev)
            self.assertEqual(p.read_bytes(),b"owned")
if __name__=="__main__":unittest.main()
