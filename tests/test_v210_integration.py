import sys, os, time, types, shutil, glob
import os as _os
HERE = _os.path.dirname(_os.path.abspath(__file__)); ROOT = _os.path.dirname(HERE)
sys.path[:0] = [HERE, ROOT]
F = []; ok = lambda c, m: print(("PASS " if c else "FAIL ") + m) or (c or F.append(m))
SRC = ROOT
import harness
E = harness.load_engine(src=SRC, with_panel=True)
import atelier_cam
atelier_cam.install(E)
import atelier_common as C, atelier_exports as X, atelier_projects as P, atelier_v210 as V, atelier_libshare as L
ok(getattr(E, "_v210_installed", False) and getattr(E, "_fix295_installed", False) and getattr(E, "_cam_installed", False), "the REAL 2.9.5 install chain (cam, fix295) plus 2.10.0 installs without errors")
ok(E.check_in.__name__ == "wrapper" and E.check_in.__closure__ is not None or E.check_in.__name__ in ("wrapper", "check_in_wrapper"), f"check_in wrapped ({E.check_in.__name__})")
ok({"_Snapshots", "_CAM"} <= set(E.SKIP_DIRS), "_Snapshots (like _CAM) is kept out of the parts browser")
ok(".step" in E.DERIVED_EXTS, "STEP travels with the part")
f295 = sys.modules["atelier_fix295"]
ok(f295.rebuild_lists(None) is None and f295.build_nav(None) is None, "2.9.5's folder browser is switched off")
log = open(os.path.join(os.environ["LOCALAPPDATA"], "Atelier PDM", "atelier_error.log")).read() if os.path.exists(os.path.join(os.environ["LOCALAPPDATA"], "Atelier PDM", "atelier_error.log")) else ""
ok(log == "", f"nothing written to atelier_error.log during install: {log[:200]!r}")
# --- real AtelierApp.update_identity + our menu entries
class Menu:
    def __init__(s): s.items = []
    def delete(s, *a): s.items = []
    def add_command(s, label="", command=None, state="normal"): s.items.append(label)
    def add_separator(s): s.items.append("-")
class Perm:
    def __getattr__(s, n): return lambda *a, **k: None
app = object.__new__(E.AtelierApp); app.account_mb = Perm(); app.root = Perm(); app.account_menu = Menu(); app.settings = {}
app.update_identity(); labs = app.account_menu.items
ok("⚙  Administration…" in labs and "⚙  Automation & projects…" in labs, f"account menu: {[l for l in labs if l != '-']}")
ok("🗂  Project versions…" not in labs and "📚  Shared libraries…" not in labs, "optional entries hidden while those features are off")
C.set_many({"proj_enabled": True, "lib_share": True}); app.update_identity()
ok("🗂  Project versions…" in app.account_menu.items and "📚  Shared libraries…" in app.account_menu.items, "…and shown when switched on")
# --- panel: stand-in with the real panel's widget structure
class Wd:
    def __init__(s, name, master=None, **k): s.name, s.master, s.k, s.calls, s.binds = name, master, k, [], {}
    def pack_forget(s): s.calls.append("pack_forget")
    def pack(s, **k): s.calls.append(("pack", k))
    def pack_configure(s, **k): s.calls.append(("pack_configure", k))
    def bind(s, ev, fn, add=None): s.binds[ev] = fn
    def configure(s, **k): s.k.update(k)
    def winfo_manager(s): return "pack"
tk_mod = sys.modules["tkinter"].ttk
made = []
class Frame(Wd):
    def __init__(s, master=None, **k): super().__init__("frame", master, **k); made.append(s)
class Button(Wd):
    def __init__(s, master=None, **k): super().__init__("button", master, **k); made.append(s)
class Label(Wd):
    def __init__(s, master=None, **k): super().__init__("label", master, **k); made.append(s)
tk_mod.Frame, tk_mod.Button, tk_mod.Label = Frame, Button, Label
body = Wd("body"); br = Wd("browser card", body); tabs = Wd("tabs", br); card = Wd("design card", body); canvas = Wd("canvas", card)
said = []; started = []
panel = types.SimpleNamespace(S=lambda n: n, tabs=tabs, canvas=canvas, say=lambda m, l="info": said.append((l, m)), open_full_app=lambda: started.append(1),
                              rail_btns={"search": Wd("rail search")}, RAIL_BUTTONS=[("search", "⌕", "Search"), ("pin", "P", "Pin")],
                              _rail_click=lambda k, fn: fn(), __dict__={})
class PanelObj(types.SimpleNamespace):
    pass
panel = PanelObj(S=lambda n: n, tabs=tabs, canvas=canvas, say=lambda m, l="info": said.append((l, m)), open_full_app=lambda: started.append(1),
                 rail_btns={"search": Wd("rail search")}, RAIL_BUTTONS=[("search", "⌕", "Search"), ("pin", "P", "Pin")], _rail_click=lambda k, fn: fn())
