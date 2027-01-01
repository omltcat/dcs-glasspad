/*
 * Panel Studio — Non-destructive ``lamp`` primitive inspector.
 * Controls brightness and standard ``--gp-*`` lighting toggles on one lamp or
 * all lamps in the panel. Optional strength/spread sliders stay hidden unless
 * the skin explicitly opts in via ``data-studio-glow-vars="true"``.
 */

import {clearOverrides, formatOverrides, listen, requireEl, setOverride} from "./helpers.js";
import {inspectProperties} from "./appearance.js";

/**
 * @typedef {{
 *   lit: number,
 *   fill: boolean,
 *   text: boolean,
 *   shape: boolean,
 *   spill: boolean,
 * }} LampRuntime
 */

/**
 * Retrieve or initialize lamp runtime state.
 * @param {MountedStudioControl} control Lamp control record.
 * @returns {LampRuntime} Mutable lamp state.
 */
function getRuntime(control) {
  let rt = /** @type {LampRuntime | undefined} */ (control.runtime.lamp);
  if (!rt) {
    rt = { lit: 1, fill: true, text: true, shape: true, spill: true };
    control.runtime.lamp = rt;
  }
  return rt;
}

/**
 * Create the reusable ``lamp`` inspector controller.
 * @returns {PrimitiveInspector} Lamp inspector instance.
 */
