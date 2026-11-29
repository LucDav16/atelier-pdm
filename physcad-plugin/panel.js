/*
 * Atelier PDM — panel.js
 * Wired per the guide: no inline handlers in panel.html; all events here.
 * Every physcad.* call is awaited.
 *
 * The panel links to the Atelier PDM vault (a setup wizard walks through it the first
 * time), browses it with part numbers grouped like Atelier's tree, and talks to the
 * running Atelier app through its JSON request bridge: open, check out, check in,
 * undo, part numbering, saving the open document into the vault, and bringing
 * Atelier to the front. Link / Refresh / Open
 * Atelier / Unlink live in the ⚙ menu.
 */
var FIELDS = ["partNumber", "partName", "description", "revision", "project"];
var inputs = {};
for (var i = 0; i < FIELDS.length; i++) {
  inputs[FIELDS[i]] = document.getElementById(FIELDS[i]);
}
var status = document.getElementById("status");
var vaultList = document.getElementById("vaultList");
var vaultNote = document.getElementById("vaultNote");
var vaultPathLabel = document.getElementById("vaultPath");
var fileNote = document.getElementById("fileNote");
var folderNote = document.getElementById("folderNote");
var wizard = document.getElementById("wizard");
var vaultSection = document.getElementById("vaultSection");
var gearMenu = document.getElementById("gearMenu");
var btnOpen = document.getElementById("openFile");
var btnOut = document.getElementById("checkOut");
var btnIn = document.getElementById("checkIn");
var btnUndo = document.getElementById("undoCO");

var vaultPath = "";          // the linked vault folder
var vaultFolder = "";        // the folder currently shown
var statusFiles = {};        // filename -> {folder, revision, locked_by} from the status file
var statusUser = "";
var selected = "";           // the vault file name clicked in the list
var expanded = {};           // group stem -> true while expanded

function setStatus(text) {
  status.textContent = text;
}

function fillFields(props) {
  for (var i = 0; i < FIELDS.length; i++) {
    var k = FIELDS[i];
    inputs[k].value = props && typeof props[k] === "string" ? props[k] : "";
  }
}

/* ----------------------------------------------------------------- vault */

function joinPath(a, b) {
  if (!a) return b;
  var sep = a.indexOf("\\") >= 0 ? "\\" : "/";
  return a.replace(/[\\/]+$/, "") + sep + b;
}

function parentPath(p) {
  var norm = p.replace(/[\\/]+$/, "");
  var i = Math.max(norm.lastIndexOf("\\"), norm.lastIndexOf("/"));
  return i > 0 ? norm.slice(0, i) : "";
}

function rootNorm() {
  return vaultPath.replace(/[\\/]+$/, "");
}

function fileState(name) {
  /* The status file keys files by name alone; the panel's selected name is
   * a vault-relative path, so look the record up by the base name. */
  var base = String(name || "").split(/[\\/]/).pop();
  var rec = statusFiles[base] || statusFiles[name];
  if (!rec) return { text: "", locked: "" };
  var by = rec.locked_by || "";
  if (!by) return { text: "Available", locked: "" };
  if (by === statusUser) return { text: "Checked out to you", locked: "mine" };
  return { text: "Out · " + by, locked: "other" };
}

function chipStyle(locked) {
  return "font-size:10px;padding:1px 6px;border-radius:8px;white-space:nowrap;"
    + (locked === "mine" ? "background:#2e7d4f;color:#fff;"
      : locked === "other" ? "background:#8a6d2f;color:#fff;"
      : "background:rgba(128,128,128,.25);");
}

function rowEl(cls, text, chip) {
  var d = document.createElement("div");
  d.className = cls;
  var t = document.createElement("span");
  t.textContent = text;
  d.appendChild(t);
  if (chip && chip.text) {
    var c = document.createElement("span");
    c.textContent = chip.text;
    c.style.cssText = chipStyle(chip.locked);
    d.appendChild(c);
  }
  return d;
}

function hoverable(d) {
  d.addEventListener("mouseenter", function () { d.style.background = "rgba(128,128,128,.18)"; });
  d.addEventListener("mouseleave", function () { if (!d._sel) d.style.background = ""; });
  return d;
}

function selectRow(d, name) {
  if (selected && selected === name) {           // clicking again clears
    selected = "";
    d._sel = false;
    d.style.background = "";
    updateButtons();
    return;
  }
  selected = name;
  updateButtons();
}

