"""
Atelier PDM 2.10.0 - windows (atelier_v210_ui.py)
=================================================

    Automation & projects...   account menu (administrators): every 2.10.0 tick box in one place
    Project versions...        toolbar / account menu / right-click, when project versions are switched on
    Shared libraries...        account menu, when shared libraries are switched on

All three use Atelier's own themed dialogs, so they follow the theme and scroll when the screen is small.
"""
import os
import sys

import atelier_common as C

E = None


def attach(module):
    global E
    E = module


def _mods():
    """The logic modules, if they loaded."""
    return (sys.modules.get("atelier_exports"), sys.modules.get("atelier_projects"),
            sys.modules.get("atelier_libshare"))


def _info(app, text, parent=None):
    from tkinter import messagebox
    messagebox.showinfo(E.APP_NAME, text, parent=parent or app.root)


def _say(app, msg, level="info"):
    try:
        app.log(msg, level)
    except Exception:                                           # noqa: BLE001
        pass


# =============================================================================
# Automation & projects (settings)
# =============================================================================
def settings_dialog(app):
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
    ex, pj, lb = _mods()
    if not app.ensure_admin():
        return
    S = app.S
    dlg = E.ThemedDialog(app, "Automation & projects", "Automation, projects and sharing",
                         "Vault-wide settings: they apply to everyone who uses this vault.", width=700,
                         resizable=True)
    body = dlg.body
    V, W = {}, {}

    def head(text):
        ttk.Label(body, text=text, style="CardSection.TLabel").pack(anchor="w", pady=(S(14), S(3)))

    def hint(text, indent=0):
        ttk.Label(body, text=text, style="CardMuted.TLabel", wraplength=S(640 - indent), justify="left").pack(
            anchor="w", padx=(S(indent), 0), pady=(0, S(4)))

    def check(key, text, indent=0):
        v = tk.BooleanVar(value=C.flag(key))
        cb = ttk.Checkbutton(body, text=text, variable=v, style="Dialog.TCheckbutton")
        cb.pack(anchor="w", padx=(S(indent), 0), pady=S(1))
        V[key], W[key] = v, cb
        return cb

    # ---- manufacturing files
    head("MANUFACTURING FILES - made when a part is checked in")
    check("auto_step", "Create a STEP file with each part (for CAM, suppliers and long-term archive)")
    check("auto_stl", "Create an STL mesh with each part (used for the 3D preview)")
    check("auto_include_asm", "Include assemblies (parts only by default)", 24)
    check("auto_regen_changed", "Only regenerate when the part's geometry has changed", 24)
    check("auto_keep_step_history", "Keep the previous STEP in the history when it is replaced", 24)
    hint("SolidCraft and FreeCAD files are converted automatically, in the background. PhysCAD can't be driven from "
         "outside: export a STEP with the same name into your working folder before checking in and it is saved with "
         "the part. If a conversion fails the check-in still succeeds and you get a warning.")
    row = ttk.Frame(body, style="Dialog.TFrame")
    row.pack(anchor="w", pady=(0, S(2)))

    def gen_missing():
        if not ex:
            return
        E.INDEX.refresh()
        names = ex.missing_parts()
        if not names:
            _info(app, "Every part that can be converted already has a STEP file.", dlg)
            return
        if messagebox.askyesno("Generate STEP files", f"{len(names)} part(s) have no STEP file. Create them now in the "
                               "background? You can keep working.", parent=dlg):
            C.run_bg(ex.regenerate_job, names, True, False, name="STEP generation")
            _say(app, f"Creating STEP files for {len(names)} part(s) in the background…")
    ttk.Button(row, text="Generate missing STEP files now…", command=gen_missing).pack(side="left")

    # ---- project versions
    head("PROJECT VERSIONS - a history for a whole project folder")
    check("proj_enabled", "Enable project versions")
    check("proj_manual", "People can create versions by hand", 24)
    auto_row = ttk.Frame(body, style="Dialog.TFrame")
    auto_row.pack(anchor="w", padx=(S(24), 0))
    v = tk.BooleanVar(value=C.flag("proj_auto"))
    cb = ttk.Checkbutton(auto_row, text="Create a version automatically after check-ins, at most once every",
                         variable=v, style="Dialog.TCheckbutton")
    cb.pack(side="left")
    V["proj_auto"], W["proj_auto"] = v, cb
    mins = tk.StringVar(value=str(C.number("proj_auto_minutes", 60, 5, 1440)))
    me = ttk.Entry(auto_row, textvariable=mins, width=5)
    me.pack(side="left", padx=(S(6), S(4)))
    W["proj_auto_minutes"] = me
    ttk.Label(auto_row, text="minutes", style="CardMuted.TLabel").pack(side="left")
    ttk.Label(body, text="A version includes:", style="CardMuted.TLabel").pack(anchor="w", padx=(S(24), 0),
                                                                              pady=(S(4), 0))
    ttk.Label(body, text="Part and assembly files are always included.", style="CardMuted.TLabel").pack(
        anchor="w", padx=(S(48), 0))
    check("proj_drawings", "Drawings", 48)
    check("proj_imports", "Imported and other files (STEP, STL, PDF, documents)", 48)
    check("proj_manufacturing", "Manufacturing files (generated STEP / STL / PDF, NC programs, CAM setups)", 48)
    check("proj_restore", "Administrators may restore an earlier version", 24)
    check("proj_branches", "Allow branches - alternative lines of development (experimental)", 24)
    hint("Part and drawing revisions always stay independent of project versions: making a version doesn't change "
         "any part revision, and you can revise a part without making a version.", 24)

    # ---- shared libraries
    head("SHARED COMPONENT LIBRARIES - bearings, fasteners, motors...")
    check("lib_share", "Enable shared libraries (publish a library, or install one from another vault)")
    grid = ttk.Frame(body, style="Dialog.TFrame")
    grid.pack(fill="x", padx=(S(24), 0), pady=(S(2), 0))
    ttk.Label(grid, text="Publisher name (shown to people who install your libraries)", style="CardMuted.TLabel").pack(
        anchor="w")
    pub = tk.StringVar(value=C.get("lib_publisher"))
    pe = ttk.Entry(grid, textvariable=pub)
    pe.pack(fill="x", pady=(S(2), S(6)), ipady=S(2))
    ttk.Label(grid, text="Exchange folder - a shared folder (OneDrive, network share...) where libraries are published "
                         "and found", style="CardMuted.TLabel", wraplength=S(620), justify="left").pack(anchor="w")
    erow = ttk.Frame(grid, style="Dialog.TFrame")
    erow.pack(fill="x", pady=(S(2), 0))
    exch = tk.StringVar(value=C.get("lib_exchange"))
    ee = ttk.Entry(erow, textvariable=exch)
    ee.pack(side="left", fill="x", expand=True, ipady=S(2))
    def browse():
        picked = filedialog.askdirectory(parent=dlg, title="Exchange folder")
        if picked:
            exch.set(os.path.normpath(picked))
    eb = ttk.Button(erow, text="Browse…", command=browse)
    eb.pack(side="left", padx=(S(6), 0))
    W["lib_publisher"], W["lib_exchange"], W["lib_browse"] = pe, ee, eb
    err = ttk.Label(body, text="", style="CardDanger.TLabel", wraplength=S(620), justify="left")
    err.pack(anchor="w", pady=(S(8), 0))

    def enable(keys, on):
        for k in keys:
            w = W.get(k)
            if w is not None:
                w.state(["!disabled"] if on else ["disabled"])

    def sync(*_):
        enable(("auto_include_asm", "auto_regen_changed", "auto_keep_step_history"), V["auto_step"].get())
        proj = V["proj_enabled"].get()
        enable(("proj_manual", "proj_auto", "proj_drawings", "proj_imports", "proj_manufacturing", "proj_restore",
                "proj_branches"), proj)
        enable(("proj_auto_minutes",), proj and V["proj_auto"].get())
        enable(("lib_publisher", "lib_exchange", "lib_browse"), V["lib_share"].get())
    for k in ("auto_step", "proj_enabled", "proj_auto", "lib_share"):
        V[k].trace_add("write", sync)
    sync()

    def save():
        try:
            m = int(float(mins.get()))
        except ValueError:
            err.configure(text="Enter the number of minutes as a whole number, e.g. 60.")
            return E.INVALID
        if not 5 <= m <= 1440:
            err.configure(text="Automatic versions can be made at most every 5 to 1440 minutes.")
            return E.INVALID
        folder = exch.get().strip()
        if V["lib_share"].get() and folder and not os.path.isdir(folder):
            err.configure(text="The exchange folder can't be found. Check the path, or leave it empty.")
            return E.INVALID
        guard = E._admin_guard()
        if guard:
            err.configure(text=guard[1])
            return E.INVALID
        values = {k: v.get() for k, v in V.items()}
        values.update(proj_auto_minutes=m, lib_publisher=pub.get().strip(), lib_exchange=folder)
        changed = C.set_many(values, who=getattr(E, "USER_NAME", ""))
        return changed or True
    dlg.validate = save
    dlg.add_buttons("Save", "Accent.TButton")
    if dlg.show() is not None:
        apply_settings(app)
        _say(app, "Automation & projects settings saved.", "ok")


