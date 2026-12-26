#!/usr/bin/env python3
"""Offline regression: changing transport never changes locked vendor content."""
import hashlib, importlib.util, io, json, tempfile, tarfile, unittest
from pathlib import Path
from unittest.mock import patch
def load(name):
    spec=importlib.util.spec_from_file_location(name,Path(__file__).resolve().with_name(name+".py"))
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
norm=load("normalize_native_locked_crates")
class VendorTest(unittest.TestCase):
    def test_direct_normalizer_preserves_locked_payload(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);inputs=root/"raw";inputs.mkdir()
            crate=inputs/"demo-1.0.0.crate"
            data=b'[package]\nname="demo"\nversion="1.0.0"\n'
            with tarfile.open(crate,"w:gz") as archive:
                ti=tarfile.TarInfo("demo-1.0.0/Cargo.toml");ti.size=len(data);ti.mode=0o644
                archive.addfile(ti,io.BytesIO(data))
            digest=norm.digest(crate)
            (inputs/"receipt.json").write_text(json.dumps({"batch":0,"manifest_sha256":norm.LOCK,"files":1,"bytes":crate.stat().st_size,
                     "crates":[{"name":"demo","version":"1.0.0","sha256":digest,"bytes":crate.stat().st_size}]}))
            lock={"registry":[{"name":"demo","version":"1.0.0","checksum":digest}]}
            art={"run_id":51409706837,"batches":[{"batch":0,"manifest":norm.LOCK,"count":1,"bytes":crate.stat().st_size,"artifact_id":123,"artifact_sha256":"a"*64}]}
            held={}
            def checked(p,sha):
                if sha==norm.LOCK:return lock
                if sha==norm.RECEIPT:return art
                return held
            legacy=root/"legacy";fresh=root/"fresh"
            with patch.object(norm,"read_checked",side_effect=checked):
                norm.main(root/"lock",root/"map",0,inputs,legacy)
                old=json.loads((legacy/"receipt.json").read_text())
                held={"registry":[{"batch":0,"packages":len(old["packages"]),"files":old["files"],"bytes":old["expanded_bytes"],"compressed":old["compressed_bytes"],"tar_sha256":old["sha256"]}]}
                norm.main(root/"lock",root/"map",0,inputs,fresh,987,"b"*40)
                new=json.loads((fresh/"receipt.json").read_text())
                self.assertEqual(old["sha256"],new["sha256"])
                self.assertEqual(new["source_run"],987)
                self.assertEqual(new["source_head"],"b"*40)
                self.assertIsNone(new["source_artifact_id"])
                self.assertEqual(new["transport"],"same-job-locked-mirror")
                held["registry"][0]["tar_sha256"]="c"*64
                with self.assertRaisesRegex(ValueError,"Regenerated normalized payload differs"):
                    norm.main(root/"lock",root/"map",0,inputs,root/"mismatch",987,"b"*40)
if __name__=="__main__":unittest.main()
