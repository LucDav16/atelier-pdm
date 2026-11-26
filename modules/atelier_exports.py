"""
Atelier PDM 2.10.0 - automatic STEP and STL for parts (atelier_exports.py)
==========================================================================

When a PART is checked in, Atelier now also keeps a neutral STEP file (and the STL it already made for the 3D
preview) next to it in the vault:

    01_0001 Base Plate.sc        the CAD file
    01_0001 Base Plate.step      new - a neutral copy, for CAM, suppliers and long-term archive
    01_0001 Base Plate.stl       the preview mesh

* Parts only by default; assemblies can be switched on. A file counts as an assembly if its number is an
  assembly number, or if it refers to other CAD model files.
* SolidCraft and FreeCAD files are converted by their command-line tools, in the background, so check-in is not
  held up. PhysCAD has no command-line export: if you export <part>.step into your working folder before
  checking in, that file is saved with the part (the same way an STL exported from PhysCAD already is).
* If the geometry hasn't changed since the last STEP (same file contents), nothing is regenerated.
* The previous STEP is kept in _History before it is replaced (switch off in Automation settings).
* If making the STEP fails, the check-in still succeeds; you get a warning and can retry from the right-click
  menu (Regenerate STEP / STL).
* With vault encryption on, the STEP is encrypted like every other vault file.

The vault copy is named after the part (same stem), so it travels with the part when it is renamed, moved or
deleted. "Export STEP & PDF" still produces the pattern-named copy for suppliers in Manufacturing_Output.

Settings (Automation & projects): auto_step, auto_stl, auto_include_asm, auto_regen_changed,
auto_keep_step_history.
"""
import os
import shutil
import tempfile
import threading
import time

import atelier_common as C

E = None
ORIG = {}
_TLS = threading.local()
_LOCKS = {}
_LOCKS_GUARD = threading.Lock()
_TABLE = {"ok": False}


def attach(module):
    global E
    E = module


# ---------------------------------------------------------------------------- state table
def ensure_table():
    if _TABLE["ok"]:
        return
    with E.db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS export_state (
                        filename TEXT PRIMARY KEY, src_hash TEXT, step_at TEXT, step_by TEXT)""")
    _TABLE["ok"] = True


def _state(name):
    ensure_table()
    with E.db() as c:
        r = c.execute("SELECT src_hash, step_at FROM export_state WHERE filename=?", (name,)).fetchone()
    return {"src_hash": r[0], "step_at": r[1]} if r else None


def _save_state(name, src_hash):
    ensure_table()
    with E.db() as c:
        c.execute("INSERT OR REPLACE INTO export_state (filename, src_hash, step_at, step_by) VALUES (?,?,?,?)",
                  (name, src_hash, time.strftime("%Y-%m-%d %H:%M:%S"), getattr(E, "USER_NAME", "")))


def move_state(old, new):
    """Keeps the record when a part is renamed."""
    try:
        ensure_table()
        with E.db() as c:
            c.execute("UPDATE export_state SET filename=? WHERE filename=?", (new, old))
    except Exception:                                           # noqa: BLE001
        pass


# ---------------------------------------------------------------------------- what counts
def vault_path(name):
    info = E.INDEX.files.get(name)
    if info:
        return info.path
    rec = E.get_record(name) or {}
    return os.path.join(E.folder_abs(rec.get("folder_path") or ""), name)


def is_model(name):
    return os.path.splitext(name)[1].lower() in E.CAD_MODEL_EXTS


def is_assembly(name, path=None):
    pp = E.parse_pn(os.path.splitext(name)[0])
    if pp and pp[1] == "A":
        return True
    try:
        for dep in E.get_dependencies(path or vault_path(name)):
            if dep != name and os.path.splitext(dep)[1].lower() in E.CAD_MODEL_EXTS:
                return True
    except Exception:                                           # noqa: BLE001 - unreadable: treat as a part
        pass
    return False


def eligible(name):
    """(True, '') or (False, reason)."""
    if not is_model(name):
        return False, "not a CAD part or assembly"
    path = vault_path(name)
    if E.is_library_path(path):
        return False, "Standard Parts Library files aren't changed"
    if not C.flag("auto_include_asm") and is_assembly(name, path):
        return False, "assemblies are switched off in Automation settings"
    return True, ""


def converter_problem(name):
    """Why a STEP can't be made automatically for this file type, or '' if it can."""
    if E.can_convert(name, "step"):
        return ""
    app = E.cad_app_of(name)
    if not app:
        return "unsupported file type"
    info = E.CAD_APPS.get(app, {})
    label = info.get("label", app)
    if not info.get("converter"):
        return f"{label} has no command-line export - save a STEP with the same name next to the part"
    try:
        ok, why = E.converter_status(app)
        return why if not ok else ""
    except Exception:                                           # noqa: BLE001
        return f"{label}'s converter isn't available"


