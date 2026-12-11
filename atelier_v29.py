"""
Atelier PDM 2.9.0 (atelier_v29.py)
=================================

Windows that fit
    Every dialog grows to show all of its contents when it opens, and again when you switch tabs (e.g.
    Administration › Release workflow) - up to the size of the screen; beyond that it scrolls (2.8.6).

Renaming keeps assemblies working   (account menu › Assemblies & drawings…, on by default)
    When a part is renamed or given its number, every assembly and drawing in the vault that refers to it by
    file name is updated to the new name. The previous version of each one is kept in the history first.
    Files checked out by someone else, and file formats that can't be edited safely, are listed so they can be
    re-linked by hand.

Drawings and their part's revision
    A drawing is linked to the part with the same name in the same folder. Its row shows
    "⚠ Part is now B-01" or "⚠ Part changed" until the drawing is checked in again (or right-click › Drawing is up
    to date). With "Drawings follow their part's revision" ticked, up-issuing a part also up-issues its drawing to
    the same revision. Unticked (the default), drawings keep their own revision - you can revise a drawing without
    touching the part.

Server mode
    With  "db_server"  and  "db_token"  in the vault's atelier_config.json, Atelier uses the Atelier server
    (e.g. on a Raspberry Pi) for the vault database instead of opening the file over the network.

SolidCraft plugin bridge
    Requests written by the Atelier SolidCraft plugin to  <working folder>\\_Atelier\\plugin\\requests  are carried
    out (status, check out, check in, undo check-out, save to vault) and answered in  ...\\responses.
"""
import contextlib
import json
import os
import re
import shutil
import sqlite3
import sys
import threading
import time
import traceback
import urllib.parse
import uuid
import zipfile

from atelier_version import VERSION
E = None
ORIG = {}
_TL = threading.local()
_GUARD = threading.local()
SET_REFS, SET_FOLLOW, SET_FLAG = "refs_update_on_rename", "drawing_follow_rev", "drawing_flag"
TEXT_EXTS_IN_ZIP = (".xml", ".json", ".txt", ".csv")


def log_error(where):
    try:
        base = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "Atelier PDM")
        os.makedirs(base, exist_ok=True)
        with open(os.path.join(base, "atelier_error.log"), "a", encoding="utf-8") as f:
            f.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} · {where} ({VERSION}) =====\n"
                    f"{traceback.format_exc()}\n")
    except Exception:                                           # noqa: BLE001
        pass


def setting(key, default):
    try:
        return E.get_setting(key, default)
    except Exception:                                           # noqa: BLE001
        return default


def on(key, default):
    return str(setting(key, "1" if default else "0")) == "1"


def user():
    return getattr(E, "USER_NAME", "") or ""


# =============================================================================
# 1. Server mode - the vault database on the Atelier server
# =============================================================================
class RRow(tuple):
    """Behaves like sqlite3.Row: row[0], row['name'], keys(), dict(row)."""

    def __new__(cls, cols, vals):
        o = tuple.__new__(cls, vals)
        o._cols = cols
        o._idx = {c.lower(): i for i, c in enumerate(cols)}
        return o

    def __getitem__(self, k):
        if isinstance(k, str):
            try:
                return tuple.__getitem__(self, self._idx[k.lower()])
            except KeyError:
                raise IndexError(f"No item with that key: {k}") from None
        return tuple.__getitem__(self, k)

    def keys(self):
        return list(self._cols)


def _dec(v):
    if isinstance(v, dict) and "__b64" in v:
        import base64
        return base64.b64decode(v["__b64"])
    return v


def _enc(v):
    if isinstance(v, (bytes, bytearray, memoryview)):
        import base64
        return {"__b64": base64.b64encode(bytes(v)).decode()}
    return v


class Remote:
    def __init__(self, url, token):
        u = urllib.parse.urlparse(url if "://" in url else "http://" + url)
        self.host, self.port, self.url, self.token = u.hostname, u.port or 8770, url, token

    def _conn(self):
        import http.client                              # deferred: only needed in server mode (~60 ms of ssl+email)
        c = getattr(_TL, "conn", None)
        if c is None or getattr(_TL, "key", None) != (self.host, self.port):
            c = http.client.HTTPConnection(self.host, self.port, timeout=20)
            _TL.conn, _TL.key = c, (self.host, self.port)
        return c

    def call(self, **req):
        import http.client
        body = json.dumps(req).encode()
        last = None
        for attempt in range(2):
            c = self._conn()
            try:
                c.request("POST", "/api", body, {"Content-Type": "application/json", "X-Atelier-Token": self.token})
                r = c.getresponse()
                data = json.loads(r.read() or b"{}")
                break
            except (OSError, http.client.HTTPException, ValueError) as e:
                last = e
                try:
                    c.close()
                except Exception:                               # noqa: BLE001
                    pass
                _TL.conn = None
        else:
            raise sqlite3.OperationalError(f"Can't reach the Atelier server at {self.url} ({last}). Check the server "
                                           "is switched on and this PC is on the same network.")
        if "error" in data:
            err = data["error"]
            if err.get("type") == "PermissionError":
                raise sqlite3.OperationalError("The Atelier server refused the token in atelier_config.json.")
            raise getattr(sqlite3, err.get("type", ""), sqlite3.OperationalError)(err.get("msg", "server error"))
        return data

    def health(self):
        import http.client
        c = http.client.HTTPConnection(self.host, self.port, timeout=5)
        try:
            c.request("GET", "/health")
            return json.loads(c.getresponse().read())
        finally:
            c.close()


class RCursor:
    def __init__(self, conn):
        self.conn, self.rows, self.pos = conn, [], 0
        self.rowcount, self.lastrowid, self.description = -1, None, None
        self.row_factory = None

    def _load(self, res):
        cols = res.get("cols") or []
        self.rows = [RRow(cols, [_dec(v) for v in r]) for r in res.get("rows") or []]
        self.pos = 0
        self.rowcount, self.lastrowid = res.get("rowcount", -1), res.get("lastrowid")
        self.description = tuple((c, None, None, None, None, None, None) for c in cols) or None
        self.conn.in_transaction = bool(res.get("in_tx"))
        return self

    def execute(self, sql, params=()):
        if isinstance(params, dict):
            raise sqlite3.ProgrammingError("Named parameters aren't supported in server mode.")
        return self._load(self.conn.r.call(op="exec", sid=self.conn.sid, sql=sql,
                                           params=[_enc(p) for p in (params or ())]))

    def executemany(self, sql, seq):
        return self._load(self.conn.r.call(op="exec", sid=self.conn.sid, sql=sql, many=True,
                                           params=[[_enc(p) for p in row] for row in seq]))

    def fetchone(self):
        if self.pos >= len(self.rows):
            return None
        self.pos += 1
        return self.rows[self.pos - 1]

    def fetchall(self):
        out, self.pos = self.rows[self.pos:], len(self.rows)
        return out

    def fetchmany(self, n=1):
        out = self.rows[self.pos:self.pos + n]
        self.pos += len(out)
        return out

    def __iter__(self):
        while True:
            r = self.fetchone()
            if r is None:
                return
            yield r

    def close(self):
        pass


