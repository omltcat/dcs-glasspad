import {sync} from "./sync.js";
import {rotorVectors} from "./selector.js";
import {refreshBevel} from "./lighting.js";

// Exponential decay rate for coasting thumbwheel inertia (higher stops sooner).
const INERTIA_FRICTION = 5.2;
const MIN_FLICK_VEL_PX_S = 90;
const STOP_VEL_PX_S = 18;
// Continuous dials send at most about 60 batches per second during a drag.
const DIAL_FLUSH_MS = 16;
const LEGACY_WHEEL_FLUSH_MS = 40;
// At 60 Hz, two 12-degree clicks per frame keep the cross visibly moving
// forward. Only limit free motion, never discard steps during a drag.
const MAX_ENCODER_CLICKS_S = 120;

/** Shared displacement integrator for drums and rotary dials. */
export class Wheel {
  /**
   * @param {HTMLElement} el Wheel surface with declarative calibration.
   * @param {PrimitiveHandlers} opts Input callbacks.
   */
  constructor(el, opts) {
    this.el = el;
    const d = el.dataset;
    this.encoder = d.gpType === "encoder";
    this.dial = d.gpType === "dial";
    this.rotary = (this.encoder || this.dial) && d.gpVariant !== "linear";
    this.vectors = this.rotary ? rotorVectors(el) : [];
    this.orientation = this.rotary ? "horizontal" : d.gpAxis || "vertical";
    this.relativeDial = this.dial && d.gpMode === "relative";
    this.mode = this.relativeDial ? "float" : this.dial ? "bounded" : this.encoder ? "discrete" : d.gpMode || "discrete";
    this.clicks = 0;
    this.direction = 0;
    this.reverseTravel = 0;
    this.hasTravel = false;
    this.startPos = 0;
    this.invertDrag = !this.encoder && !this.dial && d.gpInvert === "true";
    this.pxPerStep = Number(d.gpStep ?? 18);
    this.stepScale = Number(d.gpScale ?? 0.1);
    this.minVal = Number(d.gpMin ?? (this.dial ? 0 : -1));
    this.maxVal = Number(d.gpMax ?? 1);
    this.centerDetent = Number(d.gpDetent ?? 0);
    this.flushIntervalMs = Number(d.gpFlush ?? (this.dial ? DIAL_FLUSH_MS : LEGACY_WHEEL_FLUSH_MS));
    this.fullTravelPx = Number(d.gpTravel ?? 0);
    this.settleMs = Number(d.gpSettle ?? 300);
    this.period = Number(d.gpPeriod ?? 0);
    this.degrees = this.rotary && this.encoder ? this._clickAngle() : 1;
    this.startAngle = -135;
    this.sweep = 270;
    this.margin = 0;
    this.surfaceTravel = 1;
    this.notchFraction = .02;
    this.stripTravel = 1;
    this.drumSpan = 1;
    this.drumTurns = 0;
    if (this.dial && !Number.isFinite(this.maxVal - this.minVal)) throw new RangeError("Invalid dial endpoints");
    if (!["discrete", "float", "bounded"].includes(this.mode) ||
        !(this.pxPerStep > 0 && this.maxVal > this.minVal && Number.isFinite(this.degrees) && this.degrees !== 0)) {
      throw new RangeError("Invalid wheel calibration");
    }
    this.onDelta = opts.onDelta;
    this.isAtSoftLimit = opts.isAtSoftLimit || null;
    this.onLocalValue = opts.onLocalValue || null;
    this.onInteractStart = opts.onInteractStart || null;
    this.onInteractStop = opts.onInteractStop || null;

    this.visualOffsetPx = 0;
    this.accumPx = 0;
    this.pendingTicks = 0;
    this.pendingFloat = 0;
    this.boundedValue = Math.max(this.minVal, Math.min(this.maxVal, 0));
    this.unsnapped = this.boundedValue;
    this.boundedDirty = false;

    this.dragging = false;
    this.activePointerId = null;
    this.lastPos = 0;
    this.lastMoveTime = 0;
    this.velocityPxS = 0;
    this.rafId = 0;
    this.lastFrameTime = 0;
    this.lastFlushTime = 0;
    this.flushTimer = 0;
    this.settleUntil = 0;
    this.cachedSpanPx = 0;

    // Let the shared policy retain the latest correction until motion settles.
    this.dialFeedback = this.dial && !this.relativeDial ? sync({
      mode: "while-active", initial: this.boundedValue,
      isActive: () => this.isUserActive(),
      render: value => this._applyState({value}),
    }) : null;
    this._bindEvents();
    if (this.dial) this.refreshDialSkin();
    else this._paintDrum();
  }

