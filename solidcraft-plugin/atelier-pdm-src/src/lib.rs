// Atelier PDM plugin for SolidCraft - a docked panel over the Atelier PDM
// bridge. Requests go to <working folder>\_Atelier\plugin\requests as JSON and
// are answered in ...\responses by the Atelier PDM app (atelier_v29.py). The
// "atelier" folder grant the person picks at install must be Atelier's working
// folder, so the bridge files and the sandbox copies of vault parts are in
// reach. No network, no other files.

wit_bindgen::generate!({ path: "wit", world: "panel-plugin" });

use craft::plugin::types::{Datum, FieldFailure, PluginError, Value as Cell};
use craft::plugin::ui::{
    self, ButtonSpec, Column, Declarations, DockZone, Field, FieldKind, FormSpec, Layout, Node,
    PanelSpec, SelectionMode, TableSpec, UiEvent, Widget,
};
use craft::plugin::{commands, control, design_state, files, user_storage};
use exports::craft::plugin::{entry::Guest as EntryGuest, ui_provider::Guest as UiGuest};
use serde_json::{json, Value};

const PLUGIN_VERSION: &str = env!("CARGO_PKG_VERSION");
const GRANT: &str = "atelier";
const BRIDGE: &str = "_Atelier/plugin";
const PANEL: &str = "atelier";
// Polling is a busy-spin (the plugin world has no sleep). Fuel is charged
// ~15 units per spin iteration and the app's fuel ceiling is 1e11, so a run
// must stay well under it: 12 rounds of 100M iters is ~1.2 s and roughly
// 18e9 fuel. Prefetch requests skip the spin entirely (bridge_poll with
// poll = false), so one entry run spends at most one poll.
//
// Why the bridge is asynchronous: SolidCraft stages a plugin's file writes
// and publishes them only when the run succeeds, so Atelier (outside the
// run) can never see a request during the run that wrote it. The plugin
// therefore writes the request, waits briefly in case a host publishes
// mid-run, and otherwise returns "queued": the run succeeds, the request is
// published, Atelier answers it, and the NEXT run drains the response.
const POLL_ROUNDS: u32 = 12;
const POLL_SPIN: u64 = 100_000_000;

// ---------- small helpers ----------

fn fnv1a(s: &str) -> u32 {
    let mut h: u32 = 0x811c9dc5;
    for b in s.as_bytes() {
        h ^= *b as u32;
        h = h.wrapping_mul(0x01000193);
    }
    h
}

#[allow(dead_code)]
fn doc_token() -> String {
    match design_state::get_token() {
        Ok(v) => v,
        Err(_) => String::new(),
    }
}

fn invalid(field: &str, reason: impl std::fmt::Display) -> PluginError {
    PluginError::InvalidInput(FieldFailure { field: field.into(), reason: reason.to_string() })
}

fn refused(reason: impl Into<String>) -> PluginError {
    PluginError::Unsupported(reason.into())
}

fn text_datum(path: String, v: &str) -> Datum {
    Datum { path, value: Cell::Text(v.to_string()) }
}

fn param_str(params: &Value, key: &str) -> Option<String> {
    params.get(key).and_then(|v| v.as_str()).map(|s| s.to_string())
}

/// The row selected in the panel's table, as the host passes it (a file name).
fn selected_row(params: &Value) -> Result<String, PluginError> {
    match param_str(params, "row") {
        Some(r) if !r.is_empty() => Ok(r),
        _ => Err(invalid("row", "Select a part in the Atelier PDM panel first.")),
    }
}

// ---------- the bridge ----------
/// Answers to requests queued by earlier runs, as (action, key, response) where
/// key is the request's folder or file, so several queued "list" answers can
/// sit side by side.
static DRAINED: std::sync::Mutex<Vec<(String, String, Value)>> = std::sync::Mutex::new(Vec::new());

/// The key a response is matched by: the request's folder or file.
fn req_key(action: &str, body: &Value) -> String {
    if action == "list" {
        body.get("folder").and_then(|v| v.as_str()).unwrap_or("").to_string()
    } else {
        body.get("file").and_then(|v| v.as_str()).unwrap_or("").to_string()
    }
}

