/*
 * Shared helper utilities for Panel Studio primitive inspectors.
 */

/**
 * Look up a required DOM element in the outer workbench document.
 * @template {new (...args: never[]) => Element} T
 * @param {string} id Element ID to query.
 * @param {T} ctor Expected element constructor (e.g. ``HTMLInputElement``).
 * @param {ParentNode} [root] Optional subtree to search inside.
 * @returns {InstanceType<T>} Matched element instance.
 */
export function requireEl(id, ctor, root = document) {
  const el = root.querySelector(`#${CSS.escape(id)}`);
  if (!(el instanceof ctor)) {
    throw new Error(`Required element "#${id}" is missing or not an instance of ${ctor.name}.`);
  }
  return /** @type {InstanceType<T>} */ (el);
}

/**
 * Look up an optional DOM element in the outer workbench document.
 * @template {new (...args: never[]) => Element} T
 * @param {string} id Element ID to query.
 * @param {T} ctor Expected element constructor.
 * @param {ParentNode} [root] Optional subtree to search inside.
 * @returns {InstanceType<T> | null} Matched element instance, or null when absent.
 */
export function optionalEl(id, ctor, root = document) {
  const el = root.querySelector(`#${CSS.escape(id)}`);
  return el instanceof ctor ? /** @type {InstanceType<T>} */ (el) : null;
}

/**
 * Parse a CSS-style aspect ratio string such as ``"16 / 10"`` or ``"1.5"``.
 * @param {string | undefined} raw Raw ratio text from ``pack.json``.
 * @returns {number | undefined} Positive width/height ratio, or undefined when invalid.
 */
export function parseAspectRatio(raw) {
  if (!raw || typeof raw !== "string") return undefined;
  const parts = raw.split("/").map((p) => Number(p.trim()));
  if (parts.length === 1 && Number.isFinite(parts[0]) && parts[0] > 0) {
    return parts[0];
  }
  if (
    parts.length === 2 &&
    Number.isFinite(parts[0]) &&
    Number.isFinite(parts[1]) &&
    parts[0] > 0 &&
    parts[1] > 0
  ) {
    return parts[0] / parts[1];
  }
  return undefined;
}

/**
 * Resolve a pack stylesheet or template path relative to the pack's base URL,
 * appending a cache-busting query token so reloads pick up edits immediately.
 * @param {string} relOrAbs Relative path or root/absolute URL.
 * @param {string} baseUrl Pack base URL ending in ``/``.
 * @param {number} cacheKey Monotonic cache-busting counter.
 * @returns {string} Resolved URL with ``v=<cacheKey>`` appended.
 */
export function resolvePackUrl(relOrAbs, baseUrl, cacheKey) {
  const resolved = new URL(relOrAbs, new URL(baseUrl, window.location.origin));
  resolved.searchParams.set("v", String(cacheKey));
  return resolved.origin === window.location.origin
    ? `${resolved.pathname}${resolved.search}${resolved.hash}`
    : resolved.href;
}

/**
 * Register an event listener and push its disposer into ``cleanups``.
 * @param {EventTarget} target Element or object to listen on.
 * @param {string} type Event name.
 * @param {EventListenerOrEventListenerObject} listener Callback handler.
 * @param {Array<() => void>} cleanups Disposer list drained on ``unselect()``.
 */
export function listen(target, type, listener, cleanups) {
  target.addEventListener(type, listener);
  cleanups.push(() => target.removeEventListener(type, listener));
}

/**
 * Parse a leading numeric value out of a CSS token (e.g. ``"12deg"``, ``"1.5%"``).
 * @param {string | undefined | null} raw Raw CSS property string.
 * @param {number} fallback Value returned when empty or unparseable.
 * @returns {number} Parsed finite number or fallback.
 */
export function parseCssNumber(raw, fallback) {
  if (!raw) return fallback;
  const n = parseFloat(raw.trim());
  return Number.isFinite(n) ? n : fallback;
}

/**
 * Extract a numeric argument from a CSS filter string such as ``brightness(86%)`` or ``brightness(0.86)``.
 * @param {string | undefined | null} filterStr Computed CSS filter string.
 * @param {string} fnName Filter function name (e.g. ``"brightness"``, ``"contrast"``).
 * @param {number} fallback Default value when absent.
 * @param {boolean} [asPercent] Convert unitless values (``0.86``) to ``86`` when true.
 * @returns {number} Extracted numeric value.
 */
