#!/usr/bin/env python3
"""tools/app_name.py: the app's name is replaced, the credit is not.

    python3 -I tests/test_app_name.py
"""
import os, sys, tempfile, xml.dom.minidom

sys.dont_write_bytecode = True   # no tools/__pycache__ in the repository

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
import app_name

RES = os.path.join(HERE, "..", "src", "main", "res")
BRAND = os.path.join(HERE, "..", "BRANDING")
failed = 0


def check(what, ok):
    global failed
    print("  %s   %s" % ("ok  " if ok else "FAIL", what))
    if not ok: failed += 1


def written(b, res=RES):
    """All the texts tools/app_name.py makes for these names, as one string a folder."""
    with tempfile.TemporaryDirectory() as out:
        with tempfile.NamedTemporaryFile("w", suffix=".txt", encoding="utf-8", delete=False) as f:
            for k, v in b.items(): f.write("%s=%s\n" % (k, v))
        try: app_name.main(f.name, res, out)
        finally: os.unlink(f.name)
        got = {}
        for d in sorted(os.listdir(out)):
            p = os.path.join(out, d, "app_name.xml")
            xml.dom.minidom.parse(p)                      # it is XML Android can read
            got[d] = open(p, encoding="utf-8").read()
        return got


# what the texts write and the credit are BRANDING's; the names are the test's
# own, so the test holds whatever name BRANDING gives the app
ours = app_name.branding(BRAND)
ours = {k: v for k, v in ours.items() if not k.startswith("name")}
old, credit = ours["written_as"], ours["credit"]
ours["name"] = old

# 1. a name that is as the texts write it changes nothing in the build
check("the name as written changes nothing", written(ours) == {})

# 2. a new name, on texts made for the test: a text that names the app, one
#    that is the credit alone, one that holds both, one that holds neither
def made_res(folder):
    d = os.path.join(folder, "values"); os.makedirs(d)
    with open(os.path.join(d, "strings.xml"), "w", encoding="utf-8") as f:
        f.write('<resources>\n'
                '<string name="app_name">%(n)s</string>\n'
                '<string name="back">Back to %(n)s</string>\n'
                '<string name="credits"><![CDATA[%(c)s<br/>GNU GPL 3]]></string>\n'
                '<string name="about">%(n)s is free. %(c)s.</string>\n'
                '<string name="other">Nothing here</string>\n'
                '<!-- a comment about %(n)s is not a text -->\n'
                '</resources>\n' % {"n": old, "c": credit})

new = dict(ours, name="Brush Pad")
with tempfile.TemporaryDirectory() as res:
    made_res(res)
    t = written(new, res)["values"]
check("a text that names the app is renamed", "<string name=\"back\">Back to Brush Pad</string>" in t)
check("app_name is renamed", "<string name=\"app_name\">Brush Pad</string>" in t)
check("a text that is the credit alone is left to the original", 'name="credits"' not in t)
check("in a text with both, the name changes and the credit does not",
      "<string name=\"about\">Brush Pad is free. %s.</string>" % credit in t)
check("a text without the name is left to the original", 'name="other"' not in t)

# 2b. the same on the real texts: the old name is left only inside the credit
got = written(new)
check("the real texts: the old name is left only inside the credit",
      bool(got) and all(old not in t.replace(credit, "") for t in got.values()))

# 3. a language with a name of its own, also when it has no app_name of its own
got = written(dict(new, **{"name.ja": "ブラシパッド"}))
check("name.ja is used for values-ja and only there",
      "ブラシパッド" in got["values-ja"] and "Brush Pad" not in got["values-ja"]
      and "ブラシパッド" not in got["values"])
check("values-ja gets app_name", '<string name="app_name">ブラシパッド</string>' in got["values-ja"])

# 4. a name the texts do not write stops the build instead of passing unnoticed
try:
    written(dict(ours, written_as="No Such Name", name="Brush Pad")); stopped = False
except SystemExit as e:
    stopped = "written_as" in str(e)
check("a written_as that no text holds is an error", stopped)

sys.exit(1 if failed else 0)
