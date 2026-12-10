#!/usr/bin/env python3
"""This version's name in the app's texts.

    python3 -I tools/make_ost_res.py BRANDING RES OUT [list]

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
- the app's name (original_name), replaced by name / name.<qualifier>, as a
  whole word and only where it is the app (not_app_before, not_app_after);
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
    "saipen_version", "saipen_whats_new_title", "saipen_whats_new",
    "saipen_recap_brand",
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


def renamer(b):
    """The app's name replaced where it is the app: text -> (text, how often)."""
    word = re.compile(r"(?<![A-Za-z0-9])" + re.escape(b["original_name"]) + r"(?![A-Za-z0-9])")
    before = re.compile(b["not_app_before"]) if b.get("not_app_before") else None
    after = re.compile(b["not_app_after"]) if b.get("not_app_after") else None

    def rename(text, name):
        n = 0
        def one(m):
            nonlocal n
            if before and before.search(text[max(0, m.start() - 40):m.start()]): return m.group(0)
            if after and after.match(text, m.end()): return m.group(0)
            n += 1
            return name
        return word.sub(one, text), n
    return rename


def main(brand, res, out, show=False):
    b = branding(brand)
    orig, credit = b["original_name"], b["credit"]
    rename = renamer(b)
    not_app = set(b.get("not_app_keys", "").split())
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
                if key in KEEP or key in not_app: continue
                held = whole.replace(credit, HELD)
                if orig not in held: continue
                new, n = rename(held, name)
                if not n: continue
                seen.add(key); renamed += 1
                entries.append(new.replace(HELD, credit))
                if show: print("    %s: %s" % (key, " ".join(new.replace(HELD, credit).split())[:300]))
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
    main(sys.argv[1], sys.argv[2], sys.argv[3], len(sys.argv) > 4 and sys.argv[4] == "list")
