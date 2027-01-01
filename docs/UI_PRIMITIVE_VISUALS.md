# Authoring Layered Primitive Visuals

[Build your first panel](UI_GETTING_STARTED.md) · [Choose a control](UI_GETTING_STARTED.md#choose-by-what-the-pilot-does) · [Panel Studio](../panel_studio/README.md)

This guide explains how to skin DCS GlassPad's standardized cockpit **primitives** (interactive inputs, non-interactive outputs, and passive artwork) using the shared stylesheets in `frontend/shared/primitives/`. For the DOM event and JavaScript mounting contract, see [UI_PRIMITIVES.md](UI_PRIMITIVES.md).

[Run the Panel Studio server](../panel_studio/README.md) to preview the specimens on a desktop or tablet. The JavaScript examples use native modules and need HTTP.

---

See [stationary panel markings](#stationary-panel-markings) for titles, position labels and lines.

## What to configure in the shared library

**Start with the matching [Studio example](../aircraft/_examples/studio/panels.html) and its [skin](../aircraft/_examples/frontend/skins/).** Keep the shared layer structure. Change the settings on the control root first. The aircraft supplies the layout, artwork, legends and DCS data. Leave the effects and movement listed below to GlassPad.

| What you want to change | Configure in GlassPad | What the aircraft supplies |
| --- | --- | --- |
| [Page and top bar](../frontend/shared/primitives/panel.css) | `.gp-shell` handles safe areas. `--gp-stage-pad` controls stage padding (default `4px`). `--gp-status-ok` sets the connected dot and active channel text color (default `#34e058`). `client.js` automatically adds the top-right reload button; use `.gp-util-btn.gp-icon-btn` for any extra compact top-bar SVG icon buttons. | Status text, channel names and when to toggle `.connected` and `.active` |
| [Panel fit and finish](#panel-gp-units) | `.gp-stage` fits `.gp-panel` using `--gp-aspect`. Add `.gp-plate` for the rim and texture. Set `--gp-panel-bg`, `--gp-panel-texture` and `--gp-panel-tex-size`. | Panel proportions, Grid or Flexbox tracks, gaps and sizes |
| [Button](#primitive-1-button) | `--gp-cap-bg`, `--gp-socket-bg`, `--gp-radius` and `--gp-bevel` set the finish. `--gp-press-dx`, `--gp-press-dy`, `--gp-press-scale` and `--gp-press-filter` control the press. | Legend, cap dimensions and optional pressed artwork |
| [Rocker](#primitive-2-rocker) | Use one face or two halves. Set `data-gp-axis`, `--gp-tilt`, `--gp-press-shadow` and `--gp-shadow-feather`. Shared CSS tilts the face and markings together. | Shape, orientation and end labels |
| [Toggle switch](#primitive-3-switch) | Set `data-gp-axis` and `data-gp-center`. GlassPad picks the `data-gp-position` image and builds the shaft shadow using `--gp-shaft-elevation`, `--gp-shaft-radius` and `--gp-shaft-light-x`. | Shadow-free base and lever artwork for each position |
| [Button light or lamp](#primitive-4-lamp) | Use `.gp-layer-illuminated.gp-lit` with `--gp-light-bg`, `--gp-light-color`, `--gp-text-glow`, `--gp-shape-glow` and `--gp-outer-glow`. | Lit symbol or text and reported brightness |
| [Selector and scale](#stationary-panel-markings) | Set `data-gp-count`, `data-gp-stops` or an evenly spaced span or sweep. The library moves `.gp-layer-dynamic` and aligns linked `.gp-strip` labels and connectors. | Detent order, track, grip, label text and spacing |
| [Encoder](#encoder-feedback) | `--gp-click-degrees` sets the angle per click. `--gp-click-travel` sets drum travel per click. `--gp-drum-period` sets repeat length independently. | Grip or tread artwork and signed click mapping |
| [Dial](#dial-artwork) | For bounded dials set `data-gp-min` and `data-gp-max`. Use `--gp-dial-start` and `--gp-dial-sweep` for rotary travel or `--gp-surface-travel` and `--gp-dial-margin` for a linear strip. For [relative dials](UI_PRIMITIVES.md#endless-relative-dials) set `--gp-dial-scale` and `--gp-dial-notch`. | Physical range, artwork and reported value |
| [Fixed display](#primitive-6-fixed_display) | Set `data-gp-length`, `data-gp-format`, `data-gp-decimals` and `data-gp-decimal-mode`. Use `--gp-display-font`, `--gp-cell-width` and `--gp-divider-width` for the windows. GlassPad builds the cells and places the decimal. | Reading, font choice, dimensions and permanent markings |
| [Screen](#primitive-5-screen) | `--gp-screen-fit` controls media fitting. Use `--gp-media-filter`, `--gp-content-blend` and `--gp-overlay-blend` on the shared stack. | Frames, page content, bezel and overlay artwork |
| [Stationary plate or decal](#static-artwork) | Use `static_artwork` for a passive layer. A solid `.gp-layer-bg` accepts `--gp-cap-bg` and `--gp-bevel`. | SVGs, typography and placement |

**Depth and wear.** Use [elevation](#universal-elevation---gp-elevation) for caps, plates and switch bases. For a grip with transparent corners use [silhouette lighting](#optional-silhouette-lighting) on its stationary wrapper. Use [weathering](#universal-weathering---gp-wear) on supported surfaces. Keep cast shadows, bevels and scratches out of the SVG. `--gp-bevel`, `--gp-elevation` and `--gp-wear` are unitless and do not inherit. Set them on the actual control. `--gp-radius` takes a length or percentage.

**State and motion.** Use the [mounting API](UI_PRIMITIVES.md#start-with-the-default-behavior) once per root. Send commands from its callbacks and apply [reported state](UI_PRIMITIVES.md#rendering) through the returned handle. Leave transforms, pointer capture, spring return, coasting and brightness fades to the shared control. For example, to make a button sink farther, increase `--gp-press-dy`. Moving the button root would also move its socket and hit area.

## Primitive Catalog

The table describes visual support. See [runtime fields](UI_PRIMITIVES.md#rendering) for the state each control accepts. Look up the matching `data-gp-type` in [example markup](../aircraft/_examples/studio/panels.html) and compare its [skin](../aircraft/_examples/frontend/skins/) in [Panel Studio](../panel_studio/README.md).

| Category | Primitive (`data-gp-type`) | Status | Shared Stylesheet |
| :--- | :--- | :--- | :--- |
| **Input** | [`button`](#primitive-1-button) | Specified | [`button.css`](../frontend/shared/primitives/button.css) |
| **Input** | [`rocker`](#primitive-2-rocker) | Specified | [`rocker.css`](../frontend/shared/primitives/rocker.css) |
| **Input** | [`switch`](#primitive-3-switch) | 2-way, 3-way, and 4-way | [`switch.css`](../frontend/shared/primitives/switch.css) |
| **Input** | [`selector`](#selectors-encoders-and-dials) | Rotary and linear | [`selector.css`](../frontend/shared/primitives/selector.css) |
| **Input** | [`encoder`](#encoder-feedback) | Rotary and linear | [`encoder.css`](../frontend/shared/primitives/encoder.css) |
| **Input** | [`dial`](#dial-artwork) | Rotary and linear examples | [`dial.css`](../frontend/shared/primitives/dial.css) |
| **Output** *(non-interactive)* | [`lamp`](#primitive-4-lamp) | Implemented | [`illumination.css`](../frontend/shared/primitives/illumination.css) |
| **Output** *(non-interactive)* | `indicator` | Planned | Pending |
| **Output** *(non-interactive)* | [`fixed_display`](#primitive-6-fixed_display) | Implemented | [`fixed_display.css`](../frontend/shared/primitives/fixed_display.css) |
| **Output** *(non-interactive)* | [`screen`](#primitive-5-screen) | Implemented | [`screen.css`](../frontend/shared/primitives/screen.css) |
| **Output** *(non-interactive)* | `gauge_radial` | Runtime only | Pending |
| **Output** *(non-interactive)* | `gauge_linear` | Runtime only | Pending |
| **Passive** | [`static_artwork`](#static-artwork) | Identification plate | [`base.css`](../frontend/shared/primitives/base.css) |

---

## How the Shared Framework Works

Load [primitives.css](../frontend/shared/primitives.css) after [base.css](../frontend/shared/base.css). It imports the control skins above and these shared rules.

- [Panel layout](../frontend/shared/primitives/panel.css) fits the panel and establishes GP units. [Layer positioning](../frontend/shared/primitives/base.css) sizes artwork and controls hit testing.
- [Elevation](../frontend/shared/primitives/elevation.css) gives plates, caps and sockets depth. Use [silhouette lighting](#optional-silhouette-lighting) on irregular parts such as a rotating grip.
- [Weathering](../frontend/shared/primitives/weathering.css) follows supported surfaces. [Illumination](../frontend/shared/primitives/illumination.css) lights lenses and legends. [Markings](../frontend/shared/primitives/markings.css) place stationary labels around a control.

Finish the markup and load the skin before mounting each root once. [Mounting](../frontend/shared/primitives.js) prepares markings, switch shadows, lighting and wear. Keep generated elements out of your template.

---

## Core Visual Conventions

1. **A layer can contain one or more standalone SVG files.**
   For a single image, put the layer class and `gp-svg-layer` on the same `<img>`. To stack images, put the layer class on a positioned wrapper and give each image `gp-svg-layer`. Keep the wrapper where the primitive expects that layer. For example, these two images move together inside a button's `gp-layer-content`.

   ```html
   <span class="gp-layer-markings">
     <img class="gp-svg-layer" src="border.svg" alt="" draggable="false">
     <img class="gp-svg-layer" src="legend.svg" alt="" draggable="false">
   </span>
   ```

   Use the same full-control `viewBox` in both files so the artwork lines up. [Shared CSS](../frontend/shared/primitives/base.css) sizes each image to fill its positioned container and lets pointer events pass through. Later images paint on top by default. Transforms, opacity and filters on the wrapper affect the group. Separate images do not automatically receive independent lighting.

   Use this pattern for artwork you supply. The fixed display generates its own content, so put custom SVGs in its background or overlay.
2. **Keep flat surfaces flat and use shared surface tokens:**
   Do not bake gradients, drop shadows, or fake SVG dirt onto flat physical caps. Use a solid `--gp-cap-bg` color, the single auto-shaded `--gp-bevel` token, signed `--gp-elevation`, and universal `--gp-wear` weathering (which moves 1:1 with movable controls automatically).
3. **Avoid relative `url(...)` inside shared CSS custom properties:**
   CSS resolves relative URLs against the stylesheet where `var(...)` is *used* (inside `frontend/shared/primitives/`), not where the variable was declared — causing 404s. Use root-relative static URLs (`/aircraft/<id>/static/...`) or declare `background-image: url("...")` directly on the target selector in your skin file.
4. **Match socket bounds and corner radius to the cap:**
   When using `.gp-layer-bg` as a dark recessed socket, give it the **exact same outer bounds (`inset: 0`) and corner radius (`rx`)** as `.gp-layer-face`. That keeps the socket completely hidden when unpressed/centered and reveals it cleanly along the gap when the cap shifts, shrinks, or tilts.
5. **Omit optional layers you don't need:**
   Layers such as `.gp-layer-overlay`, `.gp-layer-down`, and `.gp-layer-illuminated` are strictly optional. For example, most flat buttons do not need `.gp-layer-overlay`.
6. **Use container-relative units (`cqw`, `cqh`, `%`):**
   Each `.gp-layered` root uses `container-type: size`. Give the control a definite size through grid tracks, a sized assembly or explicit dimensions. Its artwork cannot size the root. Size borders, radii, shadows, and label fonts in `cqw`/`cqh`/`%`.
7. **Prevent pointer-hit dead zones:**
   `base.css` keeps `pointer-events: none` on passive/overlay layers and `pointer-events: auto` on `.gp-layer-face`, `.gp-half-a`, and `.gp-half-b`. Events bubble straight to the root `<button>`, so even enlarged 3D-tilted rocker edges remain clickable.
8. **Use dynamic silhouette lighting mainly for moving parts:**
   Before adding `.gp-bevel` or `.gp-cast-shadow` to a stationary bezel or frame, see [Optional silhouette lighting](#optional-silhouette-lighting) for when plain CSS or baked SVG shading is sharper and cheaper on tablets.
9. **Prefer static SVGs over CSS-drawn shapes and non-ASCII Unicode symbols:**
   Plain ASCII letters, labels, and digits render consistently across devices because GlassPad bundles offline fonts in `/static/fonts/` (`base.css`). However, geometric Unicode symbols and arrows (such as `▲`, `▼`, `◀`, `▶`, `△`, `⊤`, `↕`) are **not** guaranteed to exist in those bundled fonts and fall back to OS symbol/emoji fonts — causing misaligned metrics or unexpected colors across Windows, iPadOS, and Android. Similarly, avoid drawing simple hardware artwork (bars, dots, outlined frames, stacked `<sup>/<sub>` glyphs) with CSS borders/boxes; author clean static SVGs and layer them with `.gp-svg-layer`.
10. **Follow the standard 3-layer stack (`Background` → `Dynamic` → `Overlay`):**
    Where applicable, use `.gp-layer-bg` for stationary background artwork (sockets, slots, tracks, toggle bases), `.gp-layer-dynamic` (or standardized moving sub-layers like `.gp-layer-face` / `.gp-layer-content` on caps and `.gp-layer-media` on screens) for moving or state-driven parts, and top-level `.gp-layer-overlay` for stationary foreground lighting or glass shading (such as thumbwheel curvature overlays). Never nest static `.gp-layer-overlay` shading inside `.gp-layer-dynamic`.

---

For a complete page with sizing, mounting and interaction, start with the [working button and rocker example](#working-button-and-rocker-example). The skin excerpts below assume the panel supplies the control dimensions.

## Stationary panel markings

Use a `.gp-assembly` to place a control and its panel lettering as one unit. Size and position this box exactly as you would the bare hardware. The primitive fills it. Marking strips normally pass touches through. A selector also accepts swipes starting on the label text, even outside the hardware. A tap on a label does not jump to that detent. Leave enough room between assemblies for the ink and keep ancestor containers from clipping it.

In [Panel Studio](../panel_studio/README.md), try **Switch → Markings** to compare layouts. **Selector** shows the FAN slider and F-16 MASTER knob side by side.

### Linear example

The fan selector has four positions over 75% of its height. The end positions are 12.5% and 87.5% from the top. Both strips use the same four coordinates as the handle. FAN is a separate one-item strip.

```html
<div class="gp-assembly fan">
  <div class="gp-layered" data-gp-type="selector" data-gp-id="fan" data-gp-count="4"
       data-gp-axis="vertical" data-gp-span="75" aria-label="Fan speed">
    <span class="gp-layer-bg"></span>
    <span class="gp-layer-dynamic gp-bevel gp-cast-shadow">
      <img class="gp-svg-layer" src="/aircraft/your_id/static/assets/grip.svg" alt="" draggable="false">
    </span>
  </div>
  <div class="gp-strip" style="--gp-y:-65%"> <span><span>FAN</span></span> </div>
  <div class="gp-strip" data-gp-linked data-gp-align="right"
       style="--gp-x:-55%; --gp-direction:270deg; --gp-line:15cqmin; --gp-gap:6cqmin">
    <span><span>OFF</span></span><span><span>LOW</span></span>
    <span><span>MED</span></span><span><span>HIGH</span></span>
  </div>
  <div class="gp-strip" data-gp-linked data-gp-align="left" style="--gp-x:60%">
    <span><span>0</span></span><span><span>1</span></span>
    <span><span>2</span></span><span><span>3</span></span>
  </div>
</div>
```

```css
/* The panel supplies the size container around the assembly. */
.fan { width: 6cqw; height: 24cqw; }
.fan .gp-strip { font-size: 26cqmin; }
.fan .gp-layer-bg { background: #262626; }
.fan .gp-layer-dynamic { width: 80%; height: 20%; }
```

```js
const fan = document.querySelector('[data-gp-id="fan"]');
import {mount} from "/static/shared/primitives.js";
if (!(fan instanceof HTMLElement)) throw new Error("Missing fan selector");
// Local preview starts at the first detent and follows each swipe.
mount(fan);
```

Replace the sample URL with your grip artwork, for example the [Studio grip](../aircraft/_examples/frontend/assets/f16_master/grip.svg) copied into your aircraft. Mount the primitive once after inserting the strips. The assembly itself has no ID or handlers. Geometry attributes are read at mount time. Resizing and CSS styling need no remount. Each outer span anchors a connector, and its inner span holds the text. For a longer label, apply `--gp-dx` or `--gp-dy` in container units on its outer span to move just the lettering.

### Geometry and placement

- **Origin.** Set `data-gp-origin-x` and `data-gp-origin-y` on the primitive as percentages without the percent sign. Both default to 50. The assembly exposes them as `--gp-origin-x` and `--gp-origin-y`. Positive X goes right and positive Y goes down.
- **Linked strips.** Add `data-gp-linked` to follow a selector or switch. Supply one item per position in order. Switches use two or three anchors according to `data-gp-center`. Set their span to match the artwork. For the metal toggle the tip centers are 240 units apart on a 320-unit canvas, so the span is 75. These anchors do not change switch gestures.
- **Independent strips.** Omit the link and set `data-gp-axis="vertical"` (default), `horizontal` or `radial` on the strip. The item count comes from its children. A single linear item sits at the origin before offsets. Combine any number of strips, including opposite sides or several titles.
- **Linear spacing.** Set `data-gp-span` on the primitive for linked strips or on the strip for independent ones. It measures first to last as a percentage of the travel axis, centered on the origin. By default the anchors sit at the centers of equal bands. For uneven spacing, use `data-gp-stops="-40 -15 10 35"` instead. These are increasing offsets from the origin in percentage points. Hardware stops must fall inside the control.
- **Position and orientation.** Set `--gp-x` and `--gp-y` on a strip to offset it by a percentage of the hardware width and height. For linked tracks, offset across the track to preserve alignment. Set `data-gp-align="left"` or `"right"` to align an edge to the anchor. Use `"center"` or omit the attribute for centered text. For a fixed label column, set the inner spans to the same width and set `--gp-align-x: 0%` on the strip to hold the column’s left edge still while changing text justification. Use `--gp-align-y` of `0%`, `-50%` or `-100%` for top, middle or bottom. Text is horizontal by default. For vertical lettering, use `data-gp-text="stacked"`. Each letter stays upright and reads from top to bottom, as in the BATTERY title in Panel Studio. Use `cw` or `ccw` only to rotate the whole word clockwise or counterclockwise.
- **Connectors.** Labels have no lines by default. Set `--gp-line` for length (default zero), `--gp-line-width`, `--gp-line-color` and `--gp-gap` for the distance beyond its tip. Linear lines point right by default. Set `--gp-direction` clockwise from twelve o'clock. Use `cqmin` for lengths so they scale with the shorter side of the assembly.

### Elbow connectors

For a line that follows the pointer and then turns horizontally toward the lettering, set `--gp-line-tail` on the strip. When you mount the control, the shared runtime generates one unfilled SVG stroke per connector. It follows the lengths and color from your skin and resizes with the control. You do not need to supply any SVG files for these lines. This also works on linear strips with an angled `--gp-direction`.

```css
/* The first stroke follows the detent. The tail runs toward the label. */
.mode-labels {
  --gp-line: 16cqmin;
  --gp-line-tail: 12cqmin;
  --gp-line-width: 1.5cqmin;
  --gp-line-color: #e4e2cf;
  --gp-gap: 5cqmin;
}

/* Give a single label more clearance without moving the other marks. */
.mode-labels > span:last-child { --gp-line-tail: 18cqmin; }
```

- Omit both lengths for lettering alone. Set only `--gp-line` for straight connectors. A zero tail preserves straight-line placement and alignment.
- With a positive tail, the label starts one `--gp-gap` beyond its tip. Left-facing marks extend left and right-align their lettering. Right-facing marks do the opposite. A horizontal stroke continues straight. Leave `data-gp-align` unset for automatic alignment.
- A vertical stroke turns right by default. Use `<span data-gp-tail="left"><span>OFF</span></span>` on an individual mark to turn it left. The same attribute accepts `right`. Apply it to the outer span that owns the line.
- Both segments use the same width and color. A `cqmin` is 1% of the shorter assembly dimension. Text offsets move only the lettering.

Try **Selector → Horizontal tail** in Panel Studio. Set it to zero to compare straight lines on the MASTER dial.

### Radial example

```html
<div class="gp-assembly dial">
  <div data-gp-type="selector" data-gp-id="mode" data-gp-count="5"
       data-gp-variant="circular" data-gp-stops="-120 -55 0 55 120"></div>
  <div class="gp-strip" data-gp-linked
       style="--gp-radius-mark:55cqmin; --gp-line:12cqmin; --gp-gap:20cqmin">
    <span><span>OFF</span></span><span><span>A</span></span>
    <span><span>B</span></span><span><span>C</span></span><span><span>TEST</span></span>
  </div>
</div>
```

Give the assembly explicit dimensions. This snippet shows the scale only. Add `gp-layered` to the selector, place the [rotary artwork](#building-a-rotary-selector) inside it and mount it like the fan. GlassPad rotates the pointer around the shared pivot. Angles run clockwise from twelve o'clock. For uniform spacing replace the stops with `data-gp-start="-120" data-gp-sweep="240"`. A 360° sweep omits the duplicate endpoint. The connector begins at `--gp-radius-mark` from the pivot and extends outward. Keep the wrapper axis-aligned so pointer coordinates match the artwork.

## Panel GP units

GlassPad uses an abstract, screen-independent design unit — **GP units** — across its 3-layer hierarchy:

- **Layer 2 (Panels — `.gp-panel`)** declare `--gp-units` (their abstract width, default **`1000`**; convention: the widest Panel or multi-panel assembly is roughly `1000` GP units wide). From that, [`panel.css`](../frontend/shared/primitives/panel.css) computes `--gp-unit: calc(100cqw / var(--gp-units, 1000))` on direct children of every outermost `.gp-panel`, and nested sub-panels inherit the same resolved length.
- **Layer 1 (Primitives)** inside a Panel inherit `--gp-unit` automatically, so differently sized buttons, rockers, lamps, and displays share identical bevel thickness, corner radii, and elevation shadows across the Panel without custom per-aircraft unit hacks.
- **Layer 3 (Page Layout — `.gp-shell`, `.gp-topbar`, `.gp-stage`)** in [`panel.css`](../frontend/shared/primitives/panel.css) arranges one or more Layer-2 Panels on screen with safe-area padding, optional fixed top bar (`.gp-status-pill`, `.gp-channel-tabs`, `.gp-top-actions`), and an aspect-fitting `.gp-stage` container that scales its direct `.gp-panel` child uniformly to fit any screen.
- **Grid/Flexbox & GP-unit notes:**
  - `--gp-unit` resolves on direct children of the outermost `.gp-panel` (a size container cannot query itself). Never reference `var(--gp-unit)` on the outermost `.gp-panel` itself — use `%` there, and keep intermediate row/column wrappers as plain `<div>`s (not `.gp-panel`).
  - Nested `.gp-panel` sub-banks automatically reset `aspect-ratio: auto` and inherit `--gp-unit`.
  - Because `.gp-layered` and `.gp-assembly` set `container-type: size`, their intrinsic size is `0×0`. Inside Grid/Flex layouts, give them `width: 100%; height: 100%;` (or explicit track dimensions) so they fill their cell.
- **Raised Panel Faceplate (`.gp-panel.gp-plate`):** Bare `.gp-panel` stays transparent for layout wrappers. Add `.gp-plate` on visible cockpit plates/sub-banks to get the shared weathered metal texture, auto-shaded rim bevel, subtle outline, rounded corners, and `--gp-elevation: 1` drop shadow automatically. Customize with `--gp-panel-bg` (default `#363936`), `--gp-panel-texture` (default `var(--tex-panel-wear)`), `--gp-panel-tex-size`, `--gp-panel-blend` (default `multiply`), `--gp-radius`, `--gp-bevel` (default `1.5`), and `--gp-elevation`.

## Universal Elevation (`--gp-elevation`)

[`elevation.css`](../frontend/shared/primitives/elevation.css) gives rectangular primitives (`button`, `rocker`, `lamp`, `screen`, `fixed_display`, `static_artwork`), `.gp-panel`, and `switch` controls a single overhead light source and signed depth control — no hand-written `box-shadow` or baked SVG cast shadows required:

- **`--gp-elevation > 0`** — **Raised** above the panel with an outer downward drop shadow. Buttons tighten this shadow on press; rockers tighten the pressed end and deepen/soften the lifted end; switch bases cast an alpha-following `drop-shadow(...)`.
- **`--gp-elevation: 0`** — **Flush** with the panel (no shadow).
- **`--gp-elevation < 0`** — **Recessed** into the panel with an inner top-down well shadow and a subtle bottom outer catch-light lip. Recessed buttons deepen their well when pressed; recessed SVG/image switch bases get an automatic alpha-masked inner well filter via [`lighting.js`](../frontend/shared/primitives/lighting.js).
- **Switch shaft elevation (`--gp-shaft-elevation`):** On `switch` controls (default **`2.5`**), mounting automatically clones the active `[data-gp-position]` artwork into an internal shadow silhouette anchored near `--gp-elevation` at the pivot and stretched out to full `--gp-shaft-elevation` at the tip. Optional tuning tokens: `--gp-shaft-light-x` (default **`0.25`** so vertical `up` shafts still show a side edge shadow; set `0` for strict overhead) and `--gp-shaft-radius` (default `42cqh` vertical / `42cqw` horizontal).
- **Defaults:** `--gp-elevation` and `--gp-shaft-elevation` do not inherit (so raising a `.gp-panel` never affects labels or displays inside it). Protruding tactile controls (`button`, `rocker`, `switch`) default to **`1`**; `lamp`, `screen`, `fixed_display`, `static_artwork`, and `.gp-panel` default to **`0`**.
- **Optional scale override (`--gp-elevation-unit`):** Inherits and defaults to `calc(2 * var(--gp-unit))` inside a `.gp-panel` (uniform across mixed control sizes), or `3.5cqmin` standalone.

Irregular rotary/linear silhouettes (`selector`, `encoder`, `dial`) continue to use [optional silhouette lighting](#optional-silhouette-lighting) (`.gp-cast-shadow`).

## Universal Weathering (`--gp-wear`)

[`weathering.css`](../frontend/shared/primitives/weathering.css) and [`weathering.js`](../frontend/shared/primitives/weathering.js) let a panel define one weathering texture and let individual primitives subscribe to it without affecting crisp legends or glowing illumination:

- **`--gp-wear`** *(non-inheriting, `0..1`)* — Per-primitive subscription strength (`0` = clean, `1` = heavy). Tactile hardware (`button`, `rocker`, `switch`, `selector`, `encoder`, `dial`) defaults to **`0.35`**; `lamp` and `static_artwork` default to **`0`**. Opt in on a lamp with a direct `.gp-layer-face` or artwork with a direct `.gp-layer-bg`. [The runtime](../frontend/shared/primitives/weathering.js) skips `screen` and `fixed_display`. Put wear on a separate physical frame around the glass.
- **`--gp-wear-texture`** *(inheriting)* — Defaults to `var(--tex-surface-wear)`, a seamless transparent-background RGBA scratches/scuffs overlay (`surface_scratches.png`) that layers cleanly over any base color without darkening or altering hue. Skins can also swap to another `url(...)` (e.g. `var(--tex-panel-wear)` or `var(--tex-key-grain)`).
- **`--gp-wear-size`** *(inheriting)* — Base tile size. Defaults to `calc(180 * var(--gp-unit))` inside a `.gp-panel` (deliberately different from `.gp-plate`'s `380` GP units so controls never align with the panel behind them) or `140cqmin` standalone.
- **`--gp-wear-blend`** *(inheriting)* — Blend mode (default **`normal`** so transparent overlays preserve 100% of the underlying base color).
- **Automatic variation & motion:** At mount time, `data-gp-id` is hashed deterministically into per-control `--gp-wear-ox`, `--gp-wear-oy`, and `--gp-wear-scale` (`0.78×–1.22×`). On supported surfaces the runtime inserts an internal `.gp-wear-overlay` sibling spanning the full outer visual (face + bevels + exact outer `--gp-radius`, alpha-masked for irregular switch/knob SVGs), staying underneath legends/illumination and never interfering with `filter:` bevels or cast shadows. The wear overlay **moves 1:1 with movable controls** (button presses, rocker tilts, switch positions, rotating knobs/selectors, sliding handles, and scrolling or sliding thumbwheel drums), so never bake scratches into moving SVGs.

## Primitive #1: `button`

Add `class="gp-layered"` to a `data-gp-type="button"` element to opt into the shared layered mechanics.

### Layer Stack (bottom → top)

1. **`.gp-layer-bg`** *(optional)* — stationary recessed socket matching the cap's bounds and corner radius.
2. **`.gp-layer-face`** — dynamic cap surface. On `data-gp-state="down"`, shifts by `(--gp-press-dx, --gp-press-dy)`, scales by `--gp-press-scale`, applies `--gp-press-filter`, and tightens its `--gp-elevation` shadow (via `elevation.css`).
3. **`.gp-layer-down`** *(optional)* — stationary pressed-state SVG/image override. When present, it replaces `.gp-layer-face` while pressed **with no shift/zoom transform** so artists can draw an exact depressed cap in an SVG editor.
4. **`.gp-layer-content`** — moving wrapper that **always** shifts and zooms on press (even when `.gp-layer-down` is active). Contains 0..N of each:
   - **`.gp-layer-markings`** — always-unchanged text and/or SVG items.
   - **`.gp-layer-illuminated`** — lamp-driven text and/or SVG items. Add class `gp-lit` to any descendant of the layered root whose opacity should track `--gp-lit` (`0..1`).
5. **`.gp-layer-overlay`** *(optional)* — stationary foreground layer (rarely needed on flat buttons).

> **Stacking order inside `.gp-layer-content`:** `.gp-layer-markings` and `.gp-layer-illuminated` have no hardcoded `z-index` — they stack strictly in **HTML DOM order**:
> - **Symbol-lit button** (e.g., F/A-18 Selective Jettison): `.gp-layer-markings` and `.gp-layer-illuminated` sit side-by-side; place `.gp-layer-illuminated` second (or first if glow may bleed under white text).
> - **Cap-background-lit button** (e.g., Master Warning): place `.gp-layer-illuminated` **first** and `.gp-layer-markings` **second** so the lit lens glows *beneath* crisp static text.

### Preventing SVG Glow Clipping

When authoring an illuminated SVG with `<feGaussianBlur>`, draw it inside the **full primitive `viewBox`** (not a cropped half-box) and declare `filterUnits="userSpaceOnUse"` spanning the full canvas so the blur fades smoothly to zero without clipping at the edges:

```xml
<filter id="tri-glow" filterUnits="userSpaceOnUse" x="0" y="0" width="100" height="100">
  <feGaussianBlur in="SourceGraphic" stdDeviation="2.6" result="blurInner" />
  <feGaussianBlur in="SourceGraphic" stdDeviation="4.8" result="blurOuter" />
  <feMerge>
    <feMergeNode in="blurOuter" />
    <feMergeNode in="blurInner" />
  </feMerge>
</filter>
```

For illuminated buttons, see [Choosing a glow for a lamp or button](#choosing-a-glow-for-a-lamp-or-button).

### Standard Token Reference (`button.css`)

| CSS Variable | Default | Purpose |
| :--- | :--- | :--- |
| `--gp-radius` | `0` | Outer corner radius of root and `.gp-layer-face` |
| `--gp-cap-bg` | `#2a2d30` | Flat solid cap fill color |
| `--gp-wear` | `0.35` | Weathering subscription from `weathering.css` (`0` clean, `1` heavy) |
| `--gp-bevel` | `2.5` | Auto-shaded edge width in GP units (`2.5cqmin` standalone; `0` disables). Highlight/shadow colors derive automatically from `--gp-cap-bg` in `oklab` and follow rounded/circular (`--gp-radius: 50%`) caps. |
| `--gp-elevation` | `1` | Signed depth from `elevation.css` (`> 0` raised, `0` flush, `< 0` recessed) |
| `--gp-elevation-unit` | `2 * --gp-unit` / `3.5cqmin` | Optional inheriting CSS length for 1 elevation step |
| `--gp-socket-bg` | `#090b0c` | Default background for non-image `<span class="gp-layer-bg">` sockets |
| `--gp-press-dx` | `0%` | Horizontal press translation |
| `--gp-press-dy` | `1%` | Vertical press translation (standard default) |
| `--gp-press-scale` | `0.97` | Uniform press scale ratio (standard default) |
| `--gp-press-filter` | `brightness(0.86)` | Optional CSS filter on `.gp-layer-face` when pressed |

### Minimal HTML + Skin Example

```html
<!-- Background-lit button: .gp-layer-illuminated comes BEFORE .gp-layer-markings -->
<button type="button" class="gp-layered master-warn-btn"
        data-gp-type="button" data-gp-id="master_warn"
        data-gp-state="up" data-gp-lit="false" aria-label="Master Warning">
  <img class="gp-layer-bg gp-svg-layer" src="./assets/bg_socket.svg" alt="" draggable="false" aria-hidden="true" />
  <span class="gp-layer-face" aria-hidden="true"></span>
  <span class="gp-layer-content" aria-hidden="true">
    <span class="gp-layer-illuminated">
      <img class="gp-svg-layer gp-lit" src="./assets/lens_lit.svg" alt="" draggable="false" />
    </span>
    <span class="gp-layer-markings">
      <span class="warn-label">MASTER<br />WARNING</span>
    </span>
  </span>
</button>
```

```css
.master-warn-btn {
  --gp-radius: 3.125cqw;
  --gp-cap-bg: #3a1919;
  --gp-press-filter: brightness(0.86);
}
```

### Reference Specimens
- **Symbol-lit square button:** [`aircraft/_examples/frontend/skins/fa18_jett_btn.css`](../aircraft/_examples/frontend/skins/fa18_jett_btn.css) & `aircraft/_examples/frontend/assets/fa18_jett_btn/` (`bg_socket.svg`, `face_down.svg`, `tri_unlit.svg`, `tri_lit.svg`).
- **Full-background-lit rectangular button:** [`aircraft/_examples/frontend/skins/master_warn_btn.css`](../aircraft/_examples/frontend/skins/master_warn_btn.css) & `aircraft/_examples/frontend/assets/master_warn_btn/` (`bg_socket.svg`, `face_down.svg`, `lens_lit.svg`).

---

## Primitive #2: `rocker`

Add `class="gp-layered"` to a `data-gp-type="rocker"` element. `rocker.css` supports two geometries:

1. **2-half V-kinked rocker (recommended for folded rockers like the F-16 ICP):**
   Split the cap into `.gp-half-a` (top for vertical, left for horizontal) and `.gp-half-b` (bottom for vertical, right for horizontal), each wrapping its own `.gp-layer-face` and `.gp-layer-content`.
   - **At `center`:** both outer edges tilt slightly toward the viewer (`-tilt` / `+tilt`), and `.gp-half-a` carries a subtle feathered downward-facing shadow (`--gp-rest-shadow`).
   - **When one half is pressed (`up` / `down` / `left` / `right`):** the pressed half flattens to **`0deg`** (a crisp rectangle flush inside the rectangular `.gp-layer-bg` socket) with a uniform darkened shadow (`--gp-press-shadow`) feathered only over `--gp-shadow-feather` at the 50% crease, while the opposite half tilts further outward (`±2 × tilt`) and keeps its rest brightness.
   - Both halves keep their full projected length. The raised edge widens in perspective while the crease and both outer ends stay fixed along the travel axis.
   - `rocker.css` applies a `1px` overlap on `.gp-half-a` so sub-pixel 3D seams never expose the dark socket through the middle.
2. **Flat single-face rocker:**
   Use a single `.gp-layer-face` + `.gp-layer-content` (no `.gp-half-a` / `.gp-half-b`). It seesaws around the center by `±--gp-tilt`. The face uses the same fill, weathering, radius, and single auto-shaded `--gp-bevel` token as the split version. Its markings tilt with it. The socket stays fixed. See the [working example](#working-button-and-rocker-example) for both axes.
3. **Optional stationary overrides:**
   Add `.gp-layer-up`, `.gp-layer-down`, `.gp-layer-left`, or `.gp-layer-right` to swap in custom SVG/image artwork for specific states.

### Split Markings for V-Kinked Rockers

Give each half its own marking SVG matching half the rocker's aspect ratio (e.g., `viewBox="0 0 46 50"` for each half of a `46×100` rocker). That keeps every symbol glued cleanly to its angled half without warping across the crease.

> **Corner radius math:** CSS `border-radius` in `cqw` measures against the primitive's *width*. For a `46×100` rocker with an SVG socket `rx="2"`, set `--gp-radius: 4.35cqw` (`2 ÷ 46 ≈ 4.35%`).

### Standard Token Reference (`rocker.css`)

| CSS Variable | Default | Purpose |
| :--- | :--- | :--- |
| `--gp-radius` | `0` | Outer corner radius (applied to outer corners of each half) |
| `--gp-cap-bg` | `#8c9296` | Flat solid cap fill color |
| `--gp-wear` | `0.35` | Weathering subscription from `weathering.css` (`0` clean, `1` heavy) |
| `--gp-bevel` | `2.5` | Auto-shaded outer edge width in GP units (`2.5cqmin` standalone; `0` disables; inner seam stays `0`) |
| `--gp-tilt` | `12deg` | Half-angle tilt (pressed side is `0deg`, opposite side is `2 × tilt`) |
| `--gp-tilt-perspective` | `360cqh` / `360cqw` | Perspective distance for split rockers only |
| `--gp-rest-shadow` | `0.06` | Subtle shadow alpha on `.gp-half-a` at `center` and opposite press |
| `--gp-press-shadow` | `0.16` | Maximum shadow opacity at the pressed end |
| `--gp-shadow-feather` | `100%` flat, `10%` split | Flat faces fade across the full length by default. Split faces fade over the last fraction of each half at the crease. |
| `--gp-elevation` | `1` | Signed depth from `elevation.css` (`> 0` raised, `0` flush, `< 0` recessed). Scales by `--gp-elevation-unit` (default `calc(2 * var(--gp-unit))` inside `.gp-panel`, or `3.5cqmin` standalone). |
| `--gp-flat-distance` | `3.6` | Perspective distance in multiples of the flat rocker’s length. Larger values reduce taper. |

### Minimal HTML + Skin Example

```html
<button type="button" class="gp-layered f16-icp-rocker"
        data-gp-type="rocker" data-gp-id="icp_incdec"
        data-gp-axis="vertical" data-gp-state="center" aria-label="INC DEC">
  <img class="gp-layer-bg gp-svg-layer" src="./assets/bg_socket.svg" alt="" draggable="false" aria-hidden="true" />
  <span class="gp-half-a" aria-hidden="true">
    <span class="gp-layer-face"></span>
    <span class="gp-layer-content">
      <span class="gp-layer-markings">
        <img class="gp-svg-layer" src="./assets/tri_up.svg" alt="" draggable="false" />
      </span>
    </span>
  </span>
  <span class="gp-half-b" aria-hidden="true">
    <span class="gp-layer-face"></span>
    <span class="gp-layer-content">
      <span class="gp-layer-markings">
        <img class="gp-svg-layer" src="./assets/tri_down.svg" alt="" draggable="false" />
      </span>
    </span>
  </span>
</button>
```

```css
.f16-icp-rocker {
  --gp-radius: 4.35cqw;
  --gp-cap-bg: #9ea4a8;
  --gp-tilt: 12deg;
  --gp-tilt-perspective: 360cqh;
  --gp-rest-shadow: 0.06;
  --gp-press-shadow: 0.16;
  --gp-shadow-feather: 10%;
}
```

### Reference Specimens
- **Light-grey V-kinked vertical rockers (`INC/DEC` & `FLIR`):** [`aircraft/_examples/frontend/skins/f16_icp_rocker.css`](../aircraft/_examples/frontend/skins/f16_icp_rocker.css) & `aircraft/_examples/frontend/assets/f16_icp_rocker/` (`bg_socket.svg`, `tri_up.svg`, `tri_down.svg`, `arrow_up.svg`, `arrow_down.svg`).
- Note: Do **not** multiply a dark powder-coat grain onto a light-grey cap unless you intend to darken it significantly — flat solid `#9ea4a8` keeps the matte light-grey value intact.

- **Flat vertical and horizontal rockers** use the [flat rocker skin](../aircraft/_examples/frontend/skins/flat_rocker.css). Select **Flat ↕** or **Flat ↔** on the rocker tab. The pressed end narrows and the raised end widens while the length stays fixed. **Shadow feather** remembers separate settings for flat and split faces. Reduce it on a split face to sharpen the crease.

---

## Working button and rocker example

Save this block as an HTML page beside your aircraft's other frontend files and open it through GlassPad's HTTP server. It uses only shared assets. The button lights on contact. Drag across the rocker to change ends. Release it to return to center, or enable **Latch** to keep the last position.

```html
<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>GlassPad primitive examples</title>
<link rel="stylesheet" href="/static/shared/base.css">
<link rel="stylesheet" href="/static/shared/primitives.css">
<style>
  /* Size the panel first. Its children scale with the same reference width. */
  .demo {
    width: min(94vw, 150dvh);
    aspect-ratio: 2 / 1;
    container-type: size;
    display: flex;
    align-items: center;
    justify-content: space-evenly;
    background: #41433f;
    color: white;
    font: 2.5vmin sans-serif;
  }
  .demo button {
    --gp-radius: 4cqmin;
    --gp-cap-bg: #383d40;
    --gp-bevel: 3;
  }
  .demo .key { width: 20%; height: 40%; }
  .demo .lever { width: 16%; height: 64%; }
  .demo .lever[data-gp-axis="horizontal"] { width: 32%; height: 32%; }
  .demo .gp-layer-markings {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: space-around;
    color: white;
    font: bold 21cqmin sans-serif;
  }
  .demo [data-gp-axis="horizontal"] .gp-layer-markings { flex-direction: row; }
  .demo .key { --gp-light-bg: #9e4514; }
  .demo .gp-layer-illuminated { inset: 4%; }
</style>
<section class="demo">
  <button class="gp-layered key" type="button" data-gp-type="button"
          data-gp-id="test-key" data-gp-state="up">
    <span class="gp-layer-bg"></span>
    <span class="gp-layer-face"></span>
    <span class="gp-layer-content">
      <span class="gp-layer-illuminated gp-lit"></span>
      <span class="gp-layer-markings">TEST</span>
    </span>
  </button>
  <button class="gp-layered lever" type="button" data-gp-type="rocker"
          data-gp-id="adjust" data-gp-axis="vertical" data-gp-state="center">
    <span class="gp-layer-bg"></span>
    <span class="gp-layer-face"></span>
    <span class="gp-layer-content">
      <span class="gp-layer-markings"><span>INC</span><span>DEC</span></span>
    </span>
  </button>
  <label><input id="latch" type="checkbox"> Latch</label>
</section>
<script src="/static/shared/client.js"></script>
<script type="module">
  import {mount} from "/static/shared/primitives.js";
  const key = document.querySelector(".demo .key");
  const lever = document.querySelector(".demo .lever");
  const latch = document.getElementById("latch");
  if (!(key instanceof HTMLElement) ||
      !(lever instanceof HTMLElement) || !(latch instanceof HTMLInputElement)) {
    throw new Error("Missing demo controls");
  }

  // Here the lamp follows contact. A cockpit can drive lit from telemetry instead.
  const testKey = mount(key, {
    onPress: () => testKey.setState({ state: "down", lit: true }),
    onRelease: () => testKey.setState({ state: "up", lit: false }),
  });
  testKey.setState({ state: "up", lit: false });

  /** @param {ContactPosition | null} side Initial half or newly crossed half. */
  function rock(side) {
    if (typeof side === "string") adjust.setState({ state: side });
  }
  const adjust = mount(lever, {
    onPress: rock,
    onSelect: rock,
    onRelease: (_side, _event, cancelled) => {
      if (cancelled || !latch.checked) adjust.setState({ state: "center" });
    },
  });
  latch.addEventListener("change", () => adjust.setState({ state: "center" }));
</script>
</html>
```

To try horizontal travel, change the lever's `data-gp-axis` to `horizontal` in the HTML and reload. The runtime reads the axis when it mounts the control. The example swaps dimensions and lays out the labels left to right. The same callbacks receive `left` and `right` instead of `up` and `down`.

For a split rocker, keep the root and handlers. Replace its face and content with the two halves in the [split example](#primitive-2-rocker). Use your own asset paths and size the root to the artwork's aspect ratio. Each half owns its own markings.

For a real aircraft, send commands from the [contact callbacks](UI_PRIMITIVES.md#contacts-and-selectors). When crossing halves, release the previous held command before pressing the next. Release any remaining held command on cancellation or lift. For a maintained switch driven by simulator feedback, paint the reported position with `setState`.

---

## Primitive #3: `switch`

A toggle has two visual layers. The base stays fixed while the shaft snaps to the reported position. The shared stylesheet selects the artwork. Each aircraft supplies its own SVGs and decides how to respond to a gesture.

### Layer Stack (bottom → top)

| Layer | Class | Artwork |
| --- | --- | --- |
| Base | `.gp-layer-bg` | One stationary image (or CSS box) containing the mount and socket, **drawn without a cast shadow**. Elevation is applied automatically via `--gp-elevation` (default `1`; `0` flush; `< 0` recessed well). |
| Dynamic | `.gp-layer-dynamic` | Wraps one or more artwork elements carrying `data-gp-position`, **drawn without a cast shadow**. Only artwork matching the current position is visible. Mounting automatically clones these layers into an internal `.gp-switch-shadow` silhouette that stays anchored near the base elevation at the pivot and tapers smoothly out to `--gp-shaft-elevation` at the tip. To stack images for one position, give each image the same `data-gp-position` and `gp-svg-layer`. |

Give all files the same full-control `viewBox` and pivot coordinates. Leave room for the tip and shadow at both extremes. Check the silhouette at the smallest intended panel size. For a front view, draw the top of the socket and omit threads hidden on its sides.

### Elevation & Shadow Tokens (`elevation.css` / `switch.css`)

| Token | Default | Description |
| --- | --- | --- |
| `--gp-elevation` | `1` | Signed base height (`> 0` alpha-following outer drop shadow, `0` flush, `< 0` recessed inner well). |
| `--gp-shaft-elevation` | `2.5` | Height of the shaft/lever tip above the panel. Controls shadow offset and softness toward the tip while keeping the socket pivot grounded. |
| `--gp-shaft-light-x` | `0.25` | Slight horizontal light angle relative to vertical drop (`0` for strict straight-down light). |
| `--gp-shaft-radius` | `42cqh` / `42cqw` / `42cqmin` | Effective pivot-to-tip distance used to compute the shadow taper slope (vertical / horizontal / 4-way). |
| `--gp-elevation-unit` | `2 * --gp-unit` / `3.5cqmin` | Optional inheriting CSS length for 1 elevation step. |
| `--gp-hit-pad` | `0px` | Transparent hit-area expansion around interactive `.gp-layered` controls so clicks and swipes reach surrounding markings (`--gp-hit-pad-x`, `--gp-hit-pad-y`, and per-side `--gp-hit-pad-top`/`right`/`bottom`/`left` override it). |

### State Reference (`switch.css`)

| Orientation | Root attribute | Directions | Optional rest/center position |
| --- | --- | --- | --- |
| Vertical | Default | `up`, `down` | `center` (with `data-gp-center="true"`) |
| Horizontal | `data-gp-axis="horizontal"` | `left`, `right` | `center` (with `data-gp-center="true"`) |
| Four-way | `data-gp-axis="4way"` | `up`, `down`, `left`, `right` | `center` (default rest position) |

Set `data-gp-position` on each shaft image. The shared CSS displays the image whose position matches the root's `data-gp-state`. Set an initial state explicitly. A missing or unmatched state leaves only the base visible. No switch-specific CSS tokens are required.

For a two-position switch, omit both `data-gp-center` and the center image, then initialize to either end. For a horizontal switch, supply left and right artwork and size the root to its canvas. The axis attribute controls gesture interpretation.

### Minimal HTML + Skin Example

Load the shared styles and scripts as described in [the mounting guide](UI_PRIMITIVES.md#start-with-the-default-behavior). Replace the image paths with your own files.

```html
<button type="button" class="gp-layered panel-toggle" aria-label="Panel lights"
        data-gp-type="switch" data-gp-id="panel-lights"
        data-gp-center="true" data-gp-state="center">
  <img class="gp-svg-layer gp-layer-bg" src="base.svg" alt="" draggable="false">
  <span class="gp-layer-dynamic">
    <img class="gp-svg-layer" data-gp-position="up"
         src="shaft-up.svg" alt="" draggable="false">
    <img class="gp-svg-layer" data-gp-position="center"
         src="shaft-center.svg" alt="" draggable="false">
    <img class="gp-svg-layer" data-gp-position="down"
         src="shaft-down.svg" alt="" draggable="false">
  </span>
</button>
```

```css
/* A 160 × 320 canvas inside a panel with container-type: size. */
.panel-toggle {
  width: 6cqw;
  height: 12cqw;
}
```

With `mountDefault`, call `handle.receive("down")`. With a custom `mount` handler, call `handle.setState({ state: "down" })` when the aircraft reports that position. The [contact contract](UI_PRIMITIVES.md#switch-gestures) describes mouse direction, one-step swipes and keyboard activation. A selection is a request, so the aircraft can wait for simulator confirmation before changing the image.

### Reference Specimens

- **Toggle (2 / 3-way):** The [metal toggle skin](../aircraft/_examples/frontend/skins/metal_toggle.css) uses [four SVGs](../aircraft/_examples/frontend/assets/metal_toggle/) for three positions.
- **4-way switch (F-16 ICP DCS):** The [F-16 Dobber skin](../aircraft/_examples/frontend/skins/f16_dobber.css) uses [six SVGs](../aircraft/_examples/frontend/assets/f16_dobber/) (`base.svg`, `center`, `up`, `down`, `left`, `right`) inside a recessed circular bezel (`--gp-elevation: -1`) with a square brushed-steel shaft (`--gp-shaft-elevation: 2.2`). Separate static arrow SVGs (`arrow-up.svg`, `arrow-down.svg`) and `RTN`/`SEQ` labels sit in a 3×3 CSS Grid around the control.

In [Panel Studio](../panel_studio/README.md), select **Switch** to compare both specimens side by side: test two- and three-position travel and delayed simulator sync on the battery toggle, or test spring-return vs. latch inspection on the 4-way ICP DCS switch. The [contact contract](UI_PRIMITIVES.md#switch-gestures) describes mouse direction, outer-quadrant clicks, one-step swipes, and keyboard activation.

---


## Primitive #4: `lamp`

A lamp displays light without accepting input. A button uses the same [surface and lighting rules](../frontend/shared/primitives/illumination.css) and adds movement on press. Both load through `primitives.css`. Use a lamp for a separate light such as an EXEC strip. Use a button with its own illuminated layer when the lettering travels with a key.

### Text annunciator

Size the root in your panel and give each lamp a unique ID. Keep the dim legend on the stationary face's content layer. The second copy fades in with its background and shadows. The accessible name appears once.

```html
<div class="gp-layered status-light" data-gp-type="lamp" data-gp-id="nav-arm"
     role="img" aria-label="NAV ARM">
  <span class="gp-layer-face"></span>
  <span class="gp-layer-content" aria-hidden="true">
    <span class="gp-layer-markings">NAV ARM</span>
    <span class="gp-layer-illuminated gp-lit">NAV ARM</span>
  </span>
</div>
```

```css
/* Dimensions relative to a size container around the panel. */
.status-light {
  width: 12cqw;
  height: 4cqw;
  color: #253429;
  --gp-cap-bg: #0d1115;
  --gp-light-color: #34e058;
  --gp-light-bg: #0b2012;
  --gp-text-glow: 0 0 12cqh rgb(52 224 88 / 65%);
  --gp-outer-glow: 0 0 8cqh rgb(52 224 88 / 25%);
}
.status-light .gp-layer-content > span {
  display: grid;
  place-items: center;
  font: bold 55cqh sans-serif;
}
```

```js
const lampRoot = document.querySelector('[data-gp-id="nav-arm"]');
import {mount} from "/static/shared/primitives.js";
if (!(lampRoot instanceof HTMLElement)) throw new Error("Missing NAV ARM lamp");
const navArm = mount(lampRoot);
// Pass the latest simulator brightness here on each update.
navArm.setState({ lit: 0.65 });
```

### Shared lighting properties

| Property | Default | Effect |
| --- | --- | --- |
| `--gp-light-color` | inherited | Lit lettering |
| `--gp-light-bg` | transparent | Lens fill |
| `--gp-text-glow` | none | CSS text shadow around letters |
| `--gp-shape-glow` | none | CSS `drop-shadow()` filter around a symbol |
| `--gp-outer-glow` | none | CSS box shadow outside the lens |

The [shared light properties](../frontend/shared/primitives/illumination.css) apply to a direct `.gp-layer-content > .gp-layer-illuminated.gp-lit` inside a layered button or lamp. Put both classes on that wrapper to fade the lettering, lens and glows together. If only selected SVGs should fade, put `gp-lit` on those images instead. They share one brightness and get the opacity fade alone. Nesting two fades multiplies their opacity. Allow space for the outer glow and avoid clipping it on a parent.

For a pressable version, use a native `button type="button"`, change the primitive type to `button`, and keep the same inner markup and skin. Use the [button mounting guide](UI_PRIMITIVES.md) to handle presses independently of brightness. For a bare LED, omit the markings and leave the illuminated span empty. See the [Panel Studio examples](../aircraft/_examples/frontend/skins/lamps.css).

---

### Choosing a glow for a lamp or button

Use the same properties on either primitive. In [Panel Studio](../panel_studio/README.md), open **Lamp** and turn each effect off and on to compare the results.

- **Text glow** follows each letter. Look at NAV ARM and FAIL. The dark green or amber rectangle behind the words comes from `--gp-light-bg`. Turning off **Lens illumination** leaves the glowing letters visible.
- **Symbol glow** follows the opaque parts of an arrow or icon. Leave the illuminated wrapper transparent and put the shape inside it. If you clip the wrapper itself, you also cut off the glow. An opaque background on the wrapper makes the whole rectangle glow.
- **Outer glow** casts light around the entire lens, including its rounded corners. Look at the EXEC strip, MASTER WARNING and MASTER CAUTION. The warning examples combine white text glow with a colored lens and a matching halo on the surrounding panel.

**Brightness** fades the entire illuminated layer. Each glow has a separate **Strength** slider for its opacity and **Spread** slider for its blur radius. At 100% spread the preview uses the skin's original blur radius. At 200% it doubles that radius. This slider adjusts blur, not the optional fourth length in CSS `box-shadow`.

For example, apply this skin to the text annunciator above to light the whole lens red. The first two zeros center each shadow. Increase the third length to soften and widen it, or increase the color's alpha to make it stronger.

```css
.master-warning {
  --gp-light-color: #fff4ea;
  --gp-light-bg: #a21b1b;
  --gp-text-glow: 0 0 7cqh rgb(255 230 210 / 65%);
  --gp-outer-glow: 0 0 20cqh rgb(255 65 65 / 65%);
}
```

For a directional arrow or icon, prefer a paired unlit/lit static SVG (like `aircraft/c130j/frontend/skins/cockpit/chevron-left-{unlit,lit}.svg`) instead of CSS `clip-path` polygons:

```html
<span class="gp-layer-content">
  <span class="gp-layer-markings">
    <img class="gp-svg-layer" src="/aircraft/<id>/static/skins/cockpit/arrow-unlit.svg" alt="" draggable="false">
  </span>
  <span class="gp-layer-illuminated gp-lit">
    <img class="gp-svg-layer" src="/aircraft/<id>/static/skins/cockpit/arrow-lit.svg" alt="" draggable="false">
  </span>
</span>
```

```css
.turn-arrow {
  --gp-light-bg: transparent;
  --gp-shape-glow: drop-shadow(0 0 10cqh rgb(52 224 88 / 90%));
}
```

## Primitive #5: `screen`

The root is the visible display area. It defaults to solid black, clips its children at the corners and isolates blending from the surrounding panel. Put the bezel outside the root. Size the root to match the instrument's aspect ratio.

### Layer order

All layers are optional direct children. Each covers the entire screen.

| Layer | Use | Blend and filter properties |
| --- | --- | --- |
| `.gp-layer-bg` | Glass texture above the root color | `--gp-bg-blend` |
| `.gp-layer-media` | An image, video or live canvas | `--gp-media-blend`, `--gp-media-filter` |
| `.gp-layer-content` | HTML readouts or a custom instrument | `--gp-content-blend`, `--gp-content-filter` |
| `.gp-layer-overlay` | Scan lines, reflection or mask | `--gp-overlay-blend`, `--gp-overlay-filter` |

Blend modes default to `normal` and filters to `none`. Each layer blends with the combined result below it. A filter affects only the layer it belongs to. The overlay lets pointer input pass through to interactive content.

### Example with an exported image and HTML readout

```html
<div class="gp-layered nav-display" data-gp-type="screen" data-gp-id="nav-display">
  <canvas class="gp-layer-media" width="800" height="600"></canvas>
  <div class="gp-layer-content"><span>RNG 20 NM</span></div>
</div>
```

```css
/* The containing panel supplies the reference width. */
.nav-display {
  width: 32cqw;
  height: 24cqw;
  --gp-radius: 1cqw;
  --gp-screen-bg: #17382c;
  --gp-media-blend: screen;
  --gp-media-filter: contrast(110%) brightness(95%);
  --gp-screen-fit: contain;
}
.nav-display > .gp-layer-content {
  padding: 4cqw;
  color: #85ffa6;
  font: bold 4cqw monospace;
}
```

Mount the root once using the [screen contract](UI_PRIMITIVES.md#rendering). The aircraft supplies the frames and updates the text. For HTML alone omit the canvas. For a still image or video, replace the canvas with an `img` or `video` carrying the same class. The default fit, `fill`, stretches the source to the screen. Use `contain` to show all pixels at their original proportions or `cover` to fill the screen by cropping. Match the source and display aspect ratios when HTML must line up with image features.

### Choosing a blend mode

In Panel Studio, select **Screen → Media**. Pick a glass color and compare the **Media** blend modes. The sample uses an opaque black canvas. **Hybrid** adds HTML in the corners. **HTML** hides the image entirely. Use **Local screenshot** to try your own PNG, JPEG or WebP without uploading it. Reset keeps your image. **Use sample** releases it.

- **Normal** preserves the feed. Opaque black hides the glass.
- **Screen** lets black reveal the glass and brightens intermediate colors. White stays white. Start here for luminous symbols on a dark display.
- **Lighten** keeps the higher value in each color channel. Try it when Screen washes out the image.
- **Plus-lighter** adds channel values and can clip highlights. The workbench only lists modes the browser supports.
- **Multiply** keeps black and lets white reveal the background. Use it for dark markings on a light LCD.

Blending affects every pixel, including dark areas inside symbols. It cannot distinguish black artwork from the black background. Test with the rest of the panel visible and check the dimmest lettering before choosing a filter.

---

## Primitive #6: `fixed_display`

Use this primitive for a row of physical digit windows. The glass and all character centers stay fixed as the value changes. Use [screen](#primitive-5-screen) for free-form pages. See [Fixed-length readouts](UI_PRIMITIVES.md#fixed-length-readouts) for the formatting attributes.

### Bundled display fonts

The shared base stylesheet loads these fonts locally. Set `--gp-display-font: var(--font-dot-square);` on the readout, or use the same token with `font-family` inside an HTML screen. Try **Examples → Digits → Status** and enter `A1.23` to compare letter shapes and punctuation.

| CSS token | Font | Suggested use |
| --- | --- | --- |
| `--font-dot-square` | Matrix Mono Screen | Square-dot character windows |
| `--font-dot-round` | Matrix Mono Print | Round-dot character windows |
| `--font-seven-seg` | DSEG7 Classic | Numeric instruments |
| `--font-fourteen-seg` | DSEG14 Classic | Segmented letters and digits |
| `--font-sixteen-seg` | Sixteen Mono | Alphanumeric option windows |
| `--font-display` | B612 Mono | Plain monospaced text |

Use a matrix font with `cell` for a full-width period, and `between` when a segmented display lights a separate decimal. Check the characters required by each instrument. These general-purpose fonts do not supply aircraft-specific channel abbreviations or custom symbols.

Sources: [Matrix Sans v1.820](https://github.com/FriedOrange/MatrixSans/releases/tag/v1.820), [DSEG 0.46.0](https://www.npmjs.com/package/dseg/v/0.46.0) and [Sixteen](https://github.com/StuffJackMakes/Sixteen-Font/tree/84cf1630b762243f70faa243bf2d3c03073dc2ce). See the [bundled font notices](../frontend/fonts/OFL.txt).

### Building a barometer

Size the root inside your panel. Mount it once and supply the reading as a number or a numeric string. The runtime creates the cells. Do not create individual digits in the aircraft script.

```html
<div class="gp-layered pressure" data-gp-type="fixed_display" data-gp-id="pressure"
     data-gp-length="4" data-gp-format="number" data-gp-pad="zero"
     data-gp-decimals="2" data-gp-decimal-mode="between"></div>
```

```css
/* The panel is the size container for the glass. Its children use the glass height. */
.pressure {
  width: 16cqw;
  height: 6cqw;
  --gp-display-font: var(--font-seven-seg);
  --gp-display-color: #70eaff;
  --gp-display-glow: 0 0 6cqh #4ddfff77;
  --gp-inactive-glyph: "8";
  --gp-inactive-color: #102124;
}
```

```js
import {mount} from "/static/shared/primitives.js";

const root = document.querySelector('[data-gp-id="pressure"]');
if (!(root instanceof HTMLElement)) throw new Error("Missing pressure readout");
const pressure = mount(root);
pressure.setState({text: "29.9", lit: 0.8}); // 29.90
pressure.setState({text: 30});              // 30.00 at the same brightness
```

### Layers and decimal points

1. The root provides the glass color. Add an optional `.gp-layer-bg` for a texture. The inactive glyph in each cell stays visible with the power off.
2. The runtime owns `.gp-layer-content`. Each `.gp-cell` contains a centered glyph and a boundary marker. Brightness affects both. CSS draws frames and ribs without moving the character centers.
3. Place permanent markings on `.gp-layer-overlay`. The runtime preserves this layer. For a painted dot, use fixed precision with right alignment and `data-gp-decimal-mode="none"`. For equal cells filling the glass, place the dot at **(cells − decimal places) / cells** of the glass width. With padding or a narrower fixed pitch, measure that fraction from the start of the actual cell group across its occupied width. For six digits and three fractional places, that is 50%. The [radio skin](../aircraft/_examples/frontend/skins/fixed_display.css) uses a CSS circle on the center rib.
4. A red border and exclamation mark always flag overflow. Reserve room above the glass for the badge and avoid clipping the parent. Numbers keep the rightmost cells. Text keeps the leftmost cells. The warning clears automatically when the reading fits.

| Input | Cells | Precision | Point mode | Result |
| --- | --- | --- | --- | --- |
| `29.9` | 4 | 2 | `between` | Four digits and an illuminated point between cells 2 and 3 |
| `29.9` | 5 | 2 | `cell` | The point occupies cell 3 |
| `118.3` | 6 | 3 | `none` | The digits read 118300 under a painted point |
| `"12.30"` | 4 | auto | `between` | The point follows cell 2 and the final zero stays visible |

### Skin properties

| Properties | Purpose |
| --- | --- |
| `--gp-display-bg`, `--gp-radius` | Glass color and corner radius |
| `--gp-display-font`, `--gp-display-size` | Font family and size. Use a font that contains all required glyphs. |
| `--gp-cell-width`, `--gp-display-pad`, `--gp-cells-align` | Preferred cell pitch capped at the available width per cell (e.g. `calc(13 * var(--gp-unit))` to lock identical digit spacing across different-length readouts inside a `.gp-panel`), inline window padding, and cell-group alignment (`center`, `start`, `end`). Defaults to dividing the full window width evenly (`100% / --gp-count`). |
| `--gp-display-color`, `--gp-display-glow` | Lit color and shadow, such as `0 0 6cqh #70eaff77` |
| `--gp-inactive-glyph`, `--gp-inactive-color` | Quoted background character and tint. Omit for plain text. |
| `--gp-cell-bg`, `--gp-cell-frame` | Individual window fill and inset box shadow |
| `--gp-cell-gap`, `--gp-divider-width`, `--gp-divider-color` | Space around windows and the width and color of ribs |
| `--gp-decimal-size`, `--gp-decimal-x`, `--gp-decimal-bottom` | Diameter, horizontal adjustment and height above the bottom edge for illuminated boundary points |

In Panel Studio, choose **Examples → Digits**. Try `12345` on Heading to see the warning. Compare Baro and Radio at zero brightness to see the difference between a lit point and a permanent marking.

---

## Selectors, encoders and dials

Choose the behavior first, then choose the artwork. A scroll wheel (thumbwheel) is a way to draw either an encoder or a dial. See the [interaction design](UI_PRIMITIVES.md#selector-encoder-and-dial-design) for gesture rules and links to the current API.

| Control | What moves | Rotary artwork | Linear artwork |
|---|---|---|---|
| Selector | One of a fixed set of positions | Pointer snaps to a marked angle | Handle snaps to a marked position |
| Encoder | Unlimited clicks in either direction | Knob snaps by a fixed angle per click | Drum jumps by the distance required for one click |
| Bounded dial | A continuous value between two limits | Pointer turns smoothly through an arc | Drum rolls smoothly and a marker tracks the value |
| Relative dial | Unlimited fractional adjustments | Grip rotates smoothly | Tread rolls continuously with the finger |

A mode knob that wraps from its last label to its first is still a selector. A heading knob that sends clicks to a separate display is an encoder, even when that display wraps at 360°. A brightness wheel with a minimum and maximum is a dial.

Keep the housing and panel markings stationary. Move only the knob, handle or drum. For selectors, align the pointer and labels using the [same position coordinates](#stationary-panel-markings). For dials, map the minimum and maximum values to the two ends of the visible travel.

### Building a linear selector

Place a stationary track in `.gp-layer-bg` and a moving head in `.gp-layer-dynamic` directly inside the layered selector. Size the head in the skin. Shared CSS centers it on the active detent along the vertical or horizontal axis. The FAN example turns the MASTER grip SVG 90° to point at the labels. Both controls use the same lighting classes.

### Building a rotary selector

The [MASTER example](../aircraft/_examples/studio/panels.html#tpl-panel-selectors) has one dynamic layer. The circular base and raised grip rotate together. Inside a circular selector with class `gp-layered`, use this structure.

```html
<span class="gp-layer-dynamic">
  <span class="gp-dynamic-part master-base gp-bevel gp-cast-shadow">
    <img class="gp-svg-layer" src="base.svg#art" alt="" draggable="false">
  </span>
  <span class="gp-dynamic-part master-grip gp-bevel gp-cast-shadow">
    <img class="gp-svg-layer" src="grip.svg#art" alt="" draggable="false">
  </span>
</span>
```

Draw the pointer toward twelve o’clock. For vector rotation, use square canvases, give each external SVG root `id="art"` and append `#art` to its same-origin URL. When mounted, the selector replaces each marked image with an SVG viewport that references the external artwork through `<use>`. It rotates those vector instances around the shared pivot. Images without the fragment use CSS rotation. Style the wrapper or `.gp-svg-layer` so the styles still apply after mounting.

The [example skin](../aircraft/_examples/frontend/skins/f16_master.css) applies directional highlights and shadows separately to the stationary base and grip wrappers. Keep both faces solid and the area outside each shape transparent so the filters follow its outline.

### Optional silhouette lighting

Dynamic lighting is built from three shared pieces: [`bevel.svg`](../frontend/shared/primitives/bevel.svg), [`lighting.css`](../frontend/shared/primitives/lighting.css), and [`lighting.js`](../frontend/shared/primitives/lighting.js). Both effects operate on an element's rendered alpha silhouette, so they respect curved shapes and transparent holes automatically:

- **`.gp-bevel`** applies the shared SVG inner-bevel filter (`#gp-inner-bevel`), which blurs `SourceAlpha`, shifts it in opposite directions to carve a white top-left highlight (`flood-opacity: 0.36`) and black bottom-right shadow (`0.48`), and composites both `atop` the artwork.
- **`.gp-cast-shadow`** applies a CSS `filter: drop-shadow(...)` outside the silhouette. The default offset is `1cqmin 3cqmin`, blur is `2cqmin`, and color is `#000a`. Override `--gp-shadow-offset`, `--gp-shadow-blur`, and `--gp-shadow-color` in the skin.
- **Combining both (`.gp-bevel.gp-cast-shadow`)** chains the SVG bevel filter and the CSS `drop-shadow` on that element.

Both classes are opt-in and can be placed on **any** element — not only moving or dynamic layers. You can toggle `.gp-bevel` and `.gp-cast-shadow` independently per child element in HTML (for example, on a static bezel layer while leaving `.gp-layer-content` unlit). Keep two scoping details in mind:

- **Cast shadows override per element:** `--gp-shadow-offset`, `--gp-shadow-blur`, and `--gp-shadow-color` are plain CSS, so two elements inside the same control can use different shadow distances (like `.gp-raised` on a dual encoder's upper knob).
- **Inner bevel tokens currently scope to the control root:** `refreshBevel(root)` in [`lighting.js`](../frontend/shared/primitives/lighting.js) reads `--gp-bevel-x`, `--gp-bevel-y`, `--gp-bevel-blur`, `--gp-bevel-light`, and `--gp-bevel-dark` from the control root and creates one local filter whose `--gp-inner-filter` inherits to all `.gp-bevel` descendants inside that control. If two children inside the same control need different bevel depths, they currently share that root override.

#### Keeping moving artwork crisp

For rotating artwork, apply the classes to a **stationary wrapper** around the moving artwork with `overflow: hidden`, and size that wrapper to fit the visible shape at every angle. Otherwise the transparent corners of a rotated square image can enlarge the filter area and change the bevel width. The MASTER grip uses a slightly larger wrapper to clear its rectangular tail. Use a dedicated wrapper if the element already has its own CSS `filter`.

Neither effect changes layout or the touch target. Allow room for the cast shadow because an ancestor with clipped overflow can cut it off.

#### When to use dynamic lighting (and when not to)

| Use case | Recommended approach | Why |
| :--- | :--- | :--- |
| **Rotating or sliding parts** (knobs, selectors, encoders, levers) | **Dynamic lighting** on a stationary wrapper | Baked top-left highlights rotate with the part and break the fixed cockpit light source. |
| **Simple rectangular stationary frames / bezels** (fixed displays, screens, flat caps) | **Plain CSS `border` + `box-shadow`** | Sharpest edges, exact `cqw`/`cqh` units, zero aspect-ratio stretch, and negligible GPU cost on tablets. |
| **Sculpted or recessed stationary bezels & housings** (chamfers, screws, toggle stems entering sockets) | **Keep relief details in the artwork and use shared elevation for cast shadows** | Keep the frame separate from changing display content. |
| **Irregular stationary silhouettes** (rapid prototyping without editing SVG gradients) | **Dynamic lighting on a separate sibling static layer** | Works cleanly as long as you watch for aspect-ratio stretch and never wrap live-updating content (see caveats below). |

Two technical caveats apply whenever you consider dynamic lighting on a stationary part:

1. **Aspect-ratio stretch on non-square elements.** `bevel.svg` uses `primitiveUnits="objectBoundingBox"`, which scales `dx` as a percentage of element **width** and `dy` as a percentage of element **height** independently. On a roughly square knob or button, `1.2% × 1.6%` looks even; on a wide `4:1` display bezel, `1.2%` of width is 4× wider in pixels than `1.2%` of height, making the side rims look noticeably chunkier unless you compensate `--gp-bevel-x` and `--gp-bevel-y`.
2. **Tablet GPU cost if wrapping live content.** Both `feGaussianBlur` and `drop-shadow()` force the browser to rasterize and re-filter the element's alpha channel whenever anything inside it changes. **Never** put `.gp-bevel` or `.gp-cast-shadow` on a wrapper containing fast-updating digits (`.gp-layer-content`) or a live `<canvas>` / `screen` — besides lighting the digits themselves, it forces the tablet GPU to re-blur the whole display on every frame update. Keep dynamic lighting on a separate **sibling** static layer instead.

In Panel Studio, use the **Dynamic Lighting (Bevel & Shadow)** section on any selected primitive to preview `.gp-bevel` and `.gp-cast-shadow` toggles and tune their CSS tokens interactively. Note that the Studio preview checkboxes currently toggle lighting control-wide rather than per individual layer node in the **Layers** tree.

### Encoder feedback

Open **Encoders** in Panel Studio. The HDG knob and ALT drum both use the [shared encoder](UI_PRIMITIVES.md#mounting-an-encoder). The inspector shows the net clicks since reset. Rotary click angle is independent of drag sensitivity. On a linear encoder the same click travel determines both the drag threshold and the visible step.

#### Building a rotary encoder from SVGs

1. Draw the [base](../aircraft/_examples/frontend/assets/f16_master/base.svg) and [grip](../aircraft/_examples/frontend/assets/encoder/grip.svg) in separate files if the grip casts a shadow onto the base. A one-piece knob needs only one file. Keep the area outside each silhouette transparent.
2. Give both SVG roots `id="art"` and the same square `viewBox`. For example, the pivot of `0 0 240 240` is (120, 120). Leave enough clearance for the grip to turn through a full circle. Keep the grip centered when exporting the file.
3. Reference the same-origin files with `#art` so GlassPad rotates the vector shapes inside stationary lighting wrappers. Both wrappers belong to one **Dynamic** layer. Omit the second wrapper for a one-piece knob.

```html
<div class="gp-layered" data-gp-type="encoder" data-gp-id="heading"
     data-gp-variant="circular" data-gp-degrees="12" aria-label="Heading">
  <span class="gp-layer-dynamic">
    <span class="gp-dynamic-part gp-bevel gp-cast-shadow">
      <img class="gp-svg-layer" src="base.svg#art" alt="" draggable="false">
    </span>
    <span class="gp-dynamic-part gp-raised gp-bevel gp-cast-shadow">
      <img class="gp-svg-layer" src="grip.svg#art" alt="" draggable="false">
    </span>
  </span>
</div>
```

Give the root equal width and height in your panel CSS. Use the grip shape to show movement. An endless encoder has no absolute position to mark with a pointer. The unitless `--gp-click-degrees` overrides `data-gp-degrees` (default 12). A perfectly symmetrical four-arm grip looks unchanged after a 90° step, so choose a smaller angle.

#### Building a linear encoder from SVGs

1. **Background** — Draw the optional [slot](../aircraft/_examples/frontend/assets/encoder/slot.svg) at the full control size.
2. **Dynamic** — Draw one seamless [tread tile](../aircraft/_examples/frontend/assets/encoder/tread.svg). The example contains a single rib. Your tile can contain any pattern. Use `preserveAspectRatio="none"` so it fills the strip width and repeat length. Match the top and bottom edges for vertical travel or the left and right edges for horizontal travel.
3. **Overlay** — Draw optional [curved shading](../aircraft/_examples/frontend/assets/encoder/curvature.svg) on a transparent canvas covering the entire visible drum. Keep it separate from the tile so highlights stay fixed while the artwork moves.

Give the root explicit dimensions with the long side along the travel axis. The [shared stylesheet](../frontend/shared/primitives/encoder.css) clips both `.gp-layer-dynamic` and the top-level `.gp-layer-overlay` to the same barrel shape. For horizontal travel, add `data-gp-axis="horizontal"` and supply artwork drawn for that orientation.

```html
<div class="gp-layered" data-gp-type="encoder" data-gp-id="course" data-gp-variant="linear" aria-label="Course">
  <img class="gp-layer-bg gp-svg-layer" src="slot.svg" alt="" draggable="false">
  <span class="gp-layer-dynamic gp-bevel gp-cast-shadow">
    <span class="gp-drum-strip"></span>
  </span>
  <img class="gp-layer-overlay gp-svg-layer" src="curvature.svg" alt="" draggable="false">
</div>
```

Set the image directly in the aircraft stylesheet, as in the [example skin](../aircraft/_examples/frontend/skins/encoder.css). Use a background image for the moving strip so the browser can tile the same SVG across the whole window.

```css
[data-gp-id="course"] {
  /* Ten clicks per slot, independent of the rib spacing. */
  --gp-drum-period: 38cqmin;
  --gp-click-travel: 10;
}
[data-gp-id="course"] .gp-drum-strip {
  background-image: url("../assets/tread.svg");
}
```

#### Checking your encoder in Panel Studio

Select any encoder in your own Studio pack. The universal **Layers** tree groups the encoder's DOM layers and individual SVGs (including rotor parts, drum strip, and overlay) with per-node visibility toggles, hover outlines, and a **Bounds** toggle. The universal **Dynamic Lighting (Bevel & Shadow)** section exposes the bevel and shadow preview toggles and tuning tokens. CSS fields read the selected skin, **Copy CSS** exports only changed properties for the control root, and **Reset to skin** restores the original styles and clears the click counter.

| Inspector group | Properties on the encoder root |
|---|---|
| Drum shape | `--gp-drum-side` and `--gp-drum-end` leave room around the wheel. `--gp-drum-taper` and `--gp-drum-curve` shape the elliptical 3D narrower ends, and `.gp-layer-bg` automatically narrows along the cross-axis to hug those ends (overridable with `--gp-slot-side`). |
| Artwork movement | `--gp-drum-period` sets the length of one SVG repeat. `--gp-click-travel` sets the percentage of visible slot length per click (default 5). |
| Inner bevel | `--gp-bevel-x`, `--gp-bevel-y` and `--gp-bevel-blur` are unitless percentages of the filter box. `--gp-bevel-light` and `--gp-bevel-dark` are opacity percentages from 0 to 100. |
| Cast shadow | Use `--gp-shadow-offset` (two lengths), `--gp-shadow-blur` and `--gp-shadow-color` (including alpha). Raised parts use `--gp-raised-offset`, `--gp-raised-blur` and `--gp-raised-color`. |

Studio refreshes the SVG after edits. In a live panel, set the bevel and click angle before mounting or call `refreshEncoderSkin()` on the wheel handle after changing them.

**Check movement.** A rotary encoder snaps one step per click. A linear encoder jumps by the same distance the finger must travel to send one click. At 10% per click, a drag of 35% advances the tread by 30% in three steps. The remaining 5% counts toward the next click during that gesture. Coasting uses the same steps. A mouse wheel notch moves the tread by one click distance. Keep a jump smaller than half the spacing between identical ribs to avoid apparent backward motion.

### Dial artwork

Size the root in your panel skin. The library maps one absolute value to the artwork during dragging, coasting and simulator updates. See [Mounting a dial](UI_PRIMITIVES.md#mounting-a-dial) for the command and feedback example. Try all three layouts in **Panel Studio → Dials** or copy the [example markup](../aircraft/_examples/studio/panels.html) and [skin](../aircraft/_examples/frontend/skins/dial.css).

**Rotary knob.** Draw the pointer facing up at zero degrees. Use the encoder's 100 × 100 rotor artwork convention with the pivot at (50, 50). Put the pointer on the rotating face. A separate raised grip can have its own lit rotor part.

```html
<div class="gp-layered volume" data-gp-type="dial" data-gp-id="volume"
     data-gp-start="-135" data-gp-sweep="270">
  <span class="gp-layer-dynamic">
    <span class="gp-dynamic-part gp-bevel gp-cast-shadow">
      <img class="gp-svg-layer" src="knob.svg#art" draggable="false" alt="">
    </span>
  </span>
</div>
```

The default start is −135° and the default sweep is 270°, ending at +135°. Positive angles turn clockwise. Use a negative sweep for a counterclockwise scale. The skin can override these numbers with `--gp-dial-start` and `--gp-dial-sweep`.

**Repeating thumbwheel with an optional marker.** Supply a seamless tread SVG. The brightness example uses the default full-slot travel. The tread and marker both follow the finger from bottom to top. Place the marker beside the window in CSS. Omit the image if the wheel has no indicator.

```html
<div class="gp-layered brightness" data-gp-type="dial" data-gp-id="brightness"
     data-gp-variant="linear">
  <span class="gp-layer-dynamic gp-bevel gp-cast-shadow">
    <span class="gp-drum-strip"></span>
  </span>
  <img class="gp-layer-indicator" src="marker.svg" draggable="false" alt="">
</div>
```

```css
.brightness .gp-drum-strip { background-image: url("tread.svg"); }
.brightness .gp-layer-indicator { left: 110%; width: 30%; }
```

For a horizontal wheel, add `data-gp-axis="horizontal"` and set the marker's `top` and height instead. The library moves it from left to right. Place an optional stationary curvature `.gp-layer-overlay` as a top-level sibling after `.gp-layer-dynamic`.

**Endless rotary dial.** Set `data-gp-mode="relative"` on the rotary dial above. The TRIM example in Panel Studio uses the same base and raised grip as INTERCOM and omits the pointer. Drag horizontally to spin it. The inspector shows the last signed change and lets you adjust the output per turn.

**Endless linear dial.** Use a repeating tread without a position marker. PITCH uses the same tread as BRT. See [relative dial commands](UI_PRIMITIVES.md#endless-relative-dials) for sensitivity and direction.

```html
<div class="gp-layered pitch" data-gp-type="dial" data-gp-id="pitch"
     data-gp-variant="linear" data-gp-mode="relative"
     data-gp-scale="-0.5" data-gp-notch="10">
  <span class="gp-layer-dynamic gp-bevel gp-cast-shadow">
    <span class="gp-drum-strip"></span>
  </span>
</div>
```

**Single strip with a painted line.** Draw the ribs and line in one SVG so they move together. Center the line in the file. Use `preserveAspectRatio="none"` on the SVG to fill the computed strip dimensions. The drum clips the excess at both ends.

```html
<div class="gp-layered turn" data-gp-type="dial" data-gp-id="turn"
     data-gp-variant="linear" data-gp-axis="horizontal"
     data-gp-min="-1" data-gp-max="1" data-gp-margin="3">
  <span class="gp-layer-dynamic gp-bevel gp-cast-shadow">
    <img class="gp-drum-surface gp-svg-layer" src="turn.svg" draggable="false" alt="">
  </span>
</div>
```

Both linear settings use numbers in percent of the visible drum length. CSS overrides the matching attribute.

| Attribute | Skin property | Default | Effect |
|---|---|---|---|
| `data-gp-surface-travel` | `--gp-surface-travel` | 100 | Drag distance for the full range before painted margins. At 200, a one-slot drag changes the value by half the range. Leave at 100 for a painted line that crosses the window. |
| `data-gp-margin` | `--gp-dial-margin` | 0 | Inset at each end for the marker center or painted line, clamped to 0–50. Repeating tread motion stays independent. |

The tread follows the pointer until the dial hits a stop. A separate marker follows the value, so it moves with the finger only with full-slot travel and zero margin. A painted strip ignores margins that would leave no travel.

For a single strip, add the visible length to the travel remaining after both margins. With a 100-unit window and zero margin, draw a 200-unit strip. The line center reaches each edge, so half its width disappears there. For a 6-unit line, a 3% margin keeps the full line visible. Travel becomes 94 units and the SVG is 194 units long. Both versions still send the full aircraft range.

## Static artwork

Use `static_artwork` for stationary panel features such as a faceplate, printed diagram or decal. The simplest version needs only a sized root and one image. Omit any layers you don't need.

```html
<div class="gp-layered plate" data-gp-type="static_artwork" data-gp-id="plate">
  <img class="gp-layer-bg gp-svg-layer" src="plate.svg" alt="" draggable="false">
  <div class="gp-layer-markings">FLIGHT CONTROL</div>
  <img class="gp-layer-overlay gp-svg-layer" src="fasteners.svg" alt="" draggable="false">
</div>
```

```css
.plate {
  width: 54cqh;
  height: 18cqh;
  /* Optional solid plate finish (no baked SVG bevel/shadow needed): */
  --gp-cap-bg: #25292d;
  --gp-bevel: 1.5;
  --gp-elevation: 0.8;
  --gp-radius: calc(3 * var(--gp-unit));
}
.plate .gp-layer-markings {
  display: grid;
  place-items: center;
  font: 600 20cqh/1 var(--font-key-cond);
  color: #e8e6d8;
}
```

The panel sizes the root. Inside it, the lettering scales with the plate. Match the external SVGs' aspect ratios and coordinate systems so their edges line up. Multiple images can share a layer. Put the images in a layer wrapper and order them from back to front. Give informative images meaningful alternative text when the same information isn't already present in HTML.

The artwork passes touches through to controls underneath. Keep buttons and other interactive controls as siblings. Plain artwork needs no commands or feedback. Mount it for shared weathering, lighting or marking layout.

Open **Artwork** in Panel Studio to inspect the [example plate](../aircraft/_examples/studio/panels.html#tpl-panel-artwork). Toggle the two SVGs and HTML lettering independently in **Layers**. The [skin](../aircraft/_examples/frontend/skins/identification.css) controls the typography.

## Controls without finished skins

The shared runtime accepts gauges. Supply their artwork and bind it to the [rendering hooks](UI_PRIMITIVES.md#rendering). The proposed `indicator` has no runtime support.

- **`indicator`** *(planned output)* — selects one piece of artwork for each named position of a mechanical or magnetic flag. No runtime support yet.
- **`gauge_radial`** *(Output, non-interactive)* — rotating needle/pointer indicator (`--gp-angle`).
- **`gauge_linear`** *(Output, non-interactive)* — linear bar/tape fill or sliding pointer (`--gp-value`).
