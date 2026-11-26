"""
Atelier PDM 2.10.0 - shared component libraries (atelier_libshare.py)
=====================================================================

OPTIONAL (Automation & projects > "Enable shared component libraries"; off by default).

Lets one Atelier vault hand a library of standard parts (bearings, fasteners, motors, pneumatics...) to another
vault - a colleague's, another company's, a supplier's - as a single package file, with no server needed.

    Publish:   pick a vault folder  ->  <Library>.atelierlib  (a zip: the files, plus a manifest with each file's
               hash, the publisher's name and a revision number that goes up each time you publish)
    Install:   open a .atelierlib  ->  it is unpacked into  Standard Parts Library\\<Library>  where the engine
               treats it as READ-ONLY (assemblies can use the parts; nobody can edit them by accident)
    Update:    install a newer package of the same library: changed files are replaced, files the publisher
               removed are moved to _History\\_Deleted, nothing else is touched
    Exchange folder (optional): a shared folder - OneDrive, a network share - where libraries are published and
               where other vaults look for them (Shared libraries window > Look in exchange folder).

Safety: a package can only contain CAD / mesh / document files Atelier already handles (no programs or scripts),
every file is checked against its hash before anything is changed, paths can't escape the library folder, and a
package whose file names clash with parts already in your vault is refused.

Modes: private (default - nothing leaves the vault) and shared read-only (publish / install). Collaborative
editing of a shared library by several vaults isn't supported - each library has one publisher.
"""
import hashlib
import json
import os
import re
import shutil
import tempfile
import time
import zipfile

import atelier_common as C

E = None
PKG_EXT = ".atelierlib"
MANIFEST = "manifest.json"
META = ".atelierlib.json"
FORMAT = "atelier-library"
MAX_PACKAGE_FILES = 20000


def attach(module):
    global E
    E = module


def enabled():
    return C.flag("lib_share")


def lib_root():
    return E.STANDARD_LIB_DIR


def safe_name(s):
    return re.sub(r'[\\/:*?"<>|]+', "-", (s or "").strip()).strip(" .")[:60]


def allowed_exts():
    return {e.lower() for e in set(E.VAULT_EXTS) | set(E.DERIVED_EXTS)} - {".exe", ".bat", ".cmd", ".py", ".ps1", ".vbs",
                                                                           ".dll", ".msi", ".lnk", ".js"}


def _copier():
    return getattr(E, "vault_copy", None) or shutil.copy2


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


# ---------------------------------------------------------------------------- publishing
def folder_files(folder_abs):
    exts = allowed_exts()
    out = []
    for root, dirs, names in os.walk(folder_abs):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for n in sorted(names):
            if n.startswith(".") or n.lower().endswith((".partial", ".tmp", ".enc-tmp")):
                continue
            if os.path.splitext(n)[1].lower() in exts:
                out.append(os.path.join(root, n))
    return out


def publisher_name():
    return C.get("lib_publisher").strip() or getattr(E, "HOST_NAME", "") or "Atelier user"


def exchange_dir():
    d = C.get("lib_exchange").strip()
    return d if d and os.path.isdir(d) else ""


def next_revision(name):
    key = "lib_rev_" + re.sub(r"\W+", "_", name.lower())
    try:
        n = int(E.get_setting(key, "0") or 0) + 1
    except ValueError:
        n = 1
    return key, n


def publish(folder_rel, name=None, dest_dir=None):
    """Packs a vault folder. Returns (level, message, package path or None)."""
    folder_abs = E.folder_abs(folder_rel)
    if not os.path.isdir(folder_abs) or E.is_under(folder_abs, E.HISTORY_DIR):
        return "error", "Choose a folder inside the vault.", None
    files = folder_files(folder_abs)
    if not files:
        return "error", "That folder has no CAD, mesh or document files to share.", None
    if len(files) > MAX_PACKAGE_FILES:
        return "error", f"That's {len(files):,} files - split it into smaller libraries.", None
    dest_dir = dest_dir or exchange_dir()
    if not dest_dir or not os.path.isdir(dest_dir):
        return "error", "Choose a folder to publish into (or set the exchange folder in Automation & projects).", None
    name = safe_name(name or os.path.basename(folder_abs.rstrip("\\/")))
    if not name:
        return "error", "Give the library a name.", None
    key, rev = next_revision(name)
    tmp = tempfile.mkdtemp(prefix="lib_", dir=os.path.join(E.LOCAL_WORKSPACE, "_tmp")
                           if os.path.isdir(os.path.join(E.LOCAL_WORKSPACE, "_tmp")) else None)
    out = os.path.join(dest_dir, name + PKG_EXT)
    try:
        entries = []
        part = out + ".partial"
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
            for src in files:
                rel = os.path.relpath(src, folder_abs).replace("\\", "/")
                plain = os.path.join(tmp, "f")
                if os.path.exists(plain):
                    os.remove(plain)
                _copier()(src, plain)                            # decrypted if the vault is encrypted
                entries.append({"path": rel, "hash": _sha(plain), "size": os.path.getsize(plain)})
                z.write(plain, "files/" + rel)
            z.writestr(MANIFEST, json.dumps({
                "format": FORMAT, "version": 1, "name": name, "publisher": publisher_name(),
                "published": time.strftime("%Y-%m-%d %H:%M:%S"), "revision": rev, "files": entries}, indent=1))
        os.replace(part, out)
    except OSError as e:
        return "error", f"Couldn't write the package: {e.strerror or e}", None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        if os.path.exists(out + ".partial"):
            try:
                os.remove(out + ".partial")
            except OSError:
                pass
    E.set_setting(key, rev)
    E.log_audit("[libraries]", "Library Published", str(rev), f"{name}: {len(entries)} files -> {out}")
    return "ok", f"Published '{name}' revision {rev} ({len(entries)} files) to {out}.", out