def apply_settings(app):
    """Makes saved settings take effect in the running window."""
    ex = sys.modules.get("atelier_exports")
    try:
        if ex:
            ex.sync_derived_exts()
    except Exception:                                           # noqa: BLE001
        C.log_error("apply settings")
    core = sys.modules.get("atelier_v210")
    try:
        if core:
            core.sync_toolbar(app)
        app.update_identity()
    except Exception:                                           # noqa: BLE001
        C.log_error("apply settings (menus)")


# =============================================================================
# Project versions
# =============================================================================
def projects_dialog(app, project=None):
    import tkinter as tk
    from tkinter import ttk, messagebox
    ex, pj, lb = _mods()
    if pj is None:
        return
    if not pj.enabled():
        _info(app, "Project versions are switched off. An administrator can turn them on in the account menu › "
                   "Automation & projects….")
        return
    projects = E.list_projects()
    if not projects:
        _info(app, "There are no projects yet. Create one with New Project, then come back.")
        return
    S = app.S
    keys = {os.path.basename(p["folder"]): pj.norm_project(p["folder"]) for p in projects}
    labels = list(keys)
    start = None
    if project:
        start = os.path.basename(project.replace("\\", "/"))
    else:
        cur = pj.project_of_folder(getattr(app, "current_folder", "") or "")
        start = os.path.basename(cur) if cur else None
    start = start if start in keys else labels[0]
    dlg = E.ThemedDialog(app, "Project versions", "Project versions",
                         "A snapshot of a whole project folder: which files, their contents and part revisions. "
                         "Part and drawing revisions are not changed by making or restoring versions.",
                         width=940, resizable=True)
    top = ttk.Frame(dlg.body, style="Dialog.TFrame")
    top.pack(fill="x")
    ttk.Label(top, text="Project", style="CardMuted.TLabel").pack(side="left")
    pvar = tk.StringVar(value=start)
    pcb = ttk.Combobox(top, textvariable=pvar, values=labels, state="readonly", width=34)
    pcb.pack(side="left", padx=(S(8), S(16)))
    branch_lbl = ttk.Label(top, text="", style="CardAccent.TLabel")
    branch_lbl.pack(side="left")
    store_lbl = ttk.Label(top, text="", style="CardMuted.TLabel")
    store_lbl.pack(side="right")

    wrap = ttk.Frame(dlg.body, style="Dialog.TFrame")
    wrap.pack(fill="both", expand=True, pady=(S(10), 0))
    cols = (("ver", "Version", 90), ("when", "Created", 140), ("by", "By", 90), ("kind", "Type", 90),
            ("files", "Files", 55), ("note", "Note", 400))
    tv = ttk.Treeview(wrap, columns=[c[0] for c in cols], show="headings", height=9, selectmode="browse")
    for k, label, w in cols:
        tv.heading(k, text=label, anchor="w")
        tv.column(k, width=S(w), anchor="w", stretch=k == "note")
    sb = ttk.Scrollbar(wrap, orient="vertical", command=tv.yview)
    tv.configure(yscrollcommand=sb.set)
    sb.pack(side="right", fill="y")
    tv.pack(side="left", fill="both", expand=True)
    t = app.t
    detail = tk.Text(dlg.body, height=9, wrap="word", relief="flat", bd=0, bg=t["entry_bg"], fg=t["fg"],
                     insertbackground=t["fg"], highlightthickness=1, highlightbackground=t["border"],
                     font=("Segoe UI", 9), padx=S(8), pady=S(6))
    detail.pack(fill="x", pady=(S(8), 0))
    detail.configure(state="disabled")
    status = ttk.Label(dlg.body, text="", style="CardAccent.TLabel", wraplength=S(880), justify="left")
    status.pack(anchor="w", pady=(S(6), 0))
    kinds = {"manual": "Manual", "auto": "Automatic", "safety": "Safety", "restore": "Restore", "branch": "Branch"}
    state = {"rows": {}}

    def project_key():
        return keys[pvar.get()]

    def say(msg, level="info"):
        status.configure(text=msg)
        _say(app, msg, level)

    def selected():
        s = tv.selection()
        return state["rows"].get(s[0]) if s else None

    def reload(select=None):
        key = project_key()
        tv.delete(*tv.get_children())
        state["rows"] = {}
        branches_on = C.flag("proj_branches")
        cur = pj.current_branch(key)
        branch_lbl.configure(text=f"Branch: {cur}" if branches_on else "")
        for v in pj.list_versions(key):
            if not branches_on and v["branch"] != "Main":
                continue
            iid = str(v["id"])
            state["rows"][iid] = v
            tv.insert("", "end", iid=iid, values=(pj.display(v), v["created"][:16], v["created_by"],
                                                  kinds.get(v["kind"], v["kind"]), v["file_count"], v["note"]))
        store_lbl.configure(text=f"Stored copies: {pj.storage_bytes() / 1048576:,.1f} MB")
        kids = tv.get_children()
        if select and tv.exists(str(select)):
            tv.selection_set(str(select))
        elif kids:
            tv.selection_set(kids[0])
        show_detail()
        buttons()

    def show_detail(_e=None):
        v = selected()
        detail.configure(state="normal")
        detail.delete("1.0", "end")
        if not v:
            detail.insert("end", "No versions yet. Click “Create version…” to save the project as it is now.")
        else:
            full = pj.get_version(v["id"])
            prev = pj.get_version(full["parent_id"]) if full and full["parent_id"] else None
            mb = (v["total_bytes"] or 0) / 1048576
            lines = [f"Version {pj.display(v)}  ·  {v['created']}  ·  {v['created_by']}  ·  {kinds.get(v['kind'], v['kind'])}",
                     v["note"] or "(no note)", f"{v['file_count']} file(s), {mb:,.1f} MB", ""]
            if full:
                a, r, c = pj.diff(prev["manifest"] if prev else None, full["manifest"])
                lines.append(f"Compared with {pj.display(prev)}:" if prev else "First version - everything is new.")
                if prev:
                    lines.append(f"  {len(a)} added · {len(r)} removed · {len(c)} changed")
                    for label, items in (("added", a), ("removed", r), ("changed", c)):
                        for p in items[:6]:
                            lines.append(f"    {label}: {p}")
                        if len(items) > 6:
                            lines.append(f"    … and {len(items) - 6} more {label}")
                frozen = [f["name"] for f in full["manifest"]["files"] if f.get("state") in ("Released", "Obsolete")]
                if frozen:
                    lines.append(f"\nIncludes {len(frozen)} Released / Obsolete part(s).")
            detail.insert("end", "\n".join(lines))
        detail.configure(state="disabled")

    btn = {}

    def buttons():
        v = selected()
        have = v is not None
        manual = C.flag("proj_manual")
        btn["create"].state(["!disabled"] if manual else ["disabled"])
        btn["open"].state(["!disabled"] if have else ["disabled"])
        btn["restore"].state(["!disabled"] if have and C.flag("proj_restore") else ["disabled"])
        btn["branch"].state(["!disabled"] if C.flag("proj_branches") else ["disabled"])

    # ---- actions
    def after_job(res):
        rep = res if isinstance(res, dict) else None
        text = rep["message"] if rep else (res[1] if res else "")
        level = ("ok" if rep["ok"] else "error") if rep else (res[0] if res else "info")
        say(text, level)
        if rep and (rep.get("skipped") or rep.get("missing_objects")):
            lines = [f"• {n}: {why}" for n, why in rep.get("skipped", [])[:15]]
            if len(rep.get("skipped", [])) > 15:
                lines.append(f"… and {len(rep['skipped']) - 15} more")
            if lines:
                messagebox.showinfo("Some files weren't changed", "These files were skipped:\n\n" + "\n".join(lines),
                                    parent=dlg)
        try:
            app.refresh_all()
        except Exception:                                       # noqa: BLE001
            pass
        reload(rep.get("new_version_id") if rep else None)

    def do_create():
        def submit(vals):
            return vals["note"].strip()
        note = E.run_form(app, "Create project version", f"New version of {pvar.get()}",
                          "Saves the project as it is checked in right now. Unsaved work in anyone's working folder "
                          "isn't included.", [("note", "What's in this version? (optional)", False, "")], submit,
                          "Create version", width=480, parent=dlg)
        if note is None:
            return
        say("Creating the version…")

        def done(res):
            after_job((res[0], res[1]))
        C.run_bg(pj.create_version, project_key(), note, "manual", False, getattr(E, "USER_NAME", ""),
                 name="project version", done=done)

    def do_open():
        v = selected()
        if not v:
            return
        say("Unpacking a read-only copy…")

        def done(res):
            lvl, msg, path = res if (res and len(res) == 3) else ("error", str(res), None)
            say(msg, lvl)
            if path:
                E.open_path(path)
        C.run_bg(pj.export_version, v["id"], name="open version", done=done)

    def ask_restore(v, title, heading, sub, ok_text):
        if not C.flag("proj_restore"):
            _info(app, "Restoring earlier versions is switched off in Automation & projects.", dlg)
            return None
        if not app.ensure_admin(parent=dlg):
            return None
        return E.run_form(app, title, heading, sub, [], lambda vals: dict(vals), ok_text,
                          checks=[("extra", "Move files that weren't in that version to _History\\_Deleted"),
                                  ("frozen", "Also change Released and other frozen files")],
                          ok_style="Danger.TButton", width=560, parent=dlg)

    def do_restore():
        v = selected()
        if not v:
            return
        opts = ask_restore(v, "Restore project version", f"Restore {pvar.get()} to version {pj.display(v)}?",
                           "This makes version " + pj.display(v) + " the latest state of the project. Nothing is "
                           "thrown away: a safety version of today's state is saved first, every file it replaces is "
                           "archived in _History, files checked out by someone are skipped, and the result becomes a "
                           "new version.", "Restore")
        if opts is None:
            return
        say("Restoring… this can take a while for a big project.")
        C.run_bg(pj.restore_version, v["id"], bool(opts.get("extra")), bool(opts.get("frozen")),
                 name="restore project version", done=after_job)

    def do_branch_menu():
        m = tk.Menu(dlg, tearoff=0, **app.menu_colors())
        key = project_key()
        v = selected()
        m.add_command(label="Start a new branch from the selected version…", command=do_start_branch,
                      state="normal" if v else "disabled")
        m.add_separator()
        cur = pj.current_branch(key)
        for name in pj.branches(key):
            m.add_command(label=("✓  " if name == cur else "    ") + f"Switch to {name}",
                          command=lambda n=name: do_switch(n), state="disabled" if name == cur else "normal")
        b = btn["branch"]
        m.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())

    def do_start_branch():
        v = selected()
        if not v:
            return
        key = project_key()

        def submit(vals):
            problem = pj.check_branch_name(key, vals["name"])
            return ("error", problem) if problem else vals["name"].strip()
        name = E.run_form(app, "Start a branch", f"New branch from version {pj.display(v)}",
                          "The project is restored to that version and new versions are recorded on the branch. "
                          "There is no merging back.", [("name", "Branch name", False, "")], submit, "Start branch",
                          width=480, parent=dlg)
        if not name or not app.ensure_admin(parent=dlg):
            return
        say("Starting the branch…")
        C.run_bg(pj.start_branch, v["id"], name, name="start branch", done=after_job)

    def do_switch(name):
        if not app.ensure_admin(parent=dlg):
            return
        if not messagebox.askyesno("Switch branch", f"Switch the project to '{name}'?\n\nA safety version of the "
                                   "current state is saved first.", parent=dlg):
            return
        say(f"Switching to {name}…")
        C.run_bg(pj.switch_branch, project_key(), name, name="switch branch", done=after_job)

    btn["create"] = ttk.Button(dlg.buttons, text="＋  Create version…", style="Accent.TButton", command=do_create)
    btn["open"] = ttk.Button(dlg.buttons, text="Open read-only copy", command=do_open)
    btn["restore"] = ttk.Button(dlg.buttons, text="⟲  Restore this version…", command=do_restore)
    btn["branch"] = ttk.Button(dlg.buttons, text="Branch  ▾", command=do_branch_menu)
    for k in ("create", "open", "restore"):
        btn[k].pack(side="left", padx=(0, S(6)))
    if C.flag("proj_branches"):
        btn["branch"].pack(side="left")
    ttk.Button(dlg.buttons, text="Close", command=dlg.cancel).pack(side="right")
    tv.bind("<<TreeviewSelect>>", lambda e: (show_detail(), buttons()))
    tv.bind("<Double-1>", lambda e: do_open() if selected() else None)
    pcb.bind("<<ComboboxSelected>>", lambda e: reload())
    reload()
    dlg.geometry(f"{S(980)}x{min(S(720), app.root.winfo_screenheight() - 90)}")
    dlg.show()