  /** @returns {boolean} True during pointer motion or coasting, excluding the settle delay. */
  isMoving() {
    return this.dragging || Boolean(this.rafId);
  }

  /**
   * Return true while the user holds, coasts, flushes, or settles this wheel.
   * During this window, browser-local input owns the visual wheel and readout.
   * @param {number} [nowMs] Optional ``performance.now()`` timestamp.
   * @returns {boolean} True while the control is busy or settling.
   */
  isUserActive(nowMs = performance.now()) {
    return (
      this.isMoving() ||
      Boolean(this.flushTimer) ||
      nowMs < this.settleUntil
    );
  }

  /**
   * Apply visual corrections without emitting motion or interrupting a gesture.
   * @param {{value?:number, offset?:number}} patch Absolute bounded value, or pixel offset.
   */
  setState(patch) {
    if (this.relativeDial) return;
    if (this.dialFeedback) {
      const value = patch.value;
      if (value !== undefined && Number.isFinite(value)) this.dialFeedback.receive(value);
      return;
    }
    this._applyState(patch);
  }

  /**
   * Apply an accepted correction without echoing it to the simulator.
   * @param {{value?:number, offset?:number}} patch Wheel position.
   */
  _applyState(patch) {
    const {value, offset} = patch;
    if (value !== undefined && this.mode === "bounded") {
      if (this.dial && (!Number.isFinite(value) || value === this.boundedValue)) return;
      this.boundedValue = Math.max(this.minVal, Math.min(this.maxVal, value));
      this.unsnapped = this.boundedValue;
    }
    if (offset !== undefined) this.visualOffsetPx = offset;
    this._paintDrum();
  }

  /**
   * Immediately snap a bounded wheel to a local value (e.g. pressing CENTER)
   * and hold that value until telemetry finishes applying the command.
   * @param {number} val Target value in ``[minVal, maxVal]``.
   * @param {number} [nowMs] Optional ``performance.now()`` timestamp.
   */
  setLocalBoundedValue(val, nowMs = performance.now()) {
    if (this.mode !== "bounded") return;
    this._stopInertia();
    const clamped = Math.max(this.minVal, Math.min(this.maxVal, Number(val) || 0));
    this.boundedValue = clamped;
    this.unsnapped = clamped;
    this.boundedDirty = false;
    this.settleUntil = nowMs + this.settleMs;
    if (this.onLocalValue) this.onLocalValue(this.boundedValue);
    this._paintDrum();
  }

