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
var btnSaveChanges = document.getElementById("saveChanges");

var vaultPath = "";          // the linked vault folder
var vaultFolder = "";        // the folder currently shown
var statusFiles = {};        // filename -> {folder, revision, locked_by} from the status file
var statusUser = "";
var panelSwitch = "on";      // "off" when the PhysCAD panel is switched off in Atelier › Administration › CAD Apps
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
  fillFromVault();               // show the part's metadata from the vault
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
  var off = panelSwitch === "off";   // switched off in Atelier: Administration › CAD Apps
  btnOpen.disabled = off || !selected;
  btnOut.disabled = off || !(selected && (!st || !st.locked));
  btnIn.disabled = off || !(selected && st && st.locked === "mine");
  btnUndo.disabled = off || !(selected && st && st.locked === "mine");
  btnSaveChanges.disabled = off || !openPartMatch();
  ["revBtn", "exportBtn", "historyBtn"].forEach(function (id) {
    var b = document.getElementById(id);
    if (b) b.disabled = off || !selected;
  });
  fileNote.textContent = selected
    ? selected + " — " + ((st && st.text) || "state unknown")
    : "";
}

/* The .physcad vault file (name only) the open document belongs to: its stem
 * is what the panel's fields describe. null when nothing matches. */
function openPartMatch() {
  var pn = inputs.partNumber.value.trim(), nm = inputs.partName.value.trim();
  var stems = [];
  var joined = (pn + " " + nm).trim().toLowerCase();
  if (joined) stems.push(joined);
  if (nm) stems.push(nm.toLowerCase());
  if (!stems.length) return null;
  for (var k in statusFiles) {
    if (!/\.physcad$/i.test(k)) continue;
    if (stems.indexOf(k.replace(/\.[^.]+$/, "").toLowerCase()) >= 0) return k;
  }
  return null;
}

/* Fill the fields from the vault's record of the selected part (Atelier's
 * bridge answers part_info), so selecting a row shows its real metadata. */
async function fillFromVault() {
  if (!selected || !vaultPath) return;
  try {
    var r = await physcad.commands.run("atelier_request",
      { vaultPath: vaultPath, action: "part_info", file: selected });
    if (r && r.ok !== false) {
      inputs.partNumber.value = r.part_number || "";
      inputs.partName.value = r.part_name || stemOf(selected.split(/[\\/]/).pop());
      inputs.description.value = r.description || "";
      inputs.revision.value = r.revision || "";
      var folder = String(r.folder || "");
      var segs = folder.split(/[\\/]/);
      inputs.project.value = (/^projects$/i.test(segs[0] || "") && segs[1]) ? segs[1] : (segs[0] || "");
    }
  } catch (e) { /* keep whatever is in the fields */ }
  updateButtons();
}

