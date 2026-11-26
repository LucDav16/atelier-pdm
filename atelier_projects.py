"""
Atelier PDM 2.10.0 - project versions (atelier_projects.py)
===========================================================

OPTIONAL (Automation & projects > "Enable project versions"; off by default). Atelier keeps its per-file
revisions exactly as before. This adds a history for a whole PROJECT folder above them:

    Project 01_Machine Assembly
        Version A   Base Plate A-01, Drive Shaft A-01
        Version B   + Bearing Housing
        Version C   Drive Shaft removed, Motor Mount added
        Version D   restored from A

* A version is a snapshot of the project's files at that moment: which files, and their exact contents and part
  revisions. It captures what is CHECKED IN - unsaved work in someone's working folder isn't in it.
* Part and drawing revisions stay independent. Creating a project version doesn't change any part revision, and
  you can revise a part without making a project version.
* Contents are stored once, by content hash, in <vault>\\_Snapshots\\objects, so a file that didn't change between
  versions costs no extra space. With vault encryption on, stored files stay encrypted.
* What goes in a version is chosen in Automation & projects: model files always; drawings, imported and other
  files, and manufacturing files (STEP / STL / PDF derivatives, NC programs, CAM setups) by tick box.
* Open version: unpacks a read-only copy into your working folder (_Projects\\<project> <version>) to look at.
* Restore version (administrators): brings an earlier version back as the latest. Nothing is thrown away:
    - a safety version of the current state is created first,
    - every file it replaces is archived in _History,
    - files checked out by someone, or frozen by the release workflow, are skipped and listed,
    - the result is saved as a NEW version ("Restored from B"), so A, B, C all remain.
* Automatic versions (optional): after check-ins, at most once every N minutes per project.
* Branches (optional, experimental): an alternative line of development, e.g. "Rework" starting from Main C.
  Starting or switching a branch restores that version into the project and records new versions on the branch.
  There is no merging.

Tables (created on first use): project_versions, project_state, snapshot_hashes.
"""
import json
import os
import re
import shutil
import stat
import sys
import time

import atelier_common as C

E = None
ORIG = {}
_TABLES = {"ok": False}
_SUPPRESS = {"n": 0}                    # >0 while a restore is running: its own changes don't start auto versions
SKIP_DIRS = {"_replaced", "_history"}
SKIP_SUFFIX = (".partial", ".tmp", ".enc-tmp", ".lnk")
SKIP_NAMES = {"thumbs.db", ".ds_store", "desktop.ini"}
CAM_DIRS = {"nc programs", "cam setups"}
DERIVED_SUFFIX = {".stl", ".step", ".stp", ".iges", ".igs", ".pdf", ".dxf", ".svg", ".obj", ".png", ".jpg"}
IMPORT_SUFFIX = {".step", ".stp", ".iges", ".igs", ".stl", ".obj", ".dxf", ".svg", ".pdf"}
CATEGORY_LABEL = {"model": "part / assembly", "drawing": "drawing", "import": "imported", "other": "other",
                  "derived": "manufacturing", "cam": "manufacturing"}


def attach(module):
    global E
    E = module


# ---------------------------------------------------------------------------- basics
def enabled():
    return C.flag("proj_enabled")


def norm_project(rel):
    return os.path.normpath(rel).replace("\\", "/") if rel else ""


def project_abs(project):
    return os.path.join(E.VAULT_DIR, *project.split("/"))


def project_label(project):
    return project.split("/")[-1]


def objects_dir():
    return os.path.join(E.VAULT_DIR, "_Snapshots", "objects")


def object_path(h):
    return os.path.join(objects_dir(), h[:2], h)


