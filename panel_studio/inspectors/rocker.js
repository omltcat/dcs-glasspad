/*
 * Panel Studio — Non-destructive ``rocker`` primitive inspector.
 * Detects split vs. flat geometry structurally via ``:scope > .gp-half-a``,
 * reads computed CSS defaults, and only writes inline overrides on edit.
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
import {inspectBooleanAttrs, inspectProperties} from "./appearance.js";

/**
 * @typedef {{
 *   mode: "spring" | "latch",
 *   force: "auto" | "up" | "center" | "down" | "left" | "right",
 *   state: string,
 *   pressed: boolean,
 * }} RockerRuntime
 */

/**
 * Retrieve or initialize per-control rocker runtime state.
 * @param {MountedStudioControl} control Rocker control record.
 * @returns {RockerRuntime} Mutable rocker state.
 */
function getRuntime(control) {
  let rt = /** @type {RockerRuntime | undefined} */ (control.runtime.rocker);
  if (!rt) {
    rt = {
      mode: "spring",
      force: "auto",
      state: control.el.dataset.gpState || "center",
      pressed: false,
    };
    control.runtime.rocker = rt;
  }
  return rt;
}

/**
 * Create the reusable ``rocker`` inspector controller.
 * @returns {PrimitiveInspector} Rocker inspector instance.
 */
