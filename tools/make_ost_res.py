#!/usr/bin/env python3
"""This version's name in the app's texts.

    python3 -I tools/make_ost_res.py BRANDING RES OUT

BRANDING is the file of that name: the names are there, none are here.
RES is the app's res folder as it is built (Winlator's with the original's
over it), OUT a folder of resources that go over it (build.sh gives it to
Gradle as a build type's). For every values* folder of RES, OUT gets one file
with the texts that name the app, naming it as BRANDING says, and with the
app's name itself.

A build made from this repository is a changed version, not the original
(NOTICE, term (c)), and the app says which one it is wherever it names itself.
The texts in src/main/res stay the original's, so that its changes merge as
they are.

Two things are kept apart, each with its own line in BRANDING:
- the app's name (original_name), replaced by name / name.<qualifier>;
- the original's credit (credit), which is never changed, also where it holds
  the app's name. In the texts CREDITS below, credit_line and credit_url go
  before it.

Also left as they are, KEEP below: the texts that speak of the original
project, who makes it and how to support it, and the lines that put the name
before the version, which carries this version's suffix itself.
"""
import os, re, sys

KEEP = {
    "saipen_licence_info_title", "saipen_licence_info_text",
    "saipen_cheat_fan", "saipen_support_sub",
    "saipen_version", "saipen_whats_new_title",
}
# the texts that are the credits: (what our line goes after, how it is written there)
CREDITS = {
    "saipen_credits": ("<![CDATA[", '{line}<br/><a href="https://{url}">{url}</a><br/><br/>Based on:<br/>'),
    "saipen_credits_plain": (">", "{line}, https://{url}. Based on: "),
}
ENTRY = re.compile(r'<(string|string-array|plurals)\s+name="([^"]+)"[^>]*>.*?</\1>', re.S)
HELD = "\x00credit\x00"   # stands for the credit while the name is replaced


def branding(path):
    b = {}
    for line in open(path, encoding="utf-8"):
        line = line.rstrip("\n")
        if not line.strip() or line.lstrip().startswith("#") or "=" not in line: continue
        k, v = line.split("=", 1)
        b[k.strip()] = v
    for k in ("original_name", "name", "credit", "credit_line", "credit_url"):
        if not b.get(k): sys.exit("%s: no %s" % (path, k))
    return b


def main(brand, res, out):
    b = branding(brand)
    orig, credit = b["original_name"], b["credit"]
    names = {k[len("name."):]: v for k, v in b.items() if k.startswith("name.")}
    total = credits = renamed = 0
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
                if key in seen: continue
                if key in CREDITS:
                    if credit not in whole:
                        sys.exit("%s/%s: %s does not hold the credit \"%s\" (BRANDING, credit)" % (d, f, key, credit))
                    at, ours = CREDITS[key]
                    seen.add(key); credits += 1
                    entries.append(whole.replace(at, at + ours.format(line=b["credit_line"], url=b["credit_url"]), 1))
                    continue
                if key in KEEP: continue
                held = whole.replace(credit, HELD)
                if orig not in held: continue
                seen.add(key); renamed += 1
                entries.append(held.replace(orig, name).replace(HELD, credit))
        # a language with texts of its own, or a name of its own, but the app's name from the default
        if "app_name" not in seen and (entries or qualifier in names):
            entries.insert(0, '<string name="app_name">%s</string>' % name)
        if not entries: continue
        os.makedirs(os.path.join(out, d), exist_ok=True)
        with open(os.path.join(out, d, "ost_strings.xml"), "w", encoding="utf-8") as w:
            w.write('<?xml version="1.0" encoding="utf-8"?>\n'
                    '<!-- made by tools/make_ost_res.py from BRANDING: do not edit -->\n<resources>\n')
            for e in entries: w.write("    " + e + "\n")
            w.write("</resources>\n")
        total += len(entries)
        print("  %-16s %3d text(s) as %s" % (d, len(entries), name))
    if not renamed: sys.exit("no text holds \"%s\": is original_name in BRANDING still the original's name?" % orig)
    if not credits: sys.exit("no credits text found: the original's credit would go unmarked")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3])