# ---------------------------------------------------------------------------- making the STEP
def _lock_for(name):
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(name, threading.Lock())


def _copier():
    return getattr(E, "vault_copy", None) or shutil.copy2


def _tmp_dir():
    base = os.path.join(E.LOCAL_WORKSPACE, "_tmp")
    os.makedirs(base, exist_ok=True)
    return tempfile.mkdtemp(prefix="derive_", dir=base)


def _looks_like_step(path):
    try:
        with open(path, "rb") as f:
            head = f.read(4096)
        return b"ISO-10303" in head
    except OSError:
        return False


def make_step(name, force=False):
    """Creates <part>.step in the vault from the checked-in file. Returns (level, message)."""
    path = vault_path(name)
    if not os.path.isfile(path):
        return "error", f"'{name}' isn't in the vault, so no STEP was made."
    problem = converter_problem(name)
    if problem:
        return "warn", f"STEP not created for '{name}': {problem}."
    dst = os.path.splitext(path)[0] + ".step"
    with _lock_for(name):
        src_hash = E.get_file_hash(path)
        st = _state(name)
        if not force and C.flag("auto_regen_changed") and st and st["src_hash"] == src_hash and os.path.isfile(dst):
            return "info", f"STEP for '{name}' is already up to date."
        before = os.stat(path)
        tmp = _tmp_dir()
        try:
            local = os.path.join(tmp, name)
            _copier()(path, local)                              # decrypted working copy if the vault is encrypted
            out = os.path.join(tmp, os.path.splitext(name)[0] + ".step")
            ok, msg = E.cad_convert(local, out)
            if not ok:
                return "warn", f"STEP not created for '{name}': {msg}"
            if not os.path.isfile(out) or os.path.getsize(out) == 0 or not _looks_like_step(out):
                return "warn", f"STEP not created for '{name}': the converter didn't produce a STEP file."
            after = os.stat(path)
            if (after.st_mtime_ns, after.st_size) != (before.st_mtime_ns, before.st_size):
                return "info", f"STEP for '{name}' skipped - a newer version was checked in meanwhile."
            rec = E.get_record(name) or {}
            if os.path.isfile(dst) and C.flag("auto_keep_step_history"):
                try:
                    E.archive_to_history(dst, os.path.splitext(name)[0] + ".step", rec.get("revision") or "A-01")
                except OSError:
                    pass                                         # history is a convenience - never block the STEP
            part = dst + ".partial"
            _copier()(out, part)                                 # encrypts when the vault is encrypted
            os.replace(part, dst)
            _save_state(name, src_hash)
            E.log_audit(name, "STEP Generated", rec.get("revision") or "", f"{os.path.getsize(dst) // 1024:,} KB")
            return "ok", f"STEP created for '{name}'."
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


def make_stl(name):
    """Re-makes <part>.stl in the vault (manual regenerate). Returns (level, message)."""
    path = vault_path(name)
    if not os.path.isfile(path):
        return "error", f"'{name}' isn't in the vault."
    if not E.can_make_mesh(name):
        return "warn", f"STL not created for '{name}': this CAD program can't make meshes automatically."
    tmp = _tmp_dir()
    try:
        local = os.path.join(tmp, name)
        _copier()(path, local)
        stl, msg = ORIG["gen_stl"](local)
        if not stl:
            return "warn", f"STL not created for '{name}': {msg}"
        dst = os.path.splitext(path)[0] + ".stl"
        part = dst + ".partial"
        _copier()(stl, part)
        os.replace(part, dst)
        return "ok", f"STL created for '{name}'."
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def take_sandbox_step(name):
    """PhysCAD and others: a STEP you exported next to the part in your working folder is kept with the part."""
    path = vault_path(name)
    dst = os.path.splitext(path)[0] + ".step"
    local = os.path.splitext(E.sandbox_path(name))[0] + ".step"
    if not os.path.isfile(local):
        return ""
    if os.path.isfile(dst) and os.path.getmtime(local) <= os.path.getmtime(dst) + 1:
        return ""
    if os.path.isfile(dst) and C.flag("auto_keep_step_history"):
        try:
            rec = E.get_record(name) or {}
            E.archive_to_history(dst, os.path.splitext(name)[0] + ".step", rec.get("revision") or "A-01")
        except OSError:
            pass
    part = dst + ".partial"
    _copier()(local, part)
    os.replace(part, dst)
    try:
        _save_state(name, E.get_file_hash(path))
    except Exception:                                           # noqa: BLE001
        pass
    return "Your exported STEP was saved with the part."


