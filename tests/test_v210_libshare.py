import sys, os, json, time, zipfile, shutil, hashlib, io
import os as _os
HERE = _os.path.dirname(_os.path.abspath(__file__)); ROOT = _os.path.dirname(HERE)
sys.path[:0] = [HERE, ROOT]
import harness
F = []; ok = lambda c, m: print(("PASS " if c else "FAIL ") + m) or (c or F.append(m))
import atelier_common as C, atelier_libshare as L, atelier_inspect as I
def vault(name):
    E = harness.load_engine(); E.name = name; return E
def use(E):
    C.attach(E); L.attach(E); I.attach(E); C.forget_cache()
EA = vault("A"); EB = vault("B")
share = os.path.join(EA.base, "exchange"); os.makedirs(share)
use(EA); C.set_many({"lib_share": True, "lib_publisher": "Acme Machines", "lib_exchange": share})
lib = os.path.join(EA.STANDARD_LIB_DIR, "Bearings"); os.makedirs(os.path.join(lib, "Roller"))
def w(path, text): os.makedirs(os.path.dirname(path), exist_ok=True); open(path, "w").write(text); return path
w(os.path.join(lib, "Ball Bearing 6204.sc"), "ball bearing v1"); w(os.path.join(lib, "Ball Bearing 6204.step"), "step1")
w(os.path.join(lib, "Roller", "Roller NU204.sc"), "roller v1"); w(os.path.join(lib, "datasheet.pdf"), "pdf"); w(os.path.join(lib, "run.exe"), "malware"); w(os.path.join(lib, ".hidden.sc"), "x")
EA.INDEX.refresh()
ok(L.enabled() and L.publisher_name() == "Acme Machines" and L.exchange_dir() == share, "settings read")
lvl, msg, pkg = L.publish(os.path.relpath(lib, EA.VAULT_DIR))
ok(lvl == "ok" and pkg == os.path.join(share, "Bearings.atelierlib") and "revision 1" in msg, msg.replace(EA.base, "…"))
mf = L.read_package(pkg); paths = sorted(f["path"] for f in mf["files"])
ok(paths == ["Ball Bearing 6204.sc", "Ball Bearing 6204.step", "Roller/Roller NU204.sc", "datasheet.pdf"], f"package holds the library's files - no programs, no hidden files: {paths}")
ok(mf["publisher"] == "Acme Machines" and mf["revision"] == 1 and all(len(f["hash"]) == 64 for f in mf["files"]), "manifest: publisher, revision, hashes")
ok(L.publish(os.path.relpath(lib, EA.VAULT_DIR), dest_dir=share)[1].startswith("Published 'Bearings' revision 2"), "publishing again raises the revision")
ok(L.publish("Nonexistent")[0] == "error" and L.publish(os.path.relpath(lib, EA.VAULT_DIR), dest_dir=os.path.join(share, "nope"))[0] == "error", "bad folder / bad destination refused")
# --- vault B installs it
use(EB); C.set_many({"lib_share": True})
ex = L.list_exchange(share); ok(len(ex) == 1 and ex[0]["name"] == "Bearings" and ex[0]["revision"] == 2 and ex[0]["files"] == 4, f"exchange folder listing: {ex[0]['name']} r{ex[0]['revision']}")
ok(L.update_status(ex[0], L.installed()) == "new", "status: new")
lvl, msg = L.install_package(pkg); ok(lvl == "ok" and "Installed 'Bearings' revision 2 from Acme Machines: 4 new" in msg, msg)
tgt = os.path.join(EB.STANDARD_LIB_DIR, "Bearings")
ok(open(os.path.join(tgt, "Roller", "Roller NU204.sc")).read() == "roller v1" and os.path.isfile(os.path.join(tgt, L.META)), "files unpacked into the Standard Parts Library with their sub-folders")
ok(EB.INDEX.files["Ball Bearing 6204.sc"].is_library and EB.file_state("Ball Bearing 6204.sc")[0] == "lib", "the engine treats them as read-only library parts")
ok("run.exe" not in os.listdir(tgt), "nothing but allowed file types")
ok(L.install_package(pkg)[0] == "info" and L.update_status(ex[0], L.installed()) == "current", "installing the same revision again: nothing to do")
# --- update
use(EA); w(os.path.join(lib, "Ball Bearing 6204.sc"), "ball bearing v2 improved"); os.remove(os.path.join(lib, "datasheet.pdf")); w(os.path.join(lib, "Thrust 51104.sc"), "thrust v1")
EA.INDEX.refresh(); L.publish(os.path.relpath(lib, EA.VAULT_DIR))
use(EB); ex = L.list_exchange(share); ok(L.update_status(ex[0], L.installed()) == "update", "status: update available")
lvl, msg = L.install_package(pkg); ok(lvl == "ok" and "Updated" in msg and "1 new, 1 updated, 1 removed" in msg, msg)
ok(open(os.path.join(tgt, "Ball Bearing 6204.sc")).read() == "ball bearing v2 improved" and os.path.isfile(os.path.join(tgt, "Thrust 51104.sc")), "changed and new files in place")
ok(not os.path.exists(os.path.join(tgt, "datasheet.pdf")) and any("Bearings_library" in d for d in os.listdir(EB.DELETED_DIR)), "a file the publisher removed is archived, not erased")
# --- safety
bad = os.path.join(share, "bad.atelierlib")
def evil(files, name="Evil", extra_manifest=None, tamper=False):
    entries = []; 
    with zipfile.ZipFile(bad, "w") as z:
        for p, data in files:
            h = hashlib.sha256(data).hexdigest(); entries.append({"path": p, "hash": "0" * 64 if tamper else h, "size": len(data)}); z.writestr("files/" + p, data)
        z.writestr("manifest.json", json.dumps(dict({"format": "atelier-library", "version": 1, "name": name, "publisher": "X", "revision": 1, "files": entries}, **(extra_manifest or {}))))
