/*
 * Panel Studio — Non-destructive ``switch`` primitive inspector.
 * Supports multiple switches per panel, axis-aware 2/3-way travel, 4-way
 * spring-return or latch inspection, optional marking layout controls, and
 * simulated game feedback sync.
 */

import {clearOverrides, formatOverrides, listen, requireEl, restoreDataset} from "./helpers.js";
import {createFoldSection, inspectBooleanAttrs} from "./appearance.js";

/** @type {readonly SwitchPosition[]} */
const FOUR_WAY_CYCLE = ["center", "up", "right", "down", "left"];

/**
 * Check whether a switch control uses the 4-way cardinal axis.
 * @param {MountedStudioControl} control Switch control record.
 * @returns {boolean} True when ``data-gp-axis="4way"``.
 */
function isFourWay(control) {
  return control.el.dataset.gpAxis === "4way";
}

/**
 * @typedef {{
 *   syncMode: "local" | "optimistic" | "authoritative",
 *   delayMs: number,
 *   reject: boolean,
 *   springReturn: boolean,
 *   gameState: string,
 *   requested: string,
 *   sync: PrimitiveSync<string> | null,
 *   timers: Set<number>,
 * }} SwitchRuntime
 */

/**
 * Retrieve or initialize per-control switch runtime state.
 * @param {MountedStudioControl} control Switch control record.
 * @returns {SwitchRuntime} Mutable switch state.
 */
function getRuntime(control) {
  let rt = /** @type {SwitchRuntime | undefined} */ (control.runtime.sw);
  if (!rt) {
    const fourWay = isFourWay(control);
    const horizontal = control.el.dataset.gpAxis === "horizontal";
    const fallback = (fourWay || control.el.dataset.gpCenter === "true")
      ? "center"
      : (horizontal ? "right" : "down");
    rt = {
      syncMode: "local",
      delayMs: 400,
      reject: false,
      springReturn: fourWay,
      gameState: control.el.dataset.gpState || fallback,
      requested: "—",
      sync: null,
      timers: new Set(),
    };
    control.runtime.sw = rt;
  }
  return rt;
}

/**
 * Clear pending simulated game response timers on a switch control.
 * @param {SwitchRuntime} rt Switch runtime state.
 */
function clearTimers(rt) {
  for (const id of rt.timers) clearTimeout(id);
  rt.timers.clear();
}

/**
 * Create the reusable ``switch`` inspector controller.
 * @returns {PrimitiveInspector} Switch inspector instance.
 */
