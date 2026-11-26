"""
Atelier PDM 2.10.0 (atelier_v210.py)
====================================

Loads the 2.10.0 features and wires them into the running program. Installed last by atelier_cam.install().

1. The companion panel (SolidCraft and PhysCAD share it) loses its vault browser - there isn't room for one beside
   a CAD window - and gets an "Open Atelier PDM" button instead. The button brings the main window to the front if
   it is already running, or starts it. The freed space goes to the 3D preview.
2. Automatic STEP / STL for parts on check-in               (atelier_exports.py)
3. Optional project versions, restore and branches          (atelier_projects.py)
4. Optional shared component libraries                      (atelier_libshare.py)
5. Assembly structure inspector (read-only)                 (atelier_inspect.py)
6. Windows: account menu > Automation & projects..., Project versions..., Shared libraries...   (atelier_v210_ui.py)

Everything optional is OFF by default and every part of it can be switched off again; a vault that never uses the
new tick boxes behaves as 2.9.5 did, except that parts now also get a STEP file next to them when checked in.
"""
import os
import socket
import sys

import atelier_common as C

try:
    import atelier_exports as _exports
except ImportError:                                             # pragma: no cover
    _exports = None
try:
    import atelier_projects as _projects
except ImportError:                                             # pragma: no cover
    _projects = None
try:
    import atelier_libshare as _libshare
except ImportError:                                             # pragma: no cover
    _libshare = None
try:
    import atelier_inspect as _inspect
except ImportError:                                             # pragma: no cover
    _inspect = None
try:
    import atelier_v210_ui as _ui
except ImportError:                                             # pragma: no cover
    _ui = None

VERSION = C.VERSION
E = None
ORIG = {}
MAIN_PORT = 64738                       # the main program's single-instance port (atelier_pdm.SINGLE_INSTANCE_PORT)


# =============================================================================
# 1. The companion panel
# =============================================================================
def find_main_window():
    """Window handle of the main Atelier window ('Atelier PDM  ·  <user>'), or 0."""
    if sys.platform != "win32":
        return 0
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        prefix = f"{getattr(E, 'APP_NAME', 'Atelier PDM')}  ·  "
        found = []
        proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def cb(hwnd, _lp):
            n = user32.GetWindowTextLengthW(hwnd)
            if n and (user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd)):
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                if buf.value.startswith(prefix):
                    found.append(hwnd)
                    return False
            return True
        user32.EnumWindows(proc(cb), 0)
        return found[0] if found else 0
    except Exception:                                           # noqa: BLE001
        return 0


def focus_main_window():
    h = find_main_window()
    if not h:
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32
        if user32.IsIconic(h):
            user32.ShowWindow(h, 9)                              # SW_RESTORE
        user32.BringWindowToTop(h)
        user32.SetForegroundWindow(h)
        return True
    except Exception:                                           # noqa: BLE001
        return False


def main_running():
    """True if the main program is already running on this PC (it holds its single-instance port)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", getattr(E, "SINGLE_INSTANCE_PORT", MAIN_PORT)))
        return False
    except OSError:
        return True
    finally:
        s.close()


def open_main(panel):
    """The panel's 'Open Atelier PDM' button."""
    try:
        if focus_main_window():
            panel.say("Atelier PDM is in front.", "ok")
            return "focused"
        if main_running():
            panel.say("Atelier PDM is already open (or still starting) - look for it on the taskbar.", "info")
            return "running"
        panel.open_full_app()
        panel.say("Opening Atelier PDM…", "ok")
        return "started"
    except Exception as e:                                      # noqa: BLE001
        C.log_error("open main window")
        panel.say(f"Couldn't open Atelier PDM: {e}", "error")
        return "error"


def _tip(widget, text):
    tip = getattr(sys.modules.get("atelier_ux"), "attach_tip", None)
    if tip:
        try:
            tip(widget, text)
        except Exception:                                       # noqa: BLE001
            pass


