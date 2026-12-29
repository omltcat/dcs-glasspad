# DCS GlassPad — Developer Guide

Technical architecture, multi-aircraft plugin design, local development workflow, and release packaging notes for **DCS GlassPad**.

*(For end-user setup instructions, see [INSTALL_EN.md](INSTALL_EN.md) / [INSTALL_CN.md](INSTALL_CN.md) or the main [README.md](../README.md).)*

## Multi-Aircraft Architecture

DCS GlassPad separates **shared core infrastructure** from **self-contained aircraft modules**. Every aircraft lives in its own folder under `aircraft/<id>/` and supplies its own backend logic, data files, frontend UI, DCS Lua export script, and developer tools.

### 1. Core Shared Layers
- **`backend/aircraft_base.py`** — Defines the plugin contracts (`AircraftModule`, `AircraftBackend`, `AircraftMetadata`, `DisplayExportSpec`, `ViewportDef`, `GamePatchSpec`).
- **`backend/registry.py`** — Dynamically discovers and caches every package under `aircraft/<id>/` exposing `get_module()`.
- **`backend/dcs_manager.py`** — **Single point of access** for all external DCS files (`Export.lua`, `Scripts/dcs-glasspad/`, `Config/MonitorSetup/*.lua`, `Config/options.lua`, and optional game-patch targets). Aircraft modules never edit DCS files directly; they supply declarative specs and `dcs_manager.py` wraps each aircraft's section in clear module markers:
  ```lua
  -- >>> DCS-GLASSPAD DISPLAY EXPORT START >>>
  -- >>> DCS-GLASSPAD MODULE:c130j START >>>
  ...
  -- <<< DCS-GLASSPAD MODULE:c130j END <<<
  -- <<< DCS-GLASSPAD DISPLAY EXPORT END <<<
  ```
  so multiple aircraft coexist safely and can be added or removed independently.
- **`backend/dcs_bridge.py`** — Generic localhost UDP transport (`127.0.0.1:26130` inbound / `127.0.0.1:26131` outbound) that routes packets by `payload.module` (or `matches_dcs_aircraft(name)`) to the owning `AircraftBackend`.
- **`backend/screen_capture.py`** & **`backend/viewport_stream.py`** — Shared Win32 GDI screen capture, safe MonitorSetup Lua parser, and multi-aircraft live PNG viewport streamer.
- **`backend/app.py`** — FastAPI server serving the active default aircraft on `/` (selectable via `--aircraft`, `config.ini`, or GUI) and every discovered aircraft at `/aircraft/<id>/`.
- **`backend/gui.py`** & **`backend/i18n.py`** — Bilingual Tkinter desktop launcher that adapts dynamically to the selected aircraft's metadata and supported highlight modes.
- **`backend/vdd_manager.py`** — Manages the bundled MIT-licensed Virtual Display Driver (`drivers/vdd/`).
- **`backend/protocol.py`** — Generic DCS `list_indication()` block parser supporting optional per-aircraft metadata decoders.
- **`frontend/shared/`** — Shared offline fonts/CSS tokens (`base.css`) and reusable browser client helpers (`client.js`: `window.GlassPad.createSocket`, `createLiveStream`, `bindMomentaryButtons`).
- **`lua/`** — Global DCS export runner (`dcs_glasspad_export.lua`), config (`dcs_glasspad_config.lua`), and shared Lua 5.1 utilities (`lib/common.lua`).