export function createSwitchInspector() {
  /** @type {Array<() => void>} */
  let cleanups = [];
  /** @type {MountedStudioControl | null} */
  let active = null;
  /** @type {InspectorContext | null} */
  let activeCtx = null;

  /**
   * Update telemetry and sidebar position buttons for the active switch.
   * @param {MountedStudioControl} control Switch control.
   * @param {InspectorContext} ctx Inspector context.
   */
  function syncUiState(control, ctx) {
    const rt = getRuntime(control);
    const fourWay = isFourWay(control);
    const state = control.el.dataset.gpState || rt.gameState;
    const choices = Array.from(ctx.panelEl.querySelectorAll("button[data-toggle-state]"));
    for (const choice of choices) {
      const isMatch = choice.getAttribute("data-toggle-state") === state;
      choice.classList.toggle("active", isMatch);
      choice.setAttribute("aria-pressed", String(isMatch));
    }
    const status = ctx.panelEl.querySelector("#sync-status");
    if (status instanceof HTMLOutputElement) {
      status.value = rt.syncMode === "local"
        ? "Game disconnected"
        : `Request ${rt.requested} · Game ${rt.gameState}`;
    }
    ctx.setTelemetry([
      { key: "control", value: control.id },
      { key: "data-gp-state", value: state },
      { key: "data-gp-axis", value: control.el.dataset.gpAxis || "vertical" },
      { key: "positions", value: fourWay ? "4-way" : (control.el.dataset.gpCenter === "true" ? "3-way" : "2-way") },
      { key: "game", value: rt.gameState, wide: true },
    ]);
  }

  /**
   * Rebuild the switch's simulated ``stage.sync()`` binding.
   * @param {MountedStudioControl} control Switch control.
   * @param {InspectorContext} ctx Inspector context.
   */
  function rebuildSync(control, ctx) {
    const rt = getRuntime(control);
    rt.sync?.dispose();
    clearTimers(rt);
    const fourWay = isFourWay(control);
    const horizontal = control.el.dataset.gpAxis === "horizontal";
    const lastPos = horizontal ? "right" : "down";
    const fallback = (fourWay || control.el.dataset.gpCenter === "true") ? "center" : lastPos;
    rt.gameState = control.el.dataset.gpState || fallback;
    rt.requested = "—";
    const handle = /** @type {StudioContactHandle} */ (control.handle);
    rt.sync = ctx.stage.sync({
      mode: rt.syncMode,
      initial: rt.gameState,
      timeoutMs: 900,
      render: (state) => {
        handle.setState({ state });
        if (active === control && activeCtx) syncUiState(control, activeCtx);
      },
      send: (value) => {
        if (rt.syncMode === "local") return;
        rt.requested = value;
        if (active === control && activeCtx) syncUiState(control, activeCtx);
        const refused = rt.reject;
        const id = window.setTimeout(() => {
          rt.timers.delete(id);
          if (!refused) rt.gameState = value;
          rt.sync?.receive(rt.gameState);
          if (active === control && activeCtx) syncUiState(control, activeCtx);
        }, rt.delayMs);
        rt.timers.add(id);
      },
    });
  }

  return {
    mountControl(control, ctx) {
      const rt = getRuntime(control);
      const handle = ctx.stage.mountContact(control.el, {
        onSelect(position) {
          if (isFourWay(control)) {
            if (position === null) {
              const idx = FOUR_WAY_CYCLE.findIndex(pos => pos === control.el.dataset.gpState);
              rt.sync?.request(FOUR_WAY_CYCLE[(idx + 1) % FOUR_WAY_CYCLE.length]);
            } else if (typeof position === "string") {
              rt.sync?.request(position);
            }
            return;
          }
          const horizontal = control.el.dataset.gpAxis === "horizontal";
          const firstPos = horizontal ? "left" : "up";
          const lastPos = horizontal ? "right" : "down";
          if (position === null) {
            const current = control.el.dataset.gpState;
            const two = control.el.dataset.gpCenter !== "true";
            const next = current === firstPos
              ? (two ? lastPos : "center")
              : current === "center"
              ? lastPos
              : firstPos;
            rt.sync?.request(next);
          } else if (typeof position === "string") {
            rt.sync?.request(position);
          }
        },
        onSwitchRelease() {
          if (isFourWay(control) && rt.springReturn) {
            rt.sync?.request("center");
          }
        },
      });
      control.handle = handle;
      rebuildSync(control, ctx);
    },

    select(control, ctx) {
      this.unselect();
      active = control;
      activeCtx = ctx;
      const p = ctx.panelEl;
      const rt = getRuntime(control);
      const fourWay = isFourWay(control);
      const horizontal = control.el.dataset.gpAxis === "horizontal";
      const firstPos = horizontal ? "left" : "up";
      const lastPos = horizontal ? "right" : "down";

      const layout = requireEl("switch-labels", HTMLSelectElement, p);
      const align = requireEl("switch-align", HTMLSelectElement, p);
      const lines = requireEl("switch-lines", HTMLInputElement, p);
      const travelGroup = requireEl("switch-travel-group", HTMLElement, p);
      const fourWayGroup = requireEl("switch-4way-group", HTMLElement, p);
      const posLinear = requireEl("switch-pos-linear", HTMLElement, p);
      const posFourWay = requireEl("switch-pos-4way", HTMLElement, p);
      const springOn = requireEl("sw-spring-on", HTMLButtonElement, p);
      const springOff = requireEl("sw-spring-off", HTMLButtonElement, p);
      const twoWay = requireEl("two-way", HTMLButtonElement, p);
      const threeWay = requireEl("three-way", HTMLButtonElement, p);
      const syncMode = requireEl("sync-mode", HTMLSelectElement, p);
      const syncDelay = requireEl("sync-delay", HTMLInputElement, p);
      const syncReject = requireEl("sync-reject", HTMLInputElement, p);
      const syncExternal = requireEl("sync-external", HTMLButtonElement, p);
      const syncMs = requireEl("sync-ms", HTMLOutputElement, p);
      const extraHost = p.querySelector("[data-extra-settings]");

      travelGroup.classList.toggle("hidden", fourWay);
      fourWayGroup.classList.toggle("hidden", !fourWay);
      posLinear.classList.toggle("hidden", fourWay);
      posFourWay.classList.toggle("hidden", !fourWay);

      const assemblyCandidate = control.el.closest(".gp-assembly");
      const assembly = assemblyCandidate && ctx.stage.isEl(assemblyCandidate) ? assemblyCandidate : null;
      const hasSideOrEnd = Boolean(assembly && ctx.stage.query(".side-labels, .end-labels", assembly));
      const layoutGroup = p.querySelector("#switch-layout-group");
      if (layoutGroup instanceof HTMLElement) {
        layoutGroup.classList.toggle("hidden", !hasSideOrEnd);
      }
      if (assembly && hasSideOrEnd) {
        layout.value = assembly.dataset.layout || "side";
        lines.checked = assembly.classList.contains("with-lines");
      }

      const syncSpringUi = () => {
        springOn.classList.toggle("active", rt.springReturn);
        springOn.setAttribute("aria-pressed", String(rt.springReturn));
        springOff.classList.toggle("active", !rt.springReturn);
        springOff.setAttribute("aria-pressed", String(!rt.springReturn));
      };

      const syncTravelUi = () => {
        if (fourWay) {
          syncSpringUi();
          return;
        }
        const isThree = control.el.dataset.gpCenter === "true";
        twoWay.classList.toggle("active", !isThree);
        twoWay.setAttribute("aria-pressed", String(!isThree));
        threeWay.classList.toggle("active", isThree);
        threeWay.setAttribute("aria-pressed", String(isThree));
        for (const choice of Array.from(posLinear.querySelectorAll("button[data-toggle-state]"))) {
          const slot = choice.getAttribute("data-toggle-slot");
          if (slot === "first") {
            choice.setAttribute("data-toggle-state", firstPos);
            choice.textContent = horizontal ? "Left" : "Up";
          } else if (slot === "center") {
            choice.classList.toggle("hidden", !isThree);
          } else if (slot === "last") {
            choice.setAttribute("data-toggle-state", lastPos);
            choice.textContent = horizontal ? "Right" : "Down";
          }
        }
      };

      syncMode.value = rt.syncMode;
      syncDelay.value = String(rt.delayMs);
      syncMs.value = `${rt.delayMs} ms`;
      syncReject.checked = rt.reject;
      syncDelay.disabled = syncReject.disabled = syncExternal.disabled = rt.syncMode === "local";

      syncTravelUi();
      syncUiState(control, ctx);

      listen(layout, "change", () => {
        if (assembly) assembly.dataset.layout = layout.value;
      }, cleanups);
      listen(align, "change", () => {
        if (!assembly) return;
        for (const strip of ctx.stage.queryAll(".side-labels, .end-labels", assembly)) {
          strip.setAttribute("data-gp-align", align.value);
        }
      }, cleanups);
      listen(lines, "change", () => {
        if (assembly) assembly.classList.toggle("with-lines", lines.checked);
      }, cleanups);

      for (const springBtn of [springOn, springOff]) {
        listen(springBtn, "click", () => {
          rt.springReturn = springBtn === springOn;
          syncSpringUi();
          if (rt.springReturn && control.el.dataset.gpState !== "center") {
            rt.sync?.request("center");
          }
        }, cleanups);
      }

      for (const modeBtn of [twoWay, threeWay]) {
        listen(modeBtn, "click", () => {
          const isThree = modeBtn === threeWay;
          control.el.dataset.gpCenter = String(isThree);
          if (!isThree && control.el.dataset.gpState === "center") {
            const handle = /** @type {StudioContactHandle} */ (control.handle);
            handle.setState({ state: lastPos });
          }
          syncTravelUi();
          rebuildSync(control, ctx);
          syncUiState(control, ctx);
        }, cleanups);
      }

      for (const choice of Array.from(p.querySelectorAll("button[data-toggle-state]"))) {
        listen(choice, "click", () => {
          const targetState = choice.getAttribute("data-toggle-state");
          if (targetState) rt.sync?.request(targetState);
        }, cleanups);
      }

      listen(syncMode, "change", () => {
        const mode = syncMode.value;
        if (mode !== "local" && mode !== "optimistic" && mode !== "authoritative") return;
        rt.syncMode = mode;
        syncDelay.disabled = syncReject.disabled = syncExternal.disabled = mode === "local";
        rebuildSync(control, ctx);
        syncUiState(control, ctx);
      }, cleanups);
      listen(syncDelay, "input", () => {
        rt.delayMs = syncDelay.valueAsNumber;
        syncMs.value = `${rt.delayMs} ms`;
      }, cleanups);
      listen(syncReject, "change", () => {
        rt.reject = syncReject.checked;
      }, cleanups);
      listen(syncExternal, "click", () => {
        if (fourWay) {
          const idx = FOUR_WAY_CYCLE.findIndex(pos => pos === rt.gameState);
          rt.gameState = FOUR_WAY_CYCLE[(idx + 1) % FOUR_WAY_CYCLE.length];
        } else {
          rt.gameState = rt.gameState === firstPos ? lastPos : firstPos;
        }
        rt.sync?.receive(rt.gameState);
        syncUiState(control, ctx);
      }, cleanups);

      if (extraHost instanceof HTMLElement) {
        extraHost.replaceChildren();
        const boolAttrs = fourWay
          ? [{ attr: "data-gp-cancel-outside", label: "Cancel on leave" }]
          : [
              { attr: "data-gp-reverse-mouse", label: "Reverse mouse buttons" },
              { attr: "data-gp-cancel-outside", label: "Cancel on leave" },
            ];
        inspectBooleanAttrs(extraHost, "Behavior Attributes", boolAttrs, control, cleanups);

        const { details, body } = createFoldSection("Contract Attributes", false);
        const info = document.createElement("div");
        info.className = "attr-list";
        for (const [k, v] of [
          ["data-gp-axis", control.el.dataset.gpAxis || "vertical"],
          ["data-gp-span", control.el.dataset.gpSpan || "default"],
          ["data-gp-stops", control.el.dataset.gpStops || "uniform"],
          ["data-gp-origin", `${control.el.dataset.gpOriginX ?? 50}%, ${control.el.dataset.gpOriginY ?? 50}%`],
        ]) {
          const line = document.createElement("div");
          line.className = "attr-row";
          const kc = document.createElement("code");
          kc.textContent = k;
          const vc = document.createElement("span");
          vc.textContent = v;
          line.append(kc, vc);
          info.append(line);
        }
        body.append(info);
        extraHost.append(details);
      }
    },

    resetControl(control, ctx) {
      clearOverrides(control);
      void ctx.stage.refreshLighting(control.el);
      control.el.classList.remove("hide-bg", "show-bounds");
      restoreDataset(control);
      const rt = getRuntime(control);
      rt.syncMode = "local";
      rt.reject = false;
      rt.springReturn = isFourWay(control);
      rebuildSync(control, ctx);
      const handle = /** @type {StudioContactHandle} */ (control.handle);
      handle.setState({ state: rt.gameState });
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

    disposeControl(control) {
      const rt = /** @type {SwitchRuntime | undefined} */ (control.runtime.sw);
      if (!rt) return;
      rt.sync?.dispose();
      rt.sync = null;
      clearTimers(rt);
    },
  };
}
