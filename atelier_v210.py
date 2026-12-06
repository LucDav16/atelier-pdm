"""
Atelier PDM - 2.10 features (atelier_v210.py)
=============================================

The features added for 2.10.0, as a plain library joined to the window in atelier_pdm.py:

* Drawing column - a column in the main parts list that shows whether a 2D drawing is present for each
  part (a drawing file with the same name in the same folder - the same link the program already uses for
  drawings that follow their part's revision).

* Project version control (optional) - a tickbox that keeps full history of each top-level project folder:
  every check-in under the project, and manual "Save version now", stores one version of the whole folder
  in _History/Projects (unchanged files are shared between versions, so only what changed takes space).
  The project's right-click menu gains "Project history…": browse versions and restore the whole folder
  to any of them (the current state is saved as a version first, so a restore is itself undoable).
"""

import json
import os
import re
import sys

E = None
ORIG = {}

PVC_SETTING = "project_version_control"
PVC_FORMAT = "atelier-project-version/1"


def install(module):
    """Binds this module to the engine, and hooks project snapshots onto check-in."""
    global E
    E = module
    if getattr(module, "_v210_installed", False):
        return
    module._v210_installed = True
    ORIG["check_in"] = module.check_in
    module.check_in = _check_in_with_snapshot


def _check_in_with_snapshot(filename, comment=""):
    res = ORIG["check_in"](filename, comment)
    try:
        if res and res[0] == "ok" and pvc_on():
            proj = project_of_file(filename)
            if proj:
                r = snapshot_project(proj, comment=comment or f"Check-in of {filename}")
                if r[0] == "ok" and E.USER_NAME:
                    E.log_audit(filename, "Project version", "", r[1])
    except Exception:                                           # noqa: BLE001 - never break a check-in
        _log_error("project snapshot after check-in")
    try:
        if res and res[0] == "ok" and pr_on() and pr_auto():
            proj = project_of_file(filename)
            if proj:
                r = bump_proj_rev(os.path.basename(proj), "minor",
                                  comment or f"Check-in of {filename}")
                if r[0] == "ok":
                    E.log_audit(filename, "Project version", "", r[1])
    except Exception:                                           # noqa: BLE001 - never break a check-in
        _log_error("project auto-revise after check-in")
    return res


def _log_error(where):
    try:
        import traceback
        base = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Atelier PDM")
        os.makedirs(base, exist_ok=True)
        with open(os.path.join(base, "atelier_error.log"), "a", encoding="utf-8") as f:
            f.write(f"\n===== {where} (atelier_v210) =====\n{traceback.format_exc()}\n")
    except Exception:                                           # noqa: BLE001
        pass


# =============================================================================
# Drawing column
# =============================================================================
def add_drawing_column(cls):
    """The Drawing column goes in the file list, right after CAD."""
    cols = list(getattr(cls, "GRID_COLS", ()))
    if cols and not any(c[0] == "drawing" for c in cols):
        at = next((i + 1 for i, c in enumerate(cols) if c[0] == "cad"), len(cols))
        cols.insert(at, ("drawing", "Drawing", 84))
        cls.GRID_COLS = tuple(cols) if isinstance(getattr(cls, "GRID_COLS", ()), tuple) else cols


def before_refresh_grid(self):
    """One lookup table per refresh: (folder, name-without-extension) of every drawing in the vault.
    Also puts the saved column choice into effect."""
    try:
        apply_displaycolumns(self)
        drawing_exts = set(getattr(E, "CAD_DRAWING_EXTS", ())) | {".dxf", ".pdf", ".svg"}
        self._drawing_stems = {(i.folder, os.path.splitext(n)[0].lower())
                               for n, i in E.INDEX.files.items()
                               if os.path.splitext(n)[1].lower() in drawing_exts}
    except Exception:                                           # noqa: BLE001
        self._drawing_stems = set()


def refine_row(self, name, r):
    """Fills the Drawing column for each primary row (parts, assemblies and neutral models)."""
    try:
        info = E.INDEX.files.get(name)
        if info is None or info.is_library or os.path.splitext(name)[1].lower() \
                in (set(getattr(E, "DRAWING_EXTS", ())) | {".pdf", ".svg"}):
            r["drawing"] = ""
        else:
            r["drawing"] = "Yes" if (info.folder, os.path.splitext(name)[0].lower()) \
                in getattr(self, "_drawing_stems", ()) else "No"
    except Exception:                                           # noqa: BLE001
        r.setdefault("drawing", "")
    return r

# =============================================================================
# Project version control - engine
# =============================================================================
def pvc_on():
    try:
        return E.get_setting(PVC_SETTING, "0") == "1"
    except Exception:                                           # noqa: BLE001
        return False


def set_pvc(on):
    E.set_setting(PVC_SETTING, "1" if on else "0")


def _top_project(rel):
    """'Projects\\01_Rig\\Parts' -> 'Projects\\01_Rig', or None when rel isn't inside the project root."""
    parts = [p for p in re.split(r"[\\/]+", (rel or "").strip()) if p and p not in (".", "*")]
    root = [p for p in re.split(r"[\\/]+", E.PROJECT_ROOT_REL) if p]
    n = len(root)
    if not root or len(parts) < n + 1 or [p.lower() for p in parts[:n]] != [p.lower() for p in root]:
        return None
    return E.PROJECT_ROOT_REL + "\\" + parts[n] if sys.platform == "win32" else "/".join(root + [parts[n]])


def project_of_file(filename):
    """Top-level project folder a vault file lives in ('Projects\\01_Rig'), or None."""
    rel = E.INDEX.folder_of(filename)
    if not rel:
        try:
            rec = E.get_record(filename) or {}
            rel = rec.get("folder_path") or ""
        except Exception:                                   # noqa: BLE001
            rel = ""
    return _top_project(rel)


def _pvc_dir(proj_rel, make=False):
    name = re.sub(r'[\\/]', "__", proj_rel)
    d = os.path.join(E.HISTORY_DIR, "Projects", name)
    if make:
        os.makedirs(d, exist_ok=True)
    return d


def _store_dir(proj_rel):
    return os.path.join(_pvc_dir(proj_rel, make=True), "_store")


def _versions(proj_rel):
    """All versions, newest first: [(folder name, manifest dict), ...]."""
    d = _pvc_dir(proj_rel)
    out = []
    if not os.path.isdir(d):
        return out
    for f in sorted(os.listdir(d), reverse=True):
        p = os.path.join(d, f, "version.json")
        if os.path.isfile(p):
            try:
                with open(p, encoding="utf-8") as fh:
                    out.append((f, json.load(fh)))
            except Exception:                                   # noqa: BLE001
                pass
    return out