def ensure_tables():
    if _TABLES["ok"]:
        return
    with E.db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS project_versions (
                        id INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT, branch TEXT DEFAULT 'Main',
                        version TEXT, parent_id INTEGER, kind TEXT, label TEXT, note TEXT, created TEXT,
                        created_by TEXT, file_count INTEGER, total_bytes INTEGER, manifest TEXT,
                        UNIQUE(project, branch, version))""")
        c.execute("CREATE INDEX IF NOT EXISTS idx_pv_project ON project_versions(project, branch)")
        c.execute("""CREATE TABLE IF NOT EXISTS project_state (
                        project TEXT PRIMARY KEY, branch TEXT DEFAULT 'Main', last_auto REAL DEFAULT 0)""")
        c.execute("""CREATE TABLE IF NOT EXISTS snapshot_hashes (
                        path TEXT PRIMARY KEY, mtime REAL, size INTEGER, hash TEXT)""")
    _TABLES["ok"] = True


def project_of_folder(folder):
    if not folder:
        return None
    ctx = E.numbering_context(folder)
    return norm_project(ctx["project"]) if ctx else None


def project_of(name):
    info = E.INDEX.files.get(name)
    folder = info.folder if info else (E.get_record(name) or {}).get("folder_path")
    return project_of_folder(folder)


def display(v):
    """'B' on the main line, 'Rework-B' on a branch."""
    return v["version"] if (v.get("branch") or "Main") == "Main" else f"{v['branch']}-{v['version']}"


def current_branch(project):
    ensure_tables()
    with E.db() as c:
        r = c.execute("SELECT branch FROM project_state WHERE project=?", (project,)).fetchone()
    return (r[0] if r and r[0] else "Main") if C.flag("proj_branches") else "Main"


def _set_branch(project, branch):
    ensure_tables()
    with E.db() as c:
        c.execute("INSERT OR IGNORE INTO project_state (project, branch, last_auto) VALUES (?, ?, 0)",
                  (project, branch))
        c.execute("UPDATE project_state SET branch=? WHERE project=?", (branch, project))


# ---------------------------------------------------------------------------- what is in a project
def categorize(rel_path, name, folder_stems):
    parts = [p.lower() for p in rel_path.split("/")[:-1]]
    if any(p in CAM_DIRS for p in parts):
        return "cam"
    ext = os.path.splitext(name)[1].lower()
    if ext in E.CAD_MODEL_EXTS:
        return "model"
    if ext in getattr(E, "CAD_DRAWING_EXTS", {".scdwg", ".drw"}):
        return "drawing"
    stem = os.path.splitext(name)[0].lower()
    if ext in DERIVED_SUFFIX and stem in folder_stems:
        return "derived"
    if ext in IMPORT_SUFFIX:
        return "import"
    return "other"


def included(cat):
    if cat == "model":
        return True
    if cat == "drawing":
        return C.flag("proj_drawings")
    if cat in ("import", "other"):
        return C.flag("proj_imports")
    return C.flag("proj_manufacturing")


def scan(project, all_categories=False):
    """Files of a project on disk: [{'path','abs','name','cat','size','mtime'}], sorted by path."""
    root = project_abs(project)
    found = []
    for dirpath, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d.lower() not in SKIP_DIRS]
        rel_dir = os.path.relpath(dirpath, root).replace("\\", "/")
        stems = {os.path.splitext(n)[0].lower() for n in names
                 if os.path.splitext(n)[1].lower() in E.CAD_MODEL_EXTS
                 or os.path.splitext(n)[1].lower() in getattr(E, "CAD_DRAWING_EXTS", {".scdwg", ".drw"})}
        for n in names:
            low = n.lower()
            if low in SKIP_NAMES or low.endswith(SKIP_SUFFIX) or n.startswith("~$"):
                continue
            rel = n if rel_dir == "." else f"{rel_dir}/{n}"
            cat = categorize(rel, n, stems)
            if not all_categories and not included(cat):
                continue
            p = os.path.join(dirpath, n)
            try:
                st = os.stat(p)
            except OSError:
                continue
            found.append({"path": rel, "abs": p, "name": n, "cat": cat, "size": st.st_size, "mtime": st.st_mtime})
    found.sort(key=lambda f: f["path"].lower())
    return found


def _hashes(files):
    """Plain-content hash of each file; unchanged files (same size and date) come from a cache."""
    ensure_tables()
    keyed = {os.path.relpath(f["abs"], E.VAULT_DIR).replace("\\", "/"): f for f in files}
    with E.db() as c:
        cache = {r[0]: (r[1], r[2], r[3]) for r in c.execute("SELECT path, mtime, size, hash FROM snapshot_hashes")}
    fresh = []
    for key, f in keyed.items():
        hit = cache.get(key)
        if hit and abs(hit[0] - f["mtime"]) < 1e-3 and hit[1] == f["size"]:
            f["hash"] = hit[2]
        else:
            f["hash"] = E.get_file_hash(f["abs"])
            fresh.append((key, f["mtime"], f["size"], f["hash"]))
    if fresh:
        with E.db() as c:
            c.executemany("INSERT OR REPLACE INTO snapshot_hashes (path, mtime, size, hash) VALUES (?,?,?,?)", fresh)
    return files


def _store(f):
    dst = object_path(f["hash"])
    if os.path.isfile(dst):
        return
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + ".partial"
    shutil.copy2(f["abs"], tmp)                     # raw copy: stays encrypted if the vault is encrypted
    os.replace(tmp, dst)


def _state_label(name):
    fl = sys.modules.get("atelier_flow")
    try:
        if fl is not None and hasattr(fl, "state_key"):
            return str(fl.state_key(name))
    except Exception:                                           # noqa: BLE001
        pass
    return ""


def build_manifest(project, store=True):
    files = _hashes(scan(project))
    try:
        E.INDEX.reload_records()
    except Exception:                                           # noqa: BLE001
        pass
    recs = E.INDEX.records
    out, total = [], 0
    for f in files:
        if store:
            _store(f)
        r = recs.get(f["name"]) or {}
        out.append({"path": f["path"], "name": f["name"], "cat": f["cat"], "size": f["size"], "hash": f["hash"],
                    "rev": r.get("revision") or "", "part_name": r.get("part_name") or "",
                    "part_number": r.get("part_number") or "", "description": r.get("description") or "",
                    "state": _state_label(f["name"]) if f["cat"] == "model" else ""})
        total += f["size"]
    return {"project": project, "created": time.strftime("%Y-%m-%d %H:%M:%S"),
            "options": {"drawings": C.flag("proj_drawings"), "imports": C.flag("proj_imports"),
                        "manufacturing": C.flag("proj_manufacturing")},
            "files": out}, total


def _same(a, b):
    ka = {f["path"]: (f["hash"], f["rev"]) for f in a["files"]}
    kb = {f["path"]: (f["hash"], f["rev"]) for f in b["files"]}
    return ka == kb


# ---------------------------------------------------------------------------- reading versions
def _row(r, with_manifest=False):
    v = {"id": r["id"], "project": r["project"], "branch": r["branch"] or "Main", "version": r["version"],
         "parent_id": r["parent_id"], "kind": r["kind"] or "manual", "label": r["label"] or "", "note": r["note"] or "",
         "created": r["created"], "created_by": r["created_by"] or "", "file_count": r["file_count"] or 0,
         "total_bytes": r["total_bytes"] or 0}
    if with_manifest:
        v["manifest"] = json.loads(r["manifest"] or "{}")
    return v


def list_versions(project, branch=None):
    ensure_tables()
    cols = ("id, project, branch, version, parent_id, kind, label, note, created, created_by, file_count, "
            "total_bytes")
    with E.db() as c:
        if branch:
            rows = c.execute(f"SELECT {cols} FROM project_versions WHERE project=? AND branch=? ORDER BY id DESC",
                             (project, branch)).fetchall()
        else:
            rows = c.execute(f"SELECT {cols} FROM project_versions WHERE project=? ORDER BY id DESC",
                             (project,)).fetchall()
    return [_row(r) for r in rows]


def get_version(vid):
    ensure_tables()
    with E.db() as c:
        r = c.execute("SELECT * FROM project_versions WHERE id=?", (vid,)).fetchone()
    return _row(r, True) if r else None


def latest(project, branch):
    vs = list_versions(project, branch)
    return vs[0] if vs else None


def branches(project):
    ensure_tables()
    with E.db() as c:
        rows = c.execute("SELECT DISTINCT branch FROM project_versions WHERE project=?", (project,)).fetchall()
    names = sorted({(r[0] or "Main") for r in rows} | {"Main"}, key=lambda s: (s != "Main", s.lower()))
    return names


def diff(a, b):
    """Changes from manifest a to manifest b: (added, removed, changed) lists of paths."""
    fa = {f["path"]: f for f in (a or {}).get("files", [])}
    fb = {f["path"]: f for f in b.get("files", [])}
    added = sorted(set(fb) - set(fa), key=str.lower)
    removed = sorted(set(fa) - set(fb), key=str.lower)
    changed = sorted((p for p in set(fa) & set(fb) if fa[p]["hash"] != fb[p]["hash"] or fa[p]["rev"] != fb[p]["rev"]),
                     key=str.lower)
    return added, removed, changed


def storage_bytes():
    total = 0
    for root, _d, names in os.walk(objects_dir()):
        for n in names:
            try:
                total += os.path.getsize(os.path.join(root, n))
            except OSError:
                pass
    return total


# ---------------------------------------------------------------------------- creating versions
def create_version(project, note="", kind="manual", force=False, user=None, branch=None, parent_id=None,
                   label=""):
    """Snapshots the project. Returns (level, message, version id or None)."""
    ensure_tables()
    if not project or not os.path.isdir(project_abs(project)):
        return "error", "That project folder can't be found.", None
    manifest, total = build_manifest(project)
    if not manifest["files"]:
        return "info", "There are no files in this project to put in a version.", None
    blob = json.dumps(manifest, separators=(",", ":"))
    user = user or getattr(E, "USER_NAME", "")
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    with E.db() as c:
        c.execute("BEGIN IMMEDIATE")
        r = c.execute("SELECT branch FROM project_state WHERE project=?", (project,)).fetchone()
        br = branch or ((r[0] if r and r[0] else "Main") if C.flag("proj_branches") else "Main")
        last = c.execute("SELECT id, version, branch, manifest FROM project_versions WHERE project=? AND branch=? "
                         "ORDER BY id DESC LIMIT 1", (project, br)).fetchone()
        if last and not force and _same(json.loads(last["manifest"] or "{}") or {"files": []}, manifest):
            return "info", f"No changes since version {display(dict(last))}.", last["id"]
        n = c.execute("SELECT COUNT(*) FROM project_versions WHERE project=? AND branch=?", (project, br)).fetchone()[0]
        version = C.letters(n + 1)
        c.execute("INSERT INTO project_versions (project, branch, version, parent_id, kind, label, note, "
                  "created, created_by, file_count, total_bytes, manifest) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                  (project, br, version, parent_id if parent_id is not None else (last["id"] if last else None),
                   kind, label, note, stamp, user, len(manifest["files"]), total, blob))
        vid = c.execute("SELECT id FROM project_versions WHERE project=? AND branch=? AND version=?",
                        (project, br, version)).fetchone()[0]          # (no lastrowid: server mode relays SQL only)
    shown = display({"branch": br, "version": version})
    try:
        E.log_audit(f"[project] {project_label(project)}", "Project Version Created", shown,
                    f"{kind}: {note}" if note else kind)
    except Exception:                                           # noqa: BLE001
        pass
    return "ok", f"Project version {shown} created for {project_label(project)} ({len(manifest['files'])} files).", vid


# ---------------------------------------------------------------------------- automatic versions
def claim_auto(project, minutes):
    ensure_tables()
    now = time.time()
    with E.db() as c:
        c.execute("BEGIN IMMEDIATE")
        r = c.execute("SELECT last_auto FROM project_state WHERE project=?", (project,)).fetchone()
        if r and r[0] and now - float(r[0]) < minutes * 60:
            return False
        if r is None:
            c.execute("INSERT INTO project_state (project, branch, last_auto) VALUES (?, 'Main', ?)", (project, now))
        else:
            c.execute("UPDATE project_state SET last_auto=? WHERE project=?", (now, project))
    return True


def touched(project, what=""):
    """A file in the project changed: make an automatic version if that's switched on and due."""
    if not project or _SUPPRESS["n"] or not enabled() or not C.flag("proj_auto"):
        return False
    if not claim_auto(project, C.number("proj_auto_minutes", 60, 5, 1440)):
        return False
    C.run_bg(lambda: create_version(project, f"Automatic: {what}" if what else "Automatic", "auto")[:2],
             name="project version")
    return True


