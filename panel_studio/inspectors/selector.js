/*
 * Panel Studio — Non-destructive ``selector`` primitive inspector.
 * Dynamic lighting and panel markings are provided universally by appearance.js.
 */

import {
  clearOverrides,
  formatOverrides,
  listen,
  requireEl,
  restoreDataset,
} from "./helpers.js";
import {createFoldSection, inspectBooleanAttrs} from "./appearance.js";

/**
 * Retrieve or initialize selector runtime state.
 * @param {MountedStudioControl} control Selector control record.
 * @returns {{ index: number }} Mutable selector state.
 */
function getRuntime(control) {
  let rt = /** @type {{ index: number } | undefined} */ (control.runtime.selector);
  if (!rt) {
    const count = Number(control.el.dataset.gpCount || "2");
    rt = { index: Math.floor(count / 2) };
    control.runtime.selector = rt;
  }
  return rt;
}

/**
 * Create the reusable ``selector`` inspector controller.
 * @returns {PrimitiveInspector} Selector inspector instance.
 */
export function createSelectorInspector() {
  /** @type {Array<() => void>} */
  let cleanups = [];
  /** @type {MountedStudioControl | null} */
  let active = null;
  /** @type {InspectorContext | null} */
  let activeCtx = null;

  /**
   * Push selector telemetry readout.
   * @param {MountedStudioControl} control Selector control.
   * @param {InspectorContext} ctx Inspector context.
   */
  function emitTelemetry(control, ctx) {
    const count = Number(control.el.dataset.gpCount || "2");
    const rt = getRuntime(control);
    ctx.setTelemetry([
      { key: "control", value: control.id },
      { key: "position", value: `${rt.index + 1} / ${count}` },
      { key: "variant", value: control.el.dataset.gpVariant || "linear" },
    ]);
  }

  return {
    mountControl(control, ctx) {
      const rt = getRuntime(control);
      const handle = ctx.stage.mountContact(control.el, {
        onSelect(index) {
          if (typeof index !== "number") return;
          rt.index = index;
          handle.setState({ index });
          if (active === control && activeCtx) {
            const sld = activeCtx.panelEl.querySelector("#selector-pos-slider");
            const val = activeCtx.panelEl.querySelector("#selector-pos-value");
            if (sld instanceof HTMLInputElement) sld.value = String(index + 1);
            if (val) val.textContent = String(index + 1);
            emitTelemetry(control, activeCtx);
          }
        },
      });
      control.handle = handle;
      handle.setState({ index: rt.index });
    },

    select(control, ctx) {
      this.unselect();
      active = control;
      activeCtx = ctx;
      const p = ctx.panelEl;
      const rt = getRuntime(control);
      const handle = /** @type {StudioContactHandle} */ (control.handle);
      const count = Number(control.el.dataset.gpCount || "2");

      const posWrap = requireEl("selector-positions", HTMLElement, p);
      posWrap.replaceChildren();
      const row = document.createElement("label");
      row.className = "slider-row";
      const label = document.createElement("span");
      label.textContent = control.label;
      const slider = document.createElement("input");
      slider.id = "selector-pos-slider";
      slider.type = "range";
      slider.min = "1";
      slider.max = String(count);
      slider.value = String(rt.index + 1);
      const valCode = document.createElement("code");
      valCode.id = "selector-pos-value";
      valCode.textContent = String(rt.index + 1);
      row.append(label, slider, valCode);
      posWrap.append(row);

      listen(slider, "input", () => {
        const nextIdx = slider.valueAsNumber - 1;
        rt.index = nextIdx;
        valCode.textContent = String(nextIdx + 1);
        handle.setState({ index: nextIdx });
        emitTelemetry(control, ctx);
      }, cleanups);

      const extraHost = p.querySelector("[data-extra-settings]");
      if (extraHost instanceof HTMLElement) {
        extraHost.replaceChildren();
        inspectBooleanAttrs(extraHost, "Behavior Attributes", [
          { attr: "data-gp-cancel-outside", label: "Cancel on leave" },
        ], control, cleanups);

        const { details, body } = createFoldSection("Mount-Time Geometry Attributes", false);
        const list = document.createElement("div");
        list.className = "attr-list";
        const d = control.el.dataset;
        for (const [k, v] of [
          ["data-gp-variant", d.gpVariant || "linear"],
          ["data-gp-count", d.gpCount || "—"],
          ["data-gp-axis", d.gpAxis || (d.gpVariant === "circular" ? "radial" : "vertical")],
          ["data-gp-span", d.gpSpan || "default"],
          ["data-gp-stops", d.gpStops || "uniform"],
          ["data-gp-start / sweep", `${d.gpStart ?? 0}° / ${d.gpSweep ?? 360}°`],
          ["data-gp-wrap", d.gpWrap || "false"],
          ["data-gp-spring", d.gpSpring || "none"],
          ["data-gp-origin", `${d.gpOriginX ?? 50}%, ${d.gpOriginY ?? 50}%`],
        ]) {
          const line = document.createElement("div");
          line.className = "attr-row";
          const kc = document.createElement("code");
          kc.textContent = k;
          const vc = document.createElement("span");
          vc.textContent = v;
          line.append(kc, vc);
          list.append(line);
        }
        body.append(list);
        extraHost.append(details);
      }

      emitTelemetry(control, ctx);
    },

    resetControl(control, ctx) {
      clearOverrides(control);
      restoreDataset(control);
      const count = Number(control.el.dataset.gpCount || "2");
      const rt = getRuntime(control);
      rt.index = Math.floor(count / 2);
      const handle = /** @type {StudioContactHandle} */ (control.handle);
      handle.setState({ index: rt.index });
      if (active === control) this.select(control, ctx);
    },

    getCssTokens(control) {
      return formatOverrides(control);
    },

    unselect() {
      for (const fn of cleanups) fn();
      cleanups = [];
      active = null;
      activeCtx = null;
    },

    disposeControl() {
      // No timers or external resources held per selector.
    },
  };
}
