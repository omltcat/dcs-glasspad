/*
 * Shared Inspector UI builders for Panel Studio:
 * - inspectLayerTree: universal DOM-backed layer & SVG visibility tree
 * - inspectHitArea: universal `--gp-hit-pad` editor & live hit-box overlay
 * - inspectElevation: universal signed `--gp-elevation` control for rectangular primitives
 * - inspectDynamicLighting: universal .gp-bevel & .gp-cast-shadow section
 * - inspectMarkings: universal .gp-assembly / .gp-strip markings editor
 * - inspectProperties: collapsible CSS custom property group builder
 * - resetSharedInspectors: cleanly restores layer/lighting/marking edits
 */

import {listen, setOverride, toHexColor} from "./helpers.js";

/**
 * @typedef {[string, string, string, number?, number?, number?, string[]?]} AppearanceField
 * Label, CSS property, fallback, optional slider min/max/step, or select choices.
 */

/**
 * @typedef {{
 *   collapsible?: boolean,
 *   open?: boolean,
 *   refresh?: () => void,
 *   targetEl?: HTMLElement,
 *   overrideMap?: Map<string, string>,
 * }} InspectPropertiesOptions
 */

/**
 * @typedef {{
 *   origBevel: Element[],
 *   origShadow: Element[],
 *   bevelTargets: Element[],
 *   shadowTargets: Element[],
 * }} LightingSnapshot
 */

/**
 * @typedef {{
 *   origStyles: Map<HTMLElement, string>,
 *   origAlign: Map<HTMLElement, string | undefined>,
 *   origText: Map<HTMLElement, string | undefined>,
 *   overridesByStrip: Map<HTMLElement, Map<string, string>>,
 * }} MarkingsSnapshot
 */

/**
 * Extract a short display basename (including optional ``#fragment``) from an SVG/image URL.
 * @param {string | null} raw Raw ``src`` or ``href`` attribute value.
 * @returns {string} Short human-readable filename.
 */
function assetBasename(raw) {
  if (!raw) return "";
  const hashIdx = raw.indexOf("#");
  const hash = hashIdx >= 0 ? raw.slice(hashIdx) : "";
  const clean = hashIdx >= 0 ? raw.slice(0, hashIdx) : raw;
  const parts = clean.split("/");
  return (parts[parts.length - 1] || clean) + hash;
}

/**
 * Build a readable label and short tag badge for any DOM node inside a primitive.
 * Role classes and ``[data-gp-position]`` take priority over tag names so images
 * used as Background / Overlay always display their standardized layer role.
 * @param {Element} node Element from the stage iframe realm.
 * @param {string} [controlType] Root primitive ``data-gp-type`` for context labels.
 * @returns {{ label: string, tag: string }} Display label and monospace badge text.
 */
function describeLayerNode(node, controlType) {
  const tagName = node.tagName.toLowerCase();
  const cls = node.classList;

  let mediaHint = "";
  if (tagName === "img") {
    mediaHint = assetBasename(node.getAttribute("src"));
  } else if (tagName === "svg") {
    const use = node.querySelector("use");
    const href = use?.getAttribute("href") || use?.getAttribute("xlink:href") || null;
    mediaHint = assetBasename(href) || "svg";
  } else if (tagName === "canvas") {
    mediaHint = "canvas";
  }

  /** @type {Array<[string, string]>} */
  const known = [
    ["gp-layer-bg", "Background"],
    ["gp-layer-dynamic", "Dynamic"],
    ["gp-layer-overlay", "Overlay"],
    ["gp-dynamic-part", cls.contains("gp-raised") ? "Raised part" : "Part"],
    ["gp-drum-strip", "Tread"],
    ["gp-drum-surface", "Tread surface"],
    ["gp-layer-indicator", "Indicator"],
    ["gp-layer-face", controlType === "lamp" ? "Lens" : "Cap face"],
    ["gp-layer-down", "State override (down)"],
    ["gp-layer-up", "State override (up)"],
    ["gp-layer-left", "State override (left)"],
    ["gp-layer-right", "State override (right)"],
    ["gp-half-a", "Upper / Left half"],
    ["gp-half-b", "Lower / Right half"],
    ["gp-layer-media", "Media"],
    ["gp-layer-content", controlType === "fixed_display" ? "Digits" : "Content"],
    ["gp-layer-markings", "Markings"],
    ["gp-layer-illuminated", "Illuminated"],
    ["gp-strip", describeStripLabel(node)],
  ];
  for (const [className, label] of known) {
    if (cls.contains(className)) {
      return { label, tag: mediaHint || `.${className}` };
    }
  }

  const pos = node.getAttribute("data-gp-position");
  if (pos) {
    return { label: `Position (${pos})`, tag: mediaHint || `[data-gp-position="${pos}"]` };
  }

  if (tagName === "img") return { label: mediaHint || "Image", tag: "img" };
  if (tagName === "svg") return { label: mediaHint || "Vector SVG", tag: "svg" };
  if (tagName === "canvas") return { label: "Canvas feed", tag: "canvas" };

  const firstClass = Array.from(cls).find((c) => c !== "studio-hidden-layer" && c !== "show-bounds");
  if (firstClass) {
    return { label: firstClass, tag: tagName };
  }
  const text = (node.textContent || "").trim().replace(/\s+/g, " ");
  if (text && text.length <= 18) {
    return { label: text, tag: tagName };
  }
  return { label: tagName, tag: tagName };
}

/**
 * Produce a compact label for a ``.gp-strip`` sibling inside a ``.gp-assembly``.
 * @param {Element} strip Strip element.
 * @returns {string} Readable strip caption.
 */
function describeStripLabel(strip) {
  const cls = Array.from(strip.classList).find((c) => c !== "gp-strip" && c !== "studio-hidden-layer");
  const sample = (strip.textContent || "").trim().replace(/\s+/g, " ").slice(0, 18);
  const name = cls ? cls : "strip";
  return sample ? `${name} (${sample})` : name;
}

