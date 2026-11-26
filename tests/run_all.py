"""Runs every 2.10.0 test and prints a summary:   py tests\\run_all.py
The tests use the repository's real atelier_pdm.py / atelier_panel.py with a stand-in for tkinter, so they check the
logic (database, files, hooks, windows' wiring) - not how anything looks. They need no CAD program and no vault."""
import glob, os, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__))
bad = 0
for t in sorted(glob.glob(os.path.join(here, "test_v210_*.py"))):
    p = subprocess.run([sys.executable, "-W", "ignore", t], capture_output=True, text=True, cwd=os.path.dirname(here))
    out = p.stdout.splitlines()
    fails = [l for l in out if l.startswith("FAIL")]
    passed = sum(1 for l in out if l.startswith("PASS"))
    crashed = p.returncode != 0 and not any("failures" in l for l in out)
    print(f"{os.path.basename(t):32s} {passed:3d} passed, {len(fails)} failed" + ("  (CRASHED)" if crashed else ""))
    for l in fails: print("    " + l)
    if crashed: print("    " + (p.stderr.strip().splitlines() or ["?"])[-1])
    bad += len(fails) + (1 if crashed else 0)
print("\nAll good." if not bad else f"\n{bad} problem(s).")
sys.exit(1 if bad else 0)
