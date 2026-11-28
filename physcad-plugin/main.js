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
    if (!dir && base.charAt(0) === ".") continue;
    out.push({ name: name, base: base, dir: dir });
  }
  return out;
}

function trimSlash(p) {
  return String(p || "").replace(/[\\/]+$/, "");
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
  var text = await physcad.files.read(trimSlash(root) + "/atelier_status.json");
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
    var res = await physcad.files.list(p);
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
             revisions_enabled: data.revisions_enabled !== 0 };
  },
});

/* ============================================================================
 * The bridge: one small JSON request, answered by the Atelier PDM app
 * (main window or a docked panel) about once a second. Actions Atelier
 * understands: ping, status, open, check_out, check_in, undo,
 * save_to_vault, next_number.
 * ==========================================================================*/
physcad.commands.register({
  id: "atelier_request",
  title: "Atelier PDM: Ask Atelier",
  description: "Send a request to the Atelier PDM app (open, check_out, check_in, undo, next_number, ping) and wait for its answer.",
  params: {
    type: "object",
    properties: {
      vaultPath: { type: "string" },
      action: { type: "string" },
      file: { type: "string" },
      folder: { type: "string" },
      reserve: { type: "boolean" },
    },
    required: ["vaultPath", "action"],
    additionalProperties: false,
  },
  async run(args) {
    var root = trimSlash(args && args.vaultPath);
    if (!root) throw new Error("Link the panel to your Atelier PDM vault first.");
    var st = await statusOf(root);
    var bridge = bridgeOf(st);
    if (!bridge) {
      throw new Error("Couldn't work out where the Atelier bridge is. Open Atelier PDM once so it "
        + "refreshes, then try again.");
    }
    var id = requestId();
    var req = { id: id, action: String(args.action || "").toLowerCase() };
    if (args.file) req.file = args.file;
    if (args.folder) req.folder = args.folder;
    if (args.reserve) req.reserve = true;
    await physcad.files.write(bridge + "/requests/" + id + ".json", JSON.stringify(req, null, 1));
    var respPath = bridge + "/responses/" + id + ".json";
    for (var i = 0; i < 24; i++) {                  // ~8 s, inside the guide's silence limit
      await sleep(350);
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
    throw new Error("Atelier PDM didn't answer. Is the Atelier app running on this PC?");
  },
});