def regenerate(name, step=True, stl=True):
    """Both files, now (right-click menu / bulk button). Asked for explicitly, so assemblies are included.
    Returns [(level, message)]."""
    out = []
    if step:
        out.append(make_step(name, force=True))
    if stl:
        out.append(make_stl(name))
    return out


def regenerate_job(names, step=True, stl=True):
    """Background job for several parts; returns one summary (level, message)."""
    made = failed = 0
    notes = []
    for n in names:
        for lvl, msg in regenerate(n, step, stl):
            if lvl == "ok":
                made += 1
            elif lvl in ("warn", "error"):
                failed += 1
                if len(notes) < 3:
                    notes.append(msg)
    text = f"Regenerated {made} file(s)" + (f"; {failed} couldn't be made" if failed else "") + "."
    if notes:
        text += " " + " ".join(notes)
    return ("warn" if failed else "ok"), text


def missing_parts():
    """Parts that have no up-to-date STEP (for 'Generate missing STEP files')."""
    out = []
    for name in sorted(E.INDEX.files):
        if not is_model(name) or not eligible(name)[0] or converter_problem(name):
            continue
        dst = os.path.splitext(E.INDEX.files[name].path)[0] + ".step"
        if not os.path.isfile(dst):
            out.append(name)
    return out


# ---------------------------------------------------------------------------- hooks
NO_STL_NOTE = " (Mesh not updated: automatic STL is switched off in Automation settings)"


def gen_stl_wrapper(path):
    if getattr(_TLS, "no_stl", False):
        return None, "automatic STL is switched off in Automation settings"
    return ORIG["gen_stl"](path)


def after_check_in(name):
    """Starts (or does) the STEP step for a file that has just been checked in. Returns text for the message."""
    if not C.flag("auto_step"):
        return ""
    ok, _why = eligible(name)
    if not ok:
        return ""
    problem = converter_problem(name)
    if not problem:
        C.run_bg(make_step, name, name=f"STEP for {name}")
        return "STEP is being created in the background."
    got = take_sandbox_step(name)
    if got:
        return got
    app = E.cad_app_of(name)
    if app and E.CAD_APPS.get(app, {}).get("converter"):        # a converter is configured but unusable: say so
        return f"(STEP not created: {problem}.)"
    return ""


def check_in_wrapper(filename, comment="", *a, **k):
    stl_off = not C.flag("auto_stl")
    _TLS.no_stl = stl_off
    try:
        res = ORIG["check_in"](filename, comment, *a, **k)
    finally:
        _TLS.no_stl = False
    if not res or res[0] != "ok":
        return res
    msg = res[1]
    try:
        if stl_off:
            msg = msg.replace(NO_STL_NOTE, "")
        extra = after_check_in(filename)
        if extra:
            msg = msg.rstrip() + " " + extra
    except Exception:                                           # noqa: BLE001 - never fail a check-in over a STEP
        C.log_error("automatic STEP")
    return (res[0], msg) + tuple(res[2:])


def rename_wrapper(path, new_stem, *a, **k):
    old = os.path.basename(path)
    res = ORIG["rename"](path, new_stem, *a, **k)
    try:
        if res and res[0] == "ok":
            move_state(old, new_stem + os.path.splitext(old)[1])
    except Exception:                                           # noqa: BLE001
        pass
    return res


def sync_derived_exts():
    """A STEP made by Atelier travels with the part when it is moved or deleted (only while auto STEP is on)."""
    cur = tuple(E.DERIVED_EXTS)
    want = cur if ".step" in cur else cur + (".step",)
    if C.flag("auto_step"):
        E.DERIVED_EXTS = want
    else:
        E.DERIVED_EXTS = tuple(x for x in cur if x != ".step")


def install(module):
    global E
    E = module
    attach(module)
    if ORIG.get("check_in") is not None:
        return
    ORIG["check_in"] = module.check_in
    ORIG["gen_stl"] = module.generate_stl_companion
    ORIG["rename"] = getattr(module, "_rename_group", None)
    module.check_in = check_in_wrapper
    module.generate_stl_companion = gen_stl_wrapper
    if ORIG["rename"]:
        module._rename_group = rename_wrapper
    module.make_step = make_step
    module.regenerate_derivatives = regenerate
    try:
        sync_derived_exts()
    except Exception:                                           # noqa: BLE001
        C.log_error("derived extensions")