class RConn:
    def __init__(self, remote):
        self.r = remote
        self.sid = remote.call(op="open", user=user())["sid"]
        self.row_factory = None
        self.in_transaction = False
        self.closed = False

    def cursor(self):
        return RCursor(self)

    def execute(self, sql, params=()):
        return RCursor(self).execute(sql, params)

    def executemany(self, sql, seq):
        return RCursor(self).executemany(sql, seq)

    def executescript(self, script):
        for stmt in [s.strip() for s in script.split(";") if s.strip()]:
            self.execute(stmt)

    def commit(self):
        if self.in_transaction:
            self.execute("COMMIT")

    def rollback(self):
        if self.in_transaction:
            self.execute("ROLLBACK")

    def close(self, commit=True):
        if not self.closed:
            self.closed = True
            try:
                self.r.call(op="commit" if commit else "rollback", sid=self.sid)
            except sqlite3.OperationalError:
                if commit:
                    raise


def remote_db_factory(remote):
    @contextlib.contextmanager
    def db():
        conn = RConn(remote)
        try:
            yield conn
        except BaseException:
            try:
                conn.close(commit=False)
            except Exception:                                   # noqa: BLE001
                pass
            raise
        conn.close(commit=True)
    return db


def server_config():
    cfg = getattr(E, "CONFIG", {}) or {}
    url = os.environ.get("ATELIER_DB_SERVER") or cfg.get("db_server") or ""
    token = os.environ.get("ATELIER_DB_TOKEN") or cfg.get("db_token") or ""
    return (url.strip(), token.strip()) if url and token else (None, None)


def install_server_mode():
    url, token = server_config()
    if not url:
        return None
    remote = Remote(url, token)
    ORIG["db"] = E.db
    E.db = remote_db_factory(remote)
    E.REMOTE_DB = url
    E.DB_PATH = f"{url} (Atelier server)"
    P = sys.modules.get("atelier_pro")
    if P is not None:
        msg = "Backups of the database are made by the Atelier server every night (in its data/backups folder)."
        if hasattr(P, "backup_due"):
            P.backup_due = lambda *a, **k: False
        for n in ("run_backup", "restore_database"):
            if hasattr(P, n):
                setattr(P, n, lambda *a, _m=msg, **k: (_ for _ in ()).throw(RuntimeError(_m)))
    return remote


# =============================================================================
# 2. Dialogs grow to fit their contents
# =============================================================================
def needed_size(dlg):
    st = getattr(dlg, "_atl_scroll", None)
    if st and dlg.winfo_ismapped():
        cv, inner = st["cv"], st["inner"]
        h = dlg.winfo_height() - cv.winfo_height() + inner.winfo_reqheight()
        w = dlg.winfo_width() - cv.winfo_width() + inner.winfo_reqwidth() + (18 if st.get("shown") else 0)
        return w, h
    return dlg.winfo_reqwidth(), dlg.winfo_reqheight()


def fit(dlg, force=False):
    try:
        if not dlg.winfo_exists() or not dlg.winfo_ismapped():
            return
        dlg.update_idletasks()
        need_w, need_h = needed_size(dlg)
        last = getattr(dlg, "_atl_need", (0, 0))
        if not force and need_h <= last[1] + 2 and need_w <= last[0] + 2:
            return
        dlg._atl_need = (need_w, need_h)
        sw, sh = dlg.winfo_screenwidth(), dlg.winfo_screenheight()
        cw, ch = dlg.winfo_width(), dlg.winfo_height()
        tw, th = min(max(cw, need_w), sw - 20), min(max(ch, need_h), sh - 70)
        if tw <= cw + 1 and th <= ch + 1:
            return
        x, y = dlg.winfo_x(), dlg.winfo_y()
        x = max(0, min(x, sw - tw - 10))
        y = max(0, min(y, sh - th - 60))
        dlg.geometry(f"{tw}x{th}+{x}+{y}")
    except Exception:                                           # noqa: BLE001
        log_error("fit dialog")


def _watch(dlg):
    try:
        if not dlg.winfo_exists():
            return
        fit(dlg)
        dlg.after(350, lambda: _watch(dlg))
    except Exception:                                           # noqa: BLE001
        pass


# =============================================================================
# 3. Renaming updates references
# =============================================================================
def _ref_rx(old):
    # not preceded by a letter, digit, - _ . or space (so "My Bracket.sc" isn't taken for "Bracket.sc")
    return re.compile(r"(?<![A-Za-z0-9_\-. ])" + re.escape(old) + r"(?![A-Za-z0-9_])")


def rewrite_bytes(data, pairs):
    """(new bytes or None, count, kind). kind: 'text', 'zip' or 'binary'."""
    if data[:4] == b"PK\x03\x04":
        import io
        try:
            zin = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile:
            return None, 0, "binary"
        out, total = io.BytesIO(), 0
        with zipfile.ZipFile(out, "w") as zout:
            for it in zin.infolist():
                raw = zin.read(it)
                if it.filename.lower().endswith(TEXT_EXTS_IN_ZIP):
                    try:
                        txt = raw.decode("utf-8")
                        n = 0
                        for old, new in pairs:
                            txt, k = _ref_rx(old).subn(lambda m, new=new: new, txt)
                            n += k
                        if n:
                            raw, total = txt.encode("utf-8"), total + n
                    except UnicodeDecodeError:
                        pass
                zout.writestr(it, raw, compress_type=it.compress_type)
        return (out.getvalue() if total else None), total, "zip"
    head = data[:65536]
    if b"\x00" in head:
        n = sum(data.count(old.encode("utf-8")) for old, _new in pairs)
        return None, n, "binary"
    try:
        txt = data.decode("utf-8")
    except UnicodeDecodeError:
        n = sum(data.count(old.encode("utf-8")) for old, _new in pairs)
        return None, n, "binary"
    total = 0
    for old, new in pairs:
        txt, k = _ref_rx(old).subn(lambda m, new=new: new, txt)
        total += k
    return (txt.encode("utf-8") if total else None), total, "text"