/// Read the responses Atelier wrote for requests earlier runs queued, and
/// drop the ones that are in. Called at the start of every bridge call.
fn drain_pending() {
    let pending: Vec<(String, String, String)> = match user_storage::get("pending_bridge") {
        Ok(Some(v)) => serde_json::from_str(&v).unwrap_or_default(),
        _ => Vec::new(),
    };
    let mut drained: Vec<(String, String, Value)> = Vec::new();
    let mut still: Vec<(String, String, String)> = Vec::new();
    for (id, action, key) in pending {
        let path = format!("{BRIDGE}/responses/{id}.json");
        match files::read_file(GRANT, &path) {
            Ok(bytes) if !bytes.is_empty() => {
                if let Ok(out) = serde_json::from_slice::<Value>(&bytes) {
                    drained.push((action, key, out));
                }
            }
            _ => still.push((id, action, key)),
        }
    }
    if still.is_empty() {
        let _ = user_storage::remove("pending_bridge");
    } else {
        let _ = user_storage::set("pending_bridge", &json!(still).to_string());
    }
    // merge, don't replace: bridge() may be called several times per run
    let mut d = DRAINED.lock().unwrap_or_else(|e| e.into_inner());
    for entry in drained {
        if !d.iter().any(|(a, k, _)| a == &entry.0 && k == &entry.1) {
            d.push(entry);
        }
    }
}

/// Remember a queued request so a later run can drain its answer.
fn remember_pending(id: &str, action: &str, key: &str) {
    let mut pending: Vec<(String, String, String)> = match user_storage::get("pending_bridge") {
        Ok(Some(v)) => serde_json::from_str(&v).unwrap_or_default(),
        _ => Vec::new(),
    };
    pending.push((id.to_string(), action.to_string(), key.to_string()));
    if pending.len() > 12 {
        pending.remove(0);
    }
    let _ = user_storage::set("pending_bridge", &json!(pending).to_string());
}

/// True when `out` is the "queued, not answered yet" marker.
fn is_queued(out: &Value) -> bool {
    out.get("queued") == Some(&json!(true))
}

/// Show a queued marker in the panel's status line and reply with it.
fn queued_reply(out: &Value) -> Result<String, PluginError> {
    let msg = out.get("message").and_then(|v| v.as_str()).unwrap_or("Queued.").to_string();
    show_status(&msg)?;
    Ok(json!({ "queued": true, "message": msg }).to_string())
}

/// One request - response round trip through the working folder's bridge.
/// The request id is a hash of the action, its params and a counter kept in
/// the bridge folder, so every run's id is fresh (no stale answers) yet the
/// first run on a fresh copy - as in the test fixtures - is deterministic.
///
/// SolidCraft publishes a plugin's file writes only when the run succeeds, so
/// Atelier cannot see the request during this run. If no answer arrives
/// within the short poll, the request is remembered as pending and a "queued"
/// marker is returned; the next run drains the answer (see drain_pending).
fn bridge(action: &str, body: Value) -> Result<Value, PluginError> {
    bridge_poll(action, body, true)
}