  /**
   * Attach pointer-drag and mouse-wheel listeners to the wheel track.
   */
  _bindEvents() {
    this.el.addEventListener("contextmenu", ev => ev.preventDefault());
    this.el.addEventListener("pointerdown", (ev) => {
      ev.preventDefault();
      if (this.dragging || ev.button !== 0) return;
      this.hasTravel = false;
      if (this.encoder || this.dial) this._measureTravel();
      // Touch-to-brake: stop any coasting motion immediately without triggering pushes.
      this._stopInertia();
      this.dragging = true;
      this.activePointerId = ev.pointerId;
      this.cachedSpanPx = Math.max(80, this.el.getBoundingClientRect().width || 120);
      this.lastPos = this._axisCoord(ev);
      this.startPos = this.lastPos;
      this.lastMoveTime = performance.now();
      this.velocityPxS = 0;
      this.el.dataset.gpDragging = "true";
      if (this.el.setPointerCapture) {
        this.el.setPointerCapture(ev.pointerId);
      }
      if (this.onInteractStart) this.onInteractStart();
    });

    this.el.addEventListener("pointermove", (ev) => {
      if (!this.dragging || ev.pointerId !== this.activePointerId) return;
      ev.preventDefault();
      const now = performance.now();
      const pos = this._axisCoord(ev);
      const rawDeltaPx = pos - this.lastPos;
      if (rawDeltaPx) this.hasTravel = true;
      const dtSec = Math.max(0.001, (now - this.lastMoveTime) / 1000);
      this.lastPos = pos;
      this.lastMoveTime = now;

      // EWMA smoothing keeps flick inertia steady across variable touch report rates.
      const instVel = rawDeltaPx / dtSec;
      this.velocityPxS = this.velocityPxS * 0.65 + instVel * 0.35;

      this._applyVisualDelta(rawDeltaPx, now);
    });

    /** @param {PointerEvent} ev Only an intentional lift can start coasting. */
    const endDrag = (ev) => {
      if (!this.dragging || ev.pointerId !== this.activePointerId) return;
      this.dragging = false;
      delete this.el.dataset.gpDragging;
      if (this.el.hasPointerCapture(ev.pointerId)) {
        this.el.releasePointerCapture(ev.pointerId);
      }
      this.activePointerId = null;

      const now = performance.now();
      // If finger paused >60 ms before lifting, treat as a precise stop rather than a flick.
      const idleMs = now - this.lastMoveTime;
      // A stationary press can brake a coast, but must not resend a dial value.
      if (!this.hasTravel) {
        this.onInteractStop?.();
        return;
      }
      // Short event intervals can inflate release velocity. Ignore finger
      // jitter and scale encoder flick thresholds with the gesture distance.
      if (this.encoder || this.dial) {
        const limit = MAX_ENCODER_CLICKS_S * this.pxPerStep;
        this.velocityPxS = Math.max(-limit, Math.min(limit, this.velocityPxS));
        if (Math.abs(this.lastPos - this.startPos) < this.pxPerStep * .25) this.velocityPxS = 0;
      }
      const flickSpeed = this.encoder || this.dial ? 7.5 * this.pxPerStep : MIN_FLICK_VEL_PX_S;
      if (ev.type !== "pointerup" || idleMs > 60 || Math.abs(this.velocityPxS) < flickSpeed) {
        this.velocityPxS = 0;
        this._flushFinal(now);
        if (this.onInteractStop) this.onInteractStop();
        return;
      }
      this._flushPending(true, now);
      this.lastFrameTime = now;
      this.rafId = requestAnimationFrame((t) => this._stepInertia(t));
    };

    this.el.addEventListener("pointerup", endDrag);
    this.el.addEventListener("pointercancel", endDrag);
    this.el.addEventListener("lostpointercapture", endDrag);

    // Desktop mouse-wheel support: one notch emits one crisp logical detent.
    this.el.addEventListener(
      "wheel",
      (ev) => {
        ev.preventDefault();
        if (this.dragging) return;
        this._stopInertia();
        if (this.onInteractStart) this.onInteractStart();
        const mag = Math.abs(ev.deltaY) >= Math.abs(ev.deltaX) ? ev.deltaY : ev.deltaX;
        if (!mag) {
          if (this.onInteractStop) this.onInteractStop();
          return;
        }
        if (this.encoder || this.dial) {
          const direction = Math.sign(Math.abs(ev.deltaY) >= Math.abs(ev.deltaX) ? -ev.deltaY : ev.deltaX);
          this._measureTravel();
          if (this.encoder) this._encoderTicks(direction);
          else {
            // Express a notch as a fraction of the range, independent of artwork size.
            this._applyVisualDelta(direction * this.fullTravelPx * this.notchFraction * (this.orientation === "vertical" ? -1 : 1), performance.now());
          }
          this._flushFinal();
          this.onInteractStop?.();
          return;
        }
        const notchDir = mag < 0 ? -1 : 1;
        const stepPx = notchDir * this.pxPerStep;
        const now = performance.now();
        this.cachedSpanPx = Math.max(80, this.el.getBoundingClientRect().width || 120);
        this._applyVisualDelta(stepPx, now);
        this._flushFinal(now);
        if (this.onInteractStop) this.onInteractStop();
      },
      { passive: false }
    );
  }

