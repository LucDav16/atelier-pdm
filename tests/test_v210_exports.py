import sys, os, time, threading, shutil
import os as _os
HERE = _os.path.dirname(_os.path.abspath(__file__)); ROOT = _os.path.dirname(HERE)
sys.path[:0] = [HERE, ROOT]
import harness
F = []; ok = lambda c, m: print(("PASS " if c else "FAIL ") + m) or (c or F.append(m))
STEP = "ISO-10303-21;\nHEADER;\nENDSEC;\nDATA;\nENDSEC;\nEND-ISO-10303-21;\n"
def setup():
    E = harness.load_engine()
    import atelier_common as C, atelier_exports as X
    C.attach(E); C.forget_cache()
    for k in ("ORIG",): getattr(X, k).clear()
    X._TABLE["ok"] = False
    CALLS = {"step": 0, "stl": 0, "mode": "good", "tamper": False}
    def can_convert(f, kind): return os.path.splitext(f)[1].lower() == ".sc"
    def cad_convert(src, out):
        kind = os.path.splitext(out)[1].lower()
        if kind == ".step":
            CALLS["step"] += 1
            if CALLS["mode"] == "fail": return False, "solidcraft-cli exited with an error"
            if CALLS["mode"] == "garbage": open(out, "w").write("not a step file"); return True, "ok"
            if CALLS["mode"] == "slow":
                open(out, "w").write(STEP); time.sleep(0.4); return True, "ok"
            open(out, "w").write(STEP + "/* from " + open(src).read() + " */\n"); return True, "ok"
        CALLS["stl"] += 1; open(out, "w").write("solid x\nendsolid x\n"); return True, "ok"
    E.can_convert, E.cad_convert = can_convert, cad_convert
    X.install(E)
    E.create_project("Rig")
    return E, C, X, CALLS
def wait():
    import atelier_common as C
    for _ in range(100):
        if not C.busy(): break
        time.sleep(0.05)
    time.sleep(0.05)
def put(E, name, text, folder="Parts"):
    d = os.path.join(E.VAULT_DIR, "Projects", "01_Rig", folder); os.makedirs(d, exist_ok=True)
    p = os.path.join(d, name); open(p, "w").write(text); E.INDEX.refresh(); return p
def edit_and_check_in(E, name, text, comment="edit"):
    E.check_out(name); open(E.sandbox_path(name), "w").write(text); return E.check_in(name, comment)

E, C, X, CALLS = setup()
notes = []; C.start_poller(None, lambda m, l: notes.append((l, m))); C._POLL["notify"] = lambda m, l: notes.append((l, m))
p = put(E, "01_0001 Plate.sc", "plate v1")
lvl, msg = edit_and_check_in(E, "01_0001 Plate.sc", "plate v2")
ok(lvl == "ok" and "STEP is being created in the background" in msg, f"check-in returns at once and says STEP is coming: {msg}")
wait(); C.drain()
step = os.path.splitext(p)[0] + ".step"
ok(os.path.isfile(step) and open(step).read().startswith("ISO-10303"), "STEP appears next to the part")
ok("/* from plate v2 */" in open(step).read(), "made from the CHECKED-IN content")
ok(os.path.isfile(os.path.splitext(p)[0] + ".stl") and CALLS["stl"] == 1, "STL still made by the engine at check-in")
ok(any("STEP created for '01_0001 Plate.sc'" in m for l, m in notes), f"user told when it's done: {notes[-1:]}")
with E.db() as c:
    ok(c.execute("SELECT COUNT(*) FROM export_state WHERE filename='01_0001 Plate.sc'").fetchone()[0] == 1, "state recorded")
    ok(any(r[0] == "STEP Generated" for r in c.execute("SELECT action FROM audit_log WHERE filename='01_0001 Plate.sc'")), "audit trail entry")
