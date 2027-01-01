/** @type {WeakMap<Document, Promise<void>>} One filter request per document. */
const loading = new WeakMap();
/** @type {WeakMap<HTMLElement, ResizeObserver>} Keeps alpha-masked recess filters sized to their control. */
const recessObservers = new WeakMap();
let nextFilterId = 0;

/**
 * Install the bevel in the control's document so WebKit can resolve a local
 * fragment. Studio renders inside an iframe with its own document and IDs.
 * Also keeps recessed SVG switch bases synchronized with ``--gp-elevation``.
 * @param {HTMLElement} root Mounted control that may contain beveled parts or recessed switch bases.
 * @returns {Promise<void>} Resolves without blocking control input or shadows.
 */
export async function prepareLighting(root) {
  refreshRecessFilter(root);
  const doc = root.ownerDocument;
  if (!root.matches(".gp-bevel") && !root.querySelector(".gp-bevel")) return;
  let ready = loading.get(doc);
  if (!ready) {
    ready = installFilter(doc);
    loading.set(doc, ready);
  }
  await ready;
  refreshBevel(root);
}

/** @param {Document} doc Panel document receiving the shared SVG definition. */
async function installFilter(doc) {
  try {
    const response = await fetch(new URL("./bevel.svg", import.meta.url));
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const source = new DOMParser().parseFromString(await response.text(), "image/svg+xml");
    const filter = source.querySelector("svg > filter#inner");
    if (!filter) throw new Error("Missing inner bevel filter");

    // Keep the definition in the rendering tree without occupying panel space.
    const ns = "http://www.w3.org/2000/svg";
    const svg = doc.createElementNS(ns, "svg");
    svg.setAttribute("aria-hidden", "true");
    svg.style.cssText = "position:absolute;width:0;height:0;pointer-events:none";
    const local = doc.importNode(filter, true);
    local.id = "gp-inner-bevel";
    svg.appendChild(doc.createElementNS(ns, "defs")).append(local);
    doc.body.append(svg);
    doc.documentElement.setAttribute("data-gp-bevel-ready", "");
  } catch (error) {
    console.warn("GlassPad could not load the inner bevel. Cast shadows remain available.", error);
    loading.delete(doc);
  }
}

/**
 * Remove any local alpha-masked recess filter and ResizeObserver attached to ``root``.
 * @param {HTMLElement} root Control element being cleared.
 */
function removeRecessFilter(root) {
  root.querySelector('filter[data-gp-local="recess"]')?.closest("svg")?.remove();
  root.style.removeProperty("--gp-recess-filter");
  const obs = recessObservers.get(root);
  if (obs) {
    obs.disconnect();
    recessObservers.delete(root);
  }
}

/**
 * Create a namespaced SVG filter primitive with initial attributes.
 * @param {Document} doc Target document (iframe-safe).
 * @param {string} tag SVG element tag name.
 * @param {Record<string, string | number>} attrs Attributes to assign.
 * @returns {SVGElement} Created element.
 */
function svgEl(doc, tag, attrs) {
  const el = doc.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, val] of Object.entries(attrs)) {
    el.setAttribute(key, String(val));
  }
  return el;
}

/**
 * Build or update an alpha-masked recessed well SVG filter for ``switch`` bases
 * rendered as ``<img>`` or ``<svg>`` when ``--gp-elevation < 0``.
 * Plain CSS box bases already receive pure-CSS inset shadows from ``elevation.css``.
 * @param {HTMLElement} root Control root element.
 */
