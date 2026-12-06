/*
 * Atelier PDM plugin for PhysCAD — main.js
 *
 * Written strictly against the documented Plugin Guide API
 * (https://physcad.io/plugin-guide/index.html, apiVersion 1):
 *   - physcad.commands.register / physcad.commands.run
 *   - physcad.ui.addToolbarButton / openPanel / closePanel / toast
 *   - physcad.model.document()          (reads the document — documented call)
 *   - physcad.files.read/write/list/pickFolder
 *   - physcad.storage.get/set/keys      (plugin's own saved settings, 256 KB)
 *   - physcad.tx(text)                  (translations)
 *
 * How it talks to Atelier PDM: the desktop app writes atelier_status.json at
 * the vault root (locks, revisions, and the path of its plugin bridge) and
 * answers small JSON requests written to <working folder>\_Atelier\plugin\
 * requests (answers come back in ...\responses). So the panel can open files,
 * check them out and in, and ask Atelier for the next part number - all
 * through Atelier itself, which must be set up on this PC.
 *
 * KNOWN LIMITATION (documented in README): the guide exposes NO way to WRITE
 * document properties (only model.box, model.extrude, sketch.create, cam.*).
 * So "save" persists to physcad.storage, the only documented persistence.
 * Reading uses physcad.model.document(), scanned defensively for known
 * field names.
 */

var FIELDS = ["partNumber", "partName", "description", "revision", "project"];

/* Look for a property value on an object under any of several plausible
 * key spellings. The guide does not document the shape of
 * physcad.model.document(), so this stays defensive and never guesses an
 * API — it only reads whatever object the documented call returns. */
function pick(obj, names) {
  for (var i = 0; i < names.length; i++) {
    var v = obj ? obj[names[i]] : undefined;
    if (typeof v === "string" && v.length > 0) return v;
    if (typeof v === "number") return String(v);
  }
  return "";
}

/* A vault part number at the front of a name, e.g. "01_0009 Cheesecake"
 * (the same pattern Atelier's parse_pn uses). */
var PN_RE = /^(\d{2,3}_(?:A\d{3}|\d{4}))(?![0-9A-Za-z])\s*(.*)$/;

function readPropsFromDocument(doc) {
  if (!doc || typeof doc !== "object") return null;
  var sources = [doc, doc.properties, doc.metadata, doc.attributes];
  var out = {};
  for (var i = 0; i < sources.length; i++) {
    var s = sources[i];
    if (!s || typeof s !== "object") continue;
    out.partNumber = out.partNumber || pick(s, ["partNumber", "part_number", "partnumber"]);
    out.partName = out.partName || pick(s, ["partName", "part_name", "name", "title"]);
    out.description = out.description || pick(s, ["description", "desc"]);
    out.revision = out.revision || pick(s, ["revision", "rev"]);
    out.project = out.project || pick(s, ["project", "projectName", "project_name"]);
  }
  /* PhysCAD names a reopened document after its file, so the number comes
   * back inside the name ("01_0009 Cheesecake") - split it out again. */
  if (!out.partNumber && out.partName) {
    var m = PN_RE.exec(out.partName);
    if (m) {
      out.partNumber = m[1];
      out.partName = m[2] || m[1];
    }
  }
  return out;
}

/* Command: read the document's properties and remember the last read. */
physcad.commands.register({
  id: "atelier_properties",
  title: "Atelier PDM: Part Properties",
  description: "Read the current document's part properties (part number, name, description, revision, project).",
  params: { type: "object", properties: {}, additionalProperties: false },
  async run() {
    var doc = await physcad.model.document();
    var props = readPropsFromDocument(doc);
    if (!props) {
      throw new Error("No document is open, or it has no readable properties");
    }
    await physcad.storage.set("lastRead", props);
    return props;
  },
});

/* Command: save edited properties. The guide exposes no built-in command
 * for writing document properties, so this persists to the plugin's own
 * storage (the documented physcad.storage API). Vault write-back is not
 * wired yet — see README. */
