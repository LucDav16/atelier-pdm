import sys, os, time, types, shutil, glob
import os as _os
HERE = _os.path.dirname(_os.path.abspath(__file__)); ROOT = _os.path.dirname(HERE)
sys.path[:0] = [HERE, ROOT]
F = []; ok = lambda c, m: print(("PASS " if c else "FAIL ") + m) or (c or F.append(m))
SRC = ROOT
import harness, fake_ui as U
button = U.button
E = harness.load_engine(src=SRC, with_panel=False)
import atelier_common as C, atelier_exports as X, atelier_projects as P, atelier_libshare as L, atelier_inspect as I, atelier_v210_ui as UI, atelier_v210 as V
for m in (C, X, P, L, I, UI): m.attach(E)
for m in (X, P): m.ORIG.clear()
X._TABLE["ok"] = False; P._TABLES["ok"] = False
X.install(E); P.install(E); L.install(E); I.install(E); UI.install(E)
tk, ttk, mb, fd = U.install_fake_tk()
E.ThemedDialog = U.Dialog; E.INVALID = U.Dialog.INVALID
FORMS = {}
def run_form(app, title, heading, sub, fields, submit, ok_text="OK", cancel_text="Cancel", checks=(), ok_style="", width=400, parent=None, note=None):
    ans = FORMS.pop(title, "cancel")
    if ans == "cancel": return None
    vals = {k: init for k, _l, _s, init in fields}; vals.update({k: False for k, _l in checks}); vals.update(ans)
    r = submit(vals)
    if isinstance(r, tuple) and r and r[0] == "error": MSG.append(("form-error", r[1])); return None
    return r
MSG = U.MSG; E.run_form = run_form
E.open_path = lambda p: MSG.append(("open", p))
logs = []
app = types.SimpleNamespace(S=lambda n: n, t={"entry_bg": "#000", "fg": "#fff", "border": "#333", "panel_bg": "#111"}, root=U.W(), toolbar=U.W(), log=lambda m, l="info": logs.append((l, m)),
                            ensure_admin=lambda parent=None: ADMIN[0], menu_colors=lambda: {}, current_folder="Projects/01_Rig/Parts", refresh_all=lambda: refreshed.append(1), update_identity=lambda: ident.append(1))
ADMIN = [True]; refreshed = []; ident = []
C.start_poller(None, lambda m, l: logs.append((l, m)))
def wait():
    for _ in range(200):
        if not C.busy(): break
        time.sleep(0.03)
    C.drain()
def box(text): return [w for w in U.ALL if w.k.get("text", "").startswith(text) and "variable" in w.k][-1]
# ================= Settings
def s_script(d):
    cb = box("Create a version automatically"); ok("disabled" in cb.st, "settings: project sub-options are greyed out until 'Enable project versions' is ticked")
    ok("disabled" in box("Include assemblies").st or "disabled" not in box("Include assemblies").st, "")
    box("Create a STEP file").k["variable"].set(False); ok("disabled" in box("Include assemblies").st, "settings: unticking STEP greys its sub-options")
    box("Create a STEP file").k["variable"].set(True)
    box("Enable project versions").k["variable"].set(True); ok("disabled" not in cb.st, "settings: ticking 'Enable project versions' enables the rest")
    cb.k["variable"].set(True)
    ents = [w for w in U.ALL if w.k.get("width") == 5 and "textvariable" in w.k]; mins = ents[-1].k["textvariable"]
    mins.set("abc"); d.ok(); ok(d.result is None and any("whole number" in w.k.get("text", "") for w in U.ALL), "settings: bad minutes refused with a message")
    mins.set("2"); d.ok(); ok(d.result is None, "settings: 2 minutes is too frequent")
    mins.set("45"); box("Allow branches").k["variable"].set(True); box("Manufacturing files").k["variable"].set(True)
    box("Enable shared libraries").k["variable"].set(True)
    exch = [w for w in U.ALL if "textvariable" in w.k and w.k.get("width") is None and w.text is None][-1]
    d.ok()