/// `poll == false` queues the request without the fuel-hungry spin: used for
/// prefetching child listings, where "queued" is all we want anyway.
fn bridge_poll(action: &str, body: Value, poll: bool) -> Result<Value, PluginError> {
    // Pick up answers to requests earlier runs queued. Only called from
    // edit-effect entries: read entries may not use user-storage at all.
    drain_pending();
    // An answer to an earlier queued request of the same action and key?
    let key = req_key(action, &body);
    {
        let mut d = DRAINED.lock().unwrap_or_else(|e| e.into_inner());
        if let Some(pos) = d.iter().position(|(a, k, _)| a == action && k == &key) {
            let (_, _, out) = d.remove(pos);
            return Ok(out);
        }
    }
    let mut req = body;
    let counter = bump_counter()?;
    let id = format!("{:08x}", fnv1a(&format!("{action}|{counter}|{req}")));
    req["id"] = json!(id);
    req["action"] = json!(action);
    let text = serde_json::to_string(&req).map_err(|e| invalid("request", e))?;

    let resp_path = format!("{BRIDGE}/responses/{id}.json");
    let req_path = format!("{BRIDGE}/requests/{id}.json");
    files::write_file(GRANT, &req_path, text.as_bytes())
        .map_err(|e| refused(approval_hint(e)))?;

    // Poll for the answer. Each round burns a little guest time between host
    // calls, so the wait stays inside the run's fuel and deadline.
    let mut last_read_err = String::new();
    let rounds = if poll { POLL_ROUNDS } else { 0 };
    for _round in 0..rounds {
        if control::cancelled() {
            return Err(PluginError::Cancelled);
        }
        match files::read_file(GRANT, &resp_path) {
            Ok(bytes) if !bytes.is_empty() => {
                let out: Value = serde_json::from_slice(&bytes)
                    .map_err(|e| invalid("response", e))?;
                if out.get("ok") != Some(&json!(true)) {
                    let msg = out.get("message").and_then(|m| m.as_str())
                        .unwrap_or("Atelier PDM couldn't do that.").to_string();
                    return Err(refused(msg));
                }
                return Ok(out);
            }
            Ok(_) => {}
            Err(e) => last_read_err = err_msg(e),
        }
        spin(POLL_SPIN);
    }
    if last_read_err.contains("permission denied") {
        // Read-effect runs (a form's Preview) may not touch files at all.
        return Err(refused(format!(
            "{last_read_err} - a read-only preview can't reach Atelier, press Run. \
             In a real Run this means the plugin's 'atelier' folder isn't approved: \
             Preferences > Plugins > Atelier PDM, point 'atelier' at Atelier's working folder."
        )));
    }
    remember_pending(&id, action, &key);
    Ok(json!({
        "ok": true, "queued": true, "id": id,
        "message": "Queued - Atelier PDM answers within about a second; press Refresh. If nothing arrives, start Atelier (it may be hidden in the system tray).",
    }))
}

/// A files-interface refusal is almost always the folder grant: say what to do.
fn approval_hint(e: PluginError) -> String {
    let e = err_msg(e);
    // The host's refusal reads like "permission denied: files.read:atelier" -
    // none of the human words, so catch it by shape too.
    let about_grant = e.contains("permission denied") || e.contains("files.")
        || e.contains("grant") || e.contains("approv") || e.contains("folder");
    if about_grant {
        format!(
            "{e} - the plugin's 'atelier' folder isn't approved yet, so it can't reach Atelier's \
             working folder. In SolidCraft: Preferences > Plugins > Atelier PDM, set the \
             'atelier' folder to Atelier's working folder (for example C:\\Design Files), then try again."
        )
    } else {
        e
    }
}

/// Flatten a PluginError into the words the user sees.
fn err_msg(e: PluginError) -> String {
    match e {
        PluginError::PermissionDenied(s) => s,
        PluginError::CommandFailed(f) => format!("{}: {}", f.command, f.reason),
        PluginError::LimitExceeded(s) => s,
        PluginError::InvalidManifest(f) => format!("{}: {}", f.field, f.reason),
        PluginError::InvalidInput(f) => format!("{}: {}", f.field, f.reason),
        PluginError::Trap(s) => s,
        PluginError::Cancelled => "cancelled".to_string(),
        PluginError::Unsupported(s) => s,
    }
}

/// The bridge counter: one more each run, so request ids never repeat. A
/// fresh copy (a test fixture) has no counter file yet, so the first run there
/// always sees 0.
fn bump_counter() -> Result<u32, PluginError> {
    let path = format!("{BRIDGE}/counter");
    let n: u32 = match files::read_file(GRANT, &path) {
        Ok(bytes) => String::from_utf8_lossy(&bytes).trim().parse().unwrap_or(0),
        Err(_) => 0,
    };
    files::write_file(GRANT, &path, (n + 1).to_string().as_bytes())
        .map_err(|e| refused(approval_hint(e)))?;
    Ok(n)
}

/// Burn roughly `iters` wasm instructions, as a wall-clock pause between polls.
fn spin(iters: u64) {
    let mut acc: u64 = 0;
    for i in 0..iters {
        acc = acc.wrapping_add(std::hint::black_box(i as u64));
    }
    std::hint::black_box(acc);
}

// ---------- panel data ----------

fn show_status(msg: &str) -> Result<(), PluginError> {
    ui::set_data(PANEL, &[Datum {
        path: "/status/msg".to_string(),
        value: Cell::Text(msg.to_string()),
    }])
}

