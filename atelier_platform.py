# =============================================================================
# Per-OS facts for Atelier PDM: platform flags, the per-user config folder,
# the login item ("start with the OS"), and finding a CAD program's CLI.
#
# Windows behaviour is unchanged: same %LOCALAPPDATA% paths, same Startup .bat.
# macOS gets ~/Library/Application Support and a LaunchAgents plist; Linux gets
# XDG dirs and an autostart .desktop. See PORTING.md.
# =============================================================================
import os
import shutil
import sys

WIN = sys.platform == "win32"
MAC = sys.platform == "darwin"
LINUX = sys.platform.startswith("linux")


def config_dir(app="Atelier PDM"):
    """Per-user config/state folder. Windows: %LOCALAPPDATA%\\Atelier PDM (as before)."""
    if WIN:
        return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), app)
    if MAC:
        return os.path.join(os.path.expanduser("~"), "Library", "Application Support", app)
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "atelier-pdm")


def autostart_path(app="Atelier PDM"):
    """The login-item file for this OS."""
    if WIN:
        return os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows",
                            "Start Menu", "Programs", "Startup", app + ".bat")
    if MAC:
        return os.path.join(os.path.expanduser("~"), "Library", "LaunchAgents",
                            "com.atelier.pdm.plist")
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "autostart", "atelier-pdm.desktop")


def write_autostart(on, args=("--background",), exe=None, app="Atelier PDM"):
    """Switch the login item on or off. Returns (status, message) like the app expects."""
    p = autostart_path(app)
    try:
        if on:
            exe = exe or (sys.executable if getattr(sys, "frozen", False)
                          else os.path.abspath(sys.argv[0]))
            os.makedirs(os.path.dirname(p), exist_ok=True)
            if WIN:
                with open(p, "w", encoding="utf-8", newline="") as f:
                    f.write('@echo off\r\nstart "" "%s" %s\r\n' % (exe, " ".join(args)))
            elif MAC:
                args_xml = "".join("<string>%s</string>" % a for a in args)
                with open(p, "w", encoding="utf-8") as f:
                    f.write('<?xml version="1.0" encoding="UTF-8"?>\n'
                            '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
                            '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                            '<plist version="1.0"><dict>\n'
                            '<key>Label</key><string>com.atelier.pdm</string>\n'
                            '<key>ProgramArguments</key><array><string>%s</string>%s</array>\n'
                            '<key>RunAtLoad</key><true/>\n'
                            '</dict></plist>\n' % (exe, args_xml))
            else:
                with open(p, "w", encoding="utf-8") as f:
                    f.write("[Desktop Entry]\nType=Application\nName=%s\n"
                            "Exec=%s %s\nX-GNOME-Autostart-enabled=true\n"
                            % (app, exe, " ".join(args)))
                os.chmod(p, 0o755)
        elif os.path.exists(p):
            os.remove(p)
        label = ("Windows startup" if WIN else
                 "macOS login item" if MAC else "Linux autostart entry")
        return "ok", label + (" on." if on else " off.")
    except OSError as e:
        return "error", "Could not change the startup entry: %s" % e


def find_cli(env_var, win_paths=(), names=(), extra=()):
    """Find a CAD program's CLI on any OS: env var, Windows install dirs (Windows
    only), the PATH, a macOS .app bundle, and the usual Unix bin dirs."""
    cands = []
    if env_var:
        cands.append(os.environ.get(env_var))
    if WIN:
        cands += list(win_paths)
    cands += list(extra)
    for n in names:
        w = shutil.which(n)
        if w:
            cands.append(w)
    if MAC:
        cands += [os.path.join("/Applications", n + ".app", "Contents", "MacOS", n)
                  for n in names]
    unix_dirs = ("/usr/local/bin", "/usr/bin", "/snap/bin", "/opt/solidcraft/bin",
                 os.path.join(os.path.expanduser("~"), ".local", "bin"))
    cands += [os.path.join(d, n) for d in unix_dirs for n in names]
    for c in cands:
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return shutil.which(names[0]) if names else None
