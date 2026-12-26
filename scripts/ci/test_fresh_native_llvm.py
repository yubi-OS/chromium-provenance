#!/usr/bin/env python3
"""Offline native LLVM plan and CMake configuration tests; no compiler runs."""
import importlib.util,json,tempfile,unittest
from pathlib import Path
def load(name):
    spec=importlib.util.spec_from_file_location(name,Path(__file__).resolve().with_name(name+".py"))
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
m=load("fresh_native_llvm")
v=load("verify_native_llvm_receipt")
class FreshLLVMTest(unittest.TestCase):
    def test_plan_digest_changes_with_inputs(self):
        a={"schema":1,"sysroot":"a"*64,"native_source":"b"*64}
        b={"native_source":"b"*64,"schema":1,"sysroot":"a"*64}
        self.assertEqual(m.sha(m.canonical(a)),m.sha(m.canonical(b)))
        b["native_source"]="c"*64
        self.assertNotEqual(m.sha(m.canonical(a)),m.sha(m.canonical(b)))
    def test_native_cmake_targets_only(self):
        src=Path("/srv/chromium-ci/chromium-build/src");inter=src/"third_party/rust-toolchain-intermediate"
        cache={"CMAKE_HOME_DIRECTORY":str(src/"third_party/llvm/llvm"),
               "CMAKE_INSTALL_PREFIX":str(inter/"llvm-host-install"),
               "CMAKE_C_COMPILER":"/usr/bin/clang","CMAKE_CXX_COMPILER":"/usr/bin/clang++",
               "LLVM_TARGETS_TO_BUILD":m.legacy.TARGETS,"LLVM_ENABLE_PROJECTS":"clang;lld",
               "CMAKE_SYSROOT":str(src/"third_party/llvm-build-tools/debian_bullseye_arm64_sysroot"),
               "LLVM_BUILTIN_TARGETS":m.NATIVE+";","LLVM_RUNTIME_TARGETS":m.NATIVE+";"}
        self.assertEqual(m.legacy.classify(cache,src,inter),"native")
        cache["LLVM_RUNTIME_TARGETS"]="x86_64-unknown-linux-gnu;"
        with self.assertRaises(ValueError):m.legacy.classify(cache,src,inter)
    def test_mixed_receipts_fail_closed(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td)
            (d/".antimony-a2-fresh.json").write_text("{}")
            (d/".antimony-a2-native-builtins.json").write_text("{}")
            with self.assertRaisesRegex(ValueError,"Mixed fresh and legacy"):v.verify(d)
if __name__=="__main__":unittest.main()