/**
 * Determine whether a child element is internal runtime scaffolding that should
 * not clutter the author's Layer Tree.
 * @param {Element} child Candidate DOM child.
 * @returns {boolean} True when the element should be skipped.
 */
function isInternalNode(child) {
  const tag = child.tagName.toLowerCase();
  if (tag === "template" || tag === "style" || tag === "script") return true;
  if (child.classList.contains("gp-line-ruler") || child.classList.contains("gp-connector")) return true;
  if (child.classList.contains("gp-switch-shadow") || child.classList.contains("gp-wear-overlay")) return true;
  if (child.classList.contains("gp-cell")) return true;
  if (tag === "svg" && child.querySelector("filter[data-gp-local]")) return true;
  return false;
}

const FOLD_STATE_STORAGE_KEY = "glasspad.panelStudio.foldState";

/**
 * Load previously toggled inspector fold section states from ``sessionStorage``
 * so expanded/collapsed preferences survive primitive switches and page reloads.
 * @returns {Map<string, boolean>} Saved map from fold section key to open state.
 */
function loadFoldState() {
  /** @type {Map<string, boolean>} */
  const state = new Map();
  try {
    const raw = window.sessionStorage.getItem(FOLD_STATE_STORAGE_KEY);
    if (!raw) return state;
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return state;
    for (const [key, value] of Object.entries(parsed)) {
      if (typeof value === "boolean") state.set(key, value);
    }
  } catch {
    // Ignore storage access or parse errors; fall back to in-memory state.
  }
  return state;
}

/** Shared open/closed preferences across all primitives for this Studio session. */
const foldState = loadFoldState();

/**
 * Persist a user-toggled inspector fold section state in memory and ``sessionStorage``.
 * @param {string} key Fold section key (defaults to its summary title).
 * @param {boolean} isOpen Whether the section is now expanded.
 */
function saveFoldState(key, isOpen) {
  foldState.set(key, isOpen);
  try {
    window.sessionStorage.setItem(
      FOLD_STATE_STORAGE_KEY,
      JSON.stringify(Object.fromEntries(foldState))
    );
  } catch {
    // Ignore quota or restricted-storage errors; in-memory state still works.
  }
}

/**
 * Create a collapsible ``<details class="ctrl-group ctrl-fold">`` container whose
 * expanded/collapsed state is remembered across primitive selections, panel switches,
 * resets, and reloads. Untouched sections keep their per-control default ``open`` value.
 * @param {string} title Summary heading text.
 * @param {boolean} open Default expanded state used until the user toggles this section.
 * @param {string} [key] Optional persistence key; defaults to ``title``.
 * @returns {{ details: HTMLDetailsElement, body: HTMLDivElement, summary: HTMLElement }} Built shell.
 */
export function createFoldSection(title, open, key = title) {
  const details = document.createElement("details");
  details.className = "ctrl-group ctrl-fold";
  const initialOpen = foldState.has(key) ? Boolean(foldState.get(key)) : open;
  details.open = initialOpen;

  // Setting details.open = true queues an async "toggle" event in browsers; compare
  // against lastOpen so only real user toggles are written into foldState.
  let lastOpen = initialOpen;
  details.addEventListener("toggle", () => {
    if (details.open === lastOpen) return;
    lastOpen = details.open;
    saveFoldState(key, details.open);
  });

  const summary = document.createElement("summary");
  summary.className = "ctrl-fold-summary";
  const label = document.createElement("span");
  label.className = "ctrl-fold-title";
  label.textContent = title;
  summary.append(label);

  const body = document.createElement("div");
  body.className = "ctrl-fold-body";
  details.append(summary, body);
  return { details, body, summary };
}

/**
 * Render a universal DOM-backed Layer Tree for ``control`` (plus sibling
 * ``.gp-strip`` markings when inside a ``.gp-assembly``).
 * @param {HTMLElement} host Container where the Layers section is appended.
 * @param {MountedStudioControl} control Selected control record.
 * @param {InspectorContext} ctx Inspector context with stage bridge.
 * @param {Array<() => void>} cleanups Disposer list drained on unselect.
 */