n0 = CALLS["step"]
edit_and_check_in(E, "01_0001 Plate.sc", "plate v2"); wait()
ok(CALLS["step"] == n0, "same contents checked in again: STEP not regenerated")
edit_and_check_in(E, "01_0001 Plate.sc", "plate v3 with a hole"); wait()
ok(CALLS["step"] == n0 + 1 and "plate v3" in open(step).read(), "geometry changed: STEP regenerated")
ok(any(f.endswith(".step") and f.startswith("01_0001 Plate_A-01_") for f in os.listdir(E.HISTORY_DIR)), "previous STEP kept in _History")
old = [f for f in os.listdir(E.HISTORY_DIR) if f.endswith(".step")][0]
ok("plate v2" in open(os.path.join(E.HISTORY_DIR, old)).read(), "and it's the previous one")
# settings
C.set_many({"auto_keep_step_history": False, "auto_regen_changed": False}); 
n_hist = len([f for f in os.listdir(E.HISTORY_DIR) if f.endswith(".step")]); n0 = CALLS["step"]
edit_and_check_in(E, "01_0001 Plate.sc", "plate v3 with a hole"); wait()
ok(CALLS["step"] == n0 + 1, "'only when changed' off: regenerated even when identical")
ok(len([f for f in os.listdir(E.HISTORY_DIR) if f.endswith(".step")]) == n_hist, "'keep previous STEP' off: nothing archived")
C.set_many({"auto_keep_step_history": True, "auto_regen_changed": True})
# assemblies
pa = put(E, "01_A001 Frame.sc", "frame references 01_0001 Plate.sc", "Assemblies")
n0 = CALLS["step"]; msg = edit_and_check_in(E, "01_A001 Frame.sc", "frame v2 refs 01_0001 Plate.sc")[1]; wait()
ok(CALLS["step"] == n0 and "STEP" not in msg and not os.path.exists(os.path.splitext(pa)[0] + ".step"), "assembly (A-number): no STEP by default, check-in message clean")
pb = put(E, "Unnumbered Asm.sc", "refers to 01_0001 Plate.sc", "Assemblies")
ok(X.is_assembly("Unnumbered Asm.sc") and not X.is_assembly("01_0001 Plate.sc"), "a file that references other models counts as an assembly")
C.set_many({"auto_include_asm": True}); edit_and_check_in(E, "01_A001 Frame.sc", "frame v3 refs 01_0001 Plate.sc"); wait()
ok(os.path.isfile(os.path.splitext(pa)[0] + ".step"), "assemblies switched on: STEP made")
C.set_many({"auto_include_asm": False})
# STL off
C.set_many({"auto_stl": False}); n_stl = CALLS["stl"]
msg = edit_and_check_in(E, "01_0001 Plate.sc", "plate v4")[1]; wait()
ok(CALLS["stl"] == n_stl and "Mesh not updated" not in msg, f"STL off: engine not asked to make one, no confusing note: {msg}")
ok(X.make_stl("01_0001 Plate.sc")[0] == "ok" and CALLS["stl"] == n_stl + 1, "manual 'Regenerate' still makes the STL")
C.set_many({"auto_stl": True})
# STEP off
C.set_many({"auto_step": False}); n0 = CALLS["step"]
msg = edit_and_check_in(E, "01_0001 Plate.sc", "plate v5")[1]; wait()
ok(CALLS["step"] == n0 and "STEP" not in msg, "STEP off: nothing made, message clean")
X.sync_derived_exts(); ok(".step" not in E.DERIVED_EXTS, ".step no longer travels as a derived file when off")
C.set_many({"auto_step": True}); X.sync_derived_exts(); ok(".step" in E.DERIVED_EXTS, "...and does when on")
# failures never break check-in
CALLS["mode"] = "fail"; notes.clear()
lvl, msg = edit_and_check_in(E, "01_0001 Plate.sc", "plate v6"); wait(); C.drain()
ok(lvl == "ok" and any(l == "warn" and "exited with an error" in m for l, m in notes), f"converter fails: check-in still ok, warning shown: {notes[-1:]}")
CALLS["mode"] = "garbage"; notes.clear(); edit_and_check_in(E, "01_0001 Plate.sc", "plate v7"); wait(); C.drain()
ok(any("didn't produce a STEP file" in m for l, m in notes) and "not a step file" not in open(step).read(), "converter output that isn't STEP is rejected; the old STEP is kept")
CALLS["mode"] = "good"
# stale protection
CALLS["mode"] = "slow"; notes.clear()
edit_and_check_in(E, "01_0001 Plate.sc", "plate v8"); time.sleep(0.1)
open(p, "a").write(" tampered meanwhile")                     # a newer check-in lands while converting
wait(); C.drain()
ok(any("skipped - a newer version" in m for l, m in notes), "a newer check-in during conversion: the stale STEP is discarded")
CALLS["mode"] = "good"
# manual regenerate + bulk
os.remove(step); r = X.regenerate("01_0001 Plate.sc"); ok([x[0] for x in r] == ["ok", "ok"] and os.path.isfile(step), "right-click Regenerate STEP / STL")
os.remove(step); ok("01_0001 Plate.sc" in X.missing_parts(), "bulk: parts without a STEP are listed")
lvl, msg = X.regenerate_job(X.missing_parts()); ok(lvl == "ok" and os.path.isfile(step) and "Regenerated" in msg, f"bulk job: {msg}")
# rename keeps state
st = X._state("01_0001 Plate.sc"); ok(st is not None, "state exists before rename")
E._rename_group(p, "01_0001 Base Plate")
ok(X._state("01_0001 Base Plate.sc") is not None and X._state("01_0001 Plate.sc") is None, "rename moves the export record")
ok(os.path.isfile(os.path.join(os.path.dirname(p), "01_0001 Base Plate.step")), "STEP renamed with the part (engine companion logic)")
# delete takes the STEP along
E.INDEX.refresh(); r = E.delete_component("01_0001 Base Plate.sc"); ok(r[0] == "ok", f"delete: {r}")
ok(not os.path.exists(os.path.join(os.path.dirname(p), "01_0001 Base Plate.step")), "deleting the part moves its STEP to _History/_Deleted too")
# PhysCAD style: no converter, STEP exported into the working folder
E2, C2, X2, CALLS2 = setup()
E2.CAD_MODEL_EXTS.add(".physcad")
E2.can_convert = lambda f, k: False
pp = put(E2, "01_0002 Bracket.physcad", "physcad part")
E2.check_out("01_0002 Bracket.physcad"); open(E2.sandbox_path("01_0002 Bracket.physcad"), "w").write("physcad part v2")
open(os.path.join(E2.LOCAL_WORKSPACE, "01_0002 Bracket.step"), "w").write(STEP + "/* exported from PhysCAD */")
lvl, msg = E2.check_in("01_0002 Bracket.physcad", "x")
ok("Your exported STEP was saved with the part" in msg and "exported from PhysCAD" in open(os.path.splitext(pp)[0] + ".step").read(), f"PhysCAD: the STEP you exported is saved with the part: {msg}")
E2.check_out("01_0002 Bracket.physcad"); open(E2.sandbox_path("01_0002 Bracket.physcad"), "w").write("physcad part v3")
lvl, msg = E2.check_in("01_0002 Bracket.physcad", "x"); ok(lvl == "ok" and "STEP" not in msg, "no new STEP exported: nothing claimed, nothing changed")
ok("no command-line export" in X2.converter_problem("01_0002 Bracket.physcad"), "explains why PhysCAD can't do it automatically")
# vault encryption path uses vault_copy
E3, C3, X3, CALLS3 = setup(); used = []
E3.vault_copy = lambda s, d: (used.append(os.path.basename(d)), shutil.copy2(s, d))[1]
p3 = put(E3, "01_0003 Pin.sc", "pin"); edit_and_check_in(E3, "01_0003 Pin.sc", "pin v2"); wait()
ok(any(n.endswith(".step.partial") for n in used) and any(n.endswith(".sc") for n in used), "with encryption: the vault copy goes through vault_copy (decrypted in, encrypted out)")
print(f"\n{len(F)} failures")
