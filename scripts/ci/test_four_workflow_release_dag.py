"""Offline reachability check of the explicit all and manual CI lanes.
No GitHub dispatch, shell action or runner operation is executed.
"""
import re, pathlib, yaml, unittest
ROOT=pathlib.Path(__file__).resolve().parents[2]
def workflow(name):
    return yaml.load((ROOT/".github/workflows"/name).read_text(),Loader=yaml.BaseLoader)
def schedule(w,phase,bad=None,repo="yubi-OS/chromium-provenance",ref="refs/heads/main"):
    jobs=w["jobs"];result={};pending=dict(jobs)
    while pending:
        progress=False
        for name,job in list(pending.items()):
            deps=job.get("needs",[]);deps=[deps] if isinstance(deps,str) else deps
            if not set(deps)<=set(result):continue
            expr=job.get("if","true")
            if not ("always()" in expr) and any(result[d]!="success" for d in deps):
                active=False
            else:
                expr=expr.replace("always()","True").replace("cancelled()","False")
                expr=expr.replace("github.repository",repr(repo)).replace("github.ref",repr(ref)).replace("inputs.phase",repr(phase))
                expr=re.sub(r"needs\.([\w-]+)\.result",lambda match:repr(result[match.group(1)]),expr)
                expr=re.sub(r"inputs\.[\w-]+","False",expr)
                expr=expr.replace("&&"," and ").replace("||"," or ")
                expr=re.sub(r"!(?!=)"," not ",expr).strip()
                expr=re.sub(r"\btrue\b","True",expr).replace(" false"," False")
                active=bool(eval(expr,{"__builtins__":{}},{}))
            result[name]="failure" if active and name==bad else "success" if active else "skipped"
            if name=="all-completed" and active and any(result[d]!="success" for d in deps):result[name]="failure"
            pending.pop(name);progress=True
        if not progress:raise AssertionError("Dependency cycle or unknown job: "+str(pending))
    return result
class ReleaseGraph(unittest.TestCase):
    def test_amd_all(self):
        w=workflow("chromium-guarded-amd64-release.yml")
        self.assertEqual(w["on"]["workflow_dispatch"]["inputs"]["phase"]["default"],"all")
        r=schedule(w,"all")
        self.assertTrue(all(v=="success" for v in r.values()),r)
        self.assertEqual(schedule(w,"all",bad="prepare-rust-stdlib")["all-completed"],"failure")
    def test_arm_all(self):
        w=workflow("chromium-guarded-arm64-release.yml")
        self.assertEqual(w["on"]["workflow_dispatch"]["inputs"]["phase"]["default"],"all")
        r=schedule(w,"all")
        self.assertEqual(r.pop("close-native-vendor"),"skipped")
        self.assertTrue(all(v=="success" for v in r.values()),r)
        self.assertEqual(schedule(w,"all",bad="vendor-place")["all-completed"],"failure")
    def test_manual_release_phases(self):
        for name in ("chromium-guarded-amd64-release.yml","chromium-guarded-arm64-release.yml"):
            w=workflow(name)
            for p in ("configure","build","deb","rpm","verify"):
                r=schedule(w,p)
                self.assertEqual({k for k,v in r.items() if v=="success"},{"scope","release-"+p},(name,p,r))
    def test_manual_group_phases(self):
        w=workflow("chromium-guarded-arm64-release.yml")
        for p,ends in (("native-inputs",["native-source-metadata"]),("native-llvm",["native-llvm-fresh"]),("vendor",["vendor-close"]),("vendor-closure",["close-native-vendor"]),("rust-toolchain",["native-rust-install"]),("auxiliary-tools",["native-metagen"]),("packaging-prereqs",["native-packagers"])):
            r=schedule(w,p)
            self.assertTrue(all(r[n]=="success" for n in ends),(p,r))
            self.assertTrue(all(v=="skipped" for n,v in r.items() if n.startswith("release-")),(p,r))
        w=workflow("chromium-guarded-amd64-release.yml")
        r=schedule(w,"prepare")
        self.assertEqual({n for n,v in r.items() if v=="success"},{"scope","prepare-sysroot-inventory","prepare-sysroot","prepare-clang-resources","prepare-rust-stdlib"})
    def test_scope_fail(self):
        for name in ("chromium-guarded-arm64-release.yml","chromium-guarded-amd64-release.yml"):
            r=schedule(workflow(name),"all",bad="scope",ref="refs/heads/other")
            self.assertEqual(r["all-completed"],"failure")
            self.assertTrue(all(v=="skipped" for n,v in r.items() if n not in {"scope","all-completed"}))
    def test_sync_all(self):
        w=workflow("arm64-chromium-sync.yml")
        self.assertEqual(w["on"]["workflow_dispatch"]["inputs"]["phase"]["default"],"all")
        r=schedule(w,"all")
        legacy={"bounded-git-probe","startup-diagnostics","setup-probe","sync-and-gn"}
        self.assertEqual({k for k,v in r.items() if v=="skipped"},legacy)
        self.assertTrue(all(v=="success" for k,v in r.items() if k not in legacy),r)
        self.assertEqual(schedule(w,"all",bad="fresh-gclient")["all-completed"],"failure")
        self.assertEqual(schedule(w,"all",bad="source-full-overlay")["all-completed"],"failure")
    def test_sync_manual_phases(self):
        w=workflow("arm64-chromium-sync.yml")
        cases={"checkout":"fresh-checkout","deps":"fresh-gclient","host-tools":"fresh-host-tools",
               "host-bootstrap":"bootstrap-llvm","native-sources":"source-host-llvm-sysroot",
               "host-inputs":"host-variation-seed","source-metadata":"source-full-overlay",
               "sync":"sync-and-gn"}
        for phase,last in cases.items():
            r=schedule(w,phase)
            self.assertEqual(r[last],"success",(phase,r))
            self.assertEqual(r["all-completed"],"skipped")
        r=schedule(w,"all",bad="scope",ref="refs/heads/other")
        self.assertEqual(r["all-completed"],"failure")
        self.assertTrue(all(v=="skipped" for n,v in r.items() if n not in {"scope","all-completed"}),r)
    def test_vendor_reuse_condition_is_explicit(self):
        w=workflow("chromium-guarded-arm64-release.yml")
        for name in ("vendor-registry","vendor-git","vendor-stdlib","vendor-place-stdlib","vendor-place"):
            j=w["jobs"][name];deps=j["needs"];deps=[deps] if isinstance(deps,str) else deps
            self.assertIn("vendor-check",deps)
            self.assertIn("reuse == 'true'",j["steps"][0]["if"])
            for step in j["steps"][1:]:
                self.assertIn("needs.vendor-check.outputs.reuse != 'true'",step["if"])
        r=schedule(w,"all",bad="vendor-check")
        self.assertEqual(r["all-completed"],"failure")
        self.assertEqual(r["vendor-registry"],"skipped")
    def test_upload_scope_and_default(self):
        w=workflow("antimony-package-upload.yml")
        self.assertEqual(w["on"]["workflow_dispatch"]["inputs"]["phase"]["default"],"all")
        for p in ("all","appimages","draft"):
            self.assertEqual(schedule(w,p),{"scope":"success","package":"success"})
        self.assertEqual(schedule(w,"all",bad="scope",ref="refs/heads/other"),{"scope":"failure","package":"skipped"})
if __name__=="__main__":unittest.main()
