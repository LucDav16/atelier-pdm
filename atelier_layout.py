"""
Atelier PDM - main-window layout (atelier_layout.py)
====================================================

* Main window: the Folders and Files panes can no longer be squeezed to nothing (the window opened showing only
  Preview and Properties). Pane widths are checked when the window opens and whenever it's resized, and put back
  to sensible sizes if a pane has collapsed. Account menu › Reset window layout does it on demand.
* Preview placeholder: logo, name and text are spaced from the real font sizes, so the lines no longer overlap
  (main window and panels).
* Change state ▾ button drawn in the theme's colours.
"""
import os
import time
import traceback

from atelier_version import VERSION
E = None
ORIG = {}
RESIZE_CURSORS = {"sb_h_double_arrow", "sb_v_double_arrow", "size_we", "size_ns", "size_nw_se", "size_ne_sw",
                  "sizing", "bottom_side", "top_side", "left_side", "right_side", "bottom_left_corner",
                  "bottom_right_corner", "top_left_corner", "top_right_corner", "double_arrow"}


def log_error(where):
    try:
        base = __import__("atelier_platform").config_dir()
        os.makedirs(base, exist_ok=True)
        with open(os.path.join(base, "atelier_error.log"), "a", encoding="utf-8") as f:
            f.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} · {where} ({VERSION}) =====\n"
                    f"{traceback.format_exc()}\n")
    except Exception:                                           # noqa: BLE001
        pass


# =============================================================================
# 1. Main window panes
# =============================================================================
def pane_targets(total, s0, s1, scale=1.0, force=False):
    """New (sash0, sash1) if a pane is too narrow (or force), else None.
    Panes: Folders [0, s0], Files [s0, s1], Preview/Properties [s1, total]."""
    S = lambda n: int(round(n * scale))
    min_l, min_m, min_r = S(170), S(340), S(300)
    if total < min_l + min_m + min_r:
        return None
    if not force and s0 >= min_l and s1 - s0 >= min_m and total - s1 >= min_r:
        return None
    left = max(min_l, min(S(300), int(total * 0.17)))
    right = max(min_r, min(S(480), int(total * 0.28)))
    if total - left - right < min_m:
        right = max(min_r, total - left - min_m)
    return left, total - right


def guard_panes(app, force=False):
    b = getattr(app, "body", None)
    if b is None:
        return False
    try:
        if not b.winfo_ismapped():
            return False
        total = b.winfo_width()
        s0, s1 = b.sashpos(0), b.sashpos(1)
        scale = getattr(app, "scale", 1.0) or 1.0
        new = pane_targets(total, s0, s1, scale, force)
        if new is None:
            return False
        b.sashpos(0, new[0])
        b.sashpos(1, new[1])
        return True
    except Exception:                                           # noqa: BLE001
        log_error("pane layout")
        return False


def _watch_panes(app):
    b = getattr(app, "body", None)
    if b is None:
        return
    pending = {"job": None}

    def later(_e=None):
        if pending["job"] is None:
            def run():
                pending["job"] = None
                guard_panes(app)
            pending["job"] = app.root.after(120, run)
    b.bind("<Configure>", later, add="+")
    for ms in (300, 900, 2000, 4000):
        app.root.after(ms, lambda: guard_panes(app))


# =============================================================================
# 2. Preview placeholder
# =============================================================================
def block_layout(w, h, logo_sizes, lines, gap=8):
    """Vertical layout of logo + text lines, centred. lines: [(text, line height)] (empty text skipped).
    Returns (logo size or 0, logo centre y, [(text, centre y)]). Drops the logo / shrinks it to fit."""
    lines = [(t, lh) for t, lh in lines if t]
    text_h = sum(lh for _t, lh in lines) + gap * max(0, len(lines) - 1)
    avail = h - 16
    logo = 0
    for s in sorted(logo_sizes, reverse=True):
        if s <= min(w, h) * 0.42 and s + gap * 2 + text_h <= avail:
            logo = s
            break
    total = (logo + gap * 2 if logo else 0) + text_h
    y = max(8, (h - total) / 2)
    logo_y = y + logo / 2 if logo else 0
    y += (logo + gap * 2) if logo else 0
    out = []
    for i, (t, lh) in enumerate(lines):
        out.append((t, y + lh / 2))
        y += lh + gap
    return logo, logo_y, out


_IMG = {}