def snapshot_project(proj_rel, comment=""):
    """Stores one version of a top-level project folder. Only new and changed files are copied
    (into a content store shared by every version), so a version with no changes takes no space.
    Returns ("ok", message)."""
    src = E.folder_abs(proj_rel)
    if not os.path.isdir(src):
        return "error", f"'{proj_rel}' is not a folder in the vault."
    store = _store_dir(proj_rel)
    last_files = {}
    last = _versions(proj_rel)
    if last:
        last_files = {f_["path"]: f_ for f_ in last[0][1].get("files", [])}

    files, new_blobs = [], 0
    for root, dirs, names in os.walk(src):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for n in names:
            p = os.path.join(root, n)
            rel_inside = "/".join(os.path.relpath(p, src).replace("\\", "/").split("/"))
            try:
                st = os.stat(p)
            except OSError:
                continue
            prev = last_files.get(rel_inside)
            if prev and prev.get("size") == st.st_size and prev.get("mtime") == st.st_mtime:
                files.append({"path": rel_inside, "hash": prev["hash"], "size": st.st_size,
                              "mtime": st.st_mtime})
                continue
            import hashlib
            h = hashlib.sha256()
            try:
                with open(p, "rb") as fh:
                    for block in iter(lambda: fh.read(1 << 20), b""):
                        h.update(block)
            except OSError:
                continue
            digest = h.hexdigest()
            blob = os.path.join(store, digest[:2], digest)
            if not os.path.isfile(blob):
                os.makedirs(os.path.dirname(blob), exist_ok=True)
                tmp = blob + ".tmp"
                E.safe_copy(p, tmp) if hasattr(E, "safe_copy") else _plain_copy(p, tmp)
                os.replace(tmp, blob)
                new_blobs += 1
            files.append({"path": rel_inside, "hash": digest, "size": st.st_size, "mtime": st.st_mtime})

    if last and sorted((f_["path"], f_["hash"]) for f_ in files) == \
            sorted((f_["path"], f_["hash"]) for f_ in last[0][1].get("files", [])):
        return "ok", "No changes since the last version."

    import time
    stamp = time.strftime("%Y%m%d_%H%M%S")
    vdir = os.path.join(_pvc_dir(proj_rel, make=True), stamp)
    i = 2
    while os.path.isdir(vdir):
        vdir = os.path.join(_pvc_dir(proj_rel, make=True), f"{stamp}~{i}")
        i += 1
    os.makedirs(vdir)
    manifest = {"format": PVC_FORMAT, "project": proj_rel, "created": E.now_ts() if hasattr(E, "now_ts")
                else time.strftime("%Y-%m-%d %H:%M:%S"), "user": E.USER_NAME,
                "comment": comment or "", "files": files}
    with open(os.path.join(vdir, "version.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=1)
    return "ok", (f"Saved version of '{proj_rel}' ({len(files)} file(s), {new_blobs} new)."
                  if new_blobs else f"Saved version of '{proj_rel}' ({len(files)} file(s)).")


def _plain_copy(src, dst):
    import shutil
    shutil.copy2(src, dst)


def restore_project_version(proj_rel, stamp):
    """Puts a project folder back to a saved version. The current state is saved as a version first,
    so the restore itself can be undone by restoring that one. Files that are checked out refuse it."""
    versions = _versions(proj_rel)
    manifest = next((m for s, m in versions if s == stamp), None)
    if manifest is None:
        return "error", f"Version '{stamp}' of '{proj_rel}' was not found."
    # safety: nothing in the project may be checked out
    prefix = proj_rel.lower() + os.sep
    for name, rec in E.INDEX.records.items():
        if (rec.get("folder_path") or "").lower().startswith(prefix) and rec.get("locked_by"):
            return "error", (f"'{name}' is checked out by {rec['locked_by']}. "
                             "Ask for it to be checked in before restoring a project version.")
    # 1. keep the current state
    snapshot_project(proj_rel, comment=f"Before restoring version {stamp}")
    src = E.folder_abs(proj_rel)
    store = _store_dir(proj_rel)
    wanted = set()
    try:
        for f_ in manifest.get("files", []):
            rel_inside = f_["path"]
            wanted.add(rel_inside.lower())
            dst = os.path.join(src, *rel_inside.split("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            blob = os.path.join(store, f_["hash"][:2], f_["hash"])
            if not os.path.isfile(blob):
                return "error", f"A file of version {stamp} is missing from the history store: {f_['hash'][:12]}…"
            if not os.path.isfile(dst) or os.path.getsize(dst) != f_.get("size"):
                _plain_copy(blob, dst)
        # 2. files that the version doesn't know are removed (they were just archived)
        for root, dirs, names in os.walk(src, topdown=False):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for n in names:
                p = os.path.join(root, n)
                rel_inside = os.path.relpath(p, src).replace("\\", "/")
                if rel_inside.lower() not in wanted:
                    os.remove(p)
    except OSError as e:
        return "error", f"Restore failed: {e}"
    try:
        E.INDEX.refresh()
    except Exception:                                           # noqa: BLE001
        pass
    return "ok", (f"Restored '{proj_rel}' to the version saved {manifest.get('created', '')} "
                  f"by {manifest.get('user', '')}. The state before it was saved as a version.")


def delete_project_version(proj_rel, stamp):
    """Admin: removes one saved version. History files no longer referenced by any version are removed too."""
    vdir = os.path.join(_pvc_dir(proj_rel), stamp)
    if not os.path.isdir(vdir):
        return "error", f"Version '{stamp}' was not found."
    import shutil
    shutil.rmtree(vdir, ignore_errors=True)
    # garbage-collect blobs no version refers to any more
    store = _store_dir(proj_rel)
    referenced = set()
    for _, m in _versions(proj_rel):
        referenced.update(f_["hash"] for f_ in m.get("files", []))
    removed = 0
    if os.path.isdir(store):
        for sub in os.listdir(store):
            sd = os.path.join(store, sub)
            for b in os.listdir(sd):
                if b not in referenced:
                    try:
                        os.remove(os.path.join(sd, b))
                        removed += 1
                    except OSError:
                        pass
    return "ok", f"Deleted version {stamp}" + (f" and {removed} history file(s) no longer used." if removed else ".")


# =============================================================================
# Project revisions - a revision label per top-level project folder
# =============================================================================
# Switched on/off in Administration › Revisions. Style follows the vault's revision
# style (A-01 / 1, 2, 3 / A, B, C). Stored per project in the vault's settings table,
# shown in the folder tree, the Project history dialog and the PhysCAD plugin.

def pr_on():
    try:
        return E.get_setting("project_revisions", "1") == "1"
    except Exception:                                           # noqa: BLE001
        return True


def pr_auto():
    """Bump the project's revision (minor) on every check-in under it."""
    try:
        return E.get_setting("project_auto_revise", "0") == "1"
    except Exception:                                           # noqa: BLE001
        return False


def pr_autosave():
    """Save a version of the project automatically on a major revision."""
    try:
        return E.get_setting("project_autosave_major", "0") == "1"
    except Exception:                                           # noqa: BLE001
        return False


def get_proj_rev(proj_name):
    try:
        return E.get_setting(f"proj_rev::{proj_name}", "")
    except Exception:                                           # noqa: BLE001
        return ""


def _proj_rel_of_name(proj_name):
    root = [p for p in re.split(r"[\\/]+", E.PROJECT_ROOT_REL) if p]
    return os.sep.join(root + [proj_name])


def bump_proj_rev(proj_name, bump_type, comment=""):
    """Up-issues a project's revision in the vault's style. Returns (level, message)."""
    if not pr_on() or not getattr(E, "revisions_enabled", lambda: True)():
        return "error", "Project revisions are switched off (Administration › Revisions)."
    cur = get_proj_rev(proj_name) or E.first_rev()
    nxt = E.calculate_next_rev(cur, bump_type)
    if not nxt:
        return "error", f"'{proj_name}' is already at the last revision ({cur})."
    E.set_setting(f"proj_rev::{proj_name}", nxt)
    E.log_audit(f"[{proj_name}]", f"Project Revision ({nxt})", nxt, comment)
    note = ""
    if bump_type == "major" and pr_autosave():
        try:
            r = snapshot_project(_proj_rel_of_name(proj_name),
                                 comment=comment or f"Major revision {nxt}")
            if r[0] == "ok" and "No changes" not in r[1]:
                note = " A version of the project folder was saved."
        except Exception:                                       # noqa: BLE001
            _log_error("project autosave on major")
    try:
        E.INDEX.export_status()
    except Exception:                                           # noqa: BLE001
        pass
    return "ok", f"'{proj_name}' is now at revision {nxt}.{note}"


def after_file_up_issue(filename, bump=None):
    """Joined to up_issue: on a major revision, autosave a version of the project (if set)."""
    if bump != "major" or not pr_on() or not pr_autosave():
        return
    try:
        proj = project_of_file(filename)
        if proj:
            r = snapshot_project(proj, comment=f"Major revision of {filename}")
            if r[0] == "ok" and "No changes" not in r[1]:
                E.log_audit(filename, "Project version", "", r[1])
    except Exception:                                           # noqa: BLE001
        _log_error("project autosave on major")

# =============================================================================

# =============================================================================
# Project version control - UI
# =============================================================================
class _MenuHook:
    """While the original right-click menu is built, add our items just before it's shown."""

    def __init__(self, items):
        self.items = items

    def __enter__(self):
        import tkinter as tk
        self.orig = tk.Menu.tk_popup
        items, orig = self.items, self.orig

        def popup(menu, x, y, entry=""):
            tk.Menu.tk_popup = orig
            for it in items:
                if it is None:
                    menu.add_separator()
                    continue
                label, cmd, enabled = it
                menu.add_command(label=label, command=cmd, state="normal" if enabled else "disabled")
            return orig(menu, x, y, entry)
        tk.Menu.tk_popup = popup
        return self

    def __exit__(self, *exc):
        import tkinter as tk
        tk.Menu.tk_popup = self.orig
        return False


def wrap_folder_menu(orig):
    """Adds 'Project history…' to the folder list's right-click menu, for folders of a project."""

    def show_folder_menu(self, event):
        try:
            rel = self.current_folder
            proj = _top_project(rel) if rel and rel != "*" else None
            items = [("☰  Project history…", lambda: project_history_dialog(self, proj), True)] if proj else []
        except Exception:                                       # noqa: BLE001
            items = []
        if not items:
            return orig(self, event)
        with _MenuHook(items):
            return orig(self, event)
    return show_folder_menu


def project_history_dialog(app, proj_rel):
    """Versions of a top-level project folder: save one now, browse, restore."""
    import time
    import tkinter as tk
    from tkinter import ttk
    S = app.S
    is_admin = bool(E.is_admin())
    dlg = E.ThemedDialog(app, "Project history", f"Project history  ·  {os.path.basename(proj_rel)}",
                         "Versions of this project folder are kept in the vault's history. "
                         "Restoring puts the whole folder back to a version; the state before it is "
                         "saved first, so nothing is lost." if pvc_on() else
                         "Project version control is off - tick it to keep versions of this folder "
                         "on every check-in.", width=640)
    tv = ttk.Treeview(dlg.body, columns=("stamp", "user", "comment", "files"), show="headings", height=10)
    for key, label, w in (("stamp", "Saved", 150), ("user", "By", 110), ("comment", "Comment", 240),
                          ("files", "Files", 60)):
        tv.heading(key, text=label, anchor="w")
        tv.column(key, width=S(w), anchor="w", stretch=key == "comment")
    tv.pack(fill="both", expand=True)

    def load():
        tv.delete(*tv.get_children())
        for i, (stamp, m) in enumerate(_versions(proj_rel)):
            created = m.get("created", "")
            try:
                created = time.strftime("%d %b %Y  %H:%M:%S", time.strptime(stamp, "%Y%m%d_%H%M%S"))
            except ValueError:
                pass
            tv.insert("", "end", iid=stamp, tags=("odd",) if i % 2 else (),
                      values=(created, m.get("user", ""), m.get("comment", ""), len(m.get("files", []))))

    def save_now():
        comment = app.ask_text("Save project version", "Save a version of this project folder",
                               "Comment (optional):", ok_text="Save Version", ok_style="Accent.TButton")
        if comment is None:
            return
        r = snapshot_project(proj_rel, comment=comment)
        app.log(r[1], "ok" if r[0] == "ok" else "error")
        load()

    def restore():
        sel = tv.selection()
        if not sel:
            return
        if not app.confirm("Restore project version",
                           f"Put the whole project folder back to the version saved {sel[0]}?\n\n"
                           "The current state is saved as a version first."):
            return
        r = restore_project_version(proj_rel, sel[0])
        app.log(r[1], "ok" if r[0] == "ok" else "error")
        if r[0] == "ok":
            app.refresh_all()
            dlg.destroy()

    def delete_version():
        sel = tv.selection()
        if not sel:
            return
        if not app.confirm("Delete project version",
                           f"Delete the version saved {sel[0]}? Files it keeps that no other "
                           "version uses are removed from the history too."):
            return
        r = delete_project_version(proj_rel, sel[0])
        app.log(r[1], "ok" if r[0] == "ok" else "error")
        load()

    var = tk.BooleanVar(value=pvc_on())

    def toggle():
        try:
            set_pvc(var.get())
            app.log("Project version control " + ("on - every check-in saves a version."
                                                  if var.get() else "off."))
        except Exception as e:                              # noqa: BLE001
            app.log(f"Could not save the setting: {e}", "error")
    cb = ttk.Checkbutton(dlg.body, text="Keep a version of each project folder on every check-in "
                         "(applies to everyone using this vault)", variable=var, command=toggle,
                         style="Dialog.TCheckbutton")
    cb.pack(anchor="w", pady=(0, S(8)))
    if not is_admin:
        cb.state(["disabled"])

    # -- Project revision (Administration › Revisions switches it on/off and sets the style)
    if pr_on() and E.revisions_enabled():
        prow = ttk.Frame(dlg.body, style="Dialog.TFrame")
        prow.pack(fill="x", pady=(0, S(10)))
        proj_name = os.path.basename(proj_rel)
        rev_lab = ttk.Label(prow, text=f"Project revision:  {get_proj_rev(proj_name) or E.first_rev()}",
                            style="CardTitle.TLabel")
        rev_lab.pack(side="left")

        def do_bump(bump):
            r = bump_proj_rev(proj_name, bump)
            app.log(r[1], "ok" if r[0] == "ok" else "error")
            if r[0] == "ok":
                rev_lab.configure(text=f"Project revision:  {get_proj_rev(proj_name)}")
                app.refresh_all()

        ttk.Button(prow, text="Minor up-issue", style="Small.TButton",
                   command=lambda: do_bump("minor")).pack(side="left", padx=(S(14), 0))
        ttk.Button(prow, text="Major up-issue", style="Small.TButton",
                   command=lambda: do_bump("major")).pack(side="left", padx=(S(6), 0))
        ttk.Label(prow, text="Style: " + dict(E.REV_STYLES).get(E.revision_style(), E.revision_style()),
                  style="CardMuted.TLabel").pack(side="left", padx=(S(14), 0))

    bar = ttk.Frame(dlg.body, style="Dialog.TFrame")
    bar.pack(fill="x", pady=(S(10), 0))
    ttk.Button(bar, text="⊕  Save version now…", style="Accent.TButton", command=save_now).pack(side="left")
    ttk.Button(bar, text="↺  Restore this version…", command=restore).pack(side="left", padx=(S(8), 0))
    if is_admin:
        ttk.Button(bar, text="🗑  Delete version…", command=delete_version).pack(side="left", padx=(S(8), 0))
    load()
    dlg.add_buttons(ok_text="Close", ok_style="TButton", cancel_text=None)
    dlg.show()


# =============================================================================
# Split Assembly wizard
# =============================================================================
# Turns a SolidCraft assembly (.sc) into numbered part files: every component is
# extracted as its own parametric part (drawings travel with it), gets the next
# part number for the chosen folder, and the properties (part number, name,
# revision, project) are written into the file so SolidCraft shows them.

def _find_cli():
    # Any OS: SOLIDCRAFT_CLI, the Windows install dirs, PATH, macOS .app, Unix bin dirs.
    import atelier_platform as PLAT
    return PLAT.find_cli(
        "SOLIDCRAFT_CLI",
        win_paths=[r"C:\Program Files\SolidCraft\solidcraft-cli.exe",
                   os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "PhysCAD",
                                "solidcraft-cli.exe")],
        names=["solidcraft-cli", "solidcraft-cli.exe"])


def _sc_read(path):
    import zipfile
    with zipfile.ZipFile(path) as z:
        return (json.loads(z.read("document.json")),
                {n: z.read(n) for n in z.namelist() if n.startswith("drawings/") and n.endswith(".json")})


def _sc_write(path, doc, drawings):
    """Rewrites a .sc zip: document.json + drawings (dict name -> bytes). Other entries are kept."""
    import zipfile
    try:
        with zipfile.ZipFile(path) as z:
            entries = {i.filename: z.read(i.filename) for i in z.infolist()}
    except FileNotFoundError:
        entries = {"container.json": json.dumps({"format": "solidcraft-container/1"}).encode()}
    entries["document.json"] = json.dumps(doc, indent=2).encode()
    for n in list(entries):
        if n.startswith("drawings/"):
            del entries[n]
    for n, b in drawings.items():
        entries[n] = b
    tmp = path + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for n, b in entries.items():
            z.writestr(n, b)
    os.replace(tmp, path)


def _cli_run(cli, script, input_sc, save_to=None, timeout=600):
    import subprocess
    import tempfile
    fd, sp = tempfile.mkstemp(suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(script, f)
        args = [cli, "run", sp, "--in", input_sc, "--quiet"]
        if save_to:
            args += ["--save", save_to]
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    finally:
        try:
            os.unlink(sp)
        except OSError:
            pass


def read_sc_info(src_sc):
    """What the wizard needs from an assembly: components with their occurrence and drawing counts."""
    doc, zdrawings = _sc_read(src_sc)
    comps = doc.get("components") or []
    occ_comp = {o["id"]: o.get("component") for o in doc.get("occurrences") or []}
    dr_count = {}
    for n, b in zdrawings.items():
        try:
            d = json.loads(b)
        except ValueError:
            continue
        seen = set()
        for v in d.get("views") or []:
            if (v.get("kind") or {}).get("base"):
                for grp in (v.get("settings") or {}).get("occurrences") or []:
                    for oid in grp or []:
                        cid = occ_comp.get(oid)
                        if cid is not None and cid not in seen:
                            seen.add(cid)
                            dr_count[cid] = dr_count.get(cid, 0) + 1
    occs = {}
    for o in doc.get("occurrences") or []:
        occs[o.get("component")] = occs.get(o.get("component"), 0) + 1
    links = doc.get("links") or {}
    return {"components": [{"id": c.get("id"), "name": c.get("name") or f"Component {c.get('id')}",
                            "occurrences": occs.get(c.get("id"), 0),
                            "drawings": dr_count.get(c.get("id"), 0),
                            "linked": str(c.get("id")) in links} for c in comps],
            "drawings": len(zdrawings)}


def split_assembly(src_sc, parts, out_dir, cli=None, progress=None, part_ext=".scprt"):
    """parts: [{component: name-or-id, filename: '01_0007 Name', description, revision, project}].
    Writes '<filename><part_ext>' per part into out_dir (SolidCraft 0.55+ file kinds:
    parts are .scprt, assemblies .scasm - same container, different label).
    Returns one info dict per part."""
    import shutil
    cli = cli or _find_cli()
    os.makedirs(out_dir, exist_ok=True)
    doc, zdrawings = _sc_read(src_sc)
    comps = doc.get("components") or []
    occ_comp = {o["id"]: o.get("component") for o in doc.get("occurrences") or []}
    # SolidCraft 0.53+ linked assemblies: doc["links"] maps component id (string) to
    # {"path": relative path to the linked .sc, "file_sha256": ...}. Such a component's
    # history lives in that file, so splitting it means copying the file, not extracting.
    links = {int(k): v for k, v in (doc.get("links") or {}).items() if str(k).isdigit()}

    def comp_id(ref):
        if isinstance(ref, int):
            return ref
        for c in comps:
            if c["name"] == ref:
                return c["id"]
        return None

    dr_comp = {}
    for n, b in zdrawings.items():
        s = set()
        try:
            d = json.loads(b)
        except ValueError:
            continue
        for v in d.get("views") or []:
            if (v.get("kind") or {}).get("base"):
                for grp in (v.get("settings") or {}).get("occurrences") or []:
                    for oid in grp or []:
                        if occ_comp.get(oid) is not None:
                            s.add(occ_comp[oid])
        dr_comp[n] = s

    asm = os.path.join(out_dir, "_assembly_work.sc")
    shutil.copyfile(src_sc, asm)
    out = []
    for part in parts:
        if progress:
            progress(f"Extracting {part['filename']}…")
        cid = comp_id(part["component"])
        cname = next((c["name"] for c in comps if c["id"] == cid), str(part["component"]))
        target = os.path.join(out_dir, part["filename"] + part_ext)
        if os.path.isfile(target):
            os.remove(target)
        # 0. a linked component's real part file already exists - copy it (keeps the
        # parametric history, which component.extract cannot do for a link)
        linked_path = None
        if cid is not None and cid in links:
            cand = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(src_sc)),
                                                 (links[cid] or {}).get("path") or ""))
            if os.path.isfile(cand):
                linked_path = cand
        keep_all_drawings = False
        if linked_path:
            shutil.copyfile(linked_path, target)
            keep_all_drawings = True
            mode, err = f"linked part file (copied from {os.path.basename(linked_path)})", ""
        else:
            # 1. parametric extract, from a fresh copy of the assembly each time
            _cli_run(cli, {"about": {}, "commands": [
                {"command": "component.extract", "params": {"component": cname, "path": target}}]},
                asm, save_to=os.path.join(out_dir, "_assembly_linked.sc"))
            mode, err = "parametric", ""
        if not os.path.isfile(target):
            # 2. fallback: bodies -> STEP -> .sc (no feature history)
            bodies = [b for f_ in doc.get("features", []) if f_.get("component") == cid
                      for b in f_.get("body_names", [])]
            step = os.path.join(out_dir, f"_fb_{cid}.step")
            _cli_run(cli, {"about": {}, "commands": [
                {"command": "file.export_step", "params": {"bodies": bodies, "path": step}}]}, asm)
            if not os.path.isfile(step):
                why = "extract failed and no bodies found"
                if cid is not None and cid in links:
                    why = (f"linked part file not found: "
                           f"{(links[cid] or {}).get('path') or '?'} (next to the assembly)")
                out.append({**part, "ok": False, "error": why})
                continue
            import subprocess
            p2 = subprocess.run([cli, "bench-open", step, "--save", target], capture_output=True, text=True)
            if not os.path.isfile(target):
                out.append({**part, "ok": False, "error": (p2.stderr or "bench-open failed")[:200]})
                continue
            mode = "bodies (no feature history)"
        # 3. fix the document: clean name + only the component's own drawings, with stale views fixed
        # (a copied linked part keeps ALL of its own drawings - they belong to the part)
        doc2, tdrawings = _sc_read(target)
        doc2["name"] = part["filename"]
        keep_drawings = {}
        if keep_all_drawings:
            for n, b in tdrawings.items():
                try:
                    d = json.loads(b)
                except ValueError:
                    continue
                for v in d.get("views") or []:
                    if (v.get("kind") or {}).get("base"):
                        (v.get("settings") or {}).pop("occurrences", None)
                keep_drawings[n] = json.dumps(d, indent=2).encode()
        else:
            for n, s in dr_comp.items():
                if cid in s:
                    d = json.loads(zdrawings[n])
                    for v in d.get("views") or []:
                        if (v.get("kind") or {}).get("base"):
                            (v.get("settings") or {}).pop("occurrences", None)
                    keep_drawings[n] = json.dumps(d, indent=2).encode()
        _sc_write(target, doc2, keep_drawings)
        # 4. properties into the document and every drawing (these show in SolidCraft)
        if progress:
            progress(f"Writing properties to {part['filename']}…")
        m = re.match(r"(\d{2,3}_\w+)\s*(.*)", part["filename"])
        pn, pname = (m.group(1), m.group(2)) if m else (part["filename"], "")
        vals = {"part_number": part.get("part_number") or pn,
                "description": part.get("description") or pname,
                "revision": part.get("revision") or "A-01",
                "project": part.get("project") or (re.match(r"(\d{2,3})_", part["filename"]).group(1)
                                                   if re.match(r"(\d{2,3})_", part["filename"]) else "")}
        cmds = [{"command": "document.metadata.set", "params": {"values": vals}}]
        for n in keep_drawings:
            did = json.loads(keep_drawings[n])["id"]
            cmds += [{"command": "drawing.open", "params": {"drawing": did}},
                     {"command": "drawing.properties.set", "params": {"values": vals}},
                     {"command": "drawing.close"}]
        p = _cli_run(cli, {"about": {}, "commands": cmds}, target, save_to=target + ".props")
        if os.path.isfile(target + ".props"):
            os.replace(target + ".props", target)
        else:
            err = err or (p.stderr or "properties failed")[:200]
        # 5. the CLI's save names the document after the file; put the clean name back
        doc3, dr3 = _sc_read(target)
        doc3["name"] = part["filename"]
        _sc_write(target, doc3, dr3)
        out.append({**part, "ok": True, "mode": mode, "drawings": len(keep_drawings), "error": err})
    for junk in ("_assembly_work.sc", "_assembly_linked.sc"):
        try:
            os.remove(os.path.join(out_dir, junk))
        except OSError:
            pass
    for f_ in os.listdir(out_dir):
        if (f_.startswith("_fb_") and f_.endswith(".step")) or f_.endswith(".plain.sc"):
            try:
                os.remove(os.path.join(out_dir, f_))
            except OSError:
                pass
    return out


def split_physcad_assembly(src_pc, parts, out_dir, progress=None):
    """parts: [{component: name-or-id, filename, ...}]. Splits a PhysCAD assembly
    (.physcad is plain JSON: components tree + features tagged with a component id)
    into one .physcad per top-level component, keeping the parametric features.
    Same return shape as split_assembly."""
    import copy
    with open(src_pc, encoding="utf-8") as f:
        doc = json.load(f)
    comps = doc.get("components") or []
    root = next((c for c in comps if c.get("parent") in (None, "") or c.get("id") == "root"),
                comps[0] if comps else None)
    root_id = (root or {}).get("id")

    def comp_id(ref):
        for c in comps:
            if c.get("id") == ref or str(c.get("id")) == str(ref):
                return c.get("id")
        for c in comps:
            if c.get("name") == ref:
                return c.get("id")
        return None

    def subtree(cid):
        ids = {cid}
        for c in comps:
            if c.get("parent") == cid:
                ids |= subtree(c["id"])
        return ids

    os.makedirs(out_dir, exist_ok=True)
    out = []
    for part in parts:
        if progress:
            progress(f"Extracting {part['filename']}…")
        cid = comp_id(part["component"])
        if cid is None or cid == root_id:
            out.append({**part, "ok": False, "error": "component not found"})
            continue
        ids = subtree(cid)
        p = copy.deepcopy(doc)
        new_root = dict(root or {"id": "root", "name": part["filename"], "visible": True})
        new_root.update({"id": "root", "parent": None, "name": part["filename"]})
        keep_comps = [new_root]
        for c in comps:
            if c.get("id") in ids and c.get("id") != root_id:
                c2 = dict(c)
                if c2.get("parent") == root_id:
                    c2["parent"] = "root"
                keep_comps.append(c2)
        p["components"] = keep_comps
        p["features"] = [f for f in (doc.get("features") or []) if f.get("component") in ids]
        bp = doc.get("bodyProps") or {}
        keep_bodies = set()
        for f in p["features"]:
            for k in ("body", "bodies", "body_names", "bodyIds"):
                v = f.get(k)
                if isinstance(v, str):
                    keep_bodies.add(v)
                elif isinstance(v, list):
                    keep_bodies.update(str(x) for x in v)
        p["bodyProps"] = {k: v for k, v in bp.items() if not keep_bodies or k in keep_bodies}
        p["name"] = part["filename"]
        p["activeComponent"] = "root"
        p.pop("rollback", None)
        p.pop("thumbnail", None)
        target = os.path.join(out_dir, part["filename"] + ".physcad")
        with open(target, "w", encoding="utf-8") as f:
            json.dump(p, f, indent=1)
        out.append({**part, "ok": True, "mode": "parametric (document JSON)", "drawings": 0, "error": ""})
    return out


def _vault_folders():
    try:
        s = {i.folder for i in E.INDEX.files.values() if i.folder and not i.folder.startswith("_")}
    except Exception:                                           # noqa: BLE001
        s = set()
    s.add(E.PROJECT_ROOT_REL)
    return sorted(s)


def _default_parts_folder(default_folder, folders):
    """When the assembly sits in an Assemblies folder, its parts belong in the project's Parts
    folder: the sibling the numbering scheme marks as a part folder (scheme-aware, so the
    folder names can be anything and in any order)."""
    if not default_folder:
        return default_folder
    parent, leaf = os.path.split(default_folder)
    if not parent or not leaf:
        return default_folder
    try:
        ctx = E.numbering_context(default_folder)
    except Exception:                                           # noqa: BLE001
        ctx = None
    kind = (ctx or {}).get("kind")
    if kind is None:
        low = leaf.lower()
        asm_names = getattr(E, "ASM_FOLDER_NAMES", ()) or set()
        kind = "A" if (low in asm_names or low == "assemblies") else None
    if kind != "A":
        return default_folder
    part_names = {str(n).lower() for n in getattr(E, "PART_FOLDER_NAMES", ()) or ()} or {"parts"}
    parent = os.path.normpath(parent)
    fallback = None
    for f in folders:
        dparent, dleaf = os.path.split(f)
        if not dleaf or dleaf.lower() == leaf.lower() or os.path.normpath(dparent) != parent:
            continue
        if dleaf.lower() in part_names:
            if fallback is None or dleaf.lower() < os.path.split(fallback)[1].lower():
                fallback = f
    if fallback:
        return fallback
    for f in sorted(folders):                    # last resort: a sibling that takes part numbers
        dparent, dleaf = os.path.split(f)
        if dleaf and os.path.normpath(dparent) == parent:
            try:
                c = E.numbering_context(f)
            except Exception:                                   # noqa: BLE001
                c = None
            if c and c.get("kind") == "P":
                return f
    return default_folder


def split_wizard(app, src_sc, default_folder=None):
    """One row per component: keep / part name / next part number / folder. Split writes numbered
    parts (with their drawings and properties) and adds them - and the assembly - to the vault."""
    cli = _find_cli()
    if not cli:
        _app_log(app, "SolidCraft was not found (looked for solidcraft-cli.exe). "
                 "Set SOLIDCRAFT_CLI to its full path.", "error")
        return
    try:
        info = read_sc_info(src_sc)
    except Exception as e:                                      # noqa: BLE001
        _app_log(app, f"Could not read '{os.path.basename(src_sc)}': {e}", "error")
        return
    comps = info["components"]
    if not comps:
        _app_log(app, f"'{os.path.basename(src_sc)}' has no components to split.", "warn")
        return
    folders = _vault_folders()
    if not default_folder:
        default_folder = (app.target_folder() if hasattr(app, "target_folder") else "") or \
                         (E.PROJECT_ROOT_REL if hasattr(E, "PROJECT_ROOT_REL") else "")
    # parts belong in the project's Parts folder, even when the assembly sits in its Assemblies folder;
    # the assembly itself stays where it is
    src_folder = default_folder
    default_folder = _default_parts_folder(default_folder, folders)
    import tkinter as tk
    from tkinter import ttk, messagebox
    S = app.S
    dlg = E.ThemedDialog(app, "Split Assembly",
                         f"Split assembly  ·  {os.path.basename(src_sc)}",
                         f"{len(comps)} component(s), {info['drawings']} drawing(s). Each kept component "
                         "becomes its own part file with the next part number for its folder; its "
                         "drawings and properties travel with it.", width=760)
    gridf = ttk.Frame(dlg.body, style="Dialog.TFrame")
    gridf.pack(fill="x")
    for col, label in ((0, "Keep"), (1, "Component"), (2, "Part name"), (3, "Part number"),
                       (4, "Save in folder")):
        ttk.Label(gridf, text=label, style="CardMuted.TLabel").grid(row=0, column=col, sticky="w")
    rows = []

    def refresh_all_pn(_e=None):
        """Sequential preview: rows sharing a folder take the next numbers in order."""
        used = {}
        for row in rows:
            lbl = row["pn_lbl"]
            numbering = E.numbering_for_target(row["folder"].get(), ".sc")
            if not numbering:
                lbl.configure(text="—")
                continue
            try:
                base = str(E.peek_next_number(*numbering) or "")
            except Exception:                                   # noqa: BLE001
                base = ""
            if not base:
                lbl.configure(text="?")
                continue
            n = used.get(base, 0)
            used[base] = n + 1
            if n:
                m = re.match(r"^(.*?)(\d+)(\D*)$", base)
                if m:
                    base = f"{m.group(1)}{int(m.group(2)) + n:0{len(m.group(2))}}{m.group(3)}"
            lbl.configure(text=base)

    for i, c in enumerate(comps):
        row = i + 1
        inc = tk.BooleanVar(value=True)
        ttk.Checkbutton(gridf, variable=inc, style="Dialog.TCheckbutton").grid(row=row, column=0, pady=(S(4), 0))
        ttk.Label(gridf, text=c["name"], style="Dialog.TLabel").grid(row=row, column=1, sticky="w", pady=(S(4), 0))
        note = f"{c['occurrences']}×, {c['drawings']} drawing(s)"
        ttk.Label(gridf, text=note, style="CardMuted.TLabel").grid(row=row, column=1, sticky="w",
                                                                   padx=(S(150), 0), pady=(S(4), 0))
        name_var = tk.StringVar(value=re.sub(r"^\d+[\s_]+", "", c["name"]).strip() or c["name"])
        ttk.Entry(gridf, textvariable=name_var, width=28).grid(row=row, column=2, sticky="we",
                                                               padx=(0, S(8)), pady=(S(4), 0), ipady=S(2))
        pn_lbl = ttk.Label(gridf, text="", style="Dialog.TLabel")
        pn_lbl.grid(row=row, column=3, sticky="w", pady=(S(4), 0))
        folder_var = tk.StringVar(value=default_folder)
        fcb = ttk.Combobox(gridf, textvariable=folder_var, values=folders, width=26)
        fcb.grid(row=row, column=4, sticky="we", pady=(S(4), 0))
        fcb.bind("<<ComboboxSelected>>", refresh_all_pn)
        rows.append({"comp": c, "inc": inc, "name": name_var, "folder": folder_var, "pn_lbl": pn_lbl})
    refresh_all_pn()
    gridf.columnconfigure(4, weight=1)

    asm_inc = tk.BooleanVar(value=True)
    asm_name = tk.StringVar(value=E.clean_part_name(os.path.splitext(os.path.basename(src_sc))[0]))
    asm_folder = tk.StringVar(value=src_folder)
    foot = ttk.Frame(dlg.body, style="Dialog.TFrame")
    foot.pack(fill="x", pady=(S(14), 0))
    ttk.Checkbutton(foot, text="Also add the assembly itself to the vault:", variable=asm_inc,
                    style="Dialog.TCheckbutton").grid(row=0, column=0, columnspan=2, sticky="w")
    ttk.Entry(foot, textvariable=asm_name, width=28).grid(row=1, column=0, sticky="w", pady=(S(4), 0))
    ttk.Combobox(foot, textvariable=asm_folder, values=folders, width=24).grid(row=1, column=1,
                                                                               sticky="w", pady=(S(4), 0))

    def validate():
        for row in rows:
            if row["inc"].get():
                err = E.validate_new_name(row["name"].get().strip())
                if err:
                    messagebox.showerror("Split Assembly",
                                         f"Part name for '{row['comp']['name']}': {err}", parent=dlg)
                    return E.INVALID
                if not row["folder"].get().strip():
                    messagebox.showerror("Split Assembly",
                                         f"Choose a folder for '{row['comp']['name']}'.", parent=dlg)
                    return E.INVALID
        return {"src": src_sc, "rows": [{**row, "name": row["name"].get().strip()} for row in rows
                                        if row["inc"].get()],
                "asm": asm_inc.get(), "asm_name": asm_name.get().strip(), "asm_folder": asm_folder.get().strip()}

    dlg.validate = validate
    dlg.add_buttons("⤴  Split & Save", "Accent.TButton")
    plan = dlg.show()
    if not plan:
        return
    _run_split(app, plan, cli)


def _run_split(app, plan, cli):
    """Runs the pipeline for the wizard's plan, then adds the parts (and the assembly) to the vault."""
    import time as _time
    stamp = E.now_stamp() if hasattr(E, "now_stamp") else _time.strftime("%Y%m%d_%H%M%S")
    work = os.path.join(E.LOCAL_WORKSPACE, "_Split " + stamp)
    os.makedirs(work, exist_ok=True)
    app.root.config(cursor="watch")
    try:
        parts = []
        for row in plan["rows"]:
            numbering = E.numbering_for_target(row["folder"], ".sc")
            pn = ""
            if numbering:
                try:
                    pn = E.reserve_number(*numbering)
                except ValueError as e:
                    _app_log(app, f"Numbering failed for '{row['name']}': {e}", "error")
                    continue
            filename = f"{pn} {row['name']}" if pn else row["name"]
            m = re.match(r"(\d{2,3})_", filename)
            parts.append({"component": row["comp"]["id"], "filename": filename,
                          "description": row["name"], "revision": "A-01",
                          "project": m.group(1) if m else "",
                          "folder": row["folder"], "pn": pn})
        if not parts:
            _app_log(app, "Nothing to split.", "warn")
            return
        _app_log(app, f"Splitting '{os.path.basename(plan['src'])}' into {len(parts)} part(s)…")
        app.root.update_idletasks()
        res = split_assembly(plan["src"], parts, work, cli=cli,
                             progress=lambda msg: (_app_log(app, "   " + msg), app.root.update_idletasks()))
        ok = 0
        for r in res:
            if not r["ok"]:
                _app_log(app, f"✖  {r['filename']}: {r['error']}", "error")
                continue
            lvl, msg = E.add_files_to_vault([os.path.join(work, r["filename"] + ".scprt")],
                                            r["folder"], comment=f"Split from assembly "
                                            f"'{os.path.basename(plan['src'])}'")[0]
            if lvl == "ok":
                try:
                    E.save_metadata(r["filename"] + ".scprt", E.clean_part_name(r["filename"]),
                                    r["pn"], r["description"])
                except Exception:                               # noqa: BLE001
                    pass
                ok += 1
                _app_log(app, f"✔  {msg}" + (f"  [{r['mode']}, {r['drawings']} drawing(s)]" if r["drawings"]
                                             else f"  [{r['mode']}]"), "ok")
            else:
                _app_log(app, f"✖  {r['filename']}: {msg}", "error")
        if plan["asm"]:
            numbering = E.numbering_for_target(plan["asm_folder"], ".sc")
            name = plan["asm_name"]
            if numbering:
                try:
                    name = f"{E.reserve_number(*numbering)} {name}"
                except ValueError as e:
                    _app_log(app, f"Numbering failed for the assembly: {e}", "error")
            lvl, msg = E.add_files_to_vault([plan["src"]], plan["asm_folder"],
                                            comment="Added with split assembly")[0]
            _app_log(app, ("✔  " if lvl == "ok" else "✖  ") + msg, lvl if lvl in ("ok", "error") else "warn")
        _app_log(app, f"Split finished: {ok} of {len(parts)} part(s) added to the vault.",
                 "ok" if ok else "error")
    except Exception:                                           # noqa: BLE001
        _log_error("split assembly")
        _app_log(app, "Split failed - see the error log for details.", "error")
    finally:
        app.root.config(cursor="")
        _app_refresh(app)


def wrap_grid_menu_split(orig):
    """Adds 'Split Assembly…' to the file right-click menu for .sc assemblies."""

    def show_grid_menu(self, e):
        f = self.selected
        src = None
        if f and os.path.splitext(f)[1].lower() == ".sc":
            local = E.sandbox_path(f)
            src = local if os.path.exists(local) else (E.INDEX.files[f].path if f in E.INDEX.files else None)
            if src:
                try:
                    if not read_sc_info(src)["components"]:
                        src = None
                except Exception:                           # noqa: BLE001
                    src = None
        if not src:
            return orig(self, e)
        items = [("⚙  Split Assembly…", lambda: split_wizard(self, src, default_folder=self.target_folder()), True)]
        with _MenuHook(items):
            return orig(self, e)
    return show_grid_menu


def _app_log(app, msg, lvl=""):
    """The main window logs to the log pane; the SolidCraft panel has say()."""
    try:
        return app.log(msg, lvl)
    except AttributeError:
        return app.say(msg, lvl)


def _app_refresh(app):
    for name in ("refresh_all", "refresh_vault"):
        fn = getattr(app, name, None)
        if fn:
            fn()
            return


# =============================================================================
# Folder tree: only CAD folders, bigger open/close arrows
# =============================================================================
def visible_folders():
    """Folders the tree should show: the whole Projects and Standard Parts Library subtrees
    (even when empty), plus any folder that actually holds files, with their parent folders.
    Everything else on disk (docs, plugin, src, …) stays out of the tree."""
    try:
        keep = set()
        protected = set(getattr(E, "PROTECTED_FOLDERS", ())) | \
            {getattr(E, "LIB_NEW", "").lower()}
        for rel in E.INDEX.folders:
            if rel.split(os.sep)[0].lower() in protected:
                keep.add(rel)
        for info in E.INDEX.files.values():
            parts = [p for p in info.folder.split(os.sep) if p]
            for i in range(len(parts)):
                keep.add(os.sep.join(parts[:i + 1]))
        return keep
    except Exception:                                           # noqa: BLE001
        return None                                             # None = show everything (safe)


_ARROW_ON, _ARROW_OFF = "▾  ", "▸  "


def _tree_prefix(tree, iid):
    """Puts a big ▸/▾ in front of a folder-tree row that has children (replaces the tiny arrow)."""
    try:
        if not tree.get_children(iid):
            return
        t = tree.item(iid, "text")
        for pre in (_ARROW_ON, _ARROW_OFF):
            if t.startswith(pre):
                t = t[len(pre):]
                break
        tree.item(iid, text=(_ARROW_ON if tree.item(iid, "open") else _ARROW_OFF) + t)
    except Exception:                                           # noqa: BLE001
        pass


def _bind_tree_arrows(tree):
    """Keeps a tree's big ▸/▾ in step with expand/collapse, once per tree."""
    if getattr(tree, "_v210_arrows_bound", False):
        return
    tree._v210_arrows_bound = True

    def toggled(_e=None):
        _tree_prefix(tree, tree.focus())
    try:
        tree.bind("<<TreeviewOpen>>", lambda _e: tree.after_idle(toggled), add="+")
        tree.bind("<<TreeviewClose>>", lambda _e: tree.after_idle(toggled), add="+")
    except Exception:                                           # noqa: BLE001
        pass


def wrap_refresh_folders(orig):
    """After the tree is built, every row that can expand gets its big arrow."""

    def refresh_folders(self):
        orig(self)
        tree = self.ftree
        _bind_tree_arrows(tree)

        def fix_all(items):
            for iid in items:
                _tree_prefix(tree, iid)
                fix_all(tree.get_children(iid))
        fix_all(tree.get_children(""))
    return refresh_folders


def after_apply_theme(self):
    """Folder tree and parts grid: hide the built-in (tiny) disclosure arrow;
    the big text arrows replace it."""
    try:
        layout = [
            ("Treeitem.padding", {"sticky": "nswe", "children": [
                ("Treeitem.image", {"side": "left", "sticky": ""}),
                ("Treeitem.text", {"side": "left", "sticky": ""})]}),
            ("Treeview.separator", {"sticky": "nswe"})]
        self.style.layout("Folder.Treeview", layout)
        self.style.layout("Grid.Treeview", layout)          # inherits everything else from Treeview
        self.grid.configure(style="Grid.Treeview")
    except Exception:                                           # noqa: BLE001
        _log_error("disclosure arrows")


# =============================================================================
# Auto-fit grid columns
# =============================================================================
def _grid_items(g):
    stack, out = list(g.get_children("")), []
    while stack:
        iid = stack.pop()
        out.append(iid)
        stack.extend(g.get_children(iid))
    return out


def after_refresh_grid(self):
    """Every column ends up as wide as its widest visible value (headings included),
    and rows that can expand get their big arrow."""
    try:
        import tkinter.font as tkfont
        g = self.grid
        S = self.S
        fval = tkfont.Font(font=self.style.lookup("Treeview", "font") or "TkDefaultFont")
        fhead_a = tkfont.Font(font=self.style.lookup("Treeview.Heading", "font") or "TkHeadingFont")
        fhead_b = tkfont.Font(font="TkHeadingFont")

        def hwidth(text):
            return max(fhead_a.measure(str(text)), fhead_b.measure(str(text)))
        for cid in g["columns"]:
            if cid == "#0":
                continue
            w = hwidth(g.heading(cid, "text") or "") + S(44)
            for iid in _grid_items(g):
                w = max(w, fval.measure(str(g.set(iid, cid))) + S(32))
            width = min(w, S(420))
            g.column(cid, width=width, minwidth=min(w, width))
        # the arrow + icon in the lead column needs a little more room than the stock 54
        lead = max(int(g.column("#0", "width") or 0), S(64))
        g.column("#0", width=lead, minwidth=lead)
        _bind_tree_arrows(g)
        for iid in _grid_items(g):
            _tree_prefix(g, iid)
    except Exception:                                           # noqa: BLE001
        _log_error("auto-fit columns")


def action_split_assembly(self):
    """Toolbar button in the main window: split the selected assembly into numbered parts."""
    f = self.selected
    if not f or os.path.splitext(f)[1].lower() != ".sc":
        self.log("Select an assembly (.sc) file to split.", "warn")
        return
    local = E.sandbox_path(f)
    src = local if os.path.exists(local) else (E.INDEX.files[f].path if f in E.INDEX.files else None)
    if not src:
        self.log(f"Could not find '{f}' on disk.", "error")
        return
    default_folder = E.INDEX.files[f].folder if f in E.INDEX.files else self.target_folder()
    split_wizard(self, src, default_folder=default_folder)



# =============================================================================
# Column chooser - right-click a column heading to show or hide columns
# =============================================================================
CHOOSER_SETTING = "grid_hidden_cols"


def _hidden_cols():
    try:
        raw = E.get_setting(CHOOSER_SETTING, "") or ""
    except Exception:                                           # noqa: BLE001
        raw = ""
    return {s.strip() for s in raw.split(",") if s.strip()}


def _set_hidden_cols(hidden):
    try:
        E.set_setting(CHOOSER_SETTING, ",".join(sorted(hidden)))
    except Exception:                                           # noqa: BLE001
        pass


def apply_displaycolumns(self):
    """Puts the saved show/hide choice into effect (a hidden column keeps its data, just isn't shown)."""
    try:
        if not hasattr(self, "grid"):
            return
        cols = [c[0] for c in getattr(self, "GRID_COLS", ())]
        if not cols:
            return
        hidden = _hidden_cols()
        shown = [c for c in cols if c not in hidden] or cols    # never leave the list empty
        self.grid.configure(displaycolumns=shown)
    except Exception:                                           # noqa: BLE001
        _log_error("column chooser")


def wrap_grid_menu_chooser(orig):
    """Right-click on a column heading opens the show/hide menu; anywhere else the usual file menu."""

    def show_grid_menu(self, e):
        try:
            if self.grid.identify_region(e.x, e.y) == "heading":
                _column_chooser(self, e)
                return
        except Exception:                                       # noqa: BLE001
            pass
        return orig(self, e)
    return show_grid_menu


def _column_chooser(self, e):
    import tkinter as tk
    m = tk.Menu(self.root, tearoff=0, **self.menu_colors())
    hidden = _hidden_cols()
    m.add_command(label="Show / hide columns:", state="disabled")
    m.add_separator()
    for key, label, _w in getattr(self, "GRID_COLS", ()):
        v = tk.BooleanVar(value=key not in hidden)

        def flip(k=key):
            h = _hidden_cols()
            if k in h:
                h.discard(k)
            else:
                visible = [c[0] for c in getattr(self, "GRID_COLS", ()) if c[0] not in h]
                if len(visible) <= 1:
                    self.log("Keep at least one column visible.", "warn")
                    return
                h.add(k)
            _set_hidden_cols(h)
            apply_displaycolumns(self)
        m.add_checkbutton(label=label, variable=v, command=flip)
    try:
        m.tk_popup(e.x_root, e.y_root)
    finally:
        try:
            m.grab_release()
        except Exception:                                       # noqa: BLE001
            pass