function markSelected() {
  var kids = vaultList.querySelectorAll("[data-name]");
  for (var i = 0; i < kids.length; i++) {
    var d = kids[i];
    var isSel = selected && d.getAttribute("data-name") === selected;
    d._sel = !!isSel;
    d.style.background = isSel ? "rgba(80,140,255,.28)" : "";
  }
}

/* Worst lock state of a group's files: mine beats other beats available. */
function groupChip(names) {
  var mine = false, other = null;
  for (var i = 0; i < names.length; i++) {
    var st = fileState(names[i]);
    if (st.locked === "mine") mine = true;
    if (st.locked === "other" && !other) other = st.text;
  }
  if (mine) return { text: "Yours", locked: "mine" };
  if (other) return { text: other, locked: "other" };
  return null;
}

function stemOf(base) {
  return base.replace(/\.[^.]+$/, "");
}

function updateButtons() {
  var st = selected ? fileState(selected) : null;
  btnOpen.disabled = !selected;
  btnOut.disabled = !(selected && (!st || !st.locked));
  btnIn.disabled = !(selected && st && st.locked === "mine");
  btnUndo.disabled = !(selected && st && st.locked === "mine");
  fileNote.textContent = selected
    ? selected + " — " + ((st && st.text) || "state unknown")
    : "";
}

async function loadStatus() {
  statusFiles = {};
  statusUser = "";
  if (!vaultPath) return;
  try {
    var s = await physcad.commands.run("atelier_readStatus", { path: vaultPath });
    statusFiles = s.files || {};
    statusUser = s.user || "";
    vaultNote.textContent = "Linked · last refresh " + (s.written || "?")
      + (s.user ? " · you: " + s.user : "");
  } catch (e) {
    vaultNote.textContent = (e && e.message) ? e.message : "No Atelier PDM status file found here.";
  }
}

/* Files of one folder, grouped by part like Atelier's tree: every file that shares its
 * part number + name (the stem) with others becomes an expandable row with the
 * .sc / .step / .stl files inside it. */
function renderFiles(files) {
  var groups = {}, order = [];
  for (var i = 0; i < files.length; i++) {
    var stem = stemOf(files[i].base);
    if (!groups[stem.toLowerCase()]) {
      groups[stem.toLowerCase()] = { stem: stem, files: [] };
      order.push(stem.toLowerCase());
    }
    groups[stem.toLowerCase()].files.push(files[i]);
  }
  order.sort(function (a, b) { return a < b ? -1 : 1; });
  for (var j = 0; j < order.length; j++) {
    var g = groups[order[j]];
    var multi = g.files.length > 1;
    var fullNames = g.files.map(function (f) {
      return f.name.indexOf("/") >= 0 || f.name.indexOf("\\") >= 0
        ? f.name : joinPath(vaultFolder, f.name);
    });
    var relNames = fullNames.map(function (full) {
      return full.indexOf(rootNorm()) === 0
        ? full.slice(rootNorm().length).replace(/^[\\/]+/, "") : stemOf(full.split(/[\\/]/).pop());
    });
    if (!multi) {
      (function (name, label) {
        var r = hoverable(rowEl("grp", label, fileState(name)));
        r.setAttribute("data-name", name);
        r.addEventListener("click", function () { selectRow(r, name); markSelected(); updateButtons(); });
        vaultList.appendChild(r);
      })(relNames[0], g.stem);
      continue;
    }
    var key = g.stem;
    var chip = groupChip(relNames);
    var head = hoverable(rowEl("grp", (expanded[key] ? "▾  " : "▸  ") + g.stem
      + "   (" + g.files.length + ")", chip));
    head.addEventListener("click", function () {
      expanded[key] = !expanded[key];
      browse(vaultFolder);
    });
    vaultList.appendChild(head);
    if (expanded[key]) {
      for (var k = 0; k < g.files.length; k++) {
        (function (name, label) {
          var r = hoverable(rowEl("kid", label, fileState(name)));
          r.setAttribute("data-name", name);
          r.addEventListener("click", function () { selectRow(r, name); markSelected(); updateButtons(); });
          vaultList.appendChild(r);
        })(relNames[k], g.files[k].base);
      }
    }
  }
}

