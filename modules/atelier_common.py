"""
Atelier PDM 2.10.0 - shared helpers (atelier_common.py)
=======================================================

Used by the 2.10.0 modules:

    atelier_exports.py    automatic STEP / STL for parts
    atelier_projects.py   project versions, restore, optional branches
    atelier_libshare.py   shared component libraries
    atelier_inspect.py    assembly structure inspector
    atelier_v210.py       settings window, menus, the simplified companion panel

Settings live in the vault database (the `settings` table), so they apply to everyone using the vault.
Every setting has a safe default, so a vault that has never seen 2.10.0 behaves as before, apart from the two
things that are on by default: automatic STEP and STL files for parts.
"""
import os
import queue
import sys
import threading
import time
import traceback

VERSION = "2.10.0"
E = None                                   # the atelier_pdm module, set by attach()

# key -> default. All values are stored as text.
DEFAULTS = {
    # --- manufacturing files made when a part is checked in
    "auto_step": "1",                      # create <part>.step next to the part
    "auto_stl": "1",                       # create <part>.stl (used for the 3D preview)
    "auto_include_asm": "0",               # also do it for assemblies
    "auto_regen_changed": "1",             # only when the geometry has changed
    "auto_keep_step_history": "1",         # keep the previous STEP in _History
    # --- project versions
    "proj_enabled": "0",
    "proj_manual": "1",                    # people can create versions by hand
    "proj_auto": "0",                      # a version is created automatically after check-ins
    "proj_auto_minutes": "60",             # ... at most this often per project
    "proj_drawings": "1",                  # versions include drawings
    "proj_imports": "1",                   # ... imported and other files
    "proj_manufacturing": "0",             # ... STEP / STL / PDF derivatives, NC programs and CAM setups
    "proj_restore": "1",                   # administrators may restore an earlier version
    "proj_branches": "0",                  # experimental: alternative lines of development
    # --- shared component libraries
    "lib_share": "0",
    "lib_publisher": "",
    "lib_exchange": "",                    # a shared folder where libraries are published / found
}
_CACHE = {"at": 0.0, "vals": {}}
_CACHE_SECONDS = 3.0


def attach(module):
    global E
    E = module


# ---------------------------------------------------------------------------- errors
def log_error(where):
    try:
        base = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Atelier PDM")
        os.makedirs(base, exist_ok=True)
        with open(os.path.join(base, "atelier_error.log"), "a", encoding="utf-8") as f:
            f.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} · {where} ({VERSION}) =====\n"
                    f"{traceback.format_exc()}\n")
    except Exception:                                           # noqa: BLE001 - logging must never block work
        pass


# ---------------------------------------------------------------------------- settings
def _load():
    now = time.monotonic()
    if now - _CACHE["at"] < _CACHE_SECONDS and _CACHE["vals"]:
        return _CACHE["vals"]
    vals = {}
    try:
        with E.db() as c:
            for row in c.execute("SELECT setting_key, setting_value FROM settings").fetchall():
                vals[row[0]] = row[1]
    except Exception:                                           # noqa: BLE001 - database busy: use the last values
        if _CACHE["vals"]:
            return _CACHE["vals"]
    _CACHE["vals"], _CACHE["at"] = vals, now
    return vals


def get(key):
    return _load().get(key, DEFAULTS.get(key, ""))


def flag(key):
    return str(get(key)).strip() == "1"


def number(key, default, low=None, high=None):
    try:
        n = int(float(get(key)))
    except (TypeError, ValueError):
        n = default
    if low is not None:
        n = max(low, n)
    if high is not None:
        n = min(high, n)
    return n


def set_many(values, who=""):
    """Saves several settings at once (administrators only - the caller checks)."""
    changed = {}
    old = _load()
    for k, v in values.items():
        v = "1" if v is True else "0" if v is False else str(v)
        if old.get(k, DEFAULTS.get(k, "")) != v:
            changed[k] = v
    for k, v in changed.items():
        E.set_setting(k, v)
    _CACHE["at"] = 0.0
    if changed:
        try:
            E.log_audit("[settings]", "Automation Settings Changed", "",
                        ", ".join(f"{k}={v}" for k, v in sorted(changed.items())) + (f" · {who}" if who else ""))
        except Exception:                                       # noqa: BLE001
            pass
    return changed


def forget_cache():
    _CACHE["at"] = 0.0


# ---------------------------------------------------------------------------- background work
_Q = queue.Queue()
_POLL = {"root": None, "notify": None, "running": False}
_JOBS = {"n": 0}


def note(msg, level="info"):
    """Thread-safe message for the user. Shown by whichever window started the poller; otherwise kept quiet."""
    if msg:
        _Q.put(("note", msg, level))


def run_bg(fn, *args, name="task", done=None):
    """Runs fn(*args) on a worker thread. Its result - (level, message) or None - goes to done(result) on the
    main thread if given, otherwise is shown as a note. Errors are logged and shown, never raised."""
    def work():
        try:
            res = fn(*args)
        except Exception as e:                                  # noqa: BLE001
            log_error(name)
            res = ("error", f"{name} failed: {e}")
        _JOBS["n"] -= 1
        if done is not None:
            _Q.put(("done", done, res))
        elif res and res[1]:
            _Q.put(("note", res[1], res[0]))
    _JOBS["n"] += 1
    t = threading.Thread(target=work, name=f"atelier-{name}", daemon=True)
    t.start()
    return t


def busy():
    return _JOBS["n"] > 0


def drain():
    """Delivers queued messages; called from the main thread (and by tests)."""
    n = 0
    while True:
        try:
            item = _Q.get_nowait()
        except queue.Empty:
            return n
        n += 1
        try:
            if item[0] == "note":
                if _POLL["notify"]:
                    _POLL["notify"](item[1], item[2])
            else:
                item[1](item[2])
        except Exception:                                       # noqa: BLE001
            log_error("background result")


def start_poller(root, notify):
    """Starts delivering background results on this Tk window (once per process)."""
    _POLL["notify"] = notify
    if _POLL["running"] or root is None:
        return

    def tick():
        try:
            drain()
            if root.winfo_exists():
                root.after(300, tick)
            else:
                _POLL["running"] = False
        except Exception:                                       # noqa: BLE001 - window closed
            _POLL["running"] = False
    _POLL["root"], _POLL["running"] = root, True
    try:
        root.after(300, tick)
    except Exception:                                           # noqa: BLE001
        _POLL["running"] = False


def stamp_versions(version=VERSION):
    """Makes the header (and the other modules) report this version."""
    for n in ("atelier_polish", "atelier_guide", "atelier_flow", "atelier_access", "atelier_states",
              "atelier_layout", "atelier_v29", "atelier_fix291", "atelier_fix292", "atelier_fix293",
              "atelier_fix294", "atelier_fix295"):
        m = sys.modules.get(n)
        if m is not None:
            m.VERSION = version


def letters(n):
    """1 -> A, 2 -> B ... 26 -> Z, 27 -> AA"""
    out = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        out = chr(65 + r) + out
    return out or "A"
