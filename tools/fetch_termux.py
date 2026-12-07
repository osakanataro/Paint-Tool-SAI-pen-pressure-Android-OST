#!/usr/bin/env python3
"""The Termux glibc packages of third_party/termux-glibc/packages.tsv: download
(once, into CACHE), check each against its SHA-256, unpack into STAGE.

  fetch_termux.py PACKAGES.tsv CACHE STAGE

A .deb is an ar archive holding data.tar.xz; read here, so no dpkg is needed.
Termux's repository keeps the current version of a package only: when a file
is gone from it, the list has to move to the versions there now (and the
result be tried on a device), or the cache be kept.
"""
import hashlib, io, os, shutil, subprocess, sys, tarfile, tempfile

def rows(tsv):
    base = None
    for line in open(tsv, encoding="utf-8"):
        line = line.rstrip("\n")
        if line.startswith("# BASE "): base = line[7:].strip()
        if not line or line.startswith("#"): continue
        name, version, path, sha = line.split("\t")
        yield base, name, version, path, sha

def data_tar(deb):
    """The bytes of data.tar.* inside the ar archive deb."""
    with open(deb, "rb") as f:
        if f.read(8) != b"!<arch>\n": sys.exit(deb + ": not an ar archive")
        while True:
            head = f.read(60)
            if len(head) < 60: sys.exit(deb + ": no data.tar")
            name = head[:16].decode().strip().rstrip("/")
            size = int(head[48:58].decode().strip())
            if name.startswith("data.tar"): return name, f.read(size)
            f.seek(size + (size & 1), 1)

def main(tsv, cache, stage):
    os.makedirs(cache, exist_ok=True)
    key = hashlib.sha256(open(tsv, "rb").read()).hexdigest()
    stamp = os.path.join(stage, ".packages-sha256")
    if os.path.exists(stamp) and open(stamp).read().strip() == key:
        print("  ok   Termux packages already unpacked")
        return
    if os.path.exists(stage): sys.exit(stage + " is from another package list: delete it")
    # unpacked beside it and renamed when every package is in: a download that
    # fails half way leaves no stage, and the next run starts over
    parent = os.path.dirname(os.path.abspath(stage))
    os.makedirs(parent, exist_ok=True)
    final, stage = stage, tempfile.mkdtemp(prefix=os.path.basename(stage) + ".part-", dir=parent)
    os.chmod(stage, 0o755)
    try:
        n = unpack_all(tsv, cache, stage)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    with open(os.path.join(stage, ".packages-sha256"), "w") as o: o.write(key + "\n")
    os.rename(stage, final)
    print("  ok   %d Termux glibc package(s), each with the SHA-256 in %s" % (n, os.path.relpath(tsv)))

def unpack_all(tsv, cache, stage):
    n = 0
    for base, name, version, path, sha in rows(tsv):
        if not base: sys.exit(tsv + ": no '# BASE url' line")
        deb = os.path.join(cache, os.path.basename(path))
        if not os.path.exists(deb):
            r = subprocess.run(["curl", "-sSfL", "-o", deb + ".part", base + path])
            if r.returncode != 0:
                sys.exit("  FAIL %s %s is not at %s any more (see tools/fetch_termux.py)" % (name, version, base + path))
            os.replace(deb + ".part", deb)
        if hashlib.sha256(open(deb, "rb").read()).hexdigest() != sha:
            sys.exit("  FAIL %s: SHA-256 is not the one in %s" % (deb, tsv))
        member, data = data_tar(deb)
        if not member.endswith((".xz", ".gz", ".tar")): sys.exit(deb + ": " + member + " is not xz or gz")
        with tarfile.open(fileobj=io.BytesIO(data)) as t:
            for m in t.getmembers():
                # their own prefix only, nothing absolute or climbing out
                if m.name.startswith("/") or ".." in m.name.split("/"): sys.exit(deb + ": path " + m.name)
                if m.isdev(): continue
            t.extractall(stage, filter="tar") if hasattr(tarfile, "tar_filter") else t.extractall(stage)
        n += 1
    return n

main(*sys.argv[1:4])