def customise_panel(p):
    """Replaces the vault browser with the Open button. Safe to call twice; on any problem the panel is left as it was."""
    if p.__dict__.get("_v210_ui"):
        return False
    from tkinter import ttk
    tabs = getattr(p, "tabs", None)
    if tabs is None:
        return False
    S = p.S
    br = tabs.master                                            # the card holding the search box and the tabs
    body = br.master
    box = ttk.Frame(body, style="Card.TFrame", padding=S(8))
    btn = ttk.Button(box, text="▣  Open Atelier PDM", style="Accent.TButton", command=lambda: open_main(p))
    btn.pack(fill="x", ipady=S(3))
    hint = ttk.Label(box, text="Browse the vault, projects and settings in the main window.",
                     style="CardMuted.TLabel", justify="left")
    hint.pack(anchor="w", pady=(S(6), 0))
    box.bind("<Configure>", lambda e: hint.configure(wraplength=max(100, e.width - S(28))))
    _tip(btn, "Open the main Atelier PDM window - to browse the vault, projects and settings")
    p._v210_ui = True
    p._v210_btn = btn
    br.pack_forget()
    box.pack(side="top", fill="x", pady=(S(8), 0))
    try:                                                        # the tucked-away strip's search icon now opens the main window
        b = p.rail_btns.get("search")
        if b is not None:
            b.bind("<Button-1>", lambda e: p._rail_click("search", lambda: open_main(p)))
        p.RAIL_BUTTONS = [(k, t, "Open Atelier PDM" if k == "search" else tip) for k, t, tip in p.RAIL_BUTTONS]
    except Exception:                                           # noqa: BLE001
        C.log_error("panel rail")
    try:                                                        # the 3D preview takes the space the browser had
        card = p.canvas.master
        card.pack_configure(fill="both", expand=True)
        p.canvas.pack_configure(fill="both", expand=True)
    except Exception:                                           # noqa: BLE001
        C.log_error("panel preview size")
    return True


def neutralise_fix295():
    """2.9.5 built a folder-by-folder vault browser into the panel; it isn't needed now."""
    f = sys.modules.get("atelier_fix295")
    if f is None:
        return
    f.build_nav = lambda self: None
    f.fill_vault = lambda self: None
    f.update_nav = lambda self: None
    f.rebuild_lists = lambda self, *a, **k: None


def _no_lists(self, *a, **k):
    return None


def hook_mainloop():
    import tkinter as tk
    if getattr(tk.Misc.mainloop, "_v210", False):
        return
    orig = tk.Misc.mainloop

    def mainloop(self, n=0):
        pm = sys.modules.get("atelier_panel")
        if pm is not None and hasattr(pm, "Panel"):
            try:
                import gc
                for obj in gc.get_objects():
                    if isinstance(obj, pm.Panel) and getattr(obj, "root", None) is not None:
                        customise_panel(obj)
                        C.start_poller(obj.root, obj.say)
                        # run after the other panel patches (2.9.x) have been applied, whatever their order
                        obj.root.after(50, lambda: setattr(pm.Panel, "rebuild_lists", _no_lists))
            except Exception:                                   # noqa: BLE001
                C.log_error("2.10.0 panel")
        return orig(self, n)
    mainloop._v210 = True
    tk.Misc.mainloop = mainloop


# =============================================================================
# 2. The main window: toolbar button, menus, right-click items
# =============================================================================
def sync_toolbar(app):
    """Shows the Project versions toolbar button only while project versions are switched on."""
    from tkinter import ttk
    on = bool(_projects and _projects.enabled())
    btn = getattr(app, "_v210_proj_btn", None)
    if on and btn is None:
        btn = ttk.Button(app.toolbar, text="🗂  Project versions", style="Tool.TButton",
                         command=lambda: _ui.projects_dialog(app))
        btn.pack(side="right", padx=(0, app.S(4)))
        app._v210_proj_btn = btn
        _tip(btn, "History of a whole project folder")
    elif not on and btn is not None:
        try:
            btn.destroy()
        except Exception:                                       # noqa: BLE001
            pass
        app._v210_proj_btn = None