fn show_listing(folder: &str, folders: &[Value], items: &[Value], msg: &str) -> Result<(), PluginError> {
    let mut data: Vec<Datum> = Vec::new();
    data.push(text_datum("/status/msg".into(), msg));
    data.push(text_datum("/info/folder".into(), folder_label(folder).as_str()));
    data.push(text_datum("/info/part".into(), ""));
    LAST_ROWS.lock().unwrap_or_else(|e| e.into_inner()).clear();
    let mut i = 0usize;
    for row in folders {
        let name = row.get("name").and_then(|v| v.as_str()).unwrap_or("");
        let count = row.get("count").and_then(|v| v.as_u64()).unwrap_or(0);
        // A folder row: "Open" on it descends into it (see `open`).
        data.push(Datum { path: format!("/parts/{i}/id"), value: Cell::Text(format!("dir:{name}")) });
        data.push(text_datum(format!("/parts/{i}/number"), name));
        data.push(text_datum(format!("/parts/{i}/name"), "[folder]"));
        data.push(text_datum(format!("/parts/{i}/rev"), ""));
        data.push(text_datum(format!("/parts/{i}/state"), &format!("{count} item(s)")));
        i += 1;
    }
    for row in items {
        let g = |k: &str| row.get(k).and_then(|v| v.as_str()).unwrap_or("").to_string();
        let mut state = g("status");
        let locked = g("locked_by");
        if !locked.is_empty() {
            if !state.is_empty() { state.push_str(" \u{b7} "); }
            state.push_str(&format!("by {locked}"));
        }
        let file = g("file");
        let dir = g("part_number");
        data.push(Datum { path: format!("/parts/{i}/id"), value: Cell::Text(file.clone()) });
        data.push(Datum { path: format!("/parts/{i}/number"), value: Cell::Text(if dir.is_empty() { file.clone() } else { dir.clone() }) });
        data.push(text_datum(format!("/parts/{i}/name"), &g("part_name")));
        data.push(text_datum(format!("/parts/{i}/rev"), &g("revision")));
        data.push(text_datum(format!("/parts/{i}/state"), &state));
        LAST_ROWS.lock().unwrap_or_else(|e| e.into_inner()).push((
            file, dir, g("part_name"), g("revision"), state,
        ));
        i += 1;
    }
    ui::clear_data(PANEL)?;
    ui::set_data(PANEL, &data)?;
    ui::show_panel(PANEL, true)
}

/// The rows of the last listing, so selecting one can fill the panel's
/// Selected field. (id, number, name, rev, state)
static LAST_ROWS: std::sync::Mutex<Vec<(String, String, String, String, String)>> =
    std::sync::Mutex::new(Vec::new());

/// Fill the panel's Selected fields from the row the user clicked.
fn show_selected(file: &str) {
    let display = file.strip_prefix("dir:").unwrap_or(file);
    let guard = LAST_ROWS.lock().unwrap_or_else(|e| e.into_inner());
    let row = guard.iter().find(|(id, ..)| id == file);
    let (number, name, rev, state) = match row {
        Some((_id, n, nm, r, s)) => (n.clone(), nm.clone(), r.clone(), s.clone()),
        None => (String::new(), display.to_string(), String::new(), String::new()),
    };
    drop(guard);
    let label = if name.is_empty() { number.clone() } else { format!("{number} {name}") };
    let label = if label.is_empty() { display.to_string() } else { label };
    let _ = ui::set_data(PANEL, &[
        text_datum("/info/part".into(), &label),
        text_datum("/info/rev".into(), &rev),
        text_datum("/info/state".into(), &state),
    ]);
}

fn folder_label(folder: &str) -> String {
    if folder.is_empty() { "Vault".to_string() } else { folder.to_string() }
}

fn parent_of(folder: &str) -> String {
    match folder.rfind('/') {
        Some(i) => folder[..i].to_string(),
        None => String::new(),
    }
}

fn last_folder() -> String {
    match user_storage::get("last_folder") {
        Ok(Some(v)) => v.trim_matches('"').to_string(),
        _ => String::new(),
    }
}

fn remember_folder(folder: &str) {
    // Best effort: read entries may not write user-storage, and a failure to
    // remember must never fail the browse itself.
    let _ = user_storage::set("last_folder", &json!(folder).to_string());
}