### 2. Aircraft Modules (`aircraft/<id>/`)
Currently registered: **`aircraft/c130j/`** (`C-130J-30` CNI-MU & Autopilot/AFCS panel):
- `aircraft/c130j/__init__.py` — Exposes `get_module() -> C130JAircraftModule`.
- `aircraft/c130j/module.py` — Metadata, `DisplayExportSpec`, `CNI_TONE_LUT`, `C130JBackend`, and `C130JAircraftModule`.
- `aircraft/c130j/commands.py` — CNI-MU & AP/REF/AFCS device IDs, command tables, wheel specs, and AP state normalizer.
- `aircraft/c130j/protocol.py` — `C130CA5E` patched GUID codec and `parse_cni_indication()`.
- `aircraft/c130j/schema.py` — CNI-MU page schema loader and DP element aligner.
- `aircraft/c130j/highlight_tracker.py` — Multi-tier toggle highlight resolver.
- `aircraft/c130j/display_probe.py` — C-130J pixel analyzer and consensus `DisplayProbeManager`.
- `aircraft/c130j/patch.py` — Declarative `GamePatchSpec` for `Mods/aircraft/C130J/Cockpit/Scripts/CNI_MU/definitions.lua`.
- `aircraft/c130j/data/` — `cni_pages.json` and `vanilla_defaults.json`.
- `aircraft/c130j/frontend/` — `index.html`, `styles.css`, `app.js`, and `ap_panel.js`.
- `aircraft/c130j/lua/c130j.lua` — DCS Lua export script (copied into `Saved Games\DCS\Scripts\dcs-glasspad\modules\`).
- `aircraft/c130j/tools/` — `build_schema.py`, `record_defaults.py`, and standalone `patch_dcs_c130j.bat`.

Also registered: **`aircraft/f16c/`** (`F-16C Viper` ICP & DED, base export script only — supported mode `none`):
- `aircraft/f16c/__init__.py` — Exposes `get_module() -> F16CAircraftModule`.
- `aircraft/f16c/module.py` — Metadata, UFC device/command tables, DED grid normalizers, `F16CBackend`, and `F16CAircraftModule`. On startup the backend generates the DED font via `dedfont.ensure_ded_font()`.
- `aircraft/f16c/dedfont.py` — Stdlib-only generator that reads the player's local `ded_font.dds` via `backend/dcs_manager.read_dcs_install_file` and writes `frontend/fonts/DedMatrix.ttf` (gitignored, never committed). Also usable as a CLI through `tools/build_ded_font.py`; `DCS_F16C_ATLAS` overrides the atlas path.
- `aircraft/f16c/lua/f16c.lua` — DCS Lua export script: renders `list_indication(6)` into a 5x24 DED using the embedded DCS-BIOS layout table and reads ICP switch/knob draw arguments.
- `aircraft/f16c/frontend/` — `index.html`, `styles.css`, `app.js`, `audio.js`; `fonts/DedMatrix.ttf` is generated locally at startup, not distributed.
- `aircraft/f16c/tools/build_ded_font.py` — Thin CLI wrapper around `dedfont.main()` (`--atlas` / `--dcs-dir`, `--dump`), no third-party packages.

## Adding a New Aircraft

See the full contributor and AI-agent specification in **[docs/ADDING_AIRCRAFT.md](ADDING_AIRCRAFT.md)** and the repository-root rules in **[AGENTS.md](../AGENTS.md)**.

In short:
1. Create `aircraft/<new_id>/` with `__init__.py` (exposing `get_module()`), `module.py` (implementing `AircraftModule` and `AircraftBackend`), `frontend/`, optional `data/`, and `lua/<new_id>.lua`.
2. Declare MonitorSetup viewports via `DisplayExportSpec` and any optional reversible game patch via `GamePatchSpec` — **never** write directly to external DCS files (`backend/dcs_manager.py` is the single point of access).
3. Reuse `/static/shared/base.css` and `/static/shared/client.js` in `aircraft/<new_id>/frontend/index.html`, connecting to `/aircraft/<new_id>/ws` (and `/aircraft/<new_id>/ws/stream` if using live feed).
4. Run `python run_server.py --list-aircraft` — the new aircraft is discovered automatically by the server, GUI, `dcs_manager`, and `build.py`.

## Running from Source

Using the `dcs-web-export` conda environment:
```powershell
conda activate dcs-web-export
python run_server.py --list-aircraft        # List discovered aircraft modules
python run_server.py --aircraft c130j       # Launch GUI pre-selecting c130j
python run_server.py --nogui -a c130j       # Run headless server for c130j
python -m backend.app --aircraft c130j      # Run FastAPI backend directly
```
Default aircraft selection is stored in `config.ini` under `[aircraft]`:
```ini
[aircraft]
default = c130j
```

Routes exposed by the server:
- `/` — active default aircraft UI
- `/aircraft/<id>/` — explicit URL for any registered aircraft
- `/api/aircraft` — active default and list of all registered aircraft
- `/api/health` — server link status and active aircraft diagnostics
- `/ws` & `/aircraft/<id>/ws` — control/telemetry WebSockets
- `/ws/stream` & `/aircraft/<id>/ws/stream` — live viewport PNG streams

## Building a Standalone Release (`.exe` + `.zip`)

```powershell
python build.py                    # Bundle all aircraft under aircraft/
python build.py --aircraft c130j   # Bundle only the specified aircraft (repeatable)
```
Other flags: `--no-clean`, `--no-zip`, `--icons-only`, `--name <name>`, `--output-dir <path>`.

## After a DCS C-130J Update

Regenerate `aircraft/c130j/data/cni_pages.json`:
```powershell
conda activate dcs-web-export
python aircraft/c130j/tools/build_schema.py
```
To re-record Hot Start toggle defaults for Vanilla mode (with Game Patch enabled):
```powershell
conda activate dcs-web-export
python aircraft/c130j/tools/record_defaults.py
```

## License

- **DCS GlassPad:** [GNU Affero General Public License v3.0 (AGPL-3.0)](../LICENSE).
- **Bundled Virtual Display Driver (`drivers/vdd/`):** [MIT License](../drivers/vdd/LICENSE_VDD.txt).
