"""Offline auxiliary bounded stage markers and exact installed archive receipt."""
import hashlib,importlib.util,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
spec=importlib.util.spec_from_file_location("aux",Path(__file__).with_name("provision_native_aux_archive.py"))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class Aux(unittest.TestCase):
    def test_proven_group(self):
        self.assertEqual(m.progress("libxml2",0,"stage=native-aux-group-verified profile=libxml2 group=0 entries=400 written_bytes=1 remaining=11"),"deferred")
        self.assertEqual(m.progress("libxml2",0,"stage=native-aux-archive-placed profile=libxml2 path=x"),"complete")
    def test_no_unverified_retry(self):
        with self.assertRaises(ValueError):m.progress("libxml2",1,"stage=native-aux-group-verified profile=libxml2 group=0 remaining=1")
        with self.assertRaises(ValueError):m.progress("libxml2",0,"success")
        with self.assertRaises(ValueError):m.progress("ncursesw",0,"stage=native-aux-group-verified profile=ncursesw group=0 remaining=0")
    def test_exact_receipt_and_changed_file_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();dest=root/"src/third_party/llvm-build-tools/ncursesw";dest.mkdir(parents=True)
            profile={"name":"ncursesw","sha":"a"*64,"members":1,"files":1,"links":0}
            f=dest/"source";f.write_text("exact")
            done=[["source","file",m.digest(f)]]
            marker=dest/".antimony-parts";marker.mkdir();token={"sha256":profile["sha"],"device":dest.stat().st_dev,"inode":dest.stat().st_ino,"groups":1}
            (marker/"plan.json").write_text(json.dumps(token));(marker/"group-000.json").write_text(json.dumps({"token":token,"index":0,"receipts":done}))
            rec={"profile":"ncursesw","sha256":profile["sha"],"members":1,"files":1,"manifest_sha256":hashlib.sha256(json.dumps(done,separators=(",",":")).encode()).hexdigest()}
            (dest/".antimony-archive-receipt.json").write_text(json.dumps(rec))
            with patch.dict(m.base.PROFILES,{"ncursesw":profile}),patch.object(m.base,"health",return_value=None):
                self.assertEqual(m.verify(root,"fixture","ncursesw"),rec)
                f.write_text("changed")
                with self.assertRaises(ValueError):m.verify(root,"fixture","ncursesw")
if __name__=="__main__":unittest.main()
