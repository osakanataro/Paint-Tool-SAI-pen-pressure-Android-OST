#!/usr/bin/env python3
"""Resolve and download Termux-glibc x86_64 packages (with dependencies), verifying SHA256."""
import sys, os, re, hashlib, subprocess
BASE = "https://packages-cf.termux.dev/apt/termux-glibc/"
idx, out, roots = sys.argv[1], sys.argv[2], sys.argv[3:]
pk = {}
for blk in open(idx, encoding="utf-8").read().split("\n\n"):
    d = dict(l.split(": ", 1) for l in blk.splitlines() if ": " in l and not l.startswith(" "))
    if "Package" in d: pk[d["Package"]] = d
todo, seen = list(roots), []
while todo:
    p = todo.pop(0)
    if p in seen: continue
    if p not in pk: print("MISSING", p); continue
    seen.append(p)
    for dep in pk[p].get("Depends", "").split(","):
        dep = re.sub(r"\(.*?\)", "", dep.split("|")[0]).strip()
        if dep: todo.append(dep)
for p in seen:
    d = pk[p]; f = os.path.join(out, os.path.basename(d["Filename"]))
    if not os.path.exists(f):
        subprocess.run(["curl", "-sSfL", "-o", f, BASE + d["Filename"]], check=True)
    h = hashlib.sha256(open(f, "rb").read()).hexdigest()
    print(("ok  " if h == d["SHA256"] else "BAD ") + f"{p} {d['Version']} {os.path.getsize(f)}")
