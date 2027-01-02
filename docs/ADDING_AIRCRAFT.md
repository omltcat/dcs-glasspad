# Adding a New Aircraft Module to DCS GlassPad

[Build your first panel](UI_GETTING_STARTED.md) · [Shared settings and aircraft responsibilities](UI_PRIMITIVE_VISUALS.md#what-to-configure-in-the-shared-library) · [Choose a control](UI_GETTING_STARTED.md#choose-by-what-the-pilot-does) · [Panel Studio](../panel_studio/README.md)

This guide is the complete specification for adding a new DCS World aircraft module to **DCS GlassPad**. It is written for both human contributors and AI coding agents.

*(For short, enforceable agent rules, see [AGENTS.md](../AGENTS.md). For core architecture and build flags, see [DEVELOPMENT.md](DEVELOPMENT.md). For a complete working example, inspect [`aircraft/c130j/`](../aircraft/c130j/).)*

---

## How Auto-Discovery Works

You do **not** need to register your aircraft in a central list or edit core server files. When you place a properly structured package under `aircraft/<id>/`, DCS GlassPad picks it up everywhere automatically:

| Core component | What it does automatically |
|---|---|
| `backend/registry.py` | Discovers `aircraft/<id>/`, imports `get_module()`, and validates `metadata.aircraft_id == "<id>"`. |
| `backend/app.py` | Serves `/aircraft/<id>/`, mounts `/aircraft/<id>/static/`, opens `/aircraft/<id>/ws` & `/aircraft/<id>/ws/stream`, exposes `/api/aircraft/<id>/viewport/<channel>.png`, and lists it in `/api/aircraft`. |
| `backend/dcs_bridge.py` | Instantiates your `AircraftBackend` and routes incoming UDP JSON packets by `payload.module` (falling back to `matches_dcs_aircraft()`). |
| `backend/viewport_stream.py` | Reads your `DisplayExportSpec` to locate exported viewports, apply your optional `tone_lift_lut`, and stream PNG frames. |
| `backend/dcs_manager.py` | Copies `aircraft/<id>/lua/*.lua` into `Saved Games\...\Scripts\dcs-glasspad\modules\`, manages your delimited MonitorSetup section, and applies/reverts any optional `GamePatchSpec`. |
| `backend/gui.py` | Adds your aircraft to the launcher dropdown, enables only the modes in `supported_modes`, and displays your localized `mode_info` text. |
| `build.py` | Discovers `aircraft/<id>/`, adds hidden imports for `aircraft.<id>.*`, and bundles `data/`, `frontend/`, and `lua/`. |

> **Golden rule of external DCS files:** Your module **never** opens or edits `Export.lua`, `Scripts\dcs-glasspad\`, `Config\MonitorSetup\*.lua`, `Config\options.lua`, or any DCS install file directly. `backend/dcs_manager.py` is the **single point of access** for all of them so multiple aircraft coexist cleanly without stepping on each other.

---

## Required Directory Structure

Choose a canonical lowercase Python identifier `<id>` (e.g. `f16c`, `fa18c`, `a10c2`, `c130j`). Use the **exact same `<id>`** for:
- the folder name `aircraft/<id>/`
- `AircraftMetadata.aircraft_id`
- the Lua module's `id` and emitted `payload.module`
- URL routes `/aircraft/<id>/...`

```text
aircraft/<id>/
├── __init__.py          # Thin re-export of get_module() -> AircraftModule
├── backend/
│   ├── __init__.py      # Aircraft backend package
│   ├── module.py        # AircraftMetadata, AircraftBackend, AircraftModule
│   └── ...              # commands.py, protocol.py, schema.py, patch.py, etc.
├── lua/
│   └── <id>.lua         # DCS Lua 5.1 export script (copied into modules/)
├── frontend/
│   ├── index.html       # Layer-3 .gp-shell/.gp-stage + <template id="...">
│   ├── styles.css       # Screen internals & live-state CSS (no html/body resets)
│   ├── app.js           # Stamps template, mounts primitives, wires WebSocket
│   └── skins/           # Panel Grid/Flex CSS, primitive token skins, and SVGs
├── studio/
│   └── pack.json        # Points "templates" to /aircraft/<id>/static/index.html
├── data/                # (Optional) JSON schemas, lookup tables, defaults
└── tools/               # (Optional) Developer-only build/capture scripts (not bundled)
```

---

## Step 1 — Gather DCS Aircraft Metadata

Look inside `<DCS World>\Mods\aircraft\<ModuleFolder>\Cockpit\Scripts\` to find:

1. **Exact DCS aircraft name** returned by `LoGetSelfData().Name` (e.g. `"C-130J-30"`, `"F-16C_50"`, `"FA-18C_hornet"`).
2. **Device IDs** in `devices.lua` (numeric IDs passed to `GetDevice(devId)` and `performClickableAction(cmdId, value)`).
3. **Command IDs & values** in `command_defs.lua` and `clickabledata.lua` (momentary press/release values, switch positions, rotary encoder step semantics).
4. **Draw argument IDs** in `mainpanel_init.lua` and `clickabledata.lua` (for indicator lights, switch positions, annunciators).
5. **Indication indices** (`list_indication(idx)`) for text displays such as CDUs, DED, UFC, or scratchpads.
6. **Viewport export names** (`try_find_assigned_viewport("...")` inside `*_init.lua` scripts) if you plan to support `display_export` or live viewport streaming.
7. **An install marker file** (a relative path such as `Mods\aircraft\<ModuleFolder>\Cockpit\Scripts\devices.lua`) so the launcher can detect whether the user has that DCS module installed.

---

## Step 2 — Implement the DCS Lua Module (`aircraft/<id>/lua/<id>.lua`)

The global runner (`lua/dcs_glasspad_export.lua`) discovers all `*.lua` files inside `Saved Games\DCS\Scripts\dcs-glasspad\modules\` in sorted order.

### Required & Optional Lua Exports

Return a table implementing:

| Field | Required | Signature / Notes |
|---|---|---|
| `id` | Yes | String matching `"<id>"`. |
| `matches` | Yes | `matches(aircraftName) -> boolean`. Return `true` when `LoGetSelfData().Name` belongs to this aircraft. |
| `poll` | Yes | `poll(ctx, now, selfData)`. Called at `config.poll_interval` (default 20 Hz). Emit updates using `ctx.sendIfChanged(...)`. |
| `init` | Recommended | `init(commonLib)`. Receives the shared table from `lua/lib/common.lua`. |
| `reset` | Optional | `reset()`. Called on mission start/stop or when switching aircraft. |
| `handleCommand` | Optional | `handleCommand(ctx, data) -> boolean`. Intercept custom UDP command strings before the runner's default `"<dev>,<cmd>,<val>[,<count>]"` parser. |

### Runner Context (`ctx`) & Shared Helpers (`lua/lib/common.lua`)

The runner passes `ctx` containing:
- `ctx.config` — `send_host`, `send_port`, `recv_host`, `recv_port`, `poll_interval`, `heartbeat_interval`.
- `ctx.common` — Shared utility library (`lua/lib/common.lua`):
  - `IND_SEPARATOR` — DCS 41-dash `list_indication()` delimiter.
  - `trimString(s)` — Trim leading/trailing ASCII whitespace.
  - `encodeJsonString(str)` / `encodeJsonValue(value)` — Lua 5.1-safe JSON encoder (empty tables encode as `{}`).
  - `parseIndicationBlocks(raw)` — Parses `list_indication()` output into `{ { name = ..., val = ... }, ... }`.
  - `readArg(argId, deviceId?)` — Safely reads one draw argument (`deviceId` defaults to `0`).
  - `readArgs(argMap, deviceId?)` — Safely reads a `{ name = argId }` map, defaulting failures to `0`.
  - `readRadios(radioDevices)` — Probes `{ { name = ..., id = ... } }` for `is_on`, `get_frequency`, `get_modulation`.
  - `readSelectedParams(paramKeys)` — Filters `list_cockpit_params()` by a `{ KEY = true }` set.
  - `readMagneticHeading()` — Returns magnetic heading in `[0.0, 360.0)` (0.1° precision) or `nil`.
- `ctx.send(payloadOrJson)` — Sends immediately over UDP.
- `ctx.sendIfChanged(channelKey, digest, now, payloadOrBuilder)` — Sends only when `digest` changes or `heartbeat_interval` has elapsed. Using a lazy builder function avoids JSON serialization on unchanged frames.
- `ctx.logErrorOnce(tag, err)` — Logs once per unique error message to `dcs.log`.

### DCS Lua 5.1 Rules
- Stay strictly **Lua 5.1 compatible**: no `goto`, no Lua 5.3 bitwise operators, and use `%z` instead of literal `\000` in patterns.
- Guard DCS globals (`list_indication`, `GetDevice`, `list_cockpit_params`, `LoGetMagneticYaw`) with `type(...)` / `pcall`.
- Always include `module = "<id>"` and `aircraft = selfData.Name` in every emitted table so `DcsUdpBridge` routes packets cleanly.

### Minimal Lua Template

```lua
---DCS GlassPad module script for <Aircraft Display Name>.

---@type DcsGlassPadCommon|nil
local common = nil

local INDICATOR_ID = 6
local LIGHT_ARGS = {
    master_caution = 404,
}

---Resolve the directory containing this script for standalone offline tests.
---@return string|nil dir Directory path ending with a separator, or nil.
local function getModuleDir()
    if not (debug and debug.getinfo) then return nil end
    local ok, info = pcall(function() return debug.getinfo(1, "S") end)
    if not ok or type(info) ~= "table" or type(info.source) ~= "string" then return nil end
    if info.source:sub(1, 1) ~= "@" then return nil end
    return info.source:sub(2):match("^(.*[/\\])")
end

---Receive the shared utility table from the global export runner.
---@param sharedLib DcsGlassPadCommon Shared helpers from lua/lib/common.lua.
local function init(sharedLib)
    if type(sharedLib) == "table" then
        common = sharedLib
    end
end

---Return shared helpers, searching both installed DCS and source-repo layouts.
---@return DcsGlassPadCommon lib Shared helper table.
local function ensureCommon()
    if common then return common end
    local modDir = getModuleDir()
    if modDir then
        local sep = modDir:match("[/\\]$") or "\\"
        local candidates = {
            modDir .. ".." .. sep .. "lib" .. sep .. "common.lua",
            modDir .. ".." .. sep .. ".." .. sep .. ".." .. sep .. "lua" .. sep .. "lib" .. sep .. "common.lua",
        }
        for _, path in ipairs(candidates) do
            local ok, loaded = pcall(dofile, path)
            if ok and type(loaded) == "table" then
                common = loaded
                return common
            end
        end
    end
    error("DCS-GLASSPAD <id> module requires lib/common.lua.")
end

---Return true when DCS aircraft name matches this module.
---@param aircraftName string|nil Value of LoGetSelfData().Name.
---@return boolean matched True if this module handles the aircraft.
local function matches(aircraftName)
    return type(aircraftName) == "string" and aircraftName == "MY_DCS_AIRCRAFT_NAME"
end

---Poll cockpit state and emit changed/heartbeat JSON packets over UDP.
---@param ctx table Runner context.
---@param now number Current DCS model time in seconds.
---@param selfData table Table returned by LoGetSelfData().
local function poll(ctx, now, selfData)
    local lib = (ctx and ctx.common) or ensureCommon()
    local raw = (list_indication and list_indication(INDICATOR_ID)) or ""
    local lights = lib.readArgs(LIGHT_ARGS)
    local digest = tostring(#raw) .. "|" .. raw .. "|" .. lib.encodeJsonValue(lights)

    ctx.sendIfChanged("main", digest, now, function()
        return {
            v = 1,
            module = "<id>",
            aircraft = selfData.Name,
            channel = "main",
            t = now,
            raw = raw,
            lights = lights,
        }
    end)
end

return {
    id = "<id>",
    init = init,
    matches = matches,
    poll = poll,
}
```

---

## Step 3 — Implement the Python Plugin (`aircraft/<id>/__init__.py` & `backend/module.py`)

### Core Contracts (`backend/aircraft_base.py`)

1. **`AircraftMetadata`** (returned by `module.metadata`):
   - `aircraft_id: str` — Must exactly match the folder name `<id>`.
   - `display_name: str` — Shown in the GUI dropdown and `/api/aircraft`.
   - `channels: tuple[str, ...]` — Logical seats or display feeds (e.g. `("pilot", "copilot")` or `("left", "right")`).
   - `default_channel: str` — Initial channel for new WebSocket clients.
   - `supported_modes: tuple[str, ...]` — Subset of `("none", "display_export", "game_patch")`. Always include `"none"`.
   - `frontend_dir: Path`, `frontend_entry: str = "index.html"` — Browser UI directory and entry file.
   - `data_dir: Path`, `lua_dir: Path` — Bundled data and Lua export folders.
   - `dcs_install_marker: Path | None` — Relative path inside DCS install root used to detect if this aircraft is installed.
   - `display_export: DisplayExportSpec | None` — Required if `"display_export"` is in `supported_modes`.
   - `game_patch: GamePatchSpec | None` — Required if `"game_patch"` is in `supported_modes`.
   - `mode_info: dict[str, dict[str, str]]` — Optional localized overrides for GUI text, keyed by `"en"` / `"zh"`. Supported keys: `"info_none"`, `"info_display"`, `"info_patch"`, `"err_no_dcs"`.

2. **`AircraftBackend`** (created by `module.create_backend(settings, send_cmd)`):
   - `start()` / `async stop()` — Optional lifecycle hooks for background tasks (e.g. pixel probing).
   - `subscribe(cb)` / `unsubscribe(cb)` — Listeners called with `(channel, state_dict)` on live updates.
   - `export_mode` property — Returns a short mode tag such as `"vanilla"`, `"display_export"`, or `"patched"`.
   - `handle_dcs_packet(payload, *, connected, dcs_aircraft)` — Handles one JSON datagram from DCS.
   - `get_channel_state(channel, *, connected, dcs_aircraft) -> dict` — Returns the latest JSON snapshot for a client.
   - `async handle_ws_message(channel, msg) -> tuple[str, dict | None]` — Handles browser commands; returns `(updated_channel, optional_direct_state_reply)`.
   - `refresh_saved_games(saved_games_dir)` — Called when the user changes their Saved Games folder or applies a mode.
   - `get_health_info() -> dict` — Extra diagnostics merged into `/api/health`.
   - Optional transport hooks: set `require_match = True` to ignore browser commands while DCS is offline or flying another aircraft; implement `release_client(connected: bool)` to release momentary cockpit controls still held by a closing WebSocket task; implement `set_selected(selected: bool)` to follow the launcher's active aircraft; implement `async stream_window(ws, connected)` to replace the default viewport stream with a custom window-capture feed.

   To send clickable cockpit actions back to DCS, invoke the injected callback:
   ```python
   send_cmd(device_id, cmd_id, value, count=1)  # count clamped to 1..15
   ```

3. **Data File Loading:**
   Always load JSON/static data files via `backend.config.resolve_aircraft_data_file("<id>", "my_file.json")`. This works in both source checkouts and PyInstaller `--onefile` executables, and lets users override files next to the exe.

For direct DX11 texture capture, see the [ReShade developer guide](RESHADE.md). It explains how to identify instrument textures and what still needs to be connected to the stream. The viewport rules below apply to the existing MonitorSetup path.

### MonitorSetup Rules (`DisplayExportSpec`)

`backend/dcs_manager.py` wraps **every** aircraft's viewport exports inside one shared outer envelope in `Config\MonitorSetup\<ActiveProfile>.lua`:

```lua
-- >>> DCS-GLASSPAD DISPLAY EXPORT START >>>
-- [dcs-glasspad:shadow-copy]            (present only for shadow-copied built-in presets)
-- [dcs-glasspad:vdd-mode]               (present only in Virtual Display mode)
-- [dcs-glasspad:vdd-rect:...]           (stores shared VDD geometry so sibling modules stay intact)
do
    if screen and screen.width and screen.height and screen.width >= 1920 and screen.height >= 1592 then
        Viewports = Viewports or {}
        Viewports.Center = { ... }
        GU_MAIN_VIEWPORT = Viewports.Center
        UIMainView = Viewports.Center
    end
end
-- >>> DCS-GLASSPAD MODULE:<id_1> START >>>
...
-- <<< DCS-GLASSPAD MODULE:<id_1> END <<<
-- >>> DCS-GLASSPAD MODULE:<id_2> START >>>
...
-- <<< DCS-GLASSPAD MODULE:<id_2> END <<<
-- <<< DCS-GLASSPAD DISPLAY EXPORT END <<<
```

Because of this design:
- Installing, updating, or removing your aircraft **never** deletes another aircraft's `MODULE:<other_id>` block.
- When the user switches between corner-overlay mode and Virtual Display mode, `dcs_manager.py` re-renders sibling registered modules to match the active mode.
- **Default layout (`render_lua=None`):** Declare `viewports=(ViewportDef(lua_name, channel, overlay_width=..., overlay_height=..., vdd_width=..., vdd_height=...), ...)`. `dcs_manager.py` automatically places them side-by-side at the bottom-right in overlay mode, or side-by-side inside the guarded Virtual Display strip in VDD mode.
- **Custom layout (`render_lua(ctx)`):** Only needed for non-row layouts. Your callback receives a `DisplayLayoutContext` and returns a `list[str]` of Lua lines. Rules:
  - Emit only sandbox-safe Lua (`Viewports`, `screen`, local variables, arithmetic — **no** `io`, `os`, `lfs`).
  - Do **not** overwrite `Viewports.Center`, `GU_MAIN_VIEWPORT`, or `UIMainView` (the shared envelope owns those).
  - Do **not** include the `MODULE:<id>` markers yourself (`dcs_manager.py` wraps your output automatically).
  - If `ctx.vdd_placement is not None`, wrap your assignments in `if screen and screen.width and screen.height and screen.width >= <req_w> and screen.height >= <req_h> then ... end` so DCS still launches cleanly if the Virtual Display is turned off.
- **Brightness (`tone_lift_lut`):** Leave `tone_lift_lut=None` for normal full-color MFDs/displays. Only supply a 256-byte LUT if DCS exports a dim monochrome indicator that needs lifting (see `CNI_TONE_LUT` in `aircraft/c130j/backend/module.py`).
- **Viewport naming:** Prefix your Lua viewport names with your aircraft ID in uppercase (e.g. `F16C_DED`, `FA18C_UFC`) so they never collide with another module's viewport variables in Lua's global MonitorSetup scope.

### Optional Game Patch Rules (`GamePatchSpec`)

Only define `game_patch` when IC-safe export (`none` / `display_export`) cannot expose critical state:
- Use module-scoped markers:
  - `start_marker = "-- >>> DCS-GLASSPAD MODULE:<id> PATCH START >>>"`
  - `end_marker = "-- <<< DCS-GLASSPAD MODULE:<id> PATCH END <<<"`
  - `no_eof_nl_tag = "-- [dcs-glasspad:<id>:no-eof-nl]"`
- Implement `validate_target(content: str) -> None` to verify the file contents before patching and raise `ValueError` if it does not match expectations.
- Ensure `lua_block` begins with `start_marker` and ends with `end_marker`, uses pure Lua 5.1, and is idempotent if loaded multiple times (`x = x or ...`).
- `dcs_manager.py` handles ISO-8859-1 byte-exact round-tripping (preserving missing trailing newlines) and Windows UAC elevation automatically—never write backup files into DCS's `Cockpit\Scripts\` folder.

### Minimal Python Template

`aircraft/<id>/__init__.py`:
```python
"""<Aircraft Display Name> module package for DCS GlassPad."""

from __future__ import annotations

from aircraft.<id>.backend.module import MyAircraftModule, get_module

__all__ = ["MyAircraftModule", "get_module"]
```

`aircraft/<id>/backend/__init__.py`:
```python
"""Backend implementation package for <Aircraft Display Name>."""
```

`aircraft/<id>/backend/module.py`:
```python
"""DCS GlassPad plugin for <Aircraft Display Name>."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from backend.aircraft_base import (
    AircraftBackend,
    AircraftMetadata,
    AircraftModule,
    DisplayExportSpec,
    SendDcsCommandFn,
    ViewportDef,
)
from backend.config import RuntimeSettings
from backend.protocol import parse_list_indication

AIRCRAFT_ID = "<id>"
_AIRCRAFT_ROOT = Path(__file__).resolve().parent.parent

METADATA = AircraftMetadata(
    aircraft_id=AIRCRAFT_ID,
    display_name="<Aircraft Display Name>",
    channels=("main",),
    default_channel="main",
    supported_modes=("none", "display_export"),
    frontend_dir=_AIRCRAFT_ROOT / "frontend",
    data_dir=_AIRCRAFT_ROOT / "data",
    lua_dir=_AIRCRAFT_ROOT / "lua",
    dcs_install_marker=Path("Mods") / "aircraft" / "<ModuleFolder>" / "Cockpit" / "Scripts" / "devices.lua",
    display_export=DisplayExportSpec(
        viewports=(
            ViewportDef(lua_name="<UPPER_ID>_MAIN", channel="main", overlay_width=160, overlay_height=120),
        ),
        tone_lift_lut=None,
    ),
)


class MyAircraftBackend(AircraftBackend):
    """Runtime telemetry and command handler for <Aircraft Display Name>."""

    def __init__(self, settings: RuntimeSettings, send_cmd: SendDcsCommandFn) -> None:
        self._settings = settings
        self._send_cmd = send_cmd
        self._subscribers: set[Callable[[str, dict[str, Any]], Any]] = set()
        self._latest_state: dict[str, dict[str, Any]] = {}

    def subscribe(self, callback: Callable[[str, dict[str, Any]], Any]) -> None:
        self._subscribers.add(callback)

    def unsubscribe(self, callback: Callable[[str, dict[str, Any]], Any]) -> None:
        self._subscribers.discard(callback)

    @property
    def export_mode(self) -> str:
        return "vanilla"

    def refresh_saved_games(self, saved_games_dir: Path | None) -> None:
        pass

    def get_health_info(self) -> dict[str, Any]:
        return {"export_mode": self.export_mode}

    def get_channel_state(self, channel: str, *, connected: bool, dcs_aircraft: str) -> dict[str, Any]:
        if channel in self._latest_state:
            return {**self._latest_state[channel], "connected": connected}
        return {
            "type": "state",
            "connected": connected,
            "aircraft": dcs_aircraft,
            "channel": channel,
            "elements": [],
        }

    def handle_dcs_packet(self, payload: dict[str, Any], *, connected: bool, dcs_aircraft: str) -> None:
        channel = str(payload.get("channel", "main"))
        elements = parse_list_indication(str(payload.get("raw", "")))
        state = {
            "type": "state",
            "connected": connected,
            "aircraft": dcs_aircraft,
            "channel": channel,
            "elements": [{"guid": e.guid, "text": e.text} for e in elements],
            "lights": payload.get("lights") or {},
        }
        self._latest_state[channel] = state
        for cb in list(self._subscribers):
            cb(channel, state)

    async def handle_ws_message(
        self,
        channel: str,
        msg: dict[str, Any],
    ) -> tuple[str, dict[str, Any] | None]:
        msg_type = msg.get("type")
        if msg_type == "select_channel":
            target = str(msg.get("channel", channel))
            if target in METADATA.channels:
                return target, self.get_channel_state(target, connected=True, dcs_aircraft="")
        elif msg_type == "cmd":
            self._send_cmd(int(msg["dev"]), int(msg["cmd"]), float(msg.get("val", 1.0)), 1)
        return channel, None


class MyAircraftModule(AircraftModule):
    """Registry plugin for <Aircraft Display Name>."""

    @property
    def metadata(self) -> AircraftMetadata:
        return METADATA

    def matches_dcs_aircraft(self, aircraft_name: str) -> bool:
        return aircraft_name == "MY_DCS_AIRCRAFT_NAME"

    def create_backend(self, settings: RuntimeSettings, send_cmd: SendDcsCommandFn) -> AircraftBackend:
        return MyAircraftBackend(settings, send_cmd)


def get_module() -> MyAircraftModule:
    """Factory invoked automatically by backend.registry."""
    return MyAircraftModule()
```

---

## Step 4 — Implement the Browser Frontend (`aircraft/<id>/frontend/`)

### URL Map Provided by the Server
- Page entry: `/aircraft/<id>/` (and `/` when `<id>` is the active default aircraft)
- Aircraft static files: `/aircraft/<id>/static/<file>`
- Shared static assets:
  - `/static/shared/base.css` (bundled offline fonts `B612 Mono`, `Barlow Condensed`, `Jost`, `DSEG7 Classic`, `Matrix Mono`, `DSEG14 Classic`, `Sixteen Mono`, base color/texture variables, `.hidden`)
  - `/static/shared/primitives.css` (shared primitive rules, Layer-3 `.gp-shell` / `.gp-topbar` / `.gp-stage`, Layer-2 `.gp-panel` / `.gp-plate`, `--gp-unit`, `--gp-elevation`, and `--gp-wear`)
  - `/static/shared/client.js` (exposes `window.GlassPad`)
  - `/static/shared/primitives.js` (ES module exposing `mount()`, `mountDefault()`, and `sync()`)
  - `/static/icons/...`, `/static/manifest.json`, `/favicon.ico`
- WebSockets:
  - Control/telemetry: `/aircraft/<id>/ws`
  - Live PNG viewport stream: `/aircraft/<id>/ws/stream`
- Single-frame snapshot: `/api/aircraft/<id>/viewport/<channel>.png`

### `window.GlassPad` API (`frontend/shared/client.js`)
- `GlassPad.getWsUrl(path)` — Converts a relative route path to `ws://` / `wss://` matching the page origin.
- `GlassPad.createSocket(path, { onOpen, onMessage, onClose, reconnectMs })` — Returns `{ connect, send, close, isOpen }` with auto-reconnect.
- `GlassPad.createLiveStream(path, canvasEl, { getChannel, onStatus, onFrameDrawn, onClose, reconnectMs })` — Returns `{ start, stop, selectChannel }` with binary PNG decoding (`createImageBitmap` + `Image` fallback) and frame backpressure.
- `GlassPad.reloadPage()` / `GlassPad.mountReloadButton(target?)` — Reloads the page with a cache-busting timestamp parameter (stripped on load to keep URLs clean) for tablet Home Screen PWAs. Loading `/static/shared/client.js` automatically inserts this circular-arrow button into `[data-gp-reload-slot]`, `.gp-topbar > .gp-top-actions` (creating `.gp-top-actions` if missing), or floating top-right inside `.gp-shell` when there is no top bar. It skips nested iframes and pages with `data-gp-no-reload` on `<body>`.
- For a primitive button use [`mountDefault`](UI_PRIMITIVES.md#connect-the-controls-to-an-aircraft). It reports `"down"` and `"up"`. The separate `GlassPad.bindMomentaryButtons` helper reports `"press"` and `"release"` for plain buttons. Using both on the same element can send duplicate commands.

### Panel Layout: Shared Layer-3 Stage, Grid/Flexbox & GP Units (Required)

Because cockpit panels mirror physical hardware, every panel **must** keep a fixed aspect ratio and scale **all** internal elements together uniformly. Whether opened on a 4:3 iPad, a 16:10 Android tablet, a wide 16:9 monitor, or a smaller split-screen window, the panel should look identical — just proportionally bigger or smaller, with no scrolling, wrapping, or clipping.

Always build on the shared 3-layer frontend library documented in [UI_PRIMITIVES.md](UI_PRIMITIVES.md) and [UI_PRIMITIVE_VISUALS.md](UI_PRIMITIVE_VISUALS.md) (see `aircraft/c130j/` as the live reference):

1. **Layer 3 — Shared Shell & Stage (`.gp-shell` + `.gp-topbar` + `.gp-stage`):** Wrap the page in `.gp-shell` (optionally with `.gp-topbar` for connection status, channel tabs, and action buttons) and place an empty `<main class="gp-stage">` below it. `panel.css` automatically handles full-viewport `100dvh`, safe-area insets, and fits the direct `.gp-panel` child at its declared `--gp-aspect` with zero custom viewport math.
2. **Layer 2 — Panels & Sub-Banks (`.gp-panel` / `.gp-panel.gp-plate`):** Declare `--gp-aspect: <w> / <h>;` and (optionally) `--gp-units: 1000;` on the outermost `.gp-panel`. Nested `.gp-panel.gp-plate` sub-banks automatically reset `aspect-ratio: auto` and inherit the same resolved `--gp-unit`. Keep intermediate row/column wrappers as plain `<div>`s (not `.gp-panel`).
3. **Layer 1 — Shared Primitives (`[data-gp-type="..."]`):** Arrange controls inside each bank using **CSS Grid and Flexbox** (avoid hardcoded `%` absolute coordinates). Use `--gp-bevel`, `--gp-elevation`, and `--gp-wear` tokens instead of writing custom shadows/bevels/textures, and **prefer static shadow-free SVGs** over CSS-drawn shapes or non-ASCII Unicode symbols (`▲`, `▼`, `◀`, `▶`).

### Single-Source-of-Truth Panel Studio Integration

Put your cockpit markup inside `<template id="...">` in `aircraft/<id>/frontend/index.html`, stamp it into `.gp-stage` from `app.js`, and point `aircraft/<id>/studio/pack.json` directly at it so the live page and Panel Studio never drift:

```json
{
  "name": "<Aircraft Display Name>",
  "kind": "aircraft",
  "stylesheets": [
    "/aircraft/<id>/static/styles.css"
  ],
  "templates": "/aircraft/<id>/static/index.html",
  "panels": [
    {
      "id": "main",
      "title": "<Aircraft Display Name>",
      "tabLabel": "MAIN",
      "template": "cockpit",
      "aspect": "1000 / 625"
    }
  ]
}
```

Keep `aircraft/<id>/frontend/styles.css` free of global `html`/`body` resets so it loads safely inside Panel Studio's isolated stage iframe.

### Minimal Frontend Template

The root [jsconfig.json](../jsconfig.json) includes new aircraft frontends automatically. Describe the WebSocket fields your code reads with JSDoc. For types used across scripts, follow the [C-130J declaration example](../aircraft/c130j/frontend/telemetry.d.ts) and use aircraft-specific type names to avoid collisions. Keep these declarations in your aircraft folder. Only load executable JavaScript in the page.

`aircraft/<id>/frontend/index.html`:
```html
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no, viewport-fit=cover" />
  <meta name="apple-mobile-web-app-capable" content="yes" />
  <title>DCS GlassPad — <Aircraft Display Name></title>
  <link rel="icon" type="image/svg+xml" href="/static/icons/logo.svg" />
  <link rel="manifest" href="/static/manifest.json" />
  <link rel="stylesheet" href="/static/shared/base.css" />
  <link rel="stylesheet" href="/static/shared/primitives.css" />
  <link rel="stylesheet" href="/aircraft/<id>/static/styles.css" />
</head>
<body>
  <div class="gp-shell">
    <header class="gp-topbar">
      <div class="gp-status-pill"><span class="gp-status-dot" id="conn-dot"></span><span id="status">CONNECTING</span></div>
      <div class="gp-channel-tabs"></div>
      <div class="gp-top-actions"></div>
    </header>
    <main class="gp-stage" id="cockpit-stage"></main>
  </div>

  <template id="cockpit">
    <div class="gp-panel gp-plate my-panel">
      <div class="gp-layered" data-gp-type="screen" data-gp-id="main-screen">
        <span class="gp-layer-content" id="display"></span>
      </div>
      <button type="button" class="gp-layered" data-gp-type="button" data-gp-id="btn-test" data-gp-state="up">
        <span class="gp-layer-bg"></span>
        <span class="gp-layer-face"></span>
        <span class="gp-layer-content"><span class="gp-layer-markings">TEST</span></span>
      </button>
    </div>
  </template>

  <script src="/static/shared/client.js"></script>
  <script type="module" src="/aircraft/<id>/static/app.js"></script>
</body>
</html>
```

`aircraft/<id>/frontend/styles.css`. Keep this file in both the page and the pack. If you split out skins later, load them in the same order in both places.

```css
/* The stage fits the plate. Grid tracks place the glass and the key. */
.my-panel {
  --gp-aspect: 1000 / 625;
  display: grid;
  grid-template-columns: 70% 18%;
  grid-template-rows: 80%;
  justify-content: space-evenly;
  align-content: center;
  align-items: center;
}
.my-panel > .gp-layered { width: 100%; height: 100%; }
.my-panel > [data-gp-type="button"] {
  height: 36%;
  --gp-cap-bg: #373b40;
  --gp-radius: calc(6 * var(--gp-unit));
}
.my-panel .gp-layer-markings {
  display: grid;
  place-items: center;
  color: white;
  font: bold 24cqmin var(--font-key-cond);
}
.my-panel #display {
  color: #9affaa;
  white-space: pre;
  font: 5cqh monospace;
}
```

`aircraft/<id>/frontend/app.js`. Replace the sample device and command with the values for your aircraft. This example renders text. For exported video, follow the [screen guide](UI_PRIMITIVE_VISUALS.md#primitive-5-screen).

```javascript
import {mount, mountDefault} from "/static/shared/primitives.js";

(() => {
  const stageEl = document.getElementById("cockpit-stage");
  const tplEl = document.getElementById("cockpit");
  if (!stageEl || !(tplEl instanceof HTMLTemplateElement)) {
    throw new Error("Missing #cockpit-stage or #cockpit template");
  }
  stageEl.append(tplEl.content.cloneNode(true));

  const statusEl = document.getElementById("status");
  const dot = document.getElementById("conn-dot");
  const displayEl = document.getElementById("display");
  const screen = stageEl.querySelector('[data-gp-id="main-screen"]');
  const testBtn = document.querySelector('[data-gp-id="btn-test"]');
  if (!statusEl || !dot || !displayEl || !(screen instanceof HTMLElement) || !(testBtn instanceof HTMLElement)) {
    throw new Error("Missing panel elements");
  }
  mount(screen);
  const activeChannel = "main";

  const socket = window.GlassPad.createSocket("/aircraft/<id>/ws", {
    onOpen: () => {
      statusEl.textContent = "WAITING FOR DCS";
      socket.send({ type: "select_channel", channel: activeChannel });
    },
    /** @param {{type: string, connected?: boolean, aircraft?: string, elements?: {text: string}[]}} msg Display update. */
    onMessage: (msg) => {
      if (msg.type !== "state") return;
      dot.classList.toggle("connected", Boolean(msg.connected));
      statusEl.textContent = msg.connected ? msg.aircraft || "LIVE" : "WAITING FOR DCS";
      displayEl.textContent = (msg.elements || []).map((e) => e.text).join("\n");
    },
    onClose: () => {
      dot.classList.remove("connected");
      statusEl.textContent = "OFFLINE";
    },
  });

  mountDefault(testBtn, (pos) => {
    socket.send({ type: "cmd", dev: 1, cmd: 3001, val: pos === "down" ? 1.0 : 0.0 });
  });

  socket.connect();
})();
```

---

## Step 5 — Packaging & Verification Checklist

### Release Packaging
`build.py` bundles all aircraft under `aircraft/` automatically, or a subset via repeatable flags:
```powershell
python build.py                      # Bundles all discovered aircraft
python build.py --aircraft <id>      # Bundles only <id>
```
Place developer-only scripts (schema builders, default recorders, standalone batch tools) inside `aircraft/<id>/tools/` so they are not bundled into the executable.

### Verification Checklist
Run the [frontend type check](DEVELOPMENT.md#frontend-type-checking) from the repository root with `tsc --project jsconfig.json` or the documented equivalent. Resolve all diagnostics, then test the panel in a browser.

Use the project's Python environment for the Python checks (never system default Python or conda `base`):

1. `python run_server.py --list-aircraft` prints `<id>\t<Display Name>` and exits `0`.
2. `python -m backend.app --aircraft unknown_id` exits non-zero and lists valid IDs including `<id>`.
3. Search core directories (`backend/`, `frontend/shared/`, `lua/`, `run_server.py`, `build.py`) for `<id>` — confirm zero functional hardcoding.
4. Start the server (in a test script outside the repo) and confirm:
   - `GET /aircraft/<id>/`, `/api/aircraft`, `/api/health`, `/static/shared/base.css`, `/static/shared/client.js`, and `/aircraft/<id>/static/...` return `200`.
   - WebSocket `/aircraft/<id>/ws` connects, receives initial state, and receives pushed state after a UDP packet with `"module": "<id>"` is sent to the bridge receive port.
5. Using a temporary `Saved Games` directory, confirm `dcs_manager`:
   - Installs `Scripts\dcs-glasspad\modules\<id>.lua` and updates `Export.lua`.
   - Writes MonitorSetup exports cleanly inside `-- >>> DCS-GLASSPAD MODULE:<id> START >>>` … `END <<<` without deleting sibling modules (such as `c130j`).
   - Parses back expected rectangles with `parse_monitor_setup_viewports()` in both overlay and VDD modes, and prunes VDD viewports when screen dimensions are smaller than the guard.
   - Removes **only** `<id>` on `uninstall_display_export(sg, aircraft_id="<id>")`.
   - If `game_patch` is defined, round-trips `apply_patch_direct()` + `remove_patch_direct()` byte-for-byte.
6. Confirm `lua/lib/common.lua` + `aircraft/<id>/lua/<id>.lua` load cleanly in Lua (e.g. via `lupa`), call `init(common)`, and verify `matches(...)` returns `true` for the target aircraft and `false` for unrelated aircraft.
7. Confirm `build.validate_inputs()` and `build.collect_hidden_imports(...)` include `<id>` and its Python submodules.
8. Resize the browser across multiple viewport aspect ratios (e.g. 4:3 iPad, 16:10 tablet, 16:9 desktop) and verify the panel keeps its exact fixed aspect ratio and scales all text, icons, gaps, and controls uniformly with no scrolling, clipping, or reflow.
