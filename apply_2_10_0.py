r"""
Atelier PDM 2.10.0 - apply the update to your repository  (apply_2_10_0.py)
===========================================================================

Run from anywhere:

    py apply_2_10_0.py                      (asks where your atelier-pdm folder is; default C:\Dev\atelier-pdm)
    py apply_2_10_0.py C:\Dev\atelier-pdm   (or give the folder)
    py apply_2_10_0.py C:\Dev\atelier-pdm --check     (shows what it would do, changes nothing)

What it does to the repository (it needs 2.9.5 - atelier_fix295.py - to be there already):
  1. copies the new modules into it:  atelier_common, atelier_exports, atelier_projects, atelier_libshare,
     atelier_inspect, atelier_v210_ui, atelier_v210
  2. atelier_cam.py        adds the 2.10.0 hook at the end (the same way every earlier update was added)
  3. atelier.spec          adds the new modules to the installer's hidden imports
  4. installer.iss, build.bat, README.md, CHANGELOG.md     version 2.9.5 -> 2.10.0
  5. tests\                the 2.10.0 tests (run tests\run_all.py)
  6. docs\                 the 2.10.0 guide (PDF) and release notes

It never deletes anything, keeps line endings as they were, and is safe to run twice. Your vault, settings and
atelier_config.json are not touched.
"""
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
VERSION = "2.10.0"
MODULES = ["atelier_common.py", "atelier_exports.py", "atelier_projects.py", "atelier_libshare.py",
           "atelier_inspect.py", "atelier_v210_ui.py", "atelier_v210.py"]
HIDDEN = ["atelier_common", "atelier_exports", "atelier_projects", "atelier_libshare", "atelier_inspect",
          "atelier_v210_ui", "atelier_v210"]
MARK = "# 2.10.0 - "
TAIL = '''

# =============================================================================
# 2.10.0 - automatic STEP/STL, project versions, shared libraries, simplified panel (atelier_v210.py)
# =============================================================================
try:
    import atelier_v210 as _v210
    _install_before_210 = install

    def install(module):
        _install_before_210(module)
        _v210.install(module)
except ImportError:
    _v210 = None
'''
CHANGELOG_ROW = ("| 2.10.0 | Companion panel: vault browser replaced by an Open Atelier PDM button; automatic STEP and STL "
                 "for parts; optional project versions with restore and branches; shared component libraries; "
                 "assembly structure inspector |")


def read(path):
    with open(path, "rb") as f:
        raw = f.read()
    text = raw.decode("utf-8-sig") if raw.startswith(b"\xef\xbb\xbf") else raw.decode("utf-8", errors="replace")
    return text, ("\r\n" if b"\r\n" in raw else "\n"), raw.startswith(b"\xef\xbb\xbf")