export function inspectLayerTree(host, control, ctx, cleanups) {
  const { details, body, summary } = createFoldSection("Layers", true);

  // Layer bounds toggle sits directly in the Layers summary row.
  const boundsLabel = document.createElement("label");
  boundsLabel.className = "summary-toggle";
  const boundsInput = document.createElement("input");
  boundsInput.type = "checkbox";
  boundsInput.checked = control.el.classList.contains("show-bounds");
  boundsLabel.append(boundsInput, "Bounds");
  listen(boundsLabel, "click", (ev) => ev.stopPropagation(), cleanups);
  listen(boundsInput, "change", () => {
    control.el.classList.toggle("show-bounds", boundsInput.checked);
  }, cleanups);
  summary.append(boundsLabel);

  const tree = document.createElement("div");
  tree.className = "layer-tree";

  /**
   * Recursively render one layer node row (and collapsible children if present).
   * @param {Element} node Stage element to inspect.
   * @returns {HTMLElement} Tree node wrapper element.
   */
  function buildNode(node) {
    const visibleChildren = Array.from(node.children).filter((c) => !isInternalNode(c));
    const info = describeLayerNode(node, control.type);

    const row = document.createElement("div");
    row.className = "layer-row";

    const chk = document.createElement("input");
    chk.type = "checkbox";
    chk.checked = !node.classList.contains("studio-hidden-layer");
    chk.title = `Toggle visibility of ${info.label}`;
    listen(chk, "click", (ev) => ev.stopPropagation(), cleanups);
    listen(chk, "change", () => {
      node.classList.toggle("studio-hidden-layer", !chk.checked);
      row.classList.toggle("is-hidden", !chk.checked);
    }, cleanups);
    row.classList.toggle("is-hidden", !chk.checked);

    const name = document.createElement("span");
    name.className = "layer-name";
    name.textContent = info.label;
    name.title = info.label;

    const badge = document.createElement("code");
    badge.className = "layer-tag";
    badge.textContent = info.tag;

    row.append(chk, name, badge);
    listen(row, "mouseenter", () => ctx.stage.setHoverElement(node), cleanups);
    listen(row, "mouseleave", () => ctx.stage.setHoverElement(null), cleanups);

    if (visibleChildren.length === 0) {
      const leaf = document.createElement("div");
      leaf.className = "layer-leaf";
      leaf.append(row);
      return leaf;
    }

    const group = document.createElement("details");
    group.className = "layer-branch";
    group.open = true;
    const grpSummary = document.createElement("summary");
    grpSummary.className = "layer-branch-summary";
    grpSummary.append(row);

    const childrenWrap = document.createElement("div");
    childrenWrap.className = "layer-children";
    for (const child of visibleChildren) {
      childrenWrap.append(buildNode(child));
    }
    group.append(grpSummary, childrenWrap);
    return group;
  }

  /**
   * Build a synthetic collapsible group row (e.g. "Dynamic" or "Assembly markings")
   * with a master visibility checkbox controlling every direct child node.
   * @param {string} title Group display label.
   * @param {string} badgeText Monospace role badge.
   * @param {Element[]} nodes Elements toggled together by the group checkbox.
   * @returns {HTMLDetailsElement} Collapsible branch element.
   */
  function buildGroupBranch(title, badgeText, nodes) {
    const grp = document.createElement("details");
    grp.className = "layer-branch";
    grp.open = true;
    const grpSummary = document.createElement("summary");
    grpSummary.className = "layer-branch-summary";
    const headerRow = document.createElement("div");
    headerRow.className = "layer-row";
    const headerChk = document.createElement("input");
    headerChk.type = "checkbox";
    headerChk.checked = nodes.some((n) => !n.classList.contains("studio-hidden-layer"));
    const childrenWrap = document.createElement("div");
    childrenWrap.className = "layer-children";
    listen(headerChk, "click", (ev) => ev.stopPropagation(), cleanups);
    listen(headerChk, "change", () => {
      for (const n of nodes) n.classList.toggle("studio-hidden-layer", !headerChk.checked);
      for (const box of Array.from(childrenWrap.querySelectorAll('input[type="checkbox"]'))) {
        if (box instanceof HTMLInputElement) box.checked = headerChk.checked;
      }
      headerRow.classList.toggle("is-hidden", !headerChk.checked);
    }, cleanups);
    headerRow.classList.toggle("is-hidden", !headerChk.checked);
    const headerName = document.createElement("span");
    headerName.className = "layer-name";
    headerName.textContent = title;
    const headerTag = document.createElement("code");
    headerTag.className = "layer-tag";
    headerTag.textContent = badgeText;
    headerRow.append(headerChk, headerName, headerTag);
    grpSummary.append(headerRow);
    for (const n of nodes) childrenWrap.append(buildNode(n));
    grp.append(grpSummary, childrenWrap);
    return grp;
  }

  // Group top-level children into the canonical 3-layer stack:
  // Background -> Dynamic -> Overlay.
  const rootChildren = Array.from(control.el.children).filter((c) => !isInternalNode(c));
  if (rootChildren.length === 0) {
    const empty = document.createElement("div");
    empty.className = "stage-hint";
    empty.textContent = "No child layers inside this control.";
    tree.append(empty);
  } else {
    const bgNodes = rootChildren.filter((c) => c.classList.contains("gp-layer-bg"));
    const overlayNodes = rootChildren.filter((c) => c.classList.contains("gp-layer-overlay"));
    const middleNodes = rootChildren.filter(
      (c) => !c.classList.contains("gp-layer-bg") && !c.classList.contains("gp-layer-overlay")
    );

    for (const bg of bgNodes) tree.append(buildNode(bg));

    if (middleNodes.length > 0) {
      if (
        control.type === "static_artwork" ||
        (middleNodes.length === 1 && middleNodes[0].classList.contains("gp-layer-dynamic"))
      ) {
        for (const n of middleNodes) tree.append(buildNode(n));
      } else {
        tree.append(buildGroupBranch("Dynamic", ".gp-layer-dynamic", middleNodes));
      }
    }

    for (const ov of overlayNodes) tree.append(buildNode(ov));
  }

  // Include sibling .gp-strip markings when mounted inside a .gp-assembly.
  const assembly = control.el.parentElement;
  if (assembly && assembly.classList.contains("gp-assembly")) {
    const strips = Array.from(assembly.children).filter(
      (c) => c.classList.contains("gp-strip") && !isInternalNode(c)
    );
    if (strips.length > 0) {
      tree.append(buildGroupBranch("Assembly markings", ".gp-strip", strips));
    }
  }

  cleanups.push(() => ctx.stage.setHoverElement(null));
  body.append(tree);
  host.append(details);
}

const ELEVATION_TYPES = new Set([
  "button",
  "rocker",
  "switch",
  "lamp",
  "screen",
  "fixed_display",
  "static_artwork",
]);

/**
 * Render the universal signed Elevation (`--gp-elevation`) section for
 * elevation-capable primitives (plus shaft shadow controls for ``switch``).
 * @param {HTMLElement} host Container where the Elevation section is appended.
 * @param {MountedStudioControl} control Selected control record.
 * @param {InspectorContext} ctx Inspector context with stage bridge.
 * @param {Array<() => void>} cleanups Disposer list drained on unselect.
 */
