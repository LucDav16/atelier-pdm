"""Theme candidate preview - rounded, mock-up cards for each proposed palette.

Run: python _theme_preview.py   (closes with Esc or window close)
"""
import tkinter as tk

import atelier_themes as T

CANDIDATES = {
    # 1 warm near-black + brass accent (precision-instrument feel)
    "A · Onyx": T.derive("#131316", "#1b1b1f", "#e9e7e2", "#d9a441", "#0d0d0f"),
    # 2 navy engineering-drawing feel + steel-blue accent
    "B · Deep Blueprint": T.derive("#0f1a2a", "#152238", "#dce4ee", "#6d9cc9", "#0a1420"),
    # 3 light neutral + restrained industrial blue (dimmed surfaces, soft borders)
    "C · Titanium Light": T.derive("#d7dade", "#e3e5e9", "#24272c", "#2f6398", "#2b2f36",
                                   entry_bg="#dadde1", row_alt="#dcdfe3", btn_bg="#d5d8dc",
                                   sel_bg="#c5d3e6", toolbar_bg="#dcdfe3", border="#c2c6cc"),
    # 4 dark charcoal-green + sage accent
    "D · Verdigris": T.derive("#14171a", "#1c2124", "#dfe5e0", "#63b995", "#101312"),
    # 5 Graphite's family, calmer accent
    "E · Steel": T.derive("#1a1d21", "#232830", "#e0e4ea", "#93a9c4", "#14171b"),
    # 6 clean warm light + bronze accent (dimmed, greyer)
    "F · Espresso Light": T.derive("#dcd7cf", "#e7e2da", "#2a2724", "#8a6234", "#33302b",
                                   entry_bg="#e0dbd2", row_alt="#e0dbd2", btn_bg="#d8d3ca",
                                   sel_bg="#d4cab8", toolbar_bg="#e0dbd2", border="#c6c0b6"),
    # reference: the one you like
    "REF · Graphite (current)": T.BUILT_IN["Graphite"],
}

CW, CH = 600, 300          # card size
PAD = 14
COLS = 2
R_BIG, R_MID, R_SMALL = 14, 8, 6


def rrect(cv, x1, y1, x2, y2, r=R_MID, fill=None, outline=None, width=1):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
           x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1, x1 + r, y1]
    return cv.create_polygon(pts, smooth=True, fill=fill or "", outline=outline or "",
                             width=width)


def top_rrect(cv, x1, y1, x2, y2, r=R_MID, fill=None, outline=None, width=1):
    """Rounded top corners, square bottom corners."""
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y2, x1, y2, x1, y1 + r, x1, y1, x1 + r, y1]
    return cv.create_polygon(pts, smooth=True, fill=fill or "", outline=outline or "",
                             width=width)