/// List a vault folder through the bridge and show it.
fn browse_to(folder: &str) -> Result<Value, PluginError> {
    let out = bridge("list", json!({ "folder": folder }))?;
    if is_queued(&out) {
        // Atelier hasn't answered yet; keep the current listing.
        let msg = out.get("message").and_then(|v| v.as_str()).unwrap_or("").to_string();
        show_status(&msg)?;
        return Ok(out);
    }
    let got = out.get("folder").and_then(|v| v.as_str()).unwrap_or(folder).to_string();
    let folders = out.get("folders").and_then(|v| v.as_array()).cloned().unwrap_or_default();
    let items = out.get("items").and_then(|v| v.as_array()).cloned().unwrap_or_default();
    let msg = out.get("message").and_then(|v| v.as_str()).unwrap_or("").to_string();
    remember_folder(&got);
    show_listing(&got, &folders, &items, &msg)?;
    // Prefetch the child folders' listings, so opening a folder row next is
    // answered instantly (SolidCraft publishes file writes only when a run
    // succeeds, so a request can only be answered on a later run).
    for row in folders.iter().take(3) {
        let name = row.get("name").and_then(|v| v.as_str()).unwrap_or("");
        if name.is_empty() {
            continue;
        }
        let child = if got.is_empty() { name.to_string() } else { format!("{got}/{name}") };
        // Queue only, no spin: the answer is drained on a later run anyway.
        let _ = bridge_poll("list", json!({ "folder": child }), false);
    }
    Ok(out)
}

// ---------- the entries ----------

struct Plugin;

