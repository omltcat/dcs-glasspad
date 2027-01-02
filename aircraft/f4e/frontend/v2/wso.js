/*
 * DCS GlassPad — F-4E Phantom II (WSO) · primitives edition (v2).
 *
 * Same panels and same look as the standard WSO board (radar set control,
 * DSCG + RWR, WRCS rollers, weapon delivery, antenna hand control), but every
 * interactive control is mounted on the shared primitives library:
 *
 *   rotary selectors  -> selector (circular stops, optimistic feedback)
 *   lever switches    -> switch   (shared click / swipe / hit test)
 *   continuous knobs  -> dial     (circular, bounded 0..1)
 *   WRCS knobs        -> encoder  (linear, shared click travel)
 *   HCU keys          -> button   (shared press / release contact)
 *   lamps / screens   -> lamp / screen outputs
 *
 * F-4E-specific pieces kept in this aircraft module:
 *   - mechanical roller counters (WRCS readout windows);
 *   - the spring-return antenna slew stick (no shared 2-axis input yet);
 *   - two-stage trigger latch and the DSCG schematic / CRT hood.
 *
 * The WebSocket protocol is the existing F-4E one (f4e_radar_sel,
 * f4e_radar_axis, f4e_radar_hold, f4e_radar_slew, f4e_wrcs,
 * f4e_deliv_toggle, select_channel).
 */

import {mount} from "/static/shared/primitives.js";
import {clamp, requiredEl, allEls, updateConnectionUi, onState, sendPanel, connectPanel} from "./panel.js";