def card(cv, x, y, name, p):
    fg, muted, border, panel = p["fg"], p["muted_fg"], p["border"], p["panel_bg"]
    cv.create_text(x + 4, y - 9, text=name, anchor="w",
                   font=("Segoe UI Semibold", 11), fill="#e8e8e8" if T.is_dark(p["bg"]) else "#222")
    # card body
    cv.create_rectangle(x, y, x + CW, y + CH, fill=p["bg"], outline=border, width=1)
    yy = y + 4
    # header band (rounded on top)
    cv.create_rectangle(x + 4, yy, x + CW - 4, yy + 30, fill=p["header_bg"], outline="")
    cv.create_text(x + 16, yy + 15, text="ATELIER PDM", anchor="w",
                   font=("Segoe UI Semibold", 10), fill=p["header_fg"])
    cv.create_text(x + 140, yy + 15, text="Projects  ▸  01_Parts", anchor="w",
                   font=("Segoe UI", 9), fill=p["header_muted"])
    cv.create_text(x + CW - 76, yy + 15, text="admin ▾", anchor="e",
                   font=("Segoe UI", 9), fill=p["header_accent"])
    cv.create_text(x + CW - 18, yy + 15, text="Theme ▾", anchor="e",
                   font=("Segoe UI", 9), fill=p["header_muted"])
    yy += 30
    # toolbar
    cv.create_rectangle(x + 4, yy, x + CW - 4, yy + 32, fill=p["toolbar_bg"], outline="")
    bx = x + 14
    for w_, label, style in ((64, "＋ New", "btn"), (78, "↓ Check Out", "btn"),
                             (96, "↑ Save & Check In", "accent"), (60, "↩ Undo", "btn"),
                             (58, "⤴ Rev", "btn")):
        fill = p["accent"] if style == "accent" else p["btn_bg"]
        rrect(cv, bx, yy + 5, bx + w_, yy + 27, R_SMALL, fill=fill)
        cv.create_text(bx + w_ / 2, yy + 16, text=label, font=("Segoe UI", 8),
                       fill=p["sel_fg"] if style == "accent" else p["btn_fg"])
        bx += w_ + 6
    yy += 32
    body_y = yy
    # left: folder tree (no hard outline - just the fill)
    tw = 170
    cv.create_rectangle(x + 6, yy + 4, x + tw - 2, y + CH - 38, fill=p["bg"], outline="")
    cv.create_text(x + 16, yy + 16, text="FOLDERS", anchor="w", font=("Segoe UI Semibold", 7), fill=muted)
    rows = [("▾  Vault", True), ("   ▾  Projects", False), ("      ▸  01_Parts", True),
            ("      ▸  02_Jigs", False), ("▸  Standard Library", False)]
    ry = yy + 30
    for txt, sel in rows:
        if sel:
            cv.create_rectangle(x + 10, ry - 1, x + tw - 6, ry + 14, fill=p["sel_bg"], outline="")
        cv.create_text(x + 16, ry + 6, text=txt, anchor="w", font=("Segoe UI", 8),
                       fill=p["sel_fg"] if sel else fg)
        ry += 15
    # right: grid
    gx = x + tw + 3
    gw = CW - tw - 9
    cv.create_rectangle(gx, yy + 4, gx + gw, y + CH - 38, fill=panel, outline="")
    cols = (("Part Number", 90), ("Part Name", 100), ("Drawing", 56), ("State", 60))
    soft = T.mix(border, panel, 0.55)          # faded separators instead of hard lines
    cx = gx + 8
    for cname, cwd in cols:
        cv.create_text(cx + 4, yy + 14, text=cname, anchor="w", font=("Segoe UI Semibold", 7),
                       fill=p["heading_fg"])
        cv.create_line(cx, yy + 24, cx + cwd, yy + 24, fill=soft)
        cx += cwd
    data = [("01_0004", "bracket", "Yes", "Released", "ok"),
            ("01_0005", "spacer", "No", "In work", "warn"),
            ("01_0006", "cover plate", "Yes", "Obsolete", "danger")]
    ry = yy + 30
    for i, (pn, nm, dr, st, kind) in enumerate(data):
        if i == 1:
            cv.create_rectangle(gx + 3, ry - 2, gx + gw - 3, ry + 14, fill=p["sel_bg"], outline="")
        elif i % 2 == 0:
            cv.create_rectangle(gx + 3, ry - 2, gx + gw - 3, ry + 14, fill=p["row_alt"], outline="")
        vals = (pn, nm, dr, st)
        cx = gx + 8
        for (cname, cwd), v in zip(cols, vals):
            fill = p["sel_fg"] if i == 1 else p["grid_fg"]
            if cname == "State":
                pill = {"ok": "success", "warn": "warning", "danger": "danger"}[kind]
                rrect(cv, cx + 2, ry + 2, cx + cwd - 8, ry + 12, 4, fill=p[pill])
                cv.create_text(cx + 2 + (cwd - 10) / 2, ry + 7, text=v, font=("Segoe UI", 6),
                               fill=T.text_on(p[pill]))
            else:
                cv.create_text(cx + 4, ry + 7, text=v, anchor="w", font=("Segoe UI", 8), fill=fill)
            cx += cwd
        ry += 16
    # bottom strip: entry + log
    by = y + CH - 34
    rrect(cv, x + 12, by + 6, x + 184, by + 26, R_SMALL, fill=p["entry_bg"], outline=border)
    cv.create_text(x + 18, by + 16, text="part name…", anchor="w", font=("Segoe UI", 8), fill=muted)
    cv.create_text(x + 196, by + 16, text="✓ Checked out '01_0004' (Rev A-01).", anchor="w",
                   font=("Segoe UI", 8), fill=p["success"])
    return


root = tk.Tk()
root.title("v6 - black default outlines gone (newest window)")
root.geometry("1300x1460")
root.configure(bg="#2a2a2e")

bar = tk.Frame(root, bg="#2a2a2e")
bar.pack(fill="x")
tk.Label(bar, text="v6 - the hard lines were Tk's default black outline on every filled rectangle; removed.",
         bg="#2a2a2e", fg="#dddddd", font=("Segoe UI", 10), anchor="w").pack(fill="x", padx=PAD, pady=6)

cv = tk.Canvas(root, bg="#2a2a2e", highlightthickness=0)
cv.pack(side="left", fill="both", expand=True)
sb = tk.Scrollbar(root, orient="vertical", command=cv.yview)
sb.pack(side="right", fill="y")
cv.configure(yscrollcommand=sb.set)

inner = tk.Frame(cv, bg="#2a2a2e")
cv.create_window((0, 0), window=inner, anchor="nw")

names = list(CANDIDATES)
for i, name in enumerate(names):
    r, c = divmod(i, COLS)
    card(cv, PAD + c * (CW + PAD), 10 + r * (CH + 26), name, CANDIDATES[name])

cv.configure(scrollregion=cv.bbox("all"))
inner.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
root.bind("<Escape>", lambda e: root.destroy())
root.bind("<MouseWheel>", lambda e: cv.yview_scroll(-e.delta // 120, "units"))
root.mainloop()