  /** Measure once per gesture in the same screen coordinates as the pointer. */
  _measureTravel() {
    const root = this.el.ownerDocument.documentElement;
    this.pxPerStep = .75 * parseFloat(getComputedStyle(root).fontSize);
    if (this.rotary) {
      this.fullTravelPx = 20 * this.pxPerStep;
      return;
    }
    const drum = this.el.querySelector(".gp-layer-dynamic") ?? this.el;
    const bounds = drum.getBoundingClientRect();
    const span = this.orientation === "vertical" ? bounds.height : bounds.width;
    this.drumSpan = span || 20 * this.pxPerStep;
    if (this.encoder) {
      const percent = parseFloat(getComputedStyle(this.el).getPropertyValue("--gp-click-travel"));
      this.pxPerStep = this.drumSpan * (Number.isFinite(percent) && percent > 0 ? percent / 100 : .05);
    } else if (this.relativeDial) {
      this.fullTravelPx = this.drumSpan;
    } else {
      // A painted strip loses one margin at each end. A tiled surface can
      // travel independently of the separate indicator.
      const travel = drum.querySelector(".gp-drum-surface") ? this.stripTravel : this.surfaceTravel;
      this.fullTravelPx = this.drumSpan * travel;
    }
  }

  /**
   * Extract pointer coordinate along this wheel's active drag axis.
   * @param {PointerEvent} ev Pointer event.
   * @returns {number} Coordinate in CSS pixels.
   */
  _axisCoord(ev) {
    return this.orientation === "vertical" ? ev.clientY : ev.clientX;
  }

  /**
   * Convert raw pixel drag motion into logical steps / float deltas / bounded positions.
   * @param {number} rawDeltaPx Signed pixel delta along the track axis.
   * @param {number} nowMs Current ``performance.now()`` timestamp.
   */
  _applyVisualDelta(rawDeltaPx, nowMs) {
    if (!rawDeltaPx) return;
    // For vertical wheels, swiping UP (negative clientY) defaults to INCREASING value
    // unless invertDrag is enabled.
    let logicalPx = this.orientation === "vertical" ? -rawDeltaPx : rawDeltaPx;
    if (this.invertDrag) {
      logicalPx = -logicalPx;
    }

    if (this.isAtSoftLimit?.(Math.sign(logicalPx))) {
      this.velocityPxS = 0;
      this.accumPx = 0;
      return;
    }

    if (this.mode === "bounded") {
      // Keep sub-detent travel so slow motion can cross a sticky center.
      const spanPx = this.cachedSpanPx || 120;
      const travelPx = this.fullTravelPx || Math.max(220, spanPx * 2.0);
      const rawNext = this.unsnapped + (logicalPx / travelPx) * (this.maxVal - this.minVal);
      this.unsnapped = Math.max(this.minVal, Math.min(this.maxVal, rawNext));
      let next = this.unsnapped;
      if (this.minVal <= 0 && this.maxVal >= 0 && this.centerDetent > 0 && Math.abs(next) <= this.centerDetent) {
        next = 0;
      }
      if (this.dial && (next === this.minVal || next === this.maxVal)) this.velocityPxS = 0;
      if (this.dial ? next !== this.boundedValue : Math.abs(next - this.boundedValue) > 1e-5) {
        this.boundedValue = next;
        this.boundedDirty = true;
        if (!this.dial) this.visualOffsetPx += rawDeltaPx;
        if (this.onLocalValue) this.onLocalValue(this.boundedValue);
      } else {
        // Stop coasting immediately at hard end stops.
        this.velocityPxS = 0;
      }
      this._paintDrum();
      this._flushPending(false, nowMs);
      return;
    }

    if (this.encoder) {
      this._encoderTravel(logicalPx);
      return;
    }
    if (this.relativeDial) {
      // Scale only the command. The tread always follows the pointer.
      const turns = logicalPx / this.fullTravelPx;
      this.drumTurns += turns;
      this.pendingFloat += turns * this.stepScale;
      this._paintDrum();
      this._flushPending(false, nowMs);
      return;
    }
    this.visualOffsetPx += rawDeltaPx;
    this.accumPx += logicalPx;

    if (this.mode === "discrete") {
      const ticks = Math.trunc(this.accumPx / this.pxPerStep);
      if (ticks !== 0) {
        this.accumPx -= ticks * this.pxPerStep;
        this.pendingTicks += ticks;
      }
    } else if (this.mode === "float") {
      const delta = (logicalPx / this.pxPerStep) * this.stepScale;
      this.pendingFloat += delta;
      this.accumPx = 0;
    }

    this._paintDrum();
    this._flushPending(false, nowMs);
  }

