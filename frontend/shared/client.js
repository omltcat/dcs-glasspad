/*
 * DCS GlassPad — Shared browser client utilities for aircraft frontends.
 * Exposes window.GlassPad with reusable WebSocket reconnection, binary live
 * viewport PNG streaming (with backpressure), and pointer-capture button wiring.
 */

const glassPadClient = (() => {
  /**
   * Build a WebSocket URL targeting ``path`` on the current page origin.
   * @param {string} [path="/ws"] WebSocket route path.
   * @returns {string} Absolute ``ws://`` or ``wss://`` URL.
   */
  function getWsUrl(path = "/ws") {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    return `${proto}//${window.location.host}${path}`;
  }

  /**
   * Create an auto-reconnecting JSON WebSocket client.
   * @template {object} Message
   * @param {string} path WebSocket endpoint path (e.g. ``"/aircraft/c130j/ws"``).
   * @param {object} [opts] Lifecycle callbacks.
   * @param {() => void} [opts.onOpen] Fired after the connection opens.
   * @param {(msg: Message) => void} [opts.onMessage] Fired for each decoded JSON object.
   * @param {() => void} [opts.onClose] Fired whenever the socket closes.
   * @param {number} [opts.reconnectMs=1500] Delay before reconnecting after drop.
   * @returns {{ connect: () => void, send: (payload: object) => void, close: () => void, isOpen: () => boolean }}
   */
  function createSocket(path, opts = {}) {
    const reconnectMs = opts.reconnectMs ?? 1500;
    /** @type {WebSocket | null} */
    let ws = null;
    /** @type {number | null} */
    let timer = null;
    let closedByCaller = false;

    function connect() {
      if (timer) {
        clearTimeout(timer);
        timer = null;
      }
      closedByCaller = false;
      const sock = new WebSocket(getWsUrl(path));
      ws = sock;

      sock.addEventListener("open", () => {
        if (ws !== sock) return;
        if (typeof opts.onOpen === "function") opts.onOpen();
      });

      sock.addEventListener("message", (event) => {
        if (ws !== sock) return;
        try {
          const msg = JSON.parse(event.data);
          if (typeof opts.onMessage === "function") opts.onMessage(msg);
        } catch (_err) {
          // Ignore malformed JSON frames.
        }
      });

      sock.addEventListener("close", () => {
        if (ws !== sock) return;
        ws = null;
        if (typeof opts.onClose === "function") opts.onClose();
        if (!closedByCaller) {
          timer = setTimeout(connect, reconnectMs);
        }
      });

      sock.addEventListener("error", () => {
        if (ws === sock) sock.close();
      });
    }

    /** @param {object} payload JSON command sent when connected. */
    function send(payload) {
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify(payload));
      }
    }

    function close() {
      closedByCaller = true;
      if (timer) {
        clearTimeout(timer);
        timer = null;
      }
      if (ws) {
        const sock = ws;
        ws = null;
        sock.close();
      }
    }

    function isOpen() {
      return Boolean(ws && ws.readyState === WebSocket.OPEN);
    }

    return { connect, send, close, isOpen };
  }

  /**
   * Create a binary PNG live viewport stream controller bound to a canvas.
   * Uses frame backpressure so slower tablets always display the latest frame.
   * @param {string} path WebSocket stream path (e.g. ``"/aircraft/c130j/ws/stream"``).
   * @param {HTMLCanvasElement|null} canvasEl Target 2D canvas element.
   * @param {object} [opts] Stream callbacks and options.
   * @param {() => string} [opts.getChannel] Returns the active channel/seat name.
   * @param {(available: boolean, msg: object) => void} [opts.onStatus] Fired on server status updates.
   * @param {(info: { sizeChanged: boolean, isFirstFrame: boolean }) => void} [opts.onFrameDrawn] Fired after drawing a frame.
   * @param {() => void} [opts.onClose] Fired when the stream closes.
   * @param {number} [opts.reconnectMs=1500] Reconnect delay while enabled.
   */
  function createLiveStream(path, canvasEl, opts = {}) {
    const ctx = canvasEl ? canvasEl.getContext("2d") : null;
    const reconnectMs = opts.reconnectMs ?? 1500;
    let enabled = false;
    /** @type {WebSocket | null} */
    let ws = null;
    /** @type {number | null} */
    let reconnectTimer = null;
    let decoding = false;
    /** @type {Blob | null} */
    let pendingBlob = null;
    let hasFrame = false;

    /** @param {Blob} blob Next image received from the viewport stream. */
    async function decodeAndDraw(blob) {
      if (!canvasEl || !ctx) return;
      if (decoding) {
        pendingBlob = blob;
        return;
      }
      decoding = true;
      try {
        let drawn = false;
        let sizeChanged = false;
        const isFirstFrame = !hasFrame;

        if (typeof createImageBitmap === "function") {
          const bmp = await createImageBitmap(blob);
          try {
            if (canvasEl.width !== bmp.width || canvasEl.height !== bmp.height) {
              canvasEl.width = bmp.width;
              canvasEl.height = bmp.height;
              sizeChanged = true;
            }
            // Resizing a canvas resets 2D context state, so re-disable smoothing here.
            ctx.imageSmoothingEnabled = false;
            ctx.drawImage(bmp, 0, 0);
            drawn = true;
          } finally {
            bmp.close();
          }
        } else {
          const url = URL.createObjectURL(blob);
          try {
            const img = new Image();
            await new Promise((resolve, reject) => {
              img.onload = resolve;
              img.onerror = reject;
              img.src = url;
            });
            if (canvasEl.width !== img.naturalWidth || canvasEl.height !== img.naturalHeight) {
              canvasEl.width = img.naturalWidth;
              canvasEl.height = img.naturalHeight;
              sizeChanged = true;
            }
            ctx.imageSmoothingEnabled = false;
            ctx.drawImage(img, 0, 0);
            drawn = true;
          } finally {
            URL.revokeObjectURL(url);
          }
        }

        if (drawn && enabled) {
          hasFrame = true;
          if (typeof opts.onFrameDrawn === "function") {
            opts.onFrameDrawn({ sizeChanged, isFirstFrame });
          }
        }
      } catch (_err) {
        // Ignore corrupt/interrupted frames; the next frame recovers cleanly.
      } finally {
        decoding = false;
        if (pendingBlob && enabled) {
          const next = pendingBlob;
          pendingBlob = null;
          decodeAndDraw(next);
        } else {
          pendingBlob = null;
        }
      }
    }

    function start() {
      enabled = true;
      if (reconnectTimer) {
        clearTimeout(reconnectTimer);
        reconnectTimer = null;
      }
      if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
        return;
      }

      const sock = new WebSocket(getWsUrl(path));
      sock.binaryType = "blob";
      ws = sock;

      sock.addEventListener("open", () => {
        if (ws !== sock) return;
        const ch = typeof opts.getChannel === "function" ? opts.getChannel() : "";
        if (ch) {
          sock.send(JSON.stringify({ type: "select_channel", channel: ch }));
        }
      });

      sock.addEventListener("message", (event) => {
        if (ws !== sock) return;
        if (typeof event.data === "string") {
          try {
            const msg = JSON.parse(event.data);
            if (msg.type === "stream_status") {
              if (!msg.available) hasFrame = false;
              if (typeof opts.onStatus === "function") {
                opts.onStatus(Boolean(msg.available), msg);
              }
            }
          } catch (_err) {
            // Ignore malformed status packets.
          }
        } else if (event.data instanceof Blob) {
          decodeAndDraw(event.data);
        }
      });

      sock.addEventListener("close", () => {
        if (ws !== sock) return;
        ws = null;
        hasFrame = false;
        pendingBlob = null;
        if (typeof opts.onClose === "function") opts.onClose();
        if (enabled) {
          reconnectTimer = setTimeout(start, reconnectMs);
        }
      });

      sock.addEventListener("error", () => {
        if (ws === sock) sock.close();
      });
    }

    function stop() {
      enabled = false;
      if (reconnectTimer) {
        clearTimeout(reconnectTimer);
        reconnectTimer = null;
      }
      pendingBlob = null;
      hasFrame = false;
      if (ws) {
        const sock = ws;
        ws = null;
        sock.close();
      }
    }

    /** @param {string} channel Viewport requested from the server. */
    function selectChannel(channel) {
      hasFrame = false;
      pendingBlob = null;
      if (ws && ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ type: "select_channel", channel }));
      }
    }

    return { start, stop, selectChannel };
  }

  /**
   * Wire momentary press/release handlers with pointer capture so sliding a
   * finger off a button still emits a clean release event.
   * @param {Iterable<HTMLElement>} elements Button elements to bind.
   * @param {(btn: HTMLElement, action: "press"|"release") => void} onAction Press/release callback.
   */
  function bindMomentaryButtons(elements, onAction) {
    for (const btn of elements) {
      let isDown = false;

      /** @param {PointerEvent} ev Pointer that ended the contact. */
      const release = (ev) => {
        if (!isDown) return;
        isDown = false;
        btn.classList.remove("pressed");
        if (ev && btn.hasPointerCapture && btn.hasPointerCapture(ev.pointerId)) {
          btn.releasePointerCapture(ev.pointerId);
        }
        onAction(btn, "release");
      };

      btn.addEventListener("pointerdown", (ev) => {
        ev.preventDefault();
        if (isDown) return;
        isDown = true;
        btn.classList.add("pressed");
        if (btn.setPointerCapture) {
          btn.setPointerCapture(ev.pointerId);
        }
        onAction(btn, "press");
      });

      btn.addEventListener("pointerup", release);
      btn.addEventListener("pointercancel", release);
      btn.addEventListener("lostpointercapture", release);
    }
  }

  /**
   * Reload the current page with a fresh timestamp query parameter so stubborn
   * tablet Home Screen PWAs bypass stale HTML caches while keeping all other
   * query parameters intact.
   */
  function reloadPage() {
    const url = new URL(window.location.href);
    url.searchParams.set("_r", String(Date.now()));
    window.location.replace(url.toString());
  }

  /**
   * Insert the shared circular-arrow reload button into ``target`` or the page's
   * default top-right slot. Safe to call multiple times; skips iframes and pages
   * opting out with ``data-gp-no-reload`` on ``<body>``.
   * @param {HTMLElement} [target] Optional explicit container element.
   * @returns {HTMLButtonElement | null} Existing or newly mounted button, or null if skipped.
   */
  function mountReloadButton(target) {
    if (!target) {
      let isTop = true;
      try {
        isTop = window === window.top;
      } catch (_err) {
        isTop = false;
      }
      if (!isTop || document.body?.hasAttribute("data-gp-no-reload")) return null;
    }

    const existing = document.querySelector("button[data-gp-reload]");
    if (existing instanceof HTMLButtonElement) return existing;

    /** @type {HTMLElement | null} */
    let host = target ?? null;
    let floating = false;
    if (!host) {
      const slot = document.querySelector("[data-gp-reload-slot]");
      if (slot instanceof HTMLElement) {
        host = slot;
      } else {
        const topbar = document.querySelector(".gp-topbar");
        if (topbar instanceof HTMLElement) {
          const actions = topbar.querySelector(":scope > .gp-top-actions");
          if (actions instanceof HTMLElement) {
            host = actions;
          } else {
            const created = document.createElement("div");
            created.className = "gp-top-actions";
            topbar.append(created);
            host = created;
          }
        } else {
          const shell = document.querySelector(".gp-shell");
          if (shell instanceof HTMLElement) {
            host = shell;
            floating = true;
          }
        }
      }
    }
    if (!host) return null;

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = floating
      ? "gp-util-btn gp-icon-btn gp-reload-floating"
      : "gp-util-btn gp-icon-btn";
    btn.setAttribute("data-gp-reload", "");
    btn.title = "Reload page";
    btn.setAttribute("aria-label", "Reload page");

    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 16 16");
    svg.setAttribute("width", "14");
    svg.setAttribute("height", "14");
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "1.6");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    svg.setAttribute("aria-hidden", "true");

    const arc = document.createElementNS(ns, "path");
    arc.setAttribute("d", "M13.5 8a5.5 5.5 0 1 1-1.6-3.9");
    const tip = document.createElementNS(ns, "path");
    tip.setAttribute("d", "M13.5 2.5v3h-3");
    svg.append(arc, tip);

    btn.append(svg);
    btn.addEventListener("click", () => reloadPage());
    host.append(btn);
    return btn;
  }

  // Strip any cache-busting reload parameter so bookmarked/shared URLs stay clean.
  try {
    const cleanUrl = new URL(window.location.href);
    if (cleanUrl.searchParams.has("_r")) {
      cleanUrl.searchParams.delete("_r");
      window.history.replaceState(null, "", `${cleanUrl.pathname}${cleanUrl.search}${cleanUrl.hash}`);
    }
  } catch (_err) {
    // Ignore history API restrictions in non-HTTP contexts.
  }

  return {
    getWsUrl,
    createSocket,
    createLiveStream,
    bindMomentaryButtons,
    reloadPage,
    mountReloadButton,
  };
})();
window.GlassPad = glassPadClient;

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", () => {
    glassPadClient.mountReloadButton();
  }, { once: true });
} else {
  glassPadClient.mountReloadButton();
}