def _project_for_call(fn_name, args):
    if not args:
        return None
    if fn_name == "add_files_to_vault":
        return project_of_folder(args[1]) if len(args) > 1 else None
    return project_of(args[0])


def _call_ok(res):
    if isinstance(res, tuple) and res and isinstance(res[0], str):
        return res[0] == "ok"
    try:
        return any(x[0] == "ok" for x in res)
    except TypeError:
        return False


def _wrap_touch(fn_name):
    orig = getattr(E, fn_name, None)
    if orig is None or ORIG.get("wrapped_" + fn_name):
        return
    ORIG["wrapped_" + fn_name] = True

    def wrapper(*a, **k):
        before = None
        if fn_name == "delete_component":                       # the file is gone afterwards: ask first
            try:
                before = _project_for_call(fn_name, a)
            except Exception:                                   # noqa: BLE001
                before = None
        res = orig(*a, **k)
        try:
            if _call_ok(res):
                what = f"{fn_name.replace('_', ' ')} {a[0]}" if (a and isinstance(a[0], str)) else fn_name
                touched(before or _project_for_call(fn_name, a), what)
        except Exception:                                       # noqa: BLE001 - never disturb the real action
            C.log_error("automatic project version")
        return res
    setattr(E, fn_name, wrapper)


# ---------------------------------------------------------------------------- opening a version
def _vault_to_plain(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    copier = getattr(E, "vault_copy", None)
    (copier or shutil.copy2)(src, dst)


def export_version(vid):
    """Unpacks a version read-only into the working folder. Returns (level, message, folder)."""
    v = get_version(vid)
    if not v:
        return "error", "That version no longer exists.", None
    mf = v["manifest"]
    dest = os.path.join(E.LOCAL_WORKSPACE, "_Projects", f"{project_label(v['project'])} {display(v)}")
    if os.path.isdir(dest):
        _rmtree_force(dest)
    missing = []
    for f in mf["files"]:
        src = object_path(f["hash"])
        if not os.path.isfile(src):
            missing.append(f["path"])
            continue
        out = os.path.join(dest, *f["path"].split("/"))
        _vault_to_plain(src, out)
        try:
            os.chmod(out, stat.S_IREAD)
        except OSError:
            pass
    msg = f"Version {display(v)} of {project_label(v['project'])} unpacked read-only."
    if missing:
        msg += f" {len(missing)} file(s) couldn't be unpacked because their stored copy is missing."
    return ("warn" if missing else "ok"), msg, dest


def _rmtree_force(path):
    def onerror(func, p, _exc):
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except OSError:
            pass
    shutil.rmtree(path, onerror=onerror)


# ---------------------------------------------------------------------------- restoring
def frozen_reason(name):
    fl = sys.modules.get("atelier_flow")
    try:
        if fl is not None and hasattr(fl, "editable") and not fl.editable(name):
            return str(fl.state_key(name))
    except Exception:                                           # noqa: BLE001
        pass
    return ""


def _regen_after_restore(names):
    ex = sys.modules.get("atelier_exports")
    if not ex or not names:
        return
    want_step, want_stl = C.flag("auto_step"), C.flag("auto_stl")
    todo = [n for n in names if ex.is_model(n) and ex.eligible(n)[0]]
    if todo and (want_step or want_stl):
        C.run_bg(ex.regenerate_job, todo, want_step, want_stl, name="refresh STEP/STL after restore")


def restore_version(vid, remove_extra=False, include_frozen=False, snapshot_after=True, label="", branch=None):
    """Makes version vid the latest state of its project. Returns a report dict (see 'summary')."""
    _SUPPRESS["n"] += 1
    try:
        return _restore(vid, remove_extra, include_frozen, snapshot_after, label, branch)
    finally:
        _SUPPRESS["n"] -= 1


def _restore(vid, remove_extra, include_frozen, snapshot_after, label, branch):
    v = get_version(vid)
    rep = {"ok": False, "restored": [], "recreated": [], "unchanged": 0, "skipped": [], "missing_objects": [],
           "extras": [], "removed": [], "new_version": None, "message": ""}
    if not v:
        rep["message"] = "That version no longer exists."
        return rep
    project, mf = v["project"], v["manifest"]
    missing = [f["path"] for f in mf["files"] if not os.path.isfile(object_path(f["hash"]))]
    if missing:
        rep["missing_objects"] = missing
        rep["message"] = (f"Version {display(v)} can't be restored: {len(missing)} stored file(s) are missing from "
                          f"_Snapshots (first: {missing[0]}). Nothing was changed.")
        return rep
    E.INDEX.refresh()
    recs = E.INDEX.records
    lvl, msg, _safety_id = create_version(project, f"Before restoring {display(v)}", "safety")
    if lvl == "error":
        rep["message"] = f"Couldn't make a safety version first, so nothing was changed: {msg}"
        return rep
    root = project_abs(project)
    meta = []
    in_manifest = set()
    now = E.now_ts() if hasattr(E, "now_ts") else time.strftime("%Y-%m-%d %H:%M:%S")
    for f in mf["files"]:
        in_manifest.add(f["path"])
        dest = os.path.join(root, *f["path"].split("/"))
        name = f["name"]
        exists = os.path.isfile(dest)
        rec = recs.get(name) or {}
        lock = rec.get("locked_by")
        if exists and E.get_file_hash(dest) == f["hash"]:
            rep["unchanged"] += 1
            if not lock and f["cat"] in ("model", "drawing"):
                meta.append((f, now))
            continue
        if lock:
            rep["skipped"].append((name, f"checked out by {lock}"))
            continue
        if exists and not include_frozen:
            why = frozen_reason(name)
            if why:
                rep["skipped"].append((name, f"{why} - not changed"))
                continue
        try:
            if exists:
                E.archive_to_history(dest, name, rec.get("revision") or "A-01")
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            tmp = dest + ".partial"
            shutil.copy2(object_path(f["hash"]), tmp)
            os.replace(tmp, dest)
        except OSError as e:
            rep["skipped"].append((name, f"couldn't be written ({e.strerror or e})"))
            continue
        (rep["restored"] if exists else rep["recreated"]).append(name)
        if f["cat"] in ("model", "drawing"):
            meta.append((f, now))
    E.INDEX.refresh()
    with E.db() as c:
        for f, stamp in meta:
            c.execute("UPDATE files SET revision=COALESCE(NULLIF(?, ''), revision), hash=?, last_updated=?, "
                      "part_name=?, part_number=?, description=? WHERE filename=?",
                      (f["rev"], f["hash"], stamp, f["part_name"], f["part_number"], f["description"], f["name"]))
    cur_files = scan(project, all_categories=True)
    rep["extras"] = [x["path"] for x in cur_files if x["path"] not in in_manifest and included(x["cat"])]
    if remove_extra:
        for p in list(rep["extras"]):
            name = os.path.basename(p)
            if name in E.INDEX.files:
                r = E.delete_component(name)
                if r[0] == "ok":
                    rep["removed"].append(p)
                    rep["extras"].remove(p)
        E.INDEX.refresh()
    _regen_after_restore(rep["restored"] + rep["recreated"])
    try:
        E.log_audit(f"[project] {project_label(project)}", "Project Version Restored", display(v),
                    f"{len(rep['restored'])} replaced, {len(rep['recreated'])} recreated, "
                    f"{len(rep['skipped'])} skipped, {len(rep['removed'])} removed")
    except Exception:                                           # noqa: BLE001
        pass
    if snapshot_after:
        lvl, msg, new_id = create_version(project, label or f"Restored from {display(v)}", "restore", force=True,
                                          parent_id=vid, branch=branch)
        rep["new_version"] = get_version(new_id)["version"] if new_id else None
        rep["new_version_id"] = new_id
    rep["ok"] = True
    rep["message"] = summary(rep, v)
    return rep


def summary(rep, v):
    bits = [f"Version {display(v)} restored: {len(rep['restored'])} file(s) replaced"]
    if rep["recreated"]:
        bits.append(f"{len(rep['recreated'])} brought back")
    if rep["unchanged"]:
        bits.append(f"{rep['unchanged']} already matched")
    text = ", ".join(bits) + "."
    if rep["skipped"]:
        text += f" {len(rep['skipped'])} skipped (checked out or frozen): " + \
            "; ".join(f"{n} ({why})" for n, why in rep["skipped"][:3]) + ("…" if len(rep["skipped"]) > 3 else ".")
    if rep["extras"]:
        text += f" {len(rep['extras'])} file(s) that weren't in that version were left in place."
    if rep["removed"]:
        text += f" {len(rep['removed'])} moved to _History\\_Deleted."
    if rep["new_version"]:
        text += f" Saved as new version {rep['new_version']}; the earlier versions are all still there."
    return text


# ---------------------------------------------------------------------------- branches
_BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,29}$")