export function inspectElevation(host, control, ctx, cleanups) {
  if (!ELEVATION_TYPES.has(control.type)) return;
  if (control.type === "switch") {
    inspectProperties(
      host,
      "Elevation",
      [
        ["Base elevation", "--gp-elevation", "1", -2, 2, 0.05],
        ["Shaft elevation", "--gp-shaft-elevation", "2.5", 0, 5, 0.1],
        ["Shaft light X", "--gp-shaft-light-x", "0.25", -1, 1, 0.02],
        ["Elevation unit", "--gp-elevation-unit", ""],
      ],
      control,
      ctx,
      cleanups,
      {
        collapsible: true,
        open: false,
        refresh: () => {
          void ctx.stage.refreshLighting(control.el);
        },
      }
    );
    return;
  }
  const defaultElev = control.type === "button" || control.type === "rocker" ? "1" : "0";
  inspectProperties(
    host,
    "Elevation",
    [
      ["Elevation", "--gp-elevation", defaultElev, -2, 2, 0.05],
      ["Elevation unit", "--gp-elevation-unit", ""],
    ],
    control,
    ctx,
    cleanups,
    { collapsible: true, open: false }
  );
}

const WEATHERING_TYPES = new Set([
  "button",
  "rocker",
  "switch",
  "selector",
  "encoder",
  "dial",
  "lamp",
  "static_artwork",
]);

const WEATHERING_DEFAULT_ON = new Set([
  "button",
  "rocker",
  "switch",
  "selector",
  "encoder",
  "dial",
]);

/**
 * Render the universal Weathering (`--gp-wear`) section so any surface can
 * subscribe to panel weathering, pick its blend mode/texture, and tune tile size.
 * @param {HTMLElement} host Container where the Weathering section is appended.
 * @param {MountedStudioControl} control Selected control record.
 * @param {InspectorContext} ctx Inspector context with stage bridge.
 * @param {Array<() => void>} cleanups Disposer list drained on unselect.
 */
export function inspectWeathering(host, control, ctx, cleanups) {
  if (!WEATHERING_TYPES.has(control.type)) return;
  const defaultWear = WEATHERING_DEFAULT_ON.has(control.type) ? "0.35" : "0";
  const { details, body } = createFoldSection("Weathering", false);

  inspectProperties(
    body,
    "Surface Wear",
    [
      ["Strength", "--gp-wear", defaultWear, 0, 1, 0.05],
      ["Blend mode", "--gp-wear-blend", "normal", undefined, undefined, undefined, ["normal", "soft-light", "overlay", "multiply", "screen"]],
      ["Tile size", "--gp-wear-size", ""],
    ],
    control,
    ctx,
    cleanups,
    { collapsible: false }
  );

  // Clean texture picker mapping human-readable labels to shared CSS tokens.
  const texRow = document.createElement("label");
  texRow.className = "ctrl-head token-row";
  const texCap = document.createElement("span");
  const texTok = document.createElement("code");
  texTok.className = "token-name";
  texTok.textContent = "--gp-wear-texture";
  texCap.append("Texture", texTok);

  const texSelect = document.createElement("select");
  texSelect.add(new Option("Surface scratches", "var(--tex-surface-wear)"));
  texSelect.add(new Option("Panel wear", "var(--tex-panel-wear)"));
  texSelect.add(new Option("Key grain", "var(--tex-key-grain)"));

  const computedTex = ctx.stage.getComputedStyle(control.el).getPropertyValue("--gp-wear-texture").trim();
  const inlineTex = control.el.style.getPropertyValue("--gp-wear-texture").trim();
  const rawTex = inlineTex || computedTex;
  if (rawTex.includes("key_powder_coat") || rawTex.includes("--tex-key-grain")) {
    texSelect.value = "var(--tex-key-grain)";
  } else if (rawTex.includes("panel_metal_weathered") || rawTex.includes("--tex-panel-wear")) {
    texSelect.value = "var(--tex-panel-wear)";
  } else {
    texSelect.value = "var(--tex-surface-wear)";
  }
  listen(texSelect, "change", () => {
    setOverride(control, "--gp-wear-texture", texSelect.value);
  }, cleanups);
  texRow.append(texCap, texSelect);
  body.append(texRow);

  host.append(details);
}

/**
 * Snapshot original ``.gp-bevel`` and ``.gp-cast-shadow`` elements on first sight
 * so any primitive can preview dynamic lighting and cleanly revert on Reset.
 * @param {MountedStudioControl} control Selected control record.
 * @param {InspectorContext} ctx Inspector context.
 * @returns {LightingSnapshot} Snapshot of original and preview target elements.
 */
function ensureLightingSnapshot(control, ctx) {
  let snap = /** @type {LightingSnapshot | undefined} */ (control.runtime.lighting);
  if (snap) return snap;

  const origBevel = ctx.stage.queryAll(".gp-bevel", control.el);
  if (control.el.classList.contains("gp-bevel")) origBevel.unshift(control.el);
  const origShadow = ctx.stage.queryAll(".gp-cast-shadow", control.el);
  if (control.el.classList.contains("gp-cast-shadow")) origShadow.unshift(control.el);

  // Pick sensible default targets when a primitive hasn't opted in yet.
  const fallbackTargets = ctx.stage.queryAll(
    ":scope > .gp-layer-face, :scope > .gp-layer-dynamic, :scope > :is(.gp-half-a, .gp-half-b) > .gp-layer-face",
    control.el
  );
  const defaultTargets = fallbackTargets.length > 0 ? fallbackTargets : [control.el];

  snap = {
    origBevel,
    origShadow,
    bevelTargets: origBevel.length > 0 ? origBevel : defaultTargets,
    shadowTargets: origShadow.length > 0 ? origShadow : defaultTargets,
  };
  control.runtime.lighting = snap;
  return snap;
}

