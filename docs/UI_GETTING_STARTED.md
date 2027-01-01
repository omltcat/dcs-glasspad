# Build your first GlassPad panel

Start with [Panel Studio](../panel_studio/README.md) to try a control without DCS. For a new aircraft, use the [starter files](ADDING_AIRCRAFT.md#single-source-of-truth-panel-studio-integration) to put that same control on a live page.

## Try a control

From the repository root, activate the project environment with the dependencies installed and run

```powershell
conda activate dcs-web-export
python panel_studio/serve_studio.py
```

Open [localhost:8130](http://localhost:8130/), choose **Examples**, then **Buttons**. If GlassPad already uses that port, start Studio with `--port 8131` and open [localhost:8131](http://localhost:8131/).

Press a button. Watch the cap move while the socket stays still. Inspect **Layers** to see where the legend and light sit. Change the cap color and use **Copy CSS** to keep the overrides. You still need the [control markup](../aircraft/_examples/studio/panels.html#tpl-panel-buttons) and any artwork its [skin](../aircraft/_examples/frontend/skins/) uses.

## Choose by what the pilot does

A thumbwheel can send one click at a time or a continuous adjustment. Check the DCS command and feedback before choosing the artwork.

| Cockpit hardware | Shared control | What to connect |
| --- | --- | --- |
| Momentary key, including a lit key | [button](UI_PRIMITIVE_VISUALS.md#primitive-1-button) | Press and release. Drive the light separately from telemetry. |
| Two ends that spring back | [rocker](UI_PRIMITIVE_VISUALS.md#primitive-2-rocker) | Direction and center release |
| Maintained lever or 4-way switch | [switch](UI_PRIMITIVE_VISUALS.md#primitive-3-switch) | Requested and reported positions (`data-gp-axis="4way"` springs back to `center` under `mountDefault`). See [spring-loaded variants](UI_PRIMITIVES.md#holding-a-spring-loaded-switch). |
| Named stops such as OFF, LOW, HIGH | [selector](UI_PRIMITIVES.md#wiring-a-selector) | Detent index or step |
| Knob or drum that sends clicks | [encoder](UI_PRIMITIVES.md#mounting-an-encoder) | Signed count. Update the associated readout separately. |
| Continuous adjustment | [dial](UI_PRIMITIVES.md#mounting-a-dial) | Absolute value with limits or [relative changes](UI_PRIMITIVES.md#endless-relative-dials) |
| Warning light, digit windows, video or text page | [lamp](UI_PRIMITIVE_VISUALS.md#primitive-4-lamp), [fixed_display](UI_PRIMITIVES.md#fixed-length-readouts), [screen](UI_PRIMITIVE_VISUALS.md#primitive-5-screen) | Brightness, formatted value, or aircraft-rendered content |
| Placard or scale | [static_artwork](UI_PRIMITIVE_VISUALS.md#static-artwork) or [markings](UI_PRIMITIVE_VISUALS.md#stationary-panel-markings) | Fixed artwork or labels aligned with a control |

Check the [catalog](UI_PRIMITIVE_VISUALS.md#primitive-catalog) for gaps. Gauges have runtime support but need artwork and styling. A mechanical `indicator` has no registered primitive yet.

## Assemble the first panel

Check [what the library already draws and moves](UI_PRIMITIVE_VISUALS.md#what-to-configure-in-the-shared-library) before writing CSS or JavaScript. For example, choose a rocker’s tilt with `--gp-tilt` and let its lettering follow the face. For a radio readout, set the digit count and decimal mode and pass the reading to the display.

1. Copy the [pack, HTML, CSS and JavaScript starter](ADDING_AIRCRAFT.md#single-source-of-truth-panel-studio-integration). Replace `<id>` throughout with the aircraft folder name. Studio can preview the template before you connect the backend.
2. Keep the `cockpit` template in `frontend/index.html`. The pack selects it by ID. On the live page, `app.js` clones it into the stage before mounting controls. Studio mounts its own preview. Keep the pack's aspect and stylesheet order aligned with the page.
3. Find the TEST key. Its root defines the hit area, its face moves, and its content carries the legend. To change its feel, try `--gp-bevel: 1.5`, `--gp-elevation: 0` or `--gp-wear: 0` on the key. A radius needs a length or percentage, for example `--gp-radius: 8%`. Leave the press animation and pointer handling to the library.
4. To add a light, insert the following inside the key's `.gp-layer-content`, just before the markings. Add the CSS rule to the aircraft stylesheet.

```html
<span class="gp-layer-illuminated gp-lit" aria-hidden="true"></span>
```

```css
/* Put the lit color behind the printed legend. */
.my-panel [data-gp-id="btn-test"] { --gp-light-bg: #b54a12; }
.my-panel [data-gp-id="btn-test"] .gp-layer-illuminated { inset: 8%; }
```

5. In the starter, keep the returned handle by changing `mountDefault(testBtn, …)` to `const testKey = mountDefault(testBtn, …)`. For a local check call `testKey.setLit(true)` after mounting. For live use, replace that line with a call in the state handler using the reported brightness. Include that field in the aircraft payload and its type. The [contact guide](UI_PRIMITIVES.md#connect-the-controls-to-an-aircraft) shows how to keep a lamp independent of a press.

## What belongs in the aircraft

- **Layout and identity.** Use Grid or Flexbox, fonts, labels, colors and clean SVGs. Size the outer panel with `--gp-aspect`. Use [GP units](UI_PRIMITIVE_VISUALS.md#panel-gp-units) on its children. Keep artwork in your aircraft's frontend and replace example asset URLs. The live server does not serve the Examples pack.
- **Commands and feedback.** Assign unique `data-gp-id` values. Mount each control once. Use [mountDefault](UI_PRIMITIVES.md#start-with-the-default-behavior) for ordinary contacts or [mount](UI_PRIMITIVES.md#custom-behavior-with-mount) for other controls. Use [sync](UI_PRIMITIVES.md#synchronizing-a-property) for custom feedback timing. The library handles gestures, motion and shared visual effects.
- **Verification.** Try 4:3, 16:10 and 16:9 in Studio. Check that keys, gaps and legends scale together. On the live page test press, release, feedback and reconnect. Run the [frontend type check](DEVELOPMENT.md#frontend-type-checking) after editing scripts or declarations.

## Working with an AI assistant

Give the assistant the panel reference, physical dimensions or proportions, labels, what each control does when released, and any known DCS mappings. Identify unknowns so the assistant can distinguish a preview from verified simulator behavior.

For implementation, start with [AGENTS.md](../AGENTS.md). Compare the [example templates](../aircraft/_examples/studio/panels.html) with the [C-130J panel](../aircraft/c130j/frontend/index.html) and [command wiring](../aircraft/c130j/frontend/ap_panel.js). Check the [public API](../frontend/shared/primitives.js), [types](../frontend/shared/glasspad.d.ts) and [individual implementations](../frontend/shared/primitives/) before adding custom CSS or gesture code.