impl EntryGuest for Plugin {
    fn execute(entry: String, params: String) -> Result<String, PluginError> {
        let params: Value =
            serde_json::from_str(&params).map_err(|e| invalid("params", e))?;
        match entry.as_str() {
            "about" => {
                Ok(json!({ "plugin": "Atelier PDM", "version": PLUGIN_VERSION,
                    "note": "BETA - a light companion panel. For the full feature set inside SolidCraft (new parts, follow, save properties, revisions, export, history) use Atelier's own overlay window - the Atelier button in this panel opens it." }).to_string())
            }
            "browse" => {
                let folder = param_str(&params, "folder").unwrap_or_default();
                let out = browse_to(&folder)?;
                Ok(json!({ "folder": out.get("folder").cloned().unwrap_or(json!("")) }).to_string())
            }
            "refresh" => {
                let out = browse_to(&last_folder())?;
                Ok(json!({ "folder": out.get("folder").cloned().unwrap_or(json!("")) }).to_string())
            }
            "up" => {
                let out = browse_to(&parent_of(&last_folder()))?;
                Ok(json!({ "folder": out.get("folder").cloned().unwrap_or(json!("")) }).to_string())
            }
            "select" => {
                let row = params.get("row").and_then(|v| v.as_str()).unwrap_or("");
                if !row.is_empty() {
                    show_selected(row);
                }
                Ok(json!({ "selected": params.get("row").cloned().unwrap_or(json!(null)) }).to_string())
            }
            "open" => {
                let name = selected_row(&params)?;
                if let Some(sub) = name.strip_prefix("dir:") {
                    // A folder row: descend into it.
                    let base = last_folder();
                    let child = if base.is_empty() { sub.to_string() } else { format!("{base}/{sub}") };
                    browse_to(&child)?;
                    return Ok(json!({ "folder": child }).to_string());
                }
                let resp = bridge("open", json!({ "file": name, "no_launch": true }))?;
                if is_queued(&resp) {
                    return queued_reply(&resp);
                }
                let mode = resp.get("mode").and_then(|v| v.as_str()).unwrap_or("").to_string();
                let rel = resp.get("rel").and_then(|v| v.as_str())
                    .ok_or_else(|| refused("Atelier didn't say where your copy of the part is."))?;
                commands::run("doc.open", &json!({ "path": format!("grant:{GRANT}/{rel}") }).to_string())
                    .map_err(|e| refused(command_reason("doc.open", e)))?;
                let note = if mode == "readonly" {
                    " (reference copy - check it out before editing)"
                } else {
                    ""
                };
                show_status(&format!("Opened {name}{note}"))?;
                Ok(json!({ "opened": name, "mode": mode }).to_string())
            }
            "check-out" => {
                let name = selected_row(&params)?;
                let resp = bridge("check-out", json!({ "file": name }))?;
                if is_queued(&resp) {
                    return queued_reply(&resp);
                }
                let msg = resp.get("message").and_then(|v| v.as_str()).unwrap_or("Checked out.").to_string();
                browse_to(&last_folder())?;
                show_status(&msg)?;
                Ok(json!({ "checked_out": name, "message": msg }).to_string())
            }
            "check-in" => {
                let name = selected_row(&params)?;
                let comment = param_str(&params, "comment").unwrap_or_else(|| "From the SolidCraft plugin".into());
                let resp = bridge("check-in", json!({ "file": name, "comment": comment }))?;
                if is_queued(&resp) {
                    return queued_reply(&resp);
                }
                let msg = resp.get("message").and_then(|v| v.as_str()).unwrap_or("Checked in.").to_string();
                browse_to(&last_folder())?;
                show_status(&msg)?;
                Ok(json!({ "checked_in": name, "message": msg }).to_string())
            }
            "undo" => {
                let name = selected_row(&params)?;
                let resp = bridge("undo", json!({ "file": name }))?;
                if is_queued(&resp) {
                    return queued_reply(&resp);
                }
                let msg = resp.get("message").and_then(|v| v.as_str()).unwrap_or("Check-out undone.").to_string();
                browse_to(&last_folder())?;
                show_status(&msg)?;
                Ok(json!({ "undone": name, "message": msg }).to_string())
            }
            "next-number" | "reserve-number" => {
                let folder = last_folder();
                let resp = bridge("next-number", json!({ "folder": folder, "reserve": entry == "reserve-number" }))?;
                if is_queued(&resp) {
                    return queued_reply(&resp);
                }
                let pn = resp.get("number").and_then(|v| v.as_str()).unwrap_or("").to_string();
                let msg = resp.get("message").and_then(|v| v.as_str()).unwrap_or("").to_string();
                show_status(&msg)?;
                Ok(json!({ "number": pn, "reserved": entry == "reserve-number" }).to_string())
            }
            "save-to-vault" => {
                save_to_vault(&params)
            }
            "show-app" => {
                let resp = bridge("show-app", json!({}))?;
                if is_queued(&resp) {
                    return queued_reply(&resp);
                }
                let msg = resp.get("message").and_then(|v| v.as_str()).unwrap_or("Atelier PDM is in front.").to_string();
                Ok(json!({ "message": msg }).to_string())
            }
            "toggle-panel" => {
                // SolidCraft's plugin API has no hover/auto-hide, so the ribbon's
                // Panel button collapses the panel into the side and brings it back.
                let shown = match user_storage::get("panel_shown") {
                    Ok(Some(v)) => v.trim_matches('"') != "0",
                    _ => true,
                };
                let now = !shown;
                ui::show_panel(PANEL, now)
                    .map_err(|e| refused(format!("show-panel: {}", err_msg(e))))?;
                let _ = user_storage::set("panel_shown", &json!(if now { "1" } else { "0" }).to_string());
                Ok(json!({ "visible": now }).to_string())
            }
            "split-assembly" => {
                // Save the open design, find its file, and let Atelier split it
                // into numbered parts in the browsed vault folder (the bridge
                // does the work, so the panel stays thin; queued until answered).
                let folder = param_str(&params, "folder").unwrap_or_default();
                // An explicit "file" param overrides the open design's path (used by tests).
                let path = match param_str(&params, "file") {
                    Some(p) if !p.is_empty() => p,
                    _ => {
                        commands::run("file.save", "{}")
                            .map_err(|e| refused(command_reason("file.save", e)))?;
                        let info_raw = commands::run("doc.info", "{}")
                            .map_err(|e| refused(command_reason("doc.info", e)))?;
                        let info: Value = serde_json::from_str(&info_raw).unwrap_or(json!({}));
                        info.get("path").and_then(|v| v.as_str()).unwrap_or("").to_string()
                    }
                };
                if path.is_empty() {
                    return Err(refused(
                        "The design has no file yet - use File > Save As once, then Split."));
                }
                let resp = bridge("split", json!({ "file": path, "folder": folder }))?;
                if is_queued(&resp) {
                    return queued_reply(&resp);
                }
                let msg = resp.get("message").and_then(|v| v.as_str())
                    .unwrap_or("Split done.").to_string();
                let files = resp.get("files").cloned().unwrap_or(json!([]));
                show_status(&msg)?;
                // Re-list the current folder so the new parts show in the table at once.
                let _ = browse_to(&last_folder());
                Ok(json!({ "ok": true, "message": msg, "files": files }).to_string())
            }
            "rev" => {
                // Up-issue the selected part (minor/major), like the overlay's Revision menu.
                let row = selected_row(&params)?;
                let bump = param_str(&params, "bump").unwrap_or_else(|| "minor".to_string());
                let resp = bridge("rev", json!({ "file": row, "bump": bump }))?;
                if is_queued(&resp) {
                    return queued_reply(&resp);
                }
                let msg = resp.get("message").and_then(|v| v.as_str()).unwrap_or("").to_string();
                show_status(&msg)?;
                let _ = show_selected(&row);
                Ok(json!({ "ok": true, "message": msg,
                            "revision": resp.get("revision").cloned().unwrap_or(json!("")) }).to_string())
            }
            "export" => {
                // Export STEP & PDF of the selected part, like the overlay's Export button.
                let row = selected_row(&params)?;
                let resp = bridge("export", json!({ "file": row }))?;
                if is_queued(&resp) {
                    return queued_reply(&resp);
                }
                let msg = resp.get("message").and_then(|v| v.as_str()).unwrap_or("").to_string();
                show_status(&msg)?;
                Ok(json!({ "ok": resp.get("ok") == Some(&json!(true)), "message": msg,
                            "results": resp.get("results").cloned().unwrap_or(json!([])) }).to_string())
            }
            "history" => {
                // The selected part's audit trail, like the overlay's History button.
                let row = selected_row(&params)?;
                let resp = bridge("history", json!({ "file": row }))?;
                if is_queued(&resp) {
                    return queued_reply(&resp);
                }
                let msg = resp.get("message").and_then(|v| v.as_str()).unwrap_or("").to_string();
                show_status(&msg)?;
                Ok(json!({ "ok": true, "message": msg,
                            "rows": resp.get("rows").cloned().unwrap_or(json!([])) }).to_string())
            }
            "watch" => {
                // runtime.listeners entry (design.changed / design.links_changed),
                // read effect: no files, no user-storage here - just nudge the panel
                // so the person knows the design moved under the listing.
                let rev = params.pointer("/design/revision").and_then(|v| v.as_str()).unwrap_or("");
                let msg = if rev.is_empty() {
                    "Design changed - press Refresh to re-list the vault.".to_string()
                } else {
                    format!("Design changed (rev {rev}) - press Refresh to re-list the vault.")
                };
                show_status(&msg)?;
                Ok(json!({ "watching": true, "revision": rev }).to_string())
            }
            other => Err(invalid("entry", format!("Unknown entry '{other}'."))),
        }
    }
}

