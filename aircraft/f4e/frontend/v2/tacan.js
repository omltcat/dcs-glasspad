/*
 * DCS GlassPad — F-4E Phantom II (WSO) AN/ARN-118 TACAN control panel.
 *
 * Touch-first front end for the TACAN control head on the WSO left console
 * (aft section), sharing nav.html with the AN/ASN-46A navigation computer.
 * Fed by the same telemetry stream (aircraft/f4e/module.py, state.tacan,
 * device 48):
 *  - channel knobs: tens/hundreds (0..12) and ones (0..9), with the three
 *    digit channel readout in a recessed glass window;
 *  - X/Y selector (the outer ring of the ones knob) beside the ones legend;
 *  - TEST push button with its lamp above;
 *  - five-position function selector (OFF / REC / T/R / A/A REC / A/A TR)
 *    with its printed detent legend.
 *
 * The volume knob is deliberately absent: volume is set directly in the
 * cockpit.  Every action sends one WebSocket message (f4e_tacan_sel /
 * f4e_tacan_button); the telemetry then paints the controls.
 */

import {mount} from "/static/shared/primitives.js";
import {clamp, requiredEl, allEls, onState, sendPanel, connectPanel} from "./panel.js";

(() => {
  "use strict";

  /** Function selector detents (matching the printed mode legend). @type {string[]} */
  const MODE_NAMES = ["OFF", "REC", "T/R", "A/A REC", "A/A TR"];
  const TENS_COUNT = 13;
  const ONES_COUNT = 10;
  const MODE_COUNT = 5;

  const panelEl = requiredEl("#tacan-panel");
  const channelNumEl = requiredEl("#tacan-channel");
  const xyLetterEl = requiredEl("#tacan-xy-letter");
  const modeOpts = allEls(".tcn-mode");
  const xyButtons = allEls("[data-txy]");
  const testBtn = /** @type {HTMLButtonElement} */ (requiredEl(".tcn-test"));
  const testLamp = document.querySelector(".tcn-lamp");

  /* ------------------------------------------------------------------ */
  /* Rotary knobs (channel tens / ones, function selector)               */
  /* ------------------------------------------------------------------ */
  /**
   * @typedef {Object} RotCtl
   * @property {"tens" | "ones" | "mode"} name Telemetry / command name.
   * @property {HTMLElement} knob Knob root (carries --knob-rot).
   * @property {number} count Number of detents.
   * @property {number} index Currently displayed detent.
   */

  /** @type {Record<string, RotCtl>} */
  const rotCtls = {};

  /**
   * Paint one detented knob: pointer rotation and ARIA value.
   * @param {RotCtl} ctl Control record.
   * @param {number} index Detent index.
   */
  function paintRot(ctl, index) {
    const i = clamp(Math.trunc(index), 0, ctl.count - 1);
    ctl.index = i;
    const deg = -135 + (270 * i) / (ctl.count - 1);
    ctl.knob.style.setProperty("--knob-rot", deg.toFixed(1) + "deg");
    ctl.knob.setAttribute("aria-valuenow", String(i));
    if (ctl.name === "tens") {
      ctl.knob.setAttribute("aria-valuetext", String(i * 10));
    } else if (ctl.name === "ones") {
      ctl.knob.setAttribute("aria-valuetext", String(i));
    } else {
      ctl.knob.setAttribute("aria-valuetext", MODE_NAMES[i]);
      for (const opt of modeOpts) {
        const on = opt.dataset.mode === String(i);
        opt.classList.toggle("on", on);
        opt.setAttribute("aria-pressed", String(on));
      }
    }
  }

  /**
   * Send a detent and show it immediately.
   * @param {RotCtl} ctl Control record.
   * @param {number} index Requested detent.
   */
  function setRot(ctl, index) {
    const i = clamp(Math.trunc(index), 0, ctl.count - 1);
    if (i === ctl.index) return;
    paintRot(ctl, i);
    if (ctl.name !== "mode") paintChannel();
    sendPanel({type: "f4e_tacan_sel", control: ctl.name, index: i});
  }

  /**
   * Mount one `[data-tknob]` detented knob on the shared linear encoder.
   * Drags and mouse-wheel notches arrive as signed click counts; a tap
   * without travel advances one detent, and the arrow / Home / End keys
   * keep their keyboard detents.
   * @param {string} name Control name ("tens" | "ones" | "mode").
   * @param {number} count Number of detents.
   */
  function mountRot(name, count) {
    const knob = requiredEl(`.knob[data-tknob="${name}"]`);
    /** @type {RotCtl} */
    const ctl = {name: /** @type {"tens" | "ones" | "mode"} */ (name), knob, count, index: 0};
    rotCtls[name] = ctl;
    paintRot(ctl, 0);

    /** True once the shared encoder reported travel during this contact. */
    let moved = false;
    mount(knob, {
      onInteractStart: () => {
        moved = false;
        knob.classList.add("dragging");
      },
      onInteractStop: () => {
        knob.classList.remove("dragging");
        // A tap without travel advances one detent (wraps at the end).
        if (!moved) setRot(ctl, (ctl.index + 1) % ctl.count);
      },
      onDelta: (motion) => {
        if (!("count" in motion) || !motion.count) return;
        moved = true;
        setRot(ctl, ctl.index + motion.count);
      },
    });

    knob.addEventListener("keydown", (ev) => {
      if (ev.key === "ArrowUp" || ev.key === "ArrowRight") {
        ev.preventDefault();
        setRot(ctl, ctl.index + 1);
      } else if (ev.key === "ArrowDown" || ev.key === "ArrowLeft") {
        ev.preventDefault();
        setRot(ctl, ctl.index - 1);
      } else if (ev.key === "Home") {
        ev.preventDefault();
        setRot(ctl, 0);
      } else if (ev.key === "End") {
        ev.preventDefault();
        setRot(ctl, ctl.count - 1);
      } else if (ev.key === " " || ev.key === "Enter") {
        ev.preventDefault();
        setRot(ctl, (ctl.index + 1) % ctl.count);
      }
    });
  }

  /* ------------------------------------------------------------------ */
  /* X / Y selector and channel readout                                  */
  /* ------------------------------------------------------------------ */
  let xyIndex = 0;

  /** Repaint the channel readout, the X/Y tile and its readout letter. */
  function paintChannel() {
    const tens = rotCtls.tens ? rotCtls.tens.index : 0;
    const ones = rotCtls.ones ? rotCtls.ones.index : 0;
    channelNumEl.textContent = String(tens * 10 + ones).padStart(3, "0");
    xyLetterEl.textContent = xyIndex ? "Y" : "X";
    for (const btn of xyButtons) {
      const on = btn.dataset.txy === String(xyIndex);
      btn.classList.toggle("on", on);
      btn.setAttribute("aria-pressed", String(on));
    }
  }

  /**
   * Select X (0) or Y (1) and send it.
   * @param {number} index Requested position.
   */
  function setXY(index) {
    const i = clamp(Math.trunc(index), 0, 1);
    if (i === xyIndex) return;
    xyIndex = i;
    paintChannel();
    sendPanel({type: "f4e_tacan_sel", control: "xy", index: i});
  }

  /** Mount the X/Y tile and the function legend buttons on the shared button. */
  function mountChoices() {
    for (const btn of xyButtons) {
      mount(btn, {
        onPress: () => setXY(Number(btn.dataset.txy)),
      });
      btn.addEventListener("keydown", (ev) => {
        if (ev.key !== " " && ev.key !== "Enter") return;
        ev.preventDefault();
        setXY(Number(btn.dataset.txy));
      });
    }
    for (const opt of modeOpts) {
      mount(opt, {
        onPress: () => {
          if (rotCtls.mode) setRot(rotCtls.mode, Number(opt.dataset.mode));
        },
      });
      opt.addEventListener("keydown", (ev) => {
        if (ev.key !== " " && ev.key !== "Enter") return;
        ev.preventDefault();
        if (rotCtls.mode) setRot(rotCtls.mode, Number(opt.dataset.mode));
      });
    }
  }

  /* ------------------------------------------------------------------ */
  /* TEST push button                                                    */
  /* ------------------------------------------------------------------ */
  let testLocal = false;
  let testTelemetry = false;
  /** @type {ReturnType<typeof mount> | null} */
  let testHandle = null;

  /** Repaint the TEST button contact and its lamp. */
  function paintTest() {
    const on = testLocal || testTelemetry;
    testBtn.classList.toggle("down", on);
    testBtn.setAttribute("aria-pressed", String(on));
    testHandle?.setState({state: on ? "down" : "up"});
    if (testLamp instanceof HTMLElement) testLamp.classList.toggle("on", on);
  }

  /** Mount the momentary TEST button on the shared button contact. */
  function mountTest() {
    const press = () => {
      if (testLocal) return;
      testLocal = true;
      paintTest();
      sendPanel({type: "f4e_tacan_button", control: "test", down: true});
    };
    const release = () => {
      if (!testLocal) return;
      testLocal = false;
      paintTest();
      sendPanel({type: "f4e_tacan_button", control: "test", down: false});
    };
    testHandle = mount(testBtn, {
      onPress: () => press(),
      onRelease: () => release(),
    });
    testBtn.addEventListener("keydown", (ev) => {
      if ((ev.key === " " || ev.key === "Enter") && !ev.repeat) {
        ev.preventDefault();
        press();
      }
    });
    testBtn.addEventListener("keyup", (ev) => {
      if (ev.key === " " || ev.key === "Enter") {
        ev.preventDefault();
        release();
      }
    });
    testBtn.addEventListener("blur", release);
  }

  /* ------------------------------------------------------------------ */
  /* State rendering                                                     */
  /* ------------------------------------------------------------------ */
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
    panelEl.classList.toggle("offline", !(connected && !mismatch));
    if (!state) return;
    const tacan = state.tacan;
    if (!tacan) return;

    const tens = clamp(Math.trunc(Number(tacan.tens)) || 0, 0, TENS_COUNT - 1);
    const ones = clamp(Math.trunc(Number(tacan.ones)) || 0, 0, ONES_COUNT - 1);
    const mode = clamp(Math.trunc(Number(tacan.mode)) || 0, 0, MODE_COUNT - 1);
    const xy = Number(tacan.xy) > 0.5 ? 1 : 0;
    let channelChanged = false;
    if (rotCtls.tens && tens !== rotCtls.tens.index) {
      paintRot(rotCtls.tens, tens);
      channelChanged = true;
    }
    if (rotCtls.ones && ones !== rotCtls.ones.index) {
      paintRot(rotCtls.ones, ones);
      channelChanged = true;
    }
    if (xy !== xyIndex) {
      xyIndex = xy;
      channelChanged = true;
    }
    if (channelChanged) paintChannel();
    if (rotCtls.mode && mode !== rotCtls.mode.index) paintRot(rotCtls.mode, mode);

    testTelemetry = Number(tacan.test) > 0.5;
    paintTest();
  }

  /* ------------------------------------------------------------------ */
  /* Boot                                                                */
  /* ------------------------------------------------------------------ */
  mountRot("tens", TENS_COUNT);
  mountRot("ones", ONES_COUNT);
  mountRot("mode", MODE_COUNT);
  paintChannel();
  mountChoices();
  mountTest();
  paintTest();
  onState(applyState);
  connectPanel();
})();
