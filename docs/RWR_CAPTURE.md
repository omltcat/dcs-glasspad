# RWR draw sampling for aircraft developers

Build the add-on with native/reshade/build.cmd using the same SDK as shared
capture. The optional Symbols-v1 map accompanies the ABI 5 instrument map.
Use one sampling worker per simulator PID. Run requests off the UI thread
and only for the active local aircraft. This module supplies draw data.
Aircraft adapters own symbol interpretation, visibility and calibration.

## Quick start

Porting a new cockpit can require substantial graphics and aircraft work.
The configurable preview handles a specific family of textured quad displays.
Budget time for material identification, vertex layout, calibration, symbol
mapping, alert timing and flight validation. Start with a local single-player
mission and use the [build instructions](RESHADE.md) from this branch.
Build and install the matching native producer with the simulator closed.
Use one add-on per process. The earlier V43 companion uses a different map.
Run these PowerShell commands from the checkout with Python 3.12.

    $game = (Get-Process DCS).Id
    python -m backend.rwr_preview discover --pid $game --frame all.json
    $config = "docs/rwr-example.json"
    python -m backend.rwr_preview discover --pid $game --config $config --frame narrow.json

Rows are sorted by hits and print width, height, DXGI format, indexed flag,
vertex/index count, instance count, shader slot and hits. JSON includes keys.
For a busy frame, copy the [sample configuration](rwr-example.json) and
set profile width and height. Start with multiple 1, indexed_only false and
max_vertices 2048. Filtered discovery applies those limits and single-instance
selection before the table fills. Narrow them as evidence accumulates.
Compare repeated powered and unpowered samples. A descriptor alone cannot
identify a sheet. For a dedicated screen use the [video catalog](RESHADE.md).

    $root = "E:/Program Files/Eagle Dynamics/DCS World/Mods/aircraft/F-16C/Cockpit/IndicationResources/RWR"
    python -m backend.rwr_preview capture --pid $game --config $config --root $root --frame frame.json
    python -m backend.rwr_preview preview --config $config --frame frame.json --svg scope.svg

Replace the example path with the local sheet directory. Capture accepts one
or two uncompressed 32-bit TGA files under sheets. It reads alpha locally,
compares GPU alpha signatures, then records matching draw geometry on a later
frame. Keep capture JSON private. Preview works offline. Use a fresh output
filename for each run since a failed preview leaves an earlier SVG in place.
An empty geometry list calls for checking the materials, format and filters.
A cached capture may contain geometry without material rows.

## Calibrate and draw

The example uses F-16-derived values. Capture preserves vertex bytes, index
order, topology and vertex shader slot zero. The CLI stores byte fields as hex.
For each six triangle-list indices, glyph() reads float2 UVs at uv_offset
bytes in each stride, averages the four corners and maps the result onto
grid columns and rows. Keys combine the role with zero-based row-major cells.
Map those keys to text or diamond, circle, square and caret in labels.
Unknown keys stay visible for calibration. Keep repeated labels as separate draws.

The axis_x, axis_y and translation arrays select zero-based float indices
in the first 16 little-endian floats of the constant buffer. project() solves
a two-axis least-squares fit using the first draw basis, subtracts the mean
of the last reference_count reticle positions and flips Y for SVG. The
reference_radius and tolerance checks use scope units after scale. The outer
ring is 100 units. Radius describes the displayed position, not physical range.
Preserve each frame's individual overlay positions and blank phases. A failed
reference check invalidates the frame. Never transfer stale coordinates to
a new mission. For a new layout replace glyph() or project() in the aircraft
adapter. The SVG is an offline diagnostic. For live use send validated points
through the aircraft state channel and draw them in a shared screen layer.

## Discover the draw path

From a Windows backend worker with the simulator PID, call:

    from backend.rwr import Profile, alpha_signature, sample

    report = sample(pid)
    for row in report["candidates"]:
        print(row)

Compare samples with the instrument powered on and off. Discovery counts
pixel shader bindings in slots 0 through 15 over one immediate-context
frame. Each row records source width, height, DXGI format, indexed flag,
vertex or index count, instances, slot and hits. A hit represents a binding,
not an emitter. Check dropped counts before interpreting an empty result.
The first 256 distinct descriptors fit. The guard stops after 40,000 draws.

## Match a local material

Read the installed aircraft material locally. Pass one alpha byte per pixel
in top-down order. For example, given the alpha plane of a 512 by 512 sheet:

    signature = alpha_signature(alpha, 512, 512)
    profile = Profile((("text", signature),), 512, 512,
                      max_vertices=24, multiple=6, indexed_only=True)
    frame = sample(pid, profile)
    for draw in frame["geometry"]:
        decode(draw["sheet"], draw["vertices"], draw["stride"],
               draw["order"], draw["topology"], draw["constants"])

Provide decode in the aircraft adapter. Interpret vertices using the verified
layout and index order. Constants hold up to 128 bytes of VS slot zero.
Validate against multiple known cockpit bearings and flashing states before
publishing labels. Discard ambiguous matches and clear state on mission change.
Keep one profile active to reuse the material cache. A failed lookup backs off
for four seconds. Schedule low-rate requests with at most one outstanding.

## Coverage

One pass accepts up to two same-size sheets. Use separate passes for different
dimensions. The geometry path supports single-instance immediate draws using
static single-slice RGBA8 or BGRA8 sheets. It samples a normalized 256 by 256
alpha grid and compares 64 cell means in both vertical orientations.
Limits per request are 30 candidate sheets and 64 geometry records, each
bounded to 32 KiB of vertices and 4 KiB of indices. Sparse indices beyond
the copied range are rejected. Deferred draws, procedural lines and other
formats require additional validation or another adapter. The Hornet remains
unverified. The module has no automatic aircraft registration.

## Porting checklist

1. Capture several powered and unpowered frames in a local test mission.
   Compare descriptor keys across frames and verify that the capture budget
   was not exhausted before making negative claims.
2. Confirm the candidate sheet and its GPU format. If the game uses a
   compressed sheet or deferred context, extend the shared reader first.
3. Add the aircraft profile and decoder in the aircraft module. Keep DCS
   names, coordinate transforms and symbol meanings out of the shared layer.
4. Compare several live targets against cockpit positions across mission
   reloads and zoom or view changes before enabling the adapter by default.

The shared discovery path ran in a local Hornet session. All three requests
filled the descriptor table, including 512 by 512 DXGI format 77 (BC3)
textures. Their association with the RWR is unconfirmed. The current shared
geometry reader cannot match BC3 alpha, and no Hornet decoder is supplied.
The independent DX11 test verified discovery and geometry for a rectangular
RGBA8 sheet with a non-indexed draw.

## Live integration

Use the same calibration for replay and live frames. Pass the geometry from
`sample(pid, profile)` directly to `backend.rwr_geometry.project(draws, cfg)`.
It accepts raw buffers and the preview tool's hex records. Each returned key
and x/y pair corresponds to one input draw in order, excluding the trailing
reference marks. Positive y points down. Use `quad_centers(draw, cfg)` for
nonuniform atlas regions. Set `opposite_tolerance` in scope units only for
reticles with opposing arms. Reject incomplete samples when `skipped` is
nonzero or `recorded` differs from the geometry length. Check `instances`
before assigning one position per draw.

The [F-16C adapter](https://github.com/Volfrax/dcs-glasspad/blob/feat/f16c-volfrax/aircraft/f16c/rwr.py)
shows how to cache a profile, match repeated labels and preserve blinking.
See the [combined host](https://github.com/Volfrax/dcs-glasspad/blob/volfrax/f16c-v43/gui42.py)
for scheduling and expiration.