export function createLampInspector() {
  /** @type {Array<() => void>} */
  let cleanups = [];
  /** @type {MountedStudioControl | null} */
  let active = null;
  let applyAll = false;

  /**
   * Apply a lamp's runtime toggles to its element and handle.
   * @param {MountedStudioControl} target Target lamp control.
   * @param {LampRuntime} rt Desired lamp lighting state.
   */
  function applyLamp(target, rt) {
    const handle = /** @type {StudioContactHandle} */ (target.handle);
    handle.setState({ lit: rt.lit });

    if (rt.fill) {
      target.el.style.removeProperty("--gp-light-bg");
      target.overrides.delete("--gp-light-bg");
    } else {
      setOverride(target, "--gp-light-bg", "transparent");
    }

    if (rt.text) {
      target.el.style.removeProperty("--gp-text-glow");
      target.overrides.delete("--gp-text-glow");
    } else {
      setOverride(target, "--gp-text-glow", "none");
    }

    if (rt.shape) {
      target.el.style.removeProperty("--gp-shape-glow");
      target.overrides.delete("--gp-shape-glow");
    } else {
      setOverride(target, "--gp-shape-glow", "none");
    }

    if (rt.spill) {
      target.el.style.removeProperty("--gp-outer-glow");
      target.overrides.delete("--gp-outer-glow");
    } else {
      setOverride(target, "--gp-outer-glow", "none");
    }
  }

  return {
    mountControl(control, ctx) {
      const handle = ctx.stage.mountContact(control.el);
      control.handle = handle;
      const rt = getRuntime(control);
      handle.setState({ lit: rt.lit });
    },

    select(control, ctx) {
      this.unselect();
      active = control;
      const p = ctx.panelEl;
      const rt = getRuntime(control);

      const level = requireEl("lamp-level", HTMLInputElement, p);
      const percent = requireEl("lamp-percent", HTMLElement, p);
      const chkFill = requireEl("lamp-fill", HTMLInputElement, p);
      const chkText = requireEl("lamp-text", HTMLInputElement, p);
      const chkShape = requireEl("lamp-shape", HTMLInputElement, p);
      const chkSpill = requireEl("lamp-spill", HTMLInputElement, p);
      const chkAll = requireEl("lamp-apply-all", HTMLInputElement, p);
      const glowWrap = requireEl("lamp-glow-vars-wrap", HTMLElement, p);

      const allLamps = ctx.controls.filter((c) => c.type === "lamp");
      chkAll.disabled = allLamps.length <= 1;
      chkAll.checked = applyAll && allLamps.length > 1;

      const glowHost = control.el.closest("[data-studio-glow-vars='true']");
      const hasGlowVars = Boolean(glowHost && ctx.stage.isEl(glowHost));
      glowWrap.classList.toggle("hidden", !hasGlowVars);

      const syncUi = () => {
        const pct = Math.round(rt.lit * 100);
        level.value = String(pct);
        percent.textContent = `${pct}%`;
        chkFill.checked = rt.fill;
        chkText.checked = rt.text;
        chkShape.checked = rt.shape;
        chkSpill.checked = rt.spill;
        ctx.setTelemetry([
          { key: "control", value: control.id },
          { key: "--gp-lit", value: rt.lit.toFixed(2) },
          { key: "fill", value: rt.fill ? "on" : "off" },
          { key: "text / shape / outer", value: `${rt.text ? "on" : "off"} / ${rt.shape ? "on" : "off"} / ${rt.spill ? "on" : "off"}`, wide: true },
        ]);
      };

      const applyCurrent = () => {
        const targets = chkAll.checked ? allLamps : [control];
        for (const t of targets) {
          const targetRt = getRuntime(t);
          if (t !== control) {
            targetRt.lit = rt.lit;
            targetRt.fill = rt.fill;
            targetRt.text = rt.text;
            targetRt.shape = rt.shape;
            targetRt.spill = rt.spill;
          }
          applyLamp(t, targetRt);
        }
        syncUi();
      };

      listen(chkAll, "change", () => {
        applyAll = chkAll.checked;
      }, cleanups);
      listen(level, "input", () => {
        rt.lit = level.valueAsNumber / 100;
        applyCurrent();
      }, cleanups);
      listen(chkFill, "change", () => { rt.fill = chkFill.checked; applyCurrent(); }, cleanups);
      listen(chkText, "change", () => { rt.text = chkText.checked; applyCurrent(); }, cleanups);
      listen(chkShape, "change", () => { rt.shape = chkShape.checked; applyCurrent(); }, cleanups);
      listen(chkSpill, "change", () => { rt.spill = chkSpill.checked; applyCurrent(); }, cleanups);

      for (const action of ["off", "on", "reset"]) {
        const btn = requireEl(`lamp-${action}`, HTMLButtonElement, p);
        listen(btn, "click", () => {
          rt.lit = action === "off" ? 0 : 1;
          if (action === "reset") {
            rt.fill = rt.text = rt.shape = rt.spill = true;
            if (hasGlowVars && glowHost && ctx.stage.isEl(glowHost)) {
              for (const slider of Array.from(glowWrap.querySelectorAll("input[data-glow]"))) {
                if (slider instanceof HTMLInputElement) {
                  slider.value = slider.defaultValue;
                  if (slider.dataset.glow) glowHost.style.removeProperty(`--${slider.dataset.glow}`);
                  if (slider.nextElementSibling) slider.nextElementSibling.textContent = `${slider.value}%`;
                }
              }
            }
          }
          applyCurrent();
        }, cleanups);
      }

      if (hasGlowVars && glowHost && ctx.stage.isEl(glowHost)) {
        for (const slider of Array.from(glowWrap.querySelectorAll("input[data-glow]"))) {
          if (!(slider instanceof HTMLInputElement)) continue;
          if (slider.nextElementSibling) slider.nextElementSibling.textContent = `${slider.value}%`;
          listen(slider, "input", () => {
            const name = slider.dataset.glow;
            if (name) glowHost.style.setProperty(`--${name}`, String(slider.valueAsNumber / 100));
            if (slider.nextElementSibling) slider.nextElementSibling.textContent = `${slider.value}%`;
          }, cleanups);
        }
      }

      syncUi();

      const extraHost = p.querySelector("[data-extra-settings]");
      if (extraHost instanceof HTMLElement) {
        extraHost.replaceChildren();
        inspectProperties(extraHost, "Illumination Tokens", [
          ["Lit text color", "--gp-light-color", "inherit"],
          ["Lit lens bg", "--gp-light-bg", "transparent"],
          ["Text glow", "--gp-text-glow", "none"],
          ["Symbol glow", "--gp-shape-glow", "none"],
          ["Outer glow", "--gp-outer-glow", "none"],
        ], control, ctx, cleanups);

        inspectProperties(extraHost, "Lens Surface & Bevels", [
          ["Corner radius", "--gp-radius", "0", 0, 25, 0.25],
          ["Unlit lens bg", "--gp-cap-bg", "#2a2d30"],
          ["Bevel", "--gp-bevel", "0", 0, 8, 0.1],
        ], control, ctx, cleanups);
      }
    },

    resetControl(control, ctx) {
      clearOverrides(control);
      const rt = getRuntime(control);
      rt.lit = 1;
      rt.fill = rt.text = rt.shape = rt.spill = true;
      const handle = /** @type {StudioContactHandle} */ (control.handle);
      handle.setState({ lit: 1 });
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
      // No timers or external resources held per lamp.
    },
  };
}