/**
 * Render the universal Dynamic Lighting (Inner Bevel & Cast Shadow) section
 * for EVERY primitive type.
 * @param {HTMLElement} host Container where the section is appended.
 * @param {MountedStudioControl} control Selected control record.
 * @param {InspectorContext} ctx Inspector context.
 * @param {Array<() => void>} cleanups Disposer list drained on unselect.
 */
export function inspectDynamicLighting(host, control, ctx, cleanups) {
  const snap = ensureLightingSnapshot(control, ctx);
  const startsActive = snap.origBevel.length > 0 || snap.origShadow.length > 0;
  const { details, body } = createFoldSection("Dynamic Lighting (Bevel & Shadow)", startsActive);

  const toggles = document.createElement("div");
  toggles.className = "checks-grid";

  const refreshLighting = () => {
    void ctx.stage.refreshLighting(control.el);
    if ("refreshEncoderSkin" in control.handle) {
      control.handle.refreshEncoderSkin();
    }
  };

  /**
   * @param {string} caption Checkbox label text.
   * @param {string} cls CSS class toggled on targets (``gp-bevel`` or ``gp-cast-shadow``).
   * @param {Element[]} targets Target elements receiving the class.
   */
  const addEffectToggle = (caption, cls, targets) => {
    const label = document.createElement("label");
    label.className = "toggle-row";
    const input = document.createElement("input");
    input.type = "checkbox";
    input.checked = targets.some((el) => el.classList.contains(cls));
    listen(input, "change", () => {
      for (const el of targets) el.classList.toggle(cls, input.checked);
      refreshLighting();
    }, cleanups);
    label.append(input, caption);
    toggles.append(label);
  };

  addEffectToggle("Inner bevel", "gp-bevel", snap.bevelTargets);
  addEffectToggle("Cast shadow", "gp-cast-shadow", snap.shadowTargets);
  body.append(toggles);

  if (!startsActive) {
    const hint = document.createElement("div");
    hint.className = "stage-hint";
    hint.textContent = "Previewing applies .gp-bevel / .gp-cast-shadow to this control's face/body.";
    body.append(hint);
  }

  inspectProperties(
    body,
    "Inner Bevel · percent",
    [
      ["Offset X", "--gp-bevel-x", "1.2", -8, 8, 0.1],
      ["Offset Y", "--gp-bevel-y", "1.6", -8, 8, 0.1],
      ["Softness", "--gp-bevel-blur", "0.4", 0, 5, 0.1],
      ["Highlight", "--gp-bevel-light", "36", 0, 100, 1],
      ["Shadow", "--gp-bevel-dark", "48", 0, 100, 1],
    ],
    control,
    ctx,
    cleanups,
    { collapsible: false, refresh: refreshLighting }
  );

  inspectProperties(
    body,
    "Cast Shadow",
    [
      ["Offset X Y", "--gp-shadow-offset", "1cqmin 3cqmin"],
      ["Blur", "--gp-shadow-blur", "2cqmin", 0, 20, 0.25],
      ["Color + alpha", "--gp-shadow-color", "#000a"],
    ],
    control,
    ctx,
    cleanups,
    { collapsible: false }
  );

  if (ctx.stage.query(".gp-raised", control.el)) {
    inspectProperties(
      body,
      "Raised Part Shadow",
      [
        ["Offset X Y", "--gp-raised-offset", "2cqmin 4cqmin"],
        ["Blur", "--gp-raised-blur", "2.5cqmin", 0, 20, 0.25],
        ["Color + alpha", "--gp-raised-color", "#030916d9"],
      ],
      control,
      ctx,
      cleanups,
      { collapsible: false }
    );
  }

  host.append(details);
}

const INTERACTIVE_HIT_TYPES = new Set(["button", "rocker", "switch", "selector", "encoder", "dial"]);

/**
 * Parse a CSS hit-pad length (e.g. ``"12%"``, ``"-4px"``, ``"0"``) into a numeric
 * value and unit, defaulting unitless values to ``"%"`` for slider editing.
 * @param {string} raw Raw CSS custom property string.
 * @returns {{ num: number, unit: string, text: string }} Parsed slider state.
 */
function parseHitPad(raw) {
  const trimmed = raw.trim();
  const match = trimmed.match(/^(-?(?:\d*\.)?\d+)([a-z%]*)$/i);
  if (!match) return { num: 0, unit: "%", text: "0%" };
  const num = Number(match[1]);
  const unit = match[2] || "%";
  return { num: Number.isFinite(num) ? num : 0, unit, text: `${num}${unit}` };
}

/**
 * Render a universal Hit Area inspector for interactive ``.gp-layered`` controls,
 * exposing ``--gp-hit-pad-x``, ``--gp-hit-pad-y``, and per-side overrides plus a
 * live hit-box preview toggle in the summary row.
 * @param {HTMLElement} host Container where the Hit Area section is appended.
 * @param {MountedStudioControl} control Selected control record.
 * @param {InspectorContext} ctx Inspector context with stage bridge.
 * @param {Array<() => void>} cleanups Disposer list drained on unselect.
 */
