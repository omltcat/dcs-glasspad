/*
 * DCS GlassPad — F-16C Viper ICP + DED frontend controller.
 * Connects to the FastAPI WebSocket, renders the 5x24 DED (with inverse / big
 * attributes) and forwards ICP button, momentary switch, discrete switch, and
 * knob interactions to DCS through the backend bridge.
 */

(() => {
  "use strict";

  const workspace = document.querySelector(".workspace");
  const panel = document.getElementById("icp-panel");
  const dedScreen = document.getElementById("ded-screen");
  const connDot = document.getElementById("conn-dot");
  const connLabel = document.getElementById("conn-label");
  const soundBtn = document.getElementById("sound-btn");

  /** Synthesised control sounds (audio.js); silently absent if missing. */
  const sfx = window.F16Audio || null;
  function playSound(name) {
    if (!sfx || typeof sfx[name] !== "function") return;
    try {
      sfx[name]();
    } catch (_err) {
      /* Audio must never break control input */
    }
  }

  const DED_ROWS = 5;
  const DED_COLS = 24;

  let latestState = null;

  /** Knob positions tracked locally for smooth dragging (0..1). */
  const knobValues = { SYM: 0, BRT: 0, RET_DEPR: 0, CONT: 0 };
  /** @type {Record<string, HTMLElement>} */
  const knobEls = {};
  for (const el of document.querySelectorAll(".knob")) {
    knobEls[el.dataset.knob] = el;
  }
  let dragKnob = null;

  /** @type {Record<string, HTMLElement>} */
  const switchEls = {};
  for (const el of document.querySelectorAll(".switch3")) {
    switchEls[el.dataset.control] = el;
  }
  /** While WARN RESET is held the DRIFT switch visually sits at the bottom. */
  let driftWarnHeld = false;

  /** DED cell grid (5 rows x 24 columns of spans). */
  const dedCells = [];

  function clamp01(value) {
    const num = Number(value);
    if (!Number.isFinite(num)) return 0;
    return Math.max(0, Math.min(1, num));
  }

  const socket = window.GlassPad.createSocket("/aircraft/f16c/ws", {
    onOpen: () => {
      updateConnectionUi(false, false, "");
    },
    onMessage: (msg) => {
      if (msg && msg.type === "state") {
        applyState(msg);
      }
    },
    onClose: () => {
      applyState(null);
    },
  });

  function sendMsg(payload) {
    socket.send(payload);
  }

  /* ------------------------------------------------------------------ */
  /* Panel scaling: the stage is 96 design-em wide and ~96.5 em tall     */
  /* (DED bezel + gap + 72 em ICP panel). Fit it to the tighter of the   */
  /* viewport width and height, so the whole panel stays visible on an   */
  /* iPad in both orientations without scrolling.                        */
  /* ------------------------------------------------------------------ */
  const STAGE_EM_W = 96;
  const STAGE_MAX_W = 780; // px cap, matches the 1024 px reference photo
  const pageEl = document.querySelector(".page");

  function setScale(px) {
    const next = px.toFixed(3) + "px";
    const rootStyle = document.documentElement.style;
    if (rootStyle.getPropertyValue("--u") !== next) {
      rootStyle.setProperty("--u", next);
    }
  }

  function updateScale() {
    const root = document.documentElement;
    if (!pageEl) return;
    const vw = window.innerWidth || root.clientWidth;
    const vv = window.visualViewport;
    const vh = Math.min(
      window.innerHeight || root.clientHeight,
      vv && vv.height ? vv.height : Number.POSITIVE_INFINITY
    );
    if (!(vw > 0) || !(vh > 0)) return;
    const cs = getComputedStyle(pageEl);
    const padX = (parseFloat(cs.paddingLeft) || 0) + (parseFloat(cs.paddingRight) || 0);
    const padY = (parseFloat(cs.paddingTop) || 0) + (parseFloat(cs.paddingBottom) || 0);
    const availW = Math.min(vw - padX, STAGE_MAX_W);
    if (!(availW > 0)) return;

    // Width pass.
    const widthU = availW / STAGE_EM_W;
    setScale(widthU);

    // Height pass. The top bar, page padding and the page gap are fixed px;
    // everything inside .workspace scales linearly with --u, so measuring
    // the stage at the width-limited scale and scaling proportionally lands
    // exactly on the available height in one step.
    const topBar = pageEl.querySelector(".top-bar");
    const fixedH = (topBar ? topBar.offsetHeight : 0) + padY + (parseFloat(cs.rowGap) || 0) + 1;
    const availH = vh - fixedH;
    const stageH = workspace.offsetHeight;
    if (stageH > 0 && stageH > availH && availH > 40) {
      setScale(widthU * (availH / stageH));
    }
  }

  /* ------------------------------------------------------------------ */
  /* DED rendering                                                       */
  /* ------------------------------------------------------------------ */
  function buildDedGrid() {
    const frag = document.createDocumentFragment();
    for (let r = 0; r < DED_ROWS; r++) {
      const row = [];
      for (let c = 0; c < DED_COLS; c++) {
        const cell = document.createElement("span");
        cell.className = "ded-cell";
        cell.textContent = "\u00a0";
        frag.appendChild(cell);
        row.push(cell);
      }
      dedCells.push(row);
    }
    dedScreen.appendChild(frag);
  }

  /** DED symbol glyphs (↕ up/down triangles, ° degree, ↑ up arrow, ↓ down
   *  arrow) are real glyphs in the "DCS DED Matrix" webfont generated from the
   *  cockpit atlas, so they render straight from the character code.  The Lua
   *  module already translates DCS's placeholder letters a/o/u/d into them. */
  function setDedCell(row, col, ch, fmtChar) {
    const cell = dedCells[row][col];
    let cls = "ded-cell";
    cell.textContent = ch === " " ? "\u00a0" : ch;
    if (fmtChar === "i") cls += " inv";
    else if (fmtChar === "B") cls += " big";
    if (cell.className !== cls) cell.className = cls;
  }

  function renderDed(ded) {
    const lines = ded && Array.isArray(ded.lines) ? ded.lines : [];
    const fmts = ded && Array.isArray(ded.fmt) ? ded.fmt : [];
    for (let r = 0; r < DED_ROWS; r++) {
      const line = String(lines[r] || "").slice(0, DED_COLS).padEnd(DED_COLS, " ");
      const fmt = String(fmts[r] || "").slice(0, DED_COLS).padEnd(DED_COLS, " ");
      for (let c = 0; c < DED_COLS; c++) {
        setDedCell(r, c, line.charAt(c), fmt.charAt(c));
      }
    }
  }

  function showDedMessage(message) {
    const text = String(message || "").toUpperCase().slice(0, DED_COLS);
    const pad = Math.max(0, Math.floor((DED_COLS - text.length) / 2));
    for (let r = 0; r < DED_ROWS; r++) {
      const isCenter = r === 2;
      const line = isCenter ? " ".repeat(pad) + text : " ".repeat(DED_COLS);
      for (let c = 0; c < DED_COLS; c++) {
        setDedCell(r, c, line.charAt(c) || " ", " ");
      }
    }
  }

  /* ------------------------------------------------------------------ */
  /* ICP controls rendering                                              */
  /* ------------------------------------------------------------------ */
  function setKnobVisual(key, value) {
    const el = knobEls[key];
    if (!el) return;
    const v = clamp01(value);
    knobValues[key] = v;
    el.style.setProperty("--val", v.toFixed(4));
    el.setAttribute("aria-valuenow", v.toFixed(2));
  }

  function triStatePos(value) {
    if (value > 0.5) return 0; // top
    if (value < -0.5) return 2; // bottom
    return 1; // middle
  }

  function setSwitchVisual(control, value) {
    const el = switchEls[control];
    if (!el) return;
    const pos = triStatePos(Number(value) || 0);
    el.style.setProperty("--pos", String(pos));
    // Toggle lever: up = straight up, down = flipped, neutral = end-on view
    // (the domed end faces the viewer, handled via [data-pos="1"] in CSS).
    el.dataset.pos = String(pos);
    // Toggle lever foreshortening: +1 = up, 0 = end-on (NORM / LVL), -1 = down.
    // CSS interpolates scaleY through zero, so the lever tips through the
    // bezel in a straight line instead of swinging out to one side.
    el.style.setProperty("--tg-t", pos === 0 ? "1" : pos === 2 ? "-1" : "0");
  }

  function renderControls(controls) {
    const src = controls || {};
    for (const key of Object.keys(knobValues)) {
      if (dragKnob === key) continue; // keep the finger-driven value while dragging
      const field = key.toLowerCase();
      setKnobVisual(key, src[field]);
    }
    setSwitchVisual("FLIR_GAIN", src.flir_gain);
    if (!driftWarnHeld) {
      setSwitchVisual("DRIFT", src.drift);
    }
  }

  /* ------------------------------------------------------------------ */
  /* Connection status                                                   */
  /* ------------------------------------------------------------------ */
  function updateConnectionUi(connected, moduleMismatch, aircraft) {
    if (!connDot || !connLabel) return;
    connDot.classList.toggle("connected", connected && !moduleMismatch);
    connDot.classList.toggle("warn", connected && moduleMismatch);
    if (!connected) {
      connLabel.textContent = "DCS OFFLINE";
    } else if (moduleMismatch) {
      connLabel.textContent = "WRONG MODULE — SWITCH TO F-16C VIPER";
    } else {
      connLabel.textContent = `DCS LINKED · ${aircraft || "F-16C"}`;
    }
  }

  function applyState(state) {
    latestState = state;
    const connected = Boolean(state && state.connected);
    const moduleId = state && state.module;
    const isF16 = moduleId === "f16c";
    // The shared bridge reports whichever aircraft last sent telemetry, so a
    // non F-16 name here means the launcher is configured for another module.
    const dcsAircraft = state && state.dcs_aircraft;
    const mismatch = Boolean(
      (moduleId && moduleId !== "f16c") ||
      (dcsAircraft && !/F-16/i.test(String(dcsAircraft)))
    );

    updateConnectionUi(connected, mismatch, state && state.aircraft);

    if (connected && isF16 && !mismatch) {
      dedScreen.classList.remove("offline");
      renderDed(state.ded);
      renderControls(state.controls || {});
    } else {
      dedScreen.classList.add("offline");
      if (mismatch) showDedMessage("WRONG MODULE IN LAUNCHER");
      else showDedMessage(connected ? "WAITING FOR F-16C DATA" : "WAITING FOR DCS LINK");
    }
  }

  /* ------------------------------------------------------------------ */
  /* Push buttons + momentary switches                                   */
  /* ------------------------------------------------------------------ */
  function pressSoundFor(el) {
    if (el.classList.contains("rbtn")) return "rbtn";
    if (el.classList.contains("rk")) return "rocker";
    if (el.classList.contains("dob")) return "dobber";
    return "key";
  }

  function bindMomentary(selector, messageType, keyAttr) {
    for (const btn of document.querySelectorAll(selector)) {
      const key = btn.dataset[keyAttr];
      let activePointer = null;

      const release = (ev) => {
        if (activePointer === null) return;
        if (ev && ev.pointerId !== undefined && ev.pointerId !== activePointer) return;
        activePointer = null;
        btn.classList.remove("pressed");
        sendMsg({ type: messageType, key, action: "release" });
      };

      btn.addEventListener("pointerdown", (ev) => {
        ev.preventDefault();
        if (activePointer !== null) return;
        activePointer = ev.pointerId;
        btn.classList.add("pressed");
        // Dobber: pin the lever heading while it is visible so the retracting
        // lever keeps facing the pushed side instead of snapping to default.
        const dob = btn.closest(".dobber");
        if (dob) {
          const rot = btn.classList.contains("dob-up")
            ? "0deg"
            : btn.classList.contains("dob-right")
              ? "90deg"
              : btn.classList.contains("dob-dn")
                ? "180deg"
                : "270deg";
          dob.style.setProperty("--lever-rot", rot);
        }
        playSound(pressSoundFor(btn));
        if (btn.setPointerCapture) btn.setPointerCapture(ev.pointerId);
        sendMsg({ type: messageType, key, action: "press" });
      });
      btn.addEventListener("pointerup", release);
      btn.addEventListener("pointercancel", release);
      btn.addEventListener("lostpointercapture", release);
    }
  }

  /* ------------------------------------------------------------------ */
  /* Rotary knobs: drag vertically or mouse-wheel                        */
  /* ------------------------------------------------------------------ */
  const knobTimers = {};
  const knobLastSent = {};

  function sendKnob(key, value) {
    const rounded = Math.round(clamp01(value) * 1000) / 1000;
    knobLastSent[key] = { value: rounded, at: performance.now() };
    sendMsg({ type: "icp_knob", knob: key, value: rounded });
  }

  function sendKnobThrottled(key, value) {
    const now = performance.now();
    const last = knobLastSent[key];
    const elapsed = last ? now - last.at : Infinity;
    if (elapsed >= 60) {
      if (knobTimers[key]) {
        clearTimeout(knobTimers[key]);
        knobTimers[key] = null;
      }
      sendKnob(key, value);
      return;
    }
    if (!knobTimers[key]) {
      knobTimers[key] = setTimeout(() => {
        knobTimers[key] = null;
        sendKnob(key, knobValues[key]);
      }, 60 - elapsed);
    }
  }

  function bindKnobs() {
    for (const [key, el] of Object.entries(knobEls)) {
      let activePointer = null;
      let startY = 0;
      let startValue = 0;
      let lastTickValue = knobValues[key];

      const fullRangePx = () => {
        const fontSize = parseFloat(window.getComputedStyle(panel).fontSize) || 10;
        return fontSize * 15; // full 0..1 sweep equals 150 design px
      };

      /** One detent sound per ~4.5% of travel (0.045 * 150px = 6.75px/notch). */
      const maybeTick = (value) => {
        if (Math.abs(value - lastTickValue) >= 0.045) {
          lastTickValue = value;
          playSound("tick");
        }
      };

      el.addEventListener("pointerdown", (ev) => {
        ev.preventDefault();
        if (activePointer !== null) return;
        activePointer = ev.pointerId;
        startY = ev.clientY;
        startValue = knobValues[key];
        lastTickValue = startValue;
        dragKnob = key;
        el.classList.add("dragging");
        if (el.setPointerCapture) el.setPointerCapture(ev.pointerId);
      });

      el.addEventListener("pointermove", (ev) => {
        if (activePointer === null || ev.pointerId !== activePointer) return;
        const value = clamp01(startValue + (startY - ev.clientY) / fullRangePx());
        setKnobVisual(key, value);
        maybeTick(value);
        sendKnobThrottled(key, value);
      });

      const endDrag = (ev) => {
        if (activePointer === null) return;
        if (ev && ev.pointerId !== undefined && ev.pointerId !== activePointer) return;
        activePointer = null;
        dragKnob = null;
        el.classList.remove("dragging");
        if (knobTimers[key]) {
          clearTimeout(knobTimers[key]);
          knobTimers[key] = null;
        }
        sendKnob(key, knobValues[key]);
      };
      el.addEventListener("pointerup", endDrag);
      el.addEventListener("pointercancel", endDrag);
      el.addEventListener("lostpointercapture", endDrag);

      el.addEventListener(
        "wheel",
        (ev) => {
          ev.preventDefault();
          const step = ev.deltaY < 0 ? 0.03 : -0.03;
          const value = clamp01(knobValues[key] + step);
          setKnobVisual(key, value);
          lastTickValue = value;
          playSound("tick");
          sendKnobThrottled(key, value);
        },
        { passive: false }
      );
    }
  }

  /* ------------------------------------------------------------------ */
  /* Dobber: click a position legend, or swipe the lever like the real   */
  /* four-way data control switch. The legend buttons keep their own     */
  /* press/release handling from bindMomentary(); the ring adds the drag. */
  /* ------------------------------------------------------------------ */
  function bindDobberSwipe() {
    const LEVER_ROT = {
      DOB_UP: "0deg",
      DOB_SEQ: "90deg",
      DOB_DN: "180deg",
      DOB_RTN: "270deg",
    };

    for (const el of document.querySelectorAll(".dobber")) {
      /** @type {Record<string, HTMLButtonElement>} */
      const buttons = {};
      for (const btn of el.querySelectorAll(".dob")) {
        buttons[btn.dataset.mom] = btn;
      }

      let activePointer = null;
      let activeKey = null;
      let startX = 0;
      let startY = 0;

      const threshold = () => {
        const fontSize = parseFloat(window.getComputedStyle(el).fontSize) || 10;
        // A short throw (~0.65u, i.e. well under a finger width) is enough to
        // commit a direction, so a quick flick feels immediate on touch.
        return fontSize * 0.65;
      };
      const axisOf = (key) => (key === "DOB_UP" || key === "DOB_DN" ? "y" : "x");
      const directionKey = (dx, dy) => {
        if (Math.abs(dx) >= Math.abs(dy)) return dx > 0 ? "DOB_SEQ" : "DOB_RTN";
        return dy > 0 ? "DOB_DN" : "DOB_UP";
      };

      const press = (key) => {
        const btn = buttons[key];
        if (!btn) return;
        // Pin the lever heading before it swings so the retracting lever
        // keeps facing the pushed side instead of snapping to default.
        el.style.setProperty("--lever-rot", LEVER_ROT[key]);
        btn.classList.add("pressed");
        playSound("dobber");
        sendMsg({ type: "icp_momentary", key, action: "press" });
      };
      const release = (key) => {
        const btn = buttons[key];
        if (!btn) return;
        btn.classList.remove("pressed");
        sendMsg({ type: "icp_momentary", key, action: "release" });
      };
      const setKey = (key) => {
        if (key === activeKey) return;
        if (activeKey) release(activeKey);
        activeKey = key;
        if (key) press(key);
      };

      el.addEventListener("pointerdown", (ev) => {
        // Legend buttons handle their own press; only the ring starts a swipe.
        if (ev.target.closest(".dob")) return;
        if (activePointer !== null) return;
        ev.preventDefault();
        activePointer = ev.pointerId;
        startX = ev.clientX;
        startY = ev.clientY;
        el.classList.add("swiping");
        if (el.setPointerCapture) el.setPointerCapture(ev.pointerId);
      });

      el.addEventListener("pointermove", (ev) => {
        if (activePointer === null || ev.pointerId !== activePointer) return;
        const dx = ev.clientX - startX;
        const dy = ev.clientY - startY;
        const t = threshold();
        let key = activeKey;
        if (key) {
          const current = axisOf(key) === "x" ? Math.abs(dx) : Math.abs(dy);
          const other = axisOf(key) === "x" ? Math.abs(dy) : Math.abs(dx);
          if (dx * dx + dy * dy < (t * 0.55) * (t * 0.55)) {
            key = null; // back to the centre: release the direction
          } else if (other > t && other > current * 1.2) {
            key = directionKey(dx, dy); // swung across to another direction
          }
        } else if (dx * dx + dy * dy >= t * t) {
          key = directionKey(dx, dy);
        }
        setKey(key);
      });

      const endSwipe = (ev) => {
        if (activePointer === null) return;
        if (ev && ev.pointerId !== undefined && ev.pointerId !== activePointer) return;
        activePointer = null;
        el.classList.remove("swiping");
        setKey(null);
      };
      el.addEventListener("pointerup", endSwipe);
      el.addEventListener("pointercancel", endSwipe);
      el.addEventListener("lostpointercapture", endSwipe);
    }
  }

  /* ------------------------------------------------------------------ */
  /* Three-position switches (DRIFT, FLIR GAIN):                         */
  /*   - tap the toggle body            -> middle detent (NORM / LVL)    */
  /*   - click a printed detent legend  -> that detent                   */
  /*   - swipe/drag the toggle up/down  -> flips like the real bat lever */
  /* ------------------------------------------------------------------ */
  function bindSwitches() {
    for (const control of ["FLIR_GAIN", "DRIFT"]) {
      const el = switchEls[control];
      if (!el) continue;
      const track = el.querySelector(".t3-track");
      if (!track) continue;

      const labels = [
        [el.querySelector(".t3-top"), 0],
        [el.querySelector(".t3-mid"), 1],
        [el.querySelector(".t3-bot"), 2],
      ];

      let activePointer = null;
      let startX = 0;
      let startY = 0;
      let dragZone = 1;
      let dragHasZone = false;
      let warnPressedAt = 0;
      let warnReleaseTimer = null;
      let warnSendTimer = null;

      const clearWarnTimers = () => {
        if (warnReleaseTimer) {
          clearTimeout(warnReleaseTimer);
          warnReleaseTimer = null;
        }
        if (warnSendTimer) {
          clearTimeout(warnSendTimer);
          warnSendTimer = null;
        }
      };

      /** Spring-loaded return of the DRIFT switch to NORM. */
      const springToNorm = () => {
        warnReleaseTimer = null;
        driftWarnHeld = false;
        const prevPos = el.dataset.pos;
        setSwitchVisual("DRIFT", 0);
        if (el.dataset.pos !== prevPos) playSound("toggle");
      };

      /** Move a maintained switch to a detent (0 = top, 1 = middle, 2 = bottom). */
      const applyDetent = (zone) => {
        clearWarnTimers();
        if (control === "DRIFT") {
          if (driftWarnHeld) {
            // Leaving WARN RESET: release the momentary command first.
            driftWarnHeld = false;
            sendMsg({ type: "icp_momentary", key: "WARN_RESET", action: "release" });
          }
          const value = zone === 0 ? 1 : 0;
          const prevPos = el.dataset.pos;
          setSwitchVisual("DRIFT", value);
          if (el.dataset.pos !== prevPos) playSound("toggle");
          sendMsg({ type: "icp_switch", control: "DRIFT", value });
          return;
        }
        const value = zone === 0 ? 1 : zone === 1 ? 0 : -1;
        const prevPos = el.dataset.pos;
        setSwitchVisual("FLIR_GAIN", value);
        if (el.dataset.pos !== prevPos) playSound("toggle");
        sendMsg({ type: "icp_switch", control: "FLIR_GAIN", value });
      };

      /** Hold DRIFT at WARN RESET (momentary) while the pointer stays there. */
      const holdWarnReset = () => {
        clearWarnTimers();
        if (driftWarnHeld) return;
        driftWarnHeld = true;
        warnPressedAt = performance.now();
        const prevPos = el.dataset.pos;
        setSwitchVisual("DRIFT", -1);
        if (el.dataset.pos !== prevPos) playSound("toggle");
        sendMsg({ type: "icp_momentary", key: "WARN_RESET", action: "press" });
      };

      /** Release WARN RESET and spring back to NORM, keeping the lever down
       *  for at least `minHold` ms so even a flick reads as a detent. */
      const releaseWarnReset = (minHold = 0) => {
        if (!driftWarnHeld) return;
        sendMsg({ type: "icp_momentary", key: "WARN_RESET", action: "release" });
        const held = performance.now() - warnPressedAt;
        const wait = Math.max(0, minHold - held);
        if (wait > 0) {
          warnReleaseTimer = setTimeout(springToNorm, wait);
        } else {
          springToNorm();
        }
      };

      /** One-shot WARN RESET pulse used by legend clicks. */
      const triggerWarnReset = () => {
        clearWarnTimers();
        if (driftWarnHeld) {
          sendMsg({ type: "icp_momentary", key: "WARN_RESET", action: "release" });
          driftWarnHeld = false;
        }
        holdWarnReset();
        // Hold the command pressed long enough for DCS to register it.
        warnSendTimer = setTimeout(() => {
          warnSendTimer = null;
          sendMsg({ type: "icp_momentary", key: "WARN_RESET", action: "release" });
        }, 110);
        // Then let the spring-loaded lever snap back to NORM.
        warnReleaseTimer = setTimeout(springToNorm, 150);
      };

      /** Select a detent as if its legend had been clicked. */
      const clickZone = (zone) => {
        clearWarnTimers();
        if (control === "DRIFT") {
          if (zone === 2) {
            triggerWarnReset();
            return;
          }
          applyDetent(zone);
          return;
        }
        applyDetent(zone);
      };

      for (const [label, zone] of labels) {
        if (!label) continue;
        label.addEventListener("click", (ev) => {
          ev.preventDefault();
          clickZone(zone);
        });
      }

      const zoneThreshold = () => {
        const fontSize = parseFloat(window.getComputedStyle(el).fontSize) || 10;
        return fontSize * 1.25;
      };

      track.addEventListener("pointerdown", (ev) => {
        ev.preventDefault();
        if (activePointer !== null) return;
        activePointer = ev.pointerId;
        if (track.setPointerCapture) track.setPointerCapture(ev.pointerId);
        clearWarnTimers();
        if (control === "DRIFT" && driftWarnHeld) {
          // Cancel a pending spring return from the previous gesture.
          sendMsg({ type: "icp_momentary", key: "WARN_RESET", action: "release" });
          driftWarnHeld = false;
          const prevPos = el.dataset.pos;
          setSwitchVisual("DRIFT", 0);
          if (el.dataset.pos !== prevPos) playSound("toggle");
        }
        startX = ev.clientX;
        startY = ev.clientY;
        dragZone = 1;
        dragHasZone = false;
      });

      track.addEventListener("pointermove", (ev) => {
        if (activePointer === null || ev.pointerId !== activePointer) return;
        const dy = ev.clientY - startY;
        const t = zoneThreshold();
        if (!dragHasZone) {
          // Dead zone around the centre: anything inside it is still a tap.
          if (Math.abs(dy) < t) return;
          dragHasZone = true;
          dragZone = dy < 0 ? 0 : 2;
        } else {
          // Hysteresis once a detent is engaged, so the lever does not chatter
          // around the threshold while the finger wobbles.
          const upT = dragZone === 0 ? t * 0.6 : t;
          const dnT = dragZone === 2 ? t * 0.6 : t;
          const zone = dy < -upT ? 0 : dy > dnT ? 2 : 1;
          if (zone === dragZone) return;
          dragZone = zone;
        }
        if (control === "DRIFT" && dragZone === 2) {
          holdWarnReset();
          return;
        }
        applyDetent(dragZone);
      });

      const endPress = (ev) => {
        if (activePointer === null) return;
        if (ev && ev.pointerId !== undefined && ev.pointerId !== activePointer) return;
        activePointer = null;
        if (!dragHasZone) {
          // A tap on the toggle body is the same as tapping the middle legend.
          clickZone(1);
          return;
        }
        if (control === "DRIFT" && dragZone === 2) {
          releaseWarnReset(140);
        }
      };
      track.addEventListener("pointerup", endPress);
      track.addEventListener("pointercancel", endPress);
      track.addEventListener("lostpointercapture", endPress);
    }
  }

  /* ------------------------------------------------------------------ */
  /* WebSocket lifecycle (managed by shared GlassPad.createSocket)       */
  /* ------------------------------------------------------------------ */

  /* ------------------------------------------------------------------ */
  /* Control sounds                                                      */
  /* ------------------------------------------------------------------ */
  function initSound() {
    if (!sfx) return;
    // Browsers only allow audio after a user gesture: build/resume the audio
    // graph on the very first pointer interaction, before any control runs.
    window.addEventListener("pointerdown", () => sfx.ensure(), { capture: true, passive: true });

    if (!soundBtn) return;
    const sync = () => {
      const on = sfx.isEnabled();
      soundBtn.classList.toggle("muted", !on);
      soundBtn.setAttribute("aria-pressed", String(on));
    };
    sync();
    soundBtn.addEventListener("click", () => {
      const next = !sfx.isEnabled();
      if (next) sfx.ensure();
      sfx.setEnabled(next);
      sync();
      if (next) playSound("toggle");
    });
  }

  /* ------------------------------------------------------------------ */
  /* Boot                                                                */
  /* ------------------------------------------------------------------ */
  buildDedGrid();
  updateScale();
  window.addEventListener("resize", updateScale);
  window.addEventListener("orientationchange", () => {
    updateScale();
    setTimeout(updateScale, 120);
    setTimeout(updateScale, 350);
  });
  window.addEventListener("pageshow", updateScale);
  if (window.visualViewport) {
    window.visualViewport.addEventListener("resize", updateScale);
  }
  if (document.fonts && document.fonts.ready) {
    document.fonts.ready.then(updateScale).catch(() => {});
  }
  if (typeof ResizeObserver === "function") {
    new ResizeObserver(updateScale).observe(workspace);
  }
  setTimeout(updateScale, 300);

  dedScreen.classList.add("offline");
  showDedMessage("CONNECTING TO SERVER");
  renderControls({});
  initSound();
  bindMomentary("[data-icp-btn]", "icp_button", "icpBtn");
  bindMomentary("[data-mom]", "icp_momentary", "mom");
  bindDobberSwipe();
  bindKnobs();
  bindSwitches();
  socket.connect();
})();
