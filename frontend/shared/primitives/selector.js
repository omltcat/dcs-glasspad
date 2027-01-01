import {sync} from "./sync.js";

// A flick selects one position. Holding before dragging allows a longer turn.
const MULTI_STEP_HOLD_MS = 250;
const FIRST_STEP_REM = 0.75;
const NEXT_STEP_REM = 3;

/**
 * Read spring-loaded detents as source:rest pairs. A return is one command,
 * even when the mechanical rest lies several positions away.
 * @param {string} spec Space- or comma-separated pairs.
 * @param {number} count Number of positions.
 * @returns {Map<number, number>} Return target for each momentary position.
 */
function springTargets(spec, count) {
  /** @type {Map<number, number>} */
  const targets = new Map();
  for (const pair of spec.split(/[\s,]+/).filter(Boolean)) {
    const [from, to] = pair.split(":").map(Number);
    if (!/^\d+:\d+$/.test(pair) || from >= count || to >= count || from === to || targets.has(from)) {
      throw new RangeError("Invalid selector spring " + pair);
    }
    targets.set(from, to);
  }
  return targets;
}

/**
 * Bind one assembly, including its stationary labels. A drag is measured in
 * rem, independently of the distances between the markings on the artwork.
 * @param {HTMLElement} el Selector root.
 * @param {ReturnType<typeof import("./markings.js").layoutMarks>} geometry Pivot and stops.
 * @param {PrimitiveHandlers} handlers Panel callbacks and feedback policy.
 * @returns {(index: number) => void} Receive an absolute position without sending input.
 */