export function inspectHitArea(host, control, ctx, cleanups) {
  if (!control.el.classList.contains("gp-layered") || !INTERACTIVE_HIT_TYPES.has(control.type)) {
    return;
  }

  const { details, body, summary } = createFoldSection("Hit Area", false);

  // Summary toggle mirrors "Bounds" in Layers so authors can inspect the hit box quickly.
  const showLabel = document.createElement("label");
  showLabel.className = "summary-toggle";
  const showInput = document.createElement("input");
  showInput.type = "checkbox";
  showInput.checked = control.el.classList.contains("show-hit-box");
  showLabel.append(showInput, "Show hit box");
  listen(showLabel, "click", (ev) => ev.stopPropagation(), cleanups);
  listen(showInput, "change", () => {
    control.el.classList.toggle("show-hit-box", showInput.checked);
  }, cleanups);
  summary.append(showLabel);

  const ensureVisible = () => {
    if (!showInput.checked) {
      showInput.checked = true;
      control.el.classList.add("show-hit-box");
    }
  };

  /**
   * Remove an inline override for ``prop``, restoring any initial template value.
   * @param {string} prop CSS custom property name.
   */
  const clearProp = (prop) => {
    const orig = document.createElement("div").style;
    orig.cssText = control.initialInlineStyle || "";
    const origVal = orig.getPropertyValue(prop);
    if (origVal) {
      control.el.style.setProperty(prop, origVal, orig.getPropertyPriority(prop));
    } else {
      control.el.style.removeProperty(prop);
    }
    control.overrides.delete(prop);
  };

  const css = ctx.stage.getComputedStyle(control.el);
  const rawUniform = css.getPropertyValue("--gp-hit-pad").trim() || "0%";
  const initX = css.getPropertyValue("--gp-hit-pad-x").trim() || rawUniform;
  const initY = css.getPropertyValue("--gp-hit-pad-y").trim() || rawUniform;

  /**
   * Build one hit-pad slider row and return its live DOM updater.
   * @param {HTMLElement} container Parent container for the row.
   * @param {string} label Short human label.
   * @param {string} prop CSS custom property name.
   * @param {string} initial Initial CSS value string.
   * @param {(value: string) => void} onWrite Callback fired on slider drag.
   * @returns {(value: string) => void} Helper to sync the slider readout to ``value``.
   */
  const addPadSlider = (container, label, prop, initial, onWrite) => {
    const parsed = parseHitPad(initial);
    const row = document.createElement("label");
    row.className = "slider-row";
    const caption = document.createElement("span");
    const token = document.createElement("code");
    token.className = "token-name";
    token.textContent = prop;
    caption.append(label, token);

    const input = document.createElement("input");
    input.type = "range";
    input.name = prop;
    input.min = String(Math.min(-20, parsed.num));
    input.max = String(Math.max(80, parsed.num));
    input.step = "1";
    input.value = String(parsed.num);

    const output = document.createElement("code");
    output.textContent = parsed.text;
    let activeUnit = parsed.unit;

    listen(input, "input", () => {
      const value = `${input.value.trim()}${activeUnit}`;
      output.textContent = value;
      ensureVisible();
      onWrite(value);
    }, cleanups);

    row.append(caption, input, output);
    container.append(row);

    return (value) => {
      const next = parseHitPad(value);
      activeUnit = next.unit;
      input.min = String(Math.min(-20, next.num));
      input.max = String(Math.max(80, next.num));
      input.value = String(next.num);
      output.textContent = next.text;
    };
  };

  /** @type {Array<(value: string) => void>} */
  const syncSideX = [];
  /** @type {Array<(value: string) => void>} */
  const syncSideY = [];

  addPadSlider(body, "Horizontal", "--gp-hit-pad-x", initX, (value) => {
    clearProp("--gp-hit-pad-left");
    clearProp("--gp-hit-pad-right");
    setOverride(control, "--gp-hit-pad-x", value);
    for (const sync of syncSideX) sync(value);
  });
  addPadSlider(body, "Vertical", "--gp-hit-pad-y", initY, (value) => {
    clearProp("--gp-hit-pad-top");
    clearProp("--gp-hit-pad-bottom");
    setOverride(control, "--gp-hit-pad-y", value);
    for (const sync of syncSideY) sync(value);
  });

  const sidesGroup = document.createElement("div");
  sidesGroup.className = "ctrl-sub";
  const sidesTitle = document.createElement("h4");
  sidesTitle.className = "ctrl-subtitle";
  sidesTitle.textContent = "Per-side overrides";
  sidesGroup.append(sidesTitle);

  /** @type {Array<[string, string, string, Array<(value: string) => void>]>} */
  const sideSpecs = [
    ["Top", "--gp-hit-pad-top", css.getPropertyValue("--gp-hit-pad-top").trim() || initY, syncSideY],
    ["Right", "--gp-hit-pad-right", css.getPropertyValue("--gp-hit-pad-right").trim() || initX, syncSideX],
    ["Bottom", "--gp-hit-pad-bottom", css.getPropertyValue("--gp-hit-pad-bottom").trim() || initY, syncSideY],
    ["Left", "--gp-hit-pad-left", css.getPropertyValue("--gp-hit-pad-left").trim() || initX, syncSideX],
  ];
  for (const [label, prop, initial, bucket] of sideSpecs) {
    bucket.push(addPadSlider(sidesGroup, label, prop, initial, (value) => {
      setOverride(control, prop, value);
    }));
  }

  body.append(sidesGroup);
  host.append(details);
}

/**
 * Render a universal Panel Markings inspector whenever ``control`` sits inside
 * a ``.gp-assembly`` with sibling ``.gp-strip`` elements.
 * @param {HTMLElement} host Container where the section is appended.
 * @param {MountedStudioControl} control Selected control record.
 * @param {InspectorContext} ctx Inspector context.
 * @param {Array<() => void>} cleanups Disposer list drained on unselect.
 */
