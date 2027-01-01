/*
 * Panel Studio — Non-destructive ``screen`` primitive inspector.
 * Leaves author screen CSS untouched on load; reads computed blend modes,
 * filters, fit, and background color when selected.
 */

import {
  clearOverrides,
  formatOverrides,
  listen,
  parseFilterFn,
  requireEl,
  restoreDataset,
  setOverride,
  toHexColor,
} from "./helpers.js";
import {inspectProperties} from "./appearance.js";

/**
 * Draw the sample navigation compass/route illustration onto a canvas.
 * @param {HTMLCanvasElement} canvas Preview surface (typically 1200×900).
 */
function drawNavigation(canvas) {
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.fillStyle = "black";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.translate(canvas.width / 2, canvas.height / 2);
  ctx.strokeStyle = "#548b79";
  ctx.lineWidth = 2;
  for (const radius of [165, 330]) {
    ctx.beginPath();
    ctx.arc(0, 0, radius, 0, Math.PI * 2);
    ctx.stroke();
  }
  ctx.textAlign = "center";
  ctx.font = "bold 36px monospace";
  ctx.fillStyle = "#8bffaf";
  for (let degree = 0; degree < 360; degree += 5) {
    ctx.beginPath();
    ctx.moveTo(0, -330);
    ctx.lineTo(0, degree % 30 ? -316 : -298);
    ctx.stroke();
    if (degree % 30 === 0) {
      const cardinal = ["N", "E", "S", "W"][degree / 90];
      ctx.fillText(cardinal || String(degree / 10), 0, -352);
    }
    ctx.rotate(Math.PI / 36);
  }
  ctx.lineWidth = 5;
  ctx.strokeStyle = "#5bdeff";
  ctx.stroke(new Path2D("M-310 235 L-124 198 L124 -198 L385 -245"));
  for (const [x, y] of [[-124, 198], [124, -198]]) {
    ctx.save();
    ctx.translate(x, y);
    const point = new Path2D("M0 -16 L16 0 L0 16 L-16 0 Z");
    ctx.fillStyle = "black";
    ctx.fill(point);
    ctx.stroke(point);
    ctx.restore();
  }
  ctx.fillStyle = "#5bdeff";
  ctx.font = "bold 28px monospace";
  ctx.fillText("RIDGE", 169, -152);
  ctx.rotate((32 * Math.PI) / 180);
  ctx.fillStyle = "white";
  ctx.fill(
    new Path2D(
      "M0 -52 L7 -40 L7 -9 L50 10 L50 17 L7 10 L6 36 L19 46 L19 50 L0 46 L-19 50 L-19 46 L-6 36 L-7 10 L-50 17 L-50 10 L-7 -9 L-7 -40 Z"
    )
  );
}

/**
 * @typedef {{
 *   localUrl: string | null,
 *   localImg: HTMLImageElement | null,
 *   originalMedia: HTMLElement | null,
 *   revokeUrl: ((url: string) => void) | null,
 * }} ScreenRuntime
 */

/**
 * Retrieve or initialize per-control screen runtime state.
 * @param {MountedStudioControl} control Screen control record.
 * @returns {ScreenRuntime} Mutable screen state.
 */
function getRuntime(control) {
  let rt = /** @type {ScreenRuntime | undefined} */ (control.runtime.screen);
  if (!rt) {
    rt = { localUrl: null, localImg: null, originalMedia: null, revokeUrl: null };
    control.runtime.screen = rt;
  }
  return rt;
}

/**
 * Restore the screen's original media element and revoke any local object URL.
 * @param {MountedStudioControl} control Screen control record.
 */
function restoreMedia(control) {
  const rt = getRuntime(control);
  if (rt.localUrl && rt.revokeUrl) rt.revokeUrl(rt.localUrl);
  rt.localUrl = null;
  if (rt.localImg) {
    rt.localImg.remove();
    rt.localImg = null;
  }
  if (rt.originalMedia) rt.originalMedia.hidden = false;
}

/**
 * Populate supported CSS blend-mode options once per select element.
 * @param {HTMLSelectElement[]} selects Blend-mode select elements.
 */
