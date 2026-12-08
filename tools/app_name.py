#!/usr/bin/env python3
"""The app's name in its texts, from the file BRANDING.

    python3 -I tools/app_name.py BRANDING RES OUT

RES is the app's res folder as it is built (Winlator's with ours over it). If
BRANDING gives the app another name than the texts write (name against
written_as), OUT gets, for every values* folder of RES, one file with the
texts that name the app, naming it as BRANDING says, and with app_name.
build.sh gives OUT to Gradle as resources of the build type, which go over
those of main: no text in src/main/res is rewritten, and a translation that
is added later is renamed with the rest.

If the name is as written, nothing is made and the build is what it was.

The credit (credit in BRANDING) is not the app's name, although it may hold
it: it is taken out of each text before the name is replaced and put back
after, so it keeps its wording whatever the app is called.
"""
import os, re, sys

ENTRY = re.compile(r'<(string|string-array|plurals)\s+name="([^"]+)"[^>]*>.*?</\1>', re.S)
HELD = "\x00credit\x00"   # stands for the credit while the name is replaced


def branding(path):
    b = {}
    for line in open(path, encoding="utf-8"):
        line = line.rstrip("\n")
        if not line.strip() or line.lstrip().startswith("#") or "=" not in line: continue
        k, v = line.split("=", 1)
        b[k.strip()] = v
    for k in ("written_as", "name", "credit"):
        if not b.get(k): sys.exit("%s: no %s" % (path, k))
    return b


def rename(text, written, name, credit):
    """One text with the app's name replaced, the credit left as it is."""
    return text.replace(credit, HELD).replace(written, name).replace(HELD, credit)


def renamed(res, b):
    """{values folder: [texts under their new name]} for what BRANDING changes."""
    written, credit = b["written_as"], b["credit"]
    names = {k[len("name."):]: v for k, v in b.items() if k.startswith("name.")}
    out, found = {}, 0
    for d in sorted(os.listdir(res)):
        if d != "values" and not d.startswith("values-"): continue
        qualifier = d[len("values-"):] if d != "values" else ""
        name = names.get(qualifier, b["name"])
        entries, seen = [], set()
        for f in sorted(os.listdir(os.path.join(res, d))):
            if not f.endswith(".xml"): continue
            text = open(os.path.join(res, d, f), encoding="utf-8").read()
            text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
            for m in ENTRY.finditer(text):
                key, whole = m.group(2), m.group(0)
                if key in seen or written not in whole.replace(credit, HELD): continue
                seen.add(key); found += 1
                if name != written: entries.append(rename(whole, written, name, credit))
        # a language with a name of its own takes app_name from the default
        if name != written and "app_name" not in seen and (entries or qualifier in names):
            entries.insert(0, '<string name="app_name">%s</string>' % name)
        if entries: out[d] = (name, entries)
    if not found:
        sys.exit("no text holds \"%s\": is written_as in BRANDING still what the texts write?" % written)
    return out


def main(brand, res, out):
    made = renamed(res, branding(brand))
    if not made:
        print("  the name is as the texts write it: nothing to change")
        return
    for d, (name, entries) in made.items():
        os.makedirs(os.path.join(out, d), exist_ok=True)
        with open(os.path.join(out, d, "app_name.xml"), "w", encoding="utf-8") as w:
            w.write('<?xml version="1.0" encoding="utf-8"?>\n'
                    '<!-- made by tools/app_name.py from BRANDING: do not edit -->\n<resources>\n')
            for e in entries: w.write("    " + e + "\n")
            w.write("</resources>\n")
        print("  %-16s %3d text(s) as %s" % (d, len(entries), name))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3])
