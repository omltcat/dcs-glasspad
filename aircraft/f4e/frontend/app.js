/*
 * DCS GlassPad — F-4E Phantom II (WSO) AN/ASN-46A navigation computer panel.
 *
 * Rewritten on the shared GlassPad primitives library (master):
 *  - rotation knobs        -> encoder (Wheel engine, onDelta steps)
 *  - drum digit wheels     -> dial, relative (Wheel engine, float steps)
 *  - function selector     -> selector (circular stops + hit testing)
 *  - position update       -> switch (three-position, spring-loaded FIX)
 *  - SET / FIX legend keys -> button (shared press/release contact)
 *  - indicator lamps       -> lamp (setState({lit}))
 *  - variation sync meter  -> gauge_radial (setState({value}))
 * The switch, keys, lamps and sync meter are optional: the WSO/WSO NAV
 * standard panel renders only the data-entry controls (knobs, drum readouts,
 * function selector) and leaves those status/update controls to the cockpit,
 * so those handlers stay dormant unless a skin ships the elements.
 *  - selector / switch     -> sync (optimistic position feedback)
 *
 * The mechanical drum strip rendering, hemisphere flag swap, direct-entry
 * keypad, mixed-radix carry and the calibrated DCS device-16 commands stay
 * F-4E-specific (aircraft/f4e/module.py speaks the matching WebSocket
 * protocol: f4e_wheel, f4e_selector, f4e_switch, f4e_press).
 */

import {mount, sync} from "/static/shared/primitives.js";