# ---------------------------------------------------------------------------- reading packages
def read_package(path):
    """The package's manifest, checked. Raises ValueError with a plain-English reason."""
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as e:
        raise ValueError(f"'{os.path.basename(path)}' isn't a readable library package ({e}).") from None
    with z:
        try:
            mf = json.loads(z.read(MANIFEST).decode("utf-8"))
        except (KeyError, ValueError):
            raise ValueError("The package has no readable manifest.") from None
        if mf.get("format") != FORMAT or int(mf.get("version", 0)) != 1:
            raise ValueError("This isn't an Atelier library package (or it's from a newer version of Atelier).")
        name = safe_name(mf.get("name", ""))
        if not name:
            raise ValueError("The package has no library name.")
        mf["name"] = name
        files = mf.get("files")
        if not isinstance(files, list) or not files or len(files) > MAX_PACKAGE_FILES:
            raise ValueError("The package's file list is empty or too long.")
        exts, seen, members = allowed_exts(), set(), set(z.namelist())
        for f in files:
            p = str(f.get("path", "")).replace("\\", "/")
            parts = p.split("/")
            if (not p or p.startswith("/") or ":" in p or any(x in ("", ".", "..") for x in parts)
                    or any(x.startswith(".") for x in parts)):
                raise ValueError(f"The package contains an unsafe file path: {p!r}.")
            if os.path.splitext(p)[1].lower() not in exts:
                raise ValueError(f"The package contains a file type Atelier won't install: {os.path.basename(p)}.")
            if p.lower() in seen:
                raise ValueError(f"The package lists '{p}' twice.")
            seen.add(p.lower())
            if "files/" + p not in members or not re.fullmatch(r"[0-9a-f]{64}", str(f.get("hash", ""))):
                raise ValueError(f"The package is damaged: '{p}' is missing or has no hash.")
            f["path"] = p
    return mf


def installed():
    """{name: meta} for libraries installed from packages."""
    out = {}
    try:
        for n in sorted(os.listdir(lib_root()), key=str.lower):
            m = os.path.join(lib_root(), n, META)
            if os.path.isfile(m):
                try:
                    with open(m, encoding="utf-8") as f:
                        out[n] = json.load(f)
                except (OSError, ValueError):
                    pass
    except OSError:
        pass
    return out


def list_exchange(folder=None):
    """Packages in the exchange folder: [{'path','name','publisher','revision','published','files','error'}]."""
    folder = folder or exchange_dir()
    out = []
    if not folder or not os.path.isdir(folder):
        return out
    for n in sorted(os.listdir(folder), key=str.lower):
        if not n.lower().endswith(PKG_EXT):
            continue
        p = os.path.join(folder, n)
        try:
            mf = read_package(p)
            out.append({"path": p, "name": mf["name"], "publisher": mf.get("publisher", ""),
                        "revision": int(mf.get("revision", 1)), "published": mf.get("published", ""),
                        "files": len(mf["files"]), "error": ""})
        except ValueError as e:
            out.append({"path": p, "name": n, "publisher": "", "revision": 0, "published": "", "files": 0,
                        "error": str(e)})
    return out


def update_status(pkg, have):
    """'new', 'update', 'current' or 'other publisher' for a package against what's installed."""
    meta = have.get(pkg["name"])
    if not meta:
        return "new"
    if meta.get("publisher") and pkg["publisher"] and meta["publisher"] != pkg["publisher"]:
        return "other publisher"
    return "update" if pkg["revision"] > int(meta.get("revision", 0)) else "current"


