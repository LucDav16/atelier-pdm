"""Imports the REAL atelier_pdm.py (and atelier_panel.py) with a permissive stand-in for tkinter, so the
non-visual logic of 2.10.0 can be tested against the engine's own database and file code."""
import os, sys, types, tempfile, shutil, importlib

class _W:
    """Permissive widget: any attribute is a no-op callable, any call returns another widget."""
    def __init__(self, *a, **k): self._a = a; self._k = dict(k); self.master = a[0] if a else None
    def __getattr__(self, n):
        if n.startswith("__"): raise AttributeError(n)
        return _W()
    def __call__(self, *a, **k): return _W()
    def cget(self, k): return self._k.get(k, "")
    def configure(self, **k): self._k.update(k)
    config = configure
    def winfo_viewable(self): return False
    def winfo_children(self): return []
    def winfo_exists(self): return True
    def __iter__(self): return iter(())
class _Var:
    def __init__(self, master=None, value=None, **k): self.v = value
    def get(self): return self.v
    def set(self, v): self.v = v
    def trace_add(self, *a): pass
def fake_tk():
    tk = types.ModuleType("tkinter"); ttk = types.ModuleType("tkinter.ttk")
    for n in ("Tk", "Toplevel", "Frame", "Label", "Canvas", "Menu", "Text", "Listbox", "Entry", "Button", "Scrollbar",
              "PhotoImage", "Misc", "Wm"):
        setattr(tk, n, type(n, (_W,), {}))
    tk.StringVar = tk.IntVar = tk.BooleanVar = _Var; tk.TclError = Exception
    tk.END = "end"; tk.NORMAL = "normal"; tk.DISABLED = "disabled"
    tk.Misc.mainloop = lambda self, n=0: None
    for n in ("Frame", "Label", "Entry", "Button", "Checkbutton", "Radiobutton", "Scrollbar", "Notebook", "PanedWindow",
              "Menubutton", "Combobox", "Style", "Separator", "Treeview", "Progressbar", "Spinbox", "LabelFrame"):
        setattr(ttk, n, type(n, (_W,), {}))
    mb = types.ModuleType("tkinter.messagebox")
    for n in ("showinfo", "showerror", "showwarning", "askyesno", "askokcancel", "askyesnocancel", "askretrycancel"):
        setattr(mb, n, lambda *a, **k: True)
    fd = types.ModuleType("tkinter.filedialog")
    for n in ("askopenfilename", "askopenfilenames", "asksaveasfilename", "askdirectory"):
        setattr(fd, n, lambda *a, **k: "")
    font = types.ModuleType("tkinter.font"); font.Font = _W
    tk.ttk, tk.messagebox, tk.filedialog, tk.font = ttk, mb, fd, font
    sys.modules.update({"tkinter": tk, "tkinter.ttk": ttk, "tkinter.messagebox": mb, "tkinter.filedialog": fd,
                        "tkinter.font": font})
    return tk

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def load_engine(src=None, with_panel=False):
    src = src or ROOT
    base = tempfile.mkdtemp(prefix="atl_")
    vault, work = os.path.join(base, "vault"), os.path.join(base, "Design Files")
    os.makedirs(vault); os.makedirs(work)
    os.environ["ATELIER_VAULT"], os.environ["ATELIER_SANDBOX"] = vault, work
    os.environ["LOCALAPPDATA"] = os.path.join(base, "local")
    for m in [m for m in sys.modules if m.startswith("atelier")]: del sys.modules[m]
    fake_tk()
    sys.path.insert(0, src)
    E = importlib.import_module("atelier_pdm")
    E.init_db()
    E.USER_NAME = "luc"; E.ADMIN_SESSION = "admin"
    E.base = base
    if with_panel:
        E.panel = importlib.import_module("atelier_panel")
    return E
