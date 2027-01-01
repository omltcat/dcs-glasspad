/*
 * GlassPad Panel Studio — Panel-based pack loader & inspector shell.
 * Top bar has ONLY two selections: which pack/aircraft, and which panel.
 * Every [data-gp-type] primitive on the active panel is auto-mounted untouched,
 * and whichever primitive was touched last drives the right-hand inspector.
 */

import {formatControlTokens, parseAspectRatio, requireEl, resolvePackUrl} from "./inspectors/helpers.js";
import {
  inspectDynamicLighting,
  inspectElevation,
  inspectHitArea,
  inspectLayerTree,
  inspectMarkings,
  inspectWeathering,
  resetSharedInspectors,
} from "./inspectors/appearance.js";
import {createButtonInspector} from "./inspectors/button.js";
import {createRockerInspector} from "./inspectors/rocker.js";
import {createSwitchInspector} from "./inspectors/switch.js";
import {createSelectorInspector} from "./inspectors/selector.js";
import {createEncoderInspector} from "./inspectors/encoder.js";
import {createDialInspector} from "./inspectors/dial.js";
import {createLampInspector} from "./inspectors/lamp.js";
import {createScreenInspector} from "./inspectors/screen.js";
import {createFixedDisplayInspector} from "./inspectors/fixed_display.js";
import {createGenericInspector} from "./inspectors/generic.js";