def _logo(canvas, size):
    key = (str(canvas), size)
    if key in _IMG:
        return _IMG[key]
    try:
        from _logo_pngs import LOGO_PNG
    except ImportError:
        return None
    best = min(LOGO_PNG, key=lambda s: (abs(s - size), -s))
    import tkinter as tk
    img = tk.PhotoImage(master=canvas, data=LOGO_PNG[best])
    _IMG[key] = img
    return img


def render_placeholder(canvas, w, h, t, cam, title, hint, *a, **k):
    try:
        import tkinter.font as tkfont
        E.draw_backdrop(canvas, w, h, t)
        fonts = [("Segoe UI Semibold", 13), ("Segoe UI Semibold", 10), ("Segoe UI", 9)]
        lh = [tkfont.Font(root=canvas, family=f, size=s).metrics("linespace") for f, s in fonts]
        try:
            from _logo_pngs import LOGO_PNG
            sizes = list(LOGO_PNG)
        except ImportError:
            sizes = []
        logo, ly, rows = block_layout(w, h, sizes, [(getattr(E, "APP_NAME", "Atelier PDM"), lh[0]),
                                                     (title, lh[1]), (hint, lh[2])])
        if logo:
            img = _logo(canvas, logo)
            if img is not None:
                canvas.create_image(w / 2, ly, image=img)
                canvas._atl_logo = img
        colours = [t.get("fg", "#e2e8f0"), t.get("fg", "#e2e8f0"), t.get("muted_fg", "#8a97ad")]
        texts = [x for x in ((getattr(E, "APP_NAME", "Atelier PDM"), 0), (title, 1), (hint, 2)) if x[0]]
        for (text, y), (_t, i) in zip(rows, texts):
            canvas.create_text(w / 2, y, text=text, fill=colours[i], font=fonts[i], width=max(60, w - 24),
                               justify="center")
    except Exception:                                           # noqa: BLE001
        log_error("preview placeholder")
        return ORIG["placeholder"](canvas, w, h, t, cam, title, hint, *a, **k)