physcad.commands.register({
  id: "atelier_save",
  title: "Atelier PDM: Save Properties",
  description: "Store the edited part properties in the plugin's saved settings.",
  params: {
    type: "object",
    properties: {
      partNumber: { type: "string" },
      partName: { type: "string" },
      description: { type: "string" },
      revision: { type: "string" },
      project: { type: "string" },
    },
    additionalProperties: false,
  },
  async run(props) {
    if (!props || typeof props !== "object") throw new Error("No properties were given");
    var clean = {};
    for (var i = 0; i < FIELDS.length; i++) {
      var k = FIELDS[i];
      clean[k] = typeof props[k] === "string" ? props[k] : "";
    }
    if (!clean.partNumber) throw new Error("The part number must not be empty");
    await physcad.storage.set("lastSaved", clean);
    await physcad.ui.toast(physcad.tx("Saved properties for {0}", clean.partNumber), "success");
    return clean;
  },
});

/* Command: open the panel. */
physcad.commands.register({
  id: "atelier_openPanel",
  title: "Atelier PDM",
  description: "Open the Atelier PDM panel.",
  params: { type: "object", properties: {}, additionalProperties: false },
  async run() {
    await physcad.ui.openPanel("panel");
  },
});

/* Toolbar button opens the panel. */
physcad.ui.addToolbarButton({
  command: "atelier_openPanel",
  tip: physcad.tx("Atelier PDM"),
});

/* ============================================================================
 * Vault link - the documented physcad.files API (folders the person approves)
 * plus Atelier PDM's own files: atelier_status.json at the vault root (locks,
 * revisions, and where the plugin bridge is) and the JSON request bridge.
 * ==========================================================================*/
/* Atelier's own working folders and bookkeeping files are not part of the
 * design tree, so the panel hides them: any folder starting with "_"
 * (_Backups, _History, _Standard_Library, _Templates, _ReadOnly, _tmp,
 * _split_test, _Discarded, _Atelier, ...) and Atelier's status / index and
 * sidecar files. What is left is what a person browses: project folders and
 * part files. */
var HIDDEN_FILES = /^(atelier_status\.json|atelier_status|atelier_index\.db|atelier_index)$/i;
var HIDDEN_FILE_EXT = /\.(json|db|bak|tmp|log|ini|pyc)$/i;

function atelierEntries(res) {
  /* The guide does not pin down files.list()'s return shape, so accept
   * strings or objects and mark directories defensively. */
  var items = Array.isArray(res) ? res : (res && (res.entries || res.items || res.files || res.children)) || [];
  var out = [];
  for (var i = 0; i < items.length; i++) {
    var it = items[i], name = "", dir = false;
    if (typeof it === "string") { name = it; }
    else if (it && typeof it === "object") {
      name = it.name || it.path || it.filename || "";
      dir = !!(it.isDir || it.isDirectory || it.dir || it.folder || it.directory ||
               it.type === "dir" || it.type === "directory" || it.kind === "dir" || it.kind === "folder");
    }
    name = String(name || "");
    if (!name || name.charAt(0) === ".") continue;
    var base = name.split("/").pop().split("\\").pop();
    if (dir && base.charAt(0) === "_") continue;
    if (!dir && (HIDDEN_FILES.test(base) || HIDDEN_FILE_EXT.test(base))) continue;
    out.push({ name: name, base: base, dir: dir });
  }
  return out;
}

function trimSlash(p) {
  return String(p || "").replace(/[\\/]+$/, "");
}

/* ============================================================================
 * Folder approval. PhysCAD only lets a plugin read or write inside folders
 * the person has approved (physcad.files.pickFolder remembers the choice).
 * Linking the vault approves the vault folder, but Atelier's plugin bridge
 * lives next to the vault, in the working folder (...\_Atelier\plugin), so
 * the first bridge request hits "isn't in a folder approved for this
 * plugin". When that happens we ask once: the folder the person picks is
 * remembered by PhysCAD, so this can only ever happen once per folder.
 * ==========================================================================*/
function isApprovalError(e) {
  var m = (e && e.message) || "";
  return /approved for this plugin/i.test(m);
}