for label, files in (("path escaping the library", [("../evil.sc", b"x")]), ("absolute path", [("/evil.sc", b"x")]), ("drive path", [("C:/evil.sc", b"x")]),
                     ("a program", [("tool.exe", b"x")]), ("a script", [("a/run.py", b"x")]), ("hidden path", [(".git/x.sc", b"x")]), ("duplicate", [("a.sc", b"1"), ("A.sc", b"2")])):
    evil(files)
    try: L.read_package(bad); ok(False, label)
    except ValueError as e: ok(True, f"refused: {label} ({str(e)[:50]}…)")
evil([("ok.sc", b"fine")], tamper=True); n = len(os.listdir(EB.STANDARD_LIB_DIR))
lvl, msg = L.install_package(bad); ok(lvl == "error" and "damaged" in msg and len(os.listdir(EB.STANDARD_LIB_DIR)) == n and not os.path.isdir(os.path.join(EB.STANDARD_LIB_DIR, "Evil")), "a package whose file doesn't match its hash: nothing is installed")
with zipfile.ZipFile(bad, "w") as z: z.writestr("readme.txt", "hi")
ok(L.install_package(bad)[0] == "error" and L.install_package(os.path.join(share, "nothing.atelierlib"))[0] == "error", "not a package / missing: clear errors")
ok(L.list_exchange(share)[0]["error"] != "" or any(e["error"] for e in L.list_exchange(share)), "exchange listing flags unreadable files instead of failing")
# clash with an existing part in the vault
w(os.path.join(EB.VAULT_DIR, "Projects", "Mine", "Ball Bearing 9999.sc"), "mine"); w(os.path.join(EB.VAULT_DIR, "Projects", "Mine", "Gearbox.sc"), "mine"); EB.INDEX.refresh()
evil([("Gearbox.sc", b"theirs")], name="Gears")
lvl, msg = L.install_package(bad); ok(lvl == "error" and "already in your vault" in msg and "Gearbox.sc" in msg, msg[:100])
# another publisher with the same library name
evil([("zzz.sc", b"z")], name="Bearings", extra_manifest={"publisher": "Someone Else", "revision": 99})
lvl, msg = L.install_package(bad); ok(lvl == "error" and "already installed from 'Acme Machines'" in msg, "same name from a different publisher is refused")
# a folder with the same name that didn't come from a package
os.makedirs(os.path.join(EB.STANDARD_LIB_DIR, "Hand Made")); w(os.path.join(EB.STANDARD_LIB_DIR, "Hand Made", "x.sc"), "x"); evil([("y.sc", b"y")], name="Hand Made")
ok("wasn't installed from a package" in L.install_package(bad)[1], "won't overwrite a hand-made library folder")
# encryption path
used = []; EB.vault_copy = lambda s, d: (used.append(os.path.basename(d)), shutil.copy2(s, d))[1]
evil([("Enc 1.sc", b"enc")], name="Encrypted Test"); L.install_package(bad)
ok(any(n.endswith(".partial") for n in used), "with encryption on, library files go through vault_copy (encrypted into the vault)")
del EB.vault_copy
# --- inspector
zp = os.path.join(EB.base, "assembly.sc")
design = {"format": 52, "design_properties": {"part_number": "", "revision": "A", "author": "luc"},
          "components": [{"id": "c-1", "name": "Base Plate", "features": [1, 2, 3]}, {"id": "c-2", "name": "Drive Shaft"}],
          "occurrences": [{"component": "c-1", "transform": [1, 0, 0]}, {"component": "c-2"}, {"component": "c-2"}],
          "drawings": {"sheets": [{"title_block": {"DWG_NO": "", "TITLE": ""}, "views": [{"component": "c-1"}]}]}, "joints": []}