export function inspectMarkings(host, control, ctx, cleanups) {
  const assembly = control.el.parentElement;
  if (!assembly || !assembly.classList.contains("gp-assembly")) return;
  const strips = Array.from(assembly.children).filter(
    (c) => c.classList.contains("gp-strip") && ctx.stage.isEl(c)
  ).map((c) => /** @type {HTMLElement} */ (c));
  if (strips.length === 0) return;

  let snap = /** @type {MarkingsSnapshot | undefined} */ (control.runtime.markings);
  if (!snap) {
    snap = {
      origStyles: new Map(),
      origAlign: new Map(),
      origText: new Map(),
      overridesByStrip: new Map(),
    };
    for (const s of strips) {
      snap.origStyles.set(s, s.style.cssText);
      snap.origAlign.set(s, s.dataset.gpAlign);
      snap.origText.set(s, s.dataset.gpText);
      snap.overridesByStrip.set(s, new Map());
    }
    control.runtime.markings = snap;
  }

  const { details, body } = createFoldSection("Panel Markings (.gp-strip)", false);

  const pickerRow = document.createElement("label");
  pickerRow.className = "ctrl-head";
  const pickerLabel = document.createElement("span");
  pickerLabel.textContent = "Strip";
  const picker = document.createElement("select");
  for (let i = 0; i < strips.length; i += 1) {
    const opt = document.createElement("option");
    opt.value = String(i);
    opt.textContent = describeStripLabel(strips[i]);
    picker.append(opt);
  }
  pickerRow.append(pickerLabel, picker);
  body.append(pickerRow);

  const fieldsHost = document.createElement("div");
  fieldsHost.className = "ctrl-stack";
  body.append(fieldsHost);

  /** @type {Array<() => void>} */
  let stripCleanups = [];
  const clearStripFields = () => {
    for (const fn of stripCleanups) fn();
    stripCleanups = [];
    fieldsHost.replaceChildren();
  };

  /** @param {number} idx Index into ``strips``. */
  const renderStrip = (idx) => {
    clearStripFields();
    const strip = strips[idx];
    if (!strip || !snap) return;

    const stripLabel = describeStripLabel(strip);
    let map = snap.overridesByStrip.get(strip);
    if (!map) {
      map = new Map();
      snap.overridesByStrip.set(strip, map);
    }

    // Mirror override map under label for Copy CSS.
    /** @type {Map<string, Map<string, string>>} */
    let exported = /** @type {Map<string, Map<string, string>> | undefined} */ (control.runtime.stripOverrides) || new Map();
    exported.set(stripLabel, map);
    control.runtime.stripOverrides = exported;

    // Alignment & text orientation dataset attributes.
    const alignRow = document.createElement("label");
    alignRow.className = "ctrl-head";
    const alignCap = document.createElement("span");
    alignCap.textContent = "Align";
    const alignTok = document.createElement("code");
    alignTok.className = "token-name";
    alignTok.textContent = "data-gp-align";
    alignCap.append(alignTok);
    const alignSel = document.createElement("select");
    for (const [val, text] of [["", "Default"], ["left", "Left"], ["center", "Center"], ["right", "Right"]]) {
      alignSel.add(new Option(text, val));
    }
    alignSel.value = strip.dataset.gpAlign || "";
    listen(alignSel, "change", () => {
      if (alignSel.value) strip.dataset.gpAlign = alignSel.value;
      else delete strip.dataset.gpAlign;
    }, stripCleanups);
    alignRow.append(alignCap, alignSel);

    const orientRow = document.createElement("label");
    orientRow.className = "ctrl-head";
    const orientCap = document.createElement("span");
    orientCap.textContent = "Text flow";
    const orientTok = document.createElement("code");
    orientTok.className = "token-name";
    orientTok.textContent = "data-gp-text";
    orientCap.append(orientTok);
    const orientSel = document.createElement("select");
    for (const [val, text] of [["", "Horizontal"], ["stacked", "Stacked"], ["cw", "Rotate CW"], ["ccw", "Rotate CCW"]]) {
      orientSel.add(new Option(text, val));
    }
    orientSel.value = strip.dataset.gpText || "";
    listen(orientSel, "change", () => {
      if (orientSel.value) strip.dataset.gpText = orientSel.value;
      else delete strip.dataset.gpText;
    }, stripCleanups);
    orientRow.append(orientCap, orientSel);

    fieldsHost.append(alignRow, orientRow);

    /** @type {AppearanceField[]} */
    const props = [
      ["Offset X", "--gp-x", "0%", -150, 150, 1],
      ["Offset Y", "--gp-y", "0%", -150, 150, 1],
      ["Connector line", "--gp-line", "0px", 0, 60, 0.5],
      ["Horizontal tail", "--gp-line-tail", "0px", 0, 40, 0.5],
      ["Line width", "--gp-line-width", "1cqmin", 0, 10, 0.25],
      ["Line color", "--gp-line-color", "currentColor"],
      ["Label gap", "--gp-gap", "0px", 0, 40, 0.5],
    ];
    if (strip.dataset.gpAxis === "radial") {
      props.push(["Mark radius", "--gp-radius-mark", "55cqmin", 10, 120, 1]);
    } else {
      props.push(["Direction", "--gp-direction", "90deg", 0, 360, 5]);
    }

    inspectProperties(fieldsHost, "Strip Position & Connectors", props, control, ctx, stripCleanups, {
      collapsible: false,
      targetEl: strip,
      overrideMap: map,
    });
  };

  listen(picker, "change", () => renderStrip(Number(picker.value) || 0), cleanups);
  cleanups.push(clearStripFields);
  renderStrip(0);
  host.append(details);
}

/**
 * Reset shared inspector state (Layer Tree visibility, bounds, Dynamic Lighting
 * preview classes, and sibling ``.gp-strip`` marking overrides).
 * @param {MountedStudioControl} control Control being reset.
 * @param {InspectorContext} ctx Inspector context.
 */
