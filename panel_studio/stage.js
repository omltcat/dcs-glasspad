/*
 * GlassPad Panel Studio — Isolated preview stage runtime.
 * Loads pack stylesheets, mounts primitives strictly inside the stage iframe's
 * realm, and provides capture-phase selection (including bounding-box fallback
 * for pointer-events:none outputs like lamps and fixed displays).
 */

import {mount, sync} from "/static/shared/primitives.js";
import {prepareLighting, refreshBevel} from "/static/shared/primitives/lighting.js";

(() => {
  const stageRootEl = document.getElementById("stage-root");
  const stageViewportEl = document.getElementById("stage-viewport");
  const hoverBoxEl = document.getElementById("stage-hover-box");
  const selectionBoxEl = document.getElementById("stage-selection-box");
  if (
    !(stageRootEl instanceof HTMLElement) ||
    !(stageViewportEl instanceof HTMLElement) ||
    !(hoverBoxEl instanceof HTMLElement) ||
    !(selectionBoxEl instanceof HTMLElement)
  ) {
    throw new Error("Stage root elements are missing.");
  }
  const stageRoot = stageRootEl;
  const stageViewport = stageViewportEl;
  const hoverBox = hoverBoxEl;
  const selectionBox = selectionBoxEl;

  /** @type {Record<StudioViewportPreset, number | null>} */
  const VIEWPORT_RATIOS = {
    fit: null,
    ipad_4_3: 4 / 3,
    tablet_16_10: 16 / 10,
    desktop_16_9: 16 / 9,
    portrait_3_4: 3 / 4,
  };

  /** @type {HTMLElement | null} */
  let selectedEl = null;
  /** @type {Element | null} */
  let hoveredEl = null;
  /** @type {((el: HTMLElement) => void) | null} */
  let selectCallback = null;

  /**
   * Align a stage-level overlay box around ``target`` using ``stageRoot`` coordinates.
   * @param {HTMLElement} box Overlay element to position.
   * @param {Element | null} target Stage element being framed.
   * @param {number} pad Outward margin in CSS pixels.
   */
  function positionOverlayBox(box, target, pad) {
    if (!target || !target.isConnected) {
      box.classList.add("hidden");
      return;
    }
    const rootRect = stageRoot.getBoundingClientRect();
    const rect = target.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) {
      box.classList.add("hidden");
      return;
    }
    box.classList.remove("hidden");
    box.style.left = `${rect.left - rootRect.left - pad}px`;
    box.style.top = `${rect.top - rootRect.top - pad}px`;
    box.style.width = `${rect.width + pad * 2}px`;
    box.style.height = `${rect.height + pad * 2}px`;
  }

  /**
   * Align the green dashed overlay box around the currently selected control.
   * Rendering it as a stage-level overlay avoids inheriting warped corner radii
   * from container-query units on ``.gp-layered`` roots.
   */
  function updateSelectionBox() {
    positionOverlayBox(selectionBox, selectedEl, 4);
    positionOverlayBox(hoverBox, hoveredEl, 1);
  }

  window.addEventListener("resize", updateSelectionBox);
  if (typeof ResizeObserver !== "undefined") {
    const ro = new ResizeObserver(updateSelectionBox);
    ro.observe(stageRoot);
    ro.observe(stageViewport);
  }

  /**
   * Ensure the document has a single ``<base>`` element pointing at ``href``.
   * @param {string} href Base URL ending in ``/``.
   */
  function setBaseHref(href) {
    let base = document.head.querySelector("base");
    if (!base) {
      base = document.createElement("base");
      document.head.insertBefore(base, document.head.firstChild);
    }
    base.setAttribute("href", href);
  }

  /**
   * Wait for a dynamically inserted stylesheet link to load or fail.
   * @param {HTMLLinkElement} link Stylesheet link element appended to ``head``.
   * @returns {Promise<void>} Resolves once loaded, errored, or timed out.
   */
  function waitForStylesheet(link) {
    return new Promise((resolve) => {
      let settled = false;
      const done = () => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        resolve();
      };
      const timer = window.setTimeout(done, 4000);
      link.addEventListener("load", done, { once: true });
      link.addEventListener("error", done, { once: true });
    });
  }

  /**
   * Find the top-most ``[data-gp-type]`` primitive containing viewport coords.
   * Used when clicking through ``pointer-events: none`` outputs like lamps.
   * @param {number} x Client X coordinate.
   * @param {number} y Client Y coordinate.
   * @returns {HTMLElement | null} Matching primitive element, or null.
   */
  function hitTestPrimitive(x, y) {
    const all = Array.from(stageViewport.querySelectorAll("[data-gp-type]"));
    for (let i = all.length - 1; i >= 0; i -= 1) {
      const el = all[i];
      if (!(el instanceof HTMLElement)) continue;
      const rect = el.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) continue;
      if (x >= rect.left && x <= rect.right && y >= rect.top && y <= rect.bottom) {
        return el;
      }
    }
    return null;
  }

  stageViewport.addEventListener(
    "pointerdown",
    (ev) => {
      if (!selectCallback) return;
      const target = ev.target instanceof Element ? ev.target.closest("[data-gp-type]") : null;
      const hit =
        target instanceof HTMLElement && stageViewport.contains(target)
          ? target
          : hitTestPrimitive(ev.clientX, ev.clientY);
      if (hit) selectCallback(hit);
    },
    true
  );

  stageViewport.addEventListener(
    "focusin",
    (ev) => {
      if (!selectCallback) return;
      const target = ev.target instanceof Element ? ev.target.closest("[data-gp-type]") : null;
      if (target instanceof HTMLElement && stageViewport.contains(target)) {
        selectCallback(target);
      }
    },
    true
  );

  /** @type {StageBridge} */
  const bridge = {
    async setPackEnvironment(baseUrl, stylesheets) {
      setBaseHref(baseUrl);
      for (const oldLink of Array.from(document.head.querySelectorAll("link[data-pack-css]"))) {
        oldLink.remove();
      }
      /** @type {Promise<void>[]} */
      const loads = [];
      for (const href of stylesheets) {
        const link = document.createElement("link");
        link.rel = "stylesheet";
        link.dataset.packCss = "true";
        link.href = href;
        loads.push(waitForStylesheet(link));
        document.head.appendChild(link);
      }
      await Promise.all(loads);
    },

    setBackdrop(color, texture) {
      stageRoot.style.setProperty("--studio-backdrop-color", color);
      stageRoot.classList.toggle("has-texture", texture);
    },

    setViewport(preset, scalePct) {
      stageViewport.dataset.viewport = preset;
      const ratio = VIEWPORT_RATIOS[preset];
      if (ratio === null) {
        stageViewport.style.removeProperty("--vp-ratio");
      } else {
        stageViewport.style.setProperty("--vp-ratio", String(ratio));
      }
      const clamped = Math.max(0.25, Math.min(1, scalePct / 100));
      stageViewport.style.setProperty("--studio-panel-scale", String(clamped));
      window.requestAnimationFrame(updateSelectionBox);
    },

    setDebugFlags(opts) {
      if (typeof opts.showAllBounds === "boolean") {
        stageRoot.classList.toggle("show-all-bounds", opts.showAllBounds);
      }
      if (typeof opts.highlightSelected === "boolean") {
        stageRoot.classList.toggle("highlight-selected", opts.highlightSelected);
      }
    },

    renderPanel(html, options) {
      stageViewport.replaceChildren();
      selectedEl = null;
      hoveredEl = null;

      if (options.mode === "empty") {
        const box = document.createElement("div");
        box.className = "stage-empty";
        box.textContent = options.emptyMessage || "No panel available.";
        stageViewport.appendChild(box);
        updateSelectionBox();
        return box;
      }

      if (options.sizing === "panel" && typeof options.aspectRatio === "number" && options.aspectRatio > 0) {
        const panelBox = document.createElement("div");
        panelBox.className = "stage-panel-box";
        panelBox.style.setProperty("--studio-panel-ratio", String(options.aspectRatio));
        panelBox.appendChild(bridge.parseFragment(html));
        stageViewport.appendChild(panelBox);
        window.requestAnimationFrame(updateSelectionBox);
        return panelBox;
      }

      const wrap = document.createElement("div");
      wrap.className = "stage-fill-wrap";
      wrap.appendChild(bridge.parseFragment(html));
      stageViewport.appendChild(wrap);
      window.requestAnimationFrame(updateSelectionBox);
      return wrap;
    },

    setSelectedElement(el) {
      if (selectedEl) selectedEl.classList.remove("studio-selected");
      selectedEl = el;
      if (selectedEl) selectedEl.classList.add("studio-selected");
      updateSelectionBox();
    },

    setHoverElement(el) {
      hoveredEl = el;
      positionOverlayBox(hoverBox, hoveredEl, 1);
    },

    async refreshLighting(el) {
      await prepareLighting(el);
      refreshBevel(el);
    },

    setSelectHandler(cb) {
      selectCallback = cb;
    },

    parseFragment(html) {
      const tpl = document.createElement("template");
      tpl.innerHTML = html;
      return /** @type {DocumentFragment} */ (tpl.content.cloneNode(true));
    },

    mount(el, handlers) {
      return mount(el, handlers);
    },

    mountContact(el, handlers) {
      const handle = mount(el, handlers);
      if ("isMoving" in handle) {
        throw new Error(`Control "${el.dataset.gpId}" unexpectedly mounted as a wheel.`);
      }
      return handle;
    },

    sync(options) {
      return sync(options);
    },

    query(selector, root) {
      return (root || stageViewport).querySelector(selector);
    },

    queryAll(selector, root) {
      return Array.from((root || stageViewport).querySelectorAll(selector));
    },

    isEl(node) {
      return node instanceof HTMLElement;
    },

    isCanvas(node) {
      return node instanceof HTMLCanvasElement;
    },

    isImg(node) {
      return node instanceof HTMLImageElement;
    },

    getComputedStyle(el) {
      return window.getComputedStyle(el);
    },

    createObjectURL(file) {
      return URL.createObjectURL(file);
    },

    revokeObjectURL(url) {
      URL.revokeObjectURL(url);
    },
  };

  window.studioStage = bridge;
  try {
    window.parent.dispatchEvent(new CustomEvent("studio-stage-ready"));
  } catch {
    // Ignore cross-origin host embedding errors; same-origin parent polls fallback too.
  }
})();