# ---------------------------------------------------------------------------- installing
def install_package(path, force=False):
    """Installs or updates a library package. Returns (level, message)."""
    try:
        mf = read_package(path)
    except ValueError as e:
        return "error", str(e)
    name = mf["name"]
    target = os.path.join(lib_root(), name)
    meta_path = os.path.join(target, META)
    old = {}
    if os.path.isfile(meta_path):
        try:
            with open(meta_path, encoding="utf-8") as f:
                old = json.load(f)
        except (OSError, ValueError):
            old = {}
    rev = int(mf.get("revision", 1))
    if old and not force:
        if old.get("publisher") and mf.get("publisher") and old["publisher"] != mf["publisher"]:
            return "error", (f"'{name}' is already installed from '{old['publisher']}', and this package is from "
                             f"'{mf['publisher']}'. Rename the library or remove the installed one first.")
        if int(old.get("revision", 0)) >= rev:
            return "info", f"'{name}' revision {old.get('revision')} is already installed - nothing to update."
    elif os.path.isdir(target) and any(os.scandir(target)) and not old:
        return "error", f"The folder '{name}' already exists in the Standard Parts Library and wasn't installed from " \
                        "a package. Rename the library or move the existing folder first."
    E.INDEX.refresh()
    clash = []
    for f in mf["files"]:
        base = os.path.basename(f["path"])
        info = E.INDEX.files.get(base)
        if info and not E.is_under(info.path, target):
            clash.append(f"{base} ({info.folder})")
    if clash:
        return "error", ("These parts are already in your vault under the same file name, so the library can't be "
                         "installed: " + ", ".join(clash[:5]) + ("…" if len(clash) > 5 else "") + ".")
    incoming = tempfile.mkdtemp(prefix="lib_in_", dir=os.path.join(E.LOCAL_WORKSPACE, "_tmp")
                                if os.path.isdir(os.path.join(E.LOCAL_WORKSPACE, "_tmp")) else None)
    try:
        staged = []
        with zipfile.ZipFile(path) as z:                          # 1. unpack and verify everything first
            for f in mf["files"]:
                dst = os.path.join(incoming, *f["path"].split("/"))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with z.open("files/" + f["path"]) as src, open(dst, "wb") as out:
                    shutil.copyfileobj(src, out)
                if _sha(dst) != f["hash"]:
                    return "error", f"'{f['path']}' in the package is damaged (its hash doesn't match). Nothing was installed."
                staged.append((f, dst))
        added = changed = same = 0
        os.makedirs(target, exist_ok=True)                        # 2. apply
        for f, src in staged:
            dst = os.path.join(target, *f["path"].split("/"))
            if os.path.isfile(dst) and E.get_file_hash(dst) == f["hash"]:
                same += 1
                continue
            existed = os.path.isfile(dst)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            part = dst + ".partial"
            _copier()(src, part)                                  # encrypted if the vault is encrypted
            os.replace(part, dst)
            if existed:
                changed += 1
            else:
                added += 1
        removed = []
        keep = {f["path"].lower() for f in mf["files"]}
        for f in old.get("files", []):
            if f["path"].lower() not in keep:
                gone = os.path.join(target, *f["path"].split("/"))
                if os.path.isfile(gone):
                    arch = os.path.join(E.DELETED_DIR, f"{time.strftime('%Y%m%d_%H%M%S')}_{name}_library")
                    os.makedirs(arch, exist_ok=True)
                    shutil.move(gone, os.path.join(arch, os.path.basename(gone)))
                    removed.append(f["path"])
        meta = {"name": name, "publisher": mf.get("publisher", ""), "revision": rev, "published": mf.get("published", ""),
                "installed": time.strftime("%Y-%m-%d %H:%M:%S"), "source": path,
                "files": [{"path": f["path"], "hash": f["hash"]} for f in mf["files"]]}
        with open(meta_path + ".partial", "w", encoding="utf-8") as fh:
            json.dump(meta, fh, indent=1)
        os.replace(meta_path + ".partial", meta_path)
    except OSError as e:
        return "error", f"Couldn't install the library: {e.strerror or e}"
    finally:
        shutil.rmtree(incoming, ignore_errors=True)
    E.INDEX.refresh()
    E.log_audit("[libraries]", "Library Installed", str(rev), f"{name} from {mf.get('publisher', '?')}: "
                f"{added} new, {changed} updated, {len(removed)} removed")
    verb = "Updated" if old else "Installed"
    text = f"{verb} '{name}' revision {rev} from {mf.get('publisher') or 'unknown'}: {added} new, {changed} updated"
    if removed:
        text += f", {len(removed)} removed (moved to _History\\_Deleted)"
    return "ok", text + "."


def install(module):
    """Engine hook (same convention as the other 2.10.0 modules)."""
    global E
    E = module
    attach(module)
