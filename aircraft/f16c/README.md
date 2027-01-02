# F-16C Block 50 — Volfrax

A community-contributed **F-16C Block 50** touch panel for DCS GlassPad. It turns a tablet or another browser into a supplementary set of F-16C cockpit controls while DCS is running.

**Created by Volfrax and ChatGPT (AI-assisted).**

> [!IMPORTANT]
> The stock launcher provides controls, telemetry and optional window capture. The [Volfrax companion source](https://github.com/Volfrax/dcs-glasspad/blob/volfrax/f16c-v43/DIRECT.md) adds the Windows direct reader and RWR sampling in missions that grant sensor export. This module alone never installs ReShade.

## Preview

All images below are **rendered previews using simulated telemetry and placeholder instrument images**, to show the panel layout and three of the available styles. They are not live-flight screenshots. In use, the MFD and EHSI glass is filled by DCS's display-export feed.

### Default classic panel

![Classic F-16C panel — main view](docs/preview/classic-main.png)

### Expand ICP / DED

Tap the bracket button in the lower-right corner of the ICP area (visible in the main view). It enlarges the ICP and DED together, exposes the four thumbwheels and auxiliary switches, and keeps RWR and fuel at the right. Tap the upper-right bracket button to return.

![Classic F-16C panel — expanded ICP and DED](docs/preview/classic-expanded-icp.png)

### Other styles

Tap the sliders in the top right of the RWR panel in the main view. All four finishes use shared GlassPad controls. Choose **Standard** for the default materials. **Volfrax** restores the classic finish. The choice is local to this browser and origin. It changes no DCS settings. A URL override such as `?style=standard` previews a skin without changing the saved choice.

| Upstream GlassPad palette — add `?style=glasspad` | No textures — add `?style=clean` |
|---|---|
| ![GlassPad-palette F-16C panel](docs/preview/glasspad-main.png) | ![Clean F-16C panel](docs/preview/clean-main.png) |

An expanded ICP preview in the GlassPad palette is also available at [glasspad-expanded-icp.png](docs/preview/glasspad-expanded-icp.png).

## What it does

- **Touch controls for the F-16C forward controls:** ICP/COMM/NAV keys and four-way Data Control Switch, both MFD bezels (20 OSB touch targets per side), warning/arm switches, RWR/EWS area, fuel panel and EHSI mode key.
- **Cockpit feedback in the browser:** DED text, switch positions, fuel readings/needles and a simplified RWR are drawn from DCS export data. MFD LEFT, MFD RIGHT and EHSI are shown as live video from DCS's own viewports.
- **Fixed-ratio, one-glance layout:** the canvas is always 1200 × 834 logical units (2400 × 1668 backing pixels) scaled uniformly to fit the browser. Buttons stay aligned with the drawn panel at any aspect ratio.
- **Four looks** include classic (default), standard via `?style=standard`, the cool palette via `?style=glasspad`, and clean via `?style=clean`.
- **Stock launcher:** it uses Saved Games export scripts and a dedicated MonitorSetup profile owned by `backend/dcs_manager.py`. It does not use ReShade, process injection or VDD, and never edits `Cockpit/Scripts` files.

### Shared controls and artwork

Every touch zone is mounted through GlassPad’s [primitive library](../../docs/UI_PRIMITIVES.md). The canvas retains the existing panel geometry, legends and instrument rendering. Shared buttons and rockers handle press and release. The switches use shared gestures with optimistic feedback, the ICP Dobber uses the shared spring-return `switch` with `data-gp-axis="4way"`, and all four thumbwheels use the bounded linear dial. Tap a switch label to select a specific position or swipe the shaft one detent. The two fuel keys send a latched selection. The bracket and double-tap gestures change the local view only.

All finishes mount the shared button, switch, rocker, linear dial, screen, radial gauge and fixed display primitives. Studio examples and the aircraft use the same [SVG layers](../../frontend/shared/assets/). The aircraft supplies the cockpit layout, panel markings, scales, DCS command mapping, video decoding and DED cell formatting. Canvas remains the media layer for instrument pixels, inverted DED glyphs and aircraft-specific graphics. See [control visuals](../../docs/UI_PRIMITIVE_VISUALS.md) for the layer conventions.


### Panel map and basic use

| Area | What it is for | How to use it |
|---|---|---|
| Top row | ROLL / PITCH and MASTER ARM / LASER ARM switches | Tap a detent label or drag vertically. A short flick advances one detent. Switches show the read-back position; the arm position is amber. |
| Top centre | DED (25 × 5 character display) | Tap the up/down DED arrows below the keypad, or the ICP keys. Unresolved fields show `!`; tiny/dynamic pages depend on the bundled page-position table. |
| Left and right | MFD LEFT and MFD RIGHT | Each has 20 OSB touch zones around the glass. Presses are momentary and turn grey while held. **Double-tap the glass** to enlarge that MFD; double-tap again to restore. |
| Centre | ICP keypad and Data Control Switch | Tap a key, or tap/flick the four-way switch (UP / DOWN / RTN / SEQ). For a flick, hold inside the centre, move in a cardinal direction and release. Moving away cancels. The bracket key opens the expanded ICP/DED view. |
| Centre, expanded | ICP thumbwheels, WX/FLIR, DRIFT C/O, GAIN and WARN RESET | Slide vertically on SYM, BRT, DEPR or CONT to turn; release to coast. Touch again to brake, or pause briefly before lifting for a precise stop. Tapping above or below the midpoint steps by 5%. The shared dial uses 2% per mouse wheel notch. Travel stops at both ends, on exit and on disconnect. Tap the DRIFT C/O or GAIN legends, or drag their levers; WARN RESET is momentary. DCS may not model every control's cockpit effect. |
| Bottom left | RWR (simplified) | Shows bearing-positioned contacts when DCS provides them. Each identified bearing consumes one matching symbol. Otherwise the panel uses `NO BRG` and never invents a direction. See [RWR limitations](#rwr-limitations). |
| Bottom centre | EHSI and `M` key | The EHSI glass is live display-export video. `M` sends the cockpit EHSI mode-button press/release. |
| Bottom right | Fuel total, needles and selector | Total fuel stays visible. Red `A/L` is the wide/long aft-left needle; white `F/R` is the narrow/short forward-right needle (fixed colours); `EXT WING` and `EXT CTR` operate the cockpit fuel selector. |

Buttons are resolved by **name** in `commands.py`; the browser cannot send arbitrary DCS device or command IDs. Momentary keys are released on disconnect, page hide, blur and pointer cancellation so a button does not stay stuck.

## Requirements

- Windows 10/11 x64 and DCS World with the F-16C module.
- Python 3.12 x64. Install the repository requirements, including the Windows-only `windows-capture==2.0.1` binding.
- For video, DCS must accept a window larger than the primary display and at least one edge of the primary must be unoccupied. If all four edges are occupied, controls and telemetry still work but MFD/EHSI video is unavailable.
- A modern browser with Canvas, WebSocket and hardware-accelerated image decoding. Chrome/Edge and iPad Safari are the intended targets; final iPad Safari validation is still pending.

## Running and enabling video

From the repository root:

```powershell
pip install -r requirements.txt
python run_server.py --aircraft f16c
```

1. **Close DCS.** In the launcher select **F-16C Block 50 - Volfrax** and first make sure DCS uses its normal single-screen `1camera` preset. The **Check displays** button shows the detected primary display and proposed export edge.
2. Choose **Display Export** and apply. GlassPad writes a separate `Config/MonitorSetup/glasspad_f16c.lua` profile and the `Scripts/dcs-glasspad/modules/f16c.lua` exporter, after saving the previous `width`, `height`, `fullScreen` and `multiMonitorSetup` values. Other aircraft profiles are untouched. Alternatively choose **None** for controls/DED only.
3. **Start GlassPad before DCS.** Start DCS and enter an F-16C single-player mission. The video path reads the DCS window with Windows Graphics Capture; bring DCS back into focus to fly.
4. On the same private LAN open `http://<PC-IP>:8130/aircraft/f16c/` (or `/` when F-16C is the active default). Append `?style=glasspad` or `?style=clean` to change the look.
5. To stop, close DCS first. Select **None** and apply to remove the dedicated profile and restore the four backed-up graphics options. Before applying another aircraft's display export, restore this F-16C profile first.

The browser is a trusted-LAN controller only. Do not port-forward it or expose it to the internet. Changing monitors? Close DCS, reopen GlassPad and check/apply display export again.

### Display capture

- `display.py` plans a free primary edge (right, left, below or above), with three tiles of `min(512, width/3, height/3)` pixels. The DCS window is resized to the combined canvas (for example 3040 × 1440 on a 2560 × 1440 primary) and the three exported squares sit just beyond the occupied desktop.
- `windows-capture` maps the DCS window and `display.py` copies **only** those three tiles. The full desktop is never sent to the browser. Frames travel over a separate pull-paced `/aircraft/f16c/ws/stream` WebSocket. The target comes from `[display_export] live_feed_fps` (1–60; upstream default 15, tested here at 30) and there is no backlog. Add `[display_export]` → `live_feed_fps = 30` to `config.ini` to use the tested setting.
- The image therefore has the display-export path's quality and timing, including possible black bezel/margins and capture latency.

## RWR limitations

The simplified scope checks TWS emitters, populated cockpit contact parameters and finally helmet indications. The helmet fallback plots a matching priority symbol in a diamond at a fixed radius. Its radius conveys no range or power. Additional helmet slots require a valid flag, a finite azimuth and their own matching symbol. The recorded F-16C session provided only one such bearing at a time. Multiple simultaneous helmet bearings have only been exercised with simulated inputs.

When bearings stay unavailable, the scope shows `NO BRG` after a short delay. No direction is inferred from list order.

### Optional direct capture for developers

The companion calls `Panel.use_textures(get_pid, driver)` before server startup. The driver supplies the catalog API, a reader, a transient error type and a PNG packer. The F-16 adapter in `texture.py` looks for the two MFDs and EHSI, checks compass marks and attempts to reacquire fresh resources after mission reloads. The browser requests one frame ahead and applies inset metadata in order. No second desktop is needed in this mode.

For the scope the companion samples matching font and indication draws at up to 6 Hz. It reads two local atlas signatures and passes draw records to `rwr.decode`. Four reticle marks establish the center. The decoder projects symbol offsets into the instrument plane. Radius is a display coordinate, never a measured range. The host supplies `Panel.rwr_frame = (monotonic_expiry, snapshot)`. Only matching exported labels consume bearings, including duplicate labels. Restricted feeds remain blank. Geometry requires visible draws and a compatible DCS build. Text draws are decoded cell by cell using the row-major character table in data/rwr.json. For example, cells 4 and 4 produce 11. The capture limit is four glyphs per draw. Unknown cells invalidate that label. Only exact matches with the cockpit export are shown. Circle and square identification and missile flash timing still need cockpit verification. The optional reader requires the [shared RWR provider](https://github.com/omltcat/dcs-glasspad/pull/6) and its matching native add-on. The stock launcher can run without either.

### Developer example

See [calibration](data/rwr.json), [adapter](rwr.py) and the [working host](https://github.com/Volfrax/dcs-glasspad/blob/volfrax/f16c-v43/gui42.py). With both branches present, use this pattern inside a mission worker with a connected viewer and fresh, permitted cockpit exports.

```python
import asyncio
import time
from aircraft.f16c import rwr

# Cache once per DCS installation.
selection = await asyncio.to_thread(rwr.profile, bin_dir)
# Schedule at most six times per second, with one request in flight.
started = time.monotonic()
snapshot, count = await asyncio.to_thread(rwr.capture, pid, selection)
if still_eligible(pid) and time.monotonic() - started < 0.35 and snapshot is not None:
    panel.rwr_frame = (started + 0.36, snapshot)
```

The host supplies the PID, DCS bin directory and eligibility check. Clear the frame on disconnect, mission change or provider failure. A complete reticle with no text is an empty snapshot and must clear previous symbols immediately. A missing or malformed frame returns None. Allow the previous frame to expire and back off if count is zero.

For a new aircraft follow the [discovery and replay guide](https://github.com/Volfrax/dcs-glasspad/blob/feat/shared-rwr/docs/RWR_CAPTURE.md). For this example use the local F-16C Cockpit/IndicationResources/RWR directory as the sheet root and data/rwr.json as the profile. Verify the two materials, six indices per quad, UV offset, matrix axes and four trailing reticle arms before mapping labels. Recalibrate every one of these for a different instrument. Angular placement uses atan2(x, -y). Outline centers are independent of label order. Never redistribute the source textures.

**CH** and **FL** show the visible chaff and flare quantities from CMDS indication 16 in all three layouts. Zero means depleted. Dashes mean missing or unreadable data. Update the F-16C Lua module along with the panel to receive these fields. Verify both counters against the cockpit after changing loadouts.

## Credits, assets and licence

- **Authors:** Volfrax and ChatGPT (AI-assisted design, implementation and review). Contributed under the repository's **AGPL-3.0** license.
- `frontend/hardware.png`: supplied and authorised by Volfrax for public redistribution with this contribution under AGPL-3.0 (confirmed before the PR was opened). The classic paint uses only unlabelled hardware shapes from it; no live aircraft values are taken from the reference image.
- Shared powder-coat/metal textures, fonts, plugin conventions and the C-130J reference module come from upstream DCS GlassPad. DED positions and F-16C command/argument mappings are derived from the locally installed DCS F-16C definitions; they can change with DCS versions.
- Screenshot files under `docs/preview/` are previews generated from this branch with simulated data; they are not DCS flight captures.

This module is not affiliated with or endorsed by Eagle Dynamics. See the repository [LICENSE](../../LICENSE). For the host-side additions and validation snapshot, see the pull request description and [docs/DEVELOPMENT.md](../../docs/DEVELOPMENT.md).
