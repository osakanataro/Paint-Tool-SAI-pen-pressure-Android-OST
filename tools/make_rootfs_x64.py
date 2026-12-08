#!/usr/bin/env python3
"""Make the x86_64 rootfs: Winlator's rootfs without its aarch64 binaries, plus
Termux-glibc x86_64 libraries with their install prefix rewritten in place
(same length, like tools/rewrite_tar.py does for Winlator's own path).

  make_rootfs_x64.py ARM_ROOTFS TERMUX_STAGE OUT PATCHELF OVERLAY.tar REMOVE.txt

OUT is the whole x86_64 rootfs, to look at and to try. What the APK gets is
the difference from Winlator's rootfs, which it holds anyway (for arm64):
OVERLAY.tar, the files and links that are new or other than there, and
REMOVE.txt, the paths of Winlator's rootfs to delete first (its arm64
binaries, the links to them, and whatever the overlay puts something else in
place of: the app's unpacker writes through a link it finds). X64Rootfs.java
applies both after the rootfs is unpacked on an x86_64 device.
"""
import os, shutil, subprocess, sys, tarfile

PKG = b"/data/data/sai.penpress/files"
RULES = [  # same length on both sides
    (b"/data/data/com.termux/files/usr/glibc", PKG + b"//rootfs"),   # glibc prefix -> the rootfs
    (b"/data/data/com.termux/files/usr/tmp",   PKG + b"/x.tmp"),     # a link to rootfs/tmp (made by the app)
]
for a, b in RULES: assert len(a) == len(b), (a, b)
INTERP = "/data/data/sai.penpress/files/rootfs/usr/lib/ld-linux-x86-64.so.2"

def elf_machine(p):
    try:
        with open(p, "rb") as f: h = f.read(20)
    except OSError: return None
    return int.from_bytes(h[18:20], "little") if h[:4] == b"\x7fELF" else None

