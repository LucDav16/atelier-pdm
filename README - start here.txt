ATELIER PDM 2.10.0 - HOW TO APPLY IT
====================================

This update goes onto your 2.9.5 source (the atelier-pdm folder that GitHub Desktop manages - e.g.
C:\Dev\atelier-pdm). It changes nothing outside that folder and never touches a vault.

1. Unzip this download somewhere (e.g. Downloads).

2. Open PowerShell in the unzipped folder and run:

       py apply_2_10_0.py C:\Dev\atelier-pdm

   (use your own folder if it isn't there). Add  --check  first if you'd like to see what it will do without
   changing anything. It's safe to run twice.

3. Try it from source (no build needed):

       cd C:\Dev\atelier-pdm
       py atelier_launcher.py

   The header should say v2.10.0. Account menu > Automation & projects… is where everything is switched on.

4. Optional - run the tests (about a minute, no CAD program or vault needed):

       py tests\run_all.py

5. GitHub Desktop: review the changes, summary "Atelier PDM 2.10.0", Commit, Push.
   Then github.com > Actions > Build installer > Run workflow, and attach the new .exe to a Release.

WHAT'S IN IT (details in docs\)
  * The SolidCraft and PhysCAD panel: vault browser replaced by an "Open Atelier PDM" button
  * Automatic STEP (and STL) for parts on check-in                         (on by default)
  * Project versions, restore, branches (experimental)                     (off by default)
  * Shared component libraries                                             (off by default)
  * Inspect structure: a read-only report of how an assembly is built      (right-click)

BEFORE YOU PUBLISH IT, PLEASE CHECK ON A REAL SCREEN
  The logic is tested against your real 2.9.5 program files, but not on a Windows desktop: how the panel and the three
  new windows look, the main window coming to the front from the panel, and real SolidCraft / FreeCAD STEP conversions.
  Use a test vault. Send me atelier_error.log (%LOCALAPPDATA%\Atelier PDM) if anything misbehaves.

SPLITTING ASSEMBLIES INTO PART FILES (not included yet)
  Right-click a small SolidCraft assembly (two parts and a drawing) > Inspect structure…, and send me the report with
  your SolidCraft version. That tells me exactly how SolidCraft stores components and drawings, so the extraction can
  be built against real data before it's allowed to write anything.