(() => {
  const DEFAULT_BG_COLOR = "#464741";
  const OUTPUT_TYPES = new Set([
    "lamp",
    "fixed_display",
    "static_artwork",
    "gauge_radial",
    "gauge_linear",
  ]);

  const appShell = requireEl("app-shell", HTMLElement);
  const packSelect = requireEl("pack-select", HTMLSelectElement);
  const reloadBtn = requireEl("reload-pack-btn", HTMLButtonElement);
  const panelTabsEl = requireEl("panel-tabs", HTMLElement);
  const viewportSelect = requireEl("viewport-select", HTMLSelectElement);
  const controlsBtn = requireEl("controls-btn", HTMLButtonElement);
  const stageTitle = requireEl("stage-title", HTMLElement);
  const stageHint = requireEl("stage-hint", HTMLElement);
  const stageFrame = requireEl("stage-frame", HTMLIFrameElement);
  const telemetryStrip = requireEl("telemetry-strip", HTMLElement);

  const controlSelect = requireEl("control-select", HTMLSelectElement);
  const controlTypeBadge = requireEl("control-type-badge", HTMLElement);
  const sharedHost = requireEl("shared-inspector-sections", HTMLElement);
  const chkHighlight = requireEl("chk-highlight-selected", HTMLInputElement);
  const chkAllBounds = requireEl("chk-show-all-bounds", HTMLInputElement);
  const btnResetSkin = requireEl("btn-reset-skin", HTMLButtonElement);
  const btnCopyCss = requireEl("btn-copy-css", HTMLButtonElement);
  const copyCssStatus = requireEl("copy-css-status", HTMLElement);

  const panelScaleInput = requireEl("stage-panel-scale", HTMLInputElement);
  const panelScaleVal = requireEl("val-panel-scale", HTMLElement);
  const bgColorInput = requireEl("stage-bg-color", HTMLInputElement);
  const bgTextureInput = requireEl("stage-bg-texture", HTMLInputElement);
  const bgResetBtn = requireEl("stage-bg-reset", HTMLButtonElement);

  /** @type {Record<StudioPrimitiveKind, PrimitiveInspector>} */
  const typedInspectors = {
    button: createButtonInspector(),
    rocker: createRockerInspector(),
    switch: createSwitchInspector(),
    selector: createSelectorInspector(),
    encoder: createEncoderInspector(),
    dial: createDialInspector(),
    lamp: createLampInspector(),
    screen: createScreenInspector(),
    fixed_display: createFixedDisplayInspector(),
  };
  const genericInspector = createGenericInspector();

  /** @type {StageBridge | null} */
  let stage = null;
  /** @type {StudioPackSummary[]} */
  let packSummaries = [];
  /** @type {LoadedStudioPack | null} */
  let activePack = null;
  /** @type {StudioPanelSpec | null} */
  let activePanel = null;
  /** @type {MountedStudioControl[]} */
  let mountedControls = [];
  /** @type {MountedStudioControl | null} */
  let selectedControl = null;
  /** @type {Array<() => void>} */
  let sharedCleanups = [];
  /** @type {number} */
  let cacheKey = 1;
  /** @type {string} */
  let loadedEnvKey = "";

  /**
   * Look up the inspector responsible for a given primitive type string.
   * @param {string} type Value of ``data-gp-type``.
   * @returns {{ key: string, inspector: PrimitiveInspector }} Inspector key and instance.
   */
  function getInspectorFor(type) {
    if (type in typedInspectors) {
      return {
        key: type,
        inspector: typedInspectors[/** @type {StudioPrimitiveKind} */ (type)],
      };
    }
    return { key: "generic", inspector: genericInspector };
  }

  /**
   * Wait until the same-origin ``stage.html`` iframe exposes ``window.studioStage``.
   * @returns {Promise<StageBridge>} Initialized stage bridge.
   */
  function waitForStage() {
    if (stageFrame.contentWindow?.studioStage) {
      return Promise.resolve(stageFrame.contentWindow.studioStage);
    }
    return new Promise((resolve) => {
      const check = () => {
        const bridge = stageFrame.contentWindow?.studioStage;
        if (bridge) {
          window.removeEventListener("studio-stage-ready", check);
          stageFrame.removeEventListener("load", check);
          resolve(bridge);
        }
      };
      window.addEventListener("studio-stage-ready", check);
      stageFrame.addEventListener("load", check);
      window.setTimeout(check, 200);
    });
  }

  /**
   * Keep URL query parameters synced for bookmarking and reloads.
   */
  function syncUrlState() {
    const url = new URL(window.location.href);
    if (activePack) url.searchParams.set("pack", activePack.summary.id);
    if (activePanel) url.searchParams.set("panel", activePanel.id);
    else url.searchParams.delete("panel");
    if (selectedControl) url.searchParams.set("control", selectedControl.id);
    else url.searchParams.delete("control");
    url.searchParams.delete("prim");
    url.searchParams.delete("specimen");
    window.history.replaceState(null, "", `${url.pathname}${url.search}${url.hash}`);
  }

  /**
   * Render key/value telemetry readouts beneath the stage iframe.
   * @param {TelemetryField[]} fields Telemetry fields emitted by the active inspector.
   */
  function renderTelemetry(fields) {
    telemetryStrip.replaceChildren();
    if (fields.length === 0) {
      telemetryStrip.classList.add("hidden");
      return;
    }
    telemetryStrip.classList.remove("hidden");
    for (const field of fields) {
      const item = document.createElement("div");
      item.className = field.wide ? "telem-item telem-wide" : "telem-item";
      const k = document.createElement("span");
      k.className = "telem-key";
      k.textContent = field.key;
      const v = document.createElement("code");
      v.className = "telem-val";
      v.textContent = field.value;
      item.append(k, v);
      telemetryStrip.appendChild(item);
    }
  }

  /**
   * Apply backdrop color and texture settings to both UI inputs and the stage.
   * @param {string} color Hex color string.
   * @param {boolean} texture Whether to multiply the weathered panel texture.
   */
  function applyBackdrop(color, texture) {
    bgColorInput.value = color;
    bgTextureInput.checked = texture;
    stage?.setBackdrop(color, texture);
  }

  /**
   * Apply viewport preset and panel scale percentage to the stage.
   */
  function applyViewport() {
    const preset = /** @type {StudioViewportPreset} */ (viewportSelect.value || "fit");
    const scalePct = panelScaleInput.valueAsNumber || 96;
    panelScaleVal.textContent = `${scalePct}%`;
    stage?.setViewport(preset, scalePct);
  }

  /**
   * Unselect the current inspector, drain shared section listeners, and dispose controls.
   */
  function clearSharedSections() {
    for (const fn of sharedCleanups) fn();
    sharedCleanups = [];
    sharedHost.replaceChildren();
    stage?.setHoverElement(null);
  }

  /**
   * Unselect the current inspector and dispose every control on the active panel.
   */
  function disposeCurrentPanel() {
    clearSharedSections();
    for (const insp of Object.values(typedInspectors)) insp.unselect();
    genericInspector.unselect();
    for (const ctrl of mountedControls) {
      getInspectorFor(ctrl.type).inspector.disposeControl(ctrl);
    }
    mountedControls = [];
    selectedControl = null;
    stage?.setSelectedElement(null);
  }

  /**
   * Build an ``InspectorContext`` for the given inspector DOM section.
   * @param {string} panelKey Key matching ``data-ctrl-panel``.
   * @returns {InspectorContext | null} Context object, or null if no pack/panel loaded.
   */
  function buildInspectorContext(panelKey) {
    if (!stage || !activePack || !activePanel) return null;
    const panelEl = document.querySelector(`.ctrl-panel[data-ctrl-panel="${panelKey}"]`);
    if (!(panelEl instanceof HTMLElement)) return null;
    return {
      stage,
      pack: activePack,
      panel: activePanel,
      panelEl,
      controls: mountedControls,
      setTelemetry: renderTelemetry,
      onControlChanged: () => {},
    };
  }

  /**
   * Select a mounted control and open its matching inspector panel on the right.
   * @param {MountedStudioControl | null} ctrl Control to inspect (or null to clear).
   */
  function selectControl(ctrl, force = false) {
    if (!force && selectedControl === ctrl && ctrl !== null) return;
    clearSharedSections();
    for (const insp of Object.values(typedInspectors)) insp.unselect();
    genericInspector.unselect();

    selectedControl = ctrl;
    stage?.setSelectedElement(ctrl ? ctrl.el : null);

    for (const section of Array.from(document.querySelectorAll(".ctrl-panel[data-ctrl-panel]"))) {
      section.classList.add("hidden");
    }

    if (!ctrl) {
      controlTypeBadge.classList.add("hidden");
      btnResetSkin.disabled = true;
      btnCopyCss.disabled = true;
      renderTelemetry([]);
      syncUrlState();
      return;
    }

    controlSelect.value = ctrl.id;
    controlTypeBadge.textContent = ctrl.type;
    controlTypeBadge.classList.remove("hidden");
    btnResetSkin.disabled = false;
    btnCopyCss.disabled = false;

    const { key, inspector } = getInspectorFor(ctrl.type);
    const ctx = buildInspectorContext(key);
    if (!ctx) return;
    ctx.panelEl.classList.remove("hidden");
    inspector.select(ctrl, ctx);
    inspectLayerTree(sharedHost, ctrl, ctx, sharedCleanups);
    inspectHitArea(sharedHost, ctrl, ctx, sharedCleanups);
    inspectElevation(sharedHost, ctrl, ctx, sharedCleanups);
    inspectWeathering(sharedHost, ctrl, ctx, sharedCleanups);
    inspectDynamicLighting(sharedHost, ctrl, ctx, sharedCleanups);
    inspectMarkings(sharedHost, ctrl, ctx, sharedCleanups);
    syncUrlState();
  }

  /**
   * Populate the top-row ``#panel-tabs`` dynamically from ``activePack.manifest.panels``.
   * @param {string} activeId Currently active panel ID.
   */
  function renderPanelTabs(activeId) {
    panelTabsEl.replaceChildren();
    if (!activePack) return;
    for (const panel of activePack.manifest.panels) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = panel.id === activeId ? "seat-btn active" : "seat-btn";
      btn.setAttribute("aria-pressed", String(panel.id === activeId));
      btn.textContent = panel.tabLabel || panel.title;
      btn.addEventListener("click", () => {
        if (panel.id === activePanel?.id) return;
        void activatePanel(panel.id);
      });
      panelTabsEl.appendChild(btn);
    }
  }

  /**
   * Render a panel template, auto-mount all ``[data-gp-type]`` controls untouched,
   * and wire click-to-inspect selection.
   * @param {string} panelId Panel ID declared in ``pack.json``.
   * @param {string} [preferredControlId] Optional control ID to select initially.
   */
  async function activatePanel(panelId, preferredControlId) {
    if (!stage || !activePack) return;
    disposeCurrentPanel();

    const panel =
      activePack.manifest.panels.find((p) => p.id === panelId) ||
      activePack.manifest.panels[0] ||
      null;
    activePanel = panel;
    renderPanelTabs(panel ? panel.id : "");

    if (!panel) {
      stageTitle.textContent = activePack.manifest.name;
      stageHint.textContent = "No panels declared in pack.json.";
      stage.renderPanel("", { mode: "empty", emptyMessage: "This pack declares no panels." });
      controlSelect.replaceChildren();
      selectControl(null);
      return;
    }

    stageTitle.textContent = panel.title;
    stageHint.textContent = panel.hint || "";

    const bd = panel.backdrop || activePack.manifest.backdrop || {};
    applyBackdrop(
      bd.color || DEFAULT_BG_COLOR,
      typeof bd.texture === "boolean" ? bd.texture : true
    );

    const sheetPaths = [
      ...(activePack.manifest.stylesheets || []),
      ...(panel.stylesheets || []),
    ];
    const resolvedSheets = sheetPaths.map((href) =>
      resolvePackUrl(href, activePack ? activePack.summary.baseUrl : "/", activePack ? activePack.cacheKey : 1)
    );
    const envKey = `${activePack.summary.baseUrl}|${resolvedSheets.join("|")}`;
    if (envKey !== loadedEnvKey) {
      await stage.setPackEnvironment(activePack.summary.baseUrl, resolvedSheets);
      loadedEnvKey = envKey;
    }

    const html = activePack.templates.get(panel.template);
    if (!html) {
      stage.renderPanel("", {
        mode: "empty",
        emptyMessage: `Missing template "${panel.template}" for panel "${panel.id}".`,
      });
      controlSelect.replaceChildren();
      selectControl(null);
      return;
    }

    const ratio = parseAspectRatio(panel.aspect);
    const sizing = panel.sizing || (ratio ? "panel" : "fill");
    const container = stage.renderPanel(html, {
      mode: "panel",
      sizing,
      aspectRatio: ratio,
    });

    // Discover and auto-mount every primitive in DOM order.
    const nodes = stage.queryAll("[data-gp-type]", container);
    /** @type {MountedStudioControl[]} */
    const nextControls = [];
    for (const node of nodes) {
      if (!stage.isEl(node)) continue;
      const type = node.dataset.gpType || "";
      const id = node.dataset.gpId || "";
      if (!type || !id) continue;

      /** @type {Record<string, string | undefined>} */
      const initialDataset = {};
      for (const [k, v] of Object.entries(node.dataset)) {
        initialDataset[k] = v;
      }

      /** @type {MountedStudioControl} */
      const ctrl = {
        id,
        type,
        label: node.getAttribute("aria-label") || id,
        el: node,
        handle: /** @type {MountedPrimitive} */ ({ el: node, setState() {} }),
        isOutput: OUTPUT_TYPES.has(type),
        initialDataset,
        initialInlineStyle: node.style.cssText,
        overrides: new Map(),
        runtime: {},
      };
      nextControls.push(ctrl);
    }
    mountedControls = nextControls;

    // Mount each control using its matching inspector (without clobbering CSS).
    for (const ctrl of mountedControls) {
      const { key, inspector } = getInspectorFor(ctrl.type);
      const ctx = buildInspectorContext(key);
      if (!ctx) continue;
      try {
        inspector.mountControl(ctrl, ctx);
      } catch (err) {
        console.warn(`Panel Studio skipped mounting "${ctrl.id}" (${ctrl.type}):`, err);
      }
    }

    // Populate sidebar control picker dropdown.
    controlSelect.replaceChildren();
    for (const ctrl of mountedControls) {
      const opt = document.createElement("option");
      opt.value = ctrl.id;
      opt.textContent = `${ctrl.label} (${ctrl.type})`;
      controlSelect.appendChild(opt);
    }
    controlSelect.disabled = mountedControls.length === 0;

    // Wire capture-phase selection so last-touched primitive becomes active.
    stage.setSelectHandler((el) => {
      const match = mountedControls.find((c) => c.el === el);
      if (match) selectControl(match);
    });

    const initial =
      mountedControls.find((c) => c.id === preferredControlId) ||
      mountedControls[0] ||
      null;
    selectControl(initial);
  }

  /**
   * Load and validate a Studio Pack's ``pack.json`` and ``templates`` file.
   * @param {StudioPackSummary} summary Summary entry from ``GET /api/packs``.
   * @param {number} currentCacheKey Cache-busting counter.
   * @returns {Promise<LoadedStudioPack>} Loaded pack data.
   */
  async function loadPack(summary, currentCacheKey) {
    if (summary.error) throw new Error(summary.error);
    const manifestUrl = resolvePackUrl(summary.manifestUrl, summary.baseUrl, currentCacheKey);
    const manifestResp = await fetch(manifestUrl, { cache: "no-store" });
    if (!manifestResp.ok) {
      throw new Error(`Failed to fetch ${summary.manifestUrl} (HTTP ${manifestResp.status}).`);
    }
    /** @type {unknown} */
    const raw = await manifestResp.json();
    if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
      throw new Error(`${summary.manifestUrl} must be a JSON object.`);
    }
    const manifest = /** @type {StudioPackManifest} */ (raw);
    if (typeof manifest.templates !== "string" || !manifest.templates.trim()) {
      throw new Error(`${summary.manifestUrl} is missing a "templates" file path.`);
    }
    if (!Array.isArray(manifest.panels)) {
      throw new Error(`${summary.manifestUrl} must define a "panels" array.`);
    }

    const tplUrl = resolvePackUrl(manifest.templates, summary.baseUrl, currentCacheKey);
    const tplResp = await fetch(tplUrl, { cache: "no-store" });
    if (!tplResp.ok) {
      throw new Error(`Failed to fetch templates file "${manifest.templates}" (HTTP ${tplResp.status}).`);
    }
    const tplText = await tplResp.text();
    const doc = new DOMParser().parseFromString(tplText, "text/html");
    /** @type {Map<string, string>} */
    const templates = new Map();
    for (const tpl of Array.from(doc.querySelectorAll("template[id]"))) {
      templates.set(tpl.id, tpl.innerHTML);
    }
    return { summary, manifest, templates, cacheKey: currentCacheKey };
  }

  /**
   * Populate the flat pack selector dropdown from ``/api/packs``.
   * @param {string} selectedId Preferred pack ID.
   */
  function populatePackSelect(selectedId) {
    packSelect.replaceChildren();
    for (const item of packSummaries) {
      const opt = document.createElement("option");
      opt.value = item.id;
      opt.textContent = item.error ? `${item.name} (error)` : item.name;
      packSelect.appendChild(opt);
    }
    if (packSummaries.some((p) => p.id === selectedId)) {
      packSelect.value = selectedId;
    } else if (packSummaries.length > 0) {
      packSelect.value = packSummaries[0].id;
    }
  }

  /**
   * Discover packs, load the chosen pack, and open its requested panel.
   * @param {string} preferredPackId Pack ID to open.
   * @param {string} preferredPanelId Panel ID to open.
   * @param {string} preferredControlId Control ID to select.
   */
  async function refreshPacksAndLoad(preferredPackId, preferredPanelId, preferredControlId) {
    if (!stage) return;
    cacheKey += 1;
    loadedEnvKey = "";
    try {
      const resp = await fetch(`/api/packs?v=${cacheKey}`, { cache: "no-store" });
      if (!resp.ok) throw new Error(`GET /api/packs failed (HTTP ${resp.status}).`);
      const data = /** @type {{ packs?: StudioPackSummary[] }} */ (await resp.json());
      packSummaries = Array.isArray(data.packs) ? data.packs : [];
    } catch (err) {
      activePack = null;
      stageTitle.textContent = "Unable to list Studio Packs";
      stageHint.textContent = "";
      stage.renderPanel("", {
        mode: "empty",
        emptyMessage: err instanceof Error ? err.message : String(err),
      });
      renderTelemetry([]);
      return;
    }

    populatePackSelect(preferredPackId);
    const chosen = packSummaries.find((p) => p.id === packSelect.value) || packSummaries[0] || null;
    if (!chosen) {
      activePack = null;
      panelTabsEl.replaceChildren();
      stageTitle.textContent = "No Studio Packs found";
      stageHint.textContent = "Add studio/pack.json inside an aircraft/<id>/ folder.";
      stage.renderPanel("", { mode: "empty", emptyMessage: "No Studio Packs were discovered." });
      selectControl(null);
      return;
    }

    try {
      activePack = await loadPack(chosen, cacheKey);
    } catch (err) {
      activePack = null;
      panelTabsEl.replaceChildren();
      stageTitle.textContent = `Pack error: ${chosen.name}`;
      stageHint.textContent = chosen.manifestUrl;
      stage.renderPanel("", {
        mode: "empty",
        emptyMessage: err instanceof Error ? err.message : String(err),
      });
      selectControl(null);
      return;
    }

    await activatePanel(preferredPanelId, preferredControlId);
  }

  // Wire global UI events.
  packSelect.addEventListener("change", () => {
    void refreshPacksAndLoad(packSelect.value, "", "");
  });

  reloadBtn.addEventListener("click", () => {
    window.location.reload();
  });

  viewportSelect.addEventListener("change", applyViewport);
  panelScaleInput.addEventListener("input", applyViewport);

  controlsBtn.addEventListener("click", () => {
    const hide = !appShell.classList.contains("preview-only");
    appShell.classList.toggle("preview-only", hide);
    controlsBtn.classList.toggle("active-toggle", !hide);
    controlsBtn.setAttribute("aria-pressed", String(!hide));
    stage?.setDebugFlags({ highlightSelected: !hide && chkHighlight.checked });
  });

  controlSelect.addEventListener("change", () => {
    const match = mountedControls.find((c) => c.id === controlSelect.value) || null;
    selectControl(match);
  });

  chkHighlight.addEventListener("change", () => {
    stage?.setDebugFlags({ highlightSelected: chkHighlight.checked });
  });
  chkAllBounds.addEventListener("change", () => {
    stage?.setDebugFlags({ showAllBounds: chkAllBounds.checked });
  });

  btnResetSkin.addEventListener("click", () => {
    if (!selectedControl) return;
    const target = selectedControl;
    const { key, inspector } = getInspectorFor(target.type);
    const ctx = buildInspectorContext(key);
    if (ctx) {
      resetSharedInspectors(target, ctx);
      inspector.resetControl(target, ctx);
      selectControl(target, true);
    }
    copyCssStatus.textContent = "Reset to skin.";
    window.setTimeout(() => {
      if (copyCssStatus.textContent === "Reset to skin.") copyCssStatus.textContent = "";
    }, 1800);
  });

  btnCopyCss.addEventListener("click", async () => {
    if (!selectedControl) return;
    const { key, inspector } = getInspectorFor(selectedControl.type);
    const ctx = buildInspectorContext(key);
    const extra = ctx ? inspector.getCssTokens(selectedControl, ctx) : "";
    const tokens = formatControlTokens(selectedControl, extra);
    if (!tokens) {
      copyCssStatus.textContent = "No overrides yet.";
      window.setTimeout(() => {
        if (copyCssStatus.textContent === "No overrides yet.") copyCssStatus.textContent = "";
      }, 2000);
      return;
    }
    try {
      await navigator.clipboard.writeText(tokens);
      copyCssStatus.textContent = "Copied!";
    } catch {
      copyCssStatus.textContent = "Clipboard unavailable.";
    }
    window.setTimeout(() => {
      if (copyCssStatus.textContent !== "") copyCssStatus.textContent = "";
    }, 2000);
  });

  bgColorInput.addEventListener("input", () => {
    applyBackdrop(bgColorInput.value, bgTextureInput.checked);
  });
  bgTextureInput.addEventListener("change", () => {
    applyBackdrop(bgColorInput.value, bgTextureInput.checked);
  });
  bgResetBtn.addEventListener("click", () => {
    const bd = activePanel?.backdrop || activePack?.manifest.backdrop || {};
    applyBackdrop(bd.color || DEFAULT_BG_COLOR, typeof bd.texture === "boolean" ? bd.texture : true);
    panelScaleInput.value = "96";
    viewportSelect.value = "fit";
    applyViewport();
  });

  // Boot once stage iframe is ready.
  void (async () => {
    stage = await waitForStage();
    stage.setDebugFlags({
      highlightSelected: chkHighlight.checked,
      showAllBounds: chkAllBounds.checked,
    });
    applyViewport();
    const params = new URLSearchParams(window.location.search);
    await refreshPacksAndLoad(
      params.get("pack") || "",
      params.get("panel") || "",
      params.get("control") || ""
    );
  })();
})();