async function browse(p) {
  if (!p) return;
  try {
    vaultList.textContent = "Reading…";
    var res = await physcad.commands.run("atelier_listFolder", { path: p });
    vaultFolder = res.path || p;
    vaultPathLabel.textContent = vaultFolder;
    vaultList.textContent = "";
    var up = parentPath(vaultFolder);
    if (up && up.indexOf(rootNorm()) === 0) {
      vaultList.appendChild(rowEl("grp", "⬆  …", null)).addEventListener(
        "click", function () { browse(up); });
    }
    var dirs = [], files = [];
    for (var i = 0; i < res.entries.length; i++) {
      var e = res.entries[i];
      if (e.dir) dirs.push(e); else files.push(e);
    }
    dirs.sort(function (a, b) { return a.base.toLowerCase() < b.base.toLowerCase() ? -1 : 1; });
    for (var j = 0; j < dirs.length; j++) {
      (function (d) {
        var r = hoverable(rowEl("grp", "▸  " + d.base, null));
        r.addEventListener("click", function () { browse(joinPath(vaultFolder, d.name)); });
        vaultList.appendChild(r);
      })(dirs[j]);
    }
    files.sort(function (a, b) { return a.base.toLowerCase() < b.base.toLowerCase() ? -1 : 1; });
    renderFiles(files);
    if (!dirs.length && !files.length) {
      vaultList.appendChild(rowEl("grp", "(empty folder)", null));
    }
    markSelected();
    updateButtons();
  } catch (e) {
    vaultList.textContent = "";
    vaultNote.textContent = (e && e.message) ? e.message : "Could not read that folder.";
  }
}

function showLinked(on) {
  wizard.style.display = on ? "none" : "";
  vaultSection.style.display = on ? "" : "none";
  gearMenu.querySelector("#mUnlink").style.display = on ? "" : "none";
  gearMenu.querySelector("#mOpenApp").style.display = on ? "" : "none";
  gearMenu.querySelector("#mRelink").textContent = on ? "Change vault…" : "Link to Atelier…";
}

async function refreshVault() {
  if (!vaultPath) {
    showLinked(false);
    updateButtons();
    return;
  }
  showLinked(true);
  vaultPathLabel.textContent = vaultPath;
  await loadStatus();
  await browse(vaultFolder || vaultPath);
}

async function pickVault() {
  try {
    var r = await physcad.commands.run("atelier_pickVault", {});
    if (r && r.path) {
      vaultPath = r.path;
      vaultFolder = r.path;
      await physcad.storage.set("vaultFolder", vaultPath);
      await refreshVault();
      await physcad.ui.toast("Linked to the Atelier PDM vault.", "success");
    }
  } catch (e) {
    await physcad.ui.toast((e && e.message) || "Could not link to a vault.", "error");
  }
}

async function unlinkVault() {
  vaultPath = vaultFolder = "";
  selected = "";
  await physcad.storage.set("vaultPath", "");
  await physcad.storage.set("vaultFolder", "");
  showLinked(false);
  await physcad.ui.toast("Vault unlinked.", "success");
}

async function openAtelier() {
  try {
    fileNote.textContent = "Bringing Atelier to the front…";
    var r = await physcad.commands.run("atelier_request",
      { vaultPath: vaultPath, action: "show_app" });
    fileNote.textContent = (r && r.message) || "";
  } catch (e) {
    fileNote.textContent = "";
    await physcad.ui.toast((e && e.message) || "Atelier didn't answer. Is it running?", "error");
  }
}

/* ------------------------------------------------------- settings menu */

document.getElementById("gear").addEventListener("click", function () {
  gearMenu.style.display = gearMenu.style.display === "none" ? "" : "none";
});
document.getElementById("mRefresh").addEventListener("click", function () {
  gearMenu.style.display = "none";
  refreshVault();
});
document.getElementById("mOpenApp").addEventListener("click", function () {
  gearMenu.style.display = "none";
  openAtelier();
});
document.getElementById("mRelink").addEventListener("click", function () {
  gearMenu.style.display = "none";
  pickVault();
});
document.getElementById("mUnlink").addEventListener("click", function () {
  gearMenu.style.display = "none";
  unlinkVault();
});
document.addEventListener("click", function (e) {
  var wrap = document.getElementById("gearWrap");
  if (gearMenu.style.display !== "none" && wrap && !wrap.contains(e.target)) {
    gearMenu.style.display = "none";
  }
});

/* ---------------------------------------------------- actions on a file */