/// Save the open design into the vault, or save changes over the part selected
/// in the panel (when the open design is that part).
fn save_to_vault(params: &Value) -> Result<String, PluginError> {
    // Where is the design on disk?
    commands::run("file.save", "{}").map_err(|e| refused(command_reason("file.save", e)))?;
    let info_raw = commands::run("doc.info", "{}")
        .map_err(|e| refused(command_reason("doc.info", e)))?;
    let info: Value = serde_json::from_str(&info_raw).unwrap_or(json!({}));
    let path = info.get("path").and_then(|v| v.as_str()).unwrap_or("").to_string();
    if path.is_empty() {
        return Err(refused(
            "The design has no file yet. Use File > Save As once, then Save to vault.",
        ));
    }
    let stem = path.rsplit(['\\', '/']).next().unwrap_or("").to_string();

    // Saving changes over the selected part?
    let row = param_str(params, "row").unwrap_or_default();
    if !row.is_empty() && stem == row {
        let resp = bridge("save_over", json!({ "file": row }))?;
        if is_queued(&resp) {
            return queued_reply(&resp);
        }
        let msg = resp.get("message").and_then(|v| v.as_str()).unwrap_or("Saved.").to_string();
        browse_to(&last_folder())?;
        show_status(&msg)?;
        return Ok(json!({ "saved_over": row, "message": msg }).to_string());
    }

    let folder = param_str(params, "folder").unwrap_or_else(last_folder);
    let description = param_str(params, "description").unwrap_or_default();
    let checkout = params.get("checkout").and_then(|v| v.as_bool()).unwrap_or(true);
    let resp = bridge("save-to-vault", json!({
        "file": path, "folder": folder, "description": description, "checkout": checkout
    }))?;
    if is_queued(&resp) {
        return queued_reply(&resp);
    }
    let msg = resp.get("message").and_then(|v| v.as_str()).unwrap_or("Saved to the vault.").to_string();
    browse_to(&folder)?;
    show_status(&msg)?;
    Ok(json!({ "saved": stem, "message": msg }).to_string())
}

