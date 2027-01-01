/*
 * Panel Studio — Non-destructive ``button`` primitive inspector.
 * Never overwrites author CSS on mount/select; reads computed tokens into the
 * sidebar and records explicit inline overrides only when adjusted.
 */

import {
  clearOverrides,
  formatOverrides,
  listen,
  parseCssNumber,
  parseFilterFn,
  requireEl,
  restoreDataset,
  setOverride,
} from "./helpers.js";
import {inspectBooleanAttrs, inspectProperties} from "./appearance.js";

/**
 * @typedef {{
 *   mode: "momentary" | "toggle",
 *   lit: number,
 *   holdDown: boolean,
 *   pressed: boolean,
 *   downOverride: boolean,
 * }} ButtonRuntime
 */

/**
 * Retrieve or initialize per-control button runtime state.
 * @param {MountedStudioControl} control Button control record.
 * @returns {ButtonRuntime} Mutable button state.
 */
function getRuntime(control) {
  let rt = /** @type {ButtonRuntime | undefined} */ (control.runtime.button);
  if (!rt) {
    const initialLit = control.el.dataset.gpLit === "true"
      ? parseCssNumber(control.el.style.getPropertyValue("--gp-lit"), 1)
      : 0;
    rt = {
      mode: "momentary",
      lit: initialLit,
      holdDown: control.el.dataset.gpState === "down",
      pressed: false,
      downOverride: false,
    };
    control.runtime.button = rt;
  }
  return rt;
}

/**
 * Create the reusable ``button`` inspector controller.
 * @returns {PrimitiveInspector} Button inspector instance.
 */