def _read(path):
    copier = getattr(E, "vault_copy", None)
    if copier is None:
        with open(path, "rb") as f:
            return f.read()
    tmp_dir = os.path.join(E.LOCAL_WORKSPACE, "_tmp")
    os.makedirs(tmp_dir, exist_ok=True)
    tmp = os.path.join(tmp_dir, f"ref_{uuid.uuid4().hex}{os.path.splitext(path)[1]}")
    try:
        copier(path, tmp)
        with open(tmp, "rb") as f:
            return f.read()
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def _write(path, data):
    copier = getattr(E, "vault_copy", None)
    tmp_dir = os.path.join(E.LOCAL_WORKSPACE, "_tmp")
    os.makedirs(tmp_dir, exist_ok=True)
    tmp = os.path.join(tmp_dir, f"ref_{uuid.uuid4().hex}{os.path.splitext(path)[1]}")
    with open(tmp, "wb") as f:
        f.write(data)
    try:
        part = path + ".partial"
        (copier or shutil.copy2)(tmp, part)
        os.replace(part, path)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def _ref_exts():
    return set(E.CAD_MODEL_EXTS) | set(getattr(E, "CAD_DRAWING_EXTS", ())) | {".dxf"}


def update_references(pairs, skip=()):
    """pairs: [(old file name, new file name)]. Returns [(level, message)]."""
    if not pairs:
        return []
    out, done, manual = [], [], []
    skip = {s.lower() for s in skip}
    exts = _ref_exts()
    for name, info in list(E.INDEX.files.items()):
        if name.lower() in skip or info.ext not in exts or info.is_library:
            continue
        try:
            data = _read(info.path)
        except OSError:
            continue
        if not any(old.encode("utf-8") in data for old, _ in pairs) and data[:4] != b"PK\x03\x04":
            continue
        new, n, kind = rewrite_bytes(data, pairs)
        if not n:
            continue
        rec = E.get_record(name) or {}
        lock = rec.get("locked_by") or ""
        if kind == "binary":
            manual.append(f"{name} (its file format can't be edited safely)")
            continue
        if lock and lock != user():
            manual.append(f"{name} (checked out by {lock})")
            continue
        rev = rec.get("revision") or "A-01"
        try:
            E.archive_to_history(info.path, name, rev)
            _write(info.path, new)
            if lock == user():
                sp = E.sandbox_path(name)
                if os.path.isfile(sp):
                    with open(sp, "rb") as f:
                        local = f.read()
                    lnew, _k, _kind = rewrite_bytes(local, pairs)
                    if lnew:
                        with open(sp, "wb") as f:
                            f.write(lnew)
            with E.db() as c:
                c.execute("UPDATE files SET hash=? WHERE filename=?", (E.get_file_hash(info.path), name))
            E.log_audit(name, "References Updated", rev, "; ".join(f"{a} -> {b}" for a, b in pairs))
            done.append(name)
        except Exception as e:                                  # noqa: BLE001
            log_error("update references")
            manual.append(f"{name} ({e})")
    if done:
        out.append(("ok", f"Updated the link in {len(done)} file{'s' if len(done) != 1 else ''}: "
                          + ", ".join(done[:6]) + ("…" if len(done) > 6 else "")))
    if manual:
        out.append(("warn", "Re-link by hand (open and point to the new name): " + "; ".join(manual[:6])
                    + ("…" if len(manual) > 6 else "")))
    return out


def _rename_group(path, new_stem, *a, **k):
    d = os.path.dirname(path)
    old_stem = os.path.splitext(os.path.basename(path))[0]
    before = []
    try:
        before = [n for n in os.listdir(d) if os.path.splitext(n)[0].lower() == old_stem.lower()
                  and os.path.splitext(n)[1].lower() in _ref_exts()]
    except OSError:
        pass
    res = ORIG["rename_group"](path, new_stem, *a, **k)
    try:
        if res and res[0] == "ok" and on(SET_REFS, True) and new_stem != old_stem:
            pairs = [(n, new_stem + os.path.splitext(n)[1]) for n in before]
            try:
                E.INDEX.refresh()
            except Exception:                                   # noqa: BLE001
                pass
            extra = update_references(pairs)
            _move_links(pairs)
            if extra:
                return res[0], res[1] + "  " + "  ".join(m for _l, m in extra), *res[2:]
    except Exception:                                           # noqa: BLE001
        log_error("rename references")
    return res


# =============================================================================
# 4. Drawings and their part's revision
# =============================================================================
_TBL = {"ok": False}