export function bindSelector(el, geometry, handlers) {
  const d = el.dataset;
  const area = el.parentElement?.classList.contains("gp-assembly") ? el.parentElement : el;
  // Marking strips normally pass touches through. Include outlying lettering in
  // this selector's hit area without making unrelated panel markings interactive.
  if (area !== el) {
    area.style.touchAction = "none";
    for (const label of area.querySelectorAll(":scope > .gp-strip > span > span")) {
      if (label instanceof HTMLElement) label.style.pointerEvents = "auto";
    }
  }
  const count = Number(d.gpCount);
  const horizontal = d.gpVariant === "circular" || d.gpAxis === "horizontal";
  const wrap = d.gpWrap === "true";
  const springs = springTargets(d.gpSpring ?? "", count);
  const draw = selectorDisplay(el, geometry);
  let current = Number(d.gpSelected ?? 0);
  delete d.gpSelected;
  draw(current);

  /** @type {number | null} */
  let owner = null;
  let moved = false;
  let x = 0, y = 0, rem = 0;
  let multiStepAt = 0;
  /** @type {WheelEvent | undefined} */
  let heldWheel;
  /** @type {number | undefined} */
  let releaseTimer;

  /** @param {number} index Local or confirmed detent to show. */
  function show(index) {
    current = index;
    draw(index);
  }

  // Keep the physical lever under the pilot's finger. Reconcile the last
  // requested position only after the gesture ends, including spring return.
  const feedback = handlers.selectorFeedback === "optimistic" ? sync({
    mode: "optimistic", initial: current,
    render(index) {
      if (!moved && !heldWheel) show(index);
    },
  }) : null;

  /**
   * @param {number} index Destination.
   * @param {1|-1} direction Direction of travel, including across the wrap.
   * @param {MouseEvent} event Gesture that caused the movement.
   */
  function commit(index, direction, event) {
    moved = true;
    show(index);
    if (handlers.onDetent) handlers.onDetent(index, direction, event);
    else handlers.onSelect?.(index, event, undefined, direction);
  }

  /**
   * @param {1|-1} direction One requested step.
   * @param {MouseEvent} event Mouse, wheel or touch input.
   * @returns {boolean} Whether a step was possible.
   */
  function step(direction, event) {
    if (current < 0) return false;
    const next = current + direction;
    if (!wrap && (next < 0 || next >= count)) return false;
    commit((next + count) % count, direction, event);
    return true;
  }

  /** @param {MouseEvent} event End of an actual movement, including cancellation. */
  function settle(event) {
    if (!moved) return;
    const target = springs.get(current);
    if (target !== undefined) commit(target, target > current ? 1 : -1, event);
    moved = false;
    feedback?.request(current);
  }

  /** Finish a wheel pulse before accepting the next notch or pointer. */
  function releaseWheel() {
    if (!heldWheel) return;
    clearTimeout(releaseTimer);
    const event = heldWheel;
    heldWheel = undefined;
    settle(event);
  }

  /** @param {PointerEvent} event Latest captured sample, including the final lift. */
  function drag(event) {
    if (event.pointerType === "mouse") return;
    const singleStep = event.timeStamp < multiStepAt;
    if (singleStep && moved) {
      // Keep following the finger without storing travel for a later jump.
      x = event.clientX;
      y = event.clientY;
      return;
    }
    let travel = horizontal ? event.clientX - x : event.clientY - y;
    const cross = horizontal ? event.clientY - y : event.clientX - x;
    if (Math.abs(travel) <= Math.abs(cross)) return;
    if (!(rem > 0)) return;
    const direction = travel > 0 ? 1 : -1;
    while (owner === event.pointerId) {
      const distance = rem * (moved ? NEXT_STEP_REM : FIRST_STEP_REM);
      // Never bank travel against a hard stop, even for a partial step.
      if (!wrap && current === (direction > 0 ? count - 1 : 0)) {
        x = event.clientX;
        y = event.clientY;
        break;
      }
      if (Math.abs(travel) < distance || !step(direction, event)) break;
      travel = singleStep ? 0 : travel - direction * distance;
      x = event.clientX - (horizontal ? travel : 0);
      y = event.clientY - (horizontal ? 0 : travel);
    }
  }

  /**
   * @param {PointerEvent} event Lift, cancellation or lost capture.
   * @param {boolean} cancelled Skip any remaining movement on cancellation.
   */
  function end(event, cancelled) {
    if (owner !== event.pointerId) return;
    if (!cancelled) drag(event);
    owner = null;
    delete d.gpDragging;
    if (area.hasPointerCapture(event.pointerId)) area.releasePointerCapture(event.pointerId);
    const last = current;
    settle(event);
    handlers.onRelease?.(last, event, cancelled);
  }

  /**
   * @param {PointerEvent} event Captured sample to compare with the complete assembly.
   * @returns {boolean} Whether to cancel on leaving the assembly.
   */
  function outside(event) {
    if (d.gpCancelOutside !== "true") return false;
    const box = area.getBoundingClientRect();
    return event.clientX < box.left || event.clientX > box.right ||
      event.clientY < box.top || event.clientY > box.bottom;
  }

  area.addEventListener("contextmenu", event => event.preventDefault());
  area.addEventListener("pointerdown", event => {
    const mouse = event.pointerType === "mouse";
    if (owner !== null || current < 0 || (event.button !== 0 && !(mouse && event.button === 2))) return;
    event.preventDefault();
    releaseWheel();
    area.setPointerCapture(event.pointerId);
    owner = event.pointerId;
    d.gpDragging = "true";
    x = event.clientX;
    y = event.clientY;
    multiStepAt = event.timeStamp + MULTI_STEP_HOLD_MS;
    rem = parseFloat(getComputedStyle(document.documentElement).fontSize);
    handlers.onPress?.(current, event);
    // Right click goes up on vertical tracks, where indices increase downward.
    if (mouse) step((event.button === 2) === horizontal ? 1 : -1, event);
  });
  area.addEventListener("pointermove", event => {
    if (owner !== event.pointerId) return;
    if (outside(event)) end(event, true);
    else drag(event);
  });
  area.addEventListener("pointerup", event => end(event, outside(event)));
  area.addEventListener("pointercancel", event => end(event, true));
  area.addEventListener("lostpointercapture", event => end(event, true));
  area.addEventListener("wheel", event => {
    if (event.ctrlKey || !event.deltaY || owner !== null || current < 0) return;
    event.preventDefault();
    releaseWheel();
    if (!step((event.deltaY < 0) === horizontal ? 1 : -1, event)) return;
    if (springs.has(current)) {
      heldWheel = event;
      releaseTimer = window.setTimeout(releaseWheel, 100);
    } else settle(event);
  }, {passive: false});

  return index => {
    if (!Number.isInteger(index) || index < -1 || index >= count) throw new RangeError("Invalid detent");
    if (index === -1) {
      // A disconnected panel must never release an old gesture into the next seat.
      clearTimeout(releaseTimer);
      heldWheel = undefined;
      moved = false;
      if (owner !== null && area.hasPointerCapture(owner)) area.releasePointerCapture(owner);
      owner = null;
      delete d.gpDragging;
      feedback?.setConnected(false);
      show(-1);
    } else if (feedback) {
      feedback.setConnected(true);
      feedback.receive(index);
    } else show(index);
  };
}