async function act(action, quiet) {
  if (!selected) return;
  try {
    fileNote.textContent = "Asking Atelier to " + action.replace("_", " ") + "…";
    var r = await physcad.commands.run("atelier_request",
      { vaultPath: vaultPath, action: action, file: selected });
    if (!quiet) await physcad.ui.toast((r && r.message) || "Done.", (r && r.ok) === false ? "error" : "success");
    await refreshVault();
  } catch (e) {
    fileNote.textContent = (e && e.message) || "Atelier couldn't do that.";
    await physcad.ui.toast((e && e.message) || "Atelier couldn't do that.", "error");
  }
}

/* ------------------------------------------------------- part numbering */

async function nextNumber(reserve) {
  if (!vaultFolder) return;
  try {
    folderNote.textContent = reserve ? "Reserving…" : "Asking for the next number…";
    var r = await physcad.commands.run("atelier_request",
      { vaultPath: vaultPath, action: "next_number", folder: vaultFolder, reserve: !!reserve });
    inputs.partNumber.value = (r && r.number) || "";
    folderNote.textContent = (r && r.message) || "";
    await physcad.ui.toast((r && r.message) || "Number ready.", "success");
  } catch (e) {
    folderNote.textContent = (e && e.message) || "Atelier couldn't make a number.";
  }
}

/* ------------------------------------------------------ save into the vault */

/* Saves the open document into the vault with no Save dialog: Atelier gives
 * it the next part number in the folder being browsed, the plugin writes the
 * file straight into that vault folder, and Atelier registers it checked out
 * to you. */
async function saveToVault() {
  if (!vaultPath || !vaultFolder) return;
  try {
    folderNote.textContent = "Saving into the vault…";
    var r = await physcad.commands.run("atelier_saveToVault",
      { vaultPath: vaultPath, folder: vaultFolder,
        partName: inputs.partName.value, description: inputs.description.value });
    folderNote.textContent = (r && r.message) || "";
    await physcad.ui.toast((r && r.message) || "Saved into the vault.", "success");
    await refreshVault();
  } catch (e) {
    folderNote.textContent = "";
    await physcad.ui.toast((e && e.message) || "Couldn't save into the vault.", "error");
  }
}

/* -------------------------------------------------------------- document */

async function reload() {
  try {
    setStatus("Reading document…");
    var props = await physcad.commands.run("atelier_properties", {});
    fillFields(props);
    setStatus("");
  } catch (e) {
    // Fall back to the last saved edit so nothing typed is lost.
    var last = await physcad.storage.get("lastSaved");
    if (last) fillFields(last);
    setStatus(e && e.message ? e.message : "Could not read the document.");
  }
  noteVaultRevision();
}

/* The vault's revision of the selected part, noted in the Revision field. */
function noteVaultRevision() {
  if (!selected) return;
  var base = selected.split(/[\\/]/).pop();
  var rec = statusFiles[base] || statusFiles[selected];
  if (rec && rec.revision) {
    inputs.revision.value = rec.revision;
  }
}

async function save() {
  try {
    var props = {};
    for (var i = 0; i < FIELDS.length; i++) {
      props[FIELDS[i]] = inputs[FIELDS[i]].value;
    }
    await physcad.commands.run("atelier_save", props);
    setStatus("Saved to plugin storage (document write-back is not available yet).");
  } catch (e) {
    await physcad.ui.toast(e && e.message ? e.message : "Could not save.", "error");
  }
}

document.getElementById("reload").addEventListener("click", reload);
document.getElementById("save").addEventListener("click", save);
document.getElementById("wizardLink").addEventListener("click", pickVault);
btnOpen.addEventListener("click", function () { act("open"); });
btnOut.addEventListener("click", function () { act("check_out"); });
btnIn.addEventListener("click", function () { act("check_in"); });
btnUndo.addEventListener("click", function () { act("undo"); });
document.getElementById("peekNum").addEventListener("click", function () { nextNumber(false); });
document.getElementById("reserveNum").addEventListener("click", function () { nextNumber(true); });
document.getElementById("saveVault").addEventListener("click", saveToVault);

// Refresh whenever the document changes or the selection moves.
physcad.events.on("documentOpened", reload);
physcad.events.on("documentSaved", reload);

// First fill, and restore the linked vault from last time.
(async function init() {
  reload();
  updateButtons();
  showLinked(false);
  try {
    var saved = await physcad.storage.get("vaultPath");
    if (typeof saved === "string" && saved) {
      vaultPath = saved;
      vaultFolder = saved;
      await refreshVault();
    } else {
      showLinked(false);
    }
  } catch (e) { /* no saved vault yet */ }
})();
