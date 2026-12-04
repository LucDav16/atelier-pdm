# Porting Atelier PDM to Linux and macOS

Status: foundation done (this branch). The app is Python + tkinter + PyInstaller,
so the same source builds on all three OSes; what differs is where things live
and how programs are found. Windows behaviour is unchanged.

## Already portable
- All file paths in the app are built with `os.path.join` (vault, bridge
  `<working folder>/_Atelier/plugin`, settings), so they follow the host OS.
- All win32-only calls are guarded (`if sys.platform == "win32"` / `if WIN:`):
  registry scanning (`atelier_finder.py`), window tracking DLLs
  (`atelier_panel.py`), AppUserModelID/STARTUPINFO (`atelier_launcher.py`).
- The SolidCraft plugin is a wasm component: it runs unchanged wherever
  SolidCraft runs (Windows, macOS, Linux all ship it). Only its *grant* points
  at the working folder, which is per-machine anyway.
- The PhysCAD plugin is plain JS against PhysCAD's documented apiVersion 1
  guide (PhysCAD ships for Windows, macOS and Linux); its path handling accepts
  both `/` and `\`.

## Done in this branch
- New `atelier_platform.py`: platform flags, `config_dir()`
  (Win `%LOCALAPPDATA%\Atelier PDM`, mac `~/Library/Application Support/Atelier PDM`,
  Linux `$XDG_CONFIG_HOME/atelier-pdm`), `write_autostart()` (Win Startup .bat,
  mac LaunchAgents plist, Linux XDG autostart .desktop) and `find_cli()`
  (env var, Windows dirs, PATH, macOS .app bundles, Unix bin dirs).
- Wired in: error-log/config base in `atelier_access.py`, `atelier_flow.py`,
  `atelier_layout.py`, `atelier_panel.py`; the Administration "start with the OS"
  tick-box in `atelier_pdm.py`; SolidCraft CLI discovery in `atelier_v210.py`
  (`SOLIDCRAFT_CLI` still wins everywhere).

## To build on Linux / macOS
- `python3 -m pip install -r requirements.txt` (tkinter ships with the OS
  Python on macOS; on Linux `apt install python3-tk`), then
  `pyinstaller atelier.spec` — produce a portable folder/zip, plus a `.desktop`
  launcher (Linux) or `.app` bundle (mac). `installer.iss`/`build.bat` are
  Windows-only and stay that way.
- Tray icon: pystray needs an AppIndicator on Linux (`libappindicator`) and
  pyobjc on macOS; `atelier_tray.py` already degrades gracefully if missing.
- SolidCraft CLI on Linux/macOS comes from the `solidcraft-cli-*-linux/macos`
  packages; put it on PATH or set `SOLIDCRAFT_CLI`.

## Remaining / test matrix (needs real machines)
- Run the app on Ubuntu (GNOME) and macOS: first-run setup, vault linking,
  bridge to both plugins, tray show/hide, login item, Split Assembly via the
  native CLI, check-in/out locking.
- Windows-only features that simply no-op elsewhere: window tracking of CAD
  apps (Alt+Tab detection), registry-based CAD discovery (Linux/mac use PATH and
  standard install dirs via `atelier_finder`'s `from_path`), dark titlebar.
- Vault folders are plain folders, so a vault on a NAS works from all OSes;
  file locks are advisory files in the vault, which are cross-platform.
