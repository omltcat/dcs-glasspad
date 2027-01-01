/**
 * Draw both legs as one open stroke. The invisible ruler resolves skin lengths
 * (including container units) even when a hidden panel becomes visible later.
 * @param {HTMLElement} anchor Stationary label origin.
 * @param {number} [angle] Clockwise radial bearing in degrees.
 */
function addConnector(anchor, angle) {
  const doc = anchor.ownerDocument;
  const ns = "http://www.w3.org/2000/svg";
  const ruler = doc.createElement("i");
  ruler.className = "gp-line-ruler";
  // Panel-wide border-box resets must not count padding as a connector.
  ruler.style.boxSizing = "content-box";
  const svg = doc.createElementNS(ns, "svg");
  svg.setAttribute("class", "gp-connector");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  const path = doc.createElementNS(ns, "path");
  path.setAttribute("fill", "none");
  path.setAttribute("stroke-linejoin", "miter");
  svg.append(path);
  anchor.append(ruler, svg);

  /**
   * Resolve the skin's lengths once for both the SVG and the label. The ruler's
   * content box holds the two legs. Its padding holds the gap and stroke width.
   */
  function draw() {
    const style = getComputedStyle(ruler);
    const length = parseFloat(style.width) || 0;
    const tail = parseFloat(style.height) || 0;
    const stroke = parseFloat(style.paddingTop) || 0;
    // Radial anchors already have an exact numeric angle. Linear skins can
    // specify a CSS angle, including a calculated direction.
    const rotation = angle === undefined && style.transform !== "none"
      ? new DOMMatrixReadOnly(style.transform) : null;
    const radians = ((angle ?? 90) - 90) * Math.PI / 180;
    const ux = rotation?.a ?? Math.cos(radians);
    const uy = rotation?.b ?? Math.sin(radians);
    const side = anchor.dataset.gpTail === "left" ? -1 :
      anchor.dataset.gpTail === "right" ? 1 : ux < -1e-6 ? -1 : 1;
    const x = ux * length;
    const y = uy * length;
    const end = x + side * tail;
    const bent = tail ? "1" : "0";
    if (anchor.style.getPropertyValue("--gp-bent") !== bent) {
      anchor.style.setProperty("--gp-bent", bent);
    }
    const gap = parseFloat(getComputedStyle(ruler).paddingLeft) || 0;
    anchor.style.setProperty("--gp-label-x", (end + (tail ? side : ux) * gap) + "px");
    anchor.style.setProperty("--gp-label-y", (y + (tail ? 0 : uy * gap)) + "px");
    anchor.style.setProperty("--gp-auto-align", tail ? (side < 0 ? "-100%" : "0%") : "-50%");
    if ((!length && !tail) || !stroke) {
      path.removeAttribute("d");
      return;
    }
    const half = Math.ceil(length + tail + stroke + 1);
    svg.setAttribute("width", String(2 * half));
    svg.setAttribute("height", String(2 * half));
    svg.style.left = svg.style.top = -half + "px";
    path.setAttribute("stroke-width", String(stroke));
    path.setAttribute("transform", "translate(" + half + " " + half + ")");
    path.setAttribute("d", Math.abs(y) < 1e-6 ? "M0 0 H" + end
      : "M0 0 L" + x + " " + y + (tail ? " H" + end : ""));
  }

  // First paint must not depend on a resize notification. Observe the border
  // box so changing only the label gap or line thickness also triggers a redraw.
  draw();
  // A skin can change the label gap when the tail switches on. Defer that
  // write until the next frame so it cannot invalidate the observer's pass.
  const observer = new ResizeObserver(() => {
    if (anchor.isConnected) requestAnimationFrame(draw);
  });
  observer.observe(ruler, {box: "border-box"});
}

