"""Offline fresh Metagen receipt binding fixture."""
import hashlib,importlib.util,json,tempfile,unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location('metagen',Path(__file__).with_name('fresh_metagen_native_libclang.py'))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class Metagen(unittest.TestCase):
    def test_receipt_matches_owned_terminal_libclang(self):
        with tempfile.TemporaryDirectory() as d:
            src=Path(d).resolve();cd=src/'third_party/rust-toolchain-intermediate/native-cd';cd.mkdir(parents=True)
            lib=src/'third_party/rust-toolchain/lib';lib.mkdir(parents=True)
            p=lib/'libclang.so.24';raw=b'\x7fELF\x02\x01'+bytes(12)+(183).to_bytes(2,'little')
            p.write_bytes(raw);(lib/'libclang.so').symlink_to(p.name)
            plan=cd/'fresh-plan.json';plan.write_text('{"schema":"fresh-native-cd-v1"}')
            rec=cd/'bindgen-install-receipt.json';rec.write_text(json.dumps({'plan':m.file_sha(plan),'libclang':{p.name:m.file_sha(p),'libclang.so':{'symlink':p.name}}}))
            seal={'schema':'fresh-native-seal-v1','toolchain_receipts':{plan.name:m.file_sha(plan),rec.name:m.file_sha(rec)}}
            self.assertEqual(m.get_native(src,src.stat().st_dev,seal,quiet=True),p)
            rec.write_text(rec.read_text()+'\n')
            with self.assertRaises(ValueError):m.get_native(src,src.stat().st_dev,seal,quiet=True)
if __name__=='__main__':unittest.main()
