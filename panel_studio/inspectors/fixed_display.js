/*
 * Panel Studio — Non-destructive ``fixed_display`` primitive inspector.
 * Reads computed CSS tokens and dataset formatting attributes on select,
 * and remounts only the edited readout element when formatting changes.
 */

import {
  clearOverrides,
  formatOverrides,
  listen,
  parseCssNumber,
  requireEl,
  restoreDataset,
  setOverride,
} from "./helpers.js";
import {inspectProperties} from "./appearance.js";

/**
 * Retrieve or initialize per-control fixed display runtime state.
 * @param {MountedStudioControl} control Fixed display control record.
 * @returns {{ text: string, lit: number }} Mutable display state.
 */
function getRuntime(control) {
  let rt = /** @type {{ text: string, lit: number } | undefined} */ (control.runtime.fixed);
  if (!rt) {
    rt = {
      text: control.el.dataset.preview ?? control.el.textContent?.trim() ?? "",
      lit: 1,
    };
    control.runtime.fixed = rt;
  }
  return rt;
}

/**
 * Create the reusable ``fixed_display`` inspector controller.
 * @returns {PrimitiveInspector} Fixed display inspector instance.
 */
export function createFixedDisplayInspector() {
  /** @type {Array<() => void>} */
  let cleanups = [];
  /** @type {MountedStudioControl | null} */
  let active = null;

  return {
    mountControl(control, ctx) {
      const rt = getRuntime(control);
      const handle = ctx.stage.mountContact(control.el);
      control.handle = handle;
      handle.setState({ text: rt.text, lit: rt.lit });
    },

    select(control, ctx) {
      this.unselect();
      active = control;
      const p = ctx.panelEl;
      const rt = getRuntime(control);
      const css = ctx.stage.getComputedStyle(control.el);
      const d = control.el.dataset;

      /** @param {string} key Element ID suffix. */
      const input = (key) => requireEl(`fixed-${key}`, HTMLInputElement, p);
      /** @param {string} key Element ID suffix. */
      const menu = (key) => requireEl(`fixed-${key}`, HTMLSelectElement, p);

      const value = input("input");
      const count = input("count");
      const font = menu("font");
      const light = input("light");
      const gap = input("gap");
      const rib = input("rib");
      const ghost = input("ghost");
      const frame = input("frame");
      const fields = {
        gpFormat: menu("format"),
        gpAlign: menu("align"),
        gpPad: menu("pad"),
        gpSign: menu("sign"),
        gpDecimals: menu("places"),
        gpDecimalMode: menu("mode"),
      };

      // Sync UI strictly from dataset & computed CSS without writing inline styles.
      value.value = rt.text;
      count.value = d.gpLength || "4";
      fields.gpFormat.value = d.gpFormat || "text";
      fields.gpAlign.value = d.gpAlign || (d.gpFormat === "number" ? "right" : "left");
      fields.gpPad.value = d.gpPad || "blank";
      fields.gpSign.value = d.gpSign || "";
      fields.gpDecimals.value = d.gpDecimals || "0";
      fields.gpDecimalMode.value = d.gpDecimalMode || "cell";
      font.value = control.el.style.getPropertyValue("--gp-display-font").trim() || "";
      light.value = String(Math.round(rt.lit * 100));
      gap.value = String(parseCssNumber(css.getPropertyValue("--gp-cell-gap"), 0));
      rib.value = String(parseCssNumber(css.getPropertyValue("--gp-divider-width"), 0));
      ghost.checked = css.getPropertyValue("--gp-inactive-glyph").includes("8");
      frame.checked = css.getPropertyValue("--gp-cell-frame").includes("inset");

      const syncDisabled = () => {
        const isText = fields.gpFormat.value === "text";
        fields.gpPad.disabled =
          fields.gpSign.disabled =
          fields.gpDecimalMode.disabled =
          fields.gpDecimals.disabled =
            isText;
      };
      const syncLabels = () => {
        for (const slider of [light, gap, rib]) {
          if (slider.nextElementSibling) slider.nextElementSibling.textContent = `${slider.value}%`;
        }
      };
      const emitTelemetry = () => {
        ctx.setTelemetry([
          { key: "control", value: control.id },
          { key: "cells", value: count.value },
          { key: "format", value: fields.gpFormat.value },
          { key: "brightness", value: `${light.value}%` },
          { key: "capacity", value: control.el.dataset.gpOverflow === "true" ? "OVERFLOW" : "OK" },
        ]);
      };

      syncDisabled();
      syncLabels();
      emitTelemetry();

      listen(value, "input", () => {
        rt.text = value.value;
        const handle = /** @type {StudioContactHandle} */ (control.handle);
        handle.setState({ text: rt.text });
        emitTelemetry();
      }, cleanups);
      listen(light, "input", () => {
        rt.lit = light.valueAsNumber / 100;
        const handle = /** @type {StudioContactHandle} */ (control.handle);
        handle.setState({ lit: rt.lit });
        syncLabels();
        emitTelemetry();
      }, cleanups);
      listen(gap, "input", () => {
        setOverride(control, "--gp-cell-gap", `${gap.value}cqh`);
        syncLabels();
      }, cleanups);
      listen(rib, "input", () => {
        setOverride(control, "--gp-divider-width", `${rib.value}cqh`);
        syncLabels();
      }, cleanups);
      listen(ghost, "change", () => {
        setOverride(control, "--gp-inactive-glyph", ghost.checked ? '"8"' : "none");
      }, cleanups);
      listen(frame, "change", () => {
        setOverride(control, "--gp-cell-frame", frame.checked ? "inset 0 0 0 1.5cqh #191918" : "none");
      }, cleanups);
      listen(font, "change", () => {
        if (font.value) setOverride(control, "--gp-display-font", font.value);
        else {
          control.el.style.removeProperty("--gp-display-font");
          control.overrides.delete("--gp-display-font");
        }
      }, cleanups);

      // Formatting attributes are read at mount time; remount only this control.
      for (const field of [count, ...Object.values(fields)]) {
        listen(field, "change", () => {
          if (!count.value || !count.validity.valid) count.value = d.gpLength || "4";
          d.gpLength = count.value;
          for (const [k, sel] of Object.entries(fields)) {
            if (k === "gpSign" && !sel.value) delete d[k];
            else d[k] = sel.value;
          }
          const handle = ctx.stage.mountContact(control.el);
          control.handle = handle;
          handle.setState({ text: rt.text, lit: rt.lit });
          syncDisabled();
          emitTelemetry();
        }, cleanups);
      }

      const extraHost = p.querySelector("[data-extra-settings]");
      if (extraHost instanceof HTMLElement) {
        extraHost.replaceChildren();
        inspectProperties(extraHost, "Colors, Glow & Sizing", [
          ["Display bg", "--gp-display-bg", "#060c0d"],
          ["Glyph color", "--gp-display-color", "#86ffa4"],
          ["Glyph glow", "--gp-display-glow", "none"],
          ["Font size", "--gp-display-size", ""],
          ["Cell width", "--gp-cell-width", ""],
          ["Side padding", "--gp-display-pad", "0"],
          ["Cells align", "--gp-cells-align", "center", undefined, undefined, undefined, ["center", "start", "end"]],
          ["Cell bg", "--gp-cell-bg", "transparent"],
          ["Inactive color", "--gp-inactive-color", "#14201b"],
          ["Divider color", "--gp-divider-color", "#262829"],
        ], control, ctx, cleanups);

        inspectProperties(extraHost, "Decimal Dot Placement", [
          ["Offset X", "--gp-decimal-x", "0cqh", -20, 20, 0.5],
          ["Bottom", "--gp-decimal-bottom", "15cqh", 0, 50, 0.5],
          ["Size", "--gp-decimal-size", "8cqh", 2, 24, 0.5],
        ], control, ctx, cleanups);
      }
    },

    resetControl(control, ctx) {
      clearOverrides(control);
      restoreDataset(control);
      const rt = getRuntime(control);
      rt.text = control.el.dataset.preview ?? "";
      rt.lit = 1;
      const handle = ctx.stage.mountContact(control.el);
      control.handle = handle;
      handle.setState({ text: rt.text, lit: rt.lit });
      if (active === control) this.select(control, ctx);
    },

    getCssTokens(control) {
      return formatOverrides(control);
    },

    unselect() {
      for (const fn of cleanups) fn();
      cleanups = [];
      active = null;
    },

    disposeControl() {
      // No timers or external resources held per display.
    },
  };
}