# =============================================================================
# 3. Change state button
# =============================================================================
def _mix(a, b, f):
    pa, pb = [int(a.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)], [int(b.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
    return "#%02x%02x%02x" % tuple(int(round(x + (y - x) * f)) for x, y in zip(pa, pb))


def style_state_button(s, t, S):
    bg = t.get("btn_bg") or t.get("panel_bg") or "#1d2840"
    fg = t.get("btn_fg") or t.get("fg") or "#e2e8f0"
    hover = _mix(bg, fg, 0.12)
    s.configure("AtlState.TMenubutton", background=bg, foreground=fg, arrowcolor=t.get("muted_fg", fg),
                borderwidth=0, relief="flat", padding=(S(10), S(4)), font=("Segoe UI", 9))
    s.map("AtlState.TMenubutton", background=[("disabled", t.get("panel_bg", bg)), ("active", hover),
                                              ("pressed", hover)],
          foreground=[("disabled", t.get("muted_fg", fg))])


def _wrap_style():
    fn = getattr(E, "style_ttk", None)
    if fn is None or getattr(fn, "_atl_291", False):
        return

    def style_ttk(root, s, t, S, *a, **k):
        res = fn(root, s, t, S, *a, **k)
        try:
            style_state_button(s, t, S)
        except Exception:                                       # noqa: BLE001
            log_error("state button style")
        return res
    style_ttk._atl_291 = True
    E.style_ttk = style_ttk


# =============================================================================
# 4. Panel: hide the coloured resize edges
# =============================================================================
# =============================================================================
# 5. Toolbar that wraps (no more crushed or truncated buttons)
# =============================================================================
def _visual_order(bar):
    """The toolbar's widgets in left-to-right order: the ones packed left in pack order,
    then the ones packed right in reverse pack order. Returns (left, right) groups so the
    flow layout can keep the right group pinned to the right edge."""
    left, right = [], []
    for w in bar.winfo_children():
        try:
            side = str(w.pack_info().get("side", "left"))
        except Exception:                                       # noqa: BLE001 - already gridded/placed
            continue
        (right if side == "right" else left).append(w)
    return left, right[::-1]


def _flow_layout(bar, groups, padx, pady, gap):
    """Places the toolbar's widgets left to right, wrapping onto a new row when the
    window is too narrow. The right-packed group stays pinned to the right edge of
    its row. Nothing is ever crushed to a sliver or cut off."""
    # Lay out for the width actually visible on screen: a window opened wider than
    # the current monitor (different screen) must wrap as if it were clamped.
    try:
        top = bar.winfo_toplevel()
        sw = top.winfo_screenwidth()
        vis = min(bar.winfo_width(), sw - max(0, top.winfo_x()) - 8)
    except Exception:                                           # noqa: BLE001
        vis = bar.winfo_width()
    W = max(80, vis) - padx * 2
    if W < 80 or not any(groups):
        return False
    left, right = groups
    order = left + right
    try:
        # relayout when the width OR any widget's size changes (button text changes,
        # DPI/screen changes), not just when the width changes
        sig = (W, tuple((w.winfo_reqwidth(), w.winfo_reqheight()) for w in order))
        if getattr(bar, "_flow_sig", None) == sig:
            return True
        bar._flow_sig = sig
        maxh = max(w.winfo_reqheight() for w in order)
        # flow the left group into rows of widgets
        rows = []                                               # [(y, rowh, [widgets], used_width)]
        x = y = 0
        rowh = 0
        cur = []
        for w in left:
            ww, wh = w.winfo_reqwidth(), w.winfo_reqheight()
            if x and x + ww > W:
                rows.append((y, rowh, cur, x))
                x = 0
                y += rowh + gap
                rowh = 0
                cur = []
            cur.append(w)
            x += ww + gap
            rowh = max(rowh, wh)
        if cur or not rows:
            rows.append((y, rowh, cur, x))
        # the right group rides on the first row if it fits, else on the last row
        rw = sum(w.winfo_reqwidth() + gap for w in right)
        right_row = 0
        if right and rows[0][3] + rw > W:
            right_row = len(rows) - 1
        # place: left group row by row; right group right-aligned on its row
        for ri, (ry, rh, widgets, _used) in enumerate(rows):
            x = 0
            for w in widgets:
                ww, wh = w.winfo_reqwidth(), w.winfo_reqheight()
                sep = w.winfo_class() == "TSeparator"
                w.place(in_=bar, x=x + padx, y=ry + pady,
                        height=maxh if sep else wh, anchor="nw")
                x += ww + gap
            if right and ri == right_row:
                rx = W
                for w in right:
                    ww, wh = w.winfo_reqwidth(), w.winfo_reqheight()
                    rx -= ww
                    sep = w.winfo_class() == "TSeparator"
                    w.place(in_=bar, x=rx + padx, y=ry + pady,
                            height=maxh if sep else wh, anchor="nw")
                    rx -= gap
                # grow the row height if the right group is taller
                rows[ri] = (ry, max(rh, maxh), widgets, _used)
        if right and right_row >= len(rows):
            ry = rows[-1][0] + rows[-1][1] + gap
            rx = W
            for w in right:
                ww, wh = w.winfo_reqwidth(), w.winfo_reqheight()
                rx -= ww
                w.place(in_=bar, x=rx + padx, y=ry + pady, height=wh, anchor="nw")
                rx -= gap
            rows.append((ry, maxh, [], W))
        bar.configure(height=rows[-1][0] + rows[-1][1] + pady * 2)
        return True
    except Exception:                                           # noqa: BLE001
        log_error("toolbar flow")
        return False


def flow_toolbar(app):
    """Switches the main toolbar from pack to a wrapping flow layout, live on resize."""
    bar = getattr(app, "toolbar", None)
    if bar is None or getattr(bar, "_atl_flow", False):
        return
    try:
        left, right = _visual_order(bar)
        if len(left) + len(right) < 3:
            return
        bar._atl_flow = (left, right)
        import re as _re
        pad = [int(v) for v in _re.findall(r"-?\d+", str(bar.cget("padding")))] or [0, 0]
        padx = pad[0] if pad else 0
        pady = pad[1] if len(pad) > 1 else (pad[0] if pad else 0)
        gap = max(2, app.S(4))

        def run(_e=None):
            if not bar.winfo_exists():
                return
            job["id"] = None
            # groups are captured once at install, before any place(): after that
            # pack_info() no longer reports the widgets
            _flow_layout(bar, bar._atl_flow, padx, pady, gap)

        job = {"id": None}
        last_screen = {"wh": None}

        def later(_e=None):
            if job["id"] is not None:
                try:
                    bar.after_cancel(job["id"])
                except Exception:                           # noqa: BLE001
                    pass
            # moved to another monitor / screen size changed: clamp the window again
            try:
                top = bar.winfo_toplevel()
                wh = (top.winfo_screenwidth(), top.winfo_screenheight())
                if last_screen["wh"] not in (None, wh):
                    last_screen["wh"] = wh
                    clamp = getattr(app, "_clamp_to_screen", None)
                    if clamp:
                        clamp()
                else:
                    last_screen["wh"] = wh
            except Exception:                               # noqa: BLE001
                pass
            job["id"] = bar.after(60, run)
        bar.bind("<Configure>", later, add="+")
        bar.winfo_toplevel().bind("<Configure>", later, add="+")
        bar.after_idle(run)
        bar.after(300, run)
    except Exception:                                           # noqa: BLE001
        log_error("toolbar flow install")


# =============================================================================
# 6. Rounded corners on the body cards
# =============================================================================
def round_cards(app):
    """Visually rounds the corners of the main window's cards (Folders, Components,
    Preview, Properties): a small canvas in each corner paints the colour behind the
    card over the corner, in the shape of a quarter circle."""
    import tkinter as tk
    frames = getattr(app, "_card_frames", None) or []
    if not frames:
        return
    t = app.t
    behind = t["bg"]
    r = max(6, app.S(12))
    for frame in frames:
        try:
            if not frame.winfo_exists():
                continue
            fill = t["panel_bg"]
            # place() anchors to the frame's content box (inside its padding), so each
            # canvas is shifted by the padding to reach the card's true corner.
            import re as _re
            pd = [int(v) for v in _re.findall(r"-?\d+", str(frame.cget("padding")))] or [0]
            px_ = pd[0] if pd else 0
            py_ = pd[1] if len(pd) > 1 else px_
            # (relx, rely, x-offset, y-offset, arc bbox, arc start): the canvas sits on the
            # card's corner, painted in the colour *behind* the card; the quarter-disc whose
            # centre is the canvas's inner corner is painted in the card colour, so the
            # sliver left over forms the round corner.
            specs = ((0.0, 0.0, -px_, -py_, (0, 0, 2 * r, 2 * r), 90, "nw"),
                     (1.0, 0.0, px_, -py_, (-r, 0, r, 2 * r), 0, "ne"),
                     (0.0, 1.0, -px_, py_, (0, -r, 2 * r, r), 180, "sw"),
                     (1.0, 1.0, px_, py_, (-r, -r, r, r), 270, "se"))
            olds = getattr(frame, "_corner_canvases", [])
            for c in olds:
                try:
                    c.destroy()
                except Exception:                           # noqa: BLE001
                    pass
            made = []
            for relx, rely, ox, oy, box, start, anchor in specs:
                cv = tk.Canvas(frame, width=r, height=r, highlightthickness=0, bd=0,
                               bg=behind, insertwidth=0)
                # the quarter of the disc that lies inside the canvas, in the card colour
                cv.create_arc(box, start=start, extent=90, style="pieslice",
                              fill=fill, outline=fill, width=1)
                cv.place(in_=frame, relx=relx, rely=rely, x=ox, y=oy, anchor=anchor)
                made.append(cv)
            frame._corner_canvases = made
        except Exception:                                       # noqa: BLE001
            log_error("card corners")


# =============================================================================
# Main window hooks
# =============================================================================
def install(module):
    global E
    E = module
    if getattr(module, "_layout_installed", False):
        return
    module._layout_installed = True
    if hasattr(module, "render_placeholder"):
        ORIG["placeholder"] = module.render_placeholder
        module.render_placeholder = render_placeholder
    for fn in (_wrap_style,):
        try:
            fn()
        except Exception:                                       # noqa: BLE001
            log_error("2.9.1 install")


# Main-window pieces (joined to the window in atelier_pdm.py)
def after_build_ui(self):
    try:
        _watch_panes(self)
    except Exception:                                       # noqa: BLE001
        log_error("pane watch")
    try:
        flow_toolbar(self)
    except Exception:                                       # noqa: BLE001
        log_error("toolbar flow")
    try:
        round_cards(self)
    except Exception:                                       # noqa: BLE001
        log_error("card corners")
    try:
        row = getattr(self, "_flow_row", None)
        if row:
            row[1].configure(style="AtlState.TMenubutton")
    except Exception:                                       # noqa: BLE001
        pass


def after_update_identity(self):
    try:
        self.account_menu.add_command(label="⊞  Reset window layout",
                                      command=lambda: guard_panes(self, force=True))
    except Exception:                                   # noqa: BLE001
        pass


def after_apply_theme(self):
    """The card corners are painted in the theme's colours, so they're redrawn on every theme change."""
    try:
        round_cards(self)
    except Exception:                                   # noqa: BLE001
        log_error("card corners")