export function parseFilterFn(filterStr, fnName, fallback, asPercent = false) {
  if (!filterStr || filterStr === "none") return fallback;
  const re = new RegExp(`${fnName}\\(\\s*([0-9.]+)(%?)\\s*\\)`, "i");
  const match = re.exec(filterStr);
  if (!match) return fallback;
  const num = Number(match[1]);
  if (!Number.isFinite(num)) return fallback;
  const isPct = match[2] === "%";
  if (asPercent) return isPct ? num : num * 100;
  return isPct ? num / 100 : num;
}

/**
 * Convert ``#rgb``, ``#rrggbb``, or ``rgb(r, g, b)`` CSS colors into ``#rrggbb``
 * suitable for ``<input type="color">``.
 * @param {string | undefined | null} raw Raw CSS color string.
 * @param {string} fallback Fallback hex color.
 * @returns {string} Lowercase ``#rrggbb`` string.
 */
export function toHexColor(raw, fallback) {
  if (!raw) return fallback;
  const s = raw.trim().toLowerCase();
  if (/^#[0-9a-f]{6}$/.test(s)) return s;
  if (/^#[0-9a-f]{3}$/.test(s)) {
    return `#${s[1]}${s[1]}${s[2]}${s[2]}${s[3]}${s[3]}`;
  }
  const m = /^rgba?\(\s*(\d+)\s*[,\s]\s*(\d+)\s*[,\s]\s*(\d+)/.exec(s);
  if (m) {
    /** @param {string} v Channel integer string. */
    const hex = (v) => Math.max(0, Math.min(255, Number(v))).toString(16).padStart(2, "0");
    return `#${hex(m[1])}${hex(m[2])}${hex(m[3])}`;
  }
  return fallback;
}

/**
 * Apply an explicit Studio CSS custom property override on a control and track it
 * so Reset to skin and Copy CSS tokens only reflect user changes.
 * @param {MountedStudioControl} control Target control record.
 * @param {string} prop CSS custom property name (e.g. ``"--gp-tilt"``).
 * @param {string} value CSS value string.
 */
export function setOverride(control, prop, value) {
  control.el.style.setProperty(prop, value);
  control.overrides.set(prop, value);
}

/**
 * Remove all tracked inline CSS custom property overrides from a control,
 * restoring any values that were originally inline on the author's template.
 * @param {MountedStudioControl} control Target control record.
 */
export function clearOverrides(control) {
  const original = document.createElement("div").style;
  original.cssText = control.initialInlineStyle || "";
  for (const prop of control.overrides.keys()) {
    const origVal = original.getPropertyValue(prop);
    if (origVal) {
      control.el.style.setProperty(prop, origVal, original.getPropertyPriority(prop));
    } else {
      control.el.style.removeProperty(prop);
    }
  }
  control.overrides.clear();
}

/**
 * Restore a control's ``data-*`` attributes back to its pre-edit snapshot.
 * @param {MountedStudioControl} control Target control record.
 */
export function restoreDataset(control) {
  const ds = control.el.dataset;
  for (const key of Object.keys(ds)) {
    if (!(key in control.initialDataset)) {
      delete ds[key];
    }
  }
  for (const [key, val] of Object.entries(control.initialDataset)) {
    if (val === undefined) delete ds[key];
    else ds[key] = val;
  }
}

/**
 * Format a control's overridden CSS custom properties for clipboard export.
 * @param {MountedStudioControl} control Target control record.
 * @returns {string} Newline-separated CSS declarations (empty when unmodified).
 */
export function formatOverrides(control) {
  if (control.overrides.size === 0) return "";
  return Array.from(control.overrides, ([k, v]) => `${k}: ${v};`).join("\n");
}

/**
 * Format both the control's own CSS overrides and any sibling ``.gp-strip``
 * marking overrides tracked by the universal Markings inspector.
 * @param {MountedStudioControl} control Target control record.
 * @param {string} [extraTokens] Additional inspector-supplied token text.
 * @returns {string} Combined CSS declarations ready to paste into a stylesheet.
 */
export function formatControlTokens(control, extraTokens = "") {
  /** @type {string[]} */
  const blocks = [];
  const base = extraTokens.trim() || formatOverrides(control);
  if (base) blocks.push(base);

  const stripOverrides = /** @type {Map<string, Map<string, string>> | undefined} */ (
    control.runtime.stripOverrides
  );
  if (stripOverrides) {
    for (const [label, map] of stripOverrides.entries()) {
      if (map.size === 0) continue;
      const lines = Array.from(map, ([k, v]) => `  ${k}: ${v};`).join("\n");
      blocks.push(`/* ${label} */\n${lines}`);
    }
  }
  return blocks.join("\n\n");
}