def main(arm, stage, out, patchelf):
    if os.path.exists(out): sys.exit(out + " exists")
    shutil.copytree(arm, out, symlinks=True)
    # 1. drop every aarch64 binary, then the links left dangling
    dropped = 0
    for d, _, fs in os.walk(out):
        for f in fs:
            p = os.path.join(d, f)
            if not os.path.islink(p) and elf_machine(p) == 183: os.remove(p); dropped += 1
    dang = 0
    for d, ds, fs in os.walk(out):
        for f in fs + ds:
            p = os.path.join(d, f)
            if os.path.islink(p) and not os.path.exists(p): os.remove(p); dang += 1
    # 2. Termux runtime files -> usr/lib, usr/share
    src = os.path.join(stage, "data/data/com.termux/files/usr/glibc")
    copied = hits = 0
    def want(rel):
        top = rel.split("/")[0]
        if top == "lib":
            if rel.endswith((".a", ".la", ".o", ".py", ".pc", ".spec", ".cmake")): return False
            return not rel.startswith(("lib/bash", "lib/cmake", "lib/pkgconfig", "lib/gcc", "lib/python",
                                       "lib/libasan", "lib/libtsan", "lib/liblsan", "lib/libubsan", "lib/libhwasan",
                                       "lib/libgfortran", "lib/libgomp", "lib/libitm", "lib/libquadmath", "lib/libobjc",
                                       "lib/libgo", "lib/libgphobos", "lib/libgdruntime", "lib/libgccjit", "lib/libcc1",
                                       "lib/libncurses", "lib/libreadline", "lib/libhistory", "lib/libform", "lib/libmenu",
                                       "lib/libpanel", "lib/libtinfo", "lib/libcurses", "lib/terminfo"))
        return rel.startswith(("share/X11/", "share/alsa/"))
    for d, ds, fs in os.walk(src):
        for f in fs:
            p = os.path.join(d, f); rel = os.path.relpath(p, src)
            if not want(rel): continue
            dst = os.path.join(out, "usr", rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if os.path.lexists(dst): os.remove(dst)
            if os.path.islink(p):
                os.symlink(os.readlink(p), dst)
            else:
                data = open(p, "rb").read()
                for a, b in RULES:
                    hits += data.count(a); data = data.replace(a, b)
                with open(dst, "wb") as o: o.write(data)
                os.chmod(dst, 0o755 if os.access(p, os.X_OK) else 0o644)
            copied += 1
    # 3. the prefix is the rootfs itself: its share/ is usr/share
    if not os.path.lexists(os.path.join(out, "share")): os.symlink("usr/share", os.path.join(out, "share"))
    # 4. Wine's programs ask for /lib64/ld-linux-x86-64.so.2, which Android has not
    patched = []
    for d, _, fs in os.walk(os.path.join(out, "opt/wine")):
        for f in fs:
            p = os.path.join(d, f)
            if os.path.islink(p) or elf_machine(p) != 62: continue
            r = subprocess.run([patchelf, "--print-interpreter", p], capture_output=True, text=True)
            if r.returncode == 0 and r.stdout.strip():
                subprocess.run([patchelf, "--set-interpreter", INTERP, p], check=True)
                patched.append(os.path.relpath(p, out))
    # 5. the dynamic loader asks access("<prefix>/etc/ld.so.preload") before any
    # library is loaded, so before x86_64/preload.c can answer for it; Android's
    # seccomp filter ends the program for that old system call. The file is
    # never there: "mov $21,%eax; syscall" becomes "mov $-ENOENT,%eax; nop; nop".
    ld = os.path.join(out, "usr/lib/ld-linux-x86-64.so.2")
    data = open(ld, "rb").read()
    old_code, new_code = b"\xb8\x15\x00\x00\x00\x0f\x05", b"\xb8\xfe\xff\xff\xff\x90\x90"
    if data.count(old_code) != 1: sys.exit("ld.so: %d access system calls, 1 expected" % data.count(old_code))
    open(ld, "wb").write(data.replace(old_code, new_code))
    print("ld.so: access(ld.so.preload) answered without the system call")
    left = [os.path.relpath(os.path.join(d, f), out) for d, _, fs in os.walk(out) for f in fs
            if not os.path.islink(os.path.join(d, f)) and elf_machine(os.path.join(d, f)) not in (None, 62)]
    # 6. every library an x86_64 one names has to be there, or be one Wine
    # asks for and does without (it looks, and goes on when there is none)
    have = set(os.listdir(os.path.join(out, "opt/wine/lib/wine/x86_64-unix")))
    for d, ds, fs in os.walk(os.path.join(out, "usr/lib")): have.update(fs)
    missing = {}
    for top in ("usr/lib", "opt/wine/bin", "opt/wine/lib/wine/x86_64-unix"):
        for d, _, fs in os.walk(os.path.join(out, top)):
            for f in fs:
                p = os.path.join(d, f)
                if os.path.islink(p) or elf_machine(p) != 62: continue
                r = subprocess.run([patchelf, "--print-needed", p], capture_output=True, text=True)
                for lib in r.stdout.split():
                    if lib not in have: missing.setdefault(lib, []).append(os.path.relpath(p, out))
    hard = {l: w for l, w in missing.items() if any(not x.startswith("opt/wine/") for x in w)}
    if hard: sys.exit("libraries named and not there: " + ", ".join("%s (by %s)" % (l, w[0]) for l, w in sorted(hard.items())))
    if missing: print("named by Wine's own parts only and not there (Wine loads those parts on demand): " + ", ".join(sorted(missing)))
    print(f"dropped {dropped} aarch64 file(s), {dang} dangling link(s); copied {copied} Termux file(s), {hits} path(s) rewritten")
    print("interpreter set in:", ", ".join(patched))
    print("non-x86_64 ELF left:", left or "none")

def kind(p):
    if os.path.islink(p): return ("link", os.readlink(p))
    if os.path.isdir(p): return ("dir",)
    return ("file",)

def same(a, b):
    ka, kb = kind(a), kind(b)
    if ka != kb: return False
    if ka[0] != "file": return True
    if os.path.getsize(a) != os.path.getsize(b): return False
    with open(a, "rb") as x, open(b, "rb") as y:
        while True:
            ca, cb = x.read(1 << 20), y.read(1 << 20)
            if ca != cb: return False
            if not ca: return True

def paths(root):
    """Every path under root, directories before what is in them."""
    for d, ds, fs in os.walk(root):
        ds.sort()
        links = [x for x in ds if os.path.islink(os.path.join(d, x))]
        for x in sorted(fs + ds):
            yield os.path.relpath(os.path.join(d, x), root)
        ds[:] = [x for x in ds if x not in links]

def overlay(arm, out, tar_path, remove_path):
    add, remove = [], []
    for rel in paths(out):
        a, o = os.path.join(arm, rel), os.path.join(out, rel)
        if not os.path.lexists(a): add.append(rel)
        elif not same(a, o):
            add.append(rel)
            if kind(a)[0] != "dir": remove.append(rel)
            elif kind(o)[0] != "dir": sys.exit(rel + ": a folder in Winlator's rootfs, not one here")
    for rel in paths(arm):
        if not os.path.lexists(os.path.join(out, rel)) and kind(os.path.join(arm, rel))[0] != "dir": remove.append(rel)
    with tarfile.open(tar_path, "w", format=tarfile.GNU_FORMAT) as t:
        for rel in add:
            p = os.path.join(out, rel)
            i = tarfile.TarInfo(rel)
            i.uid = i.gid = 0; i.uname = i.gname = ""; i.mtime = 0
            k = kind(p)
            if k[0] == "link":
                i.type = tarfile.SYMTYPE; i.linkname = k[1]; i.mode = 0o777
                t.addfile(i)
            elif k[0] == "dir":
                i.type = tarfile.DIRTYPE; i.mode = 0o755
                t.addfile(i)
            else:
                i.size = os.path.getsize(p); i.mode = 0o755 if os.access(p, os.X_OK) else 0o644
                with open(p, "rb") as f: t.addfile(i, f)
    with open(remove_path, "w", encoding="utf-8") as o:
        for rel in sorted(remove): o.write(rel + "\n")
    print(f"overlay: {len(add)} path(s) to add, {len(remove)} of Winlator's to remove first")

main(*sys.argv[1:5])
if len(sys.argv) > 6: overlay(sys.argv[1], sys.argv[3], sys.argv[5], sys.argv[6])
