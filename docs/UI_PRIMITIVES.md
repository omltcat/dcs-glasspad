# Building panels with GlassPad primitives

[Build your first panel](UI_GETTING_STARTED.md) · [Shared settings and aircraft responsibilities](UI_PRIMITIVE_VISUALS.md#what-to-configure-in-the-shared-library) · [Choose a control](UI_GETTING_STARTED.md#choose-by-what-the-pilot-does) · [Panel Studio](../panel_studio/README.md)

A panel is ordinary HTML with an aircraft stylesheet and an aircraft script. The tablet needs no editor runtime. For authoring layered primitive visuals, standalone SVG layers, and visual tokens, see [UI_PRIMITIVE_VISUALS.md](UI_PRIMITIVE_VISUALS.md). Load these assets in order, then run the aircraft script after the panel markup exists.

```html
<link rel="stylesheet" href="/static/shared/base.css">
<link rel="stylesheet" href="/static/shared/primitives.css">
<link rel="stylesheet" href="/aircraft/your_id/static/styles.css">
<!-- Put the panel template and stage here. -->
<script src="/static/shared/client.js"></script>
<script type="module" src="/aircraft/your_id/static/app.js"></script>
```

Replace `your_id` with the aircraft ID. Serve aircraft pages over HTTP through GlassPad. [Panel Studio](../panel_studio/README.md) serves the same shared library at `/static/shared/primitives.js`. The browser loads the JavaScript dependencies automatically. Add this import once at the top of your aircraft's `app.js`.

```js
import {mount, mountDefault, sync} from "/static/shared/primitives.js";
```

Use `mountDefault` for common button, rocker and switch behavior. Use `mount` for other primitives or custom input handling. Use `sync` to decide when a displayed value should follow the pilot or DCS. With `client.js` loaded first, the same functions are also available on `window.GlassPad.primitives` after the module loads.

For changes to the shared library, start at [primitives.js](../frontend/shared/primitives.js). The [primitives folder](../frontend/shared/primitives/) keeps gesture handling in `interaction.js`, feedback timing in `sync.js`, shared visual updates in `display.js` and label placement in `markings.js`. Files named after a primitive contain its specific behavior or appearance. Wheels and continuous dials share `wheel.js`.

Use aircraft static URLs for skin assets when serving through GlassPad. GlassPad follows a 3-layer frontend hierarchy:

1. **Primitives** (`[data-gp-type="..."]`) — individual interactive inputs, displays, and artwork.
2. **Panels** (`.gp-panel`) — self-contained, fixed-aspect-ratio hardware units (`position: relative; box-sizing: border-box; container-type: size; aspect-ratio: var(--gp-aspect, 16 / 10);`) defined in `frontend/shared/primitives/panel.css`. Use plain divs for layout rows. Reserve a nested `.gp-panel.gp-plate` for a distinct physical plate. It inherits the resolved unit and fills its track with `aspect-ratio: auto`.
3. **Page Layout** (`.gp-shell`, `.gp-topbar`, `.gp-stage`) — shared full-viewport shell, optional fixed top bar, and aspect-fitting stage that scales a `.gp-panel` uniformly on every screen size with zero scrolling.

Lay out banks and controls inside `.gp-panel` using **CSS Grid and Flexbox** (with `grid-template-rows: subgrid` where rows align across sibling columns, and `width: 100%; height: 100%;` on `container-type: size` controls so they fill their tracks). Avoid hardcoded `%` absolute coordinates unless an aircraft truly needs free-form overlays. Keep hit surfaces axis-aligned and rotate or translate artwork inside them. Drag distances use displayed CSS pixels.

## Start with the default behavior

**A button acts as soon as you press it.** Hold it for three seconds and DCS gets a press at the start and a release three seconds later. A rocker works the same way. A switch moves as soon as you make a short swipe along its axis or press a mouse button. You can keep holding it there.

Use `mountDefault(element, send)` for these three controls. The library calls your `send` function at the times shown below. Your function translates the position into the command that the aircraft expects and sends it through the panel's connection.

| Control | When you press | When you let go | What DCS controls |
| --- | --- | --- | --- |
| **Button** | The cap goes down immediately. Your function receives `"down"`. | The cap springs back. Your function receives `"up"`. | The lamp can turn on or off at any time, including while you hold the button. |
| **Rocker** | The pressed half moves immediately. Your function receives `"up"` or `"down"`, or `"left"` or `"right"` for a horizontal rocker. | The rocker springs back. Your function receives `"center"`. | The aircraft decides what holding that direction does. |
| **Switch** | A mouse press or a short directional swipe moves the lever one step and sends its position once. | Maintained 1D switches stay put with no second command; `data-gp-axis="4way"` switches spring back to `"center"` and send `"center"` on release. | Maintained levers stay there if DCS agrees, or move to the reported position after 200 ms. For custom 4-way latching or DCS-confirmed behavior, use `mount()`. |

Sliding across a rocker releases the first half before pressing the other. Your function receives `"center"` between the two directions. If the browser cancels a gesture, the button or rocker returns to rest and sends its release. Cancelling before the switch moves sends nothing. Cancelling afterwards cannot undo a position already sent.

### Connect the controls to an aircraft

These short examples show the event wiring only. For a visible cap, lever or rocker, use the [layered markup](UI_PRIMITIVE_VISUALS.md#primitive-catalog) with the same IDs. Load the scripts shown above. Use your own command functions in place of `sendTest`, `sendTrim` and `sendPower`. Each control needs a unique ID. Add your skin using the [visual guide](UI_PRIMITIVE_VISUALS.md).

```html
<button type="button" id="test" data-gp-type="button" data-gp-id="test">TEST</button>
<button type="button" id="trim" data-gp-type="rocker" data-gp-id="trim">TRIM</button>
<button type="button" id="power" data-gp-type="switch" data-gp-id="power"
        data-gp-state="down">POWER</button>
```

```js
/**
 * @param {string} id ID of a control in the mounted panel.
 * @returns {HTMLElement} Control ready to mount.
 */
function control(id) {
  const element = document.getElementById(id);
  if (!element) throw new Error("Missing control " + id);
  return element;
}
const test = mountDefault(control("test"), position => {
  sendTest(position === "down" ? "press" : "release");
});
const trim = mountDefault(control("trim"), sendTrim);
const power = mountDefault(control("power"), sendPower);

// Run these lines whenever the aircraft reports the corresponding values.
test.setLit(aircraft.testLampBrightness);
power.receive(aircraft.powerOn ? "up" : "down");
```

**Always connect the switch to its DCS position.** Give it the current position when the panel opens and whenever it changes, even if nobody touched the tablet. Otherwise the switch returns to its starting position after 200 ms. A two-position switch starts down or right and a three-position switch starts centered unless you set `data-gp-state`. Add `data-gp-center="true"` for three positions.

For the lamp, use `true` or `false`, or a brightness from 0 to 1. Pressing the button never changes the lamp by itself. For example, DCS can light a warning before you press the button and clear it while your finger is still down.

### Choosing button and switch behavior

**Buttons**

| What the real button does | How to implement it |
| --- | --- |
| Springs back when released, including a button you must hold | **Default button.** Map down to press and up to release. |
| Springs back but toggles a system on each press | Keep the default movement. If DCS expects a single toggle command, send it only on down. If DCS expects press and release, send both and let DCS toggle the system. |
| Stays depressed until pressed again | Use `mount()` and request the opposite position once per press. Use `optimistic` for immediate movement or `authoritative` to wait for DCS. |
| Pops out when another button is pressed | Use `authoritative` for each cap. Update all affected buttons from the positions DCS reports. |
| Has a lamp independent of the cap | Update `setLit()` on a default control or `setState({lit})` on a custom control. Read the actual lamp brightness from DCS. |

**Switches and rockers**

| What the real control does | How to implement it |
| --- | --- |
| Stays where you move it | **Default switch.** Send the requested position and feed the actual position back through `receive()`. |
| Fails to latch under certain conditions | **Default switch.** If DCS refuses the move, the lever returns after the grace period. |
| Trips automatically or moves when another crew member operates it | **Default switch.** Outside a pending request, `receive()` moves it immediately without sending a command back. Use `authoritative` if even a pending request must never hide a trip. |
| Tilts while held and returns to center on release | **Default rocker.** Map center to the aircraft's release command. |
| Rocker stays tilted after release | Use `mount()`. Request the selected half on press or when crossing halves. Leave it there on release and follow DCS position updates. |
| Switch must be held against a spring | Use `mount()` with `onSelect` to start the hold and `onSwitchRelease` to release it. [Choose when the lever moves back](#when-should-the-lever-move-back-on-screen). |
| One end is spring-loaded and the other latches | Check the position passed to `onSwitchRelease`. Send the release command only for the end that requires it. |

The 200 ms delay only corrects the displayed position. It never sends a spring-return command. If DCS does not export a switch position, use `local` with custom handlers to keep the last selection. The tablet then has no way to detect a refusal or an automatic trip.

## Custom behavior with mount()

Choose **one** of `mountDefault()` and `mount()` per element. Use `mount()` when you need different behavior. It tells you what the pilot did. Your handlers decide how the control moves and which commands to send. Call `handle.setState({state: "down"})` to move a button or `handle.setState({lit: 0.65})` to change its lamp. Each call leaves the other property alone and never sends a command.

See [the complete button and rocker example](UI_PRIMITIVE_VISUALS.md#working-button-and-rocker-example) and the [JavaScript types](../frontend/shared/glasspad.d.ts).

## Synchronizing a property

Use `sync()` when you need to decide whether the pilot or DCS controls what appears on screen. Create one for each property that behaves differently. For example, a button can follow your finger while its lamp follows DCS.

| Mode | What the pilot sees | What happens when DCS reports a value |
| --- | --- | --- |
| `local` | The control follows the pilot immediately. | The tablet ignores DCS for this property. Use this for spring-return button movement. |
| `optimistic` | The switch moves immediately after the gesture. | DCS has 200 ms to catch up. If it still disagrees, the tablet shows the latest position reported by DCS. |
| `authoritative` | The control waits for DCS before moving. | The tablet shows each reported value immediately. This also works for lamps and gauges. |
| `while-active` | The wheel follows the finger and can coast after release. | The tablet saves the latest value until the wheel stops moving, finishes sending changes and settles. |

```js
// Example for a switch that must wait for DCS before moving.
const handle = mount(lever, {
  onSelect(value) {
    if (typeof value === "string") position.request(value);
  },
});
const position = sync({
  mode: "authoritative",
  initial: "down",
  render: state => handle.setState({state}),
  send: state => sendSwitchCommand(state),
});

// In the aircraft's telemetry handler, whenever DCS reports the lever position:
position.receive(aircraft.leverPosition);
```

- `request(value)` means the pilot asked for a change. It calls your `send(value)` function immediately in every mode, if you supplied one. Waiting for DCS only delays what appears on screen.
- `receive(value)` means DCS reported a value. It never calls `send`.
- `render(value)` is your function for updating the control on screen. It runs once with `initial` when you create the binding. Keep aircraft commands out of this function.

### Timing and repeated requests

For `optimistic`, a matching report normally ends the wait early. If you flip a switch on and quickly back off, an old OFF report could look like confirmation. The library sends both requests and waits the full grace period after the latest one. At that point it uses the most recent report, or `initial` if nothing has arrived. The aircraft exporter can skip unchanged values. Correction works even if no new packet arrives.

Set `timeoutMs` to change the 200 ms default in a custom binding. Values must match exactly by default. For rounded readings you can supply `equals: (target, sample) => Math.abs(target - sample) < 0.01`.

A bounded `dial` already binds `while-active` internally. A relative dial ignores `setState`. Pass every reading to `dial.setState({value})`. For a legacy bounded `scroll_wheel`, use `isActive: () => wheel.isUserActive()`. The library checks every 32 ms while a reading is waiting. Keep sending movement through `onDelta` and showing the local value through `onLocalValue`. Feed DCS readings to `receive()`. Start [Panel Studio](../panel_studio/README.md) to view the [working examples](http://localhost:8130/feedback.html) and [complete script](../panel_studio/feedback.js).

### Disconnecting and cleaning up

- Default controls and custom bindings start connected. Call `setConnected(false)` when DCS disconnects, when the socket closes or before changing seats. This restores the initial position and clears pending corrections. Clear independent lamps separately with `setLit(false)` if appropriate.
- Call `setConnected(true)` before passing in fresh data. Previous commands are never replayed. If your panel calls `socket.close()` itself, reset the controls first because that bypasses the close callback.
- On a custom binding, `cancel()` restores the last reported value. It cannot undo a command already sent to DCS. Send the required release for any held control before deliberately leaving a connected session.
- Call `dispose()` on default controls and custom `sync` bindings when removing the panel. For a dial use `disposeDial()`. Remove the control elements and stop any timers or outgoing commands your panel owns.

In Panel Studio, open **Switch** and choose **Move immediately** or **Wait for game**. Try **Reject requests** and **Move in game**. Studio deliberately uses 900 ms to make corrections easy to see.


## Rendering

Use this table with the handle from `mount`. The simpler `mountDefault` handle exposes `receive` for switch feedback, `setLit` for brightness, `setConnected` and `dispose`. It has no `setState` method.

| Type | Fields passed to setState | Skin hooks |
|---|---|---|
| `button` | `state` up or down, optional `lit` | Contact and lamp are independent |
| `rocker` | `state` center, up, down or horizontal left, right | Contact |
| `switch` | `state` up/down or left/right, `center` with `data-gp-center="true"`, or all five (`center`, `up`, `down`, `left`, `right`) with `data-gp-axis="4way"` | Contact |
| `selector` | Integer `index` from 0 through count − 1, or −1 to clear | Selection, position and angle |
| [`encoder`](#mounting-an-encoder) | No position feedback. Send signed `onDelta` counts and update the associated display. | `--gp-clicks` and either `--gp-angle` or `--gp-drum-offset` |
| `scroll_wheel` (legacy) | `offset` in pixels, plus `value` when bounded | `--gp-offset` in px |
| `dial` | Pass `{value}` for bounded feedback. Relative mode sends signed deltas. | Bounded position or relative movement. See [Mounting a dial](#mounting-a-dial). |
| `lamp` | `lit` as a Boolean or brightness from 0 to 1 | [Passive lens with shared button lighting](UI_PRIMITIVE_VISUALS.md#primitive-4-lamp) |
| `fixed_display` | `text` string or number, optional `lit` for layered digits and points | [Fixed character cells](#fixed-length-readouts) or plain text |
| `screen` | Optional named `state` | Contact hook on the container, children untouched |
| `gauge_radial` | `value` clamped to 0…1 | `--gp-value` and `--gp-angle` |
| `gauge_linear` | `value` clamped to 0…1 | Unitless `--gp-value` |
| [`static_artwork`](UI_PRIMITIVE_VISUALS.md#static-artwork) | No required state, optional named `state` | Passive artwork, labels or faceplate. Touches pass through. |

- The contact hook is `data-gp-state` on the root, exactly the supplied string. Lamp intensity accepts a Boolean or 0…1, clamps to that interval, sets unitless `--gp-lit` and writes `data-gp-lit="true"` above zero or `"false"` at zero. Match the value explicitly.
- For `screen`, mount the wrapper. Pass its canvas directly to `GlassPad.createLiveStream` or update SVG and text children in aircraft code. Outputs register no input handlers. The screen allows child hit testing. Other outputs and artwork are pointer-transparent.
- For `dial`, see [Mounting a dial](#mounting-a-dial) for angle defaults. Other angles use CSS degrees. `data-gp-start` defaults to 0 and `data-gp-sweep` to 360. Radial gauges and bounded dials use start + normalized fraction × sweep. A negative sweep reverses these instruments.

```css
/* Example skin bindings. The aircraft specifies dimensions and transform origins. */
[data-gp-id="test"] { --gp-press-dy: 2%; }
[data-gp-type="gauge_radial"] .needle { transform: rotate(var(--gp-angle)); }
[data-gp-type="gauge_linear"] .fill { transform: scaleX(var(--gp-value)); }
```

A separate `indicator` for magnetic flags and other named artwork states is planned. It is not yet a mountable control.

### Fixed-length readouts

Use `fixed_display` when each character has a dedicated position, such as a radio frequency or a three-digit heading. Add `gp-layered` for a row of equal cells. Set the formatting attributes before calling `mount()`.

```html
<div class="gp-layered" data-gp-type="fixed_display" data-gp-id="frequency"
     data-gp-length="6" data-gp-format="number" data-gp-decimals="3"
     data-gp-decimal-mode="between" data-gp-pad="zero"></div>
```

```js
import {mount} from "/static/shared/primitives.js";

const root = document.querySelector('[data-gp-id="frequency"]');
if (!(root instanceof HTMLElement)) throw new Error("Missing frequency readout");
const frequency = mount(root);
frequency.setState({text: 42.5});     // 042.500 uses six digit cells.
frequency.setState({text: "------"}); // No frequency available.
```

| Attribute | Default | What it does |
| --- | --- | --- |
| `data-gp-length` | Required | Positive integer number of cells, including spaces and signs. |
| `data-gp-format` | `text` | Use `text` for literal characters or `number` for numeric formatting. Dashes pass through unchanged. |
| `data-gp-align` | `left` for text, `right` for numbers | `left`, `center` or `right` positions the reading within the available cells. |
| `data-gp-pad` | `blank` | `zero` fills unused numeric positions with zeros after the sign. |
| `data-gp-sign` | `negative` | Show a minus only for negative numbers. Use `always` for a plus or minus, or `reserved` to leave a blank sign cell for positive values. |
| `data-gp-decimals` | `0` | Round to the chosen number of decimal places (0–100). Use `auto` and pass a string such as `"42.500"` to preserve trailing zeros. |
| `data-gp-decimal-mode` | `cell` | `cell` gives the point its own cell. `between` lights a dot at the right edge of the preceding digit. `none` omits the point when the faceplate already has one. |

Rounding happens before the point is placed or removed. With two decimal places, `9.995` becomes `10.00`. A faceplate with a painted point receives the digits `1000`. Use fixed precision for a painted point so it always lines up.

If the reading is too long, the root gets `data-gp-overflow="true"`. Numbers keep the rightmost cells, which can hide a sign or leading digits. Text keeps the leftmost cells. The flag clears when the next reading fits.

For a layered readout, pass `setState({lit: 0.5})` to dim the glyphs and decimal points together. The inactive glyphs retain their own color. Mounting sets `--gp-count` and creates or reuses one direct `.gp-layer-content` child with a `.gp-cell` for each position. Each cell contains a `.gp-glyph` and a normally hidden `.gp-decimal`. Direct text in the root supplies the initial reading. Blank glyphs are empty. Background and overlay layers stay in place. Updates change only the glyphs and decimal markers that differ.

Without `gp-layered`, the readout keeps a single text node and displays the first N Unicode code points. Supply the already formatted string for this plain version.

## Selector, encoder and dial design

Selectors, encoders and dials use the interactions below. For existing `scroll_wheel` controls only, see the [legacy API](#legacy-wheel-api).

Each primitive has one standard interaction across aircraft. Aircraft authors choose the physical layout, define positions or limits, supply [artwork](UI_PRIMITIVE_VISUALS.md#selectors-encoders-and-dials) and map commands and feedback to the simulator. The library handles gestures, immediate visual feedback and reconciliation with reported state.

### Selector

Use a selector for a finite list of positions. Swipe anywhere on the assembly, including the labels. Touching a label alone does not select it. Use the dominant axis as for a switch. Rotary selectors use horizontal swipes.

| Input | Rotary | Horizontal track | Vertical track |
|---|---|---|---|
| Left click | Counterclockwise | Left | Down |
| Right click | Clockwise | Right | Up |
| Swipe left / right | Counterclockwise / clockwise | Left / right | Ignored |
| Swipe up / down | Ignored | Ignored | Up / down |
| Wheel up / down | Clockwise / counterclockwise | Right / left | Up / down |

**Flick to move one position. Hold and drag to move several.** A mouse click or wheel notch always moves one detent.

| Touch or pen gesture | What the selector does |
| --- | --- |
| Swipe 0.75 rem along the selector axis | Move one detent immediately. There is no delay for the first step. |
| Keep swiping during the first 250 ms after touching down | Stay at that first detent, even on a long flick. Extra movement is discarded. |
| Keep contact for at least 250 ms | Each additional 3 rem of travel moves one more detent in either direction. |

You can also hold still for a quarter second before starting a long turn. Holding still never moves the selector. Travel is measured using the root font size at touch-down, independent of the size of the artwork. Lifting stops the selector immediately and resets the next swipe. Hard stops discard excess travel so you can reverse without dragging back past the end.

The pointer moves immediately. A drag from 1 to 4 reports 2, 3 and 4 in order before lift, even if one browser event covered the entire distance. Each new gesture starts with the shorter first step.

#### Wiring a selector

Use `mount()` with `onDetent(index, step, event)`. The index starts at zero. The step is `+1` toward the next position or `-1` toward the previous one, including across a wrap. Send the index for an absolute command or the step for a relative command. Send only one of those per detent. There is no need to send another position on release.

```html
<div class="gp-assembly">
  <div data-gp-type="selector" data-gp-id="fan" data-gp-count="4"
       data-gp-axis="vertical" data-gp-spring="3:2"></div>
  <div class="gp-strip" data-gp-linked>
    <span><span>OFF</span></span><span><span>LOW</span></span>
    <span><span>HIGH</span></span><span><span>TEST</span></span>
  </div>
</div>
```

```js
const fan = document.querySelector('[data-gp-id="fan"]');
if (!(fan instanceof HTMLElement)) throw new Error("Missing fan selector");
const selector = mount(fan, {
  selectorFeedback: "optimistic",
  onDetent(index, step) {
    sendFanPosition(index); // For a relative control, use the signed step instead.
  },
});

// In the telemetry handler, supply the initial position and each later report.
selector.setState({index: aircraft.fanPosition});
```

- **Layout.** Set `data-gp-count` to at least 2. Use `data-gp-axis="horizontal"` for a horizontal track. The default track is vertical. For a knob use `data-gp-variant="circular"`. Lay out positions in order from top to bottom, left to right or clockwise. The starting index defaults to 0. Supply `data-gp-selected` or call `setState({index})` to start elsewhere.
- **End stops.** Both ends stop by default, including on a circular knob. Use `data-gp-wrap="true"` only if the last position connects to the first.
- **Spring return.** In the example, holding TEST keeps the pointer at index 3. Releasing or cancelling sends one return to HIGH at index 2. List multiple pairs as `data-gp-spring="0:1 4:3"`. A wheel notch holds a spring position for 100 ms, or until the next input if sooner. A tap that never moved the selector sends nothing.
- **Feedback.** With `selectorFeedback: "optimistic"`, the pointer follows the pilot during a drag. On release, the most recent request gets the shared 200 ms grace period. If DCS disagrees, the pointer returns to the latest reported index. An idle selector follows external changes immediately. Use `setState({index: -1})` to clear the selection on disconnect and stop input until a valid index arrives.
- **Local previews.** Without simulator feedback, omit `selectorFeedback` or use `"local"`. The pointer stays where the pilot left it. An explicit `setState({index})` still changes the display silently. If you supply only `onSelect`, it receives `(index, event, undefined, step)` for each movement. When both handlers are present, only `onDetent` runs.

### Encoder and dial

Both use the same drag and inertia model as the existing thumbwheels. Drag slowly for precision. Flick and lift to coast with decaying velocity. Touch a moving control to brake immediately without triggering a push. Cancellation never starts a coast. Rotary artwork uses horizontal travel and thumbwheels follow their visible axis.

**Encoder.** The shared engine tracks fractional travel, reversal and coasting. One `onDelta` callback can carry several clicks. Map the signed `count` to aircraft commands and preserve its magnitude. The encoder has no absolute target or end stops.

- During one drag, moving +1.8 clicks emits +1 and retains +0.8. Another +0.2 emits the next click.
- The engine ignores tiny reverse jitter. On a deliberate reversal it discards the previous fraction and measures a full click from the turning point. Reversing by 0.3 and then 0.7 produces one reverse click.
- A coast continues the gesture and can use its remaining fraction. The engine clears the fraction on release without coasting, cancellation, braking or natural coast completion. A fresh touch always needs a full click.

#### Mounting an encoder

Use `data-gp-type="encoder"` with a unique `data-gp-id`. Rotary is the default. For a thumbwheel set `data-gp-variant="linear"`. Its axis defaults to vertical. Use `data-gp-axis="horizontal"` for a horizontal drum. See the [example panel](../aircraft/_examples/studio/panels.html#tpl-panel-encoders) and [artwork guide](UI_PRIMITIVE_VISUALS.md#encoder-feedback).

```js
import {mount} from "/static/shared/primitives.js";

/**
 * @param {HTMLElement} knob Encoder root.
 * @param {(step: number) => void} sendStep Send one aircraft increment or decrement.
 * @returns {MountedPrimitive} Handle for the mounted encoder.
 */
function bindEncoder(knob, sendStep) {
  return mount(knob, {
    onDelta(motion) {
      if (!("count" in motion)) return;
      // A fast swipe can cross several clicks in a single input event.
      for (let i = 0; i < Math.abs(motion.count); i++) sendStep(Math.sign(motion.count));
    },
  });
}
```

Encoders and dials change only through dragging or the mouse wheel. Neither mouse button changes the value on a stationary click. Touching a spinning control brakes it.

On a rotary encoder, each 0.75 rem of travel produces one click. A linear encoder measures clicks in percent of the visible drum length. Set `--gp-click-travel: 10` for ten clicks per full slot (default 5% per click). Drag right or up to increment. Wheel up increments once and wheel down decrements once. Each jump covers exactly one click of drag distance. Partial travel leaves the artwork still. Route simulator feedback to the associated display. Call `stopEncoder()` to brake programmatically or `stopEncoder(true)` to also reset the visual count without sending commands.

#### Mounting a dial

Use `data-gp-type="dial"` with a unique ID. Set `data-gp-min` and `data-gp-max` to the aircraft's numeric limits (default 0 and 1). The maximum must exceed the minimum. Choose [rotary or linear artwork](UI_PRIMITIVE_VISUALS.md#dial-artwork) independently of these limits.

Drag right on a knob or horizontal wheel, or up on a vertical wheel, to increase the value. A rotary dial covers its range in 15 rem. A linear dial defaults to one visible slot length for the full range. Set `--gp-surface-travel: 200` to require two slot lengths. The tread stays under the pointer while the value changes half as fast. A line painted on a single strip travels between its configured margins. A mouse wheel step changes it by 2% of the range. At a stop, excess movement is discarded so reversing works immediately.

```js
import {mount} from "/static/shared/primitives.js";

/**
 * @param {HTMLElement} root Dial with limits in aircraft units.
 * @param {(value: number) => void} sendValue Send an absolute axis command.
 * @returns {MountedWheel} Dial handle for telemetry and teardown.
 */
function bindDial(root, sendValue) {
  const dial = mount(root, {
    onDelta(motion) {
      if ("value" in motion) sendValue(motion.value);
    }
  });
  if (!("disposeDial" in dial)) throw new Error("Expected a dial");
  return dial;
}
```

The dial uses shared `while-active` synchronization. During a drag, coast, pending send or settling period (`data-gp-settle`, default 300 ms), it retains the latest valid reading. Once idle it applies that reading without waiting for another packet or sending a command. Call `dial.disposeDial()` when removing the control to cancel pending corrections. Use `onLocalValue` for immediate local feedback.

#### Endless relative dials

Use `data-gp-mode="relative"` when the aircraft accepts fractional changes and the wheel has no stops. A drag moves the artwork immediately. The shared wheel engine sends the accumulated change during motion and flushes any remainder when the wheel stops. Each message is an increment. Send it once, without adding it to the previous message.

```js
/**
 * @param {HTMLElement} root Relative dial root.
 * @param {(delta: number) => void} sendChange Send one signed adjustment.
 * @returns {MountedPrimitive} Mounted dial.
 */
function bindRelativeDial(root, sendChange) {
  return mount(root, {
    onDelta(motion) {
      if ("delta" in motion) sendChange(motion.delta);
    }
  });
}
```

| Attribute | CSS override | Default | Meaning |
|---|---|---|---|
| `data-gp-scale` | `--gp-dial-scale` | 1 | Signed change for one slot length upward or rightward, or one clockwise revolution (15 rem of rightward drag). A negative value reverses the output direction only. |
| `data-gp-notch` | `--gp-dial-notch` | 2 | Mouse wheel step as a percentage of one slot or revolution. |
| `data-gp-flush` | — | 16 | Milliseconds between command batches during motion for both bounded and relative dials. |

For example, a scale of −0.5 and a wheel step of 10% send −0.05 on wheel up and +0.05 on wheel down. Relative dials have no absolute position to reconcile. Route any resulting simulator readout to its own display. Only bounded dials use `while-active`. See [Dial artwork](UI_PRIMITIVE_VISUALS.md#dial-artwork) for the markup.

## Contacts and selectors

See [Wiring a selector](#wiring-a-selector) for the gesture and command API.

All handlers are optional. A primary mouse button, pen or finger captures the root. Different roots work simultaneously. Extra pointers on a busy root are ignored. During contact the root has `data-gp-dragging="true"`, removed on release. For these controls `data-gp-cancel-outside="true"` releases immediately on leaving the rectangle. The default keeps capture until lift. A pointer cancellation or lost capture always ends the contact. Cancellation does not undo earlier callbacks.

- `onPress(position, event)` runs at pointer down. `onRelease(position, event, cancelled)` runs once at the end with the last sampled position. Use the cancellation flag for release-to-commit behavior. Always release held simulator keys.
- A button reports `down` as the contact. A rocker reports the initial half, then `onSelect(position, event)` when the finger changes halves. `data-gp-axis` defaults to `vertical` (up to down). Use `horizontal` for left to right. Center is the aircraft's optional rest position.
- Switches use the same axis, or `data-gp-axis="4way"` for cardinal four-way movement returning to `center`. See the [switch examples](UI_PRIMITIVE_VISUALS.md#primitive-3-switch) for markup and artwork. See [switch gestures](#switch-gestures) for mouse and touchscreen behavior.
- For [stationary panel markings](UI_PRIMITIVE_VISUALS.md#stationary-panel-markings), mount the selector inside a `.gp-assembly`. The labels and pointer share the same coordinates. Changing the span, stops or pivot changes the artwork without changing swipe distance. Indexed children reflect the selection. Their location does not determine which detent a swipe requests.
- For optional highlights, set `data-gp-index="0"` on the first indexed element inside the selector root and number the others in order. Selection writes `data-gp-selected` on the root and `data-gp-active="true"` or `"false"` on those descendants. Sibling marking strips use `data-gp-linked` for positioning only. Index −1 clears highlights and leaves the previous position and angle in place. Use a CSS fallback before the first selection.

### Switch gestures

For a custom `mount` handler, initialize `data-gp-state` or call `setState({state})` before accepting input. With `mountDefault`, supply the simulator position through `receive(position)`. A mouse button press selects immediately. A short swipe with a finger or pen moves the lever immediately, before you lift. Large and small switches on the same page require the same movement. The threshold is `0.75rem`, three quarters of the page’s root font size. A quick flick and a slow deliberate swipe both work. Where the gesture starts on the switch does not affect the requested position.

| Input | Two positions | Three positions (`data-gp-center="true"`) | Four-way (`data-gp-axis="4way"`) |
| --- | --- | --- | --- |
| Left click | Toggle | One step down or left | Deflect toward clicked outer quadrant (outside `0.2` center radius); dragging `0.75rem` from center also selects |
| Right click | Toggle | One step up or right | Ignored |
| Touch or pen swipe | Select the indicated end | Move one step toward the indicated end | Deflect along the dominant cardinal direction (`0.75rem` threshold) |
| Touch or pen tap | No change | No change | No change |

Set `data-gp-reverse-mouse="true"` for a cockpit with the opposite three-position mouse mapping (ignored on `4way` switches). Swipe directions stay physical. The switch suppresses the browser context menu. Movement along a 1D switch must exceed sideways movement; on a `4way` switch the larger axis (`|Δx|` vs `|Δy|`) picks the direction. Once a swipe qualifies, moving farther or reversing direction has no effect until you lift, even if you started at a travel limit. A captured swipe can finish outside the switch unless cancellation outside is enabled.

With `mountDefault()`, a `4way` switch is **momentary**: it springs back to `"center"` and calls `send("center")` on release or cancel. To latch a 4-way switch or wait for DCS confirmation, use `mount()` and wire `onSelect` / `onSwitchRelease` yourself. No center push-down action is generated. To widen a small control's click and swipe target over surrounding panel markings (`pointer-events: none`), set `--gp-hit-pad` (or `--gp-hit-pad-x` / `--gp-hit-pad-y` / per-side overrides) on its root in CSS.

Use `onSelect(position, event, swipe)` to send the requested **destination**. For example, swiping up from down on a three-position switch requests `center`. The last argument is true for a swipe and false for a mouse click. At a travel limit, further movement in that direction sends no selection. An uninitialized switch sends no selection. The ordinary `onPress` and `onRelease` callbacks report contact even for a tap that never moved the lever.

### Does lifting your finger send a command?

**Leave the release handler out unless the aircraft needs a command when you let go.** GlassPad can tell when the pilot releases any switch. DCS receives a device ID, a command ID and a value. There is no universal release value. Sending zero to every switch would move some switches back to center.

| Cockpit control | When the pilot moves it | When the pilot lets go |
| --- | --- | --- |
| F/A-18C FLAP, maintained | `FlapSw` selects AUTO with `1`, HALF with `0` or FULL with `-1`. | Send nothing. Sending `0` would select HALF. |
| F-14 pilot ARC-159, 1 MHz | Device `3`, command `3368` takes `1` for up or `-1` for down. | Send `0` to the same command for either direction. |
| F/A-18C LTD/R, ARM | Device `62`, command `3005` (`LtdrArm_EXT`) takes `1`. | Send `0` to end the hold. Let DCS report whether the lever stayed at ARM or returned to SAFE. |
| F/A-18C LTD/R, SAFE | Send `-1` to device `62`, command `3005`. | Send nothing. |

The ARC-159 and LTD/R mappings were tested in DCS. The FLAP example comes from the Hornet input definitions.

#### Three positions with a spring on one end

Both switches below were tested in the DCS cockpit. The upper end springs back to center when released. The lower end stays down. Send a release command **only after selecting the upper end**.

| Control | Hold up | Release from up | Select center | Select down |
| --- | --- | --- | --- | --- |
| F-14 RIO LOW band, device `71` | `3869` → `1` | `3869` → `0` | `3869` → `0` | `3869` → `-1` |
| F/A-18C external power, device `3` | RESET `3031` → `1` | `3031` → `0` | NORM `3030` → `0` | OFF `3030` → `-1` |

Each pair shows the command ID followed by the value. On the Tomcat, releasing the switch and selecting center send identical commands. On the Hornet, both send zero, but releasing RESET uses command `3031` and selecting NORM uses `3030`. Keep those mappings in the aircraft module.

#### Finding the right command

To check another aircraft, find the named action in the appropriate crew seat’s keyboard or joystick `default.lua`. The fields `down` and `value_down` describe pressing a key. The fields `up` and `value_up` describe releasing it. Here “up” means **key released**, even when the switch moved downward. Check each direction separately. If the binding has only a press action, send it once. If it specifies a release, use that command and value. The release command can differ from the press command.

When using cockpit mouse definitions, follow the helper in `clickabledata.lua` and check `stop_action` and `stop_value`. Keep the command and values from the same mapping. Even on the same Hornet lever, `0` selects HALF with `FlapSw` and cycles the switch with `FlapSw_EXT`.

### Holding a spring-loaded switch

For a switch with a momentary position, use `mount()` and provide `onSwitchRelease(position, event, cancelled)`. The default maintained switch sends only the selected position. `onSwitchRelease` runs once after a pointer selection, including when the browser cancels the gesture or loses pointer capture. It remembers which position you selected even if DCS has since moved the lever. A tap or a swipe against a stop has no matching release command.

#### When should the lever move back on screen?

`onSwitchRelease` tells you the pilot let go. It does not move the lever. Send the required release command immediately in both cases below. The choice is what the pilot sees while waiting for DCS.

| What happens in the cockpit | Recommended tablet behavior |
| --- | --- |
| The lever always springs back, as on the F-14 ARC-159 or the RESET end of the Hornet external power switch. | Show the resting position immediately. Use `optimistic` so DCS can correct it after the 200 ms grace period. Apply this only to the spring-loaded ends. |
| The lever can stay latched, as on the Hornet LTD/R switch, or you are unsure where it will land. | Wait for DCS. Forcing the lever back on release would make it jump back and forth when it actually stayed latched. |

**Immediate return.** This example uses a switch with a spring only at the upper end. Keep the DCS commands in the gesture handlers. Leaving `send` out of `sync()` lets the tablet show center without issuing a second command to select center.

```js
const handle = mount(lever, {
  onSelect(position) {
    if (typeof position !== "string") return;
    sendPosition(position);
    visual.request(position);
  },
  onSwitchRelease(position) {
    if (position !== "up") return;
    releaseTest();
    visual.request("center");
  },
});
const visual = sync({
  mode: "optimistic",
  initial: "center",
  render: state => handle.setState({state}),
});

// In the telemetry handler, pass every reported position through the same binding.
visual.receive(aircraft.testLever);
```

**Wait for DCS.** This version lets the simulator control the displayed position throughout the gesture. On release, send only the command to let go. If DCS keeps reporting the engaged position, the lever stays there.

```js
// Example for an aircraft whose upper position can latch.
const leverHandle = mount(lever, {
  onSelect(position) {
    if (typeof position === "string") sendPosition(position);
  },
  onSwitchRelease(position) {
    if (position === "up") releaseTest();
  },
});
// Update the lever whenever DCS reports its physical position.
leverHandle.setState({state: aircraft.testLever});
```

For a two-ended momentary switch, release either direction. Use the aircraft command handler to translate these gestures into DCS commands. Avoid also sending a release from `onRelease`, which runs even for a tap.

Keyboard activation of a native button used as a `switch` calls `onSelect(null, clickEvent, false)`. The aircraft chooses its keyboard action and owns latching, spring return and simulator synchronization. For a switch wired with `mount`, call `setState` to display the new position. The default switch binding handles keyboard cycling itself.

## Legacy wheel API

> **Legacy:** `scroll_wheel` is retained only for backwards compatibility. For all new panels, use [`encoder`](#mounting-an-encoder) for discrete clicks or [`dial`](#mounting-a-dial) for continuous bounded or relative movement.

Dragging up or right increases the logical value. A wheel event uses the dominant delta axis, one step per event, with positive delta equivalent to dragging down or right. Touching a moving control brakes it. Capture continues outside the track. Cancellation ends motion without launching a flick.

| Attribute | Default | Meaning |
|---|---|---|
| `data-gp-axis` | vertical | vertical or horizontal |
| `data-gp-mode` | discrete | discrete, float or bounded |
| `data-gp-invert` | false | Reverse logical direction |
| `data-gp-step` | 18 | Positive CSS pixels per step |
| `data-gp-scale` | 0.1 | Float delta per step |
| `data-gp-min`, `data-gp-max` | −1, 1 | Increasing bounded limits |
| `data-gp-travel` | 0 | Pixels across bounded range, zero uses max(220, twice the width) |
| `data-gp-detent` | 0 | Bounded snap radius around zero in value units |
| `data-gp-period` | 0 | Drum texture repeat in pixels, zero leaves offset unwrapped |
| `data-gp-flush` | 40 | Minimum milliseconds between batches during motion. Stopping flushes any remaining change immediately. |
| `data-gp-settle` | 300 | Milliseconds to remain busy after motion ends |

Physical displacement increases down or right independently of logical inversion. Bounded controls also publish the raw `--gp-value` and normalized `--gp-pos` percentage. The bounded drum texture follows physical movement while its marker follows the value.

- `onDelta(payload)` receives `{count}` for discrete signed whole steps, `{delta}` for relative float movement or `{value}` for an absolute bounded position. Float and bounded reports use four decimal places of precision. Final motion flushes immediately. Bounded mode also reports the final position on lift or coast end.
- `isAtSoftLimit(direction)` returns true to block a logical direction (+1 or −1) and brake. The module derives this from its own limits or telemetry.
- `onLocalValue(value)` reports bounded changes immediately for linked displays. `onInteractStart()` signals contact or a mouse notch. `onInteractStop()` signals the end of interaction including coasting.
- `handle.isMoving()` covers drag and inertia. `handle.isUserActive()` also covers pending flushes and settling. Dials use this automatically through `while-active`. Legacy wheel handles apply `setState` immediately.
- `handle.setLocalBoundedValue(value)` brakes, flushes prior movement, limits the requested position to the allowed range, displays it, calls `onLocalValue` and starts settling. The module sends any corresponding reset command.