export function resetSharedInspectors(control, ctx) {
  control.el.classList.remove("show-bounds", "show-hit-box", "studio-hidden-layer");
  for (const node of ctx.stage.queryAll(".studio-hidden-layer", control.el)) {
    node.classList.remove("studio-hidden-layer");
  }

  const lightSnap = /** @type {LightingSnapshot | undefined} */ (control.runtime.lighting);
  if (lightSnap) {
    const origBevelSet = new Set(lightSnap.origBevel);
    const origShadowSet = new Set(lightSnap.origShadow);
    for (const el of lightSnap.bevelTargets) el.classList.toggle("gp-bevel", origBevelSet.has(el));
    for (const el of lightSnap.shadowTargets) el.classList.toggle("gp-cast-shadow", origShadowSet.has(el));
    void ctx.stage.refreshLighting(control.el);
  }

  const markSnap = /** @type {MarkingsSnapshot | undefined} */ (control.runtime.markings);
  if (markSnap) {
    for (const [strip, origCss] of markSnap.origStyles.entries()) {
      strip.style.cssText = origCss;
      strip.classList.remove("studio-hidden-layer");
      const origAlign = markSnap.origAlign.get(strip);
      if (origAlign === undefined) delete strip.dataset.gpAlign;
      else strip.dataset.gpAlign = origAlign;
      const origText = markSnap.origText.get(strip);
      if (origText === undefined) delete strip.dataset.gpText;
      else strip.dataset.gpText = origText;
    }
    markSnap.overridesByStrip.clear();
    control.runtime.stripOverrides = undefined;
  }

  ctx.stage.setHoverElement(null);
}

/**
 * Populate a CSS editing group from computed skin values. Preserves authored
 * units, supports sliders, selects, colors, and free-text expressions.
 * @param {HTMLElement} host Inspector settings area.
 * @param {string} title Group heading.
 * @param {AppearanceField[]} fields CSS properties to expose.
 * @param {MountedStudioControl} control Selected primitive.
 * @param {InspectorContext} ctx Inspector and stage bridge.
 * @param {Array<() => void>} cleanups Listener disposers.
 * @param {InspectPropertiesOptions} [opts] Optional collapsible/target settings.
 */
export function inspectProperties(host, title, fields, control, ctx, cleanups, opts = {}) {
  const { collapsible = true, open = false, refresh, targetEl, overrideMap } = opts;
  const target = targetEl || control.el;
  const css = ctx.stage.getComputedStyle(target);

  /** @type {HTMLElement} */
  let container;
  /** @type {HTMLElement} */
  let rootEl;
  if (collapsible) {
    const fold = createFoldSection(title, open);
    rootEl = fold.details;
    container = fold.body;
  } else {
    const group = document.createElement("div");
    group.className = "ctrl-sub";
    const heading = document.createElement("h4");
    heading.className = "ctrl-subtitle";
    heading.textContent = title;
    group.append(heading);
    rootEl = group;
    container = group;
  }

  for (const [label, prop, fallback, min, max, step, choices] of fields) {
    const initial = css.getPropertyValue(prop).trim() || fallback;
    const row = document.createElement("label");
    const caption = document.createElement("span");
    const token = document.createElement("code");
    token.className = "token-name";
    token.textContent = prop;
    caption.append(label, token);

    /** @param {string} value CSS property value to apply. */
    const writeProp = (value) => {
      if (targetEl && targetEl !== control.el) {
        targetEl.style.setProperty(prop, value);
        overrideMap?.set(prop, value);
      } else {
        setOverride(control, prop, value);
      }
      refresh?.();
    };

    if (choices && choices.length > 0) {
      row.className = "ctrl-head token-row";
      const select = document.createElement("select");
      for (const ch of choices) select.add(new Option(ch, ch));
      if (!choices.includes(initial)) select.add(new Option(initial, initial));
      select.value = initial;
      listen(select, "change", () => writeProp(select.value), cleanups);
      row.append(caption, select);
      container.append(row);
      continue;
    }

    const input = document.createElement("input");
    input.name = prop;
    row.className = "ctrl-head token-row";
    row.append(caption, input);

    const number = initial.match(/^(-?(?:\d*\.)?\d+)([a-z%]*)$/i);
    const output = document.createElement("code");
    let unit = "";
    if (number && min !== undefined && max !== undefined) {
      row.className = "slider-row";
      unit = number[2];
      input.type = "range";
      input.min = String(Math.min(min, Number(number[1])));
      input.max = String(Math.max(max, Number(number[1])));
      input.step = String(step ?? 1);
      input.value = number[1];
      output.textContent = initial;
      row.append(output);
    } else if (/^#[a-f0-9]{6}$/i.test(fallback) && toHexColor(initial, "")) {
      input.type = "color";
      input.value = toHexColor(initial, fallback);
    } else {
      input.type = "text";
      input.value = initial;
    }

    listen(input, "input", () => {
      const value = input.value.trim() + unit;
      if (!value) return;
      output.textContent = value;
      writeProp(value);
    }, cleanups);
    container.append(row);
  }

  host.append(rootEl);
}

/**
 * Render a compact collapsible section for HTML ``data-gp-*`` behavior attributes.
 * @param {HTMLElement} host Container where the section is appended.
 * @param {string} title Section title.
 * @param {Array<{ attr: string, label: string, description?: string, live?: boolean }>} attrs Attribute specs.
 * @param {MountedStudioControl} control Selected control record.
 * @param {Array<() => void>} cleanups Disposer list.
 */
export function inspectBooleanAttrs(host, title, attrs, control, cleanups) {
  const { details, body } = createFoldSection(title, false);
  for (const spec of attrs) {
    const label = document.createElement("label");
    label.className = "toggle-row";
    const input = document.createElement("input");
    input.type = "checkbox";
    const dsKey = spec.attr.replace(/^data-/, "").replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
    input.checked = control.el.dataset[dsKey] === "true";
    input.disabled = spec.live === false;
    listen(input, "change", () => {
      if (input.checked) control.el.dataset[dsKey] = "true";
      else delete control.el.dataset[dsKey];
    }, cleanups);
    const textWrap = document.createElement("span");
    textWrap.textContent = spec.label + " ";
    const code = document.createElement("code");
    code.className = "token-name";
    code.textContent = spec.attr;
    textWrap.append(code);
    label.append(input, textWrap);
    body.append(label);
  }
  host.append(details);
}