  /**
   * Advance coasting inertia for one animation frame.
   * @param {number} nowMs High-resolution timestamp from ``requestAnimationFrame``.
   */
  _stepInertia(nowMs) {
    const dtSec = Math.min(0.05, Math.max(0.001, (nowMs - this.lastFrameTime) / 1000));
    this.lastFrameTime = nowMs;

    const decay = Math.exp(-INERTIA_FRICTION * dtSec);
    // Integrate the decay over the frame so identical encoder flicks travel
    // the same distance on displays with different refresh rates.
    const deltaPx = this.velocityPxS * (this.encoder || this.dial ? (1 - decay) / INERTIA_FRICTION : dtSec);
    this.velocityPxS *= decay;
    this._applyVisualDelta(deltaPx, nowMs);

    const stopSpeed = this.encoder || this.dial ? 1.5 * this.pxPerStep : STOP_VEL_PX_S;
    if (Math.abs(this.velocityPxS) < stopSpeed) {
      this.velocityPxS = 0;
      this.rafId = 0;
      this._flushFinal(nowMs);
      if (this.onInteractStop) this.onInteractStop();
      return;
    }
    this.rafId = requestAnimationFrame((t) => this._stepInertia(t));
  }

  /**
   * Send one guaranteed final command when motion stops and start the telemetry settle window.
   * @param {number} [nowMs] Optional ``performance.now()`` timestamp.
   */
  _flushFinal(nowMs = performance.now()) {
    if (this.encoder) this._clearTravel();
    this.settleUntil = nowMs + this.settleMs;
    if (this.mode === "bounded" && !this.dial) {
      this.boundedDirty = true;
    }
    this._flushPending(true, nowMs);
  }

  /**
   * Cancel active coasting inertia and flush any pending motion immediately.
   */
  _stopInertia() {
    if (this.encoder) this._clearTravel();
    if (this.rafId) {
      cancelAnimationFrame(this.rafId);
      this.rafId = 0;
    }
    if (this.flushTimer) {
      clearTimeout(this.flushTimer);
      this.flushTimer = 0;
    }
    this.velocityPxS = 0;
    this._flushPending(true);
  }