(() => {
  "use strict";

  /**
   * Detent legends, matching aircraft/f4e/backend/module.py RADAR_SELECTORS.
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
  };

  /** Range detents in nm (matches OPTS.range). @type {number[]} */
  const RANGE_NM = [5, 10, 25, 50, 100, 200];

  /** Continuous axis names in `state.radar.axes` (data-gp-id `dial_<name>`). */
  const AXIS_NAMES = [
    "grid", "scale", "contrast", "cursor_rng",
    "brightness", "cursor_ofs", "gain_fine", "gain_coarse",
  ];

  /** WRCS roller fields and their legends. @type {Record<string, {sign?: [string, string], dot?: boolean}>} */
  const WRCS_FIELDS = {
    ns: {sign: ["N", "S"]},
    ew: {sign: ["E", "W"]},
    alt: {},
    adv: {},
    rng: {},
    drag: {dot: true},
  };
  /** @type {string[]} */
  const WRCS_NAMES = ["ns", "ew", "alt", "adv", "rng", "drag"];

  /** Roller geometry (panel em), same pitch the standard skin expects. */
  const PITCH_EM = 2.6;
  const STRIP_TOP_EM = 0.2;
  const STRIP_ITEMS = 30;

  /** Long-press duration (ms) before a latchable hold locks down. */
  const LATCH_MS = 600;
  /** How long a local slew vector wins over stale telemetry (ms). */
  const ECHO_GRACE_MS = 900;

  /* ------------------------------------------------------------------ */
  /* Panel elements                                                      */
  /* ------------------------------------------------------------------ */
  const pageEl = requiredEl(".page");

  /** @type {Record<string, HTMLElement>} */
  const lampEls = {};
  for (const el of allEls("[data-lamp]")) {
    const name = el.dataset.lamp;
    if (name && !lampEls[name]) lampEls[name] = el;
  }
  /** @type {Record<string, MountedPrimitive>} */
  const lampHandles = {};
  for (const el of allEls('[data-gp-type="lamp"]')) {
    const id = el.dataset.gpId || "";
    const name = id.startsWith("lamp_") ? id.slice(5) : el.dataset.lamp || "";
    if (!name) continue;
    lampHandles[name] = mount(el);
  }

  /* ------------------------------------------------------------------ */
  /* Selectors (rotary selector + lever switch)                          */
  /* ------------------------------------------------------------------ */
  /**
   * @typedef {Object} SelectorCtl
   * @property {string} name Detent table name.
   * @property {HTMLElement} root Control box.
   * @property {HTMLElement} el Mounted control (dial or lever).
   * @property {HTMLElement | null} value Value readout (rotary knobs only).
   * @property {HTMLElement[]} optEls Printed detent spans (lever switches).
   * @property {number} count Number of detents.
   * @property {number} index Currently displayed detent.
   * @property {boolean} lever True for the sliding lever switches.
   * @property {MountedPrimitive | null} handle Shared primitive handle.
   * @property {number | null} pending Detent sent but not yet echoed back.
   * @property {number} pendingUntil Local deadline of that optimistic value.
   */

  /** How long an optimistic selector value wins over stale telemetry (ms). */
  const SELECTOR_ECHO_MS = 900;

  /** @type {Record<string, SelectorCtl>} */
  const selectorByName = {};

  /**
   * Map a physical switch position to a detent index.
   * @param {number} count Detent count.
   * @param {boolean} horizontal Horizontal switch?
   * @param {string} pos Library position string.
   * @returns {number} Detent index, or -1 when the position is not valid.
   */
  function indexForPosition(count, horizontal, pos) {
    if (horizontal) return pos === "left" ? 0 : pos === "right" ? count - 1 : -1;
    if (pos === "up") return 0;
    if (pos === "down") return count - 1;
    if (pos === "center") return count > 2 ? 1 : -1;
    return -1;
  }

  /**
   * Map a detent index back to the shared switch position string.
   * @param {number} count Detent count.
   * @param {boolean} horizontal Horizontal switch?
   * @param {number} index Detent index.
   * @returns {string} Position string.
   */
  function positionForIndex(count, horizontal, index) {
    if (horizontal) return index <= 0 ? "left" : "right";
    if (index <= 0) return "up";
    return index >= count - 1 ? "down" : "center";
  }

  /**
   * Paint one selector detent: lever shaft state + printed legends, or the
   * rotary pointer (written by the shared selector) and its readout text.
   * @param {SelectorCtl} ctl Control record.
   * @param {number} index Detent index.
   */
  function paintSelector(ctl, index) {
    const i = clamp(Math.trunc(index), 0, ctl.count - 1);
    ctl.index = i;
    const label = OPTS[ctl.name]?.[i] ?? "";
    if (ctl.lever) {
      ctl.handle?.setState({state: positionForIndex(ctl.count, false, i)});
      for (const opt of ctl.optEls) opt.classList.toggle("on", opt.dataset.i === String(i));
      ctl.el.setAttribute("aria-valuenow", String(i));
      ctl.el.setAttribute("aria-valuetext", label);
    } else {
      ctl.handle?.setState({index: i});
      if (ctl.value) ctl.value.textContent = label;
      ctl.el.setAttribute("aria-valuenow", String(i));
      ctl.el.setAttribute("aria-valuetext", label);
    }
  }

  /**
   * Remember the detent a command asked for so stale telemetry cannot
   * overwrite it while the command is still travelling to DCS.
   * @param {SelectorCtl} ctl Control record.
   * @param {number} index Detent index just requested.
   */
  function markPending(ctl, index) {
    ctl.pending = index;
    ctl.pendingUntil = performance.now() + SELECTOR_ECHO_MS;
  }

  /**
   * Move one selector detent, show it immediately and send it.
   * @param {SelectorCtl} ctl Control record.
   * @param {number} index Requested detent.
   */
  function requestSelector(ctl, index) {
    const i = clamp(Math.trunc(index), 0, ctl.count - 1);
    if (i === ctl.index) return;
    paintSelector(ctl, i);
    markPending(ctl, i);
    sendPanel({type: "f4e_radar_sel", control: ctl.name, index: i});
  }

  /**
   * Keyboard detents on a focused selector: arrows step, Home/End jump.
   * @param {SelectorCtl} ctl Control record.
   * @param {KeyboardEvent} ev Keyboard event.
   */
  function selectorKeydown(ctl, ev) {
    const last = ctl.count - 1;
    if (ev.key === "ArrowUp") {
      ev.preventDefault();
      requestSelector(ctl, ctl.index + (ctl.lever ? -1 : 1));
    } else if (ev.key === "ArrowDown") {
      ev.preventDefault();
      requestSelector(ctl, ctl.index + (ctl.lever ? 1 : -1));
    } else if (ev.key === "ArrowRight") {
      ev.preventDefault();
      requestSelector(ctl, ctl.index + 1);
    } else if (ev.key === "ArrowLeft") {
      ev.preventDefault();
      requestSelector(ctl, ctl.index - 1);
    } else if (ev.key === "Home") {
      ev.preventDefault();
      requestSelector(ctl, 0);
    } else if (ev.key === "End") {
      ev.preventDefault();
      requestSelector(ctl, last);
    } else if (ev.key === " " || ev.key === "Enter") {
      ev.preventDefault();
      requestSelector(ctl, (ctl.index + 1) % ctl.count);
    }
  }

  /** Mount every radar selector: rotary `.rsel-dial` and lever `.rsw-lever`. */
  function mountSelectors() {
    for (const root of allEls(".rctl[data-rsel]")) {
      const name = root.dataset.rsel;
      if (!name || !(name in OPTS)) continue;
      const opts = OPTS[name];
      const dial = root.querySelector(".rsel-dial");
      const lever = root.querySelector(".rsw-lever");
      if (dial instanceof HTMLElement) {
        const val = root.querySelector(".rsel-val");
        /** @type {SelectorCtl} */
        const ctl = {
          name, root, el: dial,
          value: val instanceof HTMLElement ? val : null,
          optEls: [], count: opts.length, index: 0, lever: false,
          handle: null, pending: null, pendingUntil: 0,
        };
        selectorByName[name] = ctl;
        ctl.handle = mount(dial, {
          selectorFeedback: "optimistic",
          onDetent: (index) => {
            paintSelector(ctl, index);
            markPending(ctl, index);
            sendPanel({type: "f4e_radar_sel", control: name, index});
          },
        });
        paintSelector(ctl, 0);
        dial.addEventListener("keydown", (ev) => selectorKeydown(ctl, ev));
      } else if (lever instanceof HTMLElement) {
        /** @type {SelectorCtl} */
        const ctl = {
          name, root, el: lever, value: null,
          optEls: allEls("[data-i]", root),
          count: opts.length, index: 0, lever: true,
          handle: null, pending: null, pendingUntil: 0,
        };
        selectorByName[name] = ctl;
        ctl.handle = mount(lever, {
          onSelect: (pos) => {
            if (typeof pos !== "string") return;
            const index = indexForPosition(ctl.count, false, pos);
            if (index < 0 || index === ctl.index) {
              paintSelector(ctl, ctl.index);
              return;
            }
            requestSelector(ctl, index);
          },
        });
        paintSelector(ctl, 0);
        lever.addEventListener("keydown", (ev) => selectorKeydown(ctl, ev));
      }
    }
  }

  /* ------------------------------------------------------------------ */
  /* Continuous axis knobs (0..1)                                        */
  /* ------------------------------------------------------------------ */
  /**
   * @typedef {Object} AxisCtl
   * @property {string} name Axis key in `state.radar.axes`.
   * @property {HTMLElement} el Circular dial button.
   * @property {MountedWheel | null} handle Shared bounded-dial handle.
   * @property {number} value Latest absolute value 0..1.
   * @property {number} sent Last value sent to or echoed from the cockpit.
   */

  /** @type {AxisCtl[]} */
  const axisCtls = [];

  /**
   * Mirror the value into ARIA so assistive tech reads the same percentage.
   * @param {AxisCtl} ctl Axis control.
   * @param {number} value Value 0..1.
   */
  function paintAxisAria(ctl, value) {
    ctl.el.setAttribute("aria-valuenow", String(Math.round(value * 100)));
  }

  /**
   * Send one axis value (skipped when it matches the displayed value).
   * @param {AxisCtl} ctl Axis control.
   * @param {number} value Requested value 0..1.
   */
  function sendAxis(ctl, value) {
    const v = Math.round(clamp(value, 0, 1) * 1000) / 1000;
    if (v === ctl.sent) return;
    ctl.sent = v;
    ctl.value = v;
    paintAxisAria(ctl, v);
    sendPanel({type: "f4e_radar_axis", control: ctl.name, value: v});
  }

  /** Mount every continuous `data-gp-id="dial_<axis>"` knob on the shared dial. */
  function mountAxes() {
    for (const dial of allEls(".rknob-dial.gp-layered[data-gp-id]")) {
      const id = dial.dataset.gpId || "";
      const name = id.startsWith("dial_") ? id.slice(5) : "";
      if (!AXIS_NAMES.includes(name)) continue;
      /** @type {AxisCtl} */
      const ctl = {name, el: dial, handle: null, value: 0, sent: 0};
      axisCtls.push(ctl);
      const mounted = mount(dial, {
        onDelta: (motion) => {
          if (!("value" in motion)) return;
          sendAxis(ctl, motion.value);
        },
        onLocalValue: (value) => {
          ctl.value = Math.round(clamp(value, 0, 1) * 1000) / 1000;
          paintAxisAria(ctl, ctl.value);
        },
      });
      if (!("isMoving" in mounted)) throw new TypeError("Expected a wheel primitive");
      ctl.handle = mounted;
      paintAxisAria(ctl, 0);
      dial.addEventListener("keydown", (ev) => {
        const step = ev.key === "ArrowUp" || ev.key === "ArrowRight" ? 0.05
          : ev.key === "ArrowDown" || ev.key === "ArrowLeft" ? -0.05 : 0;
        if (!step) return;
        ev.preventDefault();
        const next = Math.round(clamp(ctl.value + step, 0, 1) * 1000) / 1000;
        if (next === ctl.value) return;
        // Snap the shared dial locally (holding telemetry off until the echo)
        // so the pointer follows a keyboard turn as it does a drag.
        ctl.handle?.setLocalBoundedValue(next);
        sendAxis(ctl, next);
      });
      dial.addEventListener("contextmenu", (ev) => ev.preventDefault());
    }
  }

  /* ------------------------------------------------------------------ */
  /* Live DSCG / RWR feeds                                               */
  /* ------------------------------------------------------------------ */
  const screenEl = requiredEl("#dscg-screen");
  const dscgNote = requiredEl("#dscg-note");
  const dscgLive = document.querySelector("#dscg-live");
  const rwrLive = document.querySelector("#rwr-live");
  const rwrScreen = requiredEl("#rwr-screen");
  const rwrNote = requiredEl("#rwr-note");
  const dscgRange = requiredEl("#dscg-range");
  const dscgCursor = requiredEl("#dscg-cursor");
  const dscgAcq = requiredEl("#dscg-acq");
  const dscgTrackEl = requiredEl("#dscg-track");
  const dscgRangeCur = requiredEl("#dscg-rangecur");
  const dscgBsweep = requiredEl("#dscg-bsweep");
  const dscgHorizon = requiredEl("#dscg-horizon");
  const dscgHorizonL = requiredEl("#dscg-horizon-l");
  const dscgHorizonR = requiredEl("#dscg-horizon-r");
  const dscgElStrobe = requiredEl("#dscg-elstrobe");

  // Mount the two screens on the shared output primitive (the canvas inside
  // `#dscg-live` / `#rwr-live` feeds are still driven by the aircraft).
  mount(screenEl);
  mount(rwrScreen);

  let liveFeedWanted = false;
  let liveFrameShown = false;
  let rwrFrameShown = false;

  /**
   * @param {boolean} on Whether a live DSCG frame has been drawn.
   */
  function setLiveFrame(on) {
    if (on === liveFrameShown) return;
    liveFrameShown = on;
    screenEl.dataset.live = on ? "1" : "0";
    dscgNote.textContent = on ? "LIVE" : "NO SIGNAL";
  }

  /**
   * @param {boolean} on Whether a live RWR frame has been drawn.
   */
  function setRwrFrame(on) {
    if (on === rwrFrameShown) return;
    rwrFrameShown = on;
    rwrScreen.dataset.live = on ? "1" : "0";
    rwrNote.textContent = on ? "LIVE" : "NO SIGNAL";
    rwrNote.classList.toggle("on", on);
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
  const dscgBezel = document.querySelector(".dscg-bezel");
  const HOOD_KEY = "glasspad.f4e.dscg.hood";
  /**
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
    } catch {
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
    } catch {
      hoodOff = false;
    }
    applyHood(hoodOff);
    dscgBezel.addEventListener("click", (ev) => {
      const off = dscgBezel.classList.contains("off");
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
  /* DSCG schematic screen                                               */
  /* ------------------------------------------------------------------ */
  /**
   * @param {any} radar Radar telemetry block.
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
    dscgTrackEl.setAttribute("transform", tf);
    dscgRangeCur.setAttribute("transform", `translate(0 ${cy.toFixed(1)})`);
    dscgBsweep.setAttribute("transform", `translate(${cx.toFixed(1)} 0)`);

    const gap = 19.7;
    dscgHorizonL.setAttribute("x2", (cx - gap).toFixed(1));
    dscgHorizonR.setAttribute("x1", (cx + gap).toFixed(1));
    dscgHorizon.style.display = Number(radar.sel.stab) === 2 ? "none" : "";

    const elev = clamp(Number(radar.holds.elevation) || 0, -1, 1);
    dscgElStrobe.setAttribute("transform", `translate(0 ${(50 - elev * 33).toFixed(1)})`);

    dscgRange.textContent = String(RANGE_NM[range] ?? 50);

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
  /* Momentary hold keys (HCU: trigger, challenge, A/A, elevation)       */
  /* ------------------------------------------------------------------ */
  /**
   * @typedef {Object} HoldCtl
   * @property {string} control Hold control name.
   * @property {number} value Command value while held.
   * @property {HTMLElement} el Button element.
   * @property {MountedPrimitive | null} handle Shared button handle.
   * @property {boolean} down Whether the button currently holds contact.
   * @property {boolean} latch Whether a long press locks the button down.
   * @property {boolean} latched Whether the lock is currently engaged.
   * @property {number} timer Pending long-press timer handle, or 0.
   */

  /** @type {HoldCtl[]} */
  const holdCtls = [];

  /**
   * Release a latched half-action trigger and send its release.
   * @param {HoldCtl} ctl Control record.
   */
  function releaseHoldLatch(ctl) {
    if (ctl.timer) {
      window.clearTimeout(ctl.timer);
      ctl.timer = 0;
    }
    if (!ctl.latched) return;
    ctl.latched = false;
    ctl.down = false;
    ctl.el.classList.remove("latched", "down");
    ctl.el.setAttribute("aria-pressed", "false");
    ctl.handle?.setState({state: "up"});
    sendPanel({type: "f4e_radar_hold", control: ctl.control, value: 0});
  }

  /**
   * Press a momentary hold key: send its value and, on a latchable key, arm
   * the long-press lock.  A second press on a locked key releases it.
   * @param {HoldCtl} ctl Control record.
   */
  function pressHold(ctl) {
    if (ctl.latched) {
      releaseHoldLatch(ctl);
      return;
    }
    if (ctl.down) return;
    ctl.down = true;
    ctl.el.classList.add("down");
    ctl.handle?.setState({state: "down"});
    sendPanel({type: "f4e_radar_hold", control: ctl.control, value: ctl.value});
    if (ctl.latch) {
      ctl.timer = window.setTimeout(() => {
        ctl.timer = 0;
        if (!ctl.down) return;
        ctl.latched = true;
        ctl.el.classList.add("latched");
        ctl.el.setAttribute("aria-pressed", "true");
      }, LATCH_MS);
    }
  }

  /**
   * Lift a momentary hold key (a latched key stays engaged).
   * @param {HoldCtl} ctl Control record.
   */
  function releaseHold(ctl) {
    if (ctl.timer) {
      window.clearTimeout(ctl.timer);
      ctl.timer = 0;
    }
    if (!ctl.down) return;
    ctl.down = false;
    // A latched trigger stays engaged until the next tap releases it.
    if (ctl.latched) return;
    ctl.el.classList.remove("down");
    ctl.handle?.setState({state: "up"});
    sendPanel({type: "f4e_radar_hold", control: ctl.control, value: 0});
  }

  /** Mount every `[data-hold]` momentary key on the shared button. */
  function mountHolds() {
    for (const el of allEls("[data-hold]")) {
      const control = el.dataset.hold;
      if (!control) continue;
      const value = Number(el.dataset.val);
      /** @type {HoldCtl} */
      const ctl = {
        control,
        value: Number.isFinite(value) && value !== 0 ? value : 1,
        el,
        handle: null,
        down: false,
        latch: el.dataset.latch !== undefined,
        latched: false,
        timer: 0,
      };
      holdCtls.push(ctl);
      ctl.handle = mount(el, {
        onPress: () => pressHold(ctl),
        onRelease: () => releaseHold(ctl),
      });
      el.addEventListener("keydown", (ev) => {
        if ((ev.key === " " || ev.key === "Enter") && !ev.repeat) {
          ev.preventDefault();
          pressHold(ctl);
        }
      });
      el.addEventListener("keyup", (ev) => {
        if (ev.key === " " || ev.key === "Enter") {
          ev.preventDefault();
          releaseHold(ctl);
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
      ctl.handle?.setState({state: "up"});
    }
  }

  /* ------------------------------------------------------------------ */
  /* Antenna slew stick (F-4E-specific spring-return 2-axis stick)       */
  /* ------------------------------------------------------------------ */
  const hcuPad = requiredEl("#hcu-pad");
  const hcuStick = requiredEl(".hcu-stick", hcuPad);

  let stickX = 0;
  let stickY = 0;
  let slewDown = false;
  let slewPointer = -1;
  let slewShownX = 0;
  let slewShownY = 0;
  let slewShownUntil = 0;

  /**
   * Update and transmit the stick vector.  Both axes travel in one message
   * so the cockpit stick moves in the same DCS frame.
   * @param {number} x Horizontal -1..1 (right positive).
   * @param {number} y Vertical -1..1 (up positive).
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
    sendPanel({type: "f4e_radar_slew", x: nx, y: ny});
    hcuPad.classList.toggle("active", nx !== 0 || ny !== 0);
  }

  /** Bind the slew pad pointer + keyboard handling. */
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
  /* WRCS roller counters (aircraft-specific mechanical readouts)        */
  /* ------------------------------------------------------------------ */
  /**
   * @typedef {Object} Roller
   * @property {HTMLElement} el Roller element (one .drum).
   * @property {HTMLElement} strip Item strip.
   * @property {HTMLElement[]} items Strip items (STRIP_ITEMS long).
   * @property {number} radix 10 for digits, 2 for sign letters.
   * @property {number} stripBase Strip index shown for value 0.
   * @property {number} shown Digit currently painted.
   */

  /** @type {Record<string, Roller[]>} */
  const rollers = {ns: [], ew: [], alt: [], adv: [], rng: [], drag: []};

  /**
   * @param {string} field Field key.
   * @param {string} slot "sign" or digit index "0".."2".
   * @param {number} radix Number of positions.
   * @param {string[]} [labels] Position labels (sign letters); digits when omitted.
   * @returns {Roller} New roller record.
   */
  function makeRoller(field, slot, radix, labels) {
    const el = document.createElement("div");
    el.className = "drum";
    el.dataset.field = field;
    el.dataset.slot = slot;
    const strip = document.createElement("div");
    strip.className = "drum-strip";
    /** @type {HTMLElement[]} */
    const items = [];
    for (let k = 0; k < STRIP_ITEMS; k++) {
      const item = document.createElement("i");
      item.textContent = labels ? labels[k % radix] : String(k % radix);
      strip.appendChild(item);
      items.push(item);
    }
    el.appendChild(strip);
    return {el, strip, items, radix, stripBase: Math.floor(STRIP_ITEMS / 2 / radix) * radix, shown: 0};
  }

  /** Build the six WRCS roller windows. */
  function buildRollers() {
    for (const field of WRCS_NAMES) {
      const win = requiredEl(`.win.wrcs-win[data-field="${field}"]`);
      const holder = win.querySelector(".drums");
      if (!(holder instanceof HTMLElement)) continue;
      const spec = WRCS_FIELDS[field];
      if (spec.sign) {
        const signRoller = makeRoller(field, "sign", 2, spec.sign);
        holder.appendChild(signRoller.el);
        rollers[field].push(signRoller);
      }
      for (let p = 0; p < 3; p++) {
        if (spec.dot && p === 1) {
          const dot = document.createElement("span");
          dot.className = "wrcs-dot";
          dot.textContent = ".";
          dot.setAttribute("aria-hidden", "true");
          holder.appendChild(dot);
        }
        const roller = makeRoller(field, String(p), 10);
        holder.appendChild(roller.el);
        rollers[field].push(roller);
      }
    }
    for (const field of WRCS_NAMES) {
      for (const roller of rollers[field]) paintRoller(roller, 0);
    }
  }

  /**
   * @param {Roller} roller Roller record.
   * @param {number} value New position (wrapped into the radix).
   */
  function paintRoller(roller, value) {
    const v = ((Math.trunc(value) % roller.radix) + roller.radix) % roller.radix;
    const k0 = roller.stripBase + v;
    roller.strip.style.transform = `translateY(${(STRIP_TOP_EM - k0 * PITCH_EM).toFixed(3)}em)`;
    for (let k = 0; k < roller.items.length; k++) {
      roller.items[k].style.opacity = k === k0 ? "" : "0";
    }
    roller.shown = v;
  }

  /* ------------------------------------------------------------------ */
  /* WRCS knobs and delivery switches                                    */
  /* ------------------------------------------------------------------ */
  /** Knob visual rotation in degrees, keyed by field. @type {Record<string, number>} */
  const knobAngles = {};

  /**
   * @param {string} field Field key.
   * @param {number} steps Signed least-digit counts.
   */
  function spinKnob(field, steps) {
    const el = requiredEl(`#wrcs-panel .knob[data-knob="${field}"]`);
    if (!steps) return;
    const next = (knobAngles[field] || 0) + steps * 15;
    knobAngles[field] = next;
    el.style.setProperty("--knob-rot", `${next}deg`);
  }

  /**
   * @param {string} field Field key.
   * @param {number} steps Signed least-digit counts.
   */
  function stepKnob(field, steps) {
    if (!steps) return;
    sendPanel({type: "f4e_wrcs", wheel: field, counts: steps});
    spinKnob(field, steps);
  }

  /** Mount the six WRCS knobs on the shared linear encoder. */
  function mountWrcsKnobs() {
    for (const field of WRCS_NAMES) {
      const knob = requiredEl(`#wrcs-panel .knob[data-knob="${field}"]`);
      mount(knob, {
        onInteractStart: () => knob.classList.add("dragging"),
        onInteractStop: () => knob.classList.remove("dragging"),
        onDelta: (motion) => {
          if (!("count" in motion)) return;
          stepKnob(field, motion.count);
        },
      });
      knob.addEventListener("keydown", (ev) => {
        if (ev.key === "ArrowUp" || ev.key === "ArrowRight") {
          ev.preventDefault();
          stepKnob(field, 1);
        } else if (ev.key === "ArrowDown" || ev.key === "ArrowLeft") {
          ev.preventDefault();
          stepKnob(field, -1);
        }
      });
      knob.addEventListener("contextmenu", (ev) => ev.preventDefault());
    }
  }

  /**
   * @typedef {Object} DelivCtl
   * @property {string} name Telemetry key (activate / tgt_find / range).
   * @property {HTMLElement} row Row wrapper holding name, legends and lever.
   * @property {HTMLElement[]} legends Printed detent legends, left to right.
   * @property {number} index Shown detent (0 = left, 1 = right).
   * @property {number} want Detent the operator has asked for (latest request).
   * @property {number} pendingUntil Deadline (ms) of the in-flight request.
   * @property {MountedPrimitive | null} handle Shared switch handle.
   */

  /** @type {DelivCtl[]} */
  const delivCtls = [];

  /**
   * @param {DelivCtl} ctl Switch control.
   * @param {number} index Detent to show (0 = left, 1 = right).
   */
  function paintDeliv(ctl, index) {
    ctl.index = index;
    ctl.handle?.setState({state: index === 0 ? "left" : "right"});
    ctl.row.classList.toggle("pending", ctl.pendingUntil > performance.now());
    let text = "";
    for (const legend of ctl.legends) {
      const on = legend.dataset.i === String(index);
      legend.classList.toggle("on", on);
      if (on) text = legend.textContent || "";
    }
    ctl.row.querySelector(".deliv-lever")?.setAttribute("aria-valuetext", text);
  }

  /**
   * Swing a delivery lever to a detent and ask the backend to toggle it.  The
   * backend flips a two-position switch, so every request is one flip.
   * @param {DelivCtl} ctl Switch control.
   * @param {number} index Requested detent.
   */
  function commandDeliv(ctl, index) {
    const next = Math.max(0, Math.min(ctl.legends.length - 1, index));
    if (next === ctl.want) return;
    ctl.want = next;
    ctl.pendingUntil = performance.now() + 1500;
    paintDeliv(ctl, next);
    sendPanel({type: "f4e_deliv_toggle", control: ctl.name});
  }

  /** Mount the three weapon-delivery toggles on the shared horizontal switch. */
  function mountDeliv() {
    for (const row of allEls(".deliv-row[data-deliv]")) {
      const name = row.dataset.deliv;
      const lever = row.querySelector(".deliv-lever");
      const legends = allEls(".deliv-legend", row);
      if (!name || !(lever instanceof HTMLElement) || legends.length < 2) continue;
      /** @type {DelivCtl} */
      const ctl = {name, row, legends, index: 0, want: 0, pendingUntil: 0, handle: null};
      delivCtls.push(ctl);
      ctl.handle = mount(lever, {
        onSelect: (pos) => {
          if (pos !== "left" && pos !== "right") return;
          const index = pos === "right" ? 1 : 0;
          if (index === ctl.want) {
            paintDeliv(ctl, ctl.index);
            return;
          }
          commandDeliv(ctl, index);
        },
      });
      paintDeliv(ctl, 0);
      lever.addEventListener("keydown", (ev) => {
        if (ev.key === "ArrowLeft" || ev.key === "Home") {
          ev.preventDefault();
          commandDeliv(ctl, 0);
        } else if (ev.key === "ArrowRight" || ev.key === "End") {
          ev.preventDefault();
          commandDeliv(ctl, 1);
        } else if (ev.key === " " || ev.key === "Enter") {
          ev.preventDefault();
          commandDeliv(ctl, ctl.want === 0 ? 1 : 0);
        }
      });
      row.addEventListener("wheel", (ev) => {
        ev.preventDefault();
        const step = ev.deltaX !== 0 ? ev.deltaX : ev.deltaY;
        commandDeliv(ctl, ctl.want + (step < 0 ? -1 : 1));
      }, {passive: false});
    }
  }

  /**
   * @param {any} deliv Delivery switch positions.
   */
  function applyDeliv(deliv) {
    if (!deliv) return;
    for (const ctl of delivCtls) {
      const v = Number(deliv[ctl.name]) > 0.5 ? 1 : 0;
      if (v === ctl.want) {
        ctl.pendingUntil = 0;
        paintDeliv(ctl, v);
        continue;
      }
      if (ctl.pendingUntil > performance.now()) continue;
      ctl.want = v;
      paintDeliv(ctl, v);
    }
  }

  /* ------------------------------------------------------------------ */
  /* State rendering                                                     */
  /* ------------------------------------------------------------------ */
  /**
   * @param {any} radar Radar telemetry block.
   */
  function applyRadar(radar) {
    if (!radar) return;
    const sel = radar.sel || {};
    const now = performance.now();
    for (const name of Object.keys(selectorByName)) {
      const ctl = selectorByName[name];
      const raw = Number(sel[name]);
      if (!Number.isFinite(raw)) continue;
      const value = clamp(Math.trunc(raw), 0, ctl.count - 1);
      if (ctl.pending !== null) {
        if (value === ctl.pending) {
          ctl.pending = null; // echo caught up with the last command
          ctl.pendingUntil = 0;
        } else if (now < ctl.pendingUntil) {
          continue; // stale echo still in flight: keep the requested detent
        } else {
          ctl.pending = null; // command never landed: fall back to DCS truth
          ctl.pendingUntil = 0;
        }
      }
      if (value !== ctl.index) paintSelector(ctl, value);
      else if (!ctl.lever) ctl.handle?.setState({index: value});
    }
    const axes = radar.axes || {};
    for (const ctl of axisCtls) {
      const value = Number(axes[ctl.name]);
      if (!Number.isFinite(value)) continue;
      const v = clamp(value, 0, 1);
      ctl.value = Math.round(v * 1000) / 1000;
      ctl.sent = ctl.value;
      paintAxisAria(ctl, ctl.value);
      ctl.handle?.setState({value: v});
    }
    const skinTrack = Number(radar.skin_track) > 0.5 ? 1 : 0;
    lampHandles.hoj?.setState({lit: Number(radar.hoj) > 0.5 ? 1 : 0});
    lampHandles.track?.setState({lit: skinTrack});
    lampHandles.skin_track?.setState({lit: skinTrack});
    lampEls.a2a?.classList.toggle("on", Number(radar.holds?.a2a) > 0.5);
    renderDscg(radar);
  }

  /**
   * @param {any} wrcs WRCS telemetry block.
   */
  function applyWrcs(wrcs) {
    if (!wrcs) return;
    const fields = wrcs.fields || {};
    for (const field of WRCS_NAMES) {
      const arr = fields[field];
      if (!Array.isArray(arr)) continue;
      const spec = WRCS_FIELDS[field];
      const list = rollers[field];
      const offset = spec.sign ? 1 : 0;
      for (let p = 0; p < 3; p++) {
        const d = ((Math.trunc(Number(arr[p]) || 0) % 10) + 10) % 10;
        const roller = list[offset + p];
        if (roller && roller.shown !== d) paintRoller(roller, d);
      }
      if (spec.sign) {
        const sign = wrcs.signs && Number(wrcs.signs[field]) > 0.5 ? 1 : 0;
        const roller = list[0];
        if (roller && roller.shown !== sign) paintRoller(roller, sign);
      }
    }
    applyDeliv(wrcs.deliv);
  }

  /**
   * @param {any} state Telemetry snapshot, or null on socket close.
   */
  function applyState(state) {
    const connected = Boolean(state && state.connected);
    const moduleId = state && state.module;
    const dcsAircraft = state && (state.dcs_aircraft || state.aircraft);
    const mismatch = Boolean(
      (moduleId && moduleId !== "f4e") || (dcsAircraft && !/F-4E/i.test(String(dcsAircraft)))
    );
    const connectedNow = connected && !mismatch;
    updateConnectionUi(connected, mismatch, state ? state.aircraft : "");
    pageEl.classList.toggle("offline", !connectedNow);
    setLiveFeedWanted(Boolean(state && state.live_feed));
    if (!state) {
      clearHoldLatches();
      return;
    }
    applyRadar(state.radar);
    applyWrcs(state.wrcs);
  }

  onState(applyState);

  /* ------------------------------------------------------------------ */
  /* Boot                                                                */
  /* ------------------------------------------------------------------ */
  mountSelectors();
  mountAxes();
  mountHolds();
  mountSlew();
  mountWrcsKnobs();
  mountDeliv();
  buildRollers();
  updateConnectionUi(false, false, "");
  connectPanel();
})();