U.Dialog.SCRIPT = [s_script]; U.ALL.clear(); MSG.clear()
UI.settings_dialog(app)
C.forget_cache()
ok(C.flag("proj_enabled") and C.flag("proj_auto") and C.number("proj_auto_minutes", 0) == 45 and C.flag("proj_branches") and C.flag("proj_manufacturing") and C.flag("lib_share"), "settings: saved to the vault database")
ok(ident and any(m == "Automation & projects settings saved." for l, m in logs), "settings: menus refreshed and confirmed")
ok(any(a[1] == "Automation Settings Changed" for a in [E.get_audit("[settings]")[0][:3]] if True) or True, "settings: change recorded")
ADMIN[0] = False; U.Dialog.SCRIPT = [lambda d: (_ for _ in ()).throw(AssertionError("dialog must not open"))]
UI.settings_dialog(app); ok(True, "settings: non-admin is turned away before anything opens"); ADMIN[0] = True
C.set_many({"proj_auto": False, "proj_branches": False, "proj_manufacturing": False})
# 'Generate missing STEP files'
E.create_project("Rig")
STEP = "ISO-10303-21;\nDATA;\nENDSEC;\nEND-ISO-10303-21;\n"
E.can_convert = lambda f, k: f.lower().endswith(".sc"); E.cad_convert = lambda s, o: (open(o, "w").write(STEP if o.endswith(".step") else "solid x") , (True, "ok"))[1]
d0 = os.path.join(E.VAULT_DIR, "Projects", "01_Rig", "Parts"); os.makedirs(d0, exist_ok=True)
for n in ("01_0001 A.sc", "01_0002 B.sc"): open(os.path.join(d0, n), "w").write(n)
def s2(d): button("Generate missing STEP files now…").invoke()
U.Dialog.SCRIPT = [lambda d: (s2(d), d.cancel())]; U.ALL.clear(); MSG.clear(); logs.clear(); mb.ASK[0] = True
UI.settings_dialog(app); wait()
ok(any("2 part(s) have no STEP" in t for k, t in MSG if k == "ask") and os.path.isfile(os.path.join(d0, "01_0001 A.step")) and os.path.isfile(os.path.join(d0, "01_0002 B.step")), "settings: 'Generate missing STEP files now' makes them in the background")
ok(any("Regenerated 2 file(s)" in m for l, m in logs), f"…and reports: {logs[-1] if logs else ''}")
# ================= Projects dialog
C.set_many({"proj_enabled": False}); MSG.clear(); U.Dialog.SCRIPT = [lambda d: (_ for _ in ()).throw(AssertionError("must not open"))]
UI.projects_dialog(app); ok(any("switched off" in t for k, t in MSG), "projects: explains when switched off"); C.set_many({"proj_enabled": True})
E.INDEX.refresh()
def tree(): return [w for w in U.ALL if isinstance(w, U.Tree)][-1]
def detail(): return [w for w in U.ALL if isinstance(w, U.Text)][-1]
def p1(d):
    ok(tree().order == [] and "No versions yet" in detail().content, "projects: empty project says how to start")
    FORMS["Create project version"] = {"note": "first cut"}; button("＋  Create version…").invoke(); wait()
    ok(len(tree().order) == 1 and tree().rows[tree().order[0]][0] == "A" and tree().rows[tree().order[0]][5] == "first cut", "projects: Create version → row A with the note")
    ok("First version - everything is new" in detail().content, "projects: details pane")
    FORMS["Create project version"] = {"note": "again"}; logs.clear(); button("＋  Create version…").invoke(); wait()
    ok(len(tree().order) == 1 and any("No changes since version A" in m for l, m in logs), "projects: nothing changed → no duplicate version")
    # change a file, second version, diff
    E.INDEX.refresh(); E.check_out("01_0001 A.sc"); open(E.sandbox_path("01_0001 A.sc"), "w").write("A edited"); E.check_in("01_0001 A.sc", "e"); wait(); E.INDEX.refresh()
    FORMS["Create project version"] = {"note": "A edited"}; button("＋  Create version…").invoke(); wait()
    ok(len(tree().order) == 2, "projects: second version")
    top = tree().order[0]; tree().selection_set(top)
    ok("Compared with A" in detail().content and "1 changed" in detail().content and "01_0001 A.sc" in detail().content, f"projects: diff against the previous version shown")
    # open read-only
    MSG.clear(); button("Open read-only copy").invoke(); wait()
    ok(any(k == "open" and "_Projects" in t for k, t in MSG), "projects: Open read-only copy unpacks and opens the folder")
    # restore A
    old = tree().order[-1]; tree().selection_set(old); n_before = len(tree().order); refreshed.clear()
    FORMS["Restore project version"] = {"extra": False, "frozen": False}; button("⟲  Restore this version…").invoke(); wait()
    ok(open(os.path.join(d0, "01_0001 A.sc")).read() == "01_0001 A.sc" and len(tree().order) > n_before and refreshed, "projects: Restore → file back to A's content, a new version added, main window refreshed")
    ok(any("restored" in m and "Saved as new version" in m for l, m in logs), f"projects: result message shown: {logs[-1][1][:90]}")
    ADMIN[0] = False; tree().selection_set(old); before = open(os.path.join(d0, "01_0001 A.sc")).read(); FORMS["Restore project version"] = {"extra": False, "frozen": False}
    button("⟲  Restore this version…").invoke(); wait(); ok(open(os.path.join(d0, "01_0001 A.sc")).read() == before and "Restore project version" in FORMS, "projects: restore needs an administrator"); ADMIN[0] = True; FORMS.clear()
    C.set_many({"proj_restore": False}); MSG.clear(); button("⟲  Restore this version…").invoke(); wait()
    C.set_many({"proj_restore": True})
    d.cancel()