def hook_app():
    cls = getattr(E, "AtelierApp", None)
    if cls is None or getattr(cls, "_v210", False) or _ui is None:
        return
    cls._v210 = True
    o_build = getattr(cls, "build_ui", None)
    if o_build:
        def build_ui(self, *a, **k):
            res = o_build(self, *a, **k)
            try:
                C.start_poller(self.root, lambda m, l: self.log(m, l))
                sync_toolbar(self)
            except Exception:                                   # noqa: BLE001
                C.log_error("2.10.0 main window")
            return res
        cls.build_ui = build_ui
    o_ident = getattr(cls, "update_identity", None)
    if o_ident:
        def update_identity(self, *a, **k):
            res = o_ident(self, *a, **k)
            try:
                m = self.account_menu
                m.add_separator()
                m.add_command(label="⚙  Automation & projects…", command=lambda: _ui.settings_dialog(self))
                if _projects and _projects.enabled():
                    m.add_command(label="🗂  Project versions…", command=lambda: _ui.projects_dialog(self))
                if _libshare and _libshare.enabled():
                    m.add_command(label="📚  Shared libraries…", command=lambda: _ui.libraries_dialog(self))
            except Exception:                                   # noqa: BLE001
                C.log_error("2.10.0 menu")
            return res
        cls.update_identity = update_identity


def regenerate_one(app, name):
    if not _exports:
        return
    C.run_bg(_exports.regenerate_job, [name], True, True, name=f"STEP/STL for {name}")
    try:
        app.log(f"Regenerating STEP and STL for '{name}' in the background…")
    except Exception:                                           # noqa: BLE001
        pass


def inspect_one(app, name):
    if not _inspect:
        return
    lvl, msg, path = _inspect.inspect_vault_file(name)
    try:
        app.log(msg, lvl)
    except Exception:                                           # noqa: BLE001
        pass
    if path:
        try:
            E.open_path(path)
        except OSError:
            pass


def hook_menu_items():
    """Adds to the file right-click menu (atelier_pro provides the hook; without it these stay in the dialogs)."""
    pro = sys.modules.get("atelier_pro")
    if pro is None or not hasattr(pro, "extra_menu_items") or ORIG.get("extra") or _ui is None:
        return
    ORIG["extra"] = pro.extra_menu_items

    def extra_menu_items(app, f):
        items = list(ORIG["extra"](app, f))
        add = []
        try:
            info = E.INDEX.files.get(f) if f else None
            if info and info.ext in E.CAD_MODEL_EXTS:
                add.append(("🔄  Regenerate STEP / STL", lambda: regenerate_one(app, f), not info.is_library))
                add.append(("🔍  Inspect structure…", lambda: inspect_one(app, f), True))
            if info and _projects and _projects.enabled():
                proj = _projects.project_of_folder(info.folder)
                if proj:
                    add.append(("🗂  Project versions…", lambda: _ui.projects_dialog(app, proj), True))
        except Exception:                                       # noqa: BLE001
            C.log_error("2.10.0 right-click items")
        return items + ([None] + add if add else [])
    pro.extra_menu_items = extra_menu_items