function folderOf(path) {
  var norm = String(path || "").replace(/[\\/]+$/, "");
  var i = Math.max(norm.lastIndexOf("\\"), norm.lastIndexOf("/"));
  return i > 0 ? norm.slice(0, i) : norm;
}

/* The folder to suggest: for a bridge path, the working folder that holds
 * _Atelier (approving it also covers the vault if it lives inside). */
function suggestFolder(path) {
  var norm = String(path || "").replace(/[\\/]+$/, "");
  var m = norm.match(/^(.+)[\\/]_Atelier(?=[\\/]|$)/i);
  return m ? m[1] : folderOf(path);
}

/* files.read / files.write / files.list, with a one-time pickFolder retry
 * when PhysCAD refuses because the folder isn't approved yet. */
async function fileCall(mode, path, data) {
  function call() {
    if (mode === "write") return physcad.files.write(path, data);
    if (mode === "list") return physcad.files.list(path);
    return physcad.files.read(path);
  }
  try {
    return await call();
  } catch (e) {
    if (!isApprovalError(e)) throw e;
    var suggest = suggestFolder(path);
    try {
      await physcad.ui.toast("PhysCAD needs permission to use " + suggest
        + " - pick that folder in the next dialog.", "info");
    } catch (e2) { /* toasts are rate-limited; the dialog still explains */ }
    var picked = await physcad.files.pickFolder();
    picked = typeof picked === "string" ? picked : (picked && picked.path) || "";
    if (!picked) {
      throw new Error("PhysCAD can't reach " + path + " until its folder is approved."
        + " Try again and pick " + suggest + " when asked.");
    }
    try {
      return await call();
    } catch (e3) {
      if (isApprovalError(e3)) {
        throw new Error("PhysCAD still can't reach " + path + ". The folder picked ("
          + picked + ") doesn't contain it. Try again and pick " + suggest + ".");
      }
      throw e3;
    }
  }
}

function requestId() {
  return "p" + Date.now().toString(36) + "-" + Math.floor(Math.random() * 1e9).toString(36);
}

/* Wait a moment. Falls back to returning at once if timers aren't there. */
function sleep(ms) {
  return new Promise(function (done) {
    if (typeof setTimeout === "function") { setTimeout(done, ms); } else { done(); }
  });
}

/* Read the vault's status file. Throws if the folder isn't an Atelier vault. */
async function statusOf(root) {
  var text = await fileCall("read", trimSlash(root) + "/atelier_status.json");
  var data;
  try { data = JSON.parse(text); } catch (e) { data = null; }
  if (!data || !data.app) {
    throw new Error("That folder isn't an Atelier PDM vault - no status file in it. "
      + "Install and set up Atelier PDM first, then link this panel to its vault.");
  }
  return data;
}

/* Where the plugin bridge lives. Newer vaults say so in the status file; older ones only
 * name their working folder - the bridge is always <working folder>/_Atelier/plugin. */
function bridgeOf(st) {
  var b = trimSlash(st.bridge || "");
  if (b) return b;
  var sb = trimSlash(st.sandbox || "");
  if (sb) return sb + "/_Atelier/plugin";
  return "";
}

physcad.commands.register({
  id: "atelier_pickVault",
  title: "Atelier PDM: Choose vault folder",
  description: "Pick your Atelier PDM vault folder so the panel can browse it.",
  params: { type: "object", properties: {}, additionalProperties: false },
  async run() {
    var p = await physcad.files.pickFolder();
    p = typeof p === "string" ? p : (p && p.path) || "";
    if (!p) return { path: "", linked: false };
    var st = await statusOf(p);                     // validates it really is a vault
    await physcad.storage.set("vaultPath", p);
    /* Make sure the bridge folder is approved too (it lives in Atelier's
     * working folder, not the vault): listing it asks for permission once,
     * here during setup, instead of failing on the first real action. */
    var bridge = bridgeOf(st);
    if (bridge) {
      try { await fileCall("list", bridge); } catch (e) { /* Atelier hasn't run yet */ }
    }
    return { path: p, linked: true, user: st.user || "", written: st.written || "" };
  },
});