export function refreshRecessFilter(root) {
  if (root.dataset.gpType !== "switch") {
    removeRecessFilter(root);
    return;
  }
  const bg = root.querySelector(":scope > .gp-layer-bg");
  const tag = bg?.tagName.toLowerCase();
  if (!bg || (tag !== "img" && tag !== "svg")) {
    removeRecessFilter(root);
    return;
  }
  const doc = root.ownerDocument;
  const win = doc.defaultView;
  if (!win) {
    removeRecessFilter(root);
    return;
  }
  const elev = parseFloat(win.getComputedStyle(root).getPropertyValue("--gp-elevation"));
  if (!Number.isFinite(elev) || elev >= 0) {
    removeRecessFilter(root);
    return;
  }

  let dy = parseFloat(win.getComputedStyle(bg).getPropertyValue("--gp-recess-px"));
  if (!Number.isFinite(dy) || dy <= 0) {
    dy = Math.abs(elev) * 0.035 * Math.min(bg.clientWidth || 100, bg.clientHeight || 100);
  }
  const ena = Math.min(1, Math.abs(elev));
  const blurMain = 0.785 * dy;
  const blurAmb = 0.375 * dy;
  const lipDy = 0.35 * dy;
  const lipBlur = 0.1 * dy;

  let filter = root.querySelector('filter[data-gp-local="recess"]');
  if (!filter) {
    const svg = svgEl(doc, "svg", { "aria-hidden": "true" });
    svg.style.cssText = "position:absolute;width:0;height:0;pointer-events:none";
    const defs = svgEl(doc, "defs", {});
    filter = svgEl(doc, "filter", {
      id: "gp-local-recess-" + ++nextFilterId,
      "data-gp-local": "recess",
      filterUnits: "objectBoundingBox",
      primitiveUnits: "userSpaceOnUse",
      x: "-50%",
      y: "-50%",
      width: "200%",
      height: "200%",
    });

    // Build an inverted alpha mask ("outside"), shift down, blur, and clip back inside SourceAlpha.
    const blackFlood = svgEl(doc, "feFlood", { "flood-color": "#000", "flood-opacity": 1, result: "black" });
    const outside = svgEl(doc, "feComposite", { in: "black", in2: "SourceAlpha", operator: "out", result: "outside" });

    const shifted = svgEl(doc, "feOffset", { in: "outside", dx: 0, dy, result: "shifted", "data-role": "top-shift" });
    const blurredTop = svgEl(doc, "feGaussianBlur", { in: "shifted", stdDeviation: blurMain, result: "blurredTop", "data-role": "top-blur" });
    const topClip = svgEl(doc, "feComposite", { in: "blurredTop", in2: "SourceAlpha", operator: "in", result: "topClip" });
    const innerTop = svgEl(doc, "feComponentTransfer", { in: "topClip", result: "innerTop" });
    innerTop.append(svgEl(doc, "feFuncA", { type: "linear", slope: 0.78 * ena, "data-role": "top-alpha" }));

    const blurredAmb = svgEl(doc, "feGaussianBlur", { in: "outside", stdDeviation: blurAmb, result: "blurredAmb", "data-role": "amb-blur" });
    const ambClip = svgEl(doc, "feComposite", { in: "blurredAmb", in2: "SourceAlpha", operator: "in", result: "ambClip" });
    const innerAmb = svgEl(doc, "feComponentTransfer", { in: "ambClip", result: "innerAmb" });
    innerAmb.append(svgEl(doc, "feFuncA", { type: "linear", slope: 0.45 * ena, "data-role": "amb-alpha" }));

    // Subtle bottom outer catch-light lip mirroring the CSS recessed well shadow.
    const lipShift = svgEl(doc, "feOffset", { in: "SourceAlpha", dx: 0, dy: lipDy, result: "lipShift", "data-role": "lip-shift" });
    const lipBlurred = svgEl(doc, "feGaussianBlur", { in: "lipShift", stdDeviation: lipBlur, result: "lipBlurred", "data-role": "lip-blur" });
    const lipOutside = svgEl(doc, "feComposite", { in: "lipBlurred", in2: "SourceAlpha", operator: "out", result: "lipOutside" });
    const whiteFlood = svgEl(doc, "feFlood", { "flood-color": "#fff", "flood-opacity": 0.18 * ena, result: "white", "data-role": "lip-alpha" });
    const catchLight = svgEl(doc, "feComposite", { in: "white", in2: "lipOutside", operator: "in", result: "catchLight" });

    const merge = svgEl(doc, "feMerge", {});
    for (const node of ["catchLight", "SourceGraphic", "innerAmb", "innerTop"]) {
      merge.append(svgEl(doc, "feMergeNode", { in: node }));
    }

    filter.append(
      blackFlood,
      outside,
      shifted,
      blurredTop,
      topClip,
      innerTop,
      blurredAmb,
      ambClip,
      innerAmb,
      lipShift,
      lipBlurred,
      lipOutside,
      whiteFlood,
      catchLight,
      merge
    );
    defs.append(filter);
    svg.append(defs);
    root.append(svg);
    root.style.setProperty("--gp-recess-filter", `url("#${filter.id}")`);
  } else {
    filter.querySelector('[data-role="top-shift"]')?.setAttribute("dy", String(dy));
    filter.querySelector('[data-role="top-blur"]')?.setAttribute("stdDeviation", String(blurMain));
    filter.querySelector('[data-role="top-alpha"]')?.setAttribute("slope", String(0.78 * ena));
    filter.querySelector('[data-role="amb-blur"]')?.setAttribute("stdDeviation", String(blurAmb));
    filter.querySelector('[data-role="amb-alpha"]')?.setAttribute("slope", String(0.45 * ena));
    filter.querySelector('[data-role="lip-shift"]')?.setAttribute("dy", String(lipDy));
    filter.querySelector('[data-role="lip-blur"]')?.setAttribute("stdDeviation", String(lipBlur));
    filter.querySelector('[data-role="lip-alpha"]')?.setAttribute("flood-opacity", String(0.18 * ena));
  }

  if (!recessObservers.has(root) && typeof win.ResizeObserver === "function") {
    const obs = new win.ResizeObserver(() => {
      if (!root.isConnected) {
        obs.disconnect();
        recessObservers.delete(root);
        return;
      }
      refreshRecessFilter(root);
    });
    obs.observe(bg);
    recessObservers.set(root, obs);
  }
}

