# Atelier PDM 2.10.0 - release notes (beta)

Everything below is switched on or off by an administrator in **account menu › Automation & projects…** and applies to
everyone using the vault. Only automatic STEP/STL for parts is on by default; every other new feature is off until
you tick it.

## What's new

| Feature | Default | Where |
|---|---|---|
| Companion panel: vault browser replaced by an **Open Atelier PDM** button; the 3D preview gets the space | on | SolidCraft and PhysCAD panels |
| Automatic **STEP** (and STL) for parts on check-in | on | Automation & projects |
| **Project versions**: snapshot, open read-only, restore, automatic versions | off | Toolbar / account menu / right-click |
| **Branches** (experimental) | off | Project versions › Branch |
| **Shared component libraries**: publish / install a library package | off | Account menu › Shared libraries |
| **Inspect structure**: read-only report of how an assembly is built | always available | Right-click a part or assembly |

## Companion panel
The bottom half of the panel (vault tree, search, My check-outs, Recent) is gone - there isn't room for it beside a CAD
window. In its place is one button, **Open Atelier PDM**: it brings the main window to the front if it is already open
(including when minimised) and starts it otherwise. The tucked-away strip's search icon does the same. Both the
SolidCraft and PhysCAD panels use the same code, so both change.

## STEP and STL with each part
On check-in a **part** also gets `<part>.step` next to it (and the `.stl` it already got for the 3D preview).
* SolidCraft / FreeCAD files are converted by their command-line tools **in the background**, so check-in isn't held up.
  If it fails, the check-in still succeeds and you get a warning; *Regenerate STEP / STL* (right-click) retries.
* PhysCAD can't be driven from outside: export a STEP with the same name into your working folder before checking in and
  it is saved with the part.
* Parts only by default; *Include assemblies* adds them. A file is an assembly if its number is an assembly number or it
  refers to other CAD files.
* Only regenerated when the geometry changed; the previous STEP is kept in `_History`.
* Generated STEPs move, rename and delete together with their part. *Export STEP & PDF* still produces the supplier copies
  (named from your pattern) in `Manufacturing_Output`.

## Project versions (optional)
A history for a whole project folder, above the per-file revisions (which are unchanged).
* **Create version** snapshots what is checked in: files, contents and part revisions. A, B, C…
* What's included: part/assembly files always; drawings, imported/other files, manufacturing files by tick box.
* **Open read-only copy** unpacks a version into your working folder.
* **Restore** (administrators): safety version of today's state first; every replaced file archived in `_History`; files
  checked out by someone, or frozen by the release workflow, are skipped and listed; the result is a **new** version, so
  earlier versions all remain. Optional: move files that weren't in that version to `_History\_Deleted`.
* **Automatic versions** after check-ins, at most once every N minutes per project.
* **Branches** (experimental): start from a version, record new versions on the branch, switch between branches. No merging.
* Stored once by content in `_Snapshots` (unchanged files cost nothing extra; encrypted vaults stay encrypted).
* Part and drawing revisions stay independent: nothing here changes a revision.

## Shared component libraries (optional)
Publish a vault folder as a `.atelierlib` package; install one from another vault into the Standard Parts Library
(read-only). Update replaces changed files and archives removed ones. Packages hold only CAD/mesh/document files, every file
is hash-checked before anything changes, paths can't escape the library folder, and a package that clashes with existing
parts is refused. An optional *exchange folder* (OneDrive, network share) is where libraries are published and found.

## Inspect structure
Writes a plain-text report of a part/assembly's internal structure (components, occurrences, drawing sheets, title-block
fields) to `<working folder>\_Inspect`. It only reads the file. It exists so the next step - splitting SolidCraft
assemblies into separate part files with their drawings - can be built against real files.

## Not in 2.10.0 (honest list)
* **Splitting an assembly into part files and linking drawings** - needs the Inspect report from a real assembly first.
* A **Drawing** column in the file list.
* Per-project overrides of the project-version options (they are vault-wide).
* Collaborative editing of a shared library by several vaults (each library has one publisher).
* Onshape connection, e-mail notifications.

## Upgrading
`py apply_2_10_0.py C:\Dev\atelier-pdm` (needs 2.9.5), commit, run **Actions › Build installer**. Existing vaults need no
migration: new tables (`export_state`, `project_versions`, `project_state`, `snapshot_hashes`) are created on first use.

## Testing status
Logic is tested against the real 2.9.5 `atelier_pdm.py` / `atelier_panel.py` with a stand-in for tkinter (`py tests\run_all.py`).
**Not yet tested on a real Windows desktop:** how the panel and the three new windows look, bringing the main window to the
front, and real SolidCraft / FreeCAD conversions. Not tested against the Atelier server (server mode) - the new code uses only
SQL features the engine itself already uses.