physcad.commands.register({
  id: "atelier_listFolder",
  title: "Atelier PDM: List folder",
  description: "List a folder inside your approved vault. path: the folder.",
  params: { type: "object", properties: { path: { type: "string" } }, additionalProperties: false },
  async run(args) {
    var p = (args && args.path) || "";
    if (!p) throw new Error("No folder was given");
    var res = await fileCall("list", p);
    return { path: p, entries: atelierEntries(res) };
  },
});

/* Command: bring the Atelier PDM app to the front (it answers through the same bridge). */
physcad.commands.register({
  id: "atelier_showApp",
  title: "Atelier PDM: Open Atelier",
  description: "Bring the running Atelier PDM app to the front.",
  params: {
    type: "object",
    properties: { vaultPath: { type: "string" } },
    required: ["vaultPath"],
    additionalProperties: false,
  },
  async run(args) {
    return physcad.commands.run("atelier_request",
      { vaultPath: (args && args.vaultPath) || "", action: "show_app" });
  },
});

physcad.commands.register({
  id: "atelier_readStatus",
  title: "Atelier PDM: Read vault status",
  description: "Read the vault state the Atelier PDM desktop app writes (locks, revisions, bridge path).",
  params: { type: "object", properties: { path: { type: "string" } }, additionalProperties: false },
  async run(args) {
    var root = trimSlash((args && args.path) || "");
    if (!root) throw new Error("No vault folder was given");
    var data = await statusOf(root);
    return { written: data.written || "", user: data.user || "", files: data.files || {},
             vault: data.vault || root, sandbox: data.sandbox || "", bridge: bridgeOf(data),
             projects: data.projects || {}, revision_style: data.revision_style || "",
             revisions_enabled: data.revisions_enabled !== 0,
             panel_physcad: data.panel_physcad || "on" };
  },
});

/* ============================================================================
 * The bridge: one small JSON request, answered by the Atelier PDM app
 * (main window or a docked panel) about once a second. Actions Atelier
 * understands: ping, status, open, check_out, check_in, undo,
 * save_to_vault, next_number.
 * ==========================================================================*/
/* Send one JSON request to the Atelier bridge and wait for the answer. */
/* One request file + poll for the answer. Returns the answer, or null on timeout. */
async function bridgeRoundTrip(root, req, tries, gap) {
  var st = await statusOf(root);
  var bridge = bridgeOf(st);
  if (!bridge) {
    throw new Error("Couldn't work out where the Atelier bridge is. Open Atelier PDM once so it "
      + "refreshes, then try again.");
  }
  req.id = requestId();
  await fileCall("write", bridge + "/requests/" + req.id + ".json", JSON.stringify(req, null, 1));
  var respPath = bridge + "/responses/" + req.id + ".json";
  for (var i = 0; i < tries; i++) {
    await sleep(gap);
    var text = null;
    try { text = await physcad.files.read(respPath); } catch (e) { text = null; }
    if (text) {
      var out = null;
      try { out = JSON.parse(text); } catch (e) { out = null; }
      if (out) {
        if (out.ok === false) throw new Error(out.message || "Atelier couldn't do that.");
        return out;
      }
    }
  }
  return null;
}

async function askAtelier(root, req) {
  var out = await bridgeRoundTrip(root, req, 30, 400);   // ~12 s, inside the guide's 15 s silence limit
  if (out) return out;
  /* Timed out. A quick ping tells "Atelier isn't running" from "too busy". */
  var ping = await bridgeRoundTrip(root, { action: "ping" }, 8, 350);
  if (ping) {
    throw new Error("Atelier PDM didn't answer the " + req.action + " request, but it answers pings, "
      + "so it is running. Try again in a moment.");
  }
  throw new Error("Atelier PDM isn't answering - it probably isn't running. Start Atelier PDM and "
    + "leave its window open: it answers the plugin's requests about once a second while it runs.");
}

