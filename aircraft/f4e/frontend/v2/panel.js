/*
 * DCS GlassPad — F-4E Phantom II (v2) page runtime.
 *
 * Small helpers plus the single `/aircraft/f4e/ws` connection shared by the
 * page modules: the WSO page runs wso.js alone, while the NAV page runs
 * nav.js (AN/ASN-46A) and tacan.js (AN/ARN-118) against one socket so the
 * backend sees one client per page.  Each module subscribes with onState()
 * and sends commands through sendPanel().
 */

/**
 * @param {string} selector CSS selector.
 * @param {ParentNode} [root] Search root.
 * @returns {HTMLElement} Matching element (SVG artwork nodes are cast).
 */
export function requiredEl(selector, root = document) {
  const el = root.querySelector(selector);
  // The DSCG schematic is inline SVG, so its nodes are Elements, not HTMLElements.
  if (!(el instanceof Element)) throw new Error("Missing element " + selector);
  return /** @type {HTMLElement} */ (el);
}

/**
 * @param {string} selector CSS selector.
 * @param {ParentNode} [root] Search root.
 * @returns {HTMLElement[]} Matching elements.
 */
export function allEls(selector, root = document) {
  /** @type {HTMLElement[]} */
  const out = [];
  for (const el of Array.from(root.querySelectorAll(selector))) {
    if (el instanceof HTMLElement) out.push(el);
  }
  return out;
}

/**
 * @param {number} v Value.
 * @param {number} lo Lower bound.
 * @param {number} hi Upper bound.
 * @returns {number} Clamped value.
 */
export function clamp(v, lo, hi) {
  return Math.max(lo, Math.min(hi, v));
}

const connDot = requiredEl("#conn-dot");
const connLabel = requiredEl("#conn-label");

/**
 * Paint the top-bar connection badge.
 * @param {boolean} connected Whether the server/DCS link is live.
 * @param {boolean} mismatch Whether DCS reports a different module/aircraft.
 * @param {string} aircraft Aircraft name from telemetry.
 */
export function updateConnectionUi(connected, mismatch, aircraft) {
  connDot.classList.toggle("connected", connected && !mismatch);
  connDot.classList.toggle("warn", connected && mismatch);
  if (!connected) {
    connLabel.textContent = "DCS OFFLINE";
  } else if (mismatch) {
    connLabel.textContent = "WRONG MODULE — SWITCH TO F-4E";
  } else {
    connLabel.textContent = `DCS LINKED · ${aircraft || "F-4E"}`;
  }
}

/** @type {Set<(state: any) => void>} */
const stateListeners = new Set();
/** @type {{send: (payload: object) => void} | null} */
let socket = null;

/**
 * Register a telemetry listener.  Receives each state snapshot, or null when
 * the link drops.
 * @param {(state: any) => void} listener State handler.
 */
export function onState(listener) {
  stateListeners.add(listener);
}

/** @param {object} payload Message object to transmit. */
export function sendPanel(payload) {
  socket?.send(payload);
}

/** Open the shared page socket once; later calls are no-ops. */
export function connectPanel() {
  if (socket) return;
  const opened = window.GlassPad.createSocket("/aircraft/f4e/ws", {
    onOpen: () => {
      updateConnectionUi(false, false, "");
      opened.send({type: "select_channel", channel: "wso"});
    },
    onMessage: (msg) => {
      const data = /** @type {any} */ (msg);
      if (!data || data.type !== "state") return;
      for (const listener of stateListeners) listener(data);
    },
    onClose: () => {
      for (const listener of stateListeners) listener(null);
    },
  });
  socket = opened;
  opened.connect();
}
