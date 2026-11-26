"""
Atelier PDM 2.10.0 - assembly structure inspector (atelier_inspect.py)
======================================================================

Right-click a part or assembly > "Inspect structure...". Atelier reads the file and writes a plain-text report
of how it is put together, then opens it. NOTHING IS CHANGED - the file is only read.

Why it exists: splitting an assembly into separate part files (and finding which drawing belongs to which part)
depends on exactly how SolidCraft stores components, occurrences and drawing sheets - and that is still
changing between SolidCraft releases. This report shows what Atelier actually finds in YOUR files, so the
extraction feature can be built and checked against real data before it is allowed to write anything.

What the report contains:
  * what kind of file it is (a zip container or plain JSON / XML) and every member inside it, with sizes
  * for each JSON member: the top-level keys, and where it finds the things that matter for extraction -
    components, occurrences, joints, drawing sheets and views, design properties and title-block fields
  * a short sample of each, with long values trimmed
Send it to whoever is helping build the extraction (with the file's name and the SolidCraft version).
"""
import json
import os
import shutil
import tempfile
import time
import zipfile

import atelier_common as C

E = None
INTEREST = ("components", "component", "occurrences", "occurrence", "instances", "joints", "mates", "sheets", "sheet",
            "drawings", "drawing", "views", "view", "design_properties", "properties", "title_block", "titleblock",
            "fields", "part_number", "revision", "timeline", "features", "bodies", "references", "externals",
            "external_references", "links", "assembly", "parts")
MAX_MEMBER_BYTES = 8 * 1024 * 1024
MAX_DEPTH = 8
SAMPLE = 6


def attach(module):
    global E
    E = module


def _short(v, n=90):
    s = json.dumps(v, ensure_ascii=False, default=str) if not isinstance(v, str) else v
    return s if len(s) <= n else s[:n - 1] + "…"


def _describe(v):
    if isinstance(v, dict):
        return f"object with {len(v)} key(s)"
    if isinstance(v, list):
        return f"list of {len(v)}"
    return f"{type(v).__name__}: {_short(v, 60)}"


def find(obj, path="$", depth=0, out=None):
    """[(path, key, value)] for every key whose name is in INTEREST (searched recursively)."""
    out = [] if out is None else out
    if depth > MAX_DEPTH:
        return out
    if isinstance(obj, dict):
        for k, v in obj.items():
            here = f"{path}.{k}"
            if str(k).lower() in INTEREST:
                out.append((here, k, v))
            if isinstance(v, (dict, list)):
                find(v, here, depth + 1, out)
    elif isinstance(obj, list):
        for i, v in enumerate(obj[:200]):
            if isinstance(v, (dict, list)):
                find(v, f"{path}[{i}]", depth + 1, out)
    return out


def report_for_json(label, obj):
    lines = [f"  JSON member: {label}"]
    if isinstance(obj, dict):
        lines.append(f"    top-level keys ({len(obj)}): " + ", ".join(list(map(str, obj))[:40]))
    elif isinstance(obj, list):
        lines.append(f"    top-level list of {len(obj)}")
    hits = find(obj)
    if not hits:
        lines.append("    (none of the keys Atelier looks for - components, occurrences, sheets, views, "
                     "design properties... - were found)")
    seen = set()
    for path, key, val in hits[:60]:
        sig = (str(key).lower(), type(val).__name__, len(val) if hasattr(val, "__len__") else 0)
        if sig in seen and len(seen) > 25:
            continue
        seen.add(sig)
        lines.append(f"    {path}  ->  {_describe(val)}")
        if isinstance(val, list):
            for item in val[:SAMPLE]:
                lines.append(f"        - {_short(item, 140)}")
        elif isinstance(val, dict):
            for k2 in list(val)[:SAMPLE]:
                lines.append(f"        {k2}: {_short(val[k2], 110)}")
    if len(hits) > 60:
        lines.append(f"    … and {len(hits) - 60} more matches")
    return lines


def inspect_file(path, shown_name=None):
    """The report text for a file on disk."""
    name = shown_name or os.path.basename(path)
    lines = [f"Atelier structure report - {name}", f"Atelier PDM {C.VERSION} · {time.strftime('%Y-%m-%d %H:%M:%S')}",
             f"File size: {os.path.getsize(path):,} bytes", "This report only reads the file; nothing was changed.", ""]
    try:
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as z:
                infos = z.infolist()
                lines.append(f"Container: zip archive with {len(infos)} member(s)")
                for zi in infos[:200]:
                    lines.append(f"  {zi.file_size:>10,}  {zi.filename}")
                if len(infos) > 200:
                    lines.append(f"  … {len(infos) - 200} more")
                lines.append("")
                for zi in infos:
                    low = zi.filename.lower()
                    if zi.is_dir() or zi.file_size > MAX_MEMBER_BYTES:
                        continue
                    if low.endswith(".json"):
                        try:
                            lines += report_for_json(zi.filename, json.loads(z.read(zi).decode("utf-8-sig")))
                        except (ValueError, UnicodeDecodeError):
                            lines.append(f"  JSON member {zi.filename}: couldn't be read as JSON")
                    elif low.endswith(".xml"):
                        txt = z.read(zi).decode("utf-8", "replace")
                        lines.append(f"  XML member: {zi.filename}  ({len(txt):,} characters) - first lines:")
                        lines += ["    " + ln[:140] for ln in txt.splitlines()[:12]]
        else:
            with open(path, "rb") as f:
                raw = f.read(MAX_MEMBER_BYTES + 1)
            if len(raw) > MAX_MEMBER_BYTES:
                lines.append("Plain file larger than 8 MB - not read.")
            else:
                text = raw.decode("utf-8-sig", "replace")
                if text.lstrip().startswith(("{", "[")):
                    lines.append("Container: plain JSON")
                    try:
                        lines += report_for_json(name, json.loads(text))
                    except ValueError:
                        lines.append("  It looks like JSON but couldn't be parsed.")
                else:
                    lines.append("Container: not a zip archive and not JSON. First bytes:")
                    lines.append("  " + repr(raw[:120]))
    except (OSError, zipfile.BadZipFile) as e:
        lines.append(f"Couldn't read the file: {e}")
    return "\n".join(lines) + "\n"


def inspect_vault_file(name):
    """Report for a vault file (decrypted copy if needed), written to <working folder>\\_Inspect. Returns
    (level, message, report path)."""
    info = E.INDEX.files.get(name)
    if not info:
        return "error", f"'{name}' isn't in the vault.", None
    base = os.path.join(E.LOCAL_WORKSPACE, "_tmp")
    os.makedirs(base, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="inspect_", dir=base)
    try:
        local = os.path.join(tmp, name)
        (getattr(E, "vault_copy", None) or shutil.copy2)(info.path, local)
        text = inspect_file(local, name)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    out_dir = os.path.join(E.LOCAL_WORKSPACE, "_Inspect")
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, os.path.splitext(name)[0] + " - structure.txt")
    with open(out, "w", encoding="utf-8") as f:
        f.write(text)
    return "ok", f"Structure report written: {out}", out


def install(module):
    global E
    E = module
    attach(module)