(() => {
  "use strict";

  /**
   * Visual / contact primitive handle returned by mount() for non-wheel types.
   * @typedef {Exclude<MountedPrimitive, MountedWheel>} DisplayHandle
   */

  /**
   * @typedef {Object} WheelSpec
   * @property {number} digits Number of drum digits in the window.
   * @property {number} step DCS counter command delta for one least unit.
   * @property {number[]} weights Positional weight of each drum place.
   * @property {number[]} radices Digit modulus per place (least significant first).
   * @property {boolean} [press] Knob requires the push-to-turn collar.
   */

  /**
   * Per-wheel command configuration.
   *  step    — DCS counter command delta for one least-significant unit.
   *            Measured in the live F-4E cockpit: target_lat 10.8'/knob
   *            revolution, target_long 21.6'/rev, own-position lat/long
   *            60'/rev, wind_dir 360°/rev, wind_mag 100 kt/rev and
   *            magnetic variation 1°/rev.  The wind wheels are driven
   *            through their INC_DEC commands so increments accumulate.
   *  weights — positional weight of each drum digit in those units, from
   *            least significant (place 0) to most significant. Latitude
   *            and longitude windows read DD(°)MM('), so the degree carry
   *            is 60 minutes.
   *  radices — digit modulus per place (least significant first): minute
   *            ones wrap at 10, minute tens at 6 (0..5), all other wheels
   *            and degree places at 10. Drives both the digit strip and the
   *            mixed-radix carry when a drum rolls over.
   *  press   — knob must be pushed in while turning (push-to-turn collar).
   * @type {Record<F4EWheelName, WheelSpec>}
   */
  const WHEELS = {
    mag_var: { digits: 3, step: 1, weights: [1, 10, 100], radices: [10, 10, 10], press: true },
    wind_dir: { digits: 3, step: 1 / 360, weights: [1, 10, 100], radices: [10, 10, 10] },
    wind_mag: { digits: 3, step: 0.01, weights: [1, 10, 100], radices: [10, 10, 10] },
    pos_lat: { digits: 4, step: 1 / 60, weights: [1, 10, 60, 600], radices: [10, 6, 10, 10], press: true },
    pos_long: {
      digits: 5,
      step: 1 / 60,
      weights: [1, 10, 60, 600, 3600],
      radices: [10, 6, 10, 10, 10],
      press: true,
    },
    target_lat: { digits: 4, step: 1 / 10.8, weights: [1, 10, 60, 600], radices: [10, 6, 10, 10] },
    target_long: {
      digits: 5,
      step: 1 / 21.6,
      weights: [1, 10, 60, 600, 3600],
      radices: [10, 6, 10, 10, 10],
    },
  };

  /**
   * @param {string | undefined} value Candidate wheel key.
   * @returns {value is F4EWheelName} Whether value is a known wheel name.
   */
  function isWheelName(value) {
    return (
      value === "mag_var" ||
      value === "wind_dir" ||
      value === "wind_mag" ||
      value === "pos_lat" ||
      value === "pos_long" ||
      value === "target_lat" ||
      value === "target_long"
    );
  }

  /** Hemisphere/flag text per counter; argument > 0.5 flips the flag.
   * @type {Record<string, string[]>} */
  const FLAG_HIGH = {
    mag_var: ["EAST", "WEST"],
    pos_lat: ["NORTH", "SOUTH"],
    target_lat: ["NORTH", "SOUTH"],
    pos_long: ["E", "W"],
    target_long: ["E", "W"],
  };

  /** Function selector position names (index 0..4). */
  const SEL_NAMES = ["OFF", "STBY", "TGT 1", "TGT 2", "RESET"];

  /** Position update switch: index 0 = FIX (down), 1 = NORMAL, 2 = SET (up). */
  const PU_NAMES = ["FIX", "NORMAL", "SET"];

  /* Drum strip geometry — must match .drum-strip i in the skin stylesheets
     (pitch 1.0833em x 2.4em = 2.6em = 5.6 mm; strip sits 0.19em low inside
     the 3.38em window so the centred digit lands on the roller axis). */
  const PITCH_EM = 2.6;
  const STRIP_TOP_EM = 0.2;
  /* Roller radius: the drum carries 10 digits around its circumference, so
     R = 10 x pitch / 2pi = 3.58 em.  Each digit is drawn on the cylinder:
     pitch distance d from the window centre projects to R sin(d/R) with a
     vertical scale of cos(d/R), which gives the rolling-counter look. */
  const ROLLER_R_EM = (10 * PITCH_EM) / (2 * Math.PI);

  /** Drum drag sensitivity in em per detent step. */
  const DRUM_SENS_EM = 1.55;
  /** Hold time (ms) without dragging before a knob press opens direct entry. */
  const LONG_PRESS_MS = 550;
  /** Knob rotation per detent step (degrees). */
  const KNOB_DEG_PER_STEP = 15;
  /** Optimistic feedback grace for selector / switch commands (ms). */
  const POSITION_TIMEOUT_MS = 600;

  /* ------------------------------------------------------------------ */
  /* DOM references                                                      */
  /* ------------------------------------------------------------------ */
  /**
   * @param {string} selector CSS selector.
   * @returns {HTMLElement} Matching element.
   * @throws {Error} When the element is missing.
   */
  function requiredEl(selector) {
    const el = document.querySelector(selector);
    if (!(el instanceof HTMLElement)) throw new Error("Missing element " + selector);
    return el;
  }

  /**
   * Look up an element the panel may omit (the standard panel leaves the
   * sync meter and position-update switch to the cockpit).
   * @param {string} selector CSS selector.
   * @returns {HTMLElement | null} Matching element, or null when absent.
   */
  function optionalEl(selector) {
    const el = document.querySelector(selector);
    return el instanceof HTMLElement ? el : null;
  }

  /**
   * @param {string} selector CSS selector.
   * @returns {HTMLButtonElement} Matching button element.
   * @throws {Error} When the element is missing.
   */
  function requiredButton(selector) {
    const el = document.querySelector(selector);
    if (!(el instanceof HTMLButtonElement)) throw new Error("Missing button " + selector);
    return el;
  }

  /**
   * @param {string} selector CSS selector.
   * @returns {HTMLInputElement} Matching input element.
   * @throws {Error} When the element is missing.
   */
  function requiredInput(selector) {
    const el = document.querySelector(selector);
    if (!(el instanceof HTMLInputElement)) throw new Error("Missing input " + selector);
    return el;
  }

  /**
   * @param {string} selector CSS selector.
   * @returns {HTMLElement[]} All matching HTML elements.
   */
  function allEls(selector) {
    /** @type {HTMLElement[]} */
    const out = [];
    for (const el of Array.from(document.querySelectorAll(selector))) {
      if (el instanceof HTMLElement) out.push(el);
    }
    return out;
  }

  const panelEl = requiredEl("#nav-panel");
  const connDot = requiredEl("#conn-dot");
  const connLabel = requiredEl("#conn-label");
  const selEl = requiredEl("#function-selector");
  const toggleEl = optionalEl("#pos-update");
  const syncMeterEl = optionalEl("#sync-meter");

  const winEls = allEls(".win");
  /** @type {Record<string, HTMLElement>} */
  const lampEls = {};
  for (const el of allEls(".lamp[data-lamp]")) {
    const name = el.dataset.lamp;
    if (name) lampEls[name] = el;
  }
  /** @type {Record<string, HTMLElement>} */
  const flagEls = {};
  for (const el of allEls(".win-flag[data-flag]")) {
    const name = el.dataset.flag;
    if (name) flagEls[name] = el;
  }
  const selBtns = allEls(".sel-lbl");
  const posBtns = allEls("[data-pos]");
  const knobEls = allEls(".knob");

  /* ------------------------------------------------------------------ */
  /* State                                                               */
  /* ------------------------------------------------------------------ */
  /**
   * @typedef {Object} DrumRecord
   * @property {F4EWheelName} wheel Wheel key.
   * @property {number} place Drum place (0 = least significant).
   * @property {number} radix Digit modulus at this place.
   * @property {number} stripBase Strip index that sits at digit position 0.
   * @property {HTMLDivElement} el Drum element (relative dial root).
   * @property {HTMLDivElement} strip Digit strip.
   * @property {HTMLElement[]} digits Strip digit elements.
   * @property {number} shown Digit position currently painted.
   * @property {number} raf Animation frame handle (0 when idle).
   * @property {number} stateDigit Digit reported by the cockpit.
   * @property {number} overlay Optimistic digit offset over stateDigit.
   * @property {number} expected Expected telemetry digit for overlay clearing.
   * @property {number} baseStateDigit stateDigit when overlay was locked.
   * @property {number} overlayAt Timestamp when overlay was locked.
   * @property {boolean} dragging True during an active Wheel gesture.
   * @property {boolean} freeRoll True for a mouse-wheel notch (animate on commit).
   * @property {number} baseDigit Whole digit at gesture start.
   * @property {number} dragFrac Fractional drag position.
   * @property {number} acc Accumulated fractional steps of the gesture.
   * @property {number} sent Whole steps already sent in this gesture.
   * @property {number} carry Last carried overflow applied to higher drums.
   * @property {number[]} startDigits Snapshot of all wheel digits at gesture start.
   * @property {MountedWheel | null} handle Shared relative-dial handle.
   */

  /**
   * @typedef {Object} DriveRecord
   * @property {string} digits Typed digits held on the display.
   * @property {string} flag Short hemisphere label.
   * @property {string} flagLong Long hemisphere label.
   * @property {number | null} flagIdx Hemisphere index (0 positive, 1 negative).
   * @property {number} until Timestamp when the optimistic drive expires.
   */

  /**
   * @typedef {Object} EntryMeta
   * @property {string} title Dialog title.
   * @property {"dm" | "deg"} kind Degrees+minutes counter or direct degrees.
   * @property {number} [maxDeg] Largest legal degrees value for dm wheels.
   * @property {number} [max] Largest legal direct value for deg wheels.
   * @property {string[]} [flag] Compact hemisphere labels.
   * @property {string[]} [flagLong] Long hemisphere labels.
   * @property {number} [cycle] Counter wrap cycle while the hemisphere is high.
   * @property {number} chunk Maximum least units per command burst chunk.
   * @property {string} hint Placeholder / example hint.
   */

  /** @type {DrumRecord[]} One entry per drum digit. */
  const drums = [];
  /** @type {Record<string, DrumRecord>} Keyed by "<wheel>:<place>". */
  const drumByKey = {};

  let connectedNow = false;
  let selIndex = 0;
  let puIndex = 1;
  /** True while the spring-loaded FIX position is being held down. */
  let puHeld = false;
  /** @type {number} Timer that releases a wheel/keyboard FIX pulse. */
  let puFixTimer = 0;

  /** Latest telemetry hemisphere flag per wheel (true = SOUTH / WEST / W). */
  /** @type {Record<string, boolean>} */
  const flagHighNow = {};
  /** @type {Record<string, DriveRecord>} */
  const drives = {};
  /** Knob cumulative rotation in degrees keyed by wheel. @type {Record<string, number>} */
  const knobAngles = {};
  /** @type {Record<string, HTMLElement>} */
  const knobByWheel = {};
  for (const el of knobEls) {
    const wheel = el.dataset.knob;
    if (wheel) knobByWheel[wheel] = el;
  }

  /** @type {Record<string, boolean>} */
  const downState = {};
  /** @type {Record<string, boolean>} */
  const pointerHold = {};
  /** @type {Record<string, number>} */
  const pulseTimers = {};

  /** @type {Record<string, DisplayHandle>} */
  const lampDisplays = {};

  /* ------------------------------------------------------------------ */
  /* Small helpers                                                       */
  /* ------------------------------------------------------------------ */
  /**
   * @param {number} v Value.
   * @param {number} m Modulus.
   * @returns {number} Non-negative remainder.
   */
  function mod(v, m) {
    return ((v % m) + m) % m;
  }

  /**
   * @param {number} v Value.
   * @returns {number} Non-negative remainder modulo 10.
   */
  function mod10(v) {
    return mod(v, 10);
  }

  /**
   * @param {number} v Value.
   * @param {number} lo Lower bound.
   * @param {number} hi Upper bound.
   * @returns {number} Clamped value.
   */
  function clamp(v, lo, hi) {
    return Math.max(lo, Math.min(hi, v));
  }

  /** @returns {number} Current panel em size in CSS pixels. */
  function emPx() {
    return parseFloat(getComputedStyle(panelEl).fontSize) || 10;
  }

  /** @param {string} state Shared switch position. @returns {number} F-4E index 0..2. */
  function switchIndexForState(state) {
    return state === "up" ? 2 : state === "down" ? 0 : 1;
  }

  /** @param {number} idx F-4E index 0..2. @returns {"up"|"center"|"down"} Shared switch position. */
  function switchStateForIndex(idx) {
    return idx === 2 ? "up" : idx === 0 ? "down" : "center";
  }

  /* ------------------------------------------------------------------ */
  /* Primitive mounts (shared library)                                   */
  /* ------------------------------------------------------------------ */
  /**
   * @param {HTMLElement} el Control root with data-gp-type and data-gp-id.
   * @param {PrimitiveHandlers} [handlers] Input callbacks.
   * @returns {MountedWheel} Mounted wheel/dial handle.
   */
  function mountWheel(el, handlers) {
    const handle = mount(el, handlers);
    if (!("isMoving" in handle)) throw new TypeError("Expected a wheel primitive");
    return handle;
  }

  /**
   * @param {HTMLElement} el Control root with data-gp-type and data-gp-id.
   * @param {PrimitiveHandlers} [handlers] Input callbacks.
   * @returns {DisplayHandle} Mounted visual/contact handle.
   */
  function mountDisplay(el, handlers) {
    const handle = mount(el, handlers);
    if ("isMoving" in handle) throw new TypeError("Expected a display primitive");
    return handle;
  }

  const gaugeHandle = syncMeterEl ? mountDisplay(syncMeterEl) : null;

  for (const [name, el] of Object.entries(lampEls)) {
    lampDisplays[name] = mountDisplay(el);
  }

  /** Selector gesture bookkeeping for tap-to-advance vs drag-to-detent. */
  let selStartIndex = 0;
  let selChanged = false;

  const selectorHandle = mountDisplay(selEl, {
    onPress: (position) => {
      if (typeof position !== "number") return;
      selStartIndex = selIndex;
      selChanged = false;
    },
    /** @param {ContactPosition | null} position @param {MouseEvent} event */
    onSelect: (position, event) => {
      if (typeof position !== "number") return;
      if (!(event instanceof PointerEvent)) {
        requestSelector(position);
        return;
      }
      if (position !== selIndex) {
        selChanged = true;
        requestSelector(position);
      }
    },
    onRelease: (position, _event, cancelled) => {
      if (cancelled) return;
      if (!selChanged && typeof position === "number" && position === selStartIndex) {
        requestSelector(selIndex + 1);
      }
    },
  });

  const toggleHandle = toggleEl
    ? mountDisplay(toggleEl, {
        onSelect: (position) => {
          if (typeof position !== "string") return;
          if (position === "down") holdFix();
          else if (position === "up") latchToggle(2);
          else if (position === "center") latchToggle(1);
        },
        onSwitchRelease: (position, _event, _cancelled) => {
          if (position === "down") releaseFix();
        },
      })
    : null;

  const selectorSync = sync({
    mode: "optimistic",
    initial: 0,
    timeoutMs: POSITION_TIMEOUT_MS,
    render: (index) => renderSelector(index),
    send: (index) => sendMsg({ type: "f4e_selector", value: index }),
  });

  const toggleSync = toggleEl
    ? sync({
        mode: "optimistic",
        initial: "center",
        timeoutMs: POSITION_TIMEOUT_MS,
        render: (state) => {
          // While the spring-loaded FIX end is held, keep the lever visible at
          // FIX even if the optimistic grace timer or a stale report expires.
          if (puHeld) renderToggle(0);
          else renderToggle(switchIndexForState(state));
        },
        send: (state) => sendMsg({
          type: "f4e_switch",
          control: "position_update",
          value: switchIndexForState(state),
        }),
      })
    : null;

  /* ------------------------------------------------------------------ */
  /* WebSocket                                                           */
  /* ------------------------------------------------------------------ */
  const socket = window.GlassPad.createSocket("/aircraft/f4e/ws", {
    onOpen: () => {
      updateConnectionUi(false, false, "");
      sendMsg({ type: "select_channel", channel: "wso" });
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
   * Send a JSON message over the active WebSocket connection.
   * @param {object} payload Message object to transmit.
   */
  function sendMsg(payload) {
    socket.send(payload);
  }

  /* ------------------------------------------------------------------ */
  /* Layout scaling                                                      */
  /* ------------------------------------------------------------------ */
  /* The board box and its --u design-pixel scale come from the shared
     Layer-2/Layer-3 CSS (`.gp-stage > .gp-panel`, `--gp-aspect` / `--u`),
     and the shared Wheel primitive measures drag travel per gesture from
     `--gp-click-travel`, so no viewport maths or pxPerStep overrides live
     here any more. */

  /* ------------------------------------------------------------------ */
  /* Drum construction and painting                                      */
  /* ------------------------------------------------------------------ */

  /**
   * Snapshot the whole wheel's current digit values (including overlays).
   * @param {F4EWheelName} wheel Wheel key.
   * @returns {number[]} Digits by place, least significant first.
   */
  function captureDigits(wheel) {
    const spec = WHEELS[wheel];
    /** @type {number[]} */
    const out = [];
    for (let p = 0; p < spec.digits; p++) {
      const dd = drumByKey[`${wheel}:${p}`];
      out.push(dd ? Math.round(dd.stateDigit + dd.overlay) : 0);
    }
    return out;
  }

  /**
   * @param {DrumRecord} d Drum record.
   */
  function cancelDrumRaf(d) {
    if (d.raf) {
      cancelAnimationFrame(d.raf);
      d.raf = 0;
    }
  }

  function buildDrums() {
    for (const win of winEls) {
      const wheel = win.dataset.wheel;
      if (!isWheelName(wheel)) continue;
      const spec = WHEELS[wheel];
      const holder = win.querySelector(".drums");
      if (!(holder instanceof HTMLElement)) continue;
      for (let i = 0; i < spec.digits; i++) {
        const place = spec.digits - 1 - i;
        const radix = spec.radices[place] || 10;
        const el = document.createElement("div");
        el.className = "drum";
        el.dataset.wheel = wheel;
        el.dataset.place = String(place);
        el.dataset.gpType = "dial";
        el.dataset.gpId = `drum_${wheel}_${place}`;
        el.dataset.gpAxis = "vertical";
        el.dataset.gpMode = "relative";
        el.dataset.gpFlush = "16";
        const strip = document.createElement("div");
        strip.className = "drum-strip";
        /** @type {HTMLElement[]} */
        const digitEls = [];
        // 30 positions = a whole number of digit cycles for radix 6 or 10.
        for (let k = 0; k < 30; k++) {
          const digit = document.createElement("i");
          digit.textContent = String(k % radix);
          strip.appendChild(digit);
          digitEls.push(digit);
        }
        el.appendChild(strip);
        holder.appendChild(el);
        /** @type {DrumRecord} */
        const rec = {
          wheel,
          place,
          radix,
          // Strip item that sits under the window centre at digit position 0;
          // a whole number of cycles so both neighbours stay on the strip.
          stripBase: Math.floor(15 / radix) * radix,
          el,
          strip,
          digits: digitEls,
          shown: 0,
          raf: 0,
          stateDigit: 0,
          overlay: 0,
          expected: 0,
          baseStateDigit: 0,
          overlayAt: 0,
          dragging: false,
          freeRoll: false,
          baseDigit: 0,
          dragFrac: 0,
          acc: 0,
          sent: 0,
          carry: 0,
          startDigits: [],
          handle: null,
        };
        const mounted = mountWheel(el, {
          onInteractStart: () => beginDrumGesture(rec),
          onInteractStop: () => endDrumGesture(rec),
          onDelta: (motion) => {
            if (!("delta" in motion)) return;
            handleDrumDelta(rec, motion.delta);
          },
        });
        rec.handle = mounted;
        drums.push(rec);
        drumByKey[`${wheel}:${place}`] = rec;
      }
    }
    for (const d of drums) paintDrum(d, false);
  }

  /**
   * @param {DrumRecord} d Drum record.
   */
  function beginDrumGesture(d) {
    if (d.dragging) return;
    // A relative dial reports movement as a fraction of its travel, and a
    // mouse-wheel notch as a fixed fraction of the range.  Scale both so
    // the drag keeps the fixed em-per-detent feel of the drum and one
    // desktop wheel notch still moves exactly one digit.
    const handle = d.handle;
    const span = d.el.getBoundingClientRect().height || (handle ? handle.fullTravelPx : 0);
    if (handle && span > 0) {
      const pxPerDigit = DRUM_SENS_EM * 10;
      handle.stepScale = span / pxPerDigit;
      handle.notchFraction = pxPerDigit / (span * span);
    }
    const baseDigit = Math.round(d.stateDigit + d.overlay);
    cancelDrumRaf(d);
    d.dragging = true;
    // Wheel.isMoving() is false during a desktop mouse-wheel notch (the
    // Wheel handles it synchronously), true during pointer drag/coasting.
    d.freeRoll = !(d.handle && d.handle.isMoving());
    d.baseDigit = baseDigit;
    d.dragFrac = 0;
    d.acc = 0;
    d.sent = 0;
    d.carry = 0;
    d.startDigits = captureDigits(d.wheel);
    d.el.classList.add("active");
    // Amber-ring the window being worked, like the WRCS selected-field frame.
    const win = d.el.closest(".win");
    if (win instanceof HTMLElement) win.classList.add("sel");
    pointerPress(d.wheel, true);
  }

  /**
   * @param {DrumRecord} d Drum record.
   * @param {number} delta Signed fractional detent steps from the Wheel.
   */
  function handleDrumDelta(d, delta) {
    if (!d.dragging) beginDrumGesture(d);
    d.acc += delta;
    const steps = Math.trunc(d.acc);
    const k = steps - d.sent;
    if (k !== 0) {
      d.sent = steps;
      sendWheelDelta(d.wheel, d.place, k);
    }
    if (d.freeRoll) return;
    d.dragFrac = d.acc;
    const total = d.baseDigit + d.acc;
    paintDrumPos(d, total);
    const carry = Math.floor(total / d.radix);
    if (carry !== d.carry) {
      d.carry = carry;
      applyCarry(d.wheel, d.place, d.startDigits, carry);
    }
  }

  /**
   * @param {DrumRecord} d Drum record.
   */
  function endDrumGesture(d) {
    if (!d.dragging) return;
    d.dragging = false;
    d.el.classList.remove("active");
    const win = d.el.closest(".win");
    if (win instanceof HTMLElement && !win.querySelector(".drum.active")) {
      win.classList.remove("sel");
    }
    pointerPress(d.wheel, false);
    // Snap to the whole steps that were actually sent, carrying any
    // overflow into the more significant drums.
    const total = d.baseDigit + Math.trunc(d.acc);
    const q = Math.floor(total / d.radix);
    const r = total - q * d.radix;
    lockOverlay(d, r);
    applyCarry(d.wheel, d.place, d.startDigits, q);
    paintDrum(d, true);
  }

  /**
   * Paint the drum at an arbitrary (fractional) digit position.  The strip
   * itself keeps its linear translateY (one digit per 2.6 em); every digit
   * around the visible centre is additionally wrapped onto the roller
   * cylinder with its own translateY / scaleY.
   * @param {DrumRecord} d Drum record.
   * @param {number} posFloat Absolute digit position (may be fractional).
   */
  function paintDrumPos(d, posFloat) {
    d.shown = posFloat;
    const m = mod(posFloat, d.radix);
    const k0 = d.stripBase + m;
    d.strip.style.transform = `translateY(${(STRIP_TOP_EM - k0 * PITCH_EM).toFixed(3)}em)`;
    const R = ROLLER_R_EM;
    const digits = d.digits;
    for (let k = 0; k < digits.length; k++) {
      const el = digits[k];
      const delta = (k - k0) * PITCH_EM;
      const th = delta / R;
      const c = Math.cos(th);
      const vis = c > 0.03 && Math.abs(k - k0) < 3.2;
      if (!vis) {
        if (el.dataset.vis !== "0") {
          el.style.opacity = "0";
          el.dataset.vis = "0";
        }
        continue;
      }
      const y = R * Math.sin(th);
      el.style.transform = `translateY(${(y - delta).toFixed(3)}em) scaleY(${c.toFixed(3)})`;
      el.style.opacity = "";
      el.dataset.vis = "1";
    }
  }

  /**
   * Roll a drum to a digit position, optionally animating along the shortest
   * way around the cylinder (used for state updates, wheel nudges and drag
   * release; pointer dragging calls paintDrumPos directly).
   * @param {DrumRecord} d Drum record.
   * @param {number} target Target absolute digit position.
   * @param {boolean} animate Whether to animate the roll.
   */
  function rollDrum(d, target, animate) {
    cancelDrumRaf(d);
    if (!animate || d.dragging) {
      paintDrumPos(d, target);
      return;
    }
    const start = d.shown;
    const R = d.radix;
    let delta = mod(target - start, R);
    if (delta > R / 2) delta -= R;
    if (Math.abs(delta) < 0.002) {
      paintDrumPos(d, target);
      return;
    }
    const t0 = performance.now();
    const dur = 190;
    /** @param {number} now Frame timestamp. */
    const step = (now) => {
      const t = Math.min(1, (now - t0) / dur);
      const e = 1 - Math.pow(1 - t, 3);
      paintDrumPos(d, start + delta * e);
      d.raf = t < 1 ? requestAnimationFrame(step) : 0;
    };
    d.raf = requestAnimationFrame(step);
  }

  /**
   * @param {DrumRecord} d Drum record.
   * @param {boolean} animate Whether to animate the roll.
   */
  function paintDrum(d, animate) {
    if (d.dragging) return;
    rollDrum(d, d.stateDigit + d.overlay, animate !== false);
  }

  /**
   * Lock an optimistic overlay so the drum keeps showing the position the
   * user dragged to until the cockpit state confirms it (or times out).
   * @param {DrumRecord} d Drum record.
   * @param {number} absoluteDigit Displayed digit including roll-over.
   */
  function lockOverlay(d, absoluteDigit) {
    d.overlay = absoluteDigit - d.stateDigit;
    d.expected = mod10(absoluteDigit);
    d.baseStateDigit = d.stateDigit;
    d.overlayAt = performance.now();
    if (d.overlay === 0) d.expected = d.stateDigit;
  }

  /**
   * Spin the painted knob by a signed number of detents.
   * @param {string} wheel Wheel key.
   * @param {number} steps Signed detent count.
   */
  function spinKnob(wheel, steps) {
    const el = knobByWheel[wheel];
    if (!el || !steps) return;
    const next = (knobAngles[wheel] || 0) + steps * KNOB_DEG_PER_STEP;
    knobAngles[wheel] = next;
    el.style.setProperty("--knob-rot", `${next}deg`);
  }

  /**
   * Advance the drum at `place` by `steps` with mixed-radix carry through
   * the more significant places: minute ones 9 -> 0 rolls the minute-tens
   * drum up, minute tens 5 -> 0 rolls the degree drum up, and so on.  The
   * optimistic overlay keeps the carried digits on screen until DCS
   * confirms the new counter value.
   * @param {F4EWheelName} wheel Wheel key.
   * @param {number} place Least-significant place of the step.
   * @param {number} steps Signed number of steps.
   */
  function nudgeWheel(wheel, place, steps) {
    const spec = WHEELS[wheel];
    if (!spec || !steps) return;
    let carry = Math.trunc(steps);
    let p = place;
    while (carry !== 0 && p < spec.digits) {
      const d = drumByKey[`${wheel}:${p}`];
      if (!d) break;
      const radix = d.radix;
      const total = Math.round(d.stateDigit + d.overlay) + carry;
      const q = Math.floor(total / radix);
      const r = total - q * radix;
      lockOverlay(d, r);
      paintDrum(d, true);
      carry = q;
      p += 1;
    }
  }

  /**
   * Push a carry from a dragged drum into the more significant digits.
   * @param {F4EWheelName} wheel Wheel key.
   * @param {number} place Place the carry starts after.
   * @param {number[]} startDigits Wheel digit snapshot at gesture start.
   * @param {number} carry Carried overflow.
   */
  function applyCarry(wheel, place, startDigits, carry) {
    const spec = WHEELS[wheel];
    if (!spec) return;
    let c = Math.trunc(carry);
    for (let p = place + 1; p < spec.digits && c !== 0; p++) {
      const dd = drumByKey[`${wheel}:${p}`];
      if (!dd) break;
      const radix = dd.radix;
      const total = (startDigits[p] ?? 0) + c;
      const q = Math.floor(total / radix);
      const r = total - q * radix;
      if (r !== Math.round(dd.stateDigit + dd.overlay)) {
        lockOverlay(dd, r);
        paintDrum(dd, true);
      }
      c = q;
    }
  }

  /**
   * @param {string} wheel Wheel key.
   * @param {number} steps Signed detent count.
   */
  function nudgeLsd(wheel, steps) {
    if (!isWheelName(wheel) || !steps) return;
    nudgeWheel(wheel, 0, steps);
    spinKnob(wheel, steps);
  }

  /**
   * Degree / minute ticks printed above the drum windows, at the exact
   * canvas positions measured on the painted HB_F-4E_INT_WSO_Panels_R
   * artwork (x, y in panel em; 1 em = 2.153 mm).  Every lat window carries
   * two ring/prime pairs (one per SOUTH / NORTH layout), every lon window
   * one pair, and the magnetic-variation window two degree rings - one per
   * EAST / WEST layout, no minute mark because variation reads in whole
   * degrees - 14 marks in total.  All of them are painted on the panel face
   * and therefore stay put when the hemisphere drums roll across.
   * @type {Record<string, Array<[number, number, string]>>}
   */
  const WINDOW_MARKS = {
    mag_var: [
      [14.78, 22.58, "\u00b0"], // between the digits and WEST in the WEST layout
      [20.42, 22.58, "\u00b0"], // after the units digit in the EAST layout
    ],
    pos_lat: [
      [36.85, 23.87, "\u00b0"],
      [41.26, 23.87, "\u2032"],
      [47.68, 23.87, "\u00b0"],
      [51.60, 23.87, "\u2032"],
    ],
    target_lat: [
      [36.59, 52.85, "\u00b0"],
      [40.51, 52.85, "\u2032"],
      [47.44, 52.85, "\u00b0"],
      [52.70, 52.85, "\u2032"],
    ],
    pos_long: [
      [41.43, 39.20, "\u00b0"],
      [49.62, 39.14, "\u2032"],
    ],
    target_long: [
      [41.38, 69.37, "\u00b0"],
      [49.59, 69.43, "\u2032"],
    ],
  };

  /** Degrees/minutes tick marks printed along the top of the drum windows.
   * The standard skin ships the 14 marks as static .gp-strip items inside
   * each window assembly; this fallback appends them only when absent. */
  function applyWindowMarks() {
    if (document.querySelector(".win-mark")) return;
    for (const win of winEls) {
      const wheel = win.dataset.wheel;
      if (!wheel) continue;
      const marks = WINDOW_MARKS[wheel];
      if (!marks) continue;
      for (const [mx, my, ch] of marks) {
        const mark = document.createElement("span");
        mark.className = ch === "\u00b0" ? "win-mark deg" : "win-mark min";
        mark.setAttribute("aria-hidden", "true");
        mark.style.setProperty("--x", mx.toFixed(2));
        mark.style.setProperty("--y", my.toFixed(2));
        panelEl.appendChild(mark);
      }
    }
  }

  /* ------------------------------------------------------------------ */
  /* Outbound commands                                                   */
  /* ------------------------------------------------------------------ */
  /**
   * @param {string} wheel Wheel key.
   * @param {boolean} down New collar contact.
   */
  function setPressDown(wheel, down) {
    if (Boolean(downState[wheel]) === down) return;
    downState[wheel] = down;
    sendMsg({ type: "f4e_press", control: wheel, down });
  }

  /**
   * @param {string} wheel Wheel key.
   * @param {boolean} on Whether the pointer is holding the collar.
   */
  function pointerPress(wheel, on) {
    const spec = WHEELS[/** @type {F4EWheelName} */ (wheel)];
    if (!spec || !spec.press) return;
    if (on) {
      pointerHold[wheel] = true;
      const timer = pulseTimers[wheel];
      if (timer) {
        clearTimeout(timer);
        delete pulseTimers[wheel];
      }
      setPressDown(wheel, true);
    } else {
      pointerHold[wheel] = false;
      if (!pulseTimers[wheel]) setPressDown(wheel, false);
    }
  }

  /**
   * Short press pulse used for wheel/key nudge events on push-to-turn wheels.
   * @param {string} wheel Wheel key.
   */
  function pulsePress(wheel) {
    const spec = WHEELS[/** @type {F4EWheelName} */ (wheel)];
    if (!spec || !spec.press) return;
    if (pointerHold[wheel]) return;
    setPressDown(wheel, true);
    const old = pulseTimers[wheel];
    if (old) clearTimeout(old);
    pulseTimers[wheel] = window.setTimeout(() => {
      delete pulseTimers[wheel];
      if (!pointerHold[wheel]) setPressDown(wheel, false);
    }, 150);
  }

  /**
   * Send one wheel increment batch.
   * @param {F4EWheelName} wheel Wheel key.
   * @param {number} place Least-significant place of the step (0 = 1 unit).
   * @param {number} steps Signed number of steps.
   */
  function sendWheelDelta(wheel, place, steps) {
    const spec = WHEELS[wheel];
    if (!spec || !steps) return;
    const delta = Number((spec.step * spec.weights[place] * steps).toFixed(5));
    if (!delta) return;
    sendMsg({ type: "f4e_wheel", wheel, delta, count: 1 });
  }

  /**
   * Request a selector detent through the optimistic sync binding.
   * @param {number} idx Requested detent index (wraps).
   */
  function requestSelector(idx) {
    const next = mod(Math.trunc(idx), SEL_NAMES.length);
    selectorSync.request(next);
  }

  /** Hold the spring-loaded FIX position (arg 0); release returns to NORMAL. */
  function holdFix() {
    clearTimeout(puFixTimer);
    if (puHeld && puIndex === 0) return;
    puHeld = true;
    toggleSync?.request("down");
  }

  /** Release the spring-loaded FIX position back to NORMAL (arg 0.5). */
  function releaseFix() {
    clearTimeout(puFixTimer);
    if (!puHeld) return;
    puHeld = false;
    if (puIndex === 0) toggleSync?.request("center");
  }

  /**
   * Latch SET (2) or NORMAL (1); both are stable positions in DCS.
   * @param {number} idx Requested stable index (1 or 2).
   */
  function latchToggle(idx) {
    clearTimeout(puFixTimer);
    puHeld = false;
    const next = clamp(Math.trunc(idx), 1, 2);
    if (puIndex !== next) toggleSync?.request(switchStateForIndex(next));
  }

  /**
   * Short FIX pulse for wheel / keyboard input.
   * @param {number} [ms=650] Pulse duration in milliseconds.
   */
  function pulseFix(ms = 650) {
    holdFix();
    clearTimeout(puFixTimer);
    puFixTimer = window.setTimeout(releaseFix, ms);
  }

  /* ------------------------------------------------------------------ */
  /* Visual state renderers                                              */
  /* ------------------------------------------------------------------ */
  /**
   * @param {number} idx Selector index 0..4.
   */
  function renderSelector(idx) {
    const i = clamp(Math.trunc(Number(idx) || 0), 0, SEL_NAMES.length - 1);
    selIndex = i;
    selectorHandle.setState({ index: i });
    selEl.setAttribute("aria-valuenow", String(i));
    selEl.setAttribute("aria-valuetext", SEL_NAMES[i]);
    for (const btn of selBtns) btn.classList.toggle("on", btn.dataset.sel === String(i));
  }

  /**
   * @param {number} idx Position update index 0..2.
   */
  function renderToggle(idx) {
    const i = clamp(Math.trunc(Number(idx) || 0), 0, 2);
    puIndex = i;
    if (!toggleEl || !toggleHandle) return;
    // up = SET (2), center = NORMAL (1), down = FIX (0).  Shared switch.css
    // reveals only the gp-layer-shaft matching data-gp-state.
    toggleHandle.setState({ state: switchStateForIndex(i) });
    toggleEl.setAttribute("aria-valuenow", String(i));
    toggleEl.setAttribute("aria-valuetext", PU_NAMES[i]);
  }

  /**
   * @param {number} value Sync meter reading 0..1.
   * @param {boolean} connected Whether live DCS telemetry is available.
   */
  function renderGauge(value, connected) {
    if (!gaugeHandle) return;
    const v = clamp(Number(value) || 0, 0, 1);
    gaugeHandle.setState({ value: connected ? v : 0.5 });
  }

  /**
   * @param {Record<string, number> | undefined} lights Lamp brightness map.
   */
  function renderLights(lights) {
    const src = lights || {};
    for (const [name, handle] of Object.entries(lampDisplays)) {
      // Pass brightness straight through: the shared lamp fades its
      // .gp-lit layer with --gp-lit (0..1), and data-gp-lit stays the
      // boolean countdown used by tests and the accessible label.
      const raw = Number(src[name]) || 0;
      handle.setState({ lit: raw });
      const el = lampEls[name];
      if (el) {
        el.setAttribute("aria-label", `${name.replace(/_/g, " ")} light ${raw > 0.5 ? "on" : "off"}`);
      }
    }
  }

  /**
   * @param {Record<string, number> | undefined} flags Hemisphere flags per window.
   */
  function renderFlags(flags) {
    const src = flags || {};
    const now = performance.now();
    for (const [name, el] of Object.entries(flagEls)) {
      const pair = FLAG_HIGH[name];
      if (!pair) continue;
      const high = (Number(src[name]) || 0) > 0.5;
      flagHighNow[name] = high;
      // Hold the hemisphere chosen in the direct-entry dialog until the
      // cockpit confirms it (or the drive times out).
      const drv = drives[name];
      const driven = Boolean(drv && drv.flagLong && now <= drv.until);
      const effHigh = driven && typeof drv.flagIdx === "number" ? drv.flagIdx === 1 : high;
      const text = effHigh ? pair[1] : pair[0];
      if (el.textContent !== text) el.textContent = text;
      // SOUTH / WEST / W rolls the flag to the opposite end of the window
      // and shifts the digit drums across (see the skin hemisphere swap rules).
      const win = el.closest(".win");
      if (win instanceof HTMLElement) {
        if (effHigh) win.dataset.flagSide = "high";
        else delete win.dataset.flagSide;
      }
    }
  }

  /**
   * @param {Record<string, number[]> | undefined} drumsState Telemetry drum digits.
   */
  function applyDrums(drumsState) {
    const src = drumsState || {};
    /** @type {Record<string, boolean>} */
    const held = {};
    for (const win of winEls) {
      const wheel = win.dataset.wheel;
      if (!isWheelName(wheel)) continue;
      const arr = src[wheel];
      if (!Array.isArray(arr)) continue;
      const drv = drives[wheel];
      if (drv) {
        // A direct-entry burst is in flight: keep showing the typed value
        // while the cockpit rolls through intermediate positions, and only
        // resume telemetry once it matches the target (or the drive times
        // out so a refused command cannot freeze the drums).
        const reading = arr.join("");
        if (reading !== drv.digits && performance.now() <= drv.until) {
          held[wheel] = true;
          win.dataset.reading = drv.digits;
          continue;
        }
        finishDrive(wheel);
      }
      win.dataset.reading = arr.join("");
    }
    for (const d of drums) {
      if (held[d.wheel]) continue;
      const arr = src[d.wheel];
      if (!Array.isArray(arr)) continue;
      const spec = WHEELS[d.wheel];
      const idx = spec.digits - 1 - d.place;
      const digit = mod10(Math.trunc(Number(arr[idx]) || 0));
      d.stateDigit = digit;
      if (!d.dragging && d.overlay !== 0) {
        const now = performance.now();
        if (digit === d.expected && (digit !== d.baseStateDigit || now - d.overlayAt > 700)) {
          d.overlay = 0;
        } else if (now - d.overlayAt > 900) {
          d.overlay = 0;
        }
      }
      if (!d.dragging) paintDrum(d, true);
    }
  }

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
    panelEl.classList.toggle("offline", !connectedNow);

    selectorSync.setConnected(connectedNow);
    toggleSync?.setConnected(connectedNow);

    if (!state) {
      puHeld = false;
      clearTimeout(puFixTimer);
      for (const w of Object.keys(drives)) finishDrive(w);
      renderGauge(0.5, false);
      return;
    }

    applyDrums(state.drums);
    renderFlags(state.flags);
    renderLights(state.lights);
    renderGauge(state.sync_meter, connectedNow);

    // Selector: optimistic position while a command / report is in flight.
    const sel = clamp(Math.trunc(Number(state.selector) || 0), 0, 4);
    selectorSync.receive(sel);

    // Position update switch: sync handles the optimistic grace, while the
    // render callback keeps FIX down for as long as it is physically held.
    if (toggleSync) {
      const pu = clamp(Math.trunc(Number(state.position_update) || 0), 0, 2);
      toggleSync.receive(switchStateForIndex(pu));
    }
  }

  /* ------------------------------------------------------------------ */
  /* Knob interactions (shared encoder + direct-entry long press) */
  /* ------------------------------------------------------------------ */
  function bindKnobs() {
    for (const knob of knobEls) {
      const wheelRaw = knob.dataset.knob;
      if (!isWheelName(wheelRaw)) continue;
      const wheel = wheelRaw;
      const spec = WHEELS[wheel];

      /** @type {number} */
      let lpTimer = 0;
      /** @type {number | null} */
      let lpPointer = null;
      let lpStartY = 0;

      const cancelLongPress = () => {
        if (lpTimer) {
          clearTimeout(lpTimer);
          lpTimer = 0;
        }
        lpPointer = null;
      };

      /**
       * Send one keyboard detent step.
       * @param {number} steps Signed steps.
       * @param {boolean} withPulse Whether to pulse the push-to-turn collar.
       */
      const tick = (steps, withPulse) => {
        if (withPulse) pulsePress(wheel);
        sendWheelDelta(wheel, 0, steps);
        nudgeLsd(wheel, steps);
      };

      /** @type {MountedWheel | null} */
      let handle = null;

      const onInteractStart = () => {
        if (!handle) return;
        if (handle.isMoving()) {
          knob.classList.add("dragging");
          if (spec.press) {
            knob.classList.add("pressed");
            pointerPress(wheel, true);
          }
        } else {
          // Mouse-wheel notch: Wheel calls start/stop synchronously.
          pulsePress(wheel);
        }
      };

      const onInteractStop = () => {
        knob.classList.remove("dragging", "pressed");
        pointerPress(wheel, false);
      };

      /** @param {WheelMotion} motion Wheel step batch. */
      const onDelta = (motion) => {
        if (!("count" in motion)) return;
        const steps = motion.count;
        if (!steps) return;
        cancelLongPress();
        sendWheelDelta(wheel, 0, steps);
        nudgeLsd(wheel, steps);
      };

      handle = mountWheel(knob, { onInteractStart, onInteractStop, onDelta });

      knob.addEventListener("contextmenu", (ev) => ev.preventDefault());

      // Long press (550 ms without dragging) opens the direct-entry keypad.
      knob.addEventListener("pointerdown", (ev) => {
        if (ev.pointerType === "mouse" && ev.button !== 0) return;
        if (!ev.isPrimary) return;
        cancelLongPress();
        lpPointer = ev.pointerId;
        lpStartY = ev.clientY;
        lpTimer = window.setTimeout(() => {
          lpTimer = 0;
          const id = lpPointer;
          lpPointer = null;
          if (id === null) return;
          // Abort the active dial gesture so no wheel steps are sent.
          try {
            if (knob.hasPointerCapture(id)) knob.releasePointerCapture(id);
          } catch (_err) {
            /* ignore */
          }
          knob.classList.remove("dragging", "pressed");
          pointerPress(wheel, false);
          openKnobEntry(wheel);
        }, LONG_PRESS_MS);
      });

      knob.addEventListener("pointermove", (ev) => {
        if (lpPointer === null || ev.pointerId !== lpPointer) return;
        if (Math.abs(ev.clientY - lpStartY) > 0.45 * emPx()) cancelLongPress();
      });
      knob.addEventListener("pointerup", (ev) => {
        if (lpPointer === ev.pointerId) cancelLongPress();
      });
      knob.addEventListener("pointercancel", cancelLongPress);
      knob.addEventListener("lostpointercapture", cancelLongPress);

      knob.addEventListener("keydown", (ev) => {
        if (ev.key === "ArrowUp" || ev.key === "ArrowRight") {
          ev.preventDefault();
          tick(1, true);
        } else if (ev.key === "ArrowDown" || ev.key === "ArrowLeft") {
          ev.preventDefault();
          tick(-1, true);
        } else if (ev.key === "Enter") {
          ev.preventDefault();
          openKnobEntry(wheel);
        }
      });
    }
  }

  /* ------------------------------------------------------------------ */
  /* Selector extras (wheel, keyboard, printed legend keys)              */
  /* ------------------------------------------------------------------ */
  function bindSelectorExtras() {
    selEl.addEventListener(
      "wheel",
      (ev) => {
        ev.preventDefault();
        const dir = ev.deltaY > 0 ? 1 : ev.deltaY < 0 ? -1 : 0;
        if (dir) requestSelector(selIndex + dir);
      },
      { passive: false }
    );

    selEl.addEventListener("keydown", (ev) => {
      if (ev.key === "ArrowRight" || ev.key === "ArrowUp") {
        ev.preventDefault();
        requestSelector(selIndex + 1);
      } else if (ev.key === "ArrowLeft" || ev.key === "ArrowDown") {
        ev.preventDefault();
        requestSelector(selIndex - 1);
      }
    });

    for (const btn of selBtns) {
      btn.addEventListener("click", () => {
        requestSelector(Number(btn.dataset.sel));
      });
    }
  }

  /* ------------------------------------------------------------------ */
  /* Position update extras (wheel, keyboard, printed SET/FIX keys)      */
  /* ------------------------------------------------------------------ */
  function bindPosButtons() {
    for (const btn of posBtns) {
      const pos = Number(btn.dataset.pos);
      if (pos === 0) {
        // FIX legend: momentary hold, releases to NORMAL (same as the lever).
        // Its press state goes through the shared button display so the skin
        // can key on data-gp-state="down".
        let held = false;
        /** @type {DisplayHandle | undefined} */
        let handle;
        const press = () => {
          held = true;
          handle?.setState({ state: "down" });
          holdFix();
        };
        const release = () => {
          if (!held) return;
          held = false;
          handle?.setState({ state: "up" });
          releaseFix();
        };
        handle = mountDisplay(btn, {
          onPress: press,
          onRelease: release,
        });
        btn.addEventListener("keydown", (ev) => {
          if ((ev.key === " " || ev.key === "Enter") && !ev.repeat) {
            ev.preventDefault();
            press();
          }
        });
        btn.addEventListener("keyup", (ev) => {
          if (ev.key === " " || ev.key === "Enter") {
            ev.preventDefault();
            release();
          }
        });
        btn.addEventListener("blur", release);
      } else if (pos === 1 || pos === 2) {
        /** @type {DisplayHandle | undefined} */
        let handle;
        handle = mountDisplay(btn, {
          onPress: () => {
            handle?.setState({ state: "down" });
            latchToggle(pos);
          },
          onRelease: () => handle?.setState({ state: "up" }),
        });
        // Keyboard activation produces a detail-0 click without pointerdown.
        btn.addEventListener("keydown", (ev) => {
          if ((ev.key === " " || ev.key === "Enter") && !ev.repeat) {
            handle?.setState({ state: "down" });
          }
        });
        btn.addEventListener("keyup", () => handle?.setState({ state: "up" }));
        btn.addEventListener("blur", () => handle?.setState({ state: "up" }));
        btn.addEventListener("click", (ev) => {
          if (ev.detail === 0) latchToggle(pos);
        });
      }
    }
  }

  function bindToggleExtras() {
    if (!toggleEl) return;
    toggleEl.addEventListener(
      "wheel",
      (ev) => {
        ev.preventDefault();
        const dir = ev.deltaY < 0 ? 1 : ev.deltaY > 0 ? -1 : 0;
        if (!dir || puHeld) return;
        if (dir > 0) latchToggle(2); // up = SET (latched)
        else pulseFix(); // down = brief FIX, then springs to NORMAL
      },
      { passive: false }
    );

    toggleEl.addEventListener("keydown", (ev) => {
      if (ev.key === "ArrowUp" || ev.key === "ArrowRight") {
        ev.preventDefault();
        latchToggle(2);
      } else if (ev.key === "ArrowDown" || ev.key === "ArrowLeft") {
        ev.preventDefault();
        if (!ev.repeat) holdFix();
      }
    });
    toggleEl.addEventListener("keyup", (ev) => {
      if (ev.key === "ArrowDown" || ev.key === "ArrowLeft") {
        ev.preventDefault();
        releaseFix();
      }
    });
    toggleEl.addEventListener("blur", releaseFix);
  }

  /* ------------------------------------------------------------------ */
  /* Direct knob entry (long-press keypad)                               */
  /* ------------------------------------------------------------------ */

  /**
   * Per-wheel direct-entry description.
   *  kind   "dm"  — degrees+minutes counter (DDMM / DDDMM); "deg" — 3-digit
   *               counter reading degrees (knots for wind_mag) directly.
   *  maxDeg / max  largest legal reading.
   *  flag   compact hemisphere labels; index 1 is the negative direction
   *         (matches FLAG_HIGH, where the high flag is SOUTH / WEST / W).
   *  cycle  number of least units the cockpit counter wraps at while the
   *         hemisphere flag is high: the DCS drums hold the complement of
   *         the magnitude (e.g. S 01°00′ reads 99°00′ S, W 01°00′ reads
   *         119°00′ W), so targets and typed values must use the same raw
   *         counter value when crossing zero.
   *  chunk  maximum least-significant units per command; keeps each
   *         command delta within ~10 knob turns, which the cockpit
   *         counter accepts exactly (measured).
   * @type {Record<F4EWheelName, EntryMeta>}
   */
  const ENTRY = {
    mag_var: { title: "MAGNETIC VARIATION", kind: "deg", max: 180, flag: ["E", "W"], flagLong: ["EAST", "WEST"], cycle: 360, chunk: 10, hint: "DEGREES 000–180 · 003 = 3°" },
    wind_dir: { title: "WIND DIRECTION", kind: "deg", max: 360, chunk: 360, hint: "DEGREES 000–360 · 270 = 270°" },
    wind_mag: { title: "WIND SPEED", kind: "deg", max: 100, chunk: 100, hint: "KNOTS 000–100 · 018 = 18 KT" },
    pos_lat: { title: "POSITION LATITUDE", kind: "dm", maxDeg: 90, flag: ["N", "S"], flagLong: ["NORTH", "SOUTH"], cycle: 6000, chunk: 300, hint: "DDMM · 3512 = 35°12′" },
    target_lat: { title: "TARGET LATITUDE", kind: "dm", maxDeg: 90, flag: ["N", "S"], flagLong: ["NORTH", "SOUTH"], cycle: 6000, chunk: 100, hint: "DDMM · 3512 = 35°12′" },
    pos_long: { title: "POSITION LONGITUDE", kind: "dm", maxDeg: 180, flag: ["E", "W"], flagLong: ["E", "W"], cycle: 7200, chunk: 300, hint: "DDDMM · 07532 = 75°32′" },
    target_long: { title: "TARGET LONGITUDE", kind: "dm", maxDeg: 180, flag: ["E", "W"], flagLong: ["E", "W"], cycle: 7200, chunk: 200, hint: "DDDMM · 07532 = 75°32′" },
  };

  /**
   * @typedef {Object} ParseResult
   * @property {string} error Error message, empty when valid.
   * @property {number} units Unsigned reading (minutes for dm, units for deg).
   */

  /**
   * @typedef {Object} SignedReading
   * @property {number[]} digits Displayed digits, most significant first.
   * @property {number} units Unsigned reading.
   * @property {number} signed Signed reading (negative when hemisphere high).
   */

  /**
   * Digits currently shown on a wheel (most significant first), including
   * any optimistic overlay so the dialog starts from what the user sees.
   * @param {F4EWheelName} wheel Wheel key.
   * @returns {number[]} Digit values.
   */
  function wheelDigitsNow(wheel) {
    const spec = WHEELS[wheel];
    /** @type {number[]} */
    const out = [];
    for (let p = spec.digits - 1; p >= 0; p--) {
      const d = drumByKey[`${wheel}:${p}`];
      out.push(d ? mod(Math.round(d.stateDigit + d.overlay), d.radix) : 0);
    }
    return out;
  }

  /**
   * Positional weight of each place derived from the digit radices
   * (place 0 = 1, minutes tens = 10, degrees = 60, ...).
   * @param {WheelSpec} spec Wheel specification.
   * @returns {number[]} Weights least significant first.
   */
  function placeWeights(spec) {
    /** @type {number[]} */
    const out = [];
    let w = 1;
    for (let p = 0; p < spec.digits; p++) {
      out.push(w);
      w *= spec.radices[p] || 10;
    }
    return out;
  }

  /**
   * Unsigned counter reading (minutes for dm wheels, degrees/knots otherwise).
   * @param {F4EWheelName} wheel Wheel key.
   * @param {number[]} digits Digits most significant first.
   * @returns {number} Unsigned reading.
   */
  function wheelUnits(wheel, digits) {
    const spec = WHEELS[wheel];
    const weights = placeWeights(spec);
    let total = 0;
    for (let i = 0; i < spec.digits; i++) {
      total += digits[i] * (weights[spec.digits - 1 - i] ?? 0);
    }
    return total;
  }

  /**
   * Current reading with the hemisphere sign applied (NORTH/EAST = +).
   * When a hemisphere flag is high the cockpit drums hold the complement
   * of the magnitude (raw counter = cycle - |reading|), so undo that to
   * get the signed angle the knob commands actually travel in.
   * @param {F4EWheelName} wheel Wheel key.
   * @returns {SignedReading} Current reading.
   */
  function wheelSignedNow(wheel) {
    const digits = wheelDigitsNow(wheel);
    const units = wheelUnits(wheel, digits);
    const meta = ENTRY[wheel];
    const cycle = meta && meta.cycle;
    const signed = cycle && meta.flag && flagHighNow[wheel] ? units - cycle : units;
    return { digits, units, signed };
  }

  /**
   * Counter digits (MSB first) for an unsigned reading.
   * @param {F4EWheelName} wheel Wheel key.
   * @param {number} units Unsigned reading.
   * @returns {number[]} Digits most significant first.
   */
  function targetDigits(wheel, units) {
    const spec = WHEELS[wheel];
    const weights = placeWeights(spec);
    const value = wheel === "wind_dir" ? mod(units, 360) : units;
    /** @type {number[]} */
    const out = [];
    for (let p = spec.digits - 1; p >= 0; p--) {
      out.push(Math.floor(value / (weights[p] ?? 1)) % (spec.radices[p] || 10));
    }
    return out;
  }

  /**
   * Raw counter reading the cockpit lands on for a signed value. The drums
   * wrap at the counter cycle (360 for wind direction, 100°/120° for
   * hemisphere wheels), so S 01°00′ lands on 99°00′ S etc.
   * @param {F4EWheelName} wheel Wheel key.
   * @param {number} signedUnits Signed reading.
   * @returns {number} Raw counter value.
   */
  function cockpitRaw(wheel, signedUnits) {
    const meta = ENTRY[wheel];
    if (wheel === "wind_dir") return mod(signedUnits, 360);
    if (meta && meta.cycle) return mod(signedUnits, meta.cycle);
    return signedUnits;
  }

  /**
   * Parse typed text into an unsigned reading.
   * dm wheels accept bare digits (DDMM / DDDMM), separated degrees+minutes
   * ("35 12", "35°12′") and decimal degrees ("35.2").
   * @param {F4EWheelName} wheel Wheel key.
   * @param {string | number | null | undefined} raw Typed text.
   * @returns {ParseResult} Parsed reading or error message.
   */
  function parseEntry(wheel, raw) {
    const meta = ENTRY[wheel];
    const text = String(raw == null ? "" : raw)
      .trim()
      .replace(/[，,]/g, ".")
      .replace(/[′’']/g, "'");
    if (!text) return { error: meta.hint, units: 0 };
    if (meta.kind === "dm") {
      const maxDeg = meta.maxDeg ?? 90;
      let deg;
      let min;
      if (/^\d+\s*\.\s*\d+$/.test(text)) {
        const v = parseFloat(text.replace(/\s+/g, ""));
        deg = Math.floor(v);
        min = Math.round((v - deg) * 60);
        if (min >= 60) {
          deg += 1;
          min -= 60;
        }
      } else if (/^\d+$/.test(text)) {
        const width = maxDeg >= 180 ? 5 : 4;
        if (text.length > width) return { error: "TOO MANY DIGITS", units: 0 };
        const padded = text.padStart(width, "0");
        deg = parseInt(padded.slice(0, width - 2), 10);
        min = parseInt(padded.slice(-2), 10);
      } else {
        const parts = text
          .replace(/[°dD]/g, " ")
          .replace(/'/g, " ")
          .replace(/\s+/g, " ")
          .trim()
          .split(" ");
        if (parts.length < 1 || parts.length > 2 || !parts.every((p) => /^\d+$/.test(p))) {
          return { error: "USE DDMM OR DD°MM′", units: 0 };
        }
        deg = parseInt(parts[0], 10);
        min = parts[1] ? parseInt(parts[1], 10) : 0;
      }
      if (min > 59) return { error: "MINUTES MUST BE 00–59", units: 0 };
      if (deg > maxDeg || (deg === maxDeg && min > 0)) {
        return { error: `MAX ${maxDeg}°00′`, units: 0 };
      }
      return { error: "", units: deg * 60 + min };
    }
    if (!/^\d{1,3}$/.test(text)) return { error: "DIGITS ONLY (0–9)", units: 0 };
    const n = parseInt(text, 10);
    const max = meta.max ?? 360;
    if (n > max) return { error: `MAX ${max}`, units: 0 };
    return { error: "", units: n };
  }

  /**
   * Human-readable reading for the NOW line and the preview.
   * @param {F4EWheelName} wheel Wheel key.
   * @param {number} units Unsigned reading.
   * @param {number} flagIdx Hemisphere index.
   * @returns {string} Formatted reading.
   */
  function formatReading(wheel, units, flagIdx) {
    const meta = ENTRY[wheel];
    const flag = meta.flag ? " " + (meta.flagLong || meta.flag)[flagIdx] : "";
    if (meta.kind === "dm") {
      const deg = Math.floor(units / 60);
      const min = units % 60;
      return `${deg}°${String(min).padStart(2, "0")}′${flag}`;
    }
    const body = String(units).padStart(WHEELS[wheel].digits, "0");
    return body + (wheel === "wind_mag" ? " KT" : "°") + flag;
  }

  /**
   * Signed step count between two readings; wind direction takes the
   * shorter way round its 360° dial.
   * @param {F4EWheelName} wheel Wheel key.
   * @param {number} targetSigned Target signed reading.
   * @param {number} currentSigned Current signed reading.
   * @returns {number} Signed step delta.
   */
  function entryDelta(wheel, targetSigned, currentSigned) {
    let d = targetSigned - currentSigned;
    if (wheel === "wind_dir") d = mod(d + 180, 360) - 180;
    return d;
  }

  /**
   * Roll every drum of a wheel to the typed digits and hold them there
   * until telemetry confirms the burst (or the drive times out).
   * @param {F4EWheelName} wheel Wheel key.
   * @param {number[]} digits Digits most significant first.
   * @param {number} flagIdx Hemisphere index.
   */
  function driveDisplay(wheel, digits, flagIdx) {
    const spec = WHEELS[wheel];
    const meta = ENTRY[wheel];
    /** @type {DriveRecord} */
    const drv = {
      digits: digits.join(""),
      flag: meta.flag ? meta.flag[flagIdx] : "",
      flagLong: meta.flag ? (meta.flagLong || meta.flag)[flagIdx] : "",
      flagIdx: meta.flag ? flagIdx : null,
      until: performance.now() + 2800,
    };
    drives[wheel] = drv;
    for (let p = 0; p < spec.digits; p++) {
      const d = drumByKey[`${wheel}:${p}`];
      if (!d) continue;
      const target = digits[spec.digits - 1 - p];
      if (target === undefined) continue;
      cancelDrumRaf(d);
      d.overlay = target - d.stateDigit;
      d.expected = mod10(target);
      d.baseStateDigit = d.stateDigit;
      d.overlayAt = performance.now();
      rollDrum(d, target, true);
    }
    for (const win of winEls) {
      if (win.dataset.wheel === wheel) win.dataset.reading = drv.digits;
    }
  }

  /**
   * @param {string} wheel Wheel key.
   */
  function finishDrive(wheel) {
    if (!isWheelName(wheel) || !drives[wheel]) return;
    delete drives[wheel];
    const spec = WHEELS[wheel];
    for (let p = 0; p < spec.digits; p++) {
      const d = drumByKey[`${wheel}:${p}`];
      if (!d) continue;
      d.overlay = 0;
      d.expected = d.stateDigit;
    }
  }

  /**
   * Spin the painted knob by an arbitrary angle (positive = clockwise).
   * @param {string} wheel Wheel key.
   * @param {number} deg Angle in degrees.
   */
  function spinKnobBy(wheel, deg) {
    const el = knobByWheel[wheel];
    if (!el || !deg) return;
    const next = (knobAngles[wheel] || 0) + deg;
    knobAngles[wheel] = next;
    el.style.setProperty("--knob-rot", `${next}deg`);
  }

  /**
   * Send the wheel difference as a burst of cockpit commands. Each chunk
   * stays within ~10 knob turns, which the cockpit accepts exactly. Push-
   * to-turn wheels are held down for the whole burst (their counter only
   * moves while the collar is pressed).
   * @param {F4EWheelName} wheel Wheel key.
   * @param {number} deltaUnits Signed least-unit difference.
   * @returns {Promise<void>} Resolves after the burst is sent.
   */
  async function sendEntrySteps(wheel, deltaUnits) {
    const spec = WHEELS[wheel];
    const meta = ENTRY[wheel];
    const dir = deltaUnits < 0 ? -1 : 1;
    let remaining = Math.abs(Math.trunc(deltaUnits));
    if (remaining <= 0) return;
    if (spec.press) {
      setPressDown(wheel, true);
      await new Promise((resolve) => setTimeout(resolve, 70));
    }
    while (remaining > 0) {
      const n = Math.min(remaining, meta.chunk);
      const delta = Number((spec.step * n * dir).toFixed(6));
      if (delta) sendMsg({ type: "f4e_wheel", wheel, delta, count: 1 });
      remaining -= n;
      if (remaining > 0) await new Promise((resolve) => setTimeout(resolve, 12));
    }
    if (spec.press) {
      await new Promise((resolve) => setTimeout(resolve, 70));
      setPressDown(wheel, false);
    }
  }

  /* ---- dialog wiring ------------------------------------------------- */
  const entryEl = requiredEl("#knob-entry");
  const entryTitleEl = requiredEl("#entry-title");
  const entryNowEl = requiredEl("#entry-now");
  const entryInputEl = requiredInput("#entry-input");
  const entryFlagEl = requiredButton("#entry-flag");
  const entryPreviewEl = requiredEl("#entry-preview");
  const entrySetEl = requiredButton("#entry-set");
  const entryCancelEl = requiredButton("#entry-cancel");
  const entryCloseEl = requiredButton("#entry-close");
  const entryKeysEl = requiredEl("#entry-keys");

  /**
   * @typedef {Object} EntryState
   * @property {F4EWheelName} wheel Wheel key being edited.
   * @property {EntryMeta} meta Entry metadata.
   * @property {number} flagIdx Hemisphere index (0/1).
   * @property {boolean} hasFlag Whether this wheel has a hemisphere flag.
   */

  /** @type {EntryState | null} */
  let entryState = null;
  /** @type {HTMLElement | null} */
  let entryReturnFocus = null;

  function updateEntryPreview() {
    if (!entryState) return;
    const { wheel, meta, flagIdx, hasFlag } = entryState;
    const raw = entryInputEl.value;
    if (!raw.trim()) {
      entryPreviewEl.className = "entry-preview";
      entryPreviewEl.textContent = meta.hint;
      entrySetEl.disabled = true;
      return;
    }
    const parsed = parseEntry(wheel, raw);
    if (parsed.error) {
      entryPreviewEl.className = "entry-preview err";
      entryPreviewEl.textContent = parsed.error;
      entrySetEl.disabled = true;
      return;
    }
    entryPreviewEl.className = "entry-preview ok";
    entryPreviewEl.textContent = "→ " + formatReading(wheel, parsed.units, hasFlag ? flagIdx : 0);
    entrySetEl.disabled = false;
  }

  /**
   * @param {F4EWheelName} wheel Wheel whose value should be typed.
   */
  function openKnobEntry(wheel) {
    const meta = ENTRY[wheel];
    if (!meta) return;
    if (entryState) closeKnobEntry(false);
    const cur = wheelSignedNow(wheel);
    const hasFlag = Boolean(meta.flag);
    const flagIdx = hasFlag && flagHighNow[wheel] ? 1 : 0;
    entryState = { wheel, meta, flagIdx, hasFlag };
    entryTitleEl.textContent = meta.title;
    entryNowEl.textContent = "NOW " + formatReading(wheel, cur.units, flagIdx);
    entryFlagEl.hidden = !hasFlag;
    if (hasFlag) {
      entryFlagEl.textContent = meta.flag ? meta.flag[flagIdx] : "";
      entryFlagEl.classList.toggle("alt", flagIdx === 1);
      const longName = (meta.flagLong || meta.flag || [])[flagIdx] || "";
      entryFlagEl.setAttribute("aria-label", `Hemisphere ${longName} — tap to flip`);
    }
    entryInputEl.value = "";
    entryInputEl.placeholder = cur.digits.join("");
    entryInputEl.setAttribute("aria-label", `${meta.title} value`);
    updateEntryPreview();
    entryReturnFocus = knobByWheel[wheel] || null;
    entryEl.hidden = false;
    window.setTimeout(() => {
      if (!entryState) return;
      entryInputEl.focus();
    }, 30);
  }

  /**
   * @param {boolean} refocus Whether to restore focus to the knob.
   */
  function closeKnobEntry(refocus) {
    if (entryEl.hidden) {
      entryState = null;
      return;
    }
    entryEl.hidden = true;
    entryState = null;
    const back = refocus ? entryReturnFocus : null;
    entryReturnFocus = null;
    if (back && typeof back.focus === "function") back.focus();
  }

  function commitKnobEntry() {
    if (!entryState) return;
    const { wheel, meta, flagIdx } = entryState;
    const parsed = parseEntry(wheel, entryInputEl.value);
    if (parsed.error) {
      updateEntryPreview();
      return;
    }
    const cur = wheelSignedNow(wheel);
    const targetSigned = (meta.flag && flagIdx === 1 ? -1 : 1) * parsed.units;
    const deltaUnits = entryDelta(wheel, targetSigned, cur.signed);
    if (deltaUnits !== 0) {
      driveDisplay(wheel, targetDigits(wheel, cockpitRaw(wheel, targetSigned)), flagIdx);
      const spec = WHEELS[wheel];
      spinKnobBy(wheel, clamp(deltaUnits * spec.step * 360, -720, 720));
      void sendEntrySteps(wheel, deltaUnits);
    }
    closeKnobEntry(true);
  }

  function initEntryDialog() {
    entryInputEl.addEventListener("input", updateEntryPreview);
    entryInputEl.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") {
        ev.preventDefault();
        if (!entrySetEl.disabled) commitKnobEntry();
      } else if (ev.key === "Escape") {
        ev.preventDefault();
        closeKnobEntry(true);
      }
    });

    entryKeysEl.addEventListener("pointerdown", (ev) => {
      // Keep focus (and the on-screen keyboard) on the text field.
      if (ev.target instanceof Element && ev.target.closest("button")) ev.preventDefault();
    });
    entryKeysEl.addEventListener("click", (ev) => {
      if (!entryState || !(ev.target instanceof Element)) return;
      const btn = ev.target.closest("button[data-key]");
      if (!(btn instanceof HTMLButtonElement)) return;
      const key = btn.dataset.key;
      if (key === "clear") entryInputEl.value = "";
      else if (key === "back") entryInputEl.value = entryInputEl.value.slice(0, -1);
      else if (key) entryInputEl.value = (entryInputEl.value + key).replace(/[^\d.]/g, "").slice(0, 7);
      updateEntryPreview();
    });

    entryFlagEl.addEventListener("click", () => {
      if (!entryState || !entryState.hasFlag) return;
      const meta = entryState.meta;
      entryState.flagIdx = entryState.flagIdx ? 0 : 1;
      entryFlagEl.textContent = meta.flag ? meta.flag[entryState.flagIdx] : "";
      entryFlagEl.classList.toggle("alt", entryState.flagIdx === 1);
      const longName = (meta.flagLong || meta.flag || [])[entryState.flagIdx] || "";
      entryFlagEl.setAttribute("aria-label", `Hemisphere ${longName} — tap to flip`);
      updateEntryPreview();
    });

    entrySetEl.addEventListener("click", commitKnobEntry);
    entryCancelEl.addEventListener("click", () => closeKnobEntry(true));
    entryCloseEl.addEventListener("click", () => closeKnobEntry(true));
    entryEl.addEventListener("pointerdown", (ev) => {
      if (ev.target === entryEl) closeKnobEntry(true);
    });
    document.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape" && entryState) {
        ev.preventDefault();
        closeKnobEntry(true);
      }
    });
  }

  /* ------------------------------------------------------------------ */
  /* Boot                                                                */
  /* ------------------------------------------------------------------ */
  buildDrums();
  applyWindowMarks();
  bindKnobs();
  bindPosButtons();
  bindSelectorExtras();
  bindToggleExtras();
  initEntryDialog();
  renderGauge(0.5, false);
  renderLights({});
  renderFlags({});
  panelEl.classList.add("offline");

  socket.connect();
})();
