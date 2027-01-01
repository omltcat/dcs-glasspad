# AGENTS.md — AI Contributor Instructions for DCS GlassPad

For aircraft UI work, start with the [panel walkthrough](docs/UI_GETTING_STARTED.md), [behavior API](docs/UI_PRIMITIVES.md) and [visual catalog](docs/UI_PRIMITIVE_VISUALS.md). Match the closest [Studio example](aircraft/_examples/studio/panels.html) to its [skin](aircraft/_examples/frontend/skins/) and verify against the [current library](frontend/shared/primitives.js). Keep example-only paths out of live aircraft.

**Before writing control CSS or JavaScript**, check the [customization table](docs/UI_PRIMITIVE_VISUALS.md#what-to-configure-in-the-shared-library). Configure the existing layers, CSS properties and `data-gp-*` attributes first. Keep dimensions, artwork, typography and simulator mappings in the aircraft. Do not duplicate cap motion, switch shadows, lighting, wear, selector positioning, drum travel or digit formatting. Check the matching shared stylesheet and runtime before concluding a setting is missing.

Read this file before modifying this repository or adding a new DCS aircraft module.  
For the full step-by-step specification and working templates, see **[docs/ADDING_AIRCRAFT.md](docs/ADDING_AIRCRAFT.md)**.

## Architecture at a Glance

DCS GlassPad separates **shared core infrastructure** from **self-contained aircraft plugins**:

- **Shared core (do NOT put aircraft-specific logic here):**
  - `backend/` — FastAPI server (`app.py`), UDP bridge (`dcs_bridge.py`), plugin contracts (`aircraft_base.py`), auto-discovery registry (`registry.py`), single-point-of-access DCS file manager (`dcs_manager.py`), screen capture & MonitorSetup parser (`screen_capture.py`), live viewport PNG streamer (`viewport_stream.py`), Virtual Display manager (`vdd_manager.py`), generic `list_indication()` parser (`protocol.py`), config/paths (`config.py`), launcher GUI (`gui.py`), and EN/ZH strings (`i18n.py`).
  - `frontend/shared/` — Offline fonts & shared CSS tokens (`base.css`), reusable browser helpers (`client.js` → `window.GlassPad`), and the standardized UI primitive library (`primitives.css`, `primitives.js`, and `primitives/` — covering Layer-3 `.gp-shell`/`.gp-topbar`/`.gp-stage`, Layer-2 `.gp-panel`/`.gp-plate`, GP units, `--gp-elevation`, `--gp-wear`, and all controls).
  - `panel_studio/` — Isolated browser workbench for previewing and inspecting aircraft Studio Packs (`serve_studio.py`).
  - `lua/` — Global DCS export runner (`dcs_glasspad_export.lua`), network config (`dcs_glasspad_config.lua`), and shared Lua 5.1 utilities (`lib/common.lua`).
  - `run_server.py` and `build.py` — CLI launcher and PyInstaller packager.
- **Self-contained aircraft modules (`aircraft/<id>/`):**
  - Every aircraft lives exclusively inside `aircraft/<id>/` with a thin `__init__.py` re-exporting `get_module()`, `backend/` (Python plugin, commands, protocol, schema), `lua/<id>.lua`, `frontend/` (single-source-of-truth `index.html` containing `<template>`, skins, SVGs, `app.js`), `studio/pack.json`, optional `data/`, and optional `tools/`.
  - Reference implementation: **`aircraft/c130j/`**.

When you drop a valid `aircraft/<id>/` package into the repo, it is automatically discovered by `backend/registry.py`, mounted by `backend/app.py`, routed by `backend/dcs_bridge.py`, managed by `backend/dcs_manager.py`, shown in `backend/gui.py`, and bundled by `build.py`. **In almost all cases, adding a new aircraft requires zero edits to core files.**

## Non-Negotiable Rules

1. **Zero aircraft hardcoding in core files.**
   - Never add aircraft IDs, DCS device IDs, command tables, viewport names, data paths, tone-lift LUTs, or aircraft-specific UI copy into `backend/`, `frontend/shared/`, `lua/`, `run_server.py`, or `build.py`.
2. **Never edit external DCS files directly from an aircraft module.**
   - Do **not** read or write `Saved Games\...\Scripts\Export.lua`, `Scripts\dcs-glasspad\`, `Config\MonitorSetup\*.lua`, `Config\options.lua`, or any file inside the DCS World installation directory from `aircraft/<id>/`.
   - `backend/dcs_manager.py` is the **single point of access** for all external DCS files. Declare what your aircraft needs through `AircraftMetadata`:
     - `lua_dir` → installed into `Scripts\dcs-glasspad\modules\`
     - `display_export: DisplayExportSpec` → injected into MonitorSetup inside `-- >>> DCS-GLASSPAD MODULE:<id> START >>>` … `-- <<< DCS-GLASSPAD MODULE:<id> END <<<`
     - `game_patch: GamePatchSpec` → applied/reverted byte-for-byte with UAC handling and module-scoped markers
     - `dcs_install_marker` → relative file path inside DCS install root used to prioritize/validate installs
3. **Keep naming strictly consistent.**
   - `<id>` must be a valid lowercase Python identifier (letters, digits, underscores; no hyphens or spaces).
   - The folder name `aircraft/<id>/`, `metadata.aircraft_id`, Lua `id` / `payload.module`, and `/aircraft/<id>/...` routes must all use the exact same `<id>`.
4. **Reuse core helper APIs.**
   - Data files: `backend.config.resolve_aircraft_data_file("<id>", filename)` (works in both source checkouts and PyInstaller `--onefile` builds, and supports external overrides).
   - Indication parsing: `backend.protocol.parse_list_indication(raw, meta_decoder=...)`.
   - Screen capture & MonitorSetup parsing: `backend.screen_capture` (`ViewportRect`, `CapturedStrip`, `Win32DcsCapturer`, `find_monitor_setup_file`, `parse_monitor_setup_viewports`).
   - Outbound DCS actions: call the injected `send_cmd(device_id, cmd_id, value, count=1)` callback (do not open UDP sockets in aircraft code).
   - Frontend: reuse `/static/shared/base.css`, `/static/shared/primitives.css`, `/static/shared/client.js`, and `/static/shared/primitives.js` (`mountDefault`, `mount`, `sync`). Follow [docs/UI_PRIMITIVES.md](docs/UI_PRIMITIVES.md) and [docs/UI_PRIMITIVE_VISUALS.md](docs/UI_PRIMITIVE_VISUALS.md):
     - **Use the shared primitive library instead of custom CSS controls.** Configure `--gp-bevel`, `--gp-elevation`, `--gp-wear`, `--gp-radius`, and `--gp-cap-bg` tokens rather than writing custom button/rocker/switch shadows, bevel borders, or drag logic.
     - **Prefer static SVGs over CSS-drawn shapes and non-ASCII Unicode symbols** (arrows, dots, boxes, sculpted frames). Bundle only clean, shadow-free SVGs and let `--gp-elevation` / `.gp-cast-shadow` handle depth.
     - **Use one HTML source of truth** by keeping `<template id="...">` inside `aircraft/<id>/frontend/index.html` and pointing `aircraft/<id>/studio/pack.json`'s `"templates"` at `"/aircraft/<id>/static/index.html"`.
5. **Maintain fixed aspect ratio & uniform panel scaling.**
   - Every aircraft cockpit panel **must** keep a strict fixed aspect ratio and scale **all** internal elements uniformly together so it looks identical on every tablet and screen size — just proportionally bigger or smaller, with zero scrolling and no layout reflow.
   - Wrap the page in the shared Layer-3 `.gp-shell` (with optional `.gp-topbar`) and `.gp-stage`, declare `--gp-aspect` on the outer Layer-2 `.gp-panel` (default `--gp-units: 1000`), and lay out internal banks/controls with **CSS Grid and Flexbox** sized in GP units (`var(--gp-unit)`), `cqw`/`cqh`/`cqmin`, `%`, or SVG `viewBox` — avoid hardcoded `%` absolute coordinates and fixed `px`/`rem` inside panels. Keep intermediate row/column wrappers as plain `<div>`s (not `.gp-panel`) so `--gp-unit` resolves from the outermost `.gp-panel`. See `aircraft/c130j/frontend/skins/cockpit/flight.css`.
6. **Respect DCS Lua 5.1 constraints.**
   - DCS embeds Lua 5.1 (no `goto`, no bitwise operators `& | ~ << >>`, use `%z` instead of literal `\000` in patterns).
   - Guard all DCS API lookups with `type(...) == ...` and wrap device/export calls in `pcall`.
   - Never throw uncaught errors from `matches()`, `poll()`, `reset()`, or `handleCommand()`.
   - Always include `module = "<id>"` and `aircraft = selfData.Name` in every outbound UDP JSON packet.
7. **Prefer Integrity Check (IC) safe modes.**
   - Every aircraft should support `"none"` (standard export script only).
   - Add `"display_export"` via `DisplayExportSpec` when you need exported MFDs/CDUs/displays. If providing a custom `render_lua(ctx)` callback, emit sandbox-safe Lua only (no `io`/`os`/`lfs`) and always guard off-screen VDD coordinates with `if screen and screen.width and screen.height and screen.width >= <req_w> and screen.height >= <req_h> then ... end`.
   - Only add `"game_patch"` via `GamePatchSpec` if IC-safe export truly cannot expose required state. Never write backup files inside DCS `Cockpit\Scripts\`, and always use module-scoped markers:
     - `-- >>> DCS-GLASSPAD MODULE:<id> PATCH START >>>`
     - `-- <<< DCS-GLASSPAD MODULE:<id> PATCH END <<<`
     - `-- [dcs-glasspad:<id>:no-eof-nl]`
8. **Maintain documentation, packaging, and repo hygiene.**
   - Add clear human-readable comments and docstrings (`Args` / `Returns` / `Raises` in Python, JSDoc in JS, LuaLS `---` annotations in Lua).
   - Do **not** commit hardcoded smoke test scripts into the repo; put temporary verification scripts outside the repo (or in a scratch folder ignored by git).
   - Remember that `build.py` automatically bundles `aircraft/<id>/**/*.py` (recursing into subpackages like `backend/`), `data/`, `frontend/`, and `lua/`. Put developer-only build/capture scripts inside `aircraft/<id>/tools/`.
   - **Important:** Always verify changes against the repository's configured Python environment (never system default Python or conda `base`).

## Mandatory Verification Checklist

**For every frontend JavaScript or declaration change**, run the [frontend type check](docs/DEVELOPMENT.md#frontend-type-checking) from the repository root, including for edits to a single aircraft. Use `tsc --project jsconfig.json` or the documented equivalent. Require zero diagnostics and report the result. A browser smoke test or `node --check` alone misses type errors.

Keep JSDoc, shared API types in `frontend/shared/glasspad.d.ts`, and aircraft payload types in `aircraft/<id>/frontend/` aligned with the implementation. Fix diagnostics at their source. Do not silence them with `any`, suppression comments, file exclusions, or weaker compiler settings.

Before finishing a new aircraft module or core change, run and confirm:

1. **Discovery & CLI validation:**
   - `python run_server.py --list-aircraft` lists your new `<id>` and display name (exit code `0`).
   - `python -m backend.app --list-aircraft` lists your new `<id>` (exit code `0`).
   - `python -m backend.app --aircraft unknown_id` exits non-zero and prints valid IDs.
2. **Core cleanliness check:**
   - Search `backend/`, `frontend/shared/`, `lua/`, `run_server.py`, and `build.py` for your new `<id>` or aircraft name — confirm zero functional hardcoding.
3. **HTTP, WebSocket & UDP routing check:**
   - `GET /aircraft/<id>/`, `/api/aircraft`, `/api/health`, `/static/shared/base.css`, `/static/shared/client.js`, and `/aircraft/<id>/static/...` return `200`.
   - WebSocket `/aircraft/<id>/ws` connects, receives initial state, switches channels cleanly, and pushes live updates when a UDP packet with `"module": "<id>"` arrives on the bridge receive port.
4. **External DCS file coexistence check (`dcs_manager`):**
   - In a temporary directory, verify `install_export_scripts()` copies `modules/<id>.lua`.
   - If using `display_export`, verify `install_display_export()` preserves sibling modules (e.g. `c130j`), produces a single outer envelope with `-- >>> DCS-GLASSPAD MODULE:<id> START >>>`, passes `parse_monitor_setup_viewports()` in both overlay and VDD modes, prunes VDD viewports when screen dimensions are smaller than the guard, and cleanly removes **only** `<id>` on `uninstall_display_export(..., aircraft_id="<id>")`.
   - If using `game_patch`, verify `apply_patch_direct()` + `remove_patch_direct()` round-trips the target file **byte-for-byte** (including files with no trailing newline).
5. **Lua syntax & matching check:**
   - Load `lua/lib/common.lua` and `aircraft/<id>/lua/<id>.lua` offline (e.g. via `lupa`), call `init(common)`, and verify `matches(...)` returns `true` for the target aircraft and `false` for unrelated aircraft.
6. **Packaging check:**
   - Verify `build.py`'s `validate_inputs()` and `collect_hidden_imports()` include your `<id>` and all its Python submodules.
7. **Frontend scaling check:**
   - Confirm the panel keeps its exact fixed aspect ratio and scales all internal elements uniformly across different viewport shapes (e.g. 4:3 iPad, 16:10 tablet, 16:9 desktop) with zero scrolling, clipping, reflow, or misaligned text/buttons.
