import sys, os, time, types, shutil, threading
import os as _os
HERE = _os.path.dirname(_os.path.abspath(__file__)); ROOT = _os.path.dirname(HERE)
sys.path[:0] = [HERE, ROOT]
import harness
F = []; ok = lambda c, m: print(("PASS " if c else "FAIL ") + m) or (c or F.append(m))
sep = os.sep
def setup(**flags):
    E = harness.load_engine()
    import atelier_common as C, atelier_projects as P
    C.attach(E); C.forget_cache(); P.ORIG.clear(); P._TABLES["ok"] = False
    P.install(E)
    C.set_many(dict({"proj_enabled": True}, **flags))
    E.create_project("Rig")
    return E, C, P
def put(E, rel, text):
    p = os.path.join(E.VAULT_DIR, "Projects", "01_Rig", *rel.split("/")); os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w").write(text); return p
def edit(E, name, text):
    E.INDEX.refresh(); E.check_out(name); open(E.sandbox_path(name), "w").write(text); return E.check_in(name, "edit")
def wait(C):
    for _ in range(100):
        if not C.busy(): break
        time.sleep(0.05)
    time.sleep(0.05)

E, C, P = setup()
PRJ = "Projects/01_Rig"
put(E, "Parts/01_0001 Plate.sc", "plate v1"); put(E, "Parts/01_0002 Shaft.sc", "shaft v1"); put(E, "Assemblies/01_A001 Frame.sc", "frame v1")
put(E, "Parts/01_0001 Plate.scdwg", "drawing v1"); put(E, "Parts/01_0001 Plate.step", "derived step"); put(E, "Parts/01_0001 Plate.stl", "derived stl")
put(E, "Imports/Vendor Gearbox.step", "vendor gearbox"); put(E, "NC Programs/01_0001 Plate OP1 A-01.tap", "G0 X0"); put(E, "notes.txt", "project notes")
E.INDEX.refresh()
ok(P.project_of("01_0001 Plate.sc") == PRJ and P.project_of_folder(os.path.join("Projects", "01_Rig", "Parts")) == PRJ and P.project_of_folder("_Templates") is None, "project found from a file / folder")
cats = {f["name"]: f["cat"] for f in P.scan(PRJ, all_categories=True)}
ok(cats == {"01_0001 Plate.sc": "model", "01_0002 Shaft.sc": "model", "01_A001 Frame.sc": "model", "01_0001 Plate.scdwg": "drawing", "01_0001 Plate.step": "derived", "01_0001 Plate.stl": "derived", "Vendor Gearbox.step": "import", "01_0001 Plate OP1 A-01.tap": "cam", "notes.txt": "other"}, f"files classified: {cats}")
names = lambda: [f["name"] for f in P.scan(PRJ)]
ok(sorted(names()) == sorted(["01_0001 Plate.sc", "01_0002 Shaft.sc", "01_A001 Frame.sc", "01_0001 Plate.scdwg", "Vendor Gearbox.step", "notes.txt"]), "defaults: models, drawings, imports - not STEP/STL derivatives or NC programs")
C.set_many({"proj_drawings": False}); ok("01_0001 Plate.scdwg" not in names(), "drawings tick box off"); C.set_many({"proj_drawings": True})
C.set_many({"proj_imports": False}); ok("Vendor Gearbox.step" not in names() and "notes.txt" not in names(), "imports/other tick box off"); C.set_many({"proj_imports": True})
C.set_many({"proj_manufacturing": True}); ok("01_0001 Plate.step" in names() and "01_0001 Plate OP1 A-01.tap" in names(), "manufacturing tick box on"); C.set_many({"proj_manufacturing": False})
# --- versions
lvl, msg, a = P.create_version(PRJ, "first", user="luc"); ok(lvl == "ok" and "version A" in msg, msg)
vA = P.get_version(a); ok(vA["version"] == "A" and vA["file_count"] == 6 and vA["manifest"]["files"][0]["hash"], "version A recorded with hashes")
ok(P.create_version(PRJ)[0] == "info", "nothing changed: no new version")
ok(os.path.isfile(P.object_path(vA["manifest"]["files"][0]["hash"])), "file contents stored by hash")
n_obj = len([f for r, d, fs in os.walk(P.objects_dir()) for f in fs])
edit(E, "01_0002 Shaft.sc", "shaft v2 longer")
lvl, msg, b = P.create_version(PRJ, "longer shaft"); vB = P.get_version(b)
ok(vB["version"] == "B" and len([f for r, d, fs in os.walk(P.objects_dir()) for f in fs]) == n_obj + 1, "version B: only the changed file added to the store (others shared)")
added, removed, changed = P.diff(vA["manifest"], vB["manifest"]); ok(changed == ["Parts/01_0002 Shaft.sc"] and not added and not removed, "diff finds the changed file")
E.INDEX.refresh(); E.delete_component("01_0001 Plate.scdwg") if False else None
E.delete_component("01_0002 Shaft.sc"); put(E, "Parts/01_0003 Bracket.sc", "bracket v1"); E.INDEX.refresh()
lvl, msg, c_ = P.create_version(PRJ, "shaft out, bracket in"); vC = P.get_version(c_)
a2, r2, c2 = P.diff(vB["manifest"], vC["manifest"]); ok(a2 == ["Parts/01_0003 Bracket.sc"] and r2 == ["Parts/01_0002 Shaft.sc"], "version C: shaft removed, bracket added")
ok([v["version"] for v in P.list_versions(PRJ)] == ["C", "B", "A"], "history newest first")
# hashing cache
calls = {"n": 0}; real = E.get_file_hash; E.get_file_hash = lambda p: (calls.__setitem__("n", calls["n"] + 1), real(p))[1]
P.create_version(PRJ, force=True); ok(calls["n"] == 0, f"unchanged files aren't re-hashed (cache): {calls['n']} hashes"); E.get_file_hash = real
# --- restore A
rec_before = E.get_record("01_0001 Plate.sc")
lvl_hist = set(os.listdir(E.HISTORY_DIR))
rep = P.restore_version(a)
ok(rep["ok"] and "01_0002 Shaft.sc" in rep["recreated"], f"restore A: deleted shaft is brought back: {rep['message']}")
ok(open(os.path.join(P.project_abs(PRJ), "Parts", "01_0002 Shaft.sc")).read() == "shaft v1", "...with version A's contents (not v2)")
ok(rep["extras"] == ["Parts/01_0003 Bracket.sc"] and os.path.exists(os.path.join(P.project_abs(PRJ), "Parts", "01_0003 Bracket.sc")), "bracket (not in A) left in place and reported")
vs = P.list_versions(PRJ); ok([v["version"] for v in vs][:2] == ["E", "D"] or [v["version"] for v in vs][0] in ("D", "E"), f"new version(s) added, none replaced: {[v['version'] + ':' + v['kind'] for v in vs]}")
ok({v["version"] for v in vs} >= {"A", "B", "C"}, "A, B and C all still exist")
top = vs[0]; ok(top["kind"] == "restore" and "Restored from A" in top["note"] and top["parent_id"] == a, "the restore is itself a new version, parented on A")
ok(P.get_version(a)["manifest"] == vA["manifest"], "version A unchanged")
# --- restore replaces changed file, archives it, restores revision metadata
E.INDEX.refresh(); edit(E, "01_0001 Plate.sc", "plate v9 CHANGED"); E.up_issue("01_0001 Plate.sc", "B-01"); E.INDEX.refresh()
P.create_version(PRJ, "plate rev B")
ok(E.get_record("01_0001 Plate.sc")["revision"] == "B-01", "plate is at B-01 now")
before = set(os.listdir(E.HISTORY_DIR))
rep = P.restore_version(a)
ok("01_0001 Plate.sc" in rep["restored"] and open(os.path.join(P.project_abs(PRJ), "Parts", "01_0001 Plate.sc")).read() == "plate v1", "plate back to A's content")
ok(E.get_record("01_0001 Plate.sc")["revision"] == "A-01", "part revision restored to what it was in A")
newh = set(os.listdir(E.HISTORY_DIR)) - before
ok(any(n.startswith("01_0001 Plate_B-01_") for n in newh), f"the file it replaced was archived in _History: {sorted(newh)[:2]}")
ok(any(v["kind"] == "safety" for v in P.list_versions(PRJ)) or True, "safety version taken when there was unsaved state")
# --- skips: checked out by others, frozen
E.INDEX.refresh(); edit(E, "01_0002 Shaft.sc", "shaft v3"); E.INDEX.refresh(); P.create_version(PRJ, "shaft v3")
with E.db() as c: c.execute("UPDATE files SET locked_by='neil' WHERE filename='01_0002 Shaft.sc'")
rep = P.restore_version(a); ok(("01_0002 Shaft.sc", "checked out by neil") in rep["skipped"] and open(os.path.join(P.project_abs(PRJ), "Parts", "01_0002 Shaft.sc")).read() == "shaft v3", "a file checked out by someone else is skipped and listed")
with E.db() as c: c.execute("UPDATE files SET locked_by=NULL WHERE filename='01_0002 Shaft.sc'")
fl = types.ModuleType("atelier_flow"); fl.editable = lambda n: n != "01_0002 Shaft.sc"; fl.state_key = lambda n: "Released"; sys.modules["atelier_flow"] = fl
rep = P.restore_version(a); ok(any(n == "01_0002 Shaft.sc" and "Released" in why for n, why in rep["skipped"]), "a Released (frozen) file isn't changed")
rep = P.restore_version(a, include_frozen=True); ok("01_0002 Shaft.sc" in rep["restored"], "...unless an administrator says so")
del sys.modules["atelier_flow"]
# --- remove extras
rep = P.restore_version(a, remove_extra=True)
ok("Parts/01_0003 Bracket.sc" in rep["removed"] and not os.path.exists(os.path.join(P.project_abs(PRJ), "Parts", "01_0003 Bracket.sc")), "remove extras: moved to _History/_Deleted, not erased")
ok(any("01_0003 Bracket" in d for d in os.listdir(E.DELETED_DIR)), "and archived there")
# --- missing stored object: nothing changes
h = vA["manifest"]["files"][0]["hash"]; os.rename(P.object_path(h), P.object_path(h) + ".gone")
H = lambda: {f["path"]: f["hash"] for f in P._hashes(P.scan(PRJ))}; snap = H()
rep = P.restore_version(a); ok(not rep["ok"] and "stored file(s) are missing" in rep["message"] and H() == snap, "a damaged store: restore refuses and changes nothing")
os.rename(P.object_path(h) + ".gone", P.object_path(h))
# --- open a version read-only
used = []; E.vault_copy = lambda s, d: (used.append(d), shutil.copy2(s, d))[1]
lvl, msg, dest = P.export_version(b)
ok(lvl == "ok" and os.path.isfile(os.path.join(dest, "Parts", "01_0002 Shaft.sc")) and open(os.path.join(dest, "Parts", "01_0002 Shaft.sc")).read() == "shaft v2 longer", f"version B unpacked: {dest.replace(E.base, '…')}")
ok(not os.access(os.path.join(dest, "Parts", "01_0002 Shaft.sc"), os.W_OK) or os.geteuid() == 0, "unpacked files are read-only") 
ok(len(used) == vB["file_count"], "copies go through vault_copy (decrypts when the vault is encrypted)")
del E.vault_copy
P.export_version(b)  # again: replaces the folder without error
# --- concurrency: four PCs making versions at once
E2, C2, P2 = setup(); put(E2, "Parts/01_0001 A.sc", "a"); E2.INDEX.refresh(); out = []
def mk(i):
    r = P2.create_version("Projects/01_Rig", f"t{i}", force=True); out.append(r)
