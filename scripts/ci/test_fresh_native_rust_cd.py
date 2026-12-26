"""Source-only tests for native Crubit link flags and receipt binding."""
import hashlib,importlib.util,json,tempfile,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('fresh_native_rust_cd',HERE/'fresh_native_rust_cd.py')
cd=importlib.util.module_from_spec(spec);spec.loader.exec_module(cd)
class TestNativeLink(unittest.TestCase):
    def test_native_flags(self):
        s=cd.native_link_flags('-Copt-level=3 -Clink-arg=--sysroot=/test/sysroot -Clink-arg=-fuse-ld=lld',Path('/test/sysroot'),Path('/test/llvm'))
        self.assertEqual(s,'-Copt-level=3 -Clink-arg=--sysroot=/ -Clink-arg=-fuse-ld=lld -Clink-arg=-L/test/llvm/lib')
    def test_unexpected_sysroot(self):
        for s in ('-Copt-level=3','-Clink-arg=--sysroot=/other','-Clink-arg=--sysroot=/test/sysroot -Clink-arg=--sysroot=/other'):
            with self.assertRaises(ValueError):cd.native_link_flags(s,Path('/test/sysroot'),Path('/test/llvm'))
    def test_link_receipt_chain(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();dev=root.stat().st_dev
            boot='11111111-2222-3333-4444-555555555555';plan='a'*64;bins={k:'b'*64 for k in cd.BINS}
            profile=root/f'crubit-native-link-profile-{boot}.json'
            profile.write_bytes(cd.canonical({'plan':plan,'boot':boot}))
            done={'plan':plan,'profile_sha256':cd.digest(profile),'binaries':bins}
            (root/f'crubit-native-link-complete-{boot}.json').write_bytes(cd.canonical(done))
            (root/'crubit-fresh-link.json').write_bytes(cd.canonical(dict(done,boot=boot)))
            self.assertEqual(cd.verify_crubit_link(root,dev,plan,bins)['boot'],boot)
            profile.write_bytes(b'{"plan":"changed"}')
            with self.assertRaises(ValueError):cd.verify_crubit_link(root,dev,plan,bins)
if __name__=='__main__':unittest.main()