def write(path, text, nl, bom=False):
    text = text.replace("\r\n", "\n").replace("\n", nl)
    with open(path, "wb") as f:
        f.write((b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8"))


class Plan:
    def __init__(self, root, check):
        self.root, self.check, self.done, self.warn = root, check, [], []

    def say(self, ok, text):
        self.done.append(("  ok   " if ok else "  skip ") + text)

    def edit(self, name, fn):
        path = os.path.join(self.root, name)
        if not os.path.isfile(path):
            self.warn.append(f"{name} isn't in the repository - skipped.")
            return
        text, nl, bom = read(path)
        new, note = fn(text)
        if new is None:
            self.say(False, f"{name}: {note}")
            return
        if not self.check:
            write(path, new, nl, bom)
        self.say(True, f"{name}: {note}")


def edit_cam(text):
    if "atelier_v210" in text:
        return None, "already has the 2.10.0 hook"
    if "atelier_fix295" not in text:
        raise SystemExit("atelier_cam.py doesn't have the 2.9.5 hook (atelier_fix295). Update to 2.9.5 first.")
    return text.rstrip("\n") + "\n" + TAIL, "added the 2.10.0 hook"


def edit_spec(text):
    if "atelier_v210" in text:
        return None, "already lists the 2.10.0 modules"
    items = ", ".join(f'"{m}"' for m in HIDDEN)
    new, n = re.subn(r'("atelier_fix295")(\s*[,\]])', lambda m: m.group(1) + ", " + items + m.group(2), text, count=1)
    if not n:
        return None, ('couldn\'t find "atelier_fix295" in the hidden imports - add these by hand: ' + items)
    return new, "added the 2.10.0 modules to the hidden imports"


def edit_iss(text):
    new, n = re.subn(r'(#define\s+AppVersion\s+")[^"]+(")', r"\g<1>" + VERSION + r"\g<2>", text)
    if not n:
        return None, "no '#define AppVersion' line found"
    return (new, f"version set to {VERSION}") if new != text else (None, f"already {VERSION}")


def edit_bat(text):
    new = re.sub(r"AtelierPDM-Setup-[0-9][0-9.]*\.exe", f"AtelierPDM-Setup-{VERSION}.exe", text)
    return (new, f"installer name {VERSION}") if new != text else (None, f"already {VERSION}")


def edit_readme(text):
    new = re.sub(r"(Version:\s*\*\*)[0-9][0-9.]*(\*\*)", r"\g<1>" + VERSION + r"\g<2>", text)
    return (new, f"version {VERSION}") if new != text else (None, "no version line to change")


def edit_changelog(text):
    if "| 2.10.0 |" in text:
        return None, "already has a 2.10.0 row"
    lines = text.split("\n")
    for i, ln in enumerate(lines):
        if re.match(r"^\|\s*-{2,}", ln):
            lines.insert(i + 1, CHANGELOG_ROW)
            return "\n".join(lines), "added the 2.10.0 row"
    return text.rstrip("\n") + "\n\n" + CHANGELOG_ROW + "\n", "added the 2.10.0 row"


def copy_files(plan, src_dir, dst_dir, names=None, label=""):
    if not os.path.isdir(src_dir):
        plan.warn.append(f"{label or src_dir} is missing from this download.")
        return
    os.makedirs(dst_dir, exist_ok=True) if not plan.check else None
    for n in (names or sorted(os.listdir(src_dir))):
        s = os.path.join(src_dir, n)
        if not os.path.isfile(s) or n.endswith(".pyc"):
            continue
        d = os.path.join(dst_dir, n)
        same = os.path.isfile(d) and open(s, "rb").read() == open(d, "rb").read()
        if not same and not plan.check:
            shutil.copy2(s, d)
        plan.say(not same, f"{os.path.relpath(d, plan.root)}" + (" (unchanged)" if same else ""))


def find_repo(arg):
    cands = [arg] if arg else []
    cands += [os.getcwd(), r"C:\Dev\atelier-pdm"]
    for c in cands:
        if c and os.path.isfile(os.path.join(c, "atelier_pdm.py")) and os.path.isfile(os.path.join(c, "atelier_cam.py")):
            return os.path.abspath(c)
    return None


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    check = "--check" in sys.argv
    root = find_repo(args[0] if args else None)
    if not root and sys.stdin and sys.stdin.isatty():
        try:
            typed = input(r"Where is your atelier-pdm folder? [C:\Dev\atelier-pdm]: ").strip().strip('"')
        except EOFError:
            typed = ""
        root = find_repo(typed or r"C:\Dev\atelier-pdm")
    if not root:
        print("Couldn't find the repository (a folder with atelier_pdm.py and atelier_cam.py).")
        print("Run:  py apply_2_10_0.py C:\\path\\to\\atelier-pdm")
        return 1
    print(f"Atelier PDM {VERSION} - {'checking' if check else 'updating'}: {root}\n")
    if not os.path.isfile(os.path.join(root, "atelier_fix295.py")):
        print("This looks older than 2.9.5 (atelier_fix295.py is missing). Update to 2.9.5 first.")
        return 1
    plan = Plan(root, check)
    mods = os.path.join(HERE, "modules")
    missing = [m for m in MODULES if not os.path.isfile(os.path.join(mods, m))]
    if missing:
        print("This download is incomplete - missing: " + ", ".join(missing))
        return 1
    copy_files(plan, mods, root, MODULES, "modules")
    plan.edit("atelier_cam.py", edit_cam)
    plan.edit("atelier.spec", edit_spec)
    plan.edit("installer.iss", edit_iss)
    plan.edit("build.bat", edit_bat)
    plan.edit("README.md", edit_readme)
    plan.edit("CHANGELOG.md", edit_changelog)
    copy_files(plan, os.path.join(HERE, "tests"), os.path.join(root, "tests"), label="tests")
    copy_files(plan, os.path.join(HERE, "docs"), os.path.join(root, "docs"), label="docs")
    print("\n".join(plan.done))
    for w in plan.warn:
        print("  note " + w)
    if check:
        print("\n(--check: nothing was changed.)")
        return 0
    print(f"""
Done. Next:
  1. Try it from source:      cd "{root}"   then   py atelier_launcher.py
     (the header should say v{VERSION}; account menu > Automation & projects…)
  2. Run the tests (optional): py tests\\run_all.py
  3. GitHub Desktop: review the changes, commit "Atelier PDM {VERSION}", push.
  4. GitHub: Actions > Build installer > Run workflow, then attach the new .exe to a Release.""")
    return 0


if __name__ == "__main__":
    code = 1
    try:
        code = main()
    except SystemExit as e:
        print(e)
    except Exception as e:                                       # noqa: BLE001
        print(f"\nSomething went wrong: {e}")
    if sys.stdin and sys.stdin.isatty():
        input("\nPress Enter to close...")
    sys.exit(code)
