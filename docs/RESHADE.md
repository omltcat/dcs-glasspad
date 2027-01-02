# ReShade capture for aircraft developers

Use this guide to connect an instrument that DCS already renders into a DX11 texture to a GlassPad panel. The shared service discovers the game process, requests textures and returns independent BGRA images for up to eight channels. Your aircraft module identifies each display, checks its contents and routes it to the panel.

**Integration status.** The native add-on, Python service and installer are available. Existing aircraft still use their current video source. The installer cannot identify a display. Declare each direct channel in `AircraftMetadata.reshade`. [Stream integration](#stream-integration) shows how to reuse the viewport WebSocket and snapshot routes.

For layered symbols, see [RWR discovery, capture and drawing](RWR_CAPTURE.md).

## How a frame reaches GlassPad

1. **Discover.** ReShade loads `GlassPad.addon64` inside the DX11 host. In `native/reshade/capture.cpp`, `viewCreated` assigns each eligible render-target view a temporary ID. While a reader is active, `bound` records how often and in what order immediate and deferred contexts bind each view.
2. **Select.** The shared `capture` service in `backend/reshade.py` looks up `DCS.exe`, opens `Local\GlassPad-DX11-v5-<pid>` and polls the catalog on a single worker. Each subscription selects a view independently. Changing one selection increments only that slot's request generation.
3. **Copy.** For a dedicated target, the producer queues a GPU copy at Present. For a pooled target, the adapter can request an earlier copy at unbind. Each slot owns three reusable staging entries. Multisampled textures are resolved before readback.
4. **Publish.** At a later Present, `consume` takes the newest ready copy without waiting for the GPU. It removes row padding and converts supported DXGI formats to top-down BGRA8. Each slot has a separate sequence counter, generation, timestamp, status and dimensions.
5. **Validate.** The reader rejects overlapping writes and superseded requests. The aircraft checks each new image. The latest accepted image is shared across viewers. A stale, missing or rejected instrument leaves its peers running.

This preserves video and symbols already drawn by DCS. It requires no MonitorSetup viewport, desktop crop or virtual display. An instrument drawn only into the final cockpit scene may have no separate target. A rectangular atlas needs an aircraft-specific crop after capture.

## Prepare a development build

Use Windows x64, the project Python environment, Visual Studio C++ x64 tools and the Windows SDK. Set the include directory to the folder containing `reshade.hpp` from the [ReShade 6.9.1 SDK](https://github.com/crosire/reshade/tree/v6.9.1/include). Run from the repository root in Command Prompt.

~~~bat
python -m pip install -r requirements.txt
set "RESHADE_SDK_INCLUDE=C:\path\to\reshade\include"
native\reshade\build.cmd
python -m unittest native.reshade.test_install native.reshade.test_reader
~~~

The build produces `assets/reshade/GlassPad.addon64`. For clean installations, supply the unmodified **x64 full add-on** runtime from [ReShade](https://reshade.me/) as `assets/reshade/dxgi.dll`. The bundled 6.9.1 runtime must match SHA-256 `df86e94e6ed75c8cc19866a33064ca6467e6122f8bcdb595f8d234241540852b`.

For a development session, close DCS and use the GlassPad GUI's capture controls. Replace any earlier GlassPad add-on through removal and installation. The v5 reader and add-on must be upgraded together. DCS can start before GlassPad.

## Port an aircraft

### 1. Inspect the catalog

Start a local flight and get the DCS process ID from Task Manager. Use this diagnostic in a Python shell at the repository root with the normal capture worker stopped. One process mapping has one request writer. The first poll wakes the producer, so the first catalog can be empty.

~~~python
from time import monotonic, sleep
from backend.reshade import Reader

def inspect_targets(pid, seconds=2):
    """Print live view metadata from one local DX11 host for a bounded interval."""
    with Reader(pid) as reader:
        end = monotonic() + seconds
        while monotonic() < end:
            for row in reader.catalog() or ():
                print(row)
            sleep(0.25)
~~~

Call `inspect_targets(pid)` with the numeric PID. The selector receives the same `Candidate` records.

| Field | Meaning | Use when matching |
| --- | --- | --- |
| `id` | Lifetime of a render-target view | Re-resolve on recreation. Never save this ID as the aircraft profile. |
| `width`, `height` | Independent dimensions in pixels | Compare across display resolution settings. |
| `format`, `samples` | Numeric DXGI format and MSAA sample count | Check `supported` in C++ and test each MSAA setting. |
| `age` | Active presents since the last bind | Measure the instrument's refresh cadence before choosing a cutoff. |
| `first_bind`, `last_bind` | One-based positions among eligible view binds in the last active frame | Compare repeated flights. Render order can vary across frames. |
| `binds` | Bind count for this view in that frame | Repeated binds can indicate multiple rendering passes. |
| `name` | Optional DX11 debug label | Labels can be empty or non-unique. |
| `slice` | Absolute array layer | Each slice exposed by an RTV has its own ID. Plain textures use zero. |
| `deferred` | Last recorded bind used a deferred context (1) or immediate context (0) | Observe across frames before selecting an occurrence. |

The catalog holds up to 128 rows. Selected views stay visible until destruction or reset, even if the display does not redraw. Other views age out after 180 active presents. The producer accepts 2D and 2D array render targets with dimensions from 16 to 4096 pixels, mip level zero and at most 16 samples. A large atlas is read at full size. A 4096 square image uses 64 MiB per BGRA frame, so validate bandwidth and rendering cost before enabling a large target.

### 2. Establish identity and timing

Change one cockpit page at a time. Compare candidate pixels against the cockpit while the other displays remain fixed. Then swap pages and repeat after a mission reload. A page change can leave all metadata unchanged.

For local inspection, temporarily select one live ID, examine `image.png()` and keep the output out of the live panel. For unnamed targets of equal size, combine observed binding patterns with stable visual evidence. If identity remains ambiguous, return `None` for that channel. Neither the sorted IDs nor a single frame's bind order establishes identity.

| Selector result | When the copy is queued |
| --- | --- |
| `row.id` or `Target(row.id)` | At Present, for a texture that retains the desired pixels until frame end. |
| `Target(row.id, bind=1)` | When the view leaves the render-target set after its first bind in a frame. Use this if a later pass reuses the texture. |
| `Target(row.id, bind=2)` | After the second bind of **that view**. The value is an occurrence number, independent of `first_bind` and `last_bind`. |
| `None` | Release this slot's selection and clear its cached image. |

On the immediate context a retained view is copied at Present. For deferred contexts the producer records a copy on the originating context at unbind, or at command list close for bind zero and retained views. It associates that staging copy with the finished list and only queues it for publication when the list executes. Readback runs on the immediate context at a later Present. Bind numbers describe recording order. Concurrent recorders may execute in a different order. Validate the pixels instead of relying on ordinals alone. A clear before any observed unbind can still destroy the desired image. Deferred-context draws, multiple swapchains and aircraft-specific reuse patterns need separate validation.

### 3. Implement the adapter

Put the callbacks in `aircraft/<id>/`. Subscribe once per instrument when the module activates and close each subscription when it stops. This example expects a **synthetic DX11 host** with two 512 × 512 views labeled `Left` and `Right`. Their upper-left markers are red and green respectively. Replace these fixture rules with the evidence from step 2.

~~~python
from contextlib import ExitStack
from time import monotonic, sleep
from backend.reshade import capture

def subscribe_display(service, label, color):
    """Subscribe to one fixture display, rejecting ambiguous names and wrong pixels."""
    def select(rows):
        matches = [r for r in rows if r.name == label and r.age < 5
                   and (r.width, r.height) == (512, 512)]
        return matches[0].id if len(matches) == 1 else None

    def validate(image):
        offset = (8 * image.width + 8) * 4
        bgr = image.bgra[offset:offset + 3]
        return bgr[color] > 100 and bgr[color] == max(bgr)

    return service.subscribe(select, validate)

def sample_displays(service=capture, seconds=3):
    """Return the first accepted PNG from each available channel within a deadline."""
    with ExitStack() as stack:
        channels = {
            "left": stack.enter_context(subscribe_display(service, "Left", 2)),
            "right": stack.enter_context(subscribe_display(service, "Right", 1)),
        }
        result = {}
        end = monotonic() + seconds
        while monotonic() < end and len(result) < len(channels):
            for name, subscription in channels.items():
                status, image = subscription.latest()
                if status == "ready" and name not in result:
                    result[name] = image.png()
            sleep(1 / 30)
        return result
~~~

For a standalone host, put the runtime and add-on beside its executable in an isolated directory. Import `CaptureService` from `backend.reshade` and call `sample_displays(CaptureService(find_pid=lambda: pid))` with its PID. Create the right view first to check ordering. Expect PNGs keyed by `left` and `right`. Omit the right view and the example should still return `left`. In GlassPad use the shared `capture` instance. It starts with the first subscription, rechecks the PID every 400 ms and stops after the last subscription closes.

### Recover after a mission reload

DCS can recreate some render targets while keeping the same process and other views alive. An ID from the previous mission can disappear even when the shared mapping is healthy. Resolve each instrument against the current catalog and keep any reference display on its own subscription.

Use `subscribe_candidates` when several views are plausible and the aircraft can validate their pixels. For the fixture above, this example deliberately offers both displays to the left channel and distinguishes them by the red marker.

~~~python
def possible_displays(rows):
    return [row.id for row in rows
            if row.name in {"Left", "Right"} and row.age < 5
            and (row.width, row.height) == (512, 512)]

def left_marker(image):
    offset = (8 * image.width + 8) * 4
    blue, green, red = image.bgra[offset:offset + 3]
    return red > 100 and red > max(blue, green)

with capture.subscribe_candidates(possible_displays, left_marker) as left:
    # In the application, keep the subscription open for the channel lifetime.
    status, image = left.latest()
~~~

The callback supplies IDs or `Target` objects in preference order. Only one slot is used. The worker keeps the selected view across catalog reordering, drops vanished IDs and tries the next candidate on failed validation, missing, stale or unsupported data, or a waiting timeout of at least 800 ms for timed subscriptions. After all candidates fail it releases the slot for one poll before retrying. A producer disconnect resets probe history. Other subscriptions continue independently.

The validator runs on every new image. A real aircraft adapter needs evidence that distinguishes its displays, even after a page swap. A common resolution or a nonempty image alone is insufficient. If the only reliable evidence is a matching high-resolution reference, compare against a fresh reference and reject ambiguous matches. Keep expensive comparisons off the polling thread. Test by reloading a mission without exiting DCS and checking both sides against the cockpit.

### Stream integration

Declare the binding in the aircraft module. For the fixture above, add the following mapping to the existing `AircraftMetadata` constructor as `reshade=direct_channels`. Include `left` in `channels` and leave any MonitorSetup channels out of the mapping.

~~~python
from backend.aircraft_base import ReShadeChannel

def left_candidates(rows):
    return [r.id for r in rows if r.name == "Left" and r.slice == 0
            and (r.width, r.height) == (512, 512)]

def red_marker(image):
    blue, green, red = image.bgra[:3]
    return red > 100 and red > max(blue, green)

direct_channels = {"left": ReShadeChannel(left_candidates, red_marker, stale_ms=1500)}
~~~

Enable live video. Connect one `GlassPad.createLiveStream` per displayed channel at `/aircraft/<id>/ws/stream`. The streamer shares one subscription across viewers of the same channel, sends changed PNGs and scopes status notifications to that channel. Closing the last viewer releases the slot. Snapshots reuse an active subscription or briefly request one. Unmapped channels retain the existing MonitorSetup path. A failed direct binding never falls back to desktop pixels.

The default `stale_ms=350` suits fast MFDs. Choose a longer positive integer for a slow instrument. For a display that only repaints on input, set `stale_ms=None` on the binding or on `subscribe` / `subscribe_candidates`. This disables time-based expiry and probe rotation. Avoid an age cutoff in the selector for these displays. A static image can remain visible until the view disappears, the producer disconnects, validation fails or the subscription closes. A wrong candidate that never draws can wait indefinitely.

`Image.bgra` holds `width * height * 4` bytes. The PNG encoder ignores alpha. For a module-specific tone curve, pass these bytes to `encode_bgra_to_png` with `tone_lut`. Float intensity is clipped to the display range in C++. Raw HDR samples are unavailable.

## Diagnose a missing image

| `latest()` status | What to inspect |
| --- | --- |
| `offline` | Process, Windows session, add-on load and ABI version. The worker retries attachment. |
| `waiting` or `missing` | Check the selector against current rows. A constantly changing selection prevents readback. |
| `unsupported` or `failed` | Check the DXGI format, MSAA resolve support and resource allocation. |
| `stale` | Frame age exceeded the channel timeout. Check the selected bind occurrence and display power. |
| `rejected` or `error` | Compare the marker checks with actual pixels and inspect callback exceptions in the log. |

The producer idles after 1.5 seconds without a reader heartbeat. It schedules up to 45 copies per second per slot. The mapping reserves eight 64 MiB address ranges plus a 16 KiB header. Pixel pages are committed on demand up to each slot's largest image size. For example, a 640 × 160 image needs 400 KiB before page rounding. GPU staging resources are additional.

## Verification and distribution

Test rectangular targets, alternate-frame rendering, equal-sized views, a missing instrument, recovery and process restart. Rebind a target and clear it before Present to compare copy timings. For each aircraft, record DCS version, page swaps, mission reload, seat changes, late attachment, resolution and MSAA. Synthetic tests cover the transport only. Multiplayer compatibility remains unverified.

Use `python build.py` with the normal release prerequisites. An add-on-only package requires an installed host. The packager includes the optional runtime only when the add-on is present and copies this guide and `LICENSE-ReShade.md` into the release. Keep binaries out of source control.

Installation belongs to `backend/dcs_manager.py` and `backend/reshade_manager.py`. Aircraft code must never edit the game directory. Verify these cases when changing the installer.

| Case | Expected behavior |
| --- | --- |
| Both `bin` and `bin-mt` contain DCS | The GUI asks which directory to use. Removal considers directories with a receipt. |
| Clean installation | Create `GlassPad.install.json`, the add-on, a minimal `ReShade.ini` if absent and the bundled runtime. |
| Existing `dxgi.dll` or `d3d11.dll` | Reuse the known build. For other identified x64 ReShade versions, show a compatibility warning before adding only the add-on and receipt. Product metadata cannot guarantee full add-on support. Respect a valid local `[ADDON] AddonPath`. |
| Access denied | Request UAC once. The child reconstructs the operation and compares it with the approved plan before writing. |
| Removal with unchanged, exclusively owned files | Remove the recorded components and receipt. Aircraft uninstall and export mode changes leave this shared installation alone. |
| Existing host, changed settings, extra presets, shaders or add-ons | Retain shared files. Remove only the unchanged GlassPad add-on and receipt. |
| Unknown wrapper, conflicting files, invalid receipt or replaced add-on | Stop for inspection and preserve the conflicting files. |
