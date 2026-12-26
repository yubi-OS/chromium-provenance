#!/usr/bin/env python3
import importlib.util,tempfile,unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location("fresh",Path(__file__).resolve().with_name("fresh_source_overlay_receipt.py"))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class ReceiptTest(unittest.TestCase):
    def test_content_identity(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);(root/"src").mkdir()
            patches=[root/f"{i:04d}.patch" for i in range(1,44)]
            for p in patches:p.write_text(p.name)
            trees=["499a4c36f2d7f6984b7dab568d1bfc47448907a9",m.TREE]
            a=m.receipt_data(root,patches,trees)
            self.assertEqual(a["overlay"],m.TREE)
            self.assertEqual(len(a["patches"]),43)
            self.assertEqual(a,m.receipt_data(root,patches,trees))
            patches[0].write_text("different")
            self.assertNotEqual(a,m.receipt_data(root,patches,trees))
            with self.assertRaises(ValueError):m.receipt_data(root,patches[:-1],trees)
            with self.assertRaises(ValueError):m.receipt_data(root,patches,[trees[0],"0"*40])
if __name__=="__main__":unittest.main()