physcad.commands.register({
  id: "atelier_request",
  title: "Atelier PDM: Ask Atelier",
  description: "Send a request to the Atelier PDM app (open, check_out, check_in, undo, next_number, save_to_vault, split, rev, export, history, ping) and wait for its answer.",
  params: {
    type: "object",
    properties: {
      vaultPath: { type: "string" },
      action: { type: "string" },
      file: { type: "string" },
      folder: { type: "string" },
      reserve: { type: "boolean" },
      noLaunch: { type: "boolean" },
      bump: { type: "string" },
      comment: { type: "string" },
      rev: { type: "string" },
    },
    required: ["vaultPath", "action"],
    additionalProperties: false,
  },
  async run(args) {
    var root = trimSlash(args && args.vaultPath);
    if (!root) throw new Error("Link the panel to your Atelier PDM vault first.");
    var req = { action: String(args.action || "").toLowerCase() };
    if (args.file) req.file = args.file;
    if (args.folder) req.folder = args.folder;
    if (args.reserve) req.reserve = true;
    if (args.noLaunch) req.no_launch = true;
    if (args.bump) req.bump = args.bump;
    if (args.comment) req.comment = args.comment;
    if (args.rev) req.rev = args.rev;
    req.app = "physcad";      // open STEP/STL copies in PhysCAD, not another program
    return askAtelier(root, req);
  },
});

/* Command: save the open document over a part that is checked out to you -
 * same file, same part number, no new number is spent. The plugin writes the
 * document's JSON straight into the vault copy and Atelier refreshes its
 * records (hash, sandbox copy, audit trail) around it. */
physcad.commands.register({
  id: "atelier_saveOver",
  title: "Atelier PDM: Save changes to the checked-out part",
  description: "Write the open document over a vault part that is checked out to you (same file, same part number).",
  params: {
    type: "object",
    properties: {
      vaultPath: { type: "string" },
      file: { type: "string" },
    },
    required: ["vaultPath", "file"],
    additionalProperties: false,
  },
  async run(args) {
    var root = trimSlash(args && args.vaultPath);
    var rel = trimSlash((args && args.file) || "");
    if (!root || !rel) throw new Error("Select the part in the vault list first.");
    await statusOf(root);                       // fails early if the link is stale
    var sep = root.indexOf("\\") >= 0 ? "\\" : "/";
    var target = root + sep + rel.split(/[\\/]/).join(sep);
    var json = await documentJson();
    if (!json) {
      throw new Error("PhysCAD couldn't read the open document as JSON. Save it with PhysCAD's own Save, then use Check in.");
    }
    await fileCall("write", target, json);
    var out = await askAtelier(root, { action: "save_over", file: rel.split(/[\\/]/).pop() });
    if (out && out.ok === false) {
      throw new Error(out.message || "Atelier couldn't record the save.");
    }
    return { file: target, message: (out && out.message) || "Changes saved into the vault." };
  },
});

/* The exact .physcad contents of the open document. document.getJson answers
 * { json: "<the document as JSON>" } - unwrap it; a bare string or a plain
 * document object is accepted too. Returns "" when it isn't available or
 * doesn't look like a .physcad document. */