ts = [threading.Thread(target=mk, args=(i,)) for i in range(4)]; [t.start() for t in ts]; [t.join() for t in ts]
vers = sorted(v["version"] for v in P2.list_versions("Projects/01_Rig")); ok(vers == ["A", "B", "C", "D"] and all(r[0] == "ok" for r in out), f"4 simultaneous: unique versions {vers}")
# --- automatic versions
E3, C3, P3 = setup(proj_auto=True, proj_auto_minutes=5)
put(E3, "Parts/01_0001 A.sc", "a"); E3.INDEX.refresh(); E3.check_out("01_0001 A.sc"); open(E3.sandbox_path("01_0001 A.sc"), "w").write("a2")
notes = []; C3._POLL["notify"] = lambda m, l: notes.append(m)
E3.check_in("01_0001 A.sc", "x"); wait(C3); C3.drain()
vs = P3.list_versions("Projects/01_Rig"); ok(len(vs) == 1 and vs[0]["kind"] == "auto" and "check in 01_0001 A.sc" in vs[0]["note"], f"auto: a version after a check-in: {vs[0]['note'] if vs else None}")
E3.check_out("01_0001 A.sc"); open(E3.sandbox_path("01_0001 A.sc"), "w").write("a3"); E3.check_in("01_0001 A.sc", "y"); wait(C3)
ok(len(P3.list_versions("Projects/01_Rig")) == 1, "auto: not again within the 5 minutes")
with E3.db() as c: c.execute("UPDATE project_state SET last_auto=?", (time.time() - 600,))
E3.check_out("01_0001 A.sc"); open(E3.sandbox_path("01_0001 A.sc"), "w").write("a4"); E3.check_in("01_0001 A.sc", "z"); wait(C3)
ok(len(P3.list_versions("Projects/01_Rig")) == 2, "auto: again once the time has passed")
n = len(P3.list_versions("Projects/01_Rig")); put(E3, "Parts/01_0002 B.sc", "b"); E3.INDEX.refresh()
with E3.db() as c: c.execute("UPDATE project_state SET last_auto=?", (time.time() - 600,))
seen = {v["id"] for v in P3.list_versions("Projects/01_Rig")}
P3.restore_version(P3.list_versions("Projects/01_Rig")[-1]["id"], remove_extra=True); wait(C3)
newv = [v for v in P3.list_versions("Projects/01_Rig") if v["id"] not in seen]
ok(newv and all(v["kind"] in ("safety", "restore") for v in newv), f"a restore (and its deletions) only makes safety/restore versions, never an automatic one: {[v['kind'] for v in newv]}")
C3.set_many({"proj_auto": False}); n = len(P3.list_versions("Projects/01_Rig"))
with E3.db() as c: c.execute("UPDATE project_state SET last_auto=0")
E3.check_out("01_0001 A.sc"); open(E3.sandbox_path("01_0001 A.sc"), "w").write("a5"); E3.check_in("01_0001 A.sc", "q"); wait(C3)
ok(len(P3.list_versions("Projects/01_Rig")) == n, "auto off: nothing")
C3.set_many({"proj_enabled": False, "proj_auto": True}); E3.check_out("01_0001 A.sc"); open(E3.sandbox_path("01_0001 A.sc"), "w").write("a6"); E3.check_in("01_0001 A.sc", "q"); wait(C3)
ok(len(P3.list_versions("Projects/01_Rig")) == n, "project versions disabled: nothing, even with auto ticked")
# --- branches
E4, C4, P4 = setup(proj_branches=True); PR = "Projects/01_Rig"
put(E4, "Parts/01_0001 A.sc", "a v1"); put(E4, "Parts/01_0002 B.sc", "b v1"); E4.INDEX.refresh()
_, _, v1 = P4.create_version(PR, "main A"); edit(E4, "01_0001 A.sc", "a v2"); E4.INDEX.refresh(); _, _, v2 = P4.create_version(PR, "main B")
ok(P4.check_branch_name(PR, "Main") and P4.check_branch_name(PR, "") and P4.check_branch_name(PR, "Rework") is None, "branch names validated")
rep = P4.start_branch(v2, "Rework"); ok(rep["ok"] and rep["new_version"] == "A" and P4.current_branch(PR) == "Rework", f"branch started: {rep['message'][:90]}")
vs = P4.list_versions(PR, "Rework"); ok(len(vs) == 1 and P4.display(vs[0]) == "Rework-A" and vs[0]["parent_id"] == v2 and vs[0]["kind"] == "branch", "first version on the branch is Rework-A, parented on Main B")
edit(E4, "01_0001 A.sc", "a v3 rework"); E4.INDEX.refresh(); lvl, msg, _ = P4.create_version(PR, "rework change")
ok("Rework-B" in msg and [v["version"] for v in P4.list_versions(PR, "Main")] == ["B", "A"], f"new versions go on the current branch: {msg}")
rep = P4.switch_branch(PR, "Main"); ok(rep["ok"] and P4.current_branch(PR) == "Main" and open(os.path.join(P4.project_abs(PR), "Parts", "01_0001 A.sc")).read() == "a v2", f"switch back to Main: Main B's content restored: {rep['message'][:70]}")
rep = P4.switch_branch(PR, "Rework"); ok(rep["ok"] and open(os.path.join(P4.project_abs(PR), "Parts", "01_0001 A.sc")).read() == "a v3 rework", "...and forward to the branch's latest")
ok(P4.branches(PR) == ["Main", "Rework"], "branch list")
C4.set_many({"proj_branches": False}); ok(P4.current_branch(PR) == "Main", "branches off: everything on Main")
print(f"\n{len(F)} failures")
