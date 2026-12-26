#!/usr/bin/env python3
"""Offline regression tests for guarded package receipt consumers."""
import hashlib, importlib.util, json, tempfile, unittest
from pathlib import Path

spec=importlib.util.spec_from_file_location("receipts",Path(__file__).resolve().with_name("antimony_release_receipts.py"))
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
def put(p,data):
    p.write_text(json.dumps(data,sort_keys=True))
class ReceiptsTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.arch="arm64";self.apparch="aarch64"
        self.out=self.root/"src/out/arm64-release";self.out.mkdir(parents=True)
        self.owner=self.out/".antimony-arm64-release-owner.json"
        self.gn=self.out/".antimony-arm64-gn-verified.json"
        self.receipt=self.out/".antimony-arm64-packages-verified.json"
        put(self.owner,{"version":m.VERSION,"target":"chrome-release"})
        put(self.gn,{"plan_sha256":m.digest(self.owner)})
        self.deb=f"antimony-stable_{m.VERSION}-1_arm64.deb"
        self.rpm=f"antimony-stable-{m.VERSION}-1.aarch64.rpm"
        packages={}
        for name,meta in [(self.deb,{"Package":"antimony-stable","Version":m.VERSION+"-1","Architecture":"arm64"}),
                          (self.rpm,{"name":"antimony-stable","version":m.VERSION,"release":"1","arch":"aarch64"})]:
            p=self.out/name;p.write_bytes(name.encode())
            packages[name]={"bytes":p.stat().st_size,"sha256":m.digest(p),"inner_chrome_sha256":"a"*64,"metadata":meta}
        self.data={"version":m.VERSION,"plan_sha256":m.digest(self.owner),"gn_receipt_sha256":m.digest(self.gn),"packages":packages}
        put(self.receipt,self.data)
    def tearDown(self):self.tmp.cleanup()
    def create_appimage(self):
        _,machine,offset,rt=m.ARCH[self.arch]
        name=f"Antimony-{m.VERSION}-{self.apparch}.AppImage"
        image=self.out/name
        h=bytearray(offset+4)
        h[:6]=b"\x7fELF\x02\x01";h[8:11]=b"AI\x02";h[18:20]=machine.to_bytes(2,"little");h[offset:]=b"hsqs"
        image.write_bytes(h)
        receipt=self.out/(name+".receipt.json")
        put(receipt,{"name":name,"bytes":len(h),"sha256":m.digest(image),
                     "deb_sha256":self.data["packages"][self.deb]["sha256"],"browser_sha256":"a"*64,
                     "runtime_sha256":rt,"elf_machine":machine,"structural_verification":True,"browser_launch_tested":False})
        return name,image,receipt
    def test_exact_package_receipts(self):
        records,deb=m.records(self.root,self.arch,True)
        self.assertEqual(deb,self.deb)
        self.assertEqual(set(records),{self.deb,self.rpm})
    def test_missing_or_changed_artifacts(self):
        (self.out/self.deb).write_bytes(b"x"*(self.out/self.deb).stat().st_size)
        with self.assertRaisesRegex(ValueError,"digest mismatch"):
            m.records(self.root,self.arch,True)
    def test_wrong_owner(self):
        put(self.owner,{"version":m.VERSION,"target":"amd64-release"})
        with self.assertRaises(ValueError):m.records(self.root,self.arch)
    def test_wrong_inner(self):
        self.data["packages"][self.rpm]["inner_chrome_sha256"]="b"*64
        put(self.receipt,self.data)
        with self.assertRaisesRegex(ValueError,"stripped binaries differ"):m.records(self.root,self.arch)
    def test_symlink_not_accepted(self):
        p=self.out/self.deb;p.rename(self.out/"target.deb");p.symlink_to(self.out/"target.deb")
        with self.assertRaisesRegex(ValueError,"Unexpected file"):m.records(self.root,self.arch)
    def test_existing_appimage_receipt(self):
        name,image,receipt=self.create_appimage();p,deb=m.records(self.root,self.arch)
        self.assertEqual(m.appimage(self.root,self.arch,p,deb)[0],name)
        with image.open("r+b") as f:f.seek(18);f.write(b"\x3e\x00")
        with self.assertRaisesRegex(ValueError,"outer/runtime"):m.appimage(self.root,self.arch,p,deb)
    def test_partial_appimage_preserved(self):
        name,image,receipt=self.create_appimage();p,deb=m.records(self.root,self.arch)
        receipt.unlink()
        with self.assertRaises(FileNotFoundError):m.appimage(self.root,self.arch,p,deb)
        self.assertTrue(image.exists())
if __name__=="__main__":unittest.main()