def check_branch_name(project, name):
    name = (name or "").strip()
    if not _BRANCH_RE.match(name):
        return "Use 1-30 letters, numbers, spaces, dots, dashes or underscores."
    if name.lower() in {b.lower() for b in branches(project)}:
        return f"There's already a branch called '{name}'."
    return None


def start_branch(vid, name, **opts):
    """New branch starting from version vid. Returns the restore report (new_version is the branch's A)."""
    v = get_version(vid)
    if not v:
        return {"ok": False, "message": "That version no longer exists."}
    problem = check_branch_name(v["project"], name)
    if problem:
        return {"ok": False, "message": problem}
    rep = restore_version(vid, snapshot_after=False, **opts)
    if not rep["ok"]:
        return rep
    _set_branch(v["project"], name.strip())
    lvl, msg, new_id = create_version(v["project"], f"Branch '{name.strip()}' started from {display(v)}", "branch",
                                      force=True, parent_id=vid, branch=name.strip())
    rep["new_version"] = get_version(new_id)["version"] if new_id else None
    rep["new_version_id"] = new_id
    rep["message"] = f"Branch '{name.strip()}' started from {display(v)}. " + rep["message"]
    return rep


def switch_branch(project, name, **opts):
    """Leaves the current branch (saving its state first) and restores the latest version of another."""
    cur = current_branch(project)
    if name == cur:
        return {"ok": True, "message": f"You're already on '{name}'."}
    target = latest(project, name)
    if not target:
        return {"ok": False, "message": f"The branch '{name}' has no versions yet."}
    lvl, msg, _ = create_version(project, f"Before switching to {name}", "safety", branch=cur)
    rep = restore_version(target["id"], snapshot_after=False, **opts)
    if rep["ok"]:
        _set_branch(project, name)
        rep["message"] = f"Switched to '{name}' (version {display(target)}). " + rep["message"]
    return rep


# ---------------------------------------------------------------------------- install
def install(module):
    global E
    E = module
    attach(module)
    if ORIG.get("installed"):
        return
    ORIG["installed"] = True
    try:
        module.SKIP_DIRS.add("_Snapshots")
    except AttributeError:
        pass
    for fn in ("check_in", "up_issue", "delete_component", "add_files_to_vault"):
        _wrap_touch(fn)
