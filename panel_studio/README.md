# Panel Studio

[Build your first panel](../docs/UI_GETTING_STARTED.md) · [Shared settings and aircraft responsibilities](../docs/UI_PRIMITIVE_VISUALS.md#what-to-configure-in-the-shared-library) · [Choose a control](../docs/UI_GETTING_STARTED.md#choose-by-what-the-pilot-does) · [Visual catalog](../docs/UI_PRIMITIVE_VISUALS.md)

Start the local server for desktop and tablet previews. Panel Studio uses browser modules and discovers Studio Packs dynamically, so opening the HTML file directly from disk will not work.

From the repository root, activate your Python virtual environment or conda environment, then run:

```sh
python -m pip install -r requirements.txt
python panel_studio/serve_studio.py
```

Optional flags: `--host 0.0.0.0` and `--port 8130` (default).

- On the computer, open [Panel Studio](http://localhost:8130/).
- Try the [feedback examples](http://localhost:8130/feedback.html) to compare button, switch, and wheel behavior.
- On a tablet, open `http://<computer-LAN-IP>:8130/`. On iPad, use Safari's **Share → Add to Home Screen** for a standalone window.

Keep the server running while testing. Press **Ctrl+C** in the terminal to stop it. Panel Studio shares port 8130 with GlassPad by default, so run only one at a time or pass `--port`.

---

## How Panel Studio Works

Panel Studio models GlassPad's 3-layer frontend hierarchy:

1. **Primitives** (`[data-gp-type="..."]`) — individual controls and readouts (`button`, `rocker`, `switch`, `selector`, `encoder`, `dial`, `lamp`, `screen`, `fixed_display`, etc.).
2. **Panels** (`.gp-panel`) — self-contained, fixed-aspect-ratio hardware units that scale uniformly via container-relative units (`cqw`, `cqh`, `cqmin`, `%`).
3. **Page Layout** — one or more panels arranged together for a tablet screen.

The top bar has only **two selections**: **which pack/aircraft** (`#pack-select`) and **which panel** (`#panel-tabs`). Every `[data-gp-type]` primitive on the loaded panel auto-mounts with the author's real CSS **untouched**, and whichever primitive you touch last becomes active in the right-hand **Inspector** (including output primitives like `lamp` and `fixed_display`, via click hit-testing or the **Selected Control** dropdown).

Use the viewport aspect selector (`Fit`, `iPad 4:3`, `Tablet 16:10`, `16:9`, `Portrait 3:4`) and **Panel scale** slider to verify uniform scaling across screen shapes.

---

## Loading Your Own Aircraft Panels (Studio Packs)

For a live aircraft, follow the [aircraft starter](../docs/ADDING_AIRCRAFT.md#single-source-of-truth-panel-studio-integration). Keep the template in `frontend/index.html`. Both the aircraft page and Studio read it. Studio mounts the controls for inspection without running the aircraft's `app.js`. Test commands and simulator feedback on the live page.

### Minimal `pack.json`

Save this as `aircraft/my_id/studio/pack.json`. Replace `my_id` with the aircraft folder name. Match the template ID, aspect ratio and stylesheet order to the live page. Scope styles to your panel so they also work in the preview frame.

```json
{
  "name": "My Aircraft",
  "kind": "aircraft",
  "stylesheets": ["/aircraft/my_id/static/styles.css"],
  "templates": "/aircraft/my_id/static/index.html",
  "panels": [
    {
      "id": "main",
      "tabLabel": "MAIN",
      "title": "Main panel",
      "template": "cockpit",
      "aspect": "1000 / 625"
    }
  ]
}
```

Compare the [C-130J pack](../aircraft/c130j/studio/pack.json) with its [live template](../aircraft/c130j/frontend/index.html). The [Examples pack](../aircraft/_examples/studio/pack.json) uses a separate `./panels.html` because it only runs in Studio. Keep any artwork your aircraft needs in its own `frontend/` folder. The live server does not register `_examples`.

### Supported Panel Fields

| Field | Required | Description |
| --- | --- | --- |
| `id` | Yes | Unique panel ID within the pack. |
| `tabLabel` | No | Short top-bar tab label (defaults to `title`). |
| `title` | Yes | Heading shown above the stage. |
| `hint` | No | Helper text beside the stage heading. |
| `template` | Yes | ID of a `<template id="...">` inside the `templates` HTML file. |
| `aspect` | No | Fixed panel aspect ratio such as `"16 / 10"` or `"4 / 3"`. |
| `sizing` | No | `"panel"` (default when `aspect` is set; scales uniformly inside the viewport) or `"fill"` (fills stage for multi-panel page compositions). |
| `stylesheets` | No | Extra CSS URLs loaded only when this panel is active. |
| `backdrop` | No | Optional `{ "color": "#...", "texture": true/false }` override. |
| `downOverrides` | No | Optional map of `{ "<data-gp-id>": "<template-id>" }` for testing button `.gp-layer-down` SVGs. |
| `screenModes` | No | Optional map of `{ "<data-gp-id>": ["media", "html", "hybrid"] }` for `screen` `data-demo` tabs. |

### Non-Destructive Inspector & Deep Links

- Sliders read the control's computed CSS (`getComputedStyle`) when selected and only write inline overrides when you adjust them.
- **Reset to skin** clears inline overrides and restores the original `data-*` attributes from your template.
- **Copy CSS** copies only the custom properties you overrode, ready to paste into your stylesheet.
- Every primitive automatically gets the shared inspector sections below its type-specific controls: a collapsible **Layers** tree (layer groups and individual SVGs with visibility toggles, stage hover highlight, and **Bounds**), **Dynamic Lighting (Bevel & Shadow)**, **Elevation** and **Weathering** where supported, and **Panel Markings** (when placed inside a `.gp-assembly` with `.gp-strip` siblings).
- Tap **↻** to reload Panel Studio (including shared scripts, styles, and packs).
- URL query parameters preserve your view: `?pack=<id>&panel=<panel-id>&control=<data-gp-id>`.
- See [aircraft/_examples/studio/pack.json](../aircraft/_examples/studio/pack.json) and [aircraft/_examples/studio/panels.html](../aircraft/_examples/studio/panels.html) for a complete working reference.

---

## Implementing a New Primitive Type in Panel Studio

Register a new type in [the shared runtime](../frontend/shared/primitives.js) first. A supported type without a dedicated inspector uses the fallback inspector ([`inspectors/generic.js`](inspectors/generic.js)) and still receives the universal **Layers**, **Dynamic Lighting**, and **Panel Markings** sections. Add a dedicated inspector when a new primitive has interactive states, physics, or CSS tokens that authors should be able to test and discover interactively.

### Inspector Design Philosophy

Panel Studio's sidebar has two jobs: **let authors test how a primitive behaves** and **make every tunable CSS token and `data-gp-*` attribute discoverable without reading source code**.

1. **Stay non-destructive.** Never clobber author CSS or `data-*` attributes during `mountControl()` or `select()`. Read starting values from `ctx.stage.getComputedStyle(control.el)` and apply edits only through `setOverride(control, prop, value)` when the user actually adjusts a control.
2. **Do not duplicate what the shell already provides.** Below each primitive's own `<section data-ctrl-panel="...">`, [`workbench.js`](workbench.js) automatically renders `#shared-inspector-sections` using [`inspectors/appearance.js`](inspectors/appearance.js):
   - **Header bar:** Selected control dropdown, **Selection outline**, **All bounds**, **Reset to skin** (restores `initialInlineStyle`, `initialDataset`, and calls `resetSharedInspectors()`), and **Copy CSS**.
   - **Layers** (`inspectLayerTree`) — DOM-backed collapsible tree of layer groups and individual SVGs/images with per-node visibility toggles, stage hover highlight, and the **Bounds** overlay checkbox.
   - **Dynamic Lighting (Bevel & Shadow)** (`inspectDynamicLighting`) — `.gp-bevel` and `.gp-cast-shadow` preview toggles plus `--gp-bevel-*`, `--gp-shadow-*`, and `--gp-raised-*` token controls. See [when to use dynamic lighting](../docs/UI_PRIMITIVE_VISUALS.md#optional-silhouette-lighting).
   - **Panel Markings** (`inspectMarkings`) — automatically shown when the control sits inside a `.gp-assembly` with sibling `.gp-strip` labels or connectors.
3. **What belongs inside a primitive-specific inspector:**
   - **Live interaction & state simulation (visible at the top):** Mode toggles (e.g., momentary vs. latch, local vs. delayed simulator feedback), force-state buttons, value/brightness sliders, or sample data controls.
   - **Core visual / physics tuning:** The headline controls authors tweak most often (e.g., press motion, seesaw tilt, glow strength/spread, blend mode).
   - **Complete token & attribute reference (collapsed by default):** Put every remaining `--gp-*` CSS variable and `data-gp-*` attribute inside collapsible `<details>` groups built with `inspectProperties()` and `inspectBooleanAttrs()` from [`inspectors/appearance.js`](inspectors/appearance.js). Always show exact token names so authors know the full styling surface.
   - **Telemetry strip (`ctx.setTelemetry(...)`):** Compact live readouts beneath the stage showing current state, active value, click count, or key `data-gp-*` attributes.

### Step-by-Step: Adding an Inspector for `data-gp-type="<kind>"`

1. **Declare the type in [`studio.d.ts`](studio.d.ts).**
   - Add `"<kind>"` to the `StudioPrimitiveKind` union type.
   - If the primitive is a non-interactive output (no native click focus), also add `"<kind>"` to `OUTPUT_TYPES` in [`workbench.js`](workbench.js) so click hit-testing in the stage selects it.

2. **Add the sidebar panel markup in [`index.html`](index.html).**
   - Create `<section class="ctrl-panel hidden" data-ctrl-panel="<kind>">` alongside the existing primitive panels.
   - Include a `<div class="ctrl-stack" data-extra-settings></div>` slot where `select()` can mount collapsible `inspectProperties()` and `inspectBooleanAttrs()` groups dynamically.

3. **Create `panel_studio/inspectors/<kind>.js`.**
   - Export `create<Kind>Inspector()` returning an object that implements the 6 `PrimitiveInspector` methods defined in [`studio.d.ts`](studio.d.ts):
     - `mountControl(control, ctx)` — mount the primitive inside the stage via `ctx.stage.mount(control.el, handlers)` (or `ctx.stage.mountContact(...)`) and wire live interaction without writing inline CSS overrides.
     - `select(control, ctx)` — bind sidebar inputs to `control`, read defaults via `ctx.stage.getComputedStyle(...)`, render collapsible token/attribute groups into `[data-extra-settings]`, and push telemetry via `ctx.setTelemetry(...)`.
     - `resetControl(control, ctx)` — call `clearOverrides(control)`, reset any primitive-specific `control.runtime` state/dataset defaults, and refresh the sidebar if `control` is still selected.
     - `getCssTokens(control, ctx)` — return `formatControlTokens(control, ctx)` (from [`inspectors/helpers.js`](inspectors/helpers.js)) so **Copy CSS** exports only overridden properties.
     - `unselect()` — drain sidebar event listeners registered with `listen(..., cleanups)` and clear temporary dynamic groups **without** stopping live stage interaction.
     - `disposeControl(control)` — release timers, sync bindings, or object URLs stored in `control.runtime` when unloading the panel.
   - **Critical cross-realm rules:** Because panels render inside the isolated `stage.html` `<iframe>`, never use `instanceof HTMLElement` or global `document.querySelector` / `getComputedStyle` on stage nodes. Always go through `ctx.stage` (`mount`, `mountContact`, `query`, `queryAll`, `isEl`, `isCanvas`, `isImg`, `getComputedStyle`, `createObjectURL`, `revokeObjectURL`, `refreshLighting`).
   - **Reuse shared helpers:** Import `listen`, `setOverride`, `clearOverrides`, `formatControlTokens`, and `requireEl` from [`inspectors/helpers.js`](inspectors/helpers.js), and `inspectProperties`, `inspectBooleanAttrs`, and `createFoldSection` from [`inspectors/appearance.js`](inspectors/appearance.js).

4. **Register the inspector in [`workbench.js`](workbench.js).**
   - Import `create<Kind>Inspector` and add `<kind>: create<Kind>Inspector()` to `typedInspectors`.

5. **Add an example & verify.**
   - Add a specimen panel to [`aircraft/_examples/studio/panels.html`](../aircraft/_examples/studio/panels.html) and [`pack.json`](../aircraft/_examples/studio/pack.json) so other developers have a working reference.
   - Run the frontend TypeScript check (`jsconfig.json`) documented in [docs/DEVELOPMENT.md](../docs/DEVELOPMENT.md#frontend-type-checking) and confirm zero diagnostics.