function ensureBlendOptions(selects) {
  const supported = [
    "normal",
    "screen",
    "lighten",
    "plus-lighter",
    "multiply",
    "overlay",
    "soft-light",
    "difference",
  ].filter((mode) => CSS.supports("mix-blend-mode", mode));
  for (const menu of selects) {
    if (menu.options.length > 0) continue;
    for (const mode of supported) {
      menu.add(new Option(mode[0].toUpperCase() + mode.slice(1), mode));
    }
  }
}

/**
 * Create the reusable ``screen`` inspector controller.
 * @returns {PrimitiveInspector} Screen inspector instance.
 */
export function createScreenInspector() {
  /** @type {Array<() => void>} */
  let cleanups = [];
  /** @type {MountedStudioControl | null} */
  let active = null;

  return {
    mountControl(control, ctx) {
      control.handle = ctx.stage.mount(control.el);
      const rt = getRuntime(control);
      rt.revokeUrl = ctx.stage.revokeObjectURL;
      const media = ctx.stage.query(".gp-layer-media", control.el);
      rt.originalMedia = media && ctx.stage.isEl(media) ? media : null;
      const sampleCanvas = ctx.stage.query('canvas[data-studio-sample="nav"]', control.el);
      if (sampleCanvas && ctx.stage.isCanvas(sampleCanvas)) {
        drawNavigation(sampleCanvas);
      }
    },

    select(control, ctx) {
      this.unselect();
      active = control;
      const p = ctx.panelEl;
      const rt = getRuntime(control);
      const css = ctx.stage.getComputedStyle(control.el);

      const glass = requireEl("screen-color", HTMLInputElement, p);
      const grain = requireEl("screen-grain", HTMLInputElement, p);
      const lines = requireEl("screen-lines", HTMLInputElement, p);
      const picker = requireEl("screen-file", HTMLInputElement, p);
      const status = requireEl("screen-status", HTMLElement, p);
      const fit = requireEl("screen-fit", HTMLSelectElement, p);
      const modesGroup = requireEl("screen-modes-group", HTMLElement, p);
      const modesWrap = requireEl("screen-modes-wrap", HTMLElement, p);
      const blends = Array.from(p.querySelectorAll("select[data-screen-blend]")).filter(
        (el) => el instanceof HTMLSelectElement
      );
      const filters = Array.from(p.querySelectorAll("input[data-screen-filter]")).filter(
        (el) => el instanceof HTMLInputElement
      );
      ensureBlendOptions(blends);

      // Sync UI strictly from computed CSS without overwriting skin defaults.
      glass.value = toHexColor(css.getPropertyValue("--gp-screen-bg"), "#000000");
      fit.value = css.getPropertyValue("--gp-screen-fit").trim() || "fill";
      grain.checked = control.el.classList.contains("grain");
      lines.checked = control.el.classList.contains("lines");
      status.textContent = rt.localImg
        ? `${rt.localImg.naturalWidth} × ${rt.localImg.naturalHeight} · Local image`
        : "Images stay on this device.";

      for (const menu of blends) {
        const key = menu.dataset.screenBlend;
        const val = key ? css.getPropertyValue(`--gp-${key}-blend`).trim() : "";
        menu.value = val || "normal";
      }

      const rawFilter = css.getPropertyValue("--gp-media-filter").trim();
      for (const slider of filters) {
        const fnName = slider.dataset.screenFilter || "";
        const val = Math.round(parseFilterFn(rawFilter, fnName, 100, true));
        slider.value = String(val);
        if (slider.nextElementSibling) slider.nextElementSibling.textContent = `${val}%`;
      }

      const emitTelemetry = () => {
        const mediaBlend = blends.find((m) => m.dataset.screenBlend === "media")?.value || "normal";
        ctx.setTelemetry([
          { key: "control", value: control.id },
          { key: "--gp-screen-bg", value: glass.value },
          { key: "--gp-media-blend", value: mediaBlend },
          { key: "--gp-screen-fit", value: fit.value },
          { key: "mode", value: control.el.dataset.demo || "default", wide: true },
        ]);
      };

      const modes = ctx.panel.screenModes?.[control.id] || [];
      modesWrap.replaceChildren();
      if (modes.length > 0) {
        modesGroup.classList.remove("hidden");
        for (const mode of modes) {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = control.el.dataset.demo === mode ? "seg-btn active" : "seg-btn";
          btn.textContent = mode[0].toUpperCase() + mode.slice(1);
          listen(btn, "click", () => {
            control.el.dataset.demo = mode;
            for (const other of Array.from(modesWrap.querySelectorAll("button"))) {
              other.classList.toggle("active", other === btn);
            }
            emitTelemetry();
          }, cleanups);
          modesWrap.appendChild(btn);
        }
      } else {
        modesGroup.classList.add("hidden");
      }

      listen(glass, "input", () => {
        setOverride(control, "--gp-screen-bg", glass.value);
        emitTelemetry();
      }, cleanups);
      listen(fit, "change", () => {
        setOverride(control, "--gp-screen-fit", fit.value);
        emitTelemetry();
      }, cleanups);
      listen(grain, "change", () => control.el.classList.toggle("grain", grain.checked), cleanups);
      listen(lines, "change", () => control.el.classList.toggle("lines", lines.checked), cleanups);

      for (const menu of blends) {
        listen(menu, "change", () => {
          const target = menu.dataset.screenBlend;
          if (target) setOverride(control, `--gp-${target}-blend`, menu.value);
          emitTelemetry();
        }, cleanups);
      }

      for (const slider of filters) {
        listen(slider, "input", () => {
          const expr = filters
            .map((s) => `${s.dataset.screenFilter}(${s.value}%)`)
            .join(" ");
          if (slider.nextElementSibling) slider.nextElementSibling.textContent = `${slider.value}%`;
          setOverride(control, "--gp-media-filter", expr);
        }, cleanups);
      }

      listen(requireEl("screen-reset", HTMLButtonElement, p), "click", () => {
        clearOverrides(control);
        control.el.classList.remove("grain", "lines");
        this.select(control, ctx);
      }, cleanups);

      listen(requireEl("screen-sample", HTMLButtonElement, p), "click", () => {
        restoreMedia(control);
        picker.value = "";
        status.textContent = "Images stay on this device.";
      }, cleanups);

      listen(picker, "change", () => {
        const file = picker.files?.[0];
        if (!file) return;
        if (rt.localUrl) ctx.stage.revokeObjectURL(rt.localUrl);
        rt.localUrl = ctx.stage.createObjectURL(file);
        if (!rt.localImg) {
          const frag = ctx.stage.parseFragment(
            '<img class="gp-layer-media" data-studio-local-img="true" alt="Local screenshot" />'
          );
          const imgNode = frag.firstElementChild;
          if (imgNode && ctx.stage.isImg(imgNode)) {
            rt.localImg = imgNode;
            imgNode.addEventListener("load", () => {
              if (rt.originalMedia) rt.originalMedia.hidden = true;
              if (rt.localImg) {
                rt.localImg.hidden = false;
                if (active === control) {
                  status.textContent = `${rt.localImg.naturalWidth} × ${rt.localImg.naturalHeight} · Local image`;
                }
              }
            });
            imgNode.addEventListener("error", () => {
              restoreMedia(control);
              if (active === control) status.textContent = "Cannot open image. Try a PNG or JPEG.";
            });
            if (rt.originalMedia && rt.originalMedia.nextSibling) {
              control.el.insertBefore(imgNode, rt.originalMedia.nextSibling);
            } else {
              control.el.appendChild(imgNode);
            }
          }
        }
        if (rt.localImg) {
          rt.localImg.hidden = true;
          rt.localImg.src = rt.localUrl;
        }
        fit.value = "contain";
        setOverride(control, "--gp-screen-fit", "contain");
        emitTelemetry();
      }, cleanups);

      emitTelemetry();

      const extraHost = p.querySelector("[data-extra-settings]");
      if (extraHost instanceof HTMLElement) {
        extraHost.replaceChildren();
        inspectProperties(extraHost, "Corner & Extra Filters", [
          ["Corner radius", "--gp-radius", "0", 0, 25, 0.25],
          ["Content filter", "--gp-content-filter", "none"],
          ["Overlay filter", "--gp-overlay-filter", "none"],
        ], control, ctx, cleanups);
      }
    },

    resetControl(control, ctx) {
      restoreMedia(control);
      clearOverrides(control);
      control.el.classList.remove("grain", "lines");
      restoreDataset(control);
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

    disposeControl(control) {
      restoreMedia(control);
    },
  };
}
