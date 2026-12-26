"""Offline fail-closed checks for fresh package owner/overlay binding."""
import hashlib,importlib.util,json,tempfile,unittest
from unittest.mock import patch
from pathlib import Path
spec=importlib.util.spec_from_file_location('boundary',Path(__file__).with_name('guarded_release_package_boundary.py'))
b=importlib.util.module_from_spec(spec);spec.loader.exec_module(b)
class FreshBoundary(unittest.TestCase):
    def test_matching_overlay_and_reject_mixed_legacy(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d).resolve();src=root/'src';out=src/'out/arm64-release';out.mkdir(parents=True)
            overlay=root/'.antimony-source-overlay-43.json';tree='4d3c2fd302469c3e7a99d70e4e6a927f91caf7c1'
            overlay.write_text(json.dumps({'overlay':tree}))
            dev=out.stat().st_dev
            owner={'target':'chrome-release','version':'159.0.8154.112','out':str(out),'device':dev,'inode':out.stat().st_ino,
                'toolchain':{'schema':'fresh-native-seal-v1','overlay':tree,'toolchain_receipts':{overlay.name:b.digest(overlay,dev),'metagen':'a'*64}}}
            (out/b.OWNER).write_text(json.dumps(owner));(out/b.GN).write_text(json.dumps({'plan_sha256':b.digest(out/b.OWNER,dev)}))
            real=b.digest
            def fixture_digest(p,dev):
                if p.name=='provenance_chip_view.cc':return 'f31acb9dca401ea4756cbbe71d11d6d77930f64c84fa102d3e64b056aab71634'
                return real(p,dev)
            with patch.object(b,'digest',side_effect=fixture_digest):
                self.assertEqual(b.base(out,dev)['source_overlay_receipt_sha256'],real(overlay,dev))
                (out/'.antimony-arm64-chip-source-transition.json').write_text('{}')
                with self.assertRaises(ValueError):b.base(out,dev)
                (out/'.antimony-arm64-chip-source-transition.json').unlink()
                overlay.write_text('{}')
                with self.assertRaises(ValueError):b.base(out,dev)
if __name__=='__main__':unittest.main()
