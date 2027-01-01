/** Public API for cockpit inputs, displays and artwork. */
import {layoutMarks} from "./primitives/markings.js";
import {prepareLighting} from "./primitives/lighting.js";
import {bindPointer} from "./primitives/interaction.js";
import {display} from "./primitives/display.js";
import {buttonHandlers} from "./primitives/button.js";
import {rockerHandlers} from "./primitives/rocker.js";
import {prepareSwitchShadow, switchPositions} from "./primitives/switch.js";
import {prepareWeathering} from "./primitives/weathering.js";
import {Wheel} from "./primitives/wheel.js";
import {sync} from "./primitives/sync.js";

export {sync};

const contacts = new Set(["button", "rocker", "switch", "selector"]);
const outputs = new Set(["lamp", "fixed_display", "screen", "gauge_linear", "gauge_radial", "static_artwork"]);

/**
 * Mount once after the skin and any explicit hit targets are in the DOM.
 * @param {HTMLElement} el Control root.
 * @param {PrimitiveHandlers} [handlers] Aircraft input callbacks.
 * @returns {Wheel | ReturnType<typeof display>} A wheel or visual control. Dial feedback waits for local motion to settle.
 */
export function mount(el, handlers = {}) {
  const d = el.dataset;
  const type = d.gpType;
  if (!type || !d.gpId) throw new Error("Missing primitive type or ID");
  const wheel = type === "encoder" || type === "dial";
  if (!wheel && !contacts.has(type) && !outputs.has(type)) throw new Error("Unknown primitive type " + type);

  const count = Number(d.gpCount);
  const circular = d.gpVariant === "circular";
  const sweep = Number(d.gpSweep ?? 360);
  if (type === "selector" && (!Number.isInteger(count) || count < 2 || (circular && !(sweep > 0 && sweep <= 360)))) {
    throw new RangeError("Invalid selector geometry");
  }
  const geometry = layoutMarks(el, count);
  if (type === "switch") prepareSwitchShadow(el);
  prepareLighting(el);
  if (wheel) {
    const handle = new Wheel(el, handlers);
    prepareWeathering(el);
    return handle;
  }
  const handle = display(el, geometry, handlers);
  prepareWeathering(el);
  if (contacts.has(type) && type !== "selector") bindPointer(el, handlers);
  return handle;
}

/**
 * Wire a spring-return button, rocker, or 4-way switch, or a maintained 1D switch.
 * @param {HTMLElement} el Control root with a type and ID.
 * @param {(position: string) => void} send Map each physical position to an aircraft command.
 * @returns {DefaultContact} Methods for game feedback, lighting and session changes.
 */
export function mountDefault(el, send) {
  const {gpType: type} = el.dataset;
  if (type !== "button" && type !== "rocker" && type !== "switch") {
    throw new TypeError("Expected a button, rocker or switch");
  }
  const fourWay = type === "switch" && el.dataset.gpAxis === "4way";
  const lever = type === "switch" ? switchPositions(el) : null;
  const initial = lever?.initial ?? (type === "button" ? "up" : "center");
  let held = false;
  let connected = true;

  /** @param {string} value Physical position requested by the pilot. */
  function request(value) {
    position.request(value);
  }

  // Ignore the rest of a gesture that started before a disconnect.
  const momentary = type === "button" ? buttonHandlers(request) :
    type === "rocker" ? rockerHandlers(request) : null;
  const handle = mount(el, {
    onPress(value, event) {
      held = connected;
      if (held) momentary?.onPress?.(value, event);
    },
    onSelect(value, event) {
      if (lever && !fourWay && value === null) request(lever.next());
      else if (held && lever && typeof value === "string") request(value);
      else if (held) momentary?.onSelect?.(value, event);
    },
    onSwitchRelease() {
      if (fourWay && held) request("center");
    },
    onRelease(value, event, cancelled) {
      if (!held) return;
      held = false;
      momentary?.onRelease?.(value, event, cancelled);
    },
  });
  if ("isMoving" in handle) throw new TypeError("Expected a contact control");
  const position = sync({
    mode: type === "switch" && !fourWay ? "optimistic" : "local",
    initial, send,
    render: state => handle.setState({state}),
  });
  return {
    receive(value) {
      if (lever?.valid(value)) position.receive(value);
    },
    setLit: lit => handle.setState({lit}),
    setConnected(online) {
      connected = online;
      if (!online) held = false;
      position.setConnected(online);
    },
    dispose: position.dispose,
  };
}

// Panels that load the shared client can also use its namespace.
if (window.GlassPad) window.GlassPad.primitives = {mount, mountDefault, sync};
