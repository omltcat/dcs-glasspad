/*
 * DCS GlassPad — F-16C ICP control sounds.
 * All effects are synthesised with the Web Audio API (no asset files), so the
 * page works offline and inside the packaged desktop app.
 *
 *   F16Audio.key()      ICP pushbutton bottoming out   ("thock")
 *   F16Audio.rbtn()     round top-button press         ("tick-thock")
 *   F16Audio.rocker()   DED / FLIR rocker press        ("tk")
 *   F16Audio.dobber()   Dobber lever press             (heavier "tk")
 *   F16Audio.toggle()   DRIFT / GAIN toggle switch     (metallic "ka-chak")
 *   F16Audio.tick()     thumbwheel detent              (soft "tik")
 *   F16Audio.setEnabled(bool) / F16Audio.isEnabled()
 */
(() => {
  "use strict";

  const STORAGE_KEY = "glasspad.f16c.sound";
  const MASTER_GAIN = 0.55;

  let enabled = true;
  try {
    enabled = localStorage.getItem(STORAGE_KEY) !== "off";
  } catch (_err) {
    /* localStorage unavailable — default to sound on */
  }

  /** @type {AudioContext|null} */
  let ctx = null;
  /** @type {GainNode|null} */
  let master = null;
  /** @type {AudioBuffer|null} */
  let noiseBuf = null;

  function makeNoiseBuffer(ac) {
    const len = Math.floor(ac.sampleRate * 0.4);
    const buf = ac.createBuffer(1, len, ac.sampleRate);
    const data = buf.getChannelData(0);
    for (let i = 0; i < len; i++) {
      data[i] = Math.random() * 2 - 1;
    }
    return buf;
  }

  /** Lazily build the audio graph. Must be called from a user gesture. */
  function ensure() {
    if (!enabled) return null;
    if (!ctx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return null;
      ctx = new AC();
      master = ctx.createGain();
      master.gain.value = MASTER_GAIN;
      // Keep stacked transients from clipping when several controls are hit.
      if (typeof ctx.createDynamicsCompressor === "function") {
        const comp = ctx.createDynamicsCompressor();
        comp.threshold.value = -14;
        comp.knee.value = 12;
        comp.ratio.value = 6;
        comp.attack.value = 0.002;
        comp.release.value = 0.08;
        master.connect(comp);
        comp.connect(ctx.destination);
      } else {
        master.connect(ctx.destination);
      }
      noiseBuf = makeNoiseBuffer(ctx);
    }
    if (ctx.state === "suspended") {
      const p = ctx.resume();
      if (p && typeof p.catch === "function") p.catch(() => {});
    }
    return ctx;
  }

  /** Filtered noise burst — the crisp "plastic / metal contact" part. */
  function burst(t, dur, filterType, freq, q, gain) {
    if (!ctx || !noiseBuf) return;
    const src = ctx.createBufferSource();
    src.buffer = noiseBuf;
    const flt = ctx.createBiquadFilter();
    flt.type = filterType;
    flt.frequency.setValueAtTime(freq, t);
    flt.Q.setValueAtTime(q, t);
    const amp = ctx.createGain();
    amp.gain.setValueAtTime(0.0001, t);
    amp.gain.exponentialRampToValueAtTime(Math.max(0.0002, gain), t + 0.0025);
    amp.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    src.connect(flt);
    flt.connect(amp);
    amp.connect(master);
    const offset = Math.random() * 0.3;
    src.start(t, offset, dur + 0.02);
    src.stop(t + dur + 0.03);
  }

  /** Damped oscillator — the body / resonance of the mechanism. */
  function ping(t, type, f0, f1, dur, gain) {
    if (!ctx) return;
    const osc = ctx.createOscillator();
    osc.type = type;
    osc.frequency.setValueAtTime(f0, t);
    if (f1 !== f0) osc.frequency.exponentialRampToValueAtTime(Math.max(20, f1), t + dur);
    const amp = ctx.createGain();
    amp.gain.setValueAtTime(0.0001, t);
    amp.gain.exponentialRampToValueAtTime(Math.max(0.0002, gain), t + 0.004);
    amp.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    osc.connect(amp);
    amp.connect(master);
    osc.start(t);
    osc.stop(t + dur + 0.03);
  }

  /**
   * Shared "press" formula: a short filtered noise contact tick plus a low
   * damped thump whose pitch sets the size of the mechanism.
   */
  function press(opts) {
    const ac = ensure();
    if (!ac) return;
    const t = ac.currentTime + 0.001;
    burst(t, opts.noiseDur, "bandpass", opts.noiseFreq, opts.noiseQ, opts.noiseGain);
    if (opts.highGain > 0) {
      burst(t, opts.highDur || opts.noiseDur * 0.7, "highpass", opts.highFreq, 0.7, opts.highGain);
    }
    ping(t, "sine", opts.thumpF0, opts.thumpF1, opts.thumpDur, opts.thumpGain);
    if (opts.bodyFreq) {
      ping(t, "triangle", opts.bodyFreq, opts.bodyFreq * 0.82, 0.03, opts.bodyGain || 0.08);
    }
  }

  function key() {
    press({
      noiseDur: 0.022, noiseFreq: 2100, noiseQ: 1.1, noiseGain: 0.42,
      highDur: 0.014, highFreq: 3600, highGain: 0.16,
      thumpF0: 185, thumpF1: 120, thumpDur: 0.055, thumpGain: 0.34,
      bodyFreq: 760, bodyGain: 0.07,
    });
  }

  function rbtn() {
    press({
      noiseDur: 0.018, noiseFreq: 2700, noiseQ: 1.4, noiseGain: 0.38,
      highDur: 0.012, highFreq: 4200, highGain: 0.2,
      thumpF0: 235, thumpF1: 160, thumpDur: 0.05, thumpGain: 0.26,
      bodyFreq: 940, bodyGain: 0.09,
    });
  }

  function rocker() {
    press({
      noiseDur: 0.024, noiseFreq: 1650, noiseQ: 1.3, noiseGain: 0.4,
      highDur: 0.012, highFreq: 3200, highGain: 0.12,
      thumpF0: 210, thumpF1: 140, thumpDur: 0.06, thumpGain: 0.3,
      bodyFreq: 620, bodyGain: 0.09,
    });
  }

  function dobber() {
    press({
      noiseDur: 0.03, noiseFreq: 1350, noiseQ: 1.2, noiseGain: 0.44,
      highDur: 0.014, highFreq: 2800, highGain: 0.12,
      thumpF0: 160, thumpF1: 100, thumpDur: 0.075, thumpGain: 0.36,
      bodyFreq: 480, bodyGain: 0.1,
    });
  }

  /** Metal bat-handle toggle: quick pre-trip, sharp metallic snap, low clunk. */
  function toggle() {
    const ac = ensure();
    if (!ac) return;
    const t = ac.currentTime + 0.001;
    // Lever leaves detent
    burst(t, 0.008, "highpass", 3000, 0.8, 0.18);
    // Main contact: bright metallic transient + ringing harmonics
    const tMain = t + 0.012;
    burst(tMain, 0.05, "bandpass", 3700, 2.4, 0.62);
    burst(tMain, 0.03, "highpass", 5200, 0.9, 0.2);
    ping(tMain, "triangle", 1320, 1180, 0.075, 0.24);
    ping(tMain, "sine", 2680, 2380, 0.055, 0.15);
    // Lever hits the stop
    const tStop = tMain + 0.03;
    burst(tStop, 0.022, "bandpass", 2600, 1.2, 0.3);
    ping(tMain, "sine", 175, 92, 0.06, 0.28);
  }

  /** Thumbwheel detent: very short, soft tick (no low thump). */
  function tick(weight) {
    const ac = ensure();
    if (!ac) return;
    const t = ac.currentTime + 0.001;
    const w = typeof weight === "number" ? weight : 1;
    burst(t, 0.014, "bandpass", 3200, 2.6, 0.17 * w);
    ping(t, "sine", 520, 430, 0.02, 0.045 * w);
  }

  function setEnabled(value) {
    enabled = Boolean(value);
    try {
      localStorage.setItem(STORAGE_KEY, enabled ? "on" : "off");
    } catch (_err) {
      /* ignore */
    }
    if (master && ctx) {
      master.gain.setTargetAtTime(enabled ? MASTER_GAIN : 0, ctx.currentTime, 0.015);
    }
    return enabled;
  }

  window.F16Audio = {
    ensure,
    key,
    rbtn,
    rocker,
    dobber,
    toggle,
    tick,
    setEnabled,
    isEnabled: () => enabled,
  };
})();
