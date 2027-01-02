# DCS GlassPad — Developer Guide

[Build your first panel](UI_GETTING_STARTED.md) · [Choose a control](UI_GETTING_STARTED.md#choose-by-what-the-pilot-does) · [Panel Studio](../panel_studio/README.md)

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
- **`frontend/shared/`** — Shared offline fonts/CSS tokens (`base.css`), [panel controls and their settings](UI_PRIMITIVE_VISUALS.md#what-to-configure-in-the-shared-library), and browser helpers for sockets and live frames (`client.js`).
- **`lua/`** — Global DCS export runner (`dcs_glasspad_export.lua`), config (`dcs_glasspad_config.lua`), and shared Lua 5.1 utilities (`lib/common.lua`).

### 2. Aircraft Modules (`aircraft/<id>/`)
Each aircraft lives in a self-contained folder under `aircraft/<id>/`:
- `__init__.py` — Thin factory re-exporting `get_module()`.
- `backend/` — Plugin metadata/backend (`module.py`) plus aircraft-specific command tables, protocol codecs, parsers, or optional `GamePatchSpec`.
- `frontend/` — Single-source-of-truth `index.html` (containing `<template>`), `styles.css`, `app.js`, and `skins/` (CSS token skins and shadow-free SVGs).
- `studio/pack.json` — Points Panel Studio directly at `/aircraft/<id>/static/index.html` so Studio and the live page share one template.
- `lua/<id>.lua` — DCS Lua export script (installed into `Saved Games\DCS\Scripts\dcs-glasspad\modules\`).
- `data/` & `tools/` *(optional)* — Bundled runtime data files and developer-only scripts (excluded from release builds).

Currently registered reference module: **`aircraft/c130j/`** (`C-130J-30` CNI-MU & Autopilot/AFCS panel). For full package conventions and templates, see [ADDING_AIRCRAFT.md](ADDING_AIRCRAFT.md).

Also registered: **`aircraft/f16c/`** (`F-16C Block 50 - Volfrax`, experimental; created by Volfrax and ChatGPT):
- `aircraft/f16c/module.py` — F-16C metadata, controls, DED/fuel/RWR telemetry and a window-capture `DisplayExportSpec` extension.
- `aircraft/f16c/commands.py` — named momentary/latched controls and axis mappings; raw device commands from the browser are never accepted.
- `aircraft/f16c/display.py` — F-16C-specific off-desktop layout, MonitorSetup rendering, tile cropping and PNG feed. The MFD/EHSI images shown are **captured from the DCS display-export window**, not a final or native cockpit-texture source.
- `aircraft/f16c/lua/f16c.lua` and `aircraft/f16c/data/ded.json` — read-only DCS Lua exporter and DED position table.
- `aircraft/f16c/frontend/` — fixed-aspect Canvas panel (`panel.js`) with classic, upstream-glasspad and clean styles.

Modules may also use the optional generic `DisplayExportSpec` edge callbacks (`edge_plan`, `edge_script`, `describe`, `legacy_script`) and the optional backend hooks `set_selected`, `require_match`, `release_client`, `stream_window` used by this experimental module. The C-130J module does not use these hooks. See [aircraft/f16c/README.md](../aircraft/f16c/README.md) for the contribution's current limitations.

## Adding a New Aircraft

See the full contributor and AI-agent specification in **[docs/ADDING_AIRCRAFT.md](ADDING_AIRCRAFT.md)** and the repository-root rules in **[AGENTS.md](../AGENTS.md)**.

In short:
1. Create `aircraft/<new_id>/` with `__init__.py` (exposing `get_module()`), `backend/module.py` (implementing `AircraftModule` and `AircraftBackend`), `frontend/`, optional `data/`, and `lua/<new_id>.lua`.
2. Declare MonitorSetup viewports via `DisplayExportSpec` and any optional reversible game patch via `GamePatchSpec` — **never** write directly to external DCS files (`backend/dcs_manager.py` is the single point of access).
3. Follow the [panel starter](UI_GETTING_STARTED.md) to load shared styles and controls in `aircraft/<new_id>/frontend/index.html`, connecting to `/aircraft/<new_id>/ws` (and `/aircraft/<new_id>/ws/stream` if using live feed).
4. Run `python run_server.py --list-aircraft` — the new aircraft is discovered automatically by the server, GUI, `dcs_manager`, and `build.py`.

## Frontend type checking

Run this check from the repository root before submitting changes to frontend JavaScript or declarations. The [project configuration](../jsconfig.json) checks the shared scripts and every aircraft frontend together. A change to a callback in one file can break a caller in another.

With the TypeScript CLI installed, run

```sh
tsc --project jsconfig.json
```

If you have npm but no local compiler, `npx --yes --package typescript@6.0.3 tsc --project jsconfig.json` runs the version used to verify this project. It may download the compiler into npm's cache.

On Windows with Node.js and a system-wide VS Code installation, the following PowerShell alternative uses VS Code's bundled checker offline. It reads the same configuration and writes no build output.

```powershell
$compiler = Get-ChildItem "$env:ProgramFiles\Microsoft VS Code" -Recurse -Filter typescript.js |
    Where-Object FullName -Like '*\extensions\node_modules\typescript\lib\typescript.js' |
    Select-Object -First 1
if (!$compiler) { throw "VS Code's TypeScript compiler was not found." }
@'
const ts = require(process.argv[2]);
const host = { ...ts.sys, getCanonicalFileName: path => path };
const report = errors => console.error(ts.formatDiagnostics(errors, host));
const config = ts.getParsedCommandLineOfConfigFile("jsconfig.json", {}, {
  ...ts.sys, onUnRecoverableConfigFileDiagnostic: error => report([error])
});
if (!config) process.exit(1);
const program = ts.createProgram(config.fileNames, config.options);
const errors = [...config.errors, ...ts.getPreEmitDiagnostics(program)];
if (errors.length) report(errors);
process.exitCode = errors.length ? 1 : 0;
'@ | node - $compiler.FullName
```

The check passes with **exit code 0 and zero diagnostics**. Open the repository root in VS Code to get the same project settings while editing. Also exercise the changed controls in a browser. Syntax checks and browser tests alone can miss inconsistent types.

The tablet runs plain JavaScript without a compilation step. Declaration files describe the code to the editor and checker. Never load a `.d.ts` file with a script tag.

- Use JSDoc for function parameters, return values and variables whose type is unclear. For example, use `/** @type {Text | undefined} */` above `let node;` when only some controls create a text node.
- Keep shared callbacks and browser globals in [glasspad.d.ts](../frontend/shared/glasspad.d.ts). Keep aircraft message types beside the scripts that consume them, as in [telemetry.d.ts](../aircraft/c130j/frontend/telemetry.d.ts). Update them when the backend payload changes. Declarations do not validate incoming JSON at runtime.
- Check DOM lookup results before accessing element-specific properties. Handle missing optional elements and report missing required elements clearly. Fix the underlying mismatch instead of disabling checking or using `any`.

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
