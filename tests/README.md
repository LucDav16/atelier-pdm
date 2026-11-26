# Tests for Atelier PDM 2.10.0

    py tests\\run_all.py

| File | Covers |
|---|---|
| `test_v210_exports.py` | automatic STEP / STL on check-in: parts vs assemblies, regenerate-when-changed, history, failures, PhysCAD, encryption path |
| `test_v210_projects.py` | project versions: snapshots, restore (safety version, skips, frozen files), open read-only, automatic versions, branches |
| `test_v210_libshare.py` | shared libraries (two vaults), package safety, and the assembly structure inspector |
| `test_v210_integration.py` | the real install chain, the simplified panel, Help, and everything working together on a check-in |
| `test_v210_ui.py` | the three windows driven against the real engine |

`harness.py` imports the real `atelier_pdm.py` and `atelier_panel.py` under a stand-in for tkinter; `fake_ui.py` provides
widgets that can be clicked in code. Neither needs a display.