async function loadStatus() {
  statusFiles = {};
  statusUser = "";
  if (!vaultPath) return;
  try {
    var s = await physcad.commands.run("atelier_readStatus", { path: vaultPath });
    statusFiles = s.files || {};
    statusUser = s.user || "";
    panelSwitch = (s.panel_physcad === "off") ? "off" : "on";
    if (panelSwitch === "off") {
      vaultNote.textContent = "The Atelier panel is switched off in Atelier PDM (Administration › CAD Apps).";
    } else {
      vaultNote.textContent = "Linked · last refresh " + (s.written || "?")
        + (s.user ? " · you: " + s.user : "");
    }
  } catch (e) {
    panelSwitch = "on";
    vaultNote.textContent = (e && e.message) ? e.message : "No Atelier PDM status file found here.";
  }
  updateButtons();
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

async function browse(p, quiet) {
  if (!p) return;
  try {
    if (!quiet) vaultList.textContent = "Reading…";
    var res = await physcad.commands.run("atelier_listFolder", { path: p });
    vaultFolder = res.path || p;
    vaultPathLabel.textContent = vaultFolder;
    /* Remember where the person browsed to, so the panel reopens there. */
    if (vaultFolder !== vaultPath) {
      try { await physcad.storage.set("vaultFolder", vaultFolder); } catch (e2) { /* best effort */ }
    }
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
  gearMenu.querySelector("#mSplit").style.display = on ? "" : "none";
  gearMenu.querySelector("#mSync").style.display = on ? "" : "none";
  gearMenu.querySelector("#mCheckLinks").style.display = on ? "" : "none";
  gearMenu.querySelector("#mRelink").textContent = on ? "Change vault…" : "Link to Atelier…";
}

async function refreshVault(quiet) {
  if (!vaultPath) {
    showLinked(false);
    updateButtons();
    return;
  }
  showLinked(true);
  vaultPathLabel.textContent = vaultPath;
  await loadStatus();
  await browse(vaultFolder || vaultPath, quiet);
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
document.getElementById("mSplit").addEventListener("click", function () {
  gearMenu.style.display = "none";
  (async function () {
    try {
      vaultNote.textContent = "Splitting the open assembly…";
      var r = await physcad.commands.run("atelier_splitAssembly", {
        vaultPath: vaultPath, folder: vaultFolder || vaultPath,
      });
      vaultNote.textContent = (r && r.message) || "Split done.";
      await physcad.ui.toast(vaultNote.textContent, "success");
      await refreshVault(true);
    } catch (e) {
      vaultNote.textContent = "";
      await physcad.ui.toast((e && e.message) || "Split failed.", "error");
    }
  })();
});
document.getElementById("mOpenApp").addEventListener("click", function () {
  gearMenu.style.display = "none";
  openAtelier();
});
async function runDocCommand(id, okMsg) {
  try {
    vaultNote.textContent = okMsg + "…";
    var r = await physcad.commands.run(id, {});
    var txt = typeof r === "string" ? r : JSON.stringify(r);
    vaultNote.textContent = "";
    await physcad.ui.toast(txt.length > 160 ? txt.slice(0, 160) + "…" : (txt || okMsg), "success");
  } catch (e) {
    vaultNote.textContent = "";
    await physcad.ui.toast((e && e.message) || "Failed.", "error");
  }
}
document.getElementById("mSync").addEventListener("click", function () {
  gearMenu.style.display = "none";
  runDocCommand("atelier_syncLinked", "Syncing linked parts");
});
document.getElementById("mCheckLinks").addEventListener("click", function () {
  gearMenu.style.display = "none";
  runDocCommand("atelier_checkLinks", "Checking linked parts");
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

async function act(action, quiet, extra) {
  if (!selected) return;
  if (panelSwitch === "off") {
    fileNote.textContent = "The Atelier panel is switched off in Atelier PDM (Administration › CAD Apps).";
    return;
  }
  try {
    fileNote.textContent = "Asking Atelier to " + action.replace("_", " ") + "…";
    var req = { vaultPath: vaultPath, action: action, file: selected };
    if (extra) { for (var k in extra) { req[k] = extra[k]; } }
    var r = await physcad.commands.run("atelier_request", req);
    if (!quiet) await physcad.ui.toast((r && r.message) || "Done.", (r && r.ok) === false ? "error" : "success");
    await refreshVault();
  } catch (e) {
    fileNote.textContent = (e && e.message) || "Atelier couldn't do that.";
    await physcad.ui.toast((e && e.message) || "Atelier couldn't do that.", "error");
  }
}

/* Open: Atelier prepares the copy (check-out, sandbox copy) and hands back
 * the path. The plugin then reads the file with physcad.files.read (the
 * permitted route) and loads it into the running PhysCAD with
 * document.new + document.load — plugins are refused document.open {path}
 * ("plugins use files only through physcad.files"), and Atelier launching
 * PhysCAD.exe can't reach an app that is already running. */
async function openSelected() {
  if (!selected) return;
  try {
    fileNote.textContent = "Opening…";
    var r = await physcad.commands.run("atelier_request",
      { vaultPath: vaultPath, action: "open", file: selected, noLaunch: true });
    if (r && r.ok === false) {
      fileNote.textContent = r.message || "";
      await physcad.ui.toast(r.message || "Atelier couldn't open that.", "error");
      return;
    }
    var opened = false;
    if (r && r.path && /\.physcad$/i.test(r.path)) {
      try {
        var text = await physcad.files.read(r.path);
        if (text && /^\s*\{/.test(text)) {
          var stem = r.path.split(/[\\/]/).pop().replace(/\.[^.]+$/, "");
          await physcad.commands.run("document.new", { name: stem });
          await physcad.commands.run("document.load", { json: text });
          try { await physcad.commands.run("document.rename", { name: stem }); } catch (e3) { /* keep the loaded name */ }
          opened = true;
        }
      } catch (e2) { /* fall back to Atelier's own launch below */ }
    }
    if (!opened) {
      /* Fallback (STEP, mesh files, older PhysCAD): let Atelier launch the
       * program — works while PhysCAD is closed. */
      var r2 = await physcad.commands.run("atelier_request",
        { vaultPath: vaultPath, action: "open", file: selected });
      fileNote.textContent = (r2 && r2.message) || "";
      await physcad.ui.toast((r2 && r2.message) || "Opened.", "success");
    } else {
      fileNote.textContent = (r && r.message) || "Opened.";
      await physcad.ui.toast("Opened '" + selected.split(/[\\/]/).pop() + "' in PhysCAD.", "success");
    }
    await refreshVault();
    await fillFromVault();
  } catch (e) {
    fileNote.textContent = (e && e.message) || "Atelier couldn't open that.";
    await physcad.ui.toast((e && e.message) || "Atelier couldn't open that.", "error");
  }
}

/* Save the open document over the part it belongs to (checked out to you):
 * same file, same part number - no new number is spent. */
async function saveChanges() {
  var match = openPartMatch();
  if (!match) {
    await physcad.ui.toast("This document doesn't match a vault part that is checked out to you.", "warning");
    return;
  }
  try {
    folderNote.textContent = "Saving changes into the vault…";
    var rec = statusFiles[match] || {};
    var rel = rec.folder ? joinPath(rec.folder, match) : match;
    var r = await physcad.commands.run("atelier_saveOver",
      { vaultPath: vaultPath, file: rel });
    folderNote.textContent = (r && r.message) || "";
    await physcad.ui.toast((r && r.message) || "Changes saved into the vault.", "success");
    await refreshVault();
  } catch (e) {
    folderNote.textContent = "";
    await physcad.ui.toast((e && e.message) || "Couldn't save the changes.", "error");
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
    /* The document doesn't carry its metadata? Fill from the vault part it
     * belongs to (matched by part number + name). */
    if (!(props && props.partNumber) && vaultPath) {
      var match = openPartMatch();
      if (match) {
        selected = match;
        await fillFromVault();
      }
    }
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
btnOpen.addEventListener("click", openSelected);
btnOut.addEventListener("click", function () { act("check_out"); });
btnIn.addEventListener("click", function () { act("check_in"); });
btnUndo.addEventListener("click", function () { act("undo"); });
btnSaveChanges.addEventListener("click", saveChanges);
document.getElementById("peekNum").addEventListener("click", function () { nextNumber(false); });
document.getElementById("reserveNum").addEventListener("click", function () { nextNumber(true); });
document.getElementById("saveVault").addEventListener("click", saveToVault);

/* Rev / Export / History on the selected vault part (same actions as the
 * Atelier overlay's Revision menu, Export and History buttons). */
document.getElementById("revBtn").addEventListener("click", function () { act("rev", false, { bump: "minor" }); });
document.getElementById("exportBtn").addEventListener("click", function () { act("export"); });
document.getElementById("historyBtn").addEventListener("click", async function () {
  if (!selected) return;
  try {
    fileNote.textContent = "Reading history…";
    var r = await physcad.commands.run("atelier_request",
      { vaultPath: vaultPath, action: "history", file: selected });
    var rows = (r && r.rows) || [];
    var lines = rows.map(function (row) {
      return (row[0] || "") + "  " + (row[1] || "") + "  " + (row[2] || "") +
             (row[3] ? "  " + row[3] : "") + (row[4] ? "  — " + row[4] : "");
    });
    fileNote.textContent = lines.length ? lines.join("\n") : (r && r.message) || "No history yet.";
    await physcad.ui.toast((r && r.message) || (lines.length + " event(s)."), "success");
  } catch (e) {
    fileNote.textContent = (e && e.message) || "Couldn't read the history.";
    await physcad.ui.toast((e && e.message) || "Couldn't read the history.", "error");
  }
});

// Refresh whenever the document changes or the selection moves.
physcad.events.on("documentOpened", reload);
physcad.events.on("documentSaved", reload);

// Keep the vault view current: refresh quietly every 20 s while the panel is shown.
setInterval(function () {
  if (!vaultPath || wizard.style.display !== "none") return;   // not linked
  if (document.hidden) return;                                 // panel not visible
  refreshVault(true);
}, 20000);

// First fill, and restore the linked vault (and last browsed folder) from last time.
(async function init() {
  reload();
  updateButtons();
  showLinked(false);
  try {
    var saved = await physcad.storage.get("vaultPath");
    if (typeof saved === "string" && saved) {
      vaultPath = saved;
      var lastFolder = await physcad.storage.get("vaultFolder");
      vaultFolder = (typeof lastFolder === "string" && lastFolder
                      && lastFolder.indexOf(saved) === 0) ? lastFolder : saved;
      await refreshVault();
    } else {
      showLinked(false);
    }
  } catch (e) { /* no saved vault yet */ }
})();
