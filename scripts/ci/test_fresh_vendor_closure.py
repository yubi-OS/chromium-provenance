"""Offline origin/reclosure receipt checks (no vendor reads, boots or writes to host)."""
import importlib.util,unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location("closure",Path(__file__).with_name("fresh_native_vendor_closure.py"))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
BOOT="11111111-2222-3333-4444-555555555555";NEW="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
class Reclosure(unittest.TestCase):
    def setUp(self):
        self.ptr={"origin_boot":BOOT,"closure_sha256":"a"*64}
        self.old={"boot":BOOT,"map_sha256":"b"*64,"lock_sha256":"c"*64,"vendor":"/test/vendor",
                  "packages":1623,"library_packages":31,"completion_receipts":{"0":"d"*64},
                  "package_checksum_index_sha256":"e"*64,"library_checksum_index_sha256":"f"*64,"config_hashes":{"/leaf":"1"*64}}
        self.new=dict(self.old,schema=m.SCHEMA,boot=NEW,completion_origin_boot=BOOT,origin_closure_sha256="a"*64,
                      config_hashes={"/leaf":"2"*64},verified_registry_files=10,verified_library_files=20)
    def test_origin(self):self.assertEqual(m.compare_revalidation(self.old,self.ptr,self.old,BOOT),BOOT)
    def test_valid_reclosure(self):self.assertEqual(m.compare_revalidation(self.new,self.ptr,self.old,NEW),BOOT)
    def test_changed_index(self):
        with self.assertRaises(ValueError):m.compare_revalidation(dict(self.new,package_checksum_index_sha256="0"*64),self.ptr,self.old,NEW)
    def test_missing_actual_read(self):
        with self.assertRaises(ValueError):m.compare_revalidation(dict(self.new,verified_registry_files=0),self.ptr,self.old,NEW)
    def test_fake_boot(self):
        with self.assertRaises(ValueError):m.compare_revalidation(dict(self.new,completion_origin_boot=NEW),self.ptr,self.old,NEW)
if __name__=="__main__":unittest.main()
