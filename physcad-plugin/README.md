# Atelier PDM â€” PhysCAD plugin (v1.6.0)

A PhysCAD plugin that shows a part's properties (part number, part name,
description, revision, project) in a right-hand panel, links to your
Atelier PDM vault, and works the vault: open files, check them out and in,
and ask Atelier for the next part number.

Built strictly against the official Plugin Guide:
https://physcad.io/plugin-guide/index.html (apiVersion **1**).

## Files

| File         | What it is                                              |
| ------------ | ------------------------------------------------------- |
| `plugin.json`| Manifest: id, name, version, permissions, panel entry.  |
| `main.js`    | Commands (properties, vault link, bridge requests) and the toolbar button. |
| `panel.html` | The panel layout (PhysCAD UI kit: `pc-row`, `button.primary`). |
| `panel.js`   | Panel logic â€” all event wiring lives here (inline `onclick` does not run in PhysCAD panels). |
| `icon.svg`   | Toolbar/panel icon.                                     |

## Install (Developer mode)

1. In PhysCAD open **Preferences â†’ Labs** and turn on **Third-party plugins**.
2. Keep this folder as it is (a plain folder â€” no zipping needed for development).
3. In **Preferences â†’ Plugins**, click **Developer: load from folderâ€¦** and pick
   this folder (`physcad-plugin`).
4. Edit any file and PhysCAD reloads the plugin on save; errors appear under the
   plugin in Preferences â†’ Plugins.

To distribute later: zip the folder's **contents** (plugin.json at the top level
of the zip) and rename the file to `atelier-pdm.physcadplugin`, then install with
**Preferences â†’ Plugins â†’ Install pluginâ€¦** (unsigned plugins show a warning).

## Linking to the vault (and why Atelier must be set up)

The plugin is linked to the vault Atelier is set up with â€” it does not guess:

1. **Link to Atelierâ€¦** asks you to pick the vault folder (the one Atelier was
   set up with, e.g. `C:\Atelier test vault`). The plugin accepts it only if
   Atelier's status file (`atelier_status.json`) is in it â€” so the panel works
   only where Atelier PDM is installed and set up. The link is remembered.
2. The status file (refreshed by the Atelier app on every vault change) tells
   the plugin who is signed in, every file's lock and revision, and where the
   **plugin bridge** lives (`<working folder>\_Atelier\plugin`).
3. Actions are small JSON requests the plugin writes into the bridge's
   `requests` folder; the running Atelier app answers in `responses` about
   once a second. No network, no ports â€” just files PhysCAD already lets the
   plugin use (documented `physcad.files.read` / `physcad.files.write`).

If Atelier isn't running, requests time out after ~8 s with "Is the Atelier
app running on this PC?".

## Folder approval (PhysCAD's rule)

PhysCAD only lets a plugin read or write in folders the person has approved
with `physcad.files.pickFolder` â€” the choice is remembered per plugin. The
vault folder is approved when you link it; Atelier's **plugin bridge** lives
outside the vault, in the working folder (`â€¦\_Atelier\plugin`), so the first
bridge call needs one more approval. The plugin handles this itself: when
PhysCAD refuses a path, it shows a folder dialog asking for the working
folder (e.g. `C:\Design Files`) and retries. This happens at most once per
folder, because PhysCAD remembers approved folders per plugin.

## What works

- **Part properties** â€” reads the current document with the documented
  `physcad.model.document()` call (defensively: the guide does not document
  the return shape, so several common field spellings are checked).
- **Save to document** button â†’ persists via the documented `physcad.storage`
  API (see "Not yet wired" for document write-back).
- **Vault browser** with each file's check-out state
  (Available / Checked out to you / Out Â· name).
- **Open** â€” Atelier prepares the copy (check-out, sandbox copy) and the plugin loads it into the running PhysCAD itself with document.open {path}, so Open works whether PhysCAD just started or has been open for hours
  copy if you have it checked out, otherwise a protected read-only copy
  (`_ReadOnly`), opened in its CAD program by Atelier itself.
- **Check Out / Check In / Undo** â€” through the bridge, exactly as the
  desktop app's own buttons do (the answer's message is shown as a toast).
- **Auto part numbering** â€” navigate the browser into a project's Parts (or
  Assemblies) folder and click **Next part number** to preview the next
  number from the vault's numbering scheme, or **Reserve it** to allocate it
  for real. The number is filled into the Part number field.
- **Save changes** â€” the open document is written over the part it belongs to (checked out to you): same file, same part number, no new number spent; Atelier refreshes the hash, your sandbox copy and the audit trail

- **Save to vault** â€” click **Save to vault** and the document is saved
  straight into the folder being browsed with no Save dialog: Atelier gives
  the file the next part number in that folder, the plugin writes it into the
  vault (an approved folder) and Atelier registers it and checks it out to
  you. On an older PhysCAD without `document.getJson`, PhysCAD's own Save As
  dialog asks where to save instead, and Atelier files whatever is saved.
- **Open knows where it is** â€” files opened from the panel open in PhysCAD
  (STEP and other neutral formats too), not whatever the Windows file
  association picks.
- All commands appear as one Undo step each when they change the model; errors
  are short and plain, per the guide's rules.

## Not yet wired

- **Writing document properties.** The guide documents **no** way to write a
  document's properties (the built-ins named are `model.box`, `model.extrude`,
  `sketch.create`, `cam.*`, â€¦), and inventing an undocumented command name
  would violate the guide. So "Save to document" stores values in plugin
  storage only.
- **Per-document property storage.** `physcad.storage` is per-plugin, not
  per-document, so saved values are not attached to a specific .physcad
  document.

## API calls used (all from the guide)

- `physcad.commands.register({ id, title, description, params, async run })`
- `physcad.commands.run(name, args)`
- `physcad.ui.addToolbarButton({ command, tip })`
- `physcad.ui.openPanel(id)` / `physcad.ui.toast(text, kind)`
- `physcad.model.document()` â€” reading the document (documented; return shape
  not specified in the guide)
- `physcad.commands.run("document.open", { path })` â€” loads a vault part into the running PhysCAD
- `physcad.commands.run("document.getJson", {})` â€” the exact .physcad
  contents of the open document, so Save to vault needs no Save dialog
  (a PhysCAD host command; `document.saveAs` is the fallback on older builds)
- `physcad.storage.get/set` â€” persistence
- `physcad.files.read/write/list/pickFolder` â€” vault files and the bridge
- `physcad.events.on("documentOpened" | "documentSaved", fn)`
- `physcad.tx(text)` â€” translations

## Permissions requested

`model.read` (read the document), `model.write` (so the plugin is ready to
change the model once document write-back becomes available), `ui` (toolbar
button and panel), `files` (vault browsing and the request bridge).
`network` stays empty â€” the bridge is file-based, so no domains are needed.