def _table():
    if _TBL["ok"]:
        return
    with E.db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS drawing_links (drawing TEXT PRIMARY KEY, part TEXT, part_rev TEXT,
                     part_hash TEXT, at TEXT)""")
    _TBL["ok"] = True


def is_drawing(name):
    return os.path.splitext(name or "")[1].lower() in (set(getattr(E, "CAD_DRAWING_EXTS", ())) | {".dxf"})


def part_of(drawing):
    info = E.INDEX.files.get(drawing)
    if info is None:
        return None
    stem = os.path.splitext(drawing)[0].lower()
    for n, i in E.INDEX.files.items():
        if i.ext in E.CAD_MODEL_EXTS and os.path.splitext(n)[0].lower() == stem and i.folder == info.folder:
            return n
    return None


def drawings_of(part):
    info = E.INDEX.files.get(part)
    if info is None:
        return []
    stem = os.path.splitext(part)[0].lower()
    return [n for n, i in E.INDEX.files.items() if is_drawing(n) and i.folder == info.folder
            and os.path.splitext(n)[0].lower() == stem]


def record(drawing, part=None):
    part = part or part_of(drawing)
    if not part:
        return
    _table()
    rec = E.INDEX.records.get(part) or E.get_record(part) or {}
    with E.db() as c:
        c.execute("INSERT OR REPLACE INTO drawing_links VALUES (?,?,?,?,?)",
                  (drawing, part, rec.get("revision") or "A-01", rec.get("hash") or "", time.strftime("%Y-%m-%d %H:%M:%S")))


def links():
    try:
        _table()
        with E.db() as c:
            return {r[0]: (r[1], r[2], r[3]) for r in c.execute("SELECT drawing, part, part_rev, part_hash FROM drawing_links")}
    except Exception:                                           # noqa: BLE001
        return {}


def drawing_flag(drawing, table=None):
    part = part_of(drawing)
    if not part:
        return None
    table = links() if table is None else table
    row = table.get(drawing)
    rec = E.INDEX.records.get(part) or {}
    if row is None or row[0] != part:
        record(drawing, part)                                   # first time seen: assume it's in step
        return None
    rev = rec.get("revision") or "A-01"
    if rev != row[1]:
        return f"⚠ Part is now {rev} - update drawing"
    if row[2] and rec.get("hash") and rec.get("hash") != row[2]:
        return "⚠ Part changed - check drawing"
    return None


def _move_links(pairs):
    try:
        _table()
        with E.db() as c:
            for old, new in pairs:
                c.execute("UPDATE drawing_links SET drawing=? WHERE drawing=?", (new, old))
                c.execute("UPDATE drawing_links SET part=? WHERE part=?", (new, old))
    except Exception:                                           # noqa: BLE001
        pass


def check_in(filename, *a, **k):
    res = ORIG["check_in"](filename, *a, **k)
    try:
        if res and res[0] == "ok" and is_drawing(filename):
            E.INDEX.reload_records()
            record(filename)
    except Exception:                                           # noqa: BLE001
        log_error("drawing link")
    return res


def up_issue(filename, new_rev, comment="", *a, **k):
    res = ORIG["up_issue"](filename, new_rev, comment, *a, **k)
    try:
        if (res and res[0] == "ok" and not getattr(_GUARD, "on", False) and on(SET_FOLLOW, False)
                and os.path.splitext(filename)[1].lower() in E.CAD_MODEL_EXTS):
            notes = []
            _GUARD.on = True
            try:
                for d in drawings_of(filename):
                    lock = (E.get_record(d) or {}).get("locked_by")
                    if lock:
                        notes.append(f"{d} is checked out by {lock} - up-issue it when it's checked in")
                        continue
                    r = ORIG["up_issue"](d, new_rev, f"Follows {filename} {new_rev}. {comment}".strip())
                    if r and r[0] == "ok":
                        E.INDEX.reload_records()
                        record(d, filename)
                        notes.append(f"drawing {d} is now {new_rev} too")
                    else:
                        notes.append(f"{d}: {r[1] if r else 'not up-issued'}")
            finally:
                _GUARD.on = False
            if notes:
                text = "; ".join(notes)
                return res[0], res[1] + "  " + text[:1].upper() + text[1:] + ".", *res[2:]
    except Exception:                                           # noqa: BLE001
        log_error("drawing follows part")
    return res


def mark_up_to_date(app, drawing):
    record(drawing)
    E.log_audit(drawing, "Drawing Checked", "", f"Marked up to date with {part_of(drawing)}")
    app.log(f"{drawing} marked as up to date with its part.", "ok")
    app.refresh_grid()


def _decorate_grid(app):
    if not on(SET_FLAG, True):
        return
    cols = [c[0] for c in getattr(app, "GRID_COLS", ())]
    if "status" not in cols:
        return
    si = cols.index("status")
    table = None
    grid = app.grid

    def walk(parent):
        nonlocal table
        for iid in grid.get_children(parent):
            name = (app.row_map.get(iid) or (None, None))[1]
            if name and is_drawing(name):
                if table is None:
                    table = links()
                flag = drawing_flag(name, table)
                if flag:
                    vals = list(grid.item(iid, "values") or ())
                    if len(vals) > si:
                        vals[si] = flag
                        grid.item(iid, values=vals)
            walk(iid)
    walk("")


# =============================================================================
# 5. Settings dialog, menus
# =============================================================================
def settings_dialog(app):
    import tkinter as tk
    from tkinter import ttk
    if not app.ensure_admin():
        return
    S = app.S
    dlg = E.ThemedDialog(app, "Assemblies & drawings", "Assemblies & drawings",
                         "Applies to everyone using this vault.", width=520)
    vs = {}
    for key, default, text, hint in (
            (SET_REFS, True, "Update assemblies and drawings when a part is renamed or numbered",
             "Their links are changed to the new file name; the old version of each is kept in the history."),
            (SET_FOLLOW, False, "Drawings follow their part's revision",
             "Up-issuing a part also up-issues its drawing to the same revision. Leave this off to revise drawings "
             "on their own (e.g. a drawing change with no change to the part)."),
            (SET_FLAG, True, "Flag drawings when their part changes",
             "Shows ⚠ on a drawing until it's checked in again after its part changed, or marked up to date.")):
        vs[key] = tk.BooleanVar(value=on(key, default))
        ttk.Checkbutton(dlg.body, text=text, variable=vs[key], style="Dialog.TCheckbutton").pack(anchor="w",
                                                                                                pady=(S(6), 0))
        ttk.Label(dlg.body, text=hint, style="CardMuted.TLabel", wraplength=S(470), justify="left").pack(
            anchor="w", padx=(S(24), 0))
    err = ttk.Label(dlg.body, text="", style="CardDanger.TLabel")
    err.pack(anchor="w", pady=(S(6), 0))

    def ok():
        guard = E._admin_guard()
        if guard:
            err.configure(text=guard[1])
            return E.INVALID
        for key, v in vs.items():
            E.set_setting(key, "1" if v.get() else "0")
        E.log_audit("[settings]", "Assemblies & Drawings Changed", "",
                    ", ".join(f"{k}={'on' if v.get() else 'off'}" for k, v in vs.items()))
        return True
    dlg.validate = ok
    dlg.add_buttons("Save", "Accent.TButton")
    if dlg.show():
        app.log("Assemblies & drawings settings saved.", "ok")
        app.refresh_grid()


def server_status(app):
    from tkinter import messagebox
    url, token = server_config()
    if not url:
        messagebox.showinfo(E.APP_NAME, "This vault isn't using the Atelier server - the database is the file "
                            f"{E.DB_PATH}.\n\nSee the manual, 'Server (Raspberry Pi)', to set one up.", parent=app.root)
        return
    try:
        h = Remote(url, token).health()
        messagebox.showinfo(E.APP_NAME, f"Atelier server {h.get('version')} at {url}\n\nRunning for "
                            f"{h.get('uptime_s', 0) // 3600} h · {h.get('sessions')} open sessions\nLast database "
                            f"backup: {h.get('last_backup') or 'not yet (made nightly)'}", parent=app.root)
    except Exception as e:                                      # noqa: BLE001
        messagebox.showerror(E.APP_NAME, f"Can't reach the Atelier server at {url}:\n{e}", parent=app.root)


def _extra(app, f):
    items = list(ORIG["extra"](app, f))
    try:
        if f and is_drawing(f) and part_of(f) and drawing_flag(f):
            items.append(("✓  Drawing is up to date with its part", lambda: mark_up_to_date(app, f), True))
    except Exception:                                           # noqa: BLE001
        pass
    return items


# =============================================================================
# 6. SolidCraft plugin bridge
# =============================================================================
def bridge_dir():
    return os.path.join(E.LOCAL_WORKSPACE, "_Atelier", "plugin")


def _vault_name(path_or_name):
    n = re.split(r"[\\/]", str(path_or_name or ""))[-1]
    if n in E.INDEX.files or (E.get_record(n) or {}):
        return n
    return None


def handle_request(req):
    action = (req.get("action") or "").lower()
    target = req.get("file") or ""
    if action == "ping":
        return {"ok": True, "message": f"Atelier PDM {VERSION}", "user": user(),
                "vault": E.VAULT_DIR, "sandbox": E.LOCAL_WORKSPACE, "bridge": bridge_dir()}
    if action == "list":
        if setting("panel_solidcraft", "1") != "1":
            return {"ok": False,
                    "message": "The Atelier panel is switched off in Atelier PDM (Administration › CAD Apps)."}
        # The SolidCraft plugin has no folder-listing of its own (its files grants
        # are read/write only), so it browses the vault through this action.
        folder = req.get("folder") or ""
        try:
            norm = os.path.normpath(folder)
            if norm in ("", "."):
                rel = ""
            elif os.path.isabs(norm):
                v = os.path.normpath(E.VAULT_DIR)
                rel = os.path.relpath(norm, v) if norm.lower().startswith(v.lower()) else ""
            else:
                rel = norm
        except Exception:                                       # noqa: BLE001
            rel = folder
        rel = rel.replace("\\", "/").strip("/")
        base = os.path.normpath(os.path.join(E.VAULT_DIR, rel)) if rel else os.path.normpath(E.VAULT_DIR)
        try:                        # component-aware vault boundary (a bare startswith() is fooled by "..")
            inside = os.path.commonpath([os.path.normpath(E.VAULT_DIR).lower(), base.lower()]) \
                     == os.path.normpath(E.VAULT_DIR).lower()
        except ValueError:
            inside = False
        if not inside:
            return {"ok": False, "message": "That folder is outside the vault."}
        if not os.path.isdir(base):
            return {"ok": False, "message": f"The vault folder '{rel or '\\\\'}' isn't there (deleted or renamed?)."}
        try:
            folders = []
            for n in sorted(os.listdir(base)):
                p = os.path.join(base, n)
                if not os.path.isdir(p) or n.startswith(("_", ".")):
                    continue
                count = 0
                try:
                    count = len([f for f in os.listdir(p) if not f.startswith(("_", "."))])
                except OSError:
                    pass
                folders.append({"name": n, "count": count})
            items = []
            prefix = rel + "/" if rel else ""
            with E.db() as c:
                # folder_path is stored with os.sep; accept both separators
                rows = c.execute("SELECT filename, part_number, part_name, revision, locked_by"
                                 " FROM files WHERE folder_path IN (?, ?) ORDER BY filename",
                                 (rel, rel.replace("/", os.sep))).fetchall()
            for filename, pn, pname, rev, locked in rows:
                try:
                    st = E.file_state(filename)[1]
                except Exception:                               # noqa: BLE001
                    st = ""
                items.append({"file": filename, "part_number": pn or "", "part_name": pname or "",
                              "revision": rev or "", "locked_by": locked or "", "status": st})
            return {"ok": True, "folder": rel, "folders": folders, "items": items,
                    "sandbox": E.LOCAL_WORKSPACE, "message": f"{len(items)} part(s), {len(folders)} folder(s)."}
        except Exception as e:                                  # noqa: BLE001
            log_error("plugin list")
            return {"ok": False, "message": f"Atelier couldn't list that folder: {e}"}
    if action == "next_number":
        folder = req.get("folder") or ""
        try:
            norm = os.path.normpath(folder)
            if os.path.isabs(norm):
                v = os.path.normpath(E.VAULT_DIR)
                rel = os.path.relpath(norm, v) if norm.lower().startswith(v.lower()) else ""
            else:
                rel = norm
        except Exception:                                       # noqa: BLE001
            rel = folder
        if not rel or rel == ".":
            return {"ok": False, "message": "Pick a project's Parts folder first, then ask for a number."}
        try:
            ctx = E.numbering_context(rel)
        except Exception:                                       # noqa: BLE001
            ctx = None
        if not ctx or not ctx.get("kind"):
            return {"ok": False, "message": "That folder isn't inside a project's Parts or Assemblies folder, "
                                            "so it has no part-number series."}
        try:
            if req.get("reserve"):
                pn = E.reserve_number(ctx["prefix"], ctx["kind"])
            else:
                pn = E.peek_next_number(ctx["prefix"], ctx["kind"])
                if not pn or "\u2014" in str(pn):
                    return {"ok": False, "message": "Assemblies share the parts series in this scheme - "
                                                    "use a part number for the file."}
        except ValueError as e:
            return {"ok": False, "message": str(e)}
        except Exception as e:                                  # noqa: BLE001
            log_error("plugin numbering")
            return {"ok": False, "message": f"Atelier couldn't make a part number: {e}"}
        return {"ok": True, "number": pn, "reserved": 1 if req.get("reserve") else 0,
                "prefix": ctx["prefix"], "kind": ctx["kind"],
                "message": ("Reserved " if req.get("reserve") else "Next part number: ") + str(pn)}
    if action == "split":
        # Both plugins' "Split assembly": split the given assembly file into numbered
        # parts in a vault Parts folder, and register the parts in the vault.
        # .sc -> SolidCraft pipeline (solidcraft-cli); .physcad -> plain-JSON split.
        src = target
        folder = req.get("folder") or ""
        if not src or not os.path.isfile(src):
            return {"ok": False, "message": "No assembly file given (save/open the assembly first)."}
        low = str(src).lower()
        if not low.endswith((".sc", ".scasm", ".scprt", ".physcad")):
            return {"ok": False, "message": "Split works on .sc/.scasm or .physcad assemblies, not this file."}
        # the plugins work in the working folder (sandbox); accept absolute or sandbox-relative
        if not os.path.isabs(src):
            src = os.path.join(E.LOCAL_WORKSPACE, src)
        try:
            norm = os.path.normpath(folder)
            if os.path.isabs(norm):
                v = os.path.normpath(E.VAULT_DIR)
                rel = os.path.relpath(norm, v) if norm.lower().startswith(v.lower()) else ""
            else:
                rel = norm
        except Exception:                                       # noqa: BLE001
            rel = folder
        rel = rel.replace("\\", "/").strip("/")
        if not rel or rel == ".":
            return {"ok": False, "message": "Give a vault Parts folder to split into (the folder the panel is browsing)."}
        numbering = None
        try:
            numbering = E.numbering_for_target(rel, os.path.splitext(src)[1])
        except Exception:                                       # noqa: BLE001
            numbering = None
        if not numbering:
            return {"ok": False, "message": "That folder has no part-number series - use a project's Parts folder."}
        try:
            import shutil
            import time as _time
            from atelier_v210 import read_sc_info, split_assembly, split_physcad_assembly, _find_cli
            if low.endswith(".physcad"):
                with open(src, encoding="utf-8") as f:
                    import json as _json
                    pdoc = _json.load(f)
                pcomps = pdoc.get("components") or []
                proot = next((c for c in pcomps if c.get("parent") in (None, "") or c.get("id") == "root"),
                             pcomps[0] if pcomps else None)
                kids = [c for c in pcomps if proot and c.get("parent") == proot.get("id") and c.get("id") != proot.get("id")]
                if not kids:
                    return {"ok": False, "message": "That document has no components to split."}
                comps = [{"id": c.get("id"), "name": c.get("name") or "Component"} for c in kids]
            else:
                info = read_sc_info(src)
                comps = info["components"]
                if not comps:
                    return {"ok": False, "message": "That assembly has no components to split."}
            stamp = _time.strftime("%Y%m%d_%H%M%S")
            work = os.path.join(E.LOCAL_WORKSPACE, "_Split " + stamp)
            os.makedirs(work, exist_ok=True)
            parts = []
            for c in comps:
                try:
                    pn = E.reserve_number(*numbering)
                except ValueError as e:
                    shutil.rmtree(work, ignore_errors=True)
                    return {"ok": False, "message": f"Numbering failed: {e}"}
                m = re.match(r"(\d{2,3})_", str(pn))
                parts.append({"component": c["id"], "filename": f"{pn} {c['name']}"[:80],
                              "description": c["name"], "revision": "A-01",
                              "project": m.group(1) if m else "", "folder": rel, "pn": pn})
            if low.endswith(".physcad"):
                res = split_physcad_assembly(src, parts, work)
            else:
                cli = _find_cli()
                if not cli:
                    shutil.rmtree(work, ignore_errors=True)
                    return {"ok": False, "message": "solidcraft-cli not found on this PC (set SOLIDCRAFT_CLI)."}
                res = split_assembly(src, parts, work, cli=cli)
            files = []
            for r in res:
                entry = {"file": r.get("filename", "") + (".physcad" if low.endswith(".physcad") else ".scprt"),
                         "ok": bool(r.get("ok")), "mode": r.get("mode", ""), "error": r.get("error", "")}
                if r.get("ok"):
                    lvl, msg = E.add_files_to_vault([os.path.join(work, entry["file"])], rel,
                                                    comment=f"Split from assembly '{os.path.basename(src)}'")[0]
                    entry["ok"] = lvl == "ok"
                    entry["vault"] = msg
                files.append(entry)
            shutil.rmtree(work, ignore_errors=True)
            nok = sum(1 for f in files if f["ok"])
            return {"ok": nok > 0, "files": files, "folder": rel,
                    "message": f"Split into {nok} of {len(files)} part(s) in '{rel}'."}
        except Exception as e:                                  # noqa: BLE001
            log_error("plugin split")
            return {"ok": False, "message": f"Split failed: {e}"}
    if action == "save_to_vault":
        src = target
        folder = req.get("folder") or setting("plugin_default_folder", "")
        if not src or not os.path.isfile(src):
            return {"ok": False, "message": "Save the design first, then try again."}
        if not folder:
            return {"ok": False, "message": "No vault folder given. Use the Atelier panel's Save to Vault, or set a "
                                            "default folder (setting plugin_default_folder)."}
        try:                                        # an absolute folder (PhysCAD plugin) -> vault-relative
            norm = os.path.normpath(folder)
            if os.path.isabs(norm):
                v = os.path.normpath(E.VAULT_DIR)
                folder = os.path.relpath(norm, v) if norm.lower().startswith(v.lower()) else folder
        except Exception:                                       # noqa: BLE001
            pass
        res = E.add_files_to_vault([src], folder, "Saved from the PhysCAD plugin")
        ok = any(l == "ok" for l, _m in res)
        message = " ".join(_m for _l, _m in res)
        name = os.path.basename(src)                # numbered names pass through add_files_to_vault unchanged
        if ok and E.get_record(name) is None:       # the folder numbered it automatically - find the new name
            stem = os.path.splitext(name)[0]
            try:
                with E.db() as c:
                    row = c.execute("SELECT filename FROM files WHERE folder_path IN (?, ?) AND "
                                    "(part_name LIKE ? OR filename LIKE ?) ORDER BY last_updated DESC LIMIT 1",
                                    (folder, folder.replace("/", os.sep), f"%{stem}%", f"%{stem}%")).fetchone()
                if row:
                    name = row[0]
            except Exception:                                   # noqa: BLE001
                log_error("plugin save_to_vault lookup")
        if ok:
            try:
                E.INDEX.refresh()
            except Exception:                                   # noqa: BLE001
                pass
            if req.get("description"):
                rec = E.get_record(name) or {}
                try:
                    E.save_metadata(name, rec.get("part_name") or "", rec.get("part_number") or "",
                                    str(req["description"]))
                except Exception:                               # noqa: BLE001
                    log_error("plugin save_to_vault description")
            if req.get("checkout"):
                try:
                    with E.db() as c:
                        c.execute("UPDATE files SET locked_by=? WHERE filename=?", (user(), name))
                    E.log_audit(name, "Checked Out", (E.get_record(name) or {}).get("revision") or "",
                                "Saved from the PhysCAD plugin")
                    message += " Checked out to you."
                except Exception:                               # noqa: BLE001
                    log_error("plugin save_to_vault checkout")
            try:                                                # the checkout must be visible
                E.INDEX.refresh()                               # to the next request (open!)
            except Exception:                                   # noqa: BLE001
                pass
        return {"ok": ok, "message": message}
    if action == "show_app":
        try:
            mw = getattr(E, "_MAIN_WINDOW", None)
            root = getattr(mw, "root", None) or getattr(E, "root", None)
            if root is None:
                return {"ok": False, "message": "Atelier's window isn't up yet - open Atelier PDM first."}
            try:
                root.state("normal")
            except Exception:                               # noqa: BLE001
                pass
            root.deiconify()
            root.lift()
            try:
                root.attributes("-topmost", True)
                root.after(200, lambda: root.attributes("-topmost", False))
            except Exception:                               # noqa: BLE001
                pass
            root.focus_force()
            return {"ok": True, "message": "Atelier PDM is now in front."}
        except Exception as e:                              # noqa: BLE001
            return {"ok": False, "message": f"Could not raise the Atelier window: {e}"}
    name = _vault_name(target)
    if not name:
        return {"ok": False, "message": f"'{os.path.basename(target)}' isn't in the vault. Use Save to Vault first."}
    if action == "part_info":
        rec = E.get_record(name) or {}
        return {"ok": True, "file": name,
                "part_name": rec.get("part_name") or "", "part_number": rec.get("part_number") or "",
                "description": rec.get("description") or "", "revision": rec.get("revision") or "",
                "folder": rec.get("folder_path") or "", "locked_by": rec.get("locked_by") or ""}
    if action == "save_over":
        # The plugin has already written the new contents into the vault copy
        # (it is checked out to you): refresh the bookkeeping around it.
        rec = E.get_record(name) or {}
        if rec.get("locked_by") != E.USER_NAME:
            return {"ok": False, "message": f"'{name}' isn't checked out to you, so it can't be saved over. "
                                            "Check it out first."}
        try:
            E.INDEX.refresh()
        except Exception:                                       # noqa: BLE001
            pass
        info = E.INDEX.files.get(name)
        vault_path = info.path if info else None
        if not vault_path or not os.path.isfile(vault_path):
            return {"ok": False, "message": f"The vault copy of '{name}' is missing."}
        try:
            new_hash = E.get_file_hash(vault_path)
            with E.db() as c:
                c.execute("UPDATE files SET hash=?, last_updated=? WHERE filename=?",
                          (new_hash, E.now_ts(), name))
            local = E.sandbox_path(name)
            E.safe_copy(vault_path, local)          # keep the sandbox copy in step
            stl = os.path.splitext(vault_path)[0] + ".stl"
            if os.path.exists(stl) and os.path.getmtime(stl) > os.path.getmtime(vault_path) + 1:
                E.safe_copy(stl, os.path.splitext(local)[0] + ".stl")
        except Exception as e:                                  # noqa: BLE001
            log_error("plugin save_over")
            return {"ok": False, "message": f"Saved, but Atelier couldn't update its records: {e}"}
        E.log_audit(name, "Saved from Plugin", rec.get("revision") or "", "Vault copy updated by the PhysCAD plugin")
        try:
            E.INDEX.export_status()
        except Exception:                                       # noqa: BLE001
            pass
        return {"ok": True, "file": name,
                "message": f"Saved changes to '{name}' (Rev {rec.get('revision') or 'A-01'}). Still checked out to you."}
    if action == "open":
        prefer = req.get("app") or ""               # e.g. the PhysCAD plugin asks for PhysCAD
        if prefer not in getattr(E, "CAD_APPS", {}):
            prefer = ""
        key = E.file_state(name)[0]
        if key == "mine" and not os.path.exists(E.sandbox_path(name)):
            try:                    # saved from the plugin: checked out to you, but no
                info = E.INDEX.files.get(name)   # sandbox copy was made yet - make one
                if info:
                    E.safe_copy(info.path, E.sandbox_path(name))
                    stl = os.path.splitext(info.path)[0] + ".stl"
                    if os.path.exists(stl):
                        E.safe_copy(stl, os.path.splitext(E.sandbox_path(name))[0] + ".stl")
            except Exception:                                   # noqa: BLE001
                log_error("plugin open sandbox copy")
        if key in ("mine", "new", "lib") and os.path.exists(E.sandbox_path(name)):
            if req.get("no_launch"):        # the plugin opens the copy itself (document.open)
                try:                        # SolidCraft needs the path relative to the working folder
                    rel = os.path.relpath(E.sandbox_path(name), E.LOCAL_WORKSPACE).replace("\\", "/")
                except Exception:                                   # noqa: BLE001
                    rel = name
                return {"ok": True, "file": name, "mode": "edit",
                        "path": os.path.abspath(E.sandbox_path(name)), "rel": rel,
                        "message": f"'{name}' is yours - opening your editable copy."}
            res = E.open_in_cad(name, prefer or None)
            return {"ok": res[0] == "ok", "message": res[1], "file": name,
                    "mode": "edit" if res[0] == "ok" else ""}
        if req.get("no_launch"):
            info = E.INDEX.files.get(name)
            if info and os.path.isfile(info.path):
                try:
                    rel = os.path.relpath(info.path, E.LOCAL_WORKSPACE).replace("\\", "/")
                except Exception:                               # noqa: BLE001
                    rel = name
                return {"ok": True, "file": name, "mode": "readonly",
                        "path": os.path.abspath(info.path), "rel": rel,
                        "message": f"Opening '{name}' as a reference copy. Check it out before making changes."}
            return {"ok": False, "message": f"Check the file out first, then open it."}
        fl = sys.modules.get("atelier_flow")
        if fl is None or not hasattr(fl, "open_readonly"):
            return {"ok": False, "message": "Check the file out first, then open it."}
        try:
            level, msg = fl.open_readonly(name, prefer or None)
            return {"ok": level == "ok", "message": msg, "file": name, "mode": "readonly"}
        except Exception as e:                                  # noqa: BLE001
            log_error("plugin open")
            return {"ok": False, "message": f"Could not open '{name}': {e}"}
    if action == "status":
        rec = E.get_record(name) or {}
        st = E.file_state(name)[1]
        fl = sys.modules.get("atelier_flow")
        life = fl.badge(name) if fl is not None else ""
        return {"ok": True, "file": name, "status": st, "revision": rec.get("revision") or "", "state": life,
                "locked_by": rec.get("locked_by") or "", "message": f"{name}  {rec.get('revision') or ''}  {st}  {life}"}
    if action == "rev":
        # Up-issue the selected part: file, bump (minor|major), optional rev/comment.
        name = target
        if name not in E.INDEX.files:
            return {"ok": False, "message": f"'{name}' is not in the vault."}
        rec = E.INDEX.records.get(name) or {}
        curr = rec.get("revision") or "A-01"
        bump = str(req.get("bump") or "minor").lower()
        nr = str(req.get("rev") or "").strip().upper()
        if not nr:
            nr = E.calculate_next_rev(curr, bump) or ""
        if not nr:
            return {"ok": False, "message": f"Couldn't work out the next revision after {curr}."}
        comment = str(req.get("comment") or "").strip() or f"Up-issued from the CAD plugin ({bump})"
        try:
            res = E.up_issue(name, nr, comment)
            lvl, msg = (res if isinstance(res, (list, tuple)) else ("ok", str(res)))[:2]
            return {"ok": lvl == "ok", "message": msg, "file": name, "revision": nr, "previous": curr}
        except Exception as e:                                  # noqa: BLE001
            log_error("plugin rev")
            return {"ok": False, "message": f"Up-issue failed: {e}"}
    if action == "export":
        # Export STEP & PDF of the selected part into Manufacturing_Output.
        name = target
        if name not in E.INDEX.files:
            return {"ok": False, "message": f"'{name}' is not in the vault."}
        try:
            res = E.export_deliverables(name)
            msgs = [m for _l, m in res]
            return {"ok": any(l == "ok" for l, _m in res), "results": res,
                    "message": "; ".join(msgs) or "Nothing exported.", "file": name}
        except Exception as e:                                  # noqa: BLE001
            log_error("plugin export")
            return {"ok": False, "message": f"Export failed: {e}"}
    if action == "history":
        name = target
        try:
            rows = E.get_audit(name)
            return {"ok": True, "file": name, "rows": [list(r) for r in rows],
                    "message": f"{len(rows)} event(s) for {name}."}
        except Exception as e:                                  # noqa: BLE001
            log_error("plugin history")
            return {"ok": False, "message": f"Couldn't read history: {e}"}
    fn = {"check_out": E.check_out, "check_in": E.check_in, "undo": E.undo_check_out}.get(action)
    if fn is None:
        return {"ok": False, "message": f"Unknown request '{action}'."}
    if action == "check_in" and not os.path.exists(E.sandbox_path(name)):
        try:                        # saved from the plugin: checked out to you, but the
            rec0 = E.get_record(name) or {}     # sandbox copy was never made - make it
            info0 = E.INDEX.files.get(name)
            if rec0.get("locked_by") == E.USER_NAME and info0:
                E.safe_copy(info0.path, E.sandbox_path(name))
        except Exception:                                       # noqa: BLE001
            log_error("plugin check_in sandbox copy")
    args = (name,) if action == "undo" else (name, req.get("comment") or "From the SolidCraft plugin")
    res = fn(*args)
    try:
        E.INDEX.refresh()
    except Exception:                                           # noqa: BLE001
        pass
    return {"ok": res[0] == "ok", "message": res[1], "file": name}


def bridge_once():
    base = bridge_dir()
    req_dir, resp_dir = os.path.join(base, "requests"), os.path.join(base, "responses")
    try:
        names = sorted(n for n in os.listdir(req_dir) if n.lower().endswith(".json"))
    except OSError:
        return 0
    # Answers to plugin requests older than 15 min are of no use anymore
    # (the plugin drains them on its next run at the latest); drop them so
    # the responses folder doesn't grow forever.
    try:
        for n in os.listdir(resp_dir):
            p = os.path.join(resp_dir, n)
            try:
                if n.lower().endswith(".json") and time.time() - os.stat(p).st_mtime > 900:
                    os.remove(p)
            except OSError:
                pass
    except OSError:
        pass
    done = 0
    for n in names:
        src = os.path.join(req_dir, n)
        try:
            age = time.time() - os.stat(src).st_mtime
        except OSError:
            continue
        if age > 600:
            # The person gave up long ago (Atelier wasn't running). Answering
            # stale save_to_vault / numbering requests would act on them now,
            # so refuse them instead of acting.
            rid = os.path.splitext(n)[0]
            os.makedirs(resp_dir, exist_ok=True)
            tmp = os.path.join(resp_dir, f"{rid}.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"id": rid, "ok": False, "answered": time.strftime("%Y-%m-%d %H:%M:%S"),
                           "message": "This request sat too long (Atelier PDM wasn't running). Try again."},
                          f, indent=1)
            os.replace(tmp, os.path.join(resp_dir, f"{rid}.json"))
            try:
                os.remove(src)
            except OSError:
                pass
            continue
        claim = src + f".{os.getpid()}.working"
        try:
            os.replace(src, claim)                              # only one Atelier window handles each request
        except OSError:
            continue
        rid = os.path.splitext(n)[0]
        try:
            with open(claim, encoding="utf-8-sig") as f:      # some hosts stage writes with a BOM
                req = json.load(f)
            rid = str(req.get("id") or rid)
            out = handle_request(req)
        except Exception as e:                                  # noqa: BLE001
            log_error("plugin request")
            out = {"ok": False, "message": f"Atelier couldn't do that: {e}"}
        out.update(id=rid, answered=time.strftime("%Y-%m-%d %H:%M:%S"))
        os.makedirs(resp_dir, exist_ok=True)
        tmp = os.path.join(resp_dir, f"{rid}.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(out, f, indent=1)
        os.replace(tmp, os.path.join(resp_dir, f"{rid}.json"))
        try:
            os.remove(claim)
        except OSError:
            pass
        done += 1
    return done


def _bridge_loop():
    for d in ("requests", "responses"):
        try:
            os.makedirs(os.path.join(bridge_dir(), d), exist_ok=True)
        except OSError:
            pass
    while True:
        try:
            bridge_once()
        except Exception:                                       # noqa: BLE001
            log_error("plugin bridge")
        time.sleep(1.0)


# =============================================================================
# Install
# =============================================================================
def install(module):
    global E
    E = module
    if getattr(module, "_v29_installed", False):
        return
    module._v29_installed = True
    try:
        install_server_mode()
    except Exception:                                           # noqa: BLE001
        log_error("server mode")
    for name, key, fn in (("_rename_group", "rename_group", _rename_group), ("check_in", "check_in", check_in),
                          ("up_issue", "up_issue", up_issue)):
        if hasattr(module, name):
            ORIG[key] = getattr(module, name)
            setattr(module, name, fn)
    G = sys.modules.get("atelier_guide")
    if G is not None and "extra" in getattr(G, "ORIG", {}):
        ORIG["extra"] = G.ORIG["extra"]
        G.ORIG["extra"] = _extra
    else:
        P = sys.modules.get("atelier_pro")
        if P is not None and hasattr(P, "extra_menu_items"):
            ORIG["extra"] = P.extra_menu_items
            P.extra_menu_items = _extra
    if not os.environ.get("ATELIER_NO_BRIDGE"):
        threading.Thread(target=_bridge_loop, daemon=True, name="atelier-plugin-bridge").start()


# Main-window and dialog pieces (joined in atelier_pdm.py)
def before_dialog_show(self):
    try:
        self.after(60, lambda: fit(self, force=True))
        self.after(400, lambda: _watch(self))
    except Exception:                                       # noqa: BLE001
        pass


def after_refresh_grid(self):
    try:
        _decorate_grid(self)
    except Exception:                                       # noqa: BLE001
        log_error("drawing flags")


def after_update_identity(self):
    try:
        if E.is_admin():
            self.account_menu.add_command(label="🔗  Assemblies & drawings…", command=lambda: settings_dialog(self))
        self.account_menu.add_command(label="🖧  Server status…", command=lambda: server_status(self))
    except Exception:                                   # noqa: BLE001
        pass
