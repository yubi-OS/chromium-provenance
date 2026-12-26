#!/usr/bin/env python3
import importlib.util, unittest
from pathlib import Path
s=importlib.util.spec_from_file_location("provision",Path(__file__).resolve().with_name("provision_native_source.py"))
p=importlib.util.module_from_spec(s);s.loader.exec_module(p)
class ProgressTest(unittest.TestCase):
    def test_verified_marker(self):
        self.assertEqual(p.progress("llvm-native-source","third_party/llvm","a"*40,0,"stage=dependency-placed-and-verified path=src/third_party/llvm pin="+"a"*40+"\n"),"complete")
    def test_deferred(self):
        for marker in ("deferred","metadata-deferred","oversize-range-verified","oversize-file-verified"):
            self.assertEqual(p.progress("llvm-native-source","third_party/llvm","a"*40,0,f"stage=llvm-native-source-{marker} remaining=1"),"deferred")
    def test_failed_no_retry(self):
        with self.assertRaises(ValueError):p.progress("llvm-native-source","third_party/llvm","a"*40,1,"stage=llvm-native-source-deferred remaining=1")
    def test_wrong_profile_no_retry(self):
        with self.assertRaises(ValueError):p.progress("llvm-native-source","third_party/llvm","a"*40,0,"stage=rust-native-source-deferred remaining=1")
    def test_unknown_success_no_retry(self):
        with self.assertRaises(ValueError):p.progress("llvm-native-source","third_party/llvm","a"*40,0,"success")
    def test_prepared_rust_only_on_owned_resume(self):
        self.assertTrue(p.allowed_prepared("rust-native-source",p.RUST_PREPARED,True))
        self.assertFalse(p.allowed_prepared("rust-native-source",p.RUST_PREPARED,False))
        self.assertFalse(p.allowed_prepared("llvm-native-source",p.RUST_PREPARED,True))
        self.assertFalse(p.allowed_prepared("rust-native-source","x"*40,True))
if __name__=="__main__":unittest.main()
