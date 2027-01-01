/*
 * DCS GlassPad — C-130J CNI-MU frontend controller.
 * Stamps the single-source-of-truth `#avionics` template into `#cockpit-stage`,
 * connects over WebSocket to the FastAPI backend, renders aligned CNI-MU screen
 * elements, drives bezel annunciators, forwards primitive key/rocker events,
 * and supports direct tap-to-calibrate on unsettled toggle options.
 */

import {mount, mountDefault} from "/static/shared/primitives.js";
import {c130AutopilotPanel} from "./ap_panel.js";

(() => {
  /**
   * Look up a required element and narrow it to ``HTMLElement``.
   * @param {string} selector CSS selector for the required element.
   * @returns {HTMLElement} Matching HTML element.
   * @throws {Error} When the template is missing the element.
   */
  function requiredElement(selector) {
    const el = document.querySelector(selector);
    if (!(el instanceof HTMLElement)) throw new Error("Missing panel element " + selector);
    return el;
  }

  // Stamp the shared cockpit template once so live UI and Panel Studio stay identical.
  const stageEl = requiredElement("#cockpit-stage");
  const templateEl = document.getElementById("avionics");
  if (!(templateEl instanceof HTMLTemplateElement)) {
    throw new Error("Missing #avionics template in index.html");
  }
  stageEl.append(templateEl.content.cloneNode(true));

  const screenEl = requiredElement('[data-gp-id="cni-screen"]');
  const screen = mount(screenEl);
  const cniContentEl = requiredElement("#cni-content");
  const canvas = document.getElementById("live-feed-canvas");
  const liveCanvas = canvas instanceof HTMLCanvasElement ? canvas : null;
  const lskCols = Array.from(document.querySelectorAll(".lsk-col"))
    .filter((el) => el instanceof HTMLElement);
  const lskLists = Array.from(document.querySelectorAll(".lsk-list"))
    .filter((el) => el instanceof HTMLElement);
  // Measured vertical centers of LSK1..LSK6 value rows inside the exported DCS CNI-MU bitmap.
  const LIVE_LSK_FRACS = [0.190, 0.330, 0.471, 0.612, 0.752, 0.892];
  const workspaceEl = requiredElement(".flight-bottom");
  const placeholderEl = requiredElement("#screen-placeholder");
  const connDot = requiredElement("#conn-dot");
  const connLabel = requiredElement("#conn-label");
  const resetPageBtn = requiredElement("#reset-page-btn");
  const reloadPageBtn = document.getElementById("reload-page-btn");
  const seatButtons = Array.from(document.querySelectorAll(".gp-channel-btn"));
  const swapButtons = Array.from(document.querySelectorAll('[data-gp-id="swap-left"], [data-gp-id="swap-right"]'))
    .filter((el) => el instanceof HTMLElement);
  const SWAP_STORAGE_KEY = "cni_panels_swapped";

  /** @type {Map<string, MountedPrimitive>} */
  const lightsByName = new Map();
  for (const el of document.querySelectorAll('[data-gp-type="lamp"][data-gp-id^="led-"]')) {
    if (!(el instanceof HTMLElement) || !el.dataset.gpId) continue;
    lightsByName.set(el.dataset.gpId.slice(4), mount(el));
  }

  let activeSeat = "pilot";
  /** @type {C130State | null} */
  let latestState = null;

  // Live viewport stream state (managed by shared GlassPad.createLiveStream).
  let liveFeedEnabled = false;
  let liveFeedAvailable = false;
  let liveFeedHasFrame = false;
  /** @type {string | null} */
  let lastElementsKey = null;
  let lastLskSyncKey = "";

  const liveStream = window.GlassPad.createLiveStream("/aircraft/c130j/ws/stream", liveCanvas, {
    getChannel: () => activeSeat,
    onStatus: (available) => {
      liveFeedAvailable = available;
      if (!available) liveFeedHasFrame = false;
      updateLiveCanvasVisibility();
    },
    onFrameDrawn: ({ sizeChanged, isFirstFrame }) => {
      liveFeedAvailable = true;
      liveFeedHasFrame = true;
      if (isFirstFrame || sizeChanged) {
        updateLiveCanvasVisibility(sizeChanged);
      }
    },
    onClose: () => {
      liveFeedAvailable = false;
      liveFeedHasFrame = false;
      lastElementsKey = null;
      updateLiveCanvasVisibility(true);
    },
  });

  const controlSocket = window.GlassPad.createSocket("/aircraft/c130j/ws", {
    onOpen: () => {
      updateConnectionUi(true, false, "");
      sendMsg({ type: "select_seat", seat: activeSeat });
    },
    /** @param {C130State} msg Selected seat telemetry. */
    onMessage: (msg) => {
      if (msg.type === "state") {
        renderScreen(msg);
      }
    },
    onClose: () => {
      updateConnectionUi(false, false, "");
    },
  });

  /**
   * Align left/right LSK buttons with either the default CSS Grid layout or the
   * exact vertical centers of LSK1..LSK6 inside the letterboxed live viewport image.
   * @param {boolean} showLive True when the live viewport canvas is displayed.
   * @param {boolean} [force=false] Recompute even if container dimensions match.
   */
  function syncLskAlignment(showLive, force = false) {
    if (!showLive || !liveCanvas || !lskCols.length || !liveCanvas.width || !liveCanvas.height) {
      if (!force && lastLskSyncKey === "vec") return;
      lastLskSyncKey = "vec";
      for (const col of lskCols) col.style.gridTemplateRows = "";
      for (const list of lskLists) list.style.rowGap = "";
      return;
    }

    const boxW = screenEl.clientWidth;
    const boxH = screenEl.clientHeight;
    if (boxW <= 0 || boxH <= 0) return;
    const syncKey = `${boxW}x${boxH}:${liveCanvas.width}x${liveCanvas.height}`;
    if (!force && lastLskSyncKey === syncKey) return;

    const colRect = lskCols[0].getBoundingClientRect();
    const screenRect = screenEl.getBoundingClientRect();
    if (colRect.height <= 0) return;
    lastLskSyncKey = syncKey;

    const scale = Math.min(boxW / liveCanvas.width, boxH / liveCanvas.height);
    const drawH = liveCanvas.height * scale;
    const offsetY = (boxH - drawH) / 2;
    const imgTopInCol = (screenRect.top + screenEl.clientTop - colRect.top) + offsetY;
    const firstCenterPx = imgTopInCol + LIVE_LSK_FRACS[0] * drawH;
    const stepPx = ((LIVE_LSK_FRACS[5] - LIVE_LSK_FRACS[0]) / 5) * drawH;
    const btnH = Math.min(stepPx * 0.78, colRect.height * 0.096);
    const gapPx = Math.max(0, stepPx - btnH);
    const listTopPx = Math.max(0, firstCenterPx - btnH / 2);
    const listH = Math.max(0, 6 * btnH + 5 * gapPx);
    const swapRowTop = Math.max(0, colRect.height * 0.01);
    const swapRowH = Math.min(colRect.height * 0.08, Math.max(0, listTopPx - swapRowTop - 4));
    const gapAboveList = Math.max(0, listTopPx - swapRowTop - swapRowH);
    const templateRows = `${swapRowTop.toFixed(2)}px ${swapRowH.toFixed(2)}px ${gapAboveList.toFixed(2)}px ${listH.toFixed(2)}px 1fr`;

    for (const col of lskCols) col.style.gridTemplateRows = templateRows;
    for (const list of lskLists) list.style.rowGap = `${gapPx.toFixed(2)}px`;
  }

  /**
   * Show the live viewport canvas when streaming, and keep all vector text / "?"
   * toggles completely hidden whenever stream mode is enabled.
   * @param {boolean} [forceLskSync=false] Force LSK geometry recalculation.
   */
  function updateLiveCanvasVisibility(forceLskSync = false) {
    const dcsConnected = Boolean(latestState && latestState.connected);
    const showLive = Boolean(
      liveCanvas && liveFeedEnabled && liveFeedAvailable && liveFeedHasFrame && dcsConnected
    );
    screen.setState({ state: liveFeedEnabled ? "live" : "vector" });
    if (liveCanvas) {
      liveCanvas.classList.toggle("hidden", !showLive);
    }
    resetPageBtn.classList.toggle("hidden", liveFeedEnabled);
    if (liveFeedEnabled) {
      if (showLive) {
        placeholderEl.classList.add("hidden");
      } else {
        placeholderEl.classList.remove("hidden");
        placeholderEl.textContent = dcsConnected ? "WAITING FOR LIVE FEED…" : "WAITING FOR DCS C-130J…";
      }
    } else if (latestState && !(latestState.elements && latestState.elements.length)) {
      placeholderEl.classList.remove("hidden");
      placeholderEl.textContent = dcsConnected ? "NO DISPLAY TEXT" : "WAITING FOR DCS C-130J…";
    }
    syncLskAlignment(showLive, forceLskSync);
  }

  /**
   * Open the binary PNG WebSocket stream if live feed mode is enabled.
   */
  function startLiveStream() {
    if (!liveFeedEnabled) return;
    liveStream.start();
  }

  /**
   * Close the binary PNG stream and immediately fall back to the vector screen.
   */
  function stopLiveStream() {
    liveFeedAvailable = false;
    liveFeedHasFrame = false;
    liveStream.stop();
    updateLiveCanvasVisibility();
  }

  /**
   * Send a JSON message over the active WebSocket connection.
   * @param {object} payload Message object to transmit.
   */
  function sendMsg(payload) {
    controlSocket.send(payload);
  }

  /**
   * Update the top-bar connection indicator badge.
   * @param {boolean} wsOpen Whether the browser-to-server WebSocket is open.
   * @param {boolean} dcsConnected Whether DCS has sent a recent UDP heartbeat.
   * @param {string} aircraft Active aircraft name from DCS.
   */
  function updateConnectionUi(wsOpen, dcsConnected, aircraft) {
    if (!wsOpen) {
      connDot.classList.remove("connected");
      connLabel.textContent = "SERVER OFFLINE";
      return;
    }
    if (dcsConnected) {
      connDot.classList.add("connected");
      connLabel.textContent = aircraft ? aircraft : "DCS LINKED";
    } else {
      connDot.classList.remove("connected");
      connLabel.textContent = "NO DCS DATA";
    }
  }

  /**
   * Update hardware bezel annunciator LEDs and the EXEC key light bar.
   * @param {Record<string, number>} [lights] Map of light names to 0..1 brightness values.
   */
  function updateLights(lights = {}) {
    for (const [name, lamp] of lightsByName) lamp.setState({ lit: lights[name] > 0.2 });
  }

  /**
   * Send a user tap-to-calibrate choice for a toggle option.
   * @param {string} groupId Toggle group identifier on the current page.
   * @param {number} optionIdx Clicked option index.
   * @param {string} guid Live DCS element GUID for the clicked option.
   */
  function calibrateOption(groupId, optionIdx, guid) {
    if (!latestState || !latestState.page_id) return;
    const group = (latestState.toggle_groups || []).find((g) => g.group_id === groupId);
    if (!group) return;

    const options = (group.options || []).map((opt) => ({
      option_idx: opt.option_idx,
      guid: opt.guid,
    }));

    sendMsg({
      type: "calibrate_toggle",
      seat: activeSeat,
      page_id: latestState.page_id,
      group_id: groupId,
      active_option_idx: optionIdx,
      active_guid: guid,
      options,
    });
  }

  /**
   * Translate DCS CNI-MU bitmap font glyph aliases into standard Unicode for display.
   * In cni_font.dds, ASCII caret ("^") is drawn as the degree symbol ("°"),
   * and ASCII "]" (code 93) is drawn as a required-entry box ("▯").
   * Paired brackets such as "[E]" or "[+]" are preserved as literal brackets.
   * @param {string} rawText Raw text string reported by DCS list_indication().
   * @returns {string} Display-ready string with glyph substitutions applied.
   */
  function formatCniDisplayText(rawText) {
    return rawText
      .replace(/\^/g, "°")
      .replace(/(\[[^\[\]]*\])|\]/g, (_match, bracketed) => (bracketed ? bracketed : "\u25AF"));
  }

  /**
   * Render all aligned CNI-MU text elements into `#cni-content`.
   * @param {C130State} state State payload received from the backend WebSocket.
   */
  function renderScreen(state) {
    latestState = state;
    updateConnectionUi(true, Boolean(state.connected), state.aircraft || "");
    updateLights(state.lights);
    c130AutopilotPanel.render(state.ap, Boolean(state.connected));

    const wantsLive = Boolean(state.live_feed);
    if (wantsLive !== liveFeedEnabled) {
      liveFeedEnabled = wantsLive;
      lastElementsKey = null;
      if (liveFeedEnabled) {
        startLiveStream();
      } else {
        stopLiveStream();
      }
    }

    const elements = state.elements || [];

    // Skip creating vector elements completely while stream mode is enabled.
    if (liveFeedEnabled) {
      if (lastElementsKey !== "__live__") {
        cniContentEl.replaceChildren();
        lastElementsKey = "__live__";
      }
      updateLiveCanvasVisibility();
      return;
    }

    if (!elements.length) {
      if (lastElementsKey !== "") {
        cniContentEl.replaceChildren();
        lastElementsKey = "";
      }
      placeholderEl.classList.remove("hidden");
      placeholderEl.textContent = state.connected ? "NO DISPLAY TEXT" : "WAITING FOR DCS C-130J…";
      updateLiveCanvasVisibility();
      return;
    }
    placeholderEl.classList.add("hidden");

    // Skip tearing down and recreating identical CNI-MU text nodes on 20 Hz AP-only updates.
    const nextElementsKey = JSON.stringify(elements);
    if (nextElementsKey === lastElementsKey) {
      updateLiveCanvasVisibility();
      return;
    }
    lastElementsKey = nextElementsKey;

    const fragment = document.createDocumentFragment();
    for (const el of elements) {
      if (!el.text) continue;

      const span = document.createElement("span");
      span.className = "cni-el";
      span.textContent = formatCniDisplayText(el.text);

      // Alignment & typography classes derived from CNI_MU/definitions.lua schema.
      const alignClass = `align-${(el.align || "Left").toLowerCase()}`;
      span.classList.add(alignClass);
      const fontClass =
        el.font === "small0"
          ? "font-small0"
          : el.font === "small"
            ? "font-small"
            : "font-large";
      span.classList.add(fontClass);
      if (el.invert) {
        span.classList.add("inverted");
      }

      // Apply normalized [0..1] screen coordinates.
      span.style.left = `${(el.x * 100).toFixed(3)}%`;
      span.style.top = `${(el.y * 100).toFixed(3)}%`;

      // Non-deterministic toggles stay tappable with an out-of-flow "?".
      // Concretely proven toggles are locked and have no "?".
      const groupId = el.group_id;
      if (groupId) {
        const isUnproven = el.toggle_state === "unproven";
        span.classList.add(isUnproven ? "toggle-unproven" : "toggle-proven");
        if (isUnproven && el.show_q) {
          span.classList.add("toggle-has-q");
          const qSide = el.q_side || (el.x >= 0.5 ? "left" : "right");
          span.classList.add(qSide === "left" ? "toggle-q-left" : "toggle-q-right");
        }
        if (isUnproven && el.user_tapped) {
          span.classList.add("toggle-user-set");
        }
        span.dataset.groupId = groupId;
        span.dataset.optionIdx = String(el.option_idx ?? 0);
        span.dataset.guid = el.guid;

        if (isUnproven) {
          span.addEventListener("pointerdown", (ev) => {
            ev.preventDefault();
            ev.stopPropagation();
            calibrateOption(groupId, Number(el.option_idx ?? 0), el.guid);
          });
        }
      }

      fragment.appendChild(span);
    }

    cniContentEl.replaceChildren(fragment);
    updateLiveCanvasVisibility();
  }

  /**
   * Swap the horizontal placement of the display bank and keypad bank.
   * @param {boolean} swapped True to place keypad on the left and display on the right.
   * @param {boolean} [persist=true] Whether to save the preference to localStorage.
   */
  function setPanelsSwapped(swapped, persist = true) {
    workspaceEl.classList.toggle("swapped", swapped);
    for (const btn of swapButtons) {
      btn.setAttribute("aria-pressed", String(swapped));
    }
    if (persist) {
      try {
        localStorage.setItem(SWAP_STORAGE_KEY, swapped ? "1" : "0");
      } catch (_err) {
        // Ignore storage errors in restricted browsing modes.
      }
    }
    requestAnimationFrame(() => updateLiveCanvasVisibility(true));
  }

  /**
   * Wire all CNI-MU keypad buttons, the BRT flat rocker, and corner swap keys
   * using the shared ``mountDefault`` primitive helper.
   */
  function bindHardwareKeys() {
    for (const el of document.querySelectorAll('[data-gp-type="button"][data-gp-id^="key-"]')) {
      if (!(el instanceof HTMLElement) || !el.dataset.gpId) continue;
      const key = el.dataset.gpId.slice(4);
      mountDefault(el, (pos) => {
        sendMsg({ type: "key", seat: activeSeat, key, action: pos === "down" ? "press" : "release" });
      });
    }

    // Track which half is held so sliding across sends release then press cleanly.
    /** @type {string | null} */
    let heldBrtKey = null;
    mountDefault(requiredElement('[data-gp-id="brt"]'), (side) => {
      if (side === "up" || side === "down") {
        heldBrtKey = side === "up" ? "BRT_UP" : "BRT_DN";
        sendMsg({ type: "key", seat: activeSeat, key: heldBrtKey, action: "press" });
      } else if (heldBrtKey) {
        sendMsg({ type: "key", seat: activeSeat, key: heldBrtKey, action: "release" });
        heldBrtKey = null;
      }
    });

    for (const btn of swapButtons) {
      mountDefault(btn, (pos) => {
        if (pos === "down") {
          setPanelsSwapped(!workspaceEl.classList.contains("swapped"));
        }
      });
    }
  }

  // Seat switcher tabs in the shared top bar.
  for (const btn of seatButtons) {
    btn.addEventListener("click", () => {
      const seat = btn.getAttribute("data-seat");
      if (!seat || seat === activeSeat) return;
      activeSeat = seat;
      seatButtons.forEach((b) => b.classList.toggle("active", b === btn));
      sendMsg({ type: "select_seat", seat });
      liveFeedHasFrame = false;
      lastElementsKey = null;
      updateLiveCanvasVisibility(true);
      liveStream.selectChannel(seat);
    });
  }

  // Reset manual toggle guesses on the active page back to aircraft defaults.
  resetPageBtn.addEventListener("click", () => {
    if (!latestState || !latestState.page_id) return;
    sendMsg({
      type: "reset_calibration",
      seat: activeSeat,
      page_id: latestState.page_id,
    });
  });

  // One-tap full reload for iPadOS Home Screen PWAs that lack a browser refresh button.
  if (reloadPageBtn) {
    reloadPageBtn.addEventListener("click", () => window.location.reload());
  }

  // Restore saved panel orientation before connecting.
  try {
    setPanelsSwapped(localStorage.getItem(SWAP_STORAGE_KEY) === "1", false);
  } catch (_err) {
    setPanelsSwapped(false, false);
  }

  // Keep live LSK button alignment locked to the letterboxed image on resize.
  window.addEventListener("resize", () => updateLiveCanvasVisibility(true));
  if (typeof ResizeObserver === "function") {
    new ResizeObserver(() => updateLiveCanvasVisibility(true)).observe(screenEl);
  }

  c130AutopilotPanel.init({ sendMsg, getSeat: () => activeSeat });
  bindHardwareKeys();
  controlSocket.connect();
})();
