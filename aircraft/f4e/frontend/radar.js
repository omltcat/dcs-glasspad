/*
 * DCS GlassPad — F-4E Phantom II (WSO) radar console.
 *
 * Touch-first front end for the AN/APQ-120 radar controls on the WSO station,
 * fed by the same telemetry as the navigation and weapons panels
 * (aircraft/f4e/module.py, radar device 52):
 *  - Radar Set Control Panel: POWER / RANGE / MODE / DISPLAY / ASPECT /
 *    MAN Vc rotary selectors, POL / MANEUVER / SCAN / TRACK / PULSE switches
 *    and the RCVR GAIN FINE / COARSE knobs;
 *  - Control Monitor Panel: 16-position METER SELECTOR, monitor meter, TEST
 *    knob, METER (VOLT / SIGNALS), VC and STAB switches;
 *  - DSCG: the tube picture itself is the real DCS render target of the
 *    rear-seat DSCG, captured directly from DX11 by the ReShade add-on and
 *    streamed by the server as square PNG frames into the #dscg-live canvas.
 *    Until a live frame arrives (or with the feed switched off) the tube
 *    shows one line of placeholder text instead of any drawing, plus
 *    GRID / SCALE / CONTR / RNG / OFS / BRT knobs, the DSCG MODE knob and
 *    the HOJ (H) / TRACK (T) lamps;
 *  - Antenna Hand Control: spring-loaded slew stick, elevation thumbwheel,
 *    two-stage trigger, Challenge and Air-to-Air (exit CAGE) buttons.
 *
 * The real APQ-120 radar video is generated inside the DCS radar device and
 * drawn into the WSO DSCG render target.  The server's ReShade capture reads
 * that target and streams it to the browser (live mode, labelled LIVE); when
 * the feed is unavailable the tube shows a one-line placeholder sentence.
 *
 * Every action sends one WebSocket message (f4e_radar_sel / f4e_radar_axis /
 * f4e_radar_hold / f4e_radar_slew); telemetry then confirms the controls.  A
 * local gesture always wins over in-flight echoes: DCS reports knob positions
 * a few frames behind the last command, so without that grace window a dial
 * would flick back to the previous detent and jump forward again.
 */

