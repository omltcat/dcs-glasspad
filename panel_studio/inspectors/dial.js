import {clearOverrides, formatOverrides, listen, requireEl} from "./helpers.js";
import {inspectProperties} from "./appearance.js";

/** @returns {PrimitiveInspector} Inspect absolute values or signed relative changes. */
export function createDialInspector() {
  /** @type {WeakMap<MountedStudioControl, number>} Last command for each endless dial. */
  const changes = new WeakMap();
  /** @type {Array<() => void>} */
  const cleanups = [];
  /** @type {MountedStudioControl | null} */
  let active = null;

  /**
   * @param {MountedStudioControl} control Selected dial.
   * @param {InspectorContext} ctx Studio sidebar and telemetry.
   */
  function report(control, ctx) {
    const dial = control.handle;
    if (active !== control || !("isMoving" in dial)) return;
    const motion = dial.dragging ? "dragging" : dial.isMoving() ? "coasting" : "stopped";
    if (dial.relativeDial) {
      ctx.setTelemetry([
        {key: "control", value: control.id},
        {key: "last delta", value: String(Number((changes.get(control) ?? 0).toPrecision(5)))},
        {key: "motion", value: motion},
      ]);
      return;
    }
    const value = dial.boundedValue;
    requireEl("dial-value", HTMLInputElement, ctx.panelEl).value = String(value);
    requireEl("dial-reading", HTMLElement, ctx.panelEl).textContent = String(Number(value.toFixed(4)));
    ctx.setTelemetry([
      {key: "control", value: control.id},
      {key: "travel", value: ((value - dial.minVal) * 100 / (dial.maxVal - dial.minVal)).toFixed(1) + "%"},
      {key: "motion", value: motion},
    ]);
  }

  return {
    mountControl(control, ctx) {
      /** Mirror gesture updates without sending them back to the control. */
      const update = () => report(control, ctx);
      control.handle = ctx.stage.mount(control.el, {
        onDelta(motion) {
          if ("delta" in motion) {
            changes.set(control, motion.delta);
            update();
          }
        },
        onLocalValue: update, onInteractStart: update, onInteractStop: update,
      });
      if ("isMoving" in control.handle) {
        const dial = control.handle;
        if (!dial.relativeDial) dial.setState({value: (dial.minVal + dial.maxVal) / 2});
      }
    },
    select(control, ctx) {
      this.unselect();
      const dial = control.handle;
      if (!("isMoving" in dial)) return;
      active = control;
      const root = control.el;
      requireEl("dial-bounded", HTMLElement, ctx.panelEl).classList.toggle("hidden", dial.relativeDial);
      if (!dial.relativeDial) {
        const value = requireEl("dial-value", HTMLInputElement, ctx.panelEl);
        value.min = String(dial.minVal);
        value.max = String(dial.maxVal);
        requireEl("dial-limits", HTMLElement, ctx.panelEl).textContent = value.min + " … " + value.max;
        listen(value, "input", () => dial.setLocalBoundedValue(value.valueAsNumber), cleanups);
      }
      const host = requireEl("dial-settings", HTMLElement, ctx.panelEl);
      host.replaceChildren();
      /**
       * @param {string} title Settings heading.
       * @param {import("./appearance.js").AppearanceField[]} fields Properties on this dial.
       */
      const group = (title, fields) => inspectProperties(host, title, fields, control, ctx, cleanups,
        {open: true, refresh: () => dial.refreshDialSkin()});
      const d = root.dataset;
      if (dial.relativeDial) {
        group("Relative output", [
          [dial.rotary ? "Delta per turn" : "Delta per slot", "--gp-dial-scale", d.gpScale ?? "1", -5, 5, .01],
          ["Wheel step (%)", "--gp-dial-notch", d.gpNotch ?? "2", .1, 100, .1],
        ]);
      }
      if (dial.rotary && !dial.relativeDial) {
        group("Rotation · degrees", [
          ["Start", "--gp-dial-start", d.gpStart ?? "-135", -360, 360],
          ["Sweep", "--gp-dial-sweep", d.gpSweep ?? "270", -360, 360],
        ]);
      } else if (!dial.rotary) {
        if (!dial.relativeDial) group("Travel · percent of window", [
          ["Full range travel", "--gp-surface-travel", d.gpSurfaceTravel ?? "100", 1, 500],
          ["Margin per end", "--gp-dial-margin", d.gpMargin ?? "0", 0, 50, .5],
        ]);
        if (root.querySelector(".gp-layer-dynamic")) group("Drum shape", [
          ["Side clearance", "--gp-drum-side", "3%", 0, 30, .5],
          ["End clearance", "--gp-drum-end", "1%", 0, 25, .5],
          ["End narrowing", "--gp-drum-taper", "10%", 0, 50],
          ["Curve length", "--gp-drum-curve", "21%", 0, 50],
          ["Slot side inset", "--gp-slot-side", "9%", 0, 30, .5],
        ]);
        if (root.querySelector(".gp-drum-strip")) group("Repeating artwork", [
          ["Repeat length", "--gp-drum-period", "38cqmin", 1, 100, .1],
        ]);
      }
      report(control, ctx);
    },
    resetControl(control, ctx) {
      clearOverrides(control);
      const dial = control.handle;
      if ("isMoving" in dial) {
        dial.stopDial(true);
        changes.delete(control);
        dial.refreshDialSkin();
        dial.setLocalBoundedValue((dial.minVal + dial.maxVal) / 2);
      }
      if (active === control) this.select(control, ctx);
    },
    unselect() {
      for (const fn of cleanups.splice(0)) fn();
      active = null;
    },
    disposeControl(control) {
      if ("isMoving" in control.handle) control.handle.disposeDial();
    },
    getCssTokens(control) { return formatOverrides(control); },
  };
}