export function createRockerInspector() {
  /** @type {Array<() => void>} */
  let cleanups = [];
  /** @type {MountedStudioControl | null} */
  let active = null;
  /** @type {InspectorContext | null} */
  let activeCtx = null;

  /**
   * Push rocker contract fields to the telemetry strip.
   * @param {MountedStudioControl} control Rocker control.
   * @param {InspectorContext} ctx Inspector context.
   * @param {string} [eventLabel] Optional event label.
   */
  function emitTelemetry(control, ctx, eventLabel) {
    const css = ctx.stage.getComputedStyle(control.el);
    const isSplit = Boolean(ctx.stage.query(":scope > .gp-half-a", control.el));
    const axis = control.el.dataset.gpAxis || "vertical";
    const perspProp = isSplit ? "--gp-tilt-perspective" : "--gp-flat-distance";
    ctx.setTelemetry([
      { key: "control", value: control.id },
      { key: "data-gp-state", value: control.el.dataset.gpState || "center" },
      { key: "data-gp-axis", value: axis },
      { key: "--gp-tilt", value: css.getPropertyValue("--gp-tilt").trim() || "12deg" },
      { key: perspProp, value: css.getPropertyValue(perspProp).trim() || (isSplit ? "360" : "3.6") },
      { key: "last event", value: eventLabel || "ready", wide: true },
    ]);
  }

  return {
    mountControl(control, ctx) {
      const rt = getRuntime(control);
      const handle = ctx.stage.mountContact(control.el, {
        onPress: (pos) => {
          rt.pressed = true;
          if (typeof pos === "string") {
            rt.state = pos;
            handle.setState({ state: pos });
          }
          if (active === control && activeCtx) emitTelemetry(control, activeCtx, `onPress -> ${pos}`);
        },
        onSelect: (pos) => {
          if (typeof pos === "string") {
            rt.state = pos;
            handle.setState({ state: pos });
          }
          if (active === control && activeCtx) emitTelemetry(control, activeCtx, `onSelect -> ${pos}`);
        },
        onRelease: (pos, _ev, cancelled) => {
          rt.pressed = false;
          if (rt.force !== "auto") rt.state = rt.force;
          else if (rt.mode === "spring") rt.state = "center";
          handle.setState({ state: rt.state });
          if (active === control && activeCtx) {
            emitTelemetry(control, activeCtx, cancelled ? `onRelease [cancelled]` : `onRelease ${pos}`);
          }
        },
      });
      control.handle = handle;
    },

    select(control, ctx) {
      this.unselect();
      active = control;
      activeCtx = ctx;
      const p = ctx.panelEl;
      const rt = getRuntime(control);
      const handle = /** @type {StudioContactHandle} */ (control.handle);
      const isSplit = Boolean(ctx.stage.query(":scope > .gp-half-a", control.el));
      const axis = control.el.dataset.gpAxis || "vertical";
      const across = axis === "horizontal";
      const unit = across ? "cqw" : "cqh";
      const css = ctx.stage.getComputedStyle(control.el);

      const sldTilt = requireEl("sld-rocker-tilt", HTMLInputElement, p);
      const valTilt = p.querySelector("#val-rocker-tilt");
      const sldPersp = requireEl("sld-rocker-persp", HTMLInputElement, p);
      const valPersp = p.querySelector("#val-rocker-persp");
      const sldShadow = requireEl("sld-rocker-shadow", HTMLInputElement, p);
      const valShadow = p.querySelector("#val-rocker-shadow");
      const sldFeather = requireEl("sld-rocker-feather", HTMLInputElement, p);
      const valFeather = p.querySelector("#val-rocker-feather");
      const extraHost = p.querySelector("[data-extra-settings]");

      // Sync sliders strictly from computed CSS.
      const tilt = parseCssNumber(css.getPropertyValue("--gp-tilt"), 12);
      const persp = isSplit
        ? parseCssNumber(css.getPropertyValue("--gp-tilt-perspective"), 360)
        : parseCssNumber(css.getPropertyValue("--gp-flat-distance"), 3.6) * 100;
      const shadow = parseCssNumber(css.getPropertyValue("--gp-press-shadow"), 0.16);
      const feather = parseCssNumber(css.getPropertyValue("--gp-shadow-feather"), isSplit ? 10 : 100);

      sldTilt.value = String(tilt);
      if (valTilt) valTilt.textContent = `${tilt.toFixed(1)}deg`;
      sldPersp.value = String(Math.round(persp));
      if (valPersp) valPersp.textContent = isSplit ? `${Math.round(persp)}${unit}` : `${(persp / 100).toFixed(2)}×`;
      sldShadow.value = String(shadow);
      if (valShadow) valShadow.textContent = shadow.toFixed(2);
      sldFeather.value = String(feather);
      if (valFeather) valFeather.textContent = `${Math.round(feather)}%`;

      const modeButtons = Array.from(p.querySelectorAll(".seg-btn[data-rocker-mode]"));
      for (const btn of modeButtons) {
        btn.classList.toggle("active", btn.getAttribute("data-rocker-mode") === rt.mode);
        listen(btn, "click", () => {
          const mode = btn.getAttribute("data-rocker-mode");
          if (mode !== "spring" && mode !== "latch") return;
          rt.mode = mode;
          for (const other of modeButtons) other.classList.toggle("active", other === btn);
          emitTelemetry(control, ctx, `mode -> ${mode}`);
        }, cleanups);
      }

      const forceButtons = Array.from(p.querySelectorAll(".seg-btn[data-force-rocker]"));
      for (const btn of forceButtons) {
        const raw = btn.getAttribute("data-force-rocker");
        if (raw === "up" || raw === "left") {
          const dir = across ? "left" : "up";
          btn.setAttribute("data-force-rocker", dir);
          btn.textContent = dir;
        } else if (raw === "down" || raw === "right") {
          const dir = across ? "right" : "down";
          btn.setAttribute("data-force-rocker", dir);
          btn.textContent = dir;
        }
        btn.classList.toggle("active", btn.getAttribute("data-force-rocker") === rt.force);
        listen(btn, "click", () => {
          const forced = btn.getAttribute("data-force-rocker");
          if (
            forced !== "auto" &&
            forced !== "up" &&
            forced !== "center" &&
            forced !== "down" &&
            forced !== "left" &&
            forced !== "right"
          ) {
            return;
          }
          rt.force = forced;
          for (const other of forceButtons) other.classList.toggle("active", other === btn);
          rt.state = forced === "auto" ? (rt.pressed ? rt.state : "center") : forced;
          handle.setState({ state: rt.state });
          emitTelemetry(control, ctx, `force -> ${forced}`);
        }, cleanups);
      }

      listen(sldTilt, "input", () => {
        const v = Number(sldTilt.value);
        setOverride(control, "--gp-tilt", `${v}deg`);
        if (valTilt) valTilt.textContent = `${v.toFixed(1)}deg`;
        emitTelemetry(control, ctx);
      }, cleanups);

      listen(sldPersp, "input", () => {
        const v = Number(sldPersp.value);
        if (isSplit) {
          setOverride(control, "--gp-tilt-perspective", `${v}${unit}`);
          if (valPersp) valPersp.textContent = `${v}${unit}`;
        } else {
          setOverride(control, "--gp-flat-distance", (v / 100).toFixed(2));
          if (valPersp) valPersp.textContent = `${(v / 100).toFixed(2)}×`;
        }
        emitTelemetry(control, ctx);
      }, cleanups);

      listen(sldShadow, "input", () => {
        const v = Number(sldShadow.value);
        setOverride(control, "--gp-press-shadow", v.toFixed(2));
        if (valShadow) valShadow.textContent = v.toFixed(2);
      }, cleanups);

      listen(sldFeather, "input", () => {
        const v = Number(sldFeather.value);
        setOverride(control, "--gp-shadow-feather", `${v}%`);
        if (valFeather) valFeather.textContent = `${v}%`;
      }, cleanups);

      const btnReset = p.querySelector("#btn-reset-rocker");
      if (btnReset) {
        listen(btnReset, "click", () => {
          for (const prop of ["--gp-tilt", "--gp-tilt-perspective", "--gp-flat-distance", "--gp-press-shadow", "--gp-shadow-feather"]) {
            control.el.style.removeProperty(prop);
            control.overrides.delete(prop);
          }
          this.select(control, ctx);
          emitTelemetry(control, ctx, "tilt reset to skin");
        }, cleanups);
      }

      if (extraHost instanceof HTMLElement) {
        extraHost.replaceChildren();
        inspectProperties(extraHost, "Cap Surface, Rest Shadow & Bevels", [
          ["Rest shadow", "--gp-rest-shadow", "0.06", 0, 1, 0.01],
          ["Corner radius", "--gp-radius", "0", 0, 25, 0.25],
          ["Cap fill", "--gp-cap-bg", "#8c9296"],
          ["Bevel", "--gp-bevel", "2.5", 0, 8, 0.1],
        ], control, ctx, cleanups);

        inspectBooleanAttrs(extraHost, "Behavior Attributes", [
          { attr: "data-gp-cancel-outside", label: "Cancel on leave" },
        ], control, cleanups);
      }

      emitTelemetry(control, ctx, `selected ${control.id}`);
    },

    resetControl(control, ctx) {
      clearOverrides(control);
      control.el.classList.remove("hide-bg", "hide-face", "hide-markings", "show-bounds");
      restoreDataset(control);
      const rt = getRuntime(control);
      rt.mode = "spring";
      rt.force = "auto";
      rt.state = control.el.dataset.gpState || "center";
      rt.pressed = false;
      const handle = /** @type {StudioContactHandle} */ (control.handle);
      handle.setState({ state: rt.state });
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
      // No timers or external resources held per rocker.
    },
  };
}
