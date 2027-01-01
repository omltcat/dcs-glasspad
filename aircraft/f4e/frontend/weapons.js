/*
 * DCS GlassPad — F-4E Phantom II (WSO) weapons console page.
 *
 * Touch-first front end for the Weapon Release Computer Set and its two
 * companion panels, all fed by the same DCS device 27 telemetry as the
 * navigation page (aircraft/f4e/module.py):
 *  - six WRCS readouts (N/S and E/W distance, altitude range, release
 *    advance, release range, drag coefficient) rendered as mechanical
 *    rollers, each paired with its analog knob (drag / wheel);
 *  - a direct-entry keypad panel: tap a window, type three digits, ENT;
 *    the sign roller of the N/S and E/W windows flips with its own button;
 *  - cursor control: FREEZE / TARGET INSERT / RESET push buttons plus the
 *    spring-loaded ALONG TRACK and CROSS TRACK thumbwheels (hold a half);
 *  - weapon delivery: ACTIVATE, TGT FIND and RANGE two-position switches.
 *
 * Values are optimistic-free: every action sends one WebSocket message and
 * the cockpit telemetry (10 Hz) paints the rollers, lamps and switches.
 */

import {mount} from "/static/shared/primitives.js";

(() => {
  "use strict";

  /** @typedef {"ns" | "ew" | "alt" | "adv" | "rng" | "drag"} FieldName */

  /**
   * @typedef {Object} FieldSpec
   * @property {string} title Field name shown in the direct-entry panel.
   * @property {[string, string]} [sign] Sign roller letters (0 = positive).
   * @property {boolean} [dot] Decimal point between the first two digits.
   */

  /** @type {Record<FieldName, FieldSpec>} */
  const FIELDS = {
    ns: {title: "N/S DISTANCE", sign: ["N", "S"]},
    ew: {title: "E/W DISTANCE", sign: ["E", "W"]},
    alt: {title: "ALT RANGE"},
    adv: {title: "ADVANCE"},
    rng: {title: "RANGE"},
    drag: {title: "DRAG COEFFICIENT", dot: true},
  };

  /** @type {FieldName[]} */
  const FIELD_NAMES = ["ns", "ew", "alt", "adv", "rng", "drag"];

  /** Roller geometry: one digit per 2.6 em, same pitch as the nav page. */
  const PITCH_EM = 2.6;
  const STRIP_TOP_EM = 0.2;
  const STRIP_ITEMS = 30;

  /**
   * @param {string | undefined} value Candidate field name.
   * @returns {value is FieldName} Whether value is a WRCS field.
   */
  function isFieldName(value) {
    return (
      value === "ns" ||
      value === "ew" ||
      value === "alt" ||
      value === "adv" ||
      value === "rng" ||
      value === "drag"
    );
  }

  /* ------------------------------------------------------------------ */
  /* DOM helpers                                                         */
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
   * @param {string} selector CSS selector.
   * @returns {HTMLButtonElement} Matching button.
   * @throws {Error} When the element is missing.
   */
  function requiredButton(selector) {
    const el = document.querySelector(selector);
    if (!(el instanceof HTMLButtonElement)) throw new Error("Missing button " + selector);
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

  const pageEl = requiredEl(".page");
  const connDot = requiredEl("#conn-dot");
  const connLabel = requiredEl("#conn-label");
  const wrcsPanel = requiredEl("#wrcs-panel");
  // Direct-entry keypad (UI aid) is optional: the WSO board no longer has a
  // keypad cell, so these elements may be absent.
  /** @type {HTMLElement | null} */
  const padField = document.querySelector("#pad-field");
  /** @type {HTMLElement | null} */
  const padTyped = document.querySelector("#pad-typed");
  /** @type {HTMLElement | null} */
  const padNow = document.querySelector("#pad-now");
  /** @type {HTMLButtonElement | null} */
  const padSign = document.querySelector("#pad-sign");
  const cursorBtns = allEls(".wrcs-btn[data-btn]");
  const wheelEls = allEls(".wrcs-wheel[data-wheel]");
  const delivRows = allEls(".deliv-row[data-deliv]");

  /**
   * @typedef {Object} DelivCtl
   * @property {string} name Telemetry key (activate / tgt_find / range).
   * @property {HTMLElement} row Row wrapper holding name, legends and lever.
   * @property {HTMLButtonElement} lever Horizontal toggle switch button.
   * @property {HTMLElement[]} legends Printed detent legends, left to right.
   * @property {number} index Shown detent (0 = left, 1 = right).
   * @property {number} applied Last confirmed telemetry detent.
   * @property {number} want Detent the operator has asked for (latest request).
   * @property {number} pendingUntil Deadline (ms) of the in-flight request.
   */

  /** @type {DelivCtl[]} */
  const delivCtls = [];
  const keyBtns = allEls(".pad-key[data-key]");
  /** @type {Record<string, HTMLElement>} */
  const lampEls = {};
  for (const el of allEls(".wrcs-lamp[data-lamp]")) {
    const name = el.dataset.lamp;
    if (name) lampEls[name] = el;
  }

  /** @type {Record<FieldName, HTMLElement>} */
  const winEls = {
    ns: requiredEl('.win[data-field="ns"]'),
    ew: requiredEl('.win[data-field="ew"]'),
    alt: requiredEl('.win[data-field="alt"]'),
    adv: requiredEl('.win[data-field="adv"]'),
    rng: requiredEl('.win[data-field="rng"]'),
    drag: requiredEl('.win[data-field="drag"]'),
  };
  /** @type {Record<FieldName, HTMLElement>} */
  const knobEls = {
    ns: requiredEl('.knob[data-knob="ns"]'),
    ew: requiredEl('.knob[data-knob="ew"]'),
    alt: requiredEl('.knob[data-knob="alt"]'),
    adv: requiredEl('.knob[data-knob="adv"]'),
    rng: requiredEl('.knob[data-knob="rng"]'),
    drag: requiredEl('.knob[data-knob="drag"]'),
  };

  /* ------------------------------------------------------------------ */
  /* Roller construction                                                 */
  /* ------------------------------------------------------------------ */
  /**
   * @typedef {Object} Roller
   * @property {HTMLDivElement} el Roller element (one .drum).
   * @property {HTMLDivElement} strip Item strip.
   * @property {HTMLElement[]} items Strip items (STRIP_ITEMS long).
   * @property {number} radix 10 for digits, 2 for sign letters.
   * @property {number} stripBase Strip index shown for value 0.
   * @property {number} shown Digit currently painted.
   */

  /** @type {Record<FieldName, Roller[]>} */
  const rollers = {ns: [], ew: [], alt: [], adv: [], rng: [], drag: []};

  /**
   * @param {FieldName} field Field key.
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

  for (const field of FIELD_NAMES) {
    const holder = winEls[field].querySelector(".drums");
    if (!(holder instanceof HTMLElement)) continue;
    const spec = FIELDS[field];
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

  /**
   * Show one value on a roller: only the centred item stays visible.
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
  for (const field of FIELD_NAMES) {
    for (const roller of rollers[field]) paintRoller(roller, 0);
  }

  /* ------------------------------------------------------------------ */
  /* State                                                               */
  /* ------------------------------------------------------------------ */
  /** @type {Record<FieldName, number[]>} */
  const curDigits = {
    ns: [0, 0, 0],
    ew: [0, 0, 0],
    alt: [0, 0, 0],
    adv: [0, 0, 0],
    rng: [0, 0, 0],
    drag: [0, 0, 0],
  };
  /** @type {Record<string, number>} */
  const curSigns = {ns: 0, ew: 0};
  /** Knob visual rotation in degrees, keyed by field. @type {Record<string, number>} */
  const knobAngles = {};

  /** @type {FieldName | null} */
  let selected = null;
  /** Typed digits (empty string = "use the displayed value"). */
  let entryText = "";
  /** Target sign index typed for the selected sign field. */
  let entrySign = 0;
  let connectedNow = false;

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
   * @param {FieldName} field Field key.
   * @returns {string} Current three-digit text of the window.
   */
  function digitsText(field) {
    const d = curDigits[field];
    return `${d[0]}${d[1]}${d[2]}`;
  }

  /**
   * @param {FieldName} field Field key.
   * @returns {string} Human-readable current value.
   */
  function formatCurrent(field) {
    const spec = FIELDS[field];
    const digits = digitsText(field);
    if (spec.sign) return `${spec.sign[curSigns[field] || 0]} ${digits}`;
    if (spec.dot) return `${digits.charAt(0)}.${digits.slice(1)}`;
    return digits;
  }

  /** Repaint the direct-entry panel for the current selection. */
  function updateEntryInfo() {
    if (!padField || !padTyped || !padNow || !padSign) return;
    if (!selected) {
      padField.textContent = "SELECT A WINDOW";
      padTyped.textContent = "---";
      padTyped.classList.add("empty");
      padSign.hidden = true;
      padNow.textContent = "TAP A READOUT WINDOW TO EDIT IT";
      return;
    }
    const spec = FIELDS[selected];
    padField.textContent = spec.title;
    padSign.hidden = !spec.sign;
    if (spec.sign) {
      padSign.textContent = spec.sign[entrySign] || spec.sign[0];
      padSign.setAttribute("aria-label", `Sign ${spec.sign[entrySign] || spec.sign[0]} — tap to flip`);
    }
    if (entryText) {
      let shown = entryText;
      if (spec.dot) {
        shown = entryText.length <= 1 ? entryText : `${entryText.charAt(0)}.${entryText.slice(1)}`;
      }
      padTyped.textContent = shown;
      padTyped.classList.remove("empty");
    } else {
      padTyped.textContent = "---";
      padTyped.classList.add("empty");
    }
    padNow.textContent = `NOW  ${formatCurrent(selected)}`;
  }

  /**
   * @param {FieldName} field Field key.
   */
  function selectField(field) {
    selected = field;
    entryText = "";
    entrySign = FIELDS[field].sign ? curSigns[field] || 0 : 0;
    for (const f of FIELD_NAMES) winEls[f].classList.toggle("sel", f === field);
    updateEntryInfo();
  }

  /* ------------------------------------------------------------------ */
  /* State rendering                                                     */
  /* ------------------------------------------------------------------ */
  /**
   * @param {F4EWrcsState["cursor"]} cursor Cursor control readouts.
   */
  function applyCursor(cursor) {
    if (!cursor) return;
    const freezeLit = Number(cursor.freeze_light) > 0.5;
    const insertLit = Number(cursor.insert_light) > 0.5;
    lampEls.freeze?.classList.toggle("on", freezeLit);
    lampEls.insert?.classList.toggle("on", insertLit);
  }

  /**
   * Paint one delivery switch: lever layer and lit detent legend.
   * @param {DelivCtl} ctl Switch control.
   * @param {number} index Detent to show (0 = left, 1 = right).
   */
  function paintDeliv(ctl, index) {
    ctl.index = index;
    ctl.lever.dataset.gpState = index === 0 ? "left" : "right";
    ctl.lever.setAttribute("aria-valuenow", String(index));
    let text = "";
    for (const legend of ctl.legends) {
      const on = legend.dataset.i === String(index);
      legend.classList.toggle("on", on);
      if (on) text = legend.textContent || "";
    }
    ctl.lever.setAttribute("aria-valuetext", text);
    ctl.row.classList.toggle("pending", ctl.pendingUntil > performance.now());
  }

  /**
   * @param {F4EWrcsState["deliv"]} deliv Delivery switch positions.
   */
  function applyDeliv(deliv) {
    if (!deliv) return;
    for (const ctl of delivCtls) {
      const v = Number(deliv[ctl.name]) > 0.5 ? 1 : 0;
      if (v === ctl.want) {
        // Telemetry agrees with the requested detent: the toggle is confirmed.
        ctl.pendingUntil = 0;
        ctl.applied = v;
        paintDeliv(ctl, v);
        continue;
      }
      // Mid-flight snapshots still carry an older detent; keep the optimistic
      // position until telemetry catches up (or the request times out).
      if (ctl.pendingUntil > performance.now()) continue;
      ctl.want = v;
      ctl.applied = v;
      paintDeliv(ctl, v);
    }
  }

  /**
   * @param {F4EWrcsState | undefined} wrcs WRCS telemetry block.
   */
  function applyWrcs(wrcs) {
    if (!wrcs) return;
    const fields = wrcs.fields || {};
    for (const field of FIELD_NAMES) {
      const arr = fields[field];
      if (!Array.isArray(arr)) continue;
      const spec = FIELDS[field];
      const list = rollers[field];
      const offset = spec.sign ? 1 : 0;
      for (let p = 0; p < 3; p++) {
        const d = ((Math.trunc(Number(arr[p]) || 0) % 10) + 10) % 10;
        curDigits[field][p] = d;
        const roller = list[offset + p];
        if (roller && roller.shown !== d) paintRoller(roller, d);
      }
      if (spec.sign) {
        const sign = wrcs.signs && Number(wrcs.signs[field]) > 0.5 ? 1 : 0;
        curSigns[field] = sign;
        const roller = list[0];
        if (roller && roller.shown !== sign) paintRoller(roller, sign);
      }
    }
    applyCursor(wrcs.cursor);
    applyDeliv(wrcs.deliv);
    if (selected) updateEntryInfo();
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
    wrcsPanel.classList.toggle("offline", !connectedNow);
    pageEl.classList.toggle("offline", !connectedNow);
    if (!state) return;
    applyWrcs(state.wrcs);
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
  /* Knobs                                                               */
  /* ------------------------------------------------------------------ */
  /**
   * @param {FieldName} field Field key.
   * @param {number} steps Signed least-digit counts.
   */
  function spinKnob(field, steps) {
    const el = knobEls[field];
    if (!el || !steps) return;
    const next = (knobAngles[field] || 0) + steps * 15;
    knobAngles[field] = next;
    el.style.setProperty("--knob-rot", `${next}deg`);
  }

  /**
   * @param {FieldName} field Field key.
   * @param {number} steps Signed least-digit counts.
   */
  function stepKnob(field, steps) {
    if (!steps) return;
    sendMsg({type: "f4e_wrcs", wheel: field, counts: steps});
    spinKnob(field, steps);
  }

  for (const field of FIELD_NAMES) {
    const knob = knobEls[field];
    const handle = mount(knob, {
      onInteractStart: () => knob.classList.add("dragging"),
      onInteractStop: () => knob.classList.remove("dragging"),
      onDelta: (motion) => {
        if (!("count" in motion)) return;
        stepKnob(field, motion.count);
      },
    });
    if (!("isMoving" in handle)) throw new TypeError("Expected a wheel primitive");
    knob.addEventListener("contextmenu", (ev) => ev.preventDefault());
    knob.addEventListener("keydown", (ev) => {
      if (ev.key === "ArrowUp" || ev.key === "ArrowRight") {
        ev.preventDefault();
        stepKnob(field, 1);
      } else if (ev.key === "ArrowDown" || ev.key === "ArrowLeft") {
        ev.preventDefault();
        stepKnob(field, -1);
      }
    });
  }

  // Step distance is calibrated in CSS (--gp-click-travel) so the shared
  // encoder engine measures it per gesture and it scales with the panel.

  /* ------------------------------------------------------------------ */
  /* Direct entry                                                        */
  /* ------------------------------------------------------------------ */
  /**
   * Commit the typed digits (or just a sign flip) to the selected window.
   */
  function commitEntry() {
    if (!selected) return;
    const field = selected;
    const spec = FIELDS[field];
    let digits = curDigits[field];
    if (entryText) {
      const padded = entryText.padStart(3, "0").slice(-3);
      digits = [Number(padded.charAt(0)), Number(padded.charAt(1)), Number(padded.charAt(2))];
    }
    const current =
      (spec.sign ? (curSigns[field] || 0) * 1000 : 0) + curDigits[field][0] * 100 + curDigits[field][1] * 10 + curDigits[field][2];
    const target =
      (spec.sign ? entrySign * 1000 : 0) + digits[0] * 100 + digits[1] * 10 + digits[2];
    const base = spec.sign ? 2000 : 1000;
    let delta = (((target - current) % base) + base) % base;
    if (delta > base / 2) delta -= base;
    entryText = "";
    updateEntryInfo();
    if (!delta) return;
    sendMsg({type: "f4e_wrcs", wheel: field, counts: delta});
  }

  /**
   * @param {string} key Keypad key: a digit, "clear" or "ent".
   */
  function pressKey(key) {
    if (!selected) return;
    if (key === "clear") {
      entryText = "";
      updateEntryInfo();
      return;
    }
    if (key === "ent") {
      commitEntry();
      return;
    }
    if (key.length === 1 && key >= "0" && key <= "9") {
      if (entryText.length >= 3) entryText = "";
      entryText += key;
      updateEntryInfo();
    }
  }

  for (const btn of keyBtns) {
    const key = btn.dataset.key;
    if (!key) continue;
    btn.addEventListener("click", () => pressKey(key));
  }

  if (padSign) {
    padSign.addEventListener("click", () => {
      if (!selected || !FIELDS[selected].sign) return;
      entrySign = entrySign ? 0 : 1;
      updateEntryInfo();
    });
  }

  for (const field of FIELD_NAMES) {
    const win = winEls[field];
    win.setAttribute("tabindex", "0");
    win.setAttribute("role", "button");
    win.addEventListener("click", () => selectField(field));
    win.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        selectField(field);
      }
    });
  }

  /* ------------------------------------------------------------------ */
  /* Cursor control                                                      */
  /* ------------------------------------------------------------------ */
  for (const btn of cursorBtns) {
    const name = btn.dataset.btn;
    if (!name) continue;
    /** @param {Event} ev */
    const down = (ev) => {
      if (btn.classList.contains("pressed")) return;
      if (ev instanceof PointerEvent) ev.preventDefault();
      btn.classList.add("pressed");
      sendMsg({type: "f4e_cursor_button", control: name, down: true});
    };
    const up = () => {
      if (!btn.classList.contains("pressed")) return;
      btn.classList.remove("pressed");
      sendMsg({type: "f4e_cursor_button", control: name, down: false});
    };
    btn.addEventListener("pointerdown", down);
    btn.addEventListener("pointerup", up);
    btn.addEventListener("pointercancel", up);
    btn.addEventListener("pointerleave", up);
    btn.addEventListener("keydown", (ev) => {
      if ((ev.key === " " || ev.key === "Enter") && !ev.repeat) {
        ev.preventDefault();
        down(ev);
      }
    });
    btn.addEventListener("keyup", (ev) => {
      if (ev.key === " " || ev.key === "Enter") {
        ev.preventDefault();
        up();
      }
    });
  }

  for (const wheel of wheelEls) {
    const name = wheel.dataset.wheel;
    if (!name) continue;
    for (const half of Array.from(wheel.querySelectorAll(".w-half"))) {
      if (!(half instanceof HTMLButtonElement)) continue;
      const dir = Number(half.dataset.dir) || 0;
      const value = dir < 0 ? -0.3 : 0.3;
      /** @param {PointerEvent} ev */
      const start = (ev) => {
        ev.preventDefault();
        if (half.classList.contains("active")) return;
        half.classList.add("active");
        sendMsg({type: "f4e_cursor_wheel", control: name, value});
      };
      const stop = () => {
        if (!half.classList.contains("active")) return;
        half.classList.remove("active");
        sendMsg({type: "f4e_cursor_wheel", control: name, value: 0});
      };
      half.addEventListener("pointerdown", start);
      half.addEventListener("pointerup", stop);
      half.addEventListener("pointercancel", stop);
      half.addEventListener("pointerleave", stop);
      half.addEventListener("keydown", (ev) => {
        if ((ev.key === " " || ev.key === "Enter") && !ev.repeat) {
          ev.preventDefault();
          half.classList.add("active");
          sendMsg({type: "f4e_cursor_wheel", control: name, value});
        }
      });
      half.addEventListener("keyup", (ev) => {
        if (ev.key === " " || ev.key === "Enter") {
          ev.preventDefault();
          stop();
        }
      });
    }
  }

  /* ------------------------------------------------------------------ */
  /* Weapon delivery switches: horizontal two-position toggles           */
  /* ------------------------------------------------------------------ */
  /**
   * Swing a delivery lever to a detent and ask the backend to toggle it.
   * The backend flips a two-position switch, so every request is one flip of
   * the real switch.  The switch is driven optimistically: the next request
   * may follow at once (e.g. right then left), and telemetry that still shows
   * an older detent is ignored until it matches the latest request or the
   * request times out.  Requests already at a stop send nothing.
   * @param {DelivCtl} ctl Switch control.
   * @param {number} index Requested detent.
   */
  function commandDeliv(ctl, index) {
    const next = Math.max(0, Math.min(ctl.legends.length - 1, index));
    if (next === ctl.want) return;
    ctl.want = next;
    ctl.pendingUntil = performance.now() + 1500;
    paintDeliv(ctl, next);
    sendMsg({type: "f4e_deliv_toggle", control: ctl.name});
  }

  for (const row of delivRows) {
    const name = row.dataset.deliv;
    const lever = row.querySelector(".deliv-lever");
    /** @type {HTMLElement[]} */
    const legends = Array.from(row.querySelectorAll(".deliv-legend")).filter(
      (el) => el instanceof HTMLElement
    );
    if (!name || !(lever instanceof HTMLButtonElement) || legends.length < 2) continue;
    /** @type {DelivCtl} */
    const ctl = {
      name,
      row,
      lever,
      legends,
      index: 0,
      applied: 0,
      want: 0,
      pendingUntil: 0,
    };
    delivCtls.push(ctl);
    paintDeliv(ctl, 0);

    /** @type {number | null} */
    let downId = null;
    let downBtn = 0;
    let startX = 0;
    let startY = 0;
    let dragged = false;
    let resolved = false;

    lever.addEventListener("contextmenu", (ev) => ev.preventDefault());
    lever.addEventListener("pointerdown", (ev) => {
      if (ev.button !== 0 && ev.button !== 2) return;
      ev.preventDefault();
      downId = ev.pointerId;
      downBtn = ev.button;
      startX = ev.clientX;
      startY = ev.clientY;
      dragged = false;
      resolved = false;
      lever.setPointerCapture(ev.pointerId);
      row.classList.add("dragging");
    });
    lever.addEventListener("pointermove", (ev) => {
      if (downId !== ev.pointerId || resolved) return;
      // One swipe swings one detent: the first qualifying sideways movement
      // (0.75rem, same threshold as the shared switch gesture) picks it, right
      // selects the right-hand detent, left the left-hand one.  Later motion in
      // the same swipe, even reversed, adds nothing.
      const dx = ev.clientX - startX;
      const dy = ev.clientY - startY;
      const swipePx = 0.75 * parseFloat(getComputedStyle(document.documentElement).fontSize);
      if (Math.abs(dx) < swipePx || Math.abs(dx) <= Math.abs(dy)) return;
      resolved = true;
      dragged = true;
      commandDeliv(ctl, ctl.want + (dx > 0 ? 1 : -1));
    });
    /** @param {PointerEvent} ev Pointer event. */
    const finish = (ev) => {
      if (downId !== ev.pointerId) return;
      downId = null;
      row.classList.remove("dragging");
      if (lever.hasPointerCapture(ev.pointerId)) lever.releasePointerCapture(ev.pointerId);
      if (dragged || ev.type === "pointercancel") return;
      // A click without a swipe pushes the lever the way it was clicked:
      // left button drives it one detent left, right button one detent right.
      commandDeliv(ctl, ctl.want + (downBtn === 2 ? 1 : -1));
    };
    lever.addEventListener("pointerup", finish);
    lever.addEventListener("pointercancel", finish);

    row.addEventListener("wheel", (ev) => {
      ev.preventDefault();
      const step = ev.deltaX !== 0 ? ev.deltaX : ev.deltaY;
      commandDeliv(ctl, ctl.want + (step < 0 ? -1 : 1));
    }, {passive: false});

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
  }

  updateEntryInfo();

  /* Start the telemetry link once every listener above is in place. */
  socket.connect();
})();