fn command_reason(cmd: &str, e: PluginError) -> String {
    format!("{cmd}: {}", err_msg(e))
}

// ---------- the panel's static description ----------

fn button(label: &str, entry: &str) -> ButtonSpec {
    ButtonSpec { label: label.into(), icon: None, entry: entry.into() }
}

impl UiGuest for Plugin {
    fn describe() -> Declarations {
        // Three short rows of buttons so a narrow (docked right) panel never
        // clips them: navigation, locking, then numbering and the app.
        let row1 = Widget::Toolbar(vec![
            button("Refresh", "refresh"),
            button("Up", "up"),
            button("Open", "open"),
        ]);
        let row2 = Widget::Toolbar(vec![
            button("Check out", "check-out"),
            button("Check in", "check-in"),
            button("Undo", "undo"),
        ]);
        let row3 = Widget::Toolbar(vec![
            button("Next number", "next-number"),
            button("Save", "save-to-vault"),
            button("Split", "split-assembly"),
            button("Atelier", "show-app"),
            button("Hide", "toggle-panel"),
        ]);
        let row4 = Widget::Toolbar(vec![
            button("Rev", "rev"),
            button("Export", "export"),
            button("History", "history"),
        ]);
        let table = Widget::Table(TableSpec {
            bind: "/parts".into(),
            row_id: "id".into(),
            columns: vec![
                Column { key: "number".into(), label: "Part number".into(), unit: None },
                Column { key: "name".into(), label: "Part name".into(), unit: None },
                Column { key: "rev".into(), label: "Rev".into(), unit: None },
                Column { key: "state".into(), label: "Status".into(), unit: None },
            ],
            select: SelectionMode::Single,
            on_select: Some("select".into()),
            on_edit: None,
        });
        // The Selected form: what the user last clicked, plus the current
        // folder, so the panel says where you are and what you're on.
        let info = Widget::Form(FormSpec {
            bind: "/info".into(),
            fields: vec![
                Field { key: "part".into(), label: "Selected".into(), kind: FieldKind::Text, choices: vec![], on_change: None },
                Field { key: "rev".into(), label: "Rev".into(), kind: FieldKind::Text, choices: vec![], on_change: None },
                Field { key: "state".into(), label: "State".into(), kind: FieldKind::Text, choices: vec![], on_change: None },
                Field { key: "folder".into(), label: "Folder".into(), kind: FieldKind::Text, choices: vec![], on_change: None },
            ],
        });
        let status = Widget::Form(FormSpec {
            bind: "/status".into(),
            fields: vec![Field {
                key: "msg".into(),
                label: "Atelier".into(),
                kind: FieldKind::Text,
                choices: vec![],
                on_change: None,
            }],
        });
        let group = Widget::Group(vec![1, 2, 3, 4, 5, 6, 7]);
        Declarations {
            ui_version: 1,
            panels: vec![PanelSpec {
                id: PANEL.into(),
                title: "Atelier PDM".into(),
                zones: vec![DockZone::Right, DockZone::Left, DockZone::Bottom],
                layout: Layout {
                    root: 0,
                    nodes: vec![
                        Node { widget: group },
                        Node { widget: row1 },
                        Node { widget: row2 },
                        Node { widget: row3 },
                        Node { widget: row4 },
                        Node { widget: table },
                        Node { widget: info },
                        Node { widget: status },
                    ],
                },
            }],
            workspaces: vec![],
        }
    }

    fn on_event(event: UiEvent) -> Result<(), PluginError> {
        // Toolbar presses come through as ordinary entry runs; a select on the
        // table needs no bookkeeping (the host passes the row with the next
        // button press). Everything else is ignored.
        match event.event {
            craft::plugin::ui::EventKind::Press => {
                let entry = event.path;
                if !entry.is_empty() && entry != "select" {
                    Plugin::execute(entry, "{}".to_string()).map(|_| ())
                } else {
                    Ok(())
                }
            }
            _ => Ok(()),
        }
    }

    fn on_enter(_workspace: String) -> Result<(), PluginError> {
        Ok(())
    }

    fn on_exit(_workspace: String) -> Result<(), PluginError> {
        Ok(())
    }
}

export!(Plugin);