ok(V.customise_panel(panel) is True and "pack_forget" in br.calls, "panel: the vault browser is hidden")
btn = panel._v210_btn; ok(btn.k["text"] == "▣  Open Atelier PDM" and btn.k["style"] == "Accent.TButton", "…and replaced by an 'Open Atelier PDM' button")
ok(("pack_configure", {"fill": "both", "expand": True}) in card.calls and ("pack_configure", {"fill": "both", "expand": True}) in canvas.calls, "the 3D preview takes the freed space")
ok(V.customise_panel(panel) is False, "second call does nothing")
ok(panel.RAIL_BUTTONS[0][2] == "Open Atelier PDM", "the tucked-away strip's search icon is relabelled")
panel.rail_btns["search"].binds["<Button-1>"](None); ok(said and (started or "front" in said[-1][1] or "already open" in said[-1][1]), f"…and opens the main window: {said[-1]}")
# --- open_main in each situation
V.find_main_window = lambda: 777; V.focus_main_window = lambda: True
said.clear(); started.clear(); ok(V.open_main(panel) == "focused" and not started and said[-1][1] == "Atelier PDM is in front.", "already open: brought to the front, no second copy")
V.focus_main_window = lambda: False; V.main_running = lambda: True
ok(V.open_main(panel) == "running" and not started and "already open" in said[-1][1], "open but its window can't be found (e.g. still starting): no second copy, no 'Already running' error box")
V.main_running = lambda: False
ok(V.open_main(panel) == "started" and started == [1], "not running: started (the launcher's own relaunch in the installed program)")
panel.open_full_app = lambda: (_ for _ in ()).throw(OSError("nope"))
ok(V.open_main(panel) == "error" and said[-1][0] == "error", "a launch failure is reported, not raised")
os.remove(os.path.join(os.environ["LOCALAPPDATA"], "Atelier PDM", "atelier_error.log"))     # that failure was deliberate
# the real main_running: our own port
import socket
s = socket.socket(); s.bind(("127.0.0.1", E.SINGLE_INSTANCE_PORT)); 
del V.__dict__["main_running"]; import atelier_v210 as Vreal; main_running = Vreal.__dict__.get("main_running")
s.close()
# --- help
H = types.ModuleType("atelier_help_text"); H.VERSION = "2.9.5"
H.CHAPTERS = [("Introduction", []), ("Companion panels", [("b", "**Vault browser** that works like File Explorer: one folder at a time"), ("b", "other")]), ("Where things are kept", [])]; H.TIPS = [("Check Out", "x")]
sys.modules["atelier_help_text"] = H; V.patch_help(); V.patch_help()
ok([c[0] for c in H.CHAPTERS] == ["Introduction", "Companion panels", "Automation, projects and sharing", "Where things are kept"], "Help: new chapter before 'Where things are kept', once")
ok(H.CHAPTERS[1][1][0][1].startswith("An **Open Atelier PDM** button") and H.VERSION == "2.10.0" and H.TIPS[0][0] == "Open Atelier PDM", "Help: panel text updated, tips added")
kinds = {"h", "p", "b", "n", "note", "warn", "t"}; ch = V.CHAPTER[1]
ok(all(k in kinds for k, v in ch) and all(v.count("**") % 2 == 0 and v.count("`") % 2 == 0 for k, v in ch if k != "t") and all(len(r) == len(ch[[k for k, _ in ch].index("t")][1][0]) for k, v in ch if k == "t" for r in v), "Help chapter markup is well-formed")
# --- the whole thing together on the real engine
E.create_project("Rig")
STEP = "ISO-10303-21;\nDATA;\nENDSEC;\nEND-ISO-10303-21;\n"
E.can_convert = lambda f, k: f.lower().endswith(".sc")
def conv(src, out):
    open(out, "w").write(STEP + "x" if out.endswith(".step") else "solid\nendsolid\n"); return True, "ok"
E.cad_convert = conv
C.set_many({"proj_enabled": True, "proj_auto": True, "proj_auto_minutes": 5})
d = os.path.join(E.VAULT_DIR, "Projects", "01_Rig", "Parts"); os.makedirs(d, exist_ok=True); open(os.path.join(d, "01_0001 A.sc"), "w").write("a1"); E.INDEX.refresh()
E.check_out("01_0001 A.sc"); open(E.sandbox_path("01_0001 A.sc"), "w").write("a2")
t0 = time.perf_counter(); res = E.check_in("01_0001 A.sc", "go"); dt = time.perf_counter() - t0
ok(res[0] == "ok" and "STEP is being created" in res[1] and dt < 1.5, f"check-in with everything installed: {res[1]} ({dt * 1000:.0f} ms)")
for _ in range(100):
    if not C.busy(): break
    time.sleep(0.05)
ok(os.path.isfile(os.path.join(d, "01_0001 A.step")) and len(P.list_versions("Projects/01_Rig")) == 1, "STEP created AND an automatic project version recorded from the same check-in")
vs = P.list_versions("Projects/01_Rig")[0]; names_in = [f["name"] for f in P.get_version(vs["id"])["manifest"]["files"]]
ok("01_0001 A.sc" in names_in and "01_0001 A.step" not in names_in, "…the version holds the part, not its generated STEP (manufacturing files off)")
ok(P.objects_dir() and not any("_Snapshots" in k for k in E.INDEX.files), "snapshot storage isn't indexed as vault files")
log = os.path.join(os.environ["LOCALAPPDATA"], "Atelier PDM", "atelier_error.log"); ok(not os.path.exists(log), f"still no errors logged: {open(log).read()[:300] if os.path.exists(log) else ''}")
print(f"\n{len(F)} failures")
