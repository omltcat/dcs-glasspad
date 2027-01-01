/*
 * DCS GlassPad — Universal weathering initializer.
 * Gives every primitive a deterministic, ID-seeded texture shift and scale so
 * neighboring controls never repeat the same scuff, and attaches a unified
 * `.gp-wear-overlay` sibling over the full outer primitive visual (face + bevels
 * + exact outer `--gp-radius`) while staying underneath legends, illumination,
 * and CSS filter chains (bevel / cast shadow / switch elevation).
 */

/**
 * Compute a deterministic unsigned 32-bit FNV-1a hash from ``text``.
 * @param {string} text Seed string (typically ``data-gp-id``).
 * @returns {number} Unsigned 32-bit integer hash.
 */
function hashString(text) {
  let hash = 2166136261;
  for (let i = 0; i < text.length; i += 1) {
    hash ^= text.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  return hash >>> 0;
}

/**
 * Extract a graphic's image URL with any ``#fragment`` removed so CSS
 * ``mask-image`` loads the SVG alpha channel instead of treating ``#id`` as a
 * ``<mask>`` element reference.
 * @param {Element} node ``<img>`` or inline ``<svg>`` element from the control realm.
 * @returns {string | null} Stripped URL string, or null when unavailable.
 */
function extractGraphicUrl(node) {
  const tag = node.tagName.toLowerCase();
  /** @type {string | null} */
  let raw = null;
  if (tag === "img") {
    raw = node.getAttribute("src");
  } else if (tag === "svg") {
    const use = node.querySelector("use");
    raw = use?.getAttribute("href") || use?.getAttribute("xlink:href") || null;
  }
  if (!raw) return null;
  const hashIdx = raw.indexOf("#");
  return hashIdx >= 0 ? raw.slice(0, hashIdx) : raw;
}

/**
 * Build a non-interactive ``.gp-wear-overlay`` element, optionally alpha-masked
 * to an SVG silhouette.
 * @param {Document} doc Owner document of the control (iframe-safe).
 * @param {string} extraClasses Optional space-separated modifier classes.
 * @param {string | null} maskUrl Optional URL applied as ``mask-image``.
 * @returns {HTMLSpanElement} Overlay span ready for insertion.
 */
function makeOverlay(doc, extraClasses, maskUrl) {
  const span = doc.createElement("span");
  span.className = extraClasses ? `gp-wear-overlay ${extraClasses}` : "gp-wear-overlay";
  span.setAttribute("aria-hidden", "true");
  if (maskUrl) {
    const cssUrl = `url("${maskUrl}")`;
    span.style.setProperty("mask-image", cssUrl);
    span.style.setProperty("-webkit-mask-image", cssUrl);
  }
  return span;
}

/**
 * Check whether an element is an ``<img>`` or ``<svg>`` (cross-realm safe).
 * @param {Element | null} node Candidate element.
 * @returns {boolean} True for image or SVG elements.
 */
function isGraphic(node) {
  if (!node) return false;
  const tag = node.tagName.toLowerCase();
  return tag === "img" || tag === "svg";
}

/**
 * Seed deterministic per-control weathering variation and attach wear overlays
 * covering the full outer surface of each control. Must run after
 * ``prepareSwitchShadow`` and ``rotorVectors`` so shadow clones are not
 * duplicated and ``<use>`` links exist.
 * @param {HTMLElement} el Mounted primitive root element.
 */
export function prepareWeathering(el) {
  const type = el.dataset.gpType;
  if (!type || type === "screen" || type === "fixed_display") return;

  // Deterministic shift (0..1) and slight scale (0.78..1.22) per control ID.
  const seed = el.dataset.gpId || el.className || "gp";
  const h1 = hashString(seed);
  const h2 = hashString(seed + ":y");
  const h3 = hashString(seed + ":s");
  el.style.setProperty("--gp-wear-ox", ((h1 % 1000) / 1000).toFixed(3));
  el.style.setProperty("--gp-wear-oy", ((h2 % 1000) / 1000).toFixed(3));
  el.style.setProperty("--gp-wear-scale", (0.78 + ((h3 % 1000) / 1000) * 0.44).toFixed(3));

  if (el.querySelector(".gp-wear-overlay")) return;
  const doc = el.ownerDocument;

  if (type === "button" || type === "lamp") {
    const face = el.querySelector(":scope > .gp-layer-face");
    if (face) {
      face.after(makeOverlay(doc, "gp-wear-face", null));
    }
    return;
  }

  if (type === "rocker") {
    const flatFace = el.querySelector(":scope > .gp-layer-face");
    if (flatFace) {
      flatFace.after(makeOverlay(doc, "gp-wear-face", null));
    }
    for (const halfFace of Array.from(el.querySelectorAll(":scope > :is(.gp-half-a, .gp-half-b) > .gp-layer-face"))) {
      halfFace.after(makeOverlay(doc, "gp-wear-face", null));
    }
    return;
  }

  if (type === "static_artwork") {
    const bg = el.querySelector(":scope > .gp-layer-bg");
    if (bg) {
      bg.after(makeOverlay(doc, "gp-wear-bg", null));
    }
    return;
  }

  if (type === "switch") {
    const bg = el.querySelector(":scope > .gp-layer-bg");
    if (bg && isGraphic(bg)) {
      bg.after(makeOverlay(doc, "gp-wear-bg", extractGraphicUrl(bg)));
    }
    const dynamic = el.querySelector(":scope > .gp-layer-dynamic");
    if (dynamic) {
      for (const child of Array.from(dynamic.children)) {
        if (child.hasAttribute("data-gp-position") && isGraphic(child)) {
          const overlay = makeOverlay(doc, "", extractGraphicUrl(child));
          overlay.setAttribute("data-gp-position", child.getAttribute("data-gp-position") || "");
          child.after(overlay);
        }
      }
    }
    return;
  }

  const isLinearWheel =
    (type === "encoder" || type === "dial") && el.dataset.gpVariant === "linear";
  if (isLinearWheel) {
    const dynamic = el.querySelector(":scope > .gp-layer-dynamic");
    if (dynamic) {
      const hasSurface = Boolean(dynamic.querySelector(":scope > .gp-drum-surface"));
      dynamic.append(makeOverlay(doc, hasSurface ? "gp-wear-drum-surface" : "gp-wear-drum-strip", null));
    }
    return;
  }

  if (type === "selector" || type === "encoder" || type === "dial") {
    const dynamic = el.querySelector(":scope > .gp-layer-dynamic");
    if (!dynamic) return;
    const arts = Array.from(dynamic.querySelectorAll("img.gp-svg-layer, svg.gp-svg-layer"));
    for (const art of arts) {
      const maskUrl = extractGraphicUrl(art);
      if (maskUrl) {
        art.after(makeOverlay(doc, "gp-svg-layer", maskUrl));
      }
    }
  }
}