/**
 * Apply optional per-control lighting without changing the shared definition.
 * Read CSS only at mount or during explicit skin edits, never on each tick.
 * @param {HTMLElement} root Control carrying the bevel properties.
 */
export function refreshBevel(root) {
  const template = root.ownerDocument.getElementById("gp-inner-bevel");
  if (!template) return;
  const css = getComputedStyle(root);
  const values = ["x", "y", "blur", "light", "dark"].map(key =>
    parseFloat(css.getPropertyValue("--gp-bevel-" + key)));
  let filter = root.querySelector('filter[data-gp-local="bevel"]');
  if (!values.some(Number.isFinite)) {
    filter?.closest("svg")?.remove();
    root.style.removeProperty("--gp-inner-filter");
    return;
  }
  if (!filter) {
    // Keep the override inside the control so unloading a panel removes it.
    const svg = template.closest("svg")?.cloneNode(true);
    if (!(svg instanceof SVGSVGElement)) return;
    filter = svg.querySelector("filter");
    if (!filter) return;
    filter.id = "gp-local-bevel-" + ++nextFilterId;
    filter.setAttribute("data-gp-local", "bevel");
    root.append(svg);
    root.style.setProperty("--gp-inner-filter", `url("#${filter.id}")`);
  }
  const [x, y, blur, light, dark] = values.map((value, i) =>
    (Number.isFinite(value) ? value : [1.2, 1.6, .4, 36, 48][i]) / 100);
  filter.querySelector("feGaussianBlur")?.setAttribute("stdDeviation", String(blur));
  filter.querySelectorAll("feOffset").forEach((offset, i) => {
    offset.setAttribute("dx", String(i ? -x : x));
    offset.setAttribute("dy", String(i ? -y : y));
  });
  filter.querySelectorAll("feFlood").forEach((flood, i) =>
    flood.setAttribute("flood-opacity", String(i ? dark : light)));
}