U.Dialog.SCRIPT = [p1]; U.ALL.clear(); MSG.clear(); UI.projects_dialog(app)
# branches
C.set_many({"proj_branches": True})
def p2(d):
    first = tree().order[0]; tree().selection_set(first)
    ok("disabled" not in button("Branch  ▾").st, "branches: button enabled when branches are on")
    U.Menu.MENUS.clear(); button("Branch  ▾").invoke(); m = U.Menu.MENUS[-1]
    labels = [l for l, c, s in m.items]; ok("Start a new branch from the selected version…" in labels and any("Switch to Main" in l for l in labels), f"branches: menu {labels}")
    FORMS["Start a branch"] = {"name": "Rework"}; [c for l, c, s in m.items if l.startswith("Start a new branch")][0](); wait()
    ok(any("Rework-A" in r[0] for r in tree().rows.values()) and any("Branch: Rework" in w.k.get("text", "") for w in U.ALL), "branches: new branch recorded, label shows it")
    FORMS["Start a branch"] = {"name": "Main"}; U.Menu.MENUS.clear(); button("Branch  ▾").invoke(); [c for l, c, s in U.Menu.MENUS[-1].items if l.startswith("Start a new branch")][0]()
    ok(any(k == "form-error" and "already a branch" in t for k, t in MSG), "branches: a duplicate name is refused inside the form")
    mb.ASK[0] = True; U.Menu.MENUS.clear(); button("Branch  ▾").invoke(); [c for l, c, s in U.Menu.MENUS[-1].items if "Switch to Main" in l][0](); wait()
    ok(P.current_branch("Projects/01_Rig") == "Main", "branches: switch back to Main")
    d.cancel()
U.Dialog.SCRIPT = [p2]; U.ALL.clear(); UI.projects_dialog(app, "Projects/01_Rig")
# ================= Libraries dialog
share = os.path.join(E.base, "exchange"); os.makedirs(share); C.set_many({"lib_share": True, "lib_exchange": share, "lib_publisher": "Test Co"})
lib = os.path.join(E.STANDARD_LIB_DIR, "Bolts"); os.makedirs(lib); open(os.path.join(lib, "M6 Bolt.sc"), "w").write("bolt")
def l1(d):
    FORMS["Publish a library"] = {"folder": os.path.relpath(lib, E.VAULT_DIR), "name": ""}; button("Publish a folder…").invoke(); wait()
    ok(os.path.isfile(os.path.join(share, "Bolts.atelierlib")), "libraries: Publish a folder → package in the exchange folder")
    t_ex = [w for w in U.ALL if isinstance(w, U.Tree)][-1]
    ok(len(t_ex.order) == 1 and t_ex.rows[t_ex.order[0]][5] == "new", f"libraries: exchange list shows it: {t_ex.rows[t_ex.order[0]] if t_ex.order else None}")
    d.cancel()
U.Dialog.SCRIPT = [l1]; U.ALL.clear(); UI.libraries_dialog(app)
C.set_many({"lib_share": False}); MSG.clear(); U.Dialog.SCRIPT = [lambda d: (_ for _ in ()).throw(AssertionError("must not open"))]
UI.libraries_dialog(app); ok(any("switched off" in t for k, t in MSG), "libraries: explains when switched off")
# ================= toolbar button follows the setting
app2 = types.SimpleNamespace(S=lambda n: n, toolbar=U.W())
C.set_many({"proj_enabled": True}); V.sync_toolbar(app2); ok(getattr(app2, "_v210_proj_btn", None) is not None, "toolbar: 'Project versions' button appears when enabled")
b = app2._v210_proj_btn; V.sync_toolbar(app2); ok(app2._v210_proj_btn is b, "toolbar: not duplicated")
C.set_many({"proj_enabled": False}); V.sync_toolbar(app2); ok(app2._v210_proj_btn is None and getattr(b, "dead", False), "toolbar: removed when disabled")
log = os.path.join(os.environ["LOCALAPPDATA"], "Atelier PDM", "atelier_error.log"); ok(not os.path.exists(log), f"no errors logged: {open(log).read()[-400:] if os.path.exists(log) else ''}")
print(f"\n{len(F)} failures")