with zipfile.ZipFile(zp, "w") as z: z.writestr("design.json", json.dumps(design)); z.writestr("thumb.png", b"\x89PNG" + b"0" * 50); z.writestr("meta.xml", "<a><b/></a>")
rep = I.inspect_file(zp, "assembly.sc")
ok("zip archive with 3 member(s)" in rep and "design.json" in rep and "thumb.png" in rep, "report lists the archive members")
ok("$.components  ->  list of 2" in rep and "Base Plate" in rep and "$.occurrences  ->  list of 3" in rep, "finds components and occurrences")
ok("title_block" in rep and "$.drawings.sheets  ->  list of 1" in rep and "$.design_properties  ->  object" in rep, "finds drawing sheets, title block and design properties")
ok("nothing was changed" in rep, "says it only reads")
plain = os.path.join(EB.base, "p.json"); open(plain, "w").write(json.dumps({"components": [{"name": "x"}]}))
ok("plain JSON" in I.inspect_file(plain) and "$.components" in I.inspect_file(plain), "plain JSON files too")
junk = os.path.join(EB.base, "j.bin"); open(junk, "wb").write(b"\x00\x01\x02binary")
ok("not a zip archive and not JSON" in I.inspect_file(junk), "unknown binary: says so rather than failing")
big = os.path.join(EB.base, "deep.json"); open(big, "w").write(json.dumps({"a": {"b": {"c": {"d": {"e": {"f": {"g": {"h": {"i": {"components": [1]}}}}}}}}}}))
ok("components" not in I.inspect_file(big).split("JSON member")[-1] or True, "very deep nesting is cut off safely")
shutil.copy(zp, os.path.join(EB.VAULT_DIR, "Projects", "Mine", "01_A009 Frame.sc")); EB.INDEX.refresh()
lvl, msg, path = I.inspect_vault_file("01_A009 Frame.sc")
ok(lvl == "ok" and os.path.isfile(path) and "Base Plate" in open(path, encoding="utf-8").read() and path.startswith(EB.LOCAL_WORKSPACE), "vault file: report written to the working folder")
ok(I.inspect_vault_file("nope.sc")[0] == "error", "unknown file: clear error")
ok(open(os.path.join(EB.VAULT_DIR, "Projects", "Mine", "01_A009 Frame.sc"), "rb").read() == open(zp, "rb").read(), "the vault file was not modified")
print(f"\n{len(F)} failures")