export function createButtonInspector() {
  /** @type {Array<() => void>} */
  let cleanups = [];
  /** @type {MountedStudioControl | null} */
  let active = null;
  /** @type {InspectorContext | null} */
  let activeCtx = null;

  /**
   * Push button contract fields to the bottom telemetry strip.
   * @param {MountedStudioControl} control Button control.
   * @param {InspectorContext} ctx Inspector context.
   * @param {string} [eventLabel] Optional event label.
   */
  function emitTelemetry(control, ctx, eventLabel) {
    const rt = getRuntime(control);
    ctx.setTelemetry([
      { key: "control", value: control.id },
      { key: "data-gp-state", value: control.el.dataset.gpState || "up" },
      { key: "data-gp-lit", value: control.el.dataset.gpLit || "false" },
      { key: "--gp-lit", value: rt.lit.toFixed(2) },
      { key: "last event", value: eventLabel || "ready", wide: true },
    ]);
  }

  /**
   * Mount or remove a button's optional stationary ``.gp-layer-down`` SVG.
   * @param {MountedStudioControl} control Button control.
   * @param {InspectorContext} ctx Inspector context.
   * @param {boolean} enabled True to show the down-override layer.
   */
  function setDownOverride(control, ctx, enabled) {
    const existing = ctx.stage.query(":scope > .gp-layer-down", control.el);
    const tplId = ctx.panel.downOverrides?.[control.id];
    const tplHtml = tplId ? ctx.pack.templates.get(tplId) : undefined;
    if (enabled && tplHtml && !existing) {
      const frag = ctx.stage.parseFragment(tplHtml);
      const face = ctx.stage.query(":scope > .gp-layer-face", control.el);
      if (face && face.nextSibling) control.el.insertBefore(frag, face.nextSibling);
      else control.el.appendChild(frag);
    } else if ((!enabled || !tplHtml) && existing) {
      existing.remove();
    }
    getRuntime(control).downOverride = enabled && Boolean(tplHtml);
  }

  return {
    mountControl(control, ctx) {
      const rt = getRuntime(control);
      const handle = ctx.stage.mountContact(control.el, {
        onPress: () => {
          rt.pressed = true;
          rt.lit = rt.mode === "toggle" ? (rt.lit > 0 ? 0 : 1) : 1;
          handle.setState({ state: "down", lit: rt.lit });
          if (active === control && activeCtx) {
            const sld = activeCtx.panelEl.querySelector("#sld-lit");
            const val = activeCtx.panelEl.querySelector("#val-lit");
            if (sld instanceof HTMLInputElement) sld.value = rt.lit.toFixed(2);
            if (val) val.textContent = rt.lit.toFixed(2);
            emitTelemetry(control, activeCtx, `onPress (${control.id})`);
          }
        },
        onRelease: (_pos, _ev, cancelled) => {
          rt.pressed = false;
          if (rt.mode === "momentary") rt.lit = 0;
          const nextState = rt.holdDown ? "down" : "up";
          handle.setState({ state: nextState, lit: rt.lit });
          if (active === control && activeCtx) {
            const sld = activeCtx.panelEl.querySelector("#sld-lit");
            const val = activeCtx.panelEl.querySelector("#val-lit");
            if (sld instanceof HTMLInputElement) sld.value = rt.lit.toFixed(2);
            if (val) val.textContent = rt.lit.toFixed(2);
            emitTelemetry(
              control,
              activeCtx,
              cancelled ? `onRelease [cancelled] (${control.id})` : `onRelease (${control.id})`
            );
          }
        },
      });
      control.handle = handle;
      if (control.el.dataset.gpLit === "true") {
        handle.setState({ lit: rt.lit });
      }
    },

    select(control, ctx) {
      this.unselect();
      active = control;
      activeCtx = ctx;
      const p = ctx.panelEl;
      const rt = getRuntime(control);
      const css = ctx.stage.getComputedStyle(control.el);
      const handle = /** @type {StudioContactHandle} */ (control.handle);

      const sldLit = requireEl("sld-lit", HTMLInputElement, p);
      const valLit = p.querySelector("#val-lit");
      const sldDx = requireEl("sld-dx", HTMLInputElement, p);
      const valDx = p.querySelector("#val-dx");
      const sldDy = requireEl("sld-dy", HTMLInputElement, p);
      const valDy = p.querySelector("#val-dy");
      const sldScale = requireEl("sld-scale", HTMLInputElement, p);
      const valScale = p.querySelector("#val-scale");
      const sldBright = requireEl("sld-bright", HTMLInputElement, p);
      const valBright = p.querySelector("#val-bright");
      const chkHoldDown = requireEl("chk-hold-down", HTMLInputElement, p);
      const chkDownOverride = requireEl("chk-down-override", HTMLInputElement, p);
      const extraHost = p.querySelector("[data-extra-settings]");

      // Sync sliders strictly from computed CSS + runtime state (no writes!).
      const dx = parseCssNumber(css.getPropertyValue("--gp-press-dx"), 0);
      const dy = parseCssNumber(css.getPropertyValue("--gp-press-dy"), 1);
      const scale = parseCssNumber(css.getPropertyValue("--gp-press-scale"), 0.97);
      const bright = parseFilterFn(css.getPropertyValue("--gp-press-filter"), "brightness", 0.86);

      sldLit.value = rt.lit.toFixed(2);
      if (valLit) valLit.textContent = rt.lit.toFixed(2);
      sldDx.value = String(dx);
      if (valDx) valDx.textContent = `${dx.toFixed(2)}%`;
      sldDy.value = String(dy);
      if (valDy) valDy.textContent = `${dy.toFixed(2)}%`;
      sldScale.value = String(scale);
      if (valScale) valScale.textContent = scale.toFixed(3);
      sldBright.value = String(bright);
      if (valBright) valBright.textContent = bright.toFixed(2);
      chkHoldDown.checked = rt.holdDown;

      const tplId = ctx.panel.downOverrides?.[control.id];
      const hasOverride = Boolean(tplId && ctx.pack.templates.has(tplId));
      chkDownOverride.disabled = !hasOverride;
      chkDownOverride.checked = hasOverride && rt.downOverride;

      const modeButtons = Array.from(p.querySelectorAll(".seg-btn[data-mode]"));
      for (const btn of modeButtons) {
        btn.classList.toggle("active", btn.getAttribute("data-mode") === rt.mode);
        listen(btn, "click", () => {
          const mode = btn.getAttribute("data-mode");
          if (mode !== "momentary" && mode !== "toggle") return;
          rt.mode = mode;
          for (const other of modeButtons) other.classList.toggle("active", other === btn);
          emitTelemetry(control, ctx, `mode -> ${mode}`);
        }, cleanups);
      }

      listen(chkHoldDown, "change", () => {
        rt.holdDown = chkHoldDown.checked;
        handle.setState({ state: rt.holdDown || rt.pressed ? "down" : "up" });
        emitTelemetry(control, ctx, `force down -> ${rt.holdDown}`);
      }, cleanups);

      /** @param {number} v New illumination value in [0..1]. */
      const applyLit = (v) => {
        rt.lit = Math.max(0, Math.min(1, v));
        sldLit.value = rt.lit.toFixed(2);
        if (valLit) valLit.textContent = rt.lit.toFixed(2);
        handle.setState({ lit: rt.lit });
        emitTelemetry(control, ctx);
      };
      listen(sldLit, "input", () => applyLit(Number(sldLit.value)), cleanups);
      const btnOff = p.querySelector("#btn-lit-off");
      const btnOn = p.querySelector("#btn-lit-on");
      if (btnOff) listen(btnOff, "click", () => applyLit(0), cleanups);
      if (btnOn) listen(btnOn, "click", () => applyLit(1), cleanups);

      listen(sldDx, "input", () => {
        const v = Number(sldDx.value);
        setOverride(control, "--gp-press-dx", `${v}%`);
        if (valDx) valDx.textContent = `${v.toFixed(2)}%`;
      }, cleanups);
      listen(sldDy, "input", () => {
        const v = Number(sldDy.value);
        setOverride(control, "--gp-press-dy", `${v}%`);
        if (valDy) valDy.textContent = `${v.toFixed(2)}%`;
      }, cleanups);
      listen(sldScale, "input", () => {
        const v = Number(sldScale.value);
        setOverride(control, "--gp-press-scale", String(v));
        if (valScale) valScale.textContent = v.toFixed(3);
      }, cleanups);
      listen(sldBright, "input", () => {
        const v = Number(sldBright.value);
        setOverride(control, "--gp-press-filter", `brightness(${v.toFixed(2)})`);
        if (valBright) valBright.textContent = v.toFixed(2);
      }, cleanups);

      const btnResetMotion = p.querySelector("#btn-reset-motion");
      if (btnResetMotion) {
        listen(btnResetMotion, "click", () => {
          for (const prop of ["--gp-press-dx", "--gp-press-dy", "--gp-press-scale", "--gp-press-filter"]) {
            control.el.style.removeProperty(prop);
            control.overrides.delete(prop);
          }
          this.select(control, ctx);
          emitTelemetry(control, ctx, "motion reset to skin");
        }, cleanups);
      }

      listen(chkDownOverride, "change", () => {
        setDownOverride(control, ctx, chkDownOverride.checked);
        emitTelemetry(control, ctx, chkDownOverride.checked ? "down_override on" : "down_override off");
      }, cleanups);

      if (extraHost instanceof HTMLElement) {
        extraHost.replaceChildren();
        inspectProperties(extraHost, "Cap Surface & Bevels", [
          ["Corner radius", "--gp-radius", "0", 0, 25, 0.25],
          ["Cap fill", "--gp-cap-bg", "#2a2d30"],
          ["Bevel", "--gp-bevel", "2.5", 0, 8, 0.1],
        ], control, ctx, cleanups);

        inspectProperties(extraHost, "Illumination Tokens", [
          ["Lit text color", "--gp-light-color", "inherit"],
          ["Lit lens bg", "--gp-light-bg", "transparent"],
          ["Text glow", "--gp-text-glow", "none"],
          ["Symbol glow", "--gp-shape-glow", "none"],
          ["Outer glow", "--gp-outer-glow", "none"],
        ], control, ctx, cleanups);

        inspectBooleanAttrs(extraHost, "Behavior Attributes", [
          { attr: "data-gp-cancel-outside", label: "Cancel on leave" },
        ], control, cleanups);
      }

      emitTelemetry(control, ctx, `selected ${control.id}`);
    },

    resetControl(control, ctx) {
      clearOverrides(control);
      setDownOverride(control, ctx, false);
      control.el.classList.remove("hide-bg", "hide-face", "hide-markings", "hide-illuminated", "show-bounds");
      restoreDataset(control);
      const rt = getRuntime(control);
      rt.mode = "momentary";
      rt.holdDown = control.el.dataset.gpState === "down";
      rt.pressed = false;
      rt.lit = control.el.dataset.gpLit === "true" ? 1 : 0;
      const handle = /** @type {StudioContactHandle} */ (control.handle);
      handle.setState({ state: rt.holdDown ? "down" : "up", lit: rt.lit });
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
      // No timers or external resources held per button.
    },
  };
}