  /**
   * Report accumulated wheel motion at a steady cadence (or immediately when forced).
   * Schedules a trailing flush when throttled so final finger positions never get dropped.
   * @param {boolean} force Send even if ``flushIntervalMs`` has not elapsed.
   * @param {number} [nowMs] Optional timestamp avoiding extra ``performance.now()`` calls.
   */
  _flushPending(force, nowMs = performance.now()) {
    // Relative dials must preserve fine adjustments through the final flush.
    const hasFloat = this.relativeDial ? this.pendingFloat !== 0 : Math.abs(this.pendingFloat) >= 1e-4;
    const hasPending =
      (this.mode === "discrete" && this.pendingTicks !== 0) ||
      (this.mode === "float" && hasFloat) ||
      (this.mode === "bounded" && this.boundedDirty);

    if (!force) {
      const elapsed = nowMs - this.lastFlushTime;
      if (elapsed < this.flushIntervalMs) {
        if (hasPending && !this.flushTimer) {
          this.flushTimer = setTimeout(() => {
            this.flushTimer = 0;
            this._flushPending(true, performance.now());
          }, Math.max(1, this.flushIntervalMs - elapsed));
        }
        return;
      }
    }

    if (this.flushTimer) {
      clearTimeout(this.flushTimer);
      this.flushTimer = 0;
    }

    if (this.mode === "discrete") {
      if (this.pendingTicks === 0) return;
      const count = this.pendingTicks;
      this.pendingTicks = 0;
      this.onDelta?.({ count });
      this.lastFlushTime = nowMs;
    } else if (this.mode === "float") {
      if (!hasFloat) return;
      const val = this.pendingFloat;
      this.pendingFloat = 0;
      this.onDelta?.({ delta: this.relativeDial ? val : Number(val.toFixed(4)) });
      this.lastFlushTime = nowMs;
    } else if (this.mode === "bounded") {
      if (!this.boundedDirty) return;
      this.boundedDirty = false;
      this.onDelta?.({ value: this.dial ? this.boundedValue : Number(this.boundedValue.toFixed(4)) });
      this.lastFlushTime = nowMs;
    }
  }


  /** Publish physical movement separately from the bounded position marker. */
  _paintDrum() {
    if (this.relativeDial) {
      if (this.rotary) {
        const angle = (this.drumTurns % 1) * 360;
        this.el.style.setProperty("--gp-angle", angle + "deg");
        for (const part of this.vectors) part.setAttribute("transform", `rotate(${angle} 50 50)`);
      } else {
        this.el.style.setProperty("--gp-drum-offset", String(this.drumTurns));
      }
      return;
    }
    if (this.dial) {
      // Input, coasting and simulated state all use this same absolute mapping.
      const fraction = (this.boundedValue - this.minVal) / (this.maxVal - this.minVal);
      const style = this.el.style;
      style.setProperty("--gp-value", String(this.boundedValue));
      style.setProperty("--gp-pos", fraction * 100 + "%");
      if (this.rotary) {
        const angle = this.startAngle + fraction * this.sweep;
        style.setProperty("--gp-angle", angle + "deg");
        for (const part of this.vectors) part.setAttribute("transform", `rotate(${angle} 50 50)`);
      } else {
        const along = this.orientation === "horizontal" ? fraction : 1 - fraction;
        style.setProperty("--gp-along", String(along));
        style.setProperty("--gp-marker", String(this.margin + along * (1 - 2 * this.margin)));
      }
      return;
    }
    if (this.encoder) {
      if (!this.rotary) this.el.style.setProperty("--gp-drum-offset", String(this.drumTurns));
      const angle = (this.clicks * this.degrees) % 360;
      this.el.style.setProperty("--gp-clicks", String(this.clicks));
      if (this.rotary) {
        this.el.style.setProperty("--gp-angle", angle + "deg");
        for (const part of this.vectors) part.setAttribute("transform", `rotate(${angle} 50 50)`);
      }
      return;
    }
    const px = this.visualOffsetPx;
    const p = this.period;
    const offset = p ? ((px % p) + p) % p : px;
    this.el.style.setProperty("--gp-offset", offset.toFixed(2) + "px");
    if (this.mode === "bounded") {
      const fraction = (this.boundedValue - this.minVal) / (this.maxVal - this.minVal);
      this.el.style.setProperty("--gp-pos", (fraction * 100).toFixed(2) + "%");
      this.el.style.setProperty("--gp-value", String(this.boundedValue));
    }
  }
  /** Drop fractional travel when a gesture and any resulting coast finish. */
  _clearTravel() {
    this.direction = this.reverseTravel = this.accumPx = 0;
  }