# =============================================================================
# 3. Help
# =============================================================================
CHAPTER = ("Automation, projects and sharing", [
    ("note", "Everything here is switched on or off by an administrator in account menu › **Automation & projects…**. "
             "Only the automatic STEP / STL for parts is on by default."),
    ("h", "STEP and STL files with each part"),
    ("p", "When a **part** is checked in, Atelier also keeps `<part>.step` (and the `<part>.stl` it already made for the "
          "preview) next to it in the vault. SolidCraft and FreeCAD files are converted in the background, so check-in "
          "isn't held up; if the conversion fails the check-in still succeeds and you get a warning."),
    ("b", "**Parts only** by default; tick *Include assemblies* to include them. A file counts as an assembly if its "
          "number is an assembly number, or it refers to other CAD files."),
    ("b", "**Only regenerated when the geometry changes**, and the previous STEP is kept in the history."),
    ("b", "**PhysCAD** can't be driven from outside: export a STEP with the same name into your working folder before "
          "checking in, and it is saved with the part."),
    ("b", "Right-click a part › **Regenerate STEP / STL** to redo them by hand; *Generate missing STEP files now…* in the "
          "settings does it for every part that has none. **Export STEP & PDF** still makes the supplier copies in "
          "Manufacturing_Output."),
    ("h", "Project versions (optional)"),
    ("p", "A history for a whole project folder, above the usual part and drawing revisions. Open it from the toolbar "
          "(**🗂 Project versions**), the account menu, or by right-clicking a file in the project."),
    ("t", [["Action", "What it does"],
           ["Create version…", "Saves the project as it is checked in now: which files, their contents and part revisions. Version A, B, C…"],
           ["Open read-only copy", "Unpacks that version into your working folder (`_Projects`) to look at. Nothing changes in the vault."],
           ["Restore this version…", "Administrators. Makes an earlier version the latest. A safety version of today's state is saved first, every file it replaces is archived in `_History`, files checked out by someone or frozen by the release workflow are skipped, and the result is saved as a **new** version - so versions A, B and C all remain."],
           ["Branch ▾", "Experimental. Start an alternative line of development from a version, or switch between branches. There is no merging."]]),
    ("b", "What a version contains is chosen in the settings: part and assembly files always; drawings, imported and other "
          "files, and manufacturing files (STEP / STL / PDF, NC programs, CAM setups) by tick box."),
    ("b", "**Part and drawing revisions stay independent**: making or restoring a project version doesn't change any "
          "part revision, and you can revise a drawing without touching its part."),
    ("b", "Versions can also be made **automatically** after check-ins, at most once every N minutes per project."),
    ("b", "Files are stored once by content in `_Snapshots`, so an unchanged file costs no extra space. Vault encryption "
          "covers them too."),
    ("h", "Shared component libraries (optional)"),
    ("p", "Hand a library of standard parts - bearings, fasteners, motors - to another Atelier vault as one package file, "
          "with no server. Account menu › **Shared libraries…**."),
    ("b", "**Publish a folder…** packs a vault folder into a `.atelierlib` file (into the exchange folder if one is set)."),
    ("b", "**Install from a file…** or **Install selected / update** unpacks a package into the Standard Parts Library, "
          "where the parts are read-only. Updating replaces changed files; files the publisher removed go to "
          "`_History\\_Deleted`."),
    ("b", "Packages can only contain CAD, mesh and document files; every file is checked against its hash first, and a "
          "package that clashes with parts you already have is refused."),
    ("h", "Inspect structure (read-only)"),
    ("p", "Right-click a part or assembly › **Inspect structure…** writes a text report of how the file is put together "
          "(components, occurrences, drawing sheets, title-block fields) to `<working folder>\\_Inspect`. It only reads the "
          "file. It exists so splitting assemblies into separate parts can be built against real SolidCraft files."),
])
TIPS = [
    ("Open Atelier PDM", "Opens the main Atelier PDM window - to browse the vault, projects and settings."),
    ("Regenerate STEP", "Makes the part's STEP and STL again from its checked-in file."),
    ("Inspect structure", "Writes a read-only report of how this file is built (components, drawings...)."),
    ("Project versions", "A history of a whole project folder: create, open, restore."),
    ("Automation & projects", "Settings for automatic STEP/STL, project versions and shared libraries."),
    ("Shared libraries", "Publish a folder of standard parts as a package, or install one from another vault."),
]


def patch_help():
    try:
        import atelier_help_text as H
    except ImportError:
        return
    if getattr(H, "_v210", False):
        return
    H._v210 = True
    H.VERSION = VERSION
    titles = [c[0] for c in H.CHAPTERS]
    if CHAPTER[0] not in titles:
        at = titles.index("Where things are kept") if "Where things are kept" in titles else len(titles)
        H.CHAPTERS.insert(at, CHAPTER)
    for _t, blocks in H.CHAPTERS:                               # the panel no longer has a vault browser
        for i, (kind, val) in enumerate(blocks):
            if kind == "b" and isinstance(val, str) and val.startswith("**Vault browser**"):
                blocks[i] = (kind, "An **Open Atelier PDM** button, which brings the main window to the front (or starts "
                                   "it) to browse the vault, projects and settings. Drag files from File Explorer onto "
                                   "the panel to add them to the vault.")
    have = {k for k, _ in H.TIPS}
    H.TIPS[:0] = [t for t in TIPS if t[0] not in have]


# =============================================================================
# install
# =============================================================================
def install(module):
    global E
    E = module
    if getattr(module, "_v210_installed", False):
        return
    module._v210_installed = True
    C.attach(module)
    for m in (_exports, _projects, _libshare, _inspect, _ui):
        if m is None:
            continue
        try:
            m.install(module)
        except Exception:                                       # noqa: BLE001 - one feature failing must not stop the rest
            C.log_error(f"2.10.0 install: {m.__name__}")
    for fn in (C.stamp_versions, neutralise_fix295, hook_app, hook_menu_items, patch_help, hook_mainloop):
        try:
            fn()
        except Exception:                                       # noqa: BLE001
            C.log_error(f"2.10.0 install: {getattr(fn, '__name__', fn)}")
