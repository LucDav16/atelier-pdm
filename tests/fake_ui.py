"""Functional stand-ins for tkinter widgets, so the 2.10.0 windows can be driven (click a button, set a tick box,
select a row) against the real engine. They check the code paths and wiring - not how it looks."""
import sys, types
class Var:
    def __init__(self, master=None, value=None, **k): self.v = "" if value is None else value; self.tr = []
    def get(self): return self.v
    def set(self, v): self.v = v; [f() for f in list(self.tr)]
    def trace_add(self, mode, fn): self.tr.append(lambda *a: fn())
ALL = []
class W:
    dead = False
    def __init__(self, master=None, **k):
        self.master, self.k, self.binds, self.st, self.kids, self.menu_items = master, dict(k), {}, [], [], []
        self.text = k.get("text"); self.cmd = k.get("command"); ALL.append(self)
        if master is not None and hasattr(master, "kids"): master.kids.append(self)
    def __getattr__(self, n):
        if n.startswith("_"): raise AttributeError(n)
        return lambda *a, **k: None
    def configure(self, **k): self.k.update(k); self.text = self.k.get("text", self.text) if "text" in k else self.text
    config = configure
    def cget(self, o): return self.k.get(o, "")
    def state(self, s=None):
        if s is not None:
            for x in s:
                if x.startswith("!"): self.st = [y for y in self.st if y != x[1:]]
                elif x not in self.st: self.st.append(x)
        return self.st
    def bind(self, ev, fn, add=None): self.binds[ev] = fn
    def invoke(self):
        if "disabled" in self.st: return
        if self.cmd: return self.cmd()
    def winfo_rootx(self): return 100
    def winfo_rooty(self): return 100
    def winfo_height(self): return 20
    def winfo_screenheight(self): return 1080
    def winfo_exists(self): return True
    def destroy(self): self.dead = True
class Tree(W):
    def __init__(self, *a, **k): super().__init__(*a, **k); self.rows, self.order, self.sel = {}, [], ()
    def insert(self, p, i, iid=None, values=(), text="", tags=(), **k): self.rows[iid] = tuple(values); self.order.append(iid); return iid
    def delete(self, *ii):
        for i in ii: self.rows.pop(i, None); self.order.remove(i)
    def get_children(self, p=""): return list(self.order)
    def exists(self, i): return i in self.rows
    def selection(self): return self.sel
    def selection_set(self, i): self.sel = (i,) if isinstance(i, str) else tuple(i); f = self.binds.get("<<TreeviewSelect>>"); f and f(None)
    def item(self, i, opt=None): return self.rows[i]
class Text(W):
    def __init__(self, *a, **k): super().__init__(*a, **k); self.content = ""
    def insert(self, idx, s): self.content += s
    def delete(self, a, b): self.content = ""
class Menu(W):
    MENUS = []
    def __init__(self, *a, **k): super().__init__(*a, **k); self.items = []; Menu.MENUS.append(self)
    def add_command(self, label="", command=None, state="normal"): self.items.append((label, command, state))
    def add_separator(self): self.items.append(("-", None, None))
    def tk_popup(self, x, y): self.popped = True
MSG = []
def install_fake_tk():
    tk = types.ModuleType("tkinter"); ttk = types.ModuleType("tkinter.ttk")
    tk.BooleanVar = tk.StringVar = tk.IntVar = Var; tk.Text, tk.Menu, tk.TclError, tk.END = Text, Menu, Exception, "end"
    for n in ("Frame", "Label", "Entry", "Button", "Checkbutton", "Scrollbar", "Combobox", "Notebook", "Separator", "Progressbar"):
        setattr(ttk, n, type(n, (W,), {}))
    ttk.Treeview = Tree
    mb = types.ModuleType("tkinter.messagebox"); mb.ASK = [True]
    mb.showinfo = lambda *a, **k: MSG.append(("info", a[1] if len(a) > 1 else a[0]))
    mb.showerror = lambda *a, **k: MSG.append(("error", a[1] if len(a) > 1 else a[0]))
    mb.askyesno = lambda *a, **k: (MSG.append(("ask", a[1] if len(a) > 1 else a[0])), mb.ASK[0])[1]
    fd = types.ModuleType("tkinter.filedialog"); fd.NEXT = {"dir": "", "file": ""}
    fd.askdirectory = lambda **k: fd.NEXT["dir"]; fd.askopenfilename = lambda **k: fd.NEXT["file"]
    tk.ttk, tk.messagebox, tk.filedialog = ttk, mb, fd
    sys.modules.update({"tkinter": tk, "tkinter.ttk": ttk, "tkinter.messagebox": mb, "tkinter.filedialog": fd})
    return tk, ttk, mb, fd
class Dialog(W):
    SCRIPT = []
    INVALID = object()
    def __init__(self, app, title, heading=None, sub=None, width=0, resizable=False, parent=None):
        super().__init__(); self.app, self.title_, self.heading, self.sub = app, title, heading, sub
        self.body, self.buttons = W(), W(); self.result = None; self.validate = lambda: True
    def add_buttons(self, ok_text="OK", ok_style="", cancel_text="Cancel"):
        self.ok_button = W(self.buttons, text=ok_text, command=self.ok); self.cancel_button = W(self.buttons, text=cancel_text, command=self.cancel)
    def ok(self):
        v = self.validate()
        if v is not Dialog.INVALID: self.result = v
    def cancel(self): self.result = None
    def show(self):
        if Dialog.SCRIPT: Dialog.SCRIPT.pop(0)(self)
        return self.result
def button(text):
    hits = [w for w in ALL if getattr(w, "text", None) == text and not getattr(w, "dead", False)]
    return hits[-1]
def find_all(pred): return [w for w in ALL if pred(w) and not getattr(w, "dead", False)]
