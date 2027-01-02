/** Aircraft-local visual settings. Switching never sends cockpit commands. */
import { mount } from "/static/shared/primitives.js";

const names = {
  classic: "Volfrax",
  standard: "标准库",
  glasspad: "冷灰",
  clean: "简洁",
};
const preference = "glasspad.f16c.appearance";

/** The explicit URL is a preview. Only an in-panel choice changes storage. */
export function initialStyle() {
  let style = new URLSearchParams(location.search).get("style");
  try {
    style ??= localStorage.getItem(preference);
  } catch {
    /* Private browsing. */
  }
  return style && Object.hasOwn(names, style) ? style : "classic";
}

/** @param {(style: string) => void} change @param {() => void} release */
export function setupAppearance(change, release) {
  const dialog = document.querySelector("dialog");
  const open = document.getElementById("appearance");
  if (!open || !dialog) throw new Error("Appearance dialog missing");
  let current = initialStyle();
  open.onclick = () => {
    release();
    for (const opt of dialog.querySelectorAll("button[value]"))
      opt.setAttribute(
        "aria-pressed",
        String(opt.getAttribute("value") === current),
      );
    dialog.showModal();
  };
  for (const [key, title] of Object.entries(names)) {
    const button = document.createElement("button");
    button.type = "button";
    button.value = key;
    button.textContent = title;
    button.onclick = () => {
      dialog.close();
      current = key;
      try {
        localStorage.setItem(preference, key);
        const url = new URL(location.href);
        url.searchParams.delete("style");
        history.replaceState(history.state, "", url);
      } catch {
        /* The current session still supports all skins. */
      }
      change(key);
    };
    dialog.append(button);
  }
  return open;
}

/** Render physical key faces using the upstream button layer contract.
 * @param {HTMLButtonElement} el @param {F16Hit} b */
export function keyLayers(el, b) {
  const cap = b.cap;
  if (!cap) return;
  el.classList.add("gp-layered", "standard-key");
  el.classList.toggle("round", cap.circle);
  el.classList.toggle("lit-key", cap.on);
  el.classList.toggle("grip", cap.grip);
  el.style.setProperty("--dx", cap.dx + "%");
  el.style.setProperty("--dy", cap.dy + "%");
  const face = document.createElement("span"),
    content = document.createElement("span");
  face.className = "gp-layer-face";
  content.className = "gp-layer-content";
  const legend = document.createElement("span");
  legend.className = "gp-layer-markings";
  if (cap.grip) {
    const mark = document.createElement("i");
    legend.append(mark);
  } else if (b.id.startsWith("digit") || b.id.startsWith("COM")) {
    const top = document.createElement("span"),
      value = document.createElement("strong");
    top.textContent = cap.caption || "";
    value.textContent = b.id.slice(-1);
    legend.append(top, value);
    if (cap.direction) {
      const direction = document.createElement("small");
      direction.textContent = cap.direction;
      legend.append(direction);
    }
  } else legend.textContent = cap.label;
  content.append(legend);
  el.append(face, content);
}

/** Fixed-cell CMDS indicators use the bundled dot matrix face.
 * @param {string} id */
function counter(id) {
  const el = document.getElementById(id);
  if (!el) throw new Error("Missing CMDS counter");
  el.dataset.gpId = id;
  const display = mount(el);
  if ("isMoving" in display) throw new Error("Expected a counter");
  return (/** @type {number | undefined} */ value) => {
    const text =
      typeof value === "number" &&
      Number.isInteger(value) &&
      value >= 0 &&
      value <= 999
        ? String(value)
        : "--";
    el.dataset.digits = String(text.length);
    display.setState({ text });
  };
}
const ch = counter("chaff"),
  fl = counter("flare");

/** Use the same counters in the main panel and both focus layouts.
 * @param {F16State | null} data @param {number} x @param {number} y
 * @param {number} w @param {number} h */
export function updateCounters(data, x, y, w, h) {
  const boxes = document.querySelectorAll(".cmds");
  boxes.forEach((box, i) => {
    if (!(box instanceof HTMLElement)) return;
    const left =
      h <= 250 ? x + (i === 0 ? 12 : w - 76) : x + (i === 0 ? 24 : w - 88);
    const top = h <= 250 ? y + 82 : y + 9;
    box.style.left = left / 12 + "%";
    box.style.top = top / 8.34 + "%";
  });
  ch(data?.chaff);
  fl(data?.flare);
}