(() => {
  "use strict";

  /**
   * Detent legends, mirrored from _verify/gen_f4e_standard.py (RADAR_OPTS).
   * @type {Record<string, string[]>}
   */
  const OPTS = {
    power: ["OFF", "TEST", "STBY", "OPR", "EMER"],
    range: ["5", "10", "25", "50", "100", "200"],
    mode: ["BST", "RDR", "MAP", "AIR-GND", "BEACON", "TV"],
    display: ["VI", "B-NAR", "B-WIDE", "PPI-WIDE", "PPI-NAR"],
    aspect: ["TAIL", "AFT", "FWD", "NOSE", "WIDE"],
    screen_mode: ["OFF", "STBY", "DSCG TEST", "RDR BIT", "RDR", "TV"],
    pulse: ["LONG", "AUTO", "SHORT"],
    track: ["AOJ OUT", "AUTO", "MANUAL"],
    polar: ["CIR 2", "LIN", "CIR 1"],
    stab: ["DRIFT OUT", "NOR", "STAB OUT"],
    maneuver: ["LOW G", "HIGH G"],
    scan: ["2 BAR", "1 BAR"],
    vc: ["900", "2700"],
    meter_switch: ["VOLT", "SIGNALS"],
    man_vc: ["0", "100", "200", "300", "400", "500", "600", "700", "800", "900", "-200", "-100"],
    meter_selector: [
      "OFF", "RX1", "RX2", "RX3", "RX4", "EX1", "EX2", "MAG",
      "KLY", "TP1", "TP2", "LOB", "LIN", "CIR", "CIR 1", "CIR 2",
    ],
    test: ["0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "DOT BAL", "TEST"],
  };

  /** Selector names read from `state.radar.sel`. @type {string[]} */
  const SEL_NAMES = [
    "power", "mode", "range", "display", "aspect", "screen_mode",
    "pulse", "track", "polar", "stab", "maneuver", "scan", "vc",
    "meter_switch", "man_vc", "meter_selector", "test",
  ];

  /** Axis knob names read from `state.radar.axes`. @type {string[]} */
  const AXIS_NAMES = [
    "grid", "scale", "contrast", "cursor_rng", "brightness", "cursor_ofs",
    "gain_fine", "gain_coarse",
  ];

  /** Range detents in nm (matches OPTS.range). @type {number[]} */
  const RANGE_NM = [5, 10, 25, 50, 100, 200];

  /* ------------------------------------------------------------------ */
  /* DOM helpers                                                         */
  /* ------------------------------------------------------------------ */
  /**
   * @param {string} selector CSS selector.
   * @param {ParentNode} [root] Search root.
   * @returns {HTMLElement} Matching element.
   * @throws {Error} When the element is missing.
   */
  function requiredEl(selector, root = document) {
    const el = root.querySelector(selector);
    if (!(el instanceof Element)) throw new Error("Missing element " + selector);
    return /** @type {HTMLElement} */ (el);
  }

  /**
   * @param {string} selector CSS selector.
   * @param {ParentNode} [root] Search root.
   * @returns {HTMLElement[]} All matching HTML elements.
   */
  function allEls(selector, root = document) {
    /** @type {HTMLElement[]} */
    const out = [];
    for (const el of Array.from(root.querySelectorAll(selector))) {
      if (el instanceof HTMLElement) out.push(el);
    }
    return out;
  }

  /**
   * Clamp a number into a closed interval.
   * @param {number} v Value.
   * @param {number} lo Lower bound.
   * @param {number} hi Upper bound.
   * @returns {number} Clamped value.
   */
  function clamp(v, lo, hi) {
    return Math.max(lo, Math.min(hi, v));
  }

  /**
   * Current panel em size in CSS pixels (1 em = one board unit of the
   * radar/display/hand-control cells, which share the 45.73 x 30 grid).
   * @returns {number} Font size in px.
   */
  function boardEm() {
    const ref = document.querySelector("#radar-panel, #hcu-panel, #dscg-panel, #monitor-panel");
    const px = ref instanceof HTMLElement ? parseFloat(getComputedStyle(ref).fontSize) : NaN;
    return px || 9;
  }

  const pageEl = requiredEl(".page");
  const connDot = requiredEl("#conn-dot");
  const connLabel = requiredEl("#conn-label");
  const screenEl = requiredEl("#dscg-screen");
  const dscgNote = requiredEl("#dscg-note");
  /** @type {HTMLCanvasElement | null} Live DSCG frame canvas (ReShade capture). */
  const dscgLive = document.querySelector("#dscg-live");
  /** @type {HTMLCanvasElement | null} Live RWR symbol-layer canvas (ReShade). */
  const rwrLive = document.querySelector("#rwr-live");
  const rwrScreen = requiredEl("#rwr-screen");
  const rwrNote = requiredEl("#rwr-note");
  const dscgRange = requiredEl("#dscg-range");
  const dscgCursor = requiredEl("#dscg-cursor");
  const dscgAcq = requiredEl("#dscg-acq");
  const dscgTrack = requiredEl("#dscg-track");
  const dscgRangeCur = requiredEl("#dscg-rangecur");
  const dscgBsweep = requiredEl("#dscg-bsweep");
  const dscgHorizon = requiredEl("#dscg-horizon");
  const dscgHorizonL = requiredEl("#dscg-horizon-l");
  const dscgHorizonR = requiredEl("#dscg-horizon-r");
  const dscgElStrobe = requiredEl("#dscg-elstrobe");
  /** @type {SVGGElement | null} Control Monitor needle (panel optional). */
  const monitorNeedle = document.querySelector("#monitor-needle");
  const hcuPad = requiredEl("#hcu-pad");
  const hcuStick = requiredEl(".hcu-stick", hcuPad);

  /** @type {Record<string, HTMLElement>} */
  const lampEls = {};
  for (const el of allEls("[data-lamp]")) {
    const name = el.dataset.lamp;
    if (name && !lampEls[name]) lampEls[name] = el;
  }

  /* ------------------------------------------------------------------ */
  /* State cache                                                         */
  /* ------------------------------------------------------------------ */
  /** @type {Record<string, number>} */
  const selIndex = {};
  /** @type {Record<string, number>} */
  const axisValue = {};
  /** @type {Record<string, boolean>} */
  const axisDragging = {};
  let connectedNow = false;
  let liveFeedWanted = false;
  let liveFrameShown = false;

  /* ------------------------------------------------------------------ */
  /* Live DSCG feed (ReShade DX11 capture of the WSO render target)      */
  /* ------------------------------------------------------------------ */
  /**
   * Switch the DSCG between the live DCS picture and the placeholder tube.
   * @param {boolean} on True once a live viewport frame has been drawn.
   */
  function setLiveFrame(on) {
    if (on === liveFrameShown) return;
    liveFrameShown = on;
    screenEl.dataset.live = on ? "1" : "0";
    dscgNote.textContent = on ? "LIVE" : "NO SIGNAL";
  }

  const dscgStream =
    dscgLive instanceof HTMLCanvasElement
      ? window.GlassPad.createLiveStream("/aircraft/f4e/ws/stream", dscgLive, {
          getChannel: () => "wso",
          onStatus: (available) => {
            if (!available) setLiveFrame(false);
          },
          onFrameDrawn: () => setLiveFrame(true),
          onClose: () => setLiveFrame(false),
        })
      : null;

  /* ------------------------------------------------------------------ */
  /* Live RWR scope (AN/ALR-46 symbol layer over the drawn dial face)   */
  /* ------------------------------------------------------------------ */
  let rwrFrameShown = false;

  /**
   * Mark the RWR scope as fed by the live cockpit texture or not.
   * @param {boolean} on True once a live RWR frame has been drawn.
   */
  function setRwrFrame(on) {
    if (on === rwrFrameShown) return;
    rwrFrameShown = on;
    if (rwrScreen) rwrScreen.dataset.live = on ? "1" : "0";
    if (rwrNote) {
      rwrNote.textContent = on ? "LIVE" : "NO SIGNAL";
      rwrNote.classList.toggle("on", on);
    }
  }

  const rwrStream =
    rwrLive instanceof HTMLCanvasElement
      ? window.GlassPad.createLiveStream("/aircraft/f4e/ws/stream", rwrLive, {
          getChannel: () => "rwr",
          onStatus: (available) => {
            if (!available) setRwrFrame(false);
          },
          onFrameDrawn: () => setRwrFrame(true),
          onClose: () => setRwrFrame(false),
        })
      : null;

  /**
   * Enable or stop the viewport streams to match the server's live_feed flag.
   * @param {boolean} wanted Whether the server offers the live feed.
   */
  function setLiveFeedWanted(wanted) {
    if (wanted === liveFeedWanted) return;
    liveFeedWanted = wanted;
    if (wanted) {
      dscgStream?.start();
      rwrStream?.start();
    } else {
      dscgStream?.stop();
      rwrStream?.stop();
      setLiveFrame(false);
      setRwrFrame(false);
    }
  }

  /* ------------------------------------------------------------------ */
  /* Removable CRT hood ("皮套")                                          */
  /* ------------------------------------------------------------------ */
  /* Click the bezel frame to take the hood off the tube; click the bare
     picture to put it back.  The choice is remembered across reloads. */
  const dscgBezel = document.querySelector(".dscg-bezel");
  const HOOD_KEY = "glasspad.f4e.dscg.hood";
  /**
   * Take the hood off or put it back on.
   * @param {boolean} off True to remove the hood.
   */
  function applyHood(off) {
    if (!(dscgBezel instanceof HTMLElement)) return;
    dscgBezel.classList.toggle("off", off);
    dscgBezel.dataset.hood = off ? "off" : "on";
    dscgBezel.setAttribute("aria-pressed", off ? "true" : "false");
    dscgBezel.title = off ? "点击画面装回外罩" : "点击外框取下外罩";
    try {
      localStorage.setItem(HOOD_KEY, off ? "off" : "on");
    } catch (err) {
      /* storage disabled: hood state just won't persist */
    }
  }
  if (dscgBezel instanceof HTMLElement) {
    dscgBezel.setAttribute("role", "button");
    dscgBezel.setAttribute("aria-label", "取下或装回 DSCG 外罩");
    dscgBezel.tabIndex = 0;
    let hoodOff = false;
    try {
      hoodOff = localStorage.getItem(HOOD_KEY) === "off";
    } catch (err) {
      hoodOff = false;
    }
    applyHood(hoodOff);
    dscgBezel.addEventListener("click", (ev) => {
      const off = dscgBezel.classList.contains("off");
      // With the hood on, only the frame itself (not the picture) takes it off.
      if (!off && ev.target !== dscgBezel) return;
      applyHood(!off);
    });
    dscgBezel.addEventListener("keydown", (ev) => {
      if (ev.key !== "Enter" && ev.key !== " ") return;
      ev.preventDefault();
      applyHood(!dscgBezel.classList.contains("off"));
    });
  }

  /* ------------------------------------------------------------------ */
  /* Selectors (rotary knob and lever)                                   */
  /* ------------------------------------------------------------------ */
  /**
   * @typedef {Object} SelectorCtl
   * @property {string} name Detent table name.
   * @property {HTMLElement} root Control box.
   * @property {HTMLElement} handle Dial or lever button.
   * @property {HTMLElement | null} value Value readout (rotary knobs only).
   * @property {HTMLElement[]} optEls Printed detent spans (lever switches).
   * @property {number} count Number of detents.
   * @property {number} index Currently displayed detent.
   * @property {boolean} lever True for the sliding lever switches.
   * @property {boolean} drag True while a pointer gesture owns the control.
   * @property {number | null} pending Detent sent but not yet echoed back.
   * @property {number} pendingUntil Local deadline of that optimistic value.
   */

  /** @type {SelectorCtl[]} */
  const selectors = [];

  /**
   * How long an optimistic selector value wins over stale telemetry (ms).
   * DCS echoes a knob move ~60-120 ms after the command; a gesture can send
   * several detents in that window, so the last command is held until either
   * the echo catches up or the command is presumed lost.
   */
  const ECHO_GRACE_MS = 900;
  /** @type {Record<string, SelectorCtl>} */
  const selectorByName = {};

  /**
   * Paint one selector detent.
   * @param {SelectorCtl} ctl Control record.
   * @param {number} index Detent index.
   */
  function paintSelector(ctl, index) {
    const i = clamp(Math.trunc(index), 0, ctl.count - 1);
    ctl.index = i;
    const opts = OPTS[ctl.name];
    const label = opts[i];
    if (ctl.value) ctl.value.textContent = label;
    if (ctl.lever) {
      ctl.handle.style.setProperty("--pct", String(ctl.count > 1 ? i / (ctl.count - 1) : 0));
      // Shared switch primitive contract: switch.css draws the shaft layer
      // whose data-gp-position matches the root's data-gp-state.
      ctl.handle.dataset.gpState = i === 0 ? "up" : i === ctl.count - 1 ? "down" : "center";
      for (const opt of ctl.optEls) opt.classList.toggle("on", opt.dataset.i === String(i));
    } else {
      const deg = ctl.count > 1 ? -135 + (270 * i) / (ctl.count - 1) : 0;
      ctl.handle.style.setProperty("--rot", deg.toFixed(1) + "deg");
    }
    ctl.handle.setAttribute("aria-valuenow", String(i));
    ctl.handle.setAttribute("aria-valuetext", label);
  }

  /**
   * Send a selector detent and show it immediately.
   * @param {SelectorCtl} ctl Control record.
   * @param {number} index Requested detent.
   */
  function setSelector(ctl, index) {
    const i = clamp(Math.trunc(index), 0, ctl.count - 1);
    if (i === ctl.index) return;
    paintSelector(ctl, i);
    markPending(ctl, i);
    sendMsg({type: "f4e_radar_sel", control: ctl.name, index: i});
  }

  /**
   * Remember the detent a command asked for so stale telemetry cannot
   * overwrite it while the command is still travelling to DCS.
   * @param {SelectorCtl} ctl Control record.
   * @param {number} index Detent index just requested.
   */
  function markPending(ctl, index) {
    ctl.pending = index;
    ctl.pendingUntil = performance.now() + ECHO_GRACE_MS;
  }

  /** Mount every `[data-rsel]` control (rotary selectors and lever switches). */
  function mountSelectors() {
    for (const root of allEls("[data-rsel]")) {
      const name = root.dataset.rsel;
      if (!name || !(name in OPTS)) continue;
      const opts = OPTS[name];
      const dial = root.querySelector(".rsel-dial");
      const lever = root.querySelector(".rsw-lever");
      const handle = dial instanceof HTMLButtonElement ? dial : lever instanceof HTMLButtonElement ? lever : null;
      if (!handle) continue;
      const value = dial ? requiredEl(".rsel-val", root) : null;
      /** @type {SelectorCtl} */
      const ctl = {
        name,
        root,
        handle,
        value,
        optEls: lever ? allEls("[data-i]", root) : [],
        count: opts.length,
        index: 0,
        lever: Boolean(lever),
        drag: false,
        pending: null,
        pendingUntil: 0,
      };
      selectors.push(ctl);
      selectorByName[name] = ctl;
      paintSelector(ctl, 0);

      /** @type {number | null} */
      let downId = null;
      let downButton = 0;
      let startX = 0;
      let startY = 0;
      let dragged = false;
      /** Lever only: the first qualifying swipe is the whole gesture. */
      let resolved = false;

      handle.addEventListener("pointerdown", (ev) => {
        if (ctl.lever ? ev.button !== 0 && ev.button !== 2 : ev.button !== 0) return;
        ev.preventDefault();
        downId = ev.pointerId;
        downButton = ev.button;
        startX = ev.clientX;
        startY = ev.clientY;
        dragged = false;
        resolved = false;
        ctl.drag = true;
        handle.setPointerCapture(ev.pointerId);
        root.classList.add("dragging");
      });
      handle.addEventListener("pointermove", (ev) => {
        if (downId !== ev.pointerId) return;
        // One swipe moves exactly one detent, for levers AND rotary selectors:
        // the direction of the first qualifying vertical movement (0.75rem,
        // same threshold as the shared switch gesture) picks it.  Levers print
        // their detents top to bottom (up = previous); rotary knobs number them
        // clockwise starting at the bottom-left stop (up = next).  Later motion
        // in the same swipe, even reversed, adds nothing.
        if (resolved) return;
        const dy = startY - ev.clientY;
        const dx = ev.clientX - startX;
        const swipePx = 0.75 * parseFloat(getComputedStyle(document.documentElement).fontSize);
        if (Math.abs(dy) < swipePx || Math.abs(dy) <= Math.abs(dx)) return;
        resolved = true;
        dragged = true;
        const step = ctl.lever ? -1 : 1;
        const next = clamp(ctl.index + (dy > 0 ? step : -step), 0, ctl.count - 1);
        if (next !== ctl.index) {
          paintSelector(ctl, next);
          markPending(ctl, next);
          sendMsg({type: "f4e_radar_sel", control: ctl.name, index: next});
        }
      });
      /** @param {PointerEvent} ev Pointer event. */
      const finish = (ev) => {
        if (downId !== ev.pointerId) return;
        downId = null;
        ctl.drag = false;
        root.classList.remove("dragging");
        if (handle.hasPointerCapture(ev.pointerId)) handle.releasePointerCapture(ev.pointerId);
        if (dragged || ev.type === "pointercancel") return;
        if (ctl.lever) {
          // A click without a swipe: right button selects the detent above,
          // left button the detent below (matches the shared switch gesture).
          setSelector(ctl, ctl.index + (downButton === 2 ? -1 : 1));
        } else {
          setSelector(ctl, (ctl.index + 1) % ctl.count);
        }
      };
      handle.addEventListener("pointerup", finish);
      handle.addEventListener("pointercancel", finish);

      root.addEventListener("wheel", (ev) => {
        ev.preventDefault();
        // Levers print their detents top to bottom, so scrolling up selects up.
        const step = ctl.lever ? (ev.deltaY < 0 ? -1 : 1) : (ev.deltaY < 0 ? 1 : -1);
        setSelector(ctl, ctl.index + step);
      }, {passive: false});

      handle.addEventListener("keydown", (ev) => {
        // Levers list detents top to bottom: Up/Left move up, Down/Right move down.
        if (ev.key === "ArrowUp") {
          ev.preventDefault();
          setSelector(ctl, ctl.index + (ctl.lever ? -1 : 1));
        } else if (ev.key === "ArrowDown") {
          ev.preventDefault();
          setSelector(ctl, ctl.index + (ctl.lever ? 1 : -1));
        } else if (ev.key === "ArrowRight") {
          ev.preventDefault();
          setSelector(ctl, ctl.index + 1);
        } else if (ev.key === "ArrowLeft") {
          ev.preventDefault();
          setSelector(ctl, ctl.index - 1);
        } else if (ev.key === "Home") {
          ev.preventDefault();
          setSelector(ctl, 0);
        } else if (ev.key === "End") {
          ev.preventDefault();
          setSelector(ctl, ctl.count - 1);
        } else if (ev.key === " " || ev.key === "Enter") {
          ev.preventDefault();
          setSelector(ctl, (ctl.index + 1) % ctl.count);
        }
      });

      root.addEventListener("contextmenu", (ev) => ev.preventDefault());
    }
  }

  /* ------------------------------------------------------------------ */
  /* Continuous axis knobs (0..1)                                        */
  /* ------------------------------------------------------------------ */
  /**
   * @typedef {Object} AxisCtl
   * @property {string} name Axis name in `state.radar.axes`.
   * @property {HTMLButtonElement} dial Knob button.
   * @property {number} value Displayed value 0..1.
   */

  /** @type {AxisCtl[]} */
  const axisCtls = [];
  /** @type {Record<string, AxisCtl>} */
  const axisByName = {};

  /**
   * Paint one axis knob.
   * @param {AxisCtl} ctl Control record.
   * @param {number} value Value 0..1.
   */
  function paintAxis(ctl, value) {
    const v = clamp(value, 0, 1);
    ctl.value = v;
    const deg = -135 + 270 * v;
    ctl.dial.style.setProperty("--rot", deg.toFixed(1) + "deg");
    ctl.dial.setAttribute("aria-valuenow", String(Math.round(v * 100)));
  }

  /**
   * Send an axis value (skipped while the knob is being dragged).
   * @param {AxisCtl} ctl Control record.
   * @param {number} value Value 0..1.
   */
  function setAxis(ctl, value) {
    const v = Math.round(clamp(value, 0, 1) * 1000) / 1000;
    if (v === ctl.value) return;
    paintAxis(ctl, v);
    sendMsg({type: "f4e_radar_axis", control: ctl.name, value: v});
  }

  /** Mount every `[data-rax]` continuous knob. */
  function mountAxes() {
    for (const dial of allEls("[data-rax]")) {
      if (!(dial instanceof HTMLButtonElement)) continue;
      const name = dial.dataset.rax;
      if (!name || !AXIS_NAMES.includes(name)) continue;
      /** @type {AxisCtl} */
      const ctl = {name, dial, value: 0};
      axisCtls.push(ctl);
      axisByName[name] = ctl;
      axisDragging[name] = false;
      paintAxis(ctl, 0);

      /** @type {number | null} */
      let downId = null;
      let startY = 0;
      let startValue = 0;
      dial.addEventListener("pointerdown", (ev) => {
        if (ev.button !== 0) return;
        ev.preventDefault();
        downId = ev.pointerId;
        startY = ev.clientY;
        startValue = ctl.value;
        axisDragging[name] = true;
        dial.setPointerCapture(ev.pointerId);
        dial.classList.add("dragging");
      });
      dial.addEventListener("pointermove", (ev) => {
        if (downId !== ev.pointerId) return;
        const dy = startY - ev.clientY;
        setAxis(ctl, startValue + dy / (7 * boardEm()));
      });
      /** @param {PointerEvent} ev Pointer event. */
      const finish = (ev) => {
        if (downId !== ev.pointerId) return;
        downId = null;
        axisDragging[name] = false;
        dial.classList.remove("dragging");
        if (dial.hasPointerCapture(ev.pointerId)) dial.releasePointerCapture(ev.pointerId);
      };
      dial.addEventListener("pointerup", finish);
      dial.addEventListener("pointercancel", finish);
      dial.addEventListener("wheel", (ev) => {
        ev.preventDefault();
        setAxis(ctl, ctl.value + (ev.deltaY < 0 ? 0.05 : -0.05));
      }, {passive: false});
      dial.addEventListener("keydown", (ev) => {
        if (ev.key === "ArrowUp" || ev.key === "ArrowRight") {
          ev.preventDefault();
          setAxis(ctl, ctl.value + 0.05);
        } else if (ev.key === "ArrowDown" || ev.key === "ArrowLeft") {
          ev.preventDefault();
          setAxis(ctl, ctl.value - 0.05);
        }
      });
      dial.addEventListener("contextmenu", (ev) => ev.preventDefault());
    }
  }

  /* ------------------------------------------------------------------ */
  /* Momentary hold buttons (trigger, challenge, A/A, elevation)         */
  /* ------------------------------------------------------------------ */
  /**
   * @typedef {Object} HoldCtl
   * @property {string} control Hold control name.
   * @property {number} value Command value while held.
   * @property {HTMLButtonElement} el Button element.
   * @property {boolean} down Whether the button currently holds contact.
   * @property {boolean} latch Whether a long press locks the button down.
   * @property {boolean} latched Whether the lock is currently engaged.
   * @property {number} timer Pending long-press timer handle, or 0.
   */

  /** @type {HoldCtl[]} */
  const holdCtls = [];

  /** Long-press duration (ms) before a latchable hold locks down. */
  const LATCH_MS = 600;

  /** Mount every `[data-hold]` momentary button. */
  function mountHolds() {
    for (const el of allEls("[data-hold]")) {
      if (!(el instanceof HTMLButtonElement)) continue;
      const control = el.dataset.hold;
      if (!control) continue;
      const value = Number(el.dataset.val);
      /** @type {HoldCtl} */
      const ctl = {
        control,
        value: Number.isFinite(value) && value !== 0 ? value : 1,
        el,
        down: false,
        latch: el.dataset.latch !== undefined,
        latched: false,
        timer: 0,
      };
      holdCtls.push(ctl);

      /**
       * Second tap on a latched button: unlock and let the trigger go.
       * Mirrors the physical half-action trigger: the detent stays engaged
       * until the finger presses it again.
       */
      const releaseLatch = () => {
        if (ctl.timer) {
          window.clearTimeout(ctl.timer);
          ctl.timer = 0;
        }
        if (!ctl.latched) return;
        ctl.latched = false;
        ctl.down = false;
        el.classList.remove("latched", "down");
        el.setAttribute("aria-pressed", "false");
        sendMsg({type: "f4e_radar_hold", control: ctl.control, value: 0});
      };

      /** @param {Event} [ev] Triggering event. */
      const press = (ev) => {
        if (ctl.latched) {
          releaseLatch();
          return;
        }
        if (ctl.down) return;
        if (ev instanceof PointerEvent) {
          ev.preventDefault();
          try {
            el.setPointerCapture(ev.pointerId);
          } catch {
            /* Keyboard and synthetic events carry no active pointer. */
          }
        }
        ctl.down = true;
        el.classList.add("down");
        sendMsg({type: "f4e_radar_hold", control: ctl.control, value: ctl.value});
        if (ctl.latch) {
          ctl.timer = window.setTimeout(() => {
            ctl.timer = 0;
            if (!ctl.down) return;
            ctl.latched = true;
            el.classList.add("latched");
            el.setAttribute("aria-pressed", "true");
          }, LATCH_MS);
        }
      };
      /** @param {Event} [ev] Releasing event. */
      const release = (ev) => {
        if (
          ev instanceof PointerEvent &&
          ev.type === "pointerleave" &&
          el.hasPointerCapture(ev.pointerId)
        ) {
          return;
        }
        if (ctl.timer) {
          window.clearTimeout(ctl.timer);
          ctl.timer = 0;
        }
        if (!ctl.down) return;
        ctl.down = false;
        // A latched trigger stays engaged until the next tap releases it.
        if (ctl.latched) return;
        el.classList.remove("down");
        sendMsg({type: "f4e_radar_hold", control: ctl.control, value: 0});
      };
      el.addEventListener("pointerdown", press);
      el.addEventListener("pointerup", release);
      el.addEventListener("pointercancel", release);
      el.addEventListener("pointerleave", release);
      el.addEventListener("keydown", (ev) => {
        if ((ev.key === " " || ev.key === "Enter") && !ev.repeat) {
          ev.preventDefault();
          press();
        }
      });
      el.addEventListener("keyup", (ev) => {
        if (ev.key === " " || ev.key === "Enter") {
          ev.preventDefault();
          release();
        }
      });
      el.addEventListener("contextmenu", (ev) => ev.preventDefault());
    }
  }

  /** Drop every latched hold locally (socket closed, panel going dark). */
  function clearHoldLatches() {
    for (const ctl of holdCtls) {
      if (ctl.timer) {
        window.clearTimeout(ctl.timer);
        ctl.timer = 0;
      }
      ctl.down = false;
      ctl.latched = false;
      ctl.el.classList.remove("down", "latched");
      ctl.el.setAttribute("aria-pressed", "false");
    }
  }

  /* ------------------------------------------------------------------ */
  /* Antenna slew stick                                                  */
  /* ------------------------------------------------------------------ */
  let stickX = 0;
  let stickY = 0;
  let slewDown = false;
  let slewPointer = -1;
  /** Last stick vector sent to DCS: shown on the schematic until echoed. */
  let slewShownX = 0;
  let slewShownY = 0;
  let slewShownUntil = 0;

  /**
   * Update and transmit the stick vector.
   *
   * Both axes travel in ONE message (f4e_radar_slew) so the server applies
   * them to the cockpit stick in the same DCS frame; the schematic cursor is
   * painted from this local vector until telemetry catches up, so the stick
   * never snaps back to a stale deflection mid-gesture.
   * @param {number} x Horizontal -1..1 (right positive).
   * @param {number} y Vertical -1..1 (up positive, matching elevation).
   */
  function setSlew(x, y) {
    const nx = Math.abs(x) < 0.06 ? 0 : Math.round(x * 100) / 100;
    const ny = Math.abs(y) < 0.06 ? 0 : Math.round(y * 100) / 100;
    const travel = 4.4;
    hcuStick.style.setProperty("--sx", String(nx));
    hcuStick.style.setProperty("--sy", String(ny));
    hcuStick.style.transform = `translate(calc(-50% + ${(nx * travel).toFixed(2)}em), calc(-50% - ${(ny * travel).toFixed(2)}em))`;
    if (nx === stickX && ny === stickY) return;
    stickX = nx;
    stickY = ny;
    slewShownX = nx;
    slewShownY = ny;
    slewShownUntil = performance.now() + ECHO_GRACE_MS;
    sendMsg({type: "f4e_radar_slew", x: nx, y: ny});
    hcuPad.classList.toggle("active", nx !== 0 || ny !== 0);
  }

  /** Mount the slew pad pointer + keyboard handling. */
  function mountSlew() {
    /**
     * @param {PointerEvent} ev Pointer event.
     * @returns {{x: number, y: number}} Normalized stick vector.
     */
    const vectorFor = (ev) => {
      const rect = hcuPad.getBoundingClientRect();
      const cx = rect.left + rect.width / 2;
      const cy = rect.top + rect.height / 2;
      const radius = Math.max(1, (rect.width / 2) * 0.62);
      let x = (ev.clientX - cx) / radius;
      let y = (cy - ev.clientY) / radius;
      const len = Math.hypot(x, y);
      if (len > 1) {
        x /= len;
        y /= len;
      }
      return {x, y};
    };
    hcuPad.addEventListener("pointerdown", (ev) => {
      if (ev.button !== 0) return;
      ev.preventDefault();
      slewDown = true;
      slewPointer = ev.pointerId;
      hcuPad.setPointerCapture(ev.pointerId);
      const v = vectorFor(ev);
      setSlew(v.x, v.y);
    });
    hcuPad.addEventListener("pointermove", (ev) => {
      if (!slewDown || ev.pointerId !== slewPointer) return;
      const v = vectorFor(ev);
      setSlew(v.x, v.y);
    });
    /** @param {PointerEvent} ev Pointer event. */
    const finish = (ev) => {
      if (!slewDown || ev.pointerId !== slewPointer) return;
      slewDown = false;
      slewPointer = -1;
      if (hcuPad.hasPointerCapture(ev.pointerId)) hcuPad.releasePointerCapture(ev.pointerId);
      setSlew(0, 0);
    };
    hcuPad.addEventListener("pointerup", finish);
    hcuPad.addEventListener("pointercancel", finish);
    hcuStick.addEventListener("keydown", (ev) => {
      const step = 0.5;
      if (ev.key === "ArrowLeft") {
        ev.preventDefault();
        setSlew(-step, stickY);
      } else if (ev.key === "ArrowRight") {
        ev.preventDefault();
        setSlew(step, stickY);
      } else if (ev.key === "ArrowUp") {
        ev.preventDefault();
        setSlew(stickX, step);
      } else if (ev.key === "ArrowDown") {
        ev.preventDefault();
        setSlew(stickX, -step);
      } else if (ev.key === " " || ev.key === "Enter") {
        ev.preventDefault();
        setSlew(0, 0);
      }
    });
    hcuStick.addEventListener("keyup", (ev) => {
      if (ev.key.startsWith("Arrow")) setSlew(0, 0);
    });
    hcuPad.addEventListener("contextmenu", (ev) => ev.preventDefault());
  }

  /* ------------------------------------------------------------------ */
  /* DSCG schematic screen                                               */
  /* ------------------------------------------------------------------ */
  /**
   * Render the schematic radar display from the radar telemetry.
   * @param {F4ERadarState} radar Radar telemetry block.
   */
  function renderDscg(radar) {
    const sm = Number(radar.sel.screen_mode);
    const power = Number(radar.sel.power);
    const mode = Number(radar.sel.mode);
    const disp = Number(radar.sel.display);
    const range = clamp(Number(radar.sel.range) || 0, 0, RANGE_NM.length - 1);
    const hoj = Number(radar.hoj) > 0.5;
    const trk = Number(radar.skin_track) > 0.5;
    const trigger = Number(radar.holds.trigger) || 0;

    /** @type {"off" | "stby" | "test" | "bit" | "tv" | "vi" | "b" | "ppi"} */
    let scope = "off";
    if (sm === 0 || power === 0) scope = "off";
    else if (sm === 1) scope = "stby";
    else if (sm === 2) scope = "test";
    else if (sm === 3) scope = "bit";
    else if (sm === 5) scope = "tv";
    else if (power < 3) scope = "stby";
    else if (disp === 0) scope = "vi";
    // 5 nmi is always presented as a B-scope, even with PPI selected
    else if (disp <= 2 || range === 0) scope = "b";
    else scope = "ppi";
    screenEl.dataset.scope = scope;
    screenEl.dataset.range = String(RANGE_NM[range] ?? 50);
    screenEl.dataset.ground = mode === 2 || mode === 3 ? "1" : "0";

    /** @type {"srch" | "rng" | "acq" | "trk" | "hoj"} */
    let track = "srch";
    if (hoj) track = "hoj";
    else if (trk) track = "trk";
    else if (trigger >= 0.9) track = "acq";
    else if (trigger >= 0.4) track = "rng";
    screenEl.dataset.track = track;

    // Radar cursor: the || bars and the acquisition/track symbol are moved
    // by the antenna hand control (slew stick) inside the B-scope field.
    let slewX = clamp(Number(radar.holds.slew_x) || 0, -1, 1);
    let slewY = clamp(Number(radar.holds.slew_y) || 0, -1, 1);
    if (
      slewDown ||
      (performance.now() < slewShownUntil && (slewX !== slewShownX || slewY !== slewShownY))
    ) {
      slewX = slewShownX;
      slewY = slewShownY;
    }
    const cx = 80 + slewX * 36;
    const cy = 50 - slewY * 30;
    const tf = `translate(${cx.toFixed(1)} ${cy.toFixed(1)})`;
    dscgCursor.setAttribute("transform", tf);
    dscgAcq.setAttribute("transform", tf);
    dscgTrack.setAttribute("transform", tf);
    dscgRangeCur.setAttribute("transform", `translate(0 ${cy.toFixed(1)})`);
    dscgBsweep.setAttribute("transform", `translate(${cx.toFixed(1)} 0)`);

    // The horizon line is blanked in a window around the radar cursor (the
    // dark gap in the middle of the dashed horizon line), as on the real DSCG.
    const gap = 19.7;
    dscgHorizonL.setAttribute("x2", (cx - gap).toFixed(1));
    dscgHorizonR.setAttribute("x1", (cx + gap).toFixed(1));
    dscgHorizon.style.display = Number(radar.sel.stab) === 2 ? "none" : "";

    // EL strobe: antenna elevation (+-60 deg full scale) rides the right-hand
    // elevation scale.
    const elev = clamp(Number(radar.holds.elevation) || 0, -1, 1);
    dscgElStrobe.setAttribute("transform", `translate(0 ${(50 - elev * 33).toFixed(1)})`);

    dscgRange.textContent = String(RANGE_NM[range] ?? 50);

    // Brightness / contrast knobs drive the rendered screen.
    const style = screenEl.style;
    style.setProperty("--brt", String(clamp(radar.axes.brightness, 0, 1)));
    style.setProperty("--contr", String(clamp(radar.axes.contrast, 0, 1)));
    style.setProperty("--grid", String(clamp(radar.axes.grid, 0, 1)));
    style.setProperty("--scl", String(clamp(radar.axes.scale, 0, 1)));
    style.setProperty("--crng", String(clamp(radar.axes.cursor_rng, 0, 1)));
    style.setProperty("--cofs", String(clamp(radar.axes.cursor_ofs, 0, 1)));
    const gain = clamp(radar.axes.gain_fine * 0.4 + radar.axes.gain_coarse * 0.6, 0, 1);
    style.setProperty("--gain", String(gain));
  }

  /* ------------------------------------------------------------------ */
  /* State rendering                                                     */
  /* ------------------------------------------------------------------ */
  /**
   * @param {boolean} connected Whether the server/DCS link is live.
   * @param {boolean} mismatch Whether DCS reports a different module/aircraft.
   * @param {string} aircraft Aircraft name from telemetry.
   */
  function updateConnectionUi(connected, mismatch, aircraft) {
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

  /**
   * @param {F4ERadarState | undefined} radar Radar telemetry block.
   */
  function applyRadar(radar) {
    if (!radar) return;
    /** @type {Record<string, number>} */
    const sel = /** @type {any} */ (radar.sel) || {};
    const now = performance.now();
    for (const name of SEL_NAMES) {
      const ctl = selectorByName[name];
      const value = Number(sel[name]);
      if (!ctl || !Number.isFinite(value)) continue;
      selIndex[name] = value;
      if (ctl.drag) continue; // the pointer gesture owns the dial right now
      if (ctl.pending !== null) {
        if (value === ctl.pending) {
          ctl.pending = null; // echo caught up with the last command
        } else if (now < ctl.pendingUntil) {
          continue; // stale echo still in flight: keep the requested detent
        } else {
          ctl.pending = null; // command never landed: fall back to DCS truth
        }
      }
      if (value !== ctl.index) paintSelector(ctl, value);
    }
    /** @type {Record<string, number>} */
    const axes = /** @type {any} */ (radar.axes) || {};
    for (const name of AXIS_NAMES) {
      const ctl = axisByName[name];
      const value = Number(axes[name]);
      if (!ctl || !Number.isFinite(value)) continue;
      axisValue[name] = value;
      if (!axisDragging[name]) paintAxis(ctl, value);
    }
    lampEls.hoj?.classList.toggle("on", Number(radar.hoj) > 0.5);
    lampEls.track?.classList.toggle("on", Number(radar.skin_track) > 0.5);
    lampEls.skin_track?.classList.toggle("on", Number(radar.skin_track) > 0.5);
    lampEls.a2a?.classList.toggle("on", Number(radar.holds?.a2a) > 0.5);

    if (monitorNeedle) {
      const meter = clamp(Number(radar.monitor?.meter) || 0, 0, 1);
      monitorNeedle.setAttribute("transform", `rotate(${(-65 + 130 * meter).toFixed(1)} 50 56)`);
    }
    renderDscg(radar);
  }

  /**
   * Apply one telemetry snapshot from the F-4E backend.
   * @param {F4EState | null} state State payload, or null on socket close.
   */
  function applyState(state) {
    const connected = Boolean(state && state.connected);
    const moduleId = state && state.module;
    const dcsAircraft = state && (state.dcs_aircraft || state.aircraft);
    const mismatch = Boolean(
      (moduleId && moduleId !== "f4e") || (dcsAircraft && !/F-4E/i.test(String(dcsAircraft)))
    );
    connectedNow = connected && !mismatch;
    updateConnectionUi(connected, mismatch, state ? state.aircraft : "");
    pageEl.classList.toggle("offline", !connectedNow);
    setLiveFeedWanted(Boolean(state && state.live_feed));
    if (!state) {
      // Cockpit link dropped: a latched half trigger cannot be released in
      // DCS any more, so drop the visual lock instead of showing a stale one.
      clearHoldLatches();
      return;
    }
    applyRadar(state.radar);
  }

  /* ------------------------------------------------------------------ */
  /* WebSocket                                                           */
  /* ------------------------------------------------------------------ */
  const socket = window.GlassPad.createSocket("/aircraft/f4e/ws", {
    onOpen: () => {
      updateConnectionUi(false, false, "");
      sendMsg({type: "select_channel", channel: "wso"});
    },
    /** @param {F4EState} msg Decoded server message. */
    onMessage: (msg) => {
      if (msg && msg.type === "state") applyState(msg);
    },
    onClose: () => {
      applyState(null);
    },
  });

  /**
   * @param {object} payload Message object to transmit.
   */
  function sendMsg(payload) {
    socket.send(payload);
  }

  /* ------------------------------------------------------------------ */
  /* Boot                                                                */
  /* ------------------------------------------------------------------ */
  mountSelectors();
  mountAxes();
  mountHolds();
  mountSlew();
  updateConnectionUi(false, false, "");
  socket.connect();
})();