async function documentJson() {
  var json = "";
  try {
    var raw = await physcad.commands.run("document.getJson", {});
    if (typeof raw === "string" && raw) { json = raw; }
    else if (raw && typeof raw === "object") {
      var inner = raw.json;
      if (typeof inner !== "string" || !inner) inner = raw.document || raw.doc || raw.data;
      if (typeof inner === "string" && inner) { json = inner; }
      else if (raw.format || raw.features || raw.components) {
        json = JSON.stringify(raw);                      // already a document
      }
    }
  } catch (e) { /* an older PhysCAD: nothing we can read */ }
  /* Safety: only accept something that really is a .physcad document. */
  if (!/^\s*\{/.test(json) || json.indexOf('"format"') < 0) return "";
  return json;
}

/* Command: save the open document into the vault as a new numbered part -
 * with no Save dialog. PhysCAD's document.getJson returns the exact contents
 * of a .physcad file, and the vault folder is one the person approved (the
 * panel browses it), so the plugin can ask Atelier for the next part number,
 * write the numbered file straight into that folder with physcad.files.write,
 * and let Atelier register it checked out to the person. If document.getJson
 * isn't available (an older PhysCAD), it falls back to PhysCAD's own Save As
 * dialog and files whatever was saved there. */
physcad.commands.register({
  id: "atelier_saveToVault",
  title: "Atelier PDM: Save document to vault",
  description: "Save the open document into the vault: Atelier gives it the next part number in the folder being browsed and adds it to the vault, checked out to you. No Save dialog.",
  params: {
    type: "object",
    properties: {
      vaultPath: { type: "string" },
      folder: { type: "string" },
      partName: { type: "string" },
      description: { type: "string" },
    },
    required: ["vaultPath", "folder"],
    additionalProperties: false,
  },
  async run(args) {
    var root = trimSlash(args && args.vaultPath);
    if (!root) throw new Error("Link the panel to your Atelier PDM vault first.");
    var folder = trimSlash(args && args.folder);
    if (!folder) throw new Error("Browse into a project's Parts or Assemblies folder first, then save.");
    await statusOf(root);                       // fails early if the link is stale
    /* The folder the panel passes is inside the vault; make it vault-relative. */
    var rel = folder.toLowerCase().indexOf(root.toLowerCase()) === 0
      ? folder.slice(root.length).replace(/^[\\/]+/, "") : folder;
    if (!rel) throw new Error("Browse into a project's Parts or Assemblies folder first, then save.");

    /* 1. The exact .physcad contents of the open document. */
    var json = await documentJson();
    var haveJson = !!json;

    if (haveJson) {
      /* 2. The next part number in this folder (peeked, not reserved: the
       * name is only burned into the vault when Atelier registers the file). */
      var num = await askAtelier(root, { action: "next_number", folder: rel });
      var pn = String((num && num.number) || "").trim();
      if (!pn) throw new Error("Atelier didn't return a part number for that folder.");
      /* 3. The file name: "<number> <part name>.physcad". The name typed in
       * the panel wins (it lands in the vault record via the file name);
       * otherwise the document's own name. */
      var doc = null;
      try { doc = await physcad.model.document(); } catch (e2) { doc = null; }
      var docName = String((args && args.partName) || (doc && (doc.name || doc.partName)) || "")
        .replace(/[\\/:*?"<>|]+/g, "-").trim() || "Untitled";
      var sep = root.indexOf("\\") >= 0 ? "\\" : "/";
      var fname = pn + " " + docName + ".physcad";
      var target = root + sep + rel.split(/[\\/]/).join(sep) + sep + fname;
      /* 4. Write it straight into the vault folder (approved when the panel
       * linked - if not, fileCall asks once). */
      await fileCall("write", target, json);
      /* 5. Atelier registers it in the vault, checked out to you. */
      var out = await askAtelier(root, {
        action: "save_to_vault", file: target, folder: rel, checkout: true,
        description: String((args && args.description) || ""), app: "physcad",
      });
      if (out && out.ok === false) {
        throw new Error(out.message || "Atelier couldn't add the file to the vault.");
      }
      return { file: target, message: (out && out.message)
        || ("Saved '" + fname + "' into the vault.") };
    }

    /* Fallback: PhysCAD's own Save As dialog; it answers with the saved path. */
    try {
      await physcad.ui.toast("PhysCAD will ask where to save. Any name works - "
        + "Atelier numbers the file when it goes into the vault.", "info");
    } catch (e3) { /* toasts are rate-limited; the dialog explains */ }
    var saved = null;
    try {
      saved = await physcad.commands.run("document.saveAs", {});
    } catch (e4) {
      throw new Error("PhysCAD couldn't start the save (" + ((e4 && e4.message) || e4) + ").");
    }
    var savedPath = "";
    if (typeof saved === "string") savedPath = saved;
    else if (saved && typeof saved === "object") {
      for (var k in saved) {
        if (typeof saved[k] === "string" && /\.physcad$/i.test(saved[k])) { savedPath = saved[k]; break; }
      }
    }
    if (!savedPath) throw new Error("The save was canceled, so nothing went into the vault.");
    /* Atelier numbers it and adds it to the vault, checked out to you. */
    var out2 = await askAtelier(root, {
      action: "save_to_vault", file: savedPath, folder: rel, checkout: true,
      description: String((args && args.description) || ""), app: "physcad",
    });
    return { file: savedPath, message: (out2 && out2.message)
      || ("Saved '" + savedPath.split("/").pop().split("\\").pop() + "' into the vault.") };
  },
});

/* Command: split the open PhysCAD assembly into numbered part files.
 * The open document is staged as JSON into Atelier's working folder and
 * Atelier (which owns the vault, numbering and registration) does the
 * split - so the parts land in the vault exactly as if the desktop app
 * had split them. Works on .physcad assemblies (plain JSON documents). */
physcad.commands.register({
  id: "atelier_splitAssembly",
  title: "Atelier PDM: Split assembly into parts",
  description: "Split the open assembly into numbered part files in the vault folder the panel is browsing. Atelier splits it and registers the parts.",
  params: {
    type: "object",
    properties: {
      vaultPath: { type: "string" },
      folder: { type: "string" },
    },
    required: ["vaultPath"],
    additionalProperties: false,
  },
  async run(args) {
    var root = trimSlash((args && args.vaultPath) || (await physcad.storage.get("vaultPath")) || "");
    if (!root) throw new Error("Link the panel to your Atelier PDM vault first.");
    await statusOf(root);                       // fails early if the link is stale
    var folder = trimSlash((args && args.folder) || (await physcad.storage.get("vaultFolder")) || "");
    var rel = folder.toLowerCase().indexOf(root.toLowerCase()) === 0
      ? folder.slice(root.length).replace(/^[\\/]+/, "") : folder;
    if (!rel) throw new Error("Browse into a project's Parts folder first, then split.");
    var json = await documentJson();
    if (!json) throw new Error("PhysCAD couldn't read the open document as JSON - save it first.");
    var st = await statusOf(root);
    var sandbox = trimSlash(st.sandbox || "");
    if (!sandbox) throw new Error("Atelier's working folder isn't known - open Atelier PDM once, then try again.");
    var sep = sandbox.indexOf("\\") >= 0 ? "\\" : "/";
    var stage = sandbox + sep + "_split_src.physcad";
    await fileCall("write", stage, json);       // PhysCAD publishes writes at once, so Atelier sees it
    var out = await askAtelier(root, { action: "split", file: stage, folder: rel, app: "physcad" });
    var files = (out && out.files) || [];
    var names = files.map(function (f) { return f.file; });
    try { await fileCall("write", stage + ".done", "1"); } catch (e) { /* best effort */ }
    return {
      files: files,
      message: (out && out.message) || ("Split into " + names.length + " part(s)."),
      folder: rel,
    };
  },
});

/* PhysCAD 0.9.30+ keeps linked parts (Add to File, linked) in sync with their
 * files. These two thin commands expose Sync Linked Parts and Check Linked
 * Parts to the panel, so converted/linked assemblies can be refreshed without
 * leaving PhysCAD. On older PhysCAD they simply report that the command is
 * unknown. */
physcad.commands.register({
  id: "atelier_syncLinked",
  title: "Atelier PDM: Sync linked parts",
  description: "Bring linked parts (added with Add to File, linked) up to their files' latest (document.syncLinked).",
  params: { type: "object", properties: {}, additionalProperties: false },
  async run() {
    try {
      var r = await physcad.commands.run("document.syncLinked", {});
      return r || { synced: true };
    } catch (e) {
      throw new Error("Sync linked parts isn't available in this PhysCAD (" + ((e && e.message) || e) + ").");
    }
  },
});

physcad.commands.register({
  id: "atelier_checkLinks",
  title: "Atelier PDM: Check linked parts",
  description: "Check each linked part's file now: ok, changed (sync available) or missing (document.checkLinks).",
  params: { type: "object", properties: {}, additionalProperties: false },
  async run() {
    try {
      var r = await physcad.commands.run("document.checkLinks", {});
      return r || { checked: true };
    } catch (e) {
      throw new Error("Check linked parts isn't available in this PhysCAD (" + ((e && e.message) || e) + ").");
    }
  },
});

