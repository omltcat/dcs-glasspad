import {switchGesture} from "./switch.js";

/**
 * Bind one pointer per control. Independent controls can operate concurrently.
 * @param {HTMLElement} el Hit surface.
 * @param {PrimitiveHandlers} h Input callbacks.
 */
export function bindPointer(el, h) {
  const d = el.dataset;
  const type = d.gpType;
  const horizontal = d.gpAxis === "horizontal";
  const isSwitch = type === "switch";
  const gesture = isSwitch ? switchGesture(el, h) : null;
  /** @type {number | null} */
  let owner = null;
  /** @type {ContactPosition} */
  let last;
  /** @type {DOMRect} */
  let rect;
  /** @type {{ left: number, right: number, top: number, bottom: number }} */
  let hitBounds;

  /**
   * @param {PointerEvent} ev Pointer in viewport coordinates.
   * @returns {boolean} Outside the expanded hit surface.
   */
  function outside(ev) {
    return ev.clientX < hitBounds.left || ev.clientX > hitBounds.right ||
      ev.clientY < hitBounds.top || ev.clientY > hitBounds.bottom;
  }

  /**
   * @param {PointerEvent} ev Current sample.
   * @returns {ContactPosition} Direction or detent index.
   */
  function hit(ev) {
    const u = (ev.clientX - rect.left) / rect.width;
    const v = (ev.clientY - rect.top) / rect.height;
    const axis = horizontal ? u : v;
    if (isSwitch && d.gpAxis === "4way") {
      const du = u - 0.5, dv = v - 0.5;
      if (Math.hypot(du, dv) < 0.2) return "center";
      return Math.abs(du) > Math.abs(dv) ? (du < 0 ? "left" : "right") : (dv < 0 ? "up" : "down");
    }
    if (type === "button") return "down";
    if (isSwitch && d.gpCenter === "true" && axis >= 1/3 && axis < 2/3) return "center";
    return horizontal ? (axis < .5 ? "left" : "right") : (axis < .5 ? "up" : "down");
  }

  /** @param {PointerEvent} ev Latest point. Emit each newly crossed position once. */
  function sample(ev) {
    const next = hit(ev);
    if (next === last) return;
    last = next;
    h.onSelect?.(next, ev);
  }

  /**
   * @param {PointerEvent} ev Final pointer sample.
   * @param {boolean} cancel Suppress tap commitment.
   */
  function end(ev, cancel) {
    if (owner !== ev.pointerId) return;
    if (!cancel && gesture) last = gesture.select(ev) ?? last;
    owner = null;
    delete d.gpDragging;
    if (el.hasPointerCapture(ev.pointerId)) el.releasePointerCapture(ev.pointerId);
    gesture?.finish(ev, cancel);
    h.onRelease?.(last, ev, cancel);
  }

  if (isSwitch) el.addEventListener("contextmenu", ev => ev.preventDefault());
  el.addEventListener("pointerdown", ev => {
    const secondary = isSwitch && d.gpAxis !== "4way" && ev.pointerType === "mouse" && ev.button === 2;
    if (owner !== null || (ev.button !== 0 && !secondary)) return;
    ev.preventDefault();
    el.setPointerCapture(ev.pointerId);
    owner = ev.pointerId;
    rect = el.getBoundingClientRect();
    // Respect optional --gp-hit-pad* expansion (or inward shrink) on ::before so
    // leave-cancellation matches the active click zone while hit(ev) stays centered.
    const before = getComputedStyle(el, "::before");
    hitBounds = {
      left: rect.left + (parseFloat(before.left) || 0),
      right: rect.right - (parseFloat(before.right) || 0),
      top: rect.top + (parseFloat(before.top) || 0),
      bottom: rect.bottom - (parseFloat(before.bottom) || 0),
    };
    d.gpDragging = "true";
    gesture?.begin(ev);
    last = hit(ev);
    h.onPress?.(last, ev);
    if (gesture && ev.pointerType === "mouse") last = gesture.select(ev) ?? last;
  });
  el.addEventListener("pointermove", ev => {
    if (owner !== ev.pointerId) return;
    if (d.gpCancelOutside === "true" && outside(ev)) return end(ev, true);
    if (gesture) last = gesture.select(ev) ?? last;
    else if (type === "rocker") sample(ev);
  });
  el.addEventListener("pointerup", ev => end(ev, d.gpCancelOutside === "true" && outside(ev)));
  el.addEventListener("pointercancel", ev => end(ev, true));
  el.addEventListener("lostpointercapture", ev => end(ev, true));
  // Native keyboard and accessibility clicks have no corresponding pointer gesture.
  el.addEventListener("click", ev => {
    if (ev.detail || owner !== null) return;
    if (!(ev.target instanceof Element)) return;
    if (isSwitch) h.onSelect?.(null, ev, false);
  });
}