# =============================================================================
# Shared libraries
# =============================================================================
def libraries_dialog(app):
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
    ex, pj, lb = _mods()
    if lb is None:
        return
    if not lb.enabled():
        _info(app, "Shared libraries are switched off. An administrator can turn them on in the account menu › "
                   "Automation & projects….")
        return
    S = app.S
    dlg = E.ThemedDialog(app, "Shared libraries", "Shared component libraries",
                         "Publish a folder of standard parts as a package other vaults can install, or install "
                         "someone else's. Installed libraries are read-only in the Standard Parts Library.",
                         width=900, resizable=True)

    def table(title, cols, height=6):
        ttk.Label(dlg.body, text=title, style="CardSection.TLabel").pack(anchor="w", pady=(S(10), S(3)))
        wrap = ttk.Frame(dlg.body, style="Dialog.TFrame")
        wrap.pack(fill="both", expand=True)
        tv = ttk.Treeview(wrap, columns=[c[0] for c in cols], show="headings", height=height, selectmode="browse")
        for k, label, w in cols:
            tv.heading(k, text=label, anchor="w")
            tv.column(k, width=S(w), anchor="w", stretch=k == cols[0][0])
        sb = ttk.Scrollbar(wrap, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        tv.pack(side="left", fill="both", expand=True)
        return tv
    t_have = table("INSTALLED IN THIS VAULT", (("name", "Library", 240), ("pub", "Publisher", 200), ("rev", "Revision", 80),
                                               ("when", "Installed", 150), ("n", "Files", 60)))
    t_ex = table("AVAILABLE IN THE EXCHANGE FOLDER", (("name", "Library", 240), ("pub", "Publisher", 200),
                                                     ("rev", "Revision", 80), ("when", "Published", 150),
                                                     ("n", "Files", 60), ("st", "Status", 130)))
    status = ttk.Label(dlg.body, text="", style="CardAccent.TLabel", wraplength=S(840), justify="left")
    status.pack(anchor="w", pady=(S(8), 0))
    rows = {}

    def say(msg, level="info"):
        status.configure(text=msg)
        _say(app, msg, level)

    def reload():
        t_have.delete(*t_have.get_children())
        t_ex.delete(*t_ex.get_children())
        rows.clear()
        have = lb.installed()
        for n, m in have.items():
            t_have.insert("", "end", iid="h:" + n, values=(n, m.get("publisher", ""), m.get("revision", ""),
                                                           m.get("installed", "")[:16], len(m.get("files", []))))
        for i, p in enumerate(lb.list_exchange()):
            iid = f"e:{i}"
            rows[iid] = p
            st = p["error"] and "unreadable" or lb.update_status(p, have)
            t_ex.insert("", "end", iid=iid, values=(p["name"], p["publisher"], p["revision"] or "",
                                                    p["published"][:16], p["files"] or "", st))
        if not lb.exchange_dir():
            say("No exchange folder is set (Automation & projects). You can still publish into any folder and install "
                "from any package file.")

    def finish(res):
        say(res[1], res[0])
        try:
            app.refresh_all()
        except Exception:                                       # noqa: BLE001
            pass
        reload()

    def do_publish():
        if not app.ensure_admin(parent=dlg):
            return
        cur = getattr(app, "current_folder", "") or ""
        init = cur if cur not in ("*", getattr(E, "VAULT_ROOT_LABEL", "")) else ""

        def submit(v):
            f = v["folder"].strip().strip("\\/")
            if not f or not os.path.isdir(E.folder_abs(f)):
                return "error", "That vault folder can't be found. Use a path like Standard Parts Library\\Bearings."
            return {"folder": f, "name": v["name"].strip()}
        r = E.run_form(app, "Publish a library", "Publish a library",
                       "Packs the CAD, mesh and document files in a vault folder (and its sub-folders) into one "
                       "package file.", [("folder", "Vault folder", False, init),
                                          ("name", "Library name (leave blank to use the folder's name)", False, "")],
                       submit, "Publish", width=560, parent=dlg)
        if not r:
            return
        dest = lb.exchange_dir() or filedialog.askdirectory(parent=dlg, title="Publish into which folder?")
        if not dest:
            return
        say("Publishing…")
        C.run_bg(lambda: lb.publish(r["folder"], r["name"] or None, dest)[:2], name="publish library", done=finish)

    def do_install_file():
        if not app.ensure_admin(parent=dlg):
            return
        p = filedialog.askopenfilename(parent=dlg, title="Library package", filetypes=[
            ("Atelier library", "*" + lb.PKG_EXT), ("All files", "*.*")])
        if p:
            say("Installing…")
            C.run_bg(lb.install_package, p, name="install library", done=finish)

    def do_install_sel():
        s = t_ex.selection()
        p = rows.get(s[0]) if s else None
        if not p:
            say("Select a library in the exchange folder first.", "warn")
            return
        if p["error"]:
            say(p["error"], "error")
            return
        if not app.ensure_admin(parent=dlg):
            return
        say("Installing…")
        C.run_bg(lb.install_package, p["path"], name="install library", done=finish)

    for text, cmd, style in (("Publish a folder…", do_publish, "Accent.TButton"),
                             ("Install selected / update", do_install_sel, "TButton"),
                             ("Install from a file…", do_install_file, "TButton"),
                             ("Refresh", reload, "TButton")):
        ttk.Button(dlg.buttons, text=text, style=style, command=cmd).pack(side="left", padx=(0, S(6)))
    ttk.Button(dlg.buttons, text="Close", command=dlg.cancel).pack(side="right")
    reload()
    dlg.geometry(f"{S(940)}x{min(S(640), app.root.winfo_screenheight() - 90)}")
    dlg.show()


def install(module):
    global E
    E = module
    attach(module)