/**
 * Reference external SVG roots inside a fixed viewport. The rotating part is
 * a vector instance, so the browser gets its angle before painting the image.
 * @param {HTMLElement} el Circular selector containing the artwork.
 * @returns {SVGUseElement[]} Instances to turn together at each detent.
 */
export function rotorVectors(el) {
  const ns = "http://www.w3.org/2000/svg";
  for (const image of el.querySelectorAll('.gp-layer-dynamic img.gp-svg-layer[src$="#art"]')) {
    const viewport = el.ownerDocument.createElementNS(ns, "svg");
    const part = el.ownerDocument.createElementNS(ns, "use");
    // A square 100-unit canvas maps the selector's percentage pivot directly.
    viewport.setAttribute("viewBox", "0 0 100 100");
    viewport.setAttribute("class", image.className);
    viewport.setAttribute("aria-hidden", "true");
    part.setAttribute("href", image.getAttribute("src") || "");
    part.setAttribute("width", "100");
    part.setAttribute("height", "100");
    viewport.append(part);
    image.replaceWith(viewport);
  }
  return Array.from(el.querySelectorAll(".gp-layer-dynamic svg.gp-svg-layer > use"));
}

/**
 * Connect the selector artwork to the same coordinates as its markings.
 * @param {HTMLElement} el Selector root.
 * @param {ReturnType<typeof import("./markings.js").layoutMarks>} geometry Pivot and stops.
 * @returns {(index: number) => void} Show one detent or clear it with -1.
 */
function selectorDisplay(el, geometry) {
  const d = el.dataset;
  const count = Number(d.gpCount);
  const circular = d.gpVariant === "circular";
  const vectors = circular ? rotorVectors(el) : [];
  const start = Number(d.gpStart ?? 0);
  const sweep = Number(d.gpSweep ?? 360);
  const stops = [...el.querySelectorAll("[data-gp-index]")];
  return index => {
    if (String(index) === d.gpSelected) return;
    if (!Number.isInteger(index) || index < -1 || index >= count) throw new RangeError("Invalid detent");
    d.gpSelected = String(index);
    for (const stop of stops) stop.setAttribute("data-gp-active", String(index >= 0 && Number(stop.getAttribute("data-gp-index")) === index));
    if (index < 0) return;
    const origin = d.gpAxis === "horizontal" ? geometry.x : geometry.y;
    const pos = circular ? (index + .5) * 100 / count : origin + geometry.points[index];
    const angle = circular ? geometry.points[index] : start + sweep * index / (sweep === 360 ? count : count - 1);
    el.style.setProperty("--gp-pos", pos + "%");
    el.style.setProperty("--gp-angle", angle + "deg");
    for (const part of vectors) {
      part.setAttribute("transform", `rotate(${angle} ${geometry.x} ${geometry.y})`);
    }
  };
}