/**
 * Resolve offsets from the pivot in percentage points, or clockwise degrees
 * from twelve o'clock. An explicit list replaces uniform spacing.
 * @param {DOMStringMap} data Strip or primitive attributes.
 * @param {number} count Number of anchors.
 * @param {boolean} radial Use angles instead of linear offsets.
 * @returns {number[]} One coordinate for each position, in markup order.
 */
function coordinates(data, count, radial) {
  if (data.gpStops !== undefined) {
    const stops = data.gpStops.trim().split(/[\s,]+/).map(Number);
    if (!data.gpStops.trim() || stops.length !== count || !stops.every(Number.isFinite)) {
      throw new RangeError("Supply one finite coordinate per position");
    }
    return stops;
  }
  const start = Number(data.gpStart ?? 0);
  const sweep = Number(data.gpSweep ?? 360);
  const span = Number(data.gpSpan ?? (count ? 100 - 100 / count : 0));
  if (![start, sweep, span].every(Number.isFinite) || span < 0 || (radial && !(sweep > 0 && sweep <= 360))) {
    throw new RangeError("Invalid marking range");
  }
  return Array.from({length: count}, (_, i) => {
    if (radial) return start + sweep * i / (sweep === 360 ? count : Math.max(1, count - 1));
    return count === 1 ? 0 : span * (i / (count - 1) - .5);
  });
}

/**
 * Mount stationary siblings in the same coordinate space as the hardware.
 * @param {HTMLElement} el Primitive filling the assembly.
 * @param {number} count Selector detents, or NaN for other controls.
 * @returns {{x:number, y:number, points:number[]}} Pivot percentages and detent offsets.
 */
export function layoutMarks(el, count) {
  const d = el.dataset;
  const x = Number(d.gpOriginX ?? 50), y = Number(d.gpOriginY ?? 50);
  if (![x, y].every(n => n >= 0 && n <= 100)) throw new RangeError("Invalid control origin");
  const radial = d.gpVariant === "circular";
  const axis = radial ? "radial" : d.gpAxis || "vertical";
  // 4-way switches use independent directional markings rather than a 1D stop strip.
  const n = d.gpType === "selector" ? count
    : (d.gpType === "switch" && d.gpAxis !== "4way") ? (d.gpCenter === "true" ? 3 : 2)
    : 0;
  const points = n ? coordinates(d, n, radial) : [];
  const origin = axis === "horizontal" ? x : y;
  if (!radial && points.some((p, i) => origin + p < 0 || origin + p > 100 || (i && p <= points[i - 1]))) {
    throw new RangeError("Linear stops must increase within the control bounds");
  }
  if (radial && new Set(points.map(p => (p % 360 + 360) % 360)).size !== n) {
    throw new RangeError("Circular stops must be distinct");
  }
  const box = el.parentElement;
  const assembly = box?.classList.contains("gp-assembly") ? box : null;
  if (assembly || d.gpOriginX !== undefined || d.gpOriginY !== undefined) {
    const target = assembly || el;
    target.style.setProperty("--gp-origin-x", x + "%");
    target.style.setProperty("--gp-origin-y", y + "%");
  }
  for (const strip of assembly?.querySelectorAll(":scope > .gp-strip") ?? []) {
    if (!(strip instanceof HTMLElement)) continue;
    const linked = strip.hasAttribute("data-gp-linked");
    const direction = linked ? axis : strip.dataset.gpAxis || "vertical";
    const labels = Array.from(strip.children);
    const offsets = linked ? points : coordinates(strip.dataset, labels.length, direction === "radial");
    if (linked && (!n || labels.length !== n)) throw new RangeError("Linked markings need one label per stop");
    strip.dataset.gpAxis = direction;
    labels.forEach((label, i) => {
      if (!(label instanceof HTMLElement)) return;
      label.style.setProperty("--gp-anchor", offsets[i] + (direction === "radial" ? "deg" : "%"));
      addConnector(label, direction === "radial" ? offsets[i] : undefined);
    });
  }
  return {x, y, points};
}
