#!/usr/bin/env python3
"""Inventory only Ninja-declared source inputs under exact pinned package roots."""
import ast
import collections
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import stat
import subprocess
import sys

PIN="320e043c27115e490236803d38a3bac84239eff5"
DEPS_SHA="28fd564cb21d0747a8b448ce59fb72045f32912d"
NESTED={
 "third_party/angle":"a7c669049dfa4981aa817c3132148d7e765645e2",
 "third_party/dawn":"0538bada48babf48af3401c0a34706536fd46a3d",
 "third_party/instrumented_libs":"490c778c3a20405a7bfbe42bc426e5d18e5b3bab",
 "third_party/openscreen/src":"f054d85ef869fc3bb267a11abe36f038b6cd8e5c",
 "third_party/devtools-frontend/src":"40da9a2f224cd64c35cc55d804891e70885339ba",
 "third_party/webpagereplay":"c97b499f01fe51a4f702f8bf09abdab4a020cf5f",
 "v8":"ac27cdef9f6b34eb0df0842974001cc4fcca4dbc",
}
GN_SHA="3cc62be35e2ccd314a643c147c1dd4dfecd88afe1e7c6e9b1e019a7d190c7a28"
GN_INPUT_CAP=60000

def hash_file(p):
    with p.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def git(repo,args):
    return subprocess.check_output(["git","-C",str(repo),*args],text=True,timeout=15).strip()

def package_roots_deps(data,nested=""):
    tree=ast.parse(data)
    roots={}
    relative=False
    for stmt in tree.body:
        if isinstance(stmt,ast.Assign) and any(isinstance(t,ast.Name) and t.id=="use_relative_paths" for t in stmt.targets):
            relative=isinstance(stmt.value,ast.Constant) and stmt.value.value is True
    for d in ast.walk(tree):
        if not isinstance(d,ast.Dict):continue
        for k,v in zip(d.keys,d.values):
            if not isinstance(k,ast.Constant) or not isinstance(k.value,str) or not isinstance(v,ast.Dict):continue
            vals={a.value:b for a,b in zip(v.keys,v.values) if isinstance(a,ast.Constant) and isinstance(a.value,str)}
            kind=vals.get("dep_type")
            if not isinstance(kind,ast.Constant) or kind.value not in ("cipd","gcs"):continue
            key=k.value
            if "{" in key or "\\" in key:continue
            p=PurePosixPath(key)
            if p.is_absolute() or ".." in p.parts:continue
            if not nested and not key.startswith("src/"):continue
            if nested and relative:root=posixpath.join(nested,key)
            elif key.startswith("src/"):root=key.removeprefix("src/")
            elif nested:root=posixpath.join(nested,key)
            else:continue
            root=posixpath.normpath(root)
            if root in ("",".","out") or root.startswith("out/"):continue
            roots[root]=kind.value
    return roots

def load_roots(src):
    if git(src,["rev-parse","HEAD"])!=PIN:raise ValueError("Chromium pin differs")
    if git(src,["hash-object","--no-filters","DEPS"])!=DEPS_SHA:raise ValueError("Chromium DEPS differs")
    roots=package_roots_deps((src/"DEPS").read_text())
    print(f"root-deps package_roots={len(roots)}")
    for n,pin in NESTED.items():
        repo=src/n
        if not (repo/"DEPS").is_file():
            print(f"nested-deps unavailable path={n}")
            continue
        if repo.resolve(strict=True)!=repo or git(repo,["rev-parse","HEAD"])!=pin or git(repo,["hash-object","--no-filters","DEPS"])!=git(repo,["rev-parse","HEAD:DEPS"]):
            print(f"nested-deps skipped due to unverified pin path={n}")
            continue
        sub=package_roots_deps((repo/"DEPS").read_text(),n)
        roots.update(sub)
        print(f"nested-deps path={n} package_roots={len(sub)}")
    return roots

def src_relative(s,src,out):
    # Normalize lexically, without filesystem stat on unfiltered graph nodes.
    if not s or "\x00" in s:return None
    p=Path(os.path.normpath(s if os.path.isabs(s) else str(out/s)))
    try:rel=p.relative_to(src).as_posix()
    except ValueError:return None
    if rel.startswith("out/") or rel=="out":return None
    return rel

def collect(inputs,roots,src,out):
    selected={}
    total=0
    for s in inputs:
        total+=1
        if total>1000000:raise ValueError("Ninja graph entry cap exceeded")
        rel=src_relative(s.rstrip("\r\n"),src,out)
        if rel is None:continue
        p=PurePosixPath(rel)
        for parent in (p,*p.parents):
            key=str(parent)
            if key in roots:
                selected[rel]=key
                break
        if len(selected)>GN_INPUT_CAP:raise ValueError("Pinned input stat cap exceeded")
    return selected,total

def main():
    src,out,manifest=map(Path,sys.argv[1:])
    proof=out/".antimony-arm64-gn-verified.json"
    if hash_file(proof)!=GN_SHA:raise ValueError("GN receipt differs")
    receipt=json.loads(proof.read_text())
    for k,n in (("plan_sha256",".antimony-arm64-release-owner.json"),("args_sha256","args.gn"),("build_ninja_sha256","build.ninja"),("toolchain_ninja_sha256","toolchain.ninja")):
        if hash_file(out/n)!=receipt[k]:raise ValueError("GN manifest differs "+n)
    roots=load_roots(src)
    with manifest.open(encoding="utf-8") as f:
        selected,total=collect(f,roots,src,out)
    counts=collections.Counter();missing=collections.defaultdict(list)
    for rel,pkg in sorted(selected.items()):
        counts[pkg]+=1
        try:
            os.stat(src/rel)
        except FileNotFoundError:
            missing[pkg].append(rel)
    print(f"stage=graph-package-inventory total_graph_inputs={total} candidate_roots={len(roots)} filtered_inputs={len(selected)} roots_used={len(counts)} missing_total={sum(map(len,missing.values()))} missing_roots={len(missing)}")
    for pkg,count in sorted(counts.items()):
        leaves=missing.get(pkg,[])
        print(f"package-root {pkg} kind={roots[pkg]} declared_inputs={count} missing={len(leaves)}")
        for p in leaves[:15]:print("  missing "+p)
        if len(leaves)>15:print(f"  ... {len(leaves)-15} further leaves")
    if not any("llvm-libclang/bindings/python/clang/cindex.py" in p for v in missing.values() for p in v):
        print("note=prior_missing_libclang_leaf_not_enumerated_or_now_present")

if __name__=="__main__":main()
