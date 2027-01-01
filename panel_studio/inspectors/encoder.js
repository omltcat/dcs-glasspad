/*
 * Panel Studio — Non-destructive ``encoder`` primitive inspector.
 * Layer tree and dynamic lighting are provided universally by appearance.js.
 */

import {clearOverrides, formatOverrides, requireEl} from "./helpers.js";
import {inspectProperties} from "./appearance.js";

/** @returns {PrimitiveInspector} Inspect signed clicks without assigning an aircraft value. */
export function createEncoderInspector() {
  /** @type {Array<() => void>} */
  const cleanups = [];
  /** @type {MountedStudioControl | null} */
  let active = null;
  /** @type {WeakMap<MountedStudioControl, number>} */
  const totals = new WeakMap();

  /**
   * @param {MountedStudioControl} control Encoder whose events are counted.
   * @param {InspectorContext} ctx Current sidebar and telemetry strip.
   */
  function report(control, ctx) {
    const total = String(totals.get(control) ?? 0);
    requireEl("encoder-clicks", HTMLElement, ctx.panelEl).textContent = total;
    ctx.setTelemetry([
      {key: "control", value: control.id},
      {key: "net clicks", value: total},
      {
        key: "motion",
        value: control.el.dataset.gpDragging
          ? "dragging"
          : "isMoving" in control.handle && control.handle.isMoving()
          ? "coasting"
          : "stopped",
      },
    ]);
  }

  return {
    mountControl(control, ctx) {
      const refresh = () => { if (active === control) report(control, ctx); };
      control.handle = ctx.stage.mount(control.el, {
        onDelta(motion) {
          if ("count" in motion) totals.set(control, (totals.get(control) ?? 0) + motion.count);
          refresh();
        },
        onInteractStart: refresh,
        onInteractStop: refresh,
      });
    },
    select(control, ctx) {
      this.unselect();
      active = control;
      const root = control.el;
      const settings = requireEl("encoder-settings", HTMLElement, ctx.panelEl);
      settings.replaceChildren();

      const repaint = () => {
        if ("isMoving" in control.handle) control.handle.refreshEncoderSkin();
      };
      /**
       * @param {string} title Inspector group name.
       * @param {import("./appearance.js").AppearanceField[]} fields Editable root properties.
       * @param {boolean} [vector] Whether to update the SVG definition or rotation.
       */
      const group = (title, fields, vector = false) =>
        inspectProperties(settings, title, fields, control, ctx, cleanups, {
          collapsible: true,
          open: true,
          refresh: vector ? repaint : undefined,
        });

      if (root.dataset.gpVariant !== "linear") {
        group("Rotary movement", [
          ["Degrees per click", "--gp-click-degrees", root.dataset.gpDegrees || "12", 1, 90, 0.5],
        ], true);
      }
      if (root.dataset.gpVariant === "linear" && ctx.stage.query(".gp-layer-dynamic", root)) {
        group("Drum shape", [
          ["Side clearance", "--gp-drum-side", "3%", 0, 30, 0.5],
          ["End clearance", "--gp-drum-end", "1%", 0, 25, 0.5],
          ["End narrowing", "--gp-drum-taper", "10%", 0, 50],
          ["Curve length", "--gp-drum-curve", "21%", 0, 50],
          ["Slot side inset", "--gp-slot-side", "9%", 0, 30, 0.5],
        ]);
      }
      if (ctx.stage.query(".gp-drum-strip", root)) {
        group("Artwork movement", [
          ["Repeat length", "--gp-drum-period", "38cqmin", 1, 100, 0.1],
          ["Slot % per click", "--gp-click-travel", "5", 0.1, 100, 0.1],
        ]);
      }
      report(control, ctx);
    },
    resetControl(control, ctx) {
      clearOverrides(control);
      if ("isMoving" in control.handle) {
        control.handle.stopEncoder(true);
        control.handle.refreshEncoderSkin();
      }
      totals.set(control, 0);
      if (active === control) this.select(control, ctx);
    },
    unselect() {
      for (const dispose of cleanups.splice(0)) dispose();
      active = null;
    },
    disposeControl(control) {
      if ("isMoving" in control.handle) control.handle.stopEncoder();
    },
    getCssTokens(control) {
      return formatOverrides(control);
    },
  };
}
