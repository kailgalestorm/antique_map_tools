# Antique Map Tools (QGIS plugin)

Tools for digitizing hand-drawn, antique and fantasy maps. Standalone: not part of FantasyMapForge or Fantasy Map Generator.

## Layout
- `core/placement.py`: pure math + GDAL/OSR (no QGIS imports). Scale from a scale bar, map-centred projections, the `.placed.vrt` writer/reader.
- `qgis_ui/placer_dock.py`: the Scale Bar Placer dock (map tools, apply/move, ellipsoidal check).
- `plugin.py`: menu (Raster ▸ Antique Map Tools) and toolbar action.
- `tests/`: headless tests. `test_core.py` (math, VRT) and `test_dock.py` (drives the dock on an offscreen canvas with a fake iface).

## How Scale Bar Placer works
The raster is given its own projection (aeqd / sterea / laea / tmerc) centred on the chosen lat/lon. The image is laid out in plain metres in that CRS (geotransform from metres-per-pixel and rotation, image centre at the origin). Moving the map only changes the CRS, so the scale stays true at the centre and QGIS reprojects it realistically. Settings are stored as GDAL metadata (domain `ANTIQUE_MAP_TOOLS`) in `<image>.placed.vrt` beside the image. The image is never modified.

Gotcha: QGIS keeps a raster's file open and keeps serving the old georeferencing, so `apply()` points the layer at `""` before rewriting the VRT, then re-points it.

## Working on it
- **This repo is the source of truth.** QGIS runs a copy in `%APPDATA%\QGIS\QGIS3\profiles\default\python\plugins\antique_map_tools`. Edit here and deploy.
- Tests: `.\tools\test.ps1` (QGIS's Python via `C:\OSGeo4W\bin\python-qgis.bat`, offscreen).
- Deploy: `.\tools\deploy.ps1` (robocopy mirror; exit 0-7 = success). Then Plugin Reloader ▸ `antique_map_tools`, or restart QGIS. `-DryRun` to preview, `-Zip` / `-ZipOnly` for `dist\antique_map_tools.zip`.
- Not in the package: `.git`, `dist`, `docs`, `tools`, `tests`, `CLAUDE.md`, `.gitignore`, `__pycache__`.
- Files are UTF-8 without BOM. Commit with `git commit -F msgfile`. No remote.

## Command Center
Vault skills for this repo: `AIOS\Skills\qgis-plugin-dev.md` (build/test/deploy, QGIS gotchas) and `AIOS\Skills\triage-findings.md` (when Michael leaves hand-test findings in the hub). Background: `Wiki\Topics\Placing Drawn Maps on the Globe.md`.
Project hub: `C:\Users\micha\OneDrive\Obs\Command Center\Projects\Antique Map Tools\Antique Map Tools.md` (status, plan, Map, session log).
Read the hub at the start of a session. At the end, log the session there: follow `C:\Users\micha\OneDrive\Obs\Command Center\AIOS\Skills\session-log.md`.