  /** @param {number} delta Signed distance from dragging or coasting. */
  _encoderTravel(delta) {
    const direction = Math.sign(delta);
    if (this.direction && direction !== this.direction) {
      // Measure reversal from the turning point, ignoring tiny back-and-forth jitter.
      this.reverseTravel += Math.abs(delta);
      if (this.reverseTravel < this.pxPerStep * .1) return;
      this.accumPx = 0;
      delta = direction * this.reverseTravel;
      if (this.orientation === "vertical" ? this.velocityPxS * delta > 0 : this.velocityPxS * delta < 0) {
        this.velocityPxS = 0;
      }
    } else if (this.reverseTravel) {
      const recovery = Math.min(this.reverseTravel, Math.abs(delta));
      this.reverseTravel -= recovery;
      delta -= direction * recovery;
      if (!delta) return;
    }
    this.direction = direction;
    this.reverseTravel = 0;
    this.accumPx += delta;
    const ticks = Math.trunc(this.accumPx / this.pxPerStep);
    if (!ticks) return;
    this.accumPx -= ticks * this.pxPerStep;
    this._encoderTicks(ticks);
  }

  /** @param {number} ticks Whole signed clicks since the previous paint. */
  _encoderTicks(ticks) {
    this.clicks += ticks;
    // Each visible jump covers exactly the pointer travel that earned it.
    if (!this.rotary) this.drumTurns += ticks * this.pxPerStep / this.drumSpan;
    this._paintDrum();
    this.onDelta?.({count: ticks});
  }

  /** @returns {number} Rotary artwork displacement, independent of finger travel. */
  _clickAngle() {
    return parseFloat(getComputedStyle(this.el).getPropertyValue("--gp-click-degrees")) ||
      Number(this.el.dataset.gpDegrees ?? 12);
  }

  /** Repaint edited encoder artwork without emitting commands or stopping a coast. */
  refreshEncoderSkin() {
    if (!this.encoder) return;
    refreshBevel(this.el);
    if (this.rotary) this.degrees = this._clickAngle();
    this._paintDrum();
  }

  /** Recompute dial geometry after a skin edit, preserving the current value. */
  refreshDialSkin() {
    if (!this.dial) return;
    const css = getComputedStyle(this.el);
    const d = this.el.dataset;
    /** @param {string} key CSS property. @param {string | undefined} raw Attribute.
     * @param {number} fallback Default geometry. @returns {number} Finite setting. */
    const read = (key, raw, fallback) => {
      const value = parseFloat(css.getPropertyValue(key).trim() || raw || "");
      return Number.isFinite(value) ? value : fallback;
    };
    if (this.relativeDial) {
      this.stepScale = read("--gp-dial-scale", d.gpScale, 1);
      const notch = read("--gp-dial-notch", d.gpNotch, 2);
      this.notchFraction = notch > 0 ? notch / 100 : .02;
      this._paintDrum();
      return;
    }
    this.startAngle = read("--gp-dial-start", d.gpStart, -135);
    this.sweep = read("--gp-dial-sweep", d.gpSweep, 270);
    this.margin = Math.max(0, Math.min(.5, read("--gp-dial-margin", d.gpMargin, 0) / 100));
    const travel = read("--gp-surface-travel", d.gpSurfaceTravel, 100) / 100;
    this.surfaceTravel = travel > 0 ? travel : 1;
    // Impossible margins must never leave a moving input with a frozen strip.
    const usable = this.surfaceTravel - 2 * this.margin;
    this.stripTravel = usable > 0 ? usable : this.surfaceTravel;
    this.el.style.setProperty("--gp-tile-travel", String(this.surfaceTravel));
    this.el.style.setProperty("--gp-strip-travel", String(this.stripTravel));
    this._paintDrum();
  }

  /** Release pending feedback and motion when removing the dial. */
  disposeDial() {
    this.dialFeedback?.dispose();
    this.stopDial();
  }

  /** @param {boolean} [reset] Restore a relative dial's initial artwork after braking. */
  stopDial(reset = false) {
    if (!this.dial) return;
    this._stopInertia();
    if (reset && this.relativeDial) {
      this.drumTurns = 0;
      this._paintDrum();
    }
  }

  /** @param {boolean} [reset] Restore the initial artwork after braking. */
  stopEncoder(reset = false) {
    if (!this.encoder) return;
    this._stopInertia();
    if (reset) {
      this.clicks = this.drumTurns = 0;
      this._paintDrum();
    }
  }
}
