/** Wheel / drum name used by the F-4E WSO navigation computer panel. */
type F4EWheelName =
  | "mag_var"
  | "wind_dir"
  | "wind_mag"
  | "pos_lat"
  | "pos_long"
  | "target_lat"
  | "target_long";

/** State snapshot pushed by the F-4E backend for the WSO channel. */
interface F4EState {
  type: "state";
  connected: boolean;
  aircraft: string;
  dcs_aircraft?: string;
  export_mode?: string;
  /** True while the server's live viewport feed (display export) is enabled. */
  live_feed?: boolean;
  module?: string;
  seat?: string;
  channel?: string;
  args?: Record<string, number>;
  /** Drum digits per window, most significant digit first. */
  drums: Record<string, number[]>;
  /** Hemisphere flags per window: > 0.5 = SOUTH / WEST / W. */
  flags: Record<string, number>;
  /** Function selector index 0..4. */
  selector: number;
  /** Position update switch index 0 = FIX, 1 = NORMAL, 2 = SET. */
  position_update: number;
  /** Variation sync meter reading 0..1. */
  sync_meter: number;
  /** Indicator lamp brightness values 0..1 keyed by lamp name. */
  lights: Record<string, number>;
  /** Weapon release computer / cursor / delivery readouts (weapons page). */
  wrcs?: F4EWrcsState;
  /** AN/APQ-120 radar + DSCG + control monitor (device 52). */
  radar?: F4ERadarState;
  /** AN/ARN-118 TACAN panel (device 48). */
  tacan?: F4ETacanState;
}

/** Readouts of the F-4E WSO weapons console (device 27). */
interface F4EWrcsState {
  /** Three-digit readouts, most significant digit first, per field. */
  fields: Record<string, number[]>;
  /** Sign roller positions: 0 = N / E, 1 = S / W. */
  signs: Record<string, number>;
  /** Cursor control panel: button contacts, thumbwheels and lamps. */
  cursor: {
    freeze: number;
    insert: number;
    at: number;
    ct: number;
    freeze_light: number;
    insert_light: number;
  };
  /** Weapon delivery switches: 0 = NORM / NOR, 1 = active / HOLD / 100. */
  deliv: Record<string, number>;
}

/** Selector detent indices of the AN/APQ-120 radar set + control monitor. */
interface F4ERadarSelectors {
  /** Radar set power: 0 OFF, 1 TEST, 2 STBY, 3 OPR, 4 EMER. */
  power: number;
  /** Radar mode: 0 BST, 1 RDR, 2 MAP, 3 AIR-GND, 4 BEACON, 5 TV. */
  mode: number;
  /** Range: 0..5 = 5, 10, 25, 50, 100, 200 nm. */
  range: number;
  /** Display: 0 VI, 1 B-NAR, 2 B-WIDE, 3 PPI-WIDE, 4 PPI-NAR. */
  display: number;
  /** Aspect: 0 TAIL, 1 AFT, 2 FWD, 3 NOSE, 4 WIDE. */
  aspect: number;
  /** DSCG screen mode: 0 OFF, 1 STBY, 2 DSCG TEST, 3 RDR BIT, 4 RDR, 5 TV. */
  screen_mode: number;
  /** Pulse: 0 LONG, 1 AUTO, 2 SHORT. */
  pulse: number;
  /** Track: 0 AOJ OUT, 1 AUTO, 2 MANUAL. */
  track: number;
  /** Polarization: 0 CIR 2, 1 LIN, 2 CIR 1. */
  polar: number;
  /** Stabilization: 0 DRIFT OUT, 1 NOR, 2 STAB OUT. */
  stab: number;
  /** Maneuver: 0 LOW G, 1 HIGH G. */
  maneuver: number;
  /** Scan: 0 2 BAR, 1 1 BAR. */
  scan: number;
  /** Vc switch: 0 = 900, 1 = 2700. */
  vc: number;
  /** Meter switch: 0 VOLT, 1 SIGNALS. */
  meter_switch: number;
  /** Manual Vc knob: 0..9 = 0..900 kt, 10 = -200, 11 = -100. */
  man_vc: number;
  /** Monitor meter selector: 0 OFF .. 15. */
  meter_selector: number;
  /** Built-in test knob: 0..11. */
  test: number;
}

/** Continuous radar / DSCG knob positions 0..1. */
interface F4ERadarAxes {
  /** DSCG grid brightness. */
  grid: number;
  /** DSCG angle / elevation scale brightness. */
  scale: number;
  /** DSCG contrast. */
  contrast: number;
  /** Range cursor brightness (PPI). */
  cursor_rng: number;
  /** DSCG overall brightness. */
  brightness: number;
  /** Offset cursor brightness (PPI). */
  cursor_ofs: number;
  /** Receiver gain fine. */
  gain_fine: number;
  /** Receiver gain coarse. */
  gain_coarse: number;
}

/** Antenna hand control + trigger momentary states. */
interface F4ERadarHolds {
  /** Trigger: 0 released, 0.5 half action, 1 full action. */
  trigger: number;
  /** Elevation thumbwheel: -1 down, 0 stop, 1 up (spring loaded). */
  elevation: number;
  /** Challenge (IFF interrogate) push button. */
  challenge: number;
  /** Air-to-air (exit CAGE) button / lamp. */
  a2a: number;
  /** Antenna hand control slew X: -1..1 (0 = centred). */
  slew_x: number;
  /** Antenna hand control slew Y: -1..1 (0 = centred). */
  slew_y: number;
}

/** AN/APQ-120 radar set, DSCG and control monitor (device 52). */
interface F4ERadarState {
  /** Selector detent indices. */
  sel: F4ERadarSelectors;
  /** Continuous knob positions 0..1. */
  axes: F4ERadarAxes;
  /** Momentary control states. */
  holds: F4ERadarHolds;
  /** Control monitor readouts. */
  monitor: {
    /** Monitor meter needle 0..1. */
    meter: number;
  };
  /** Skin track lamp (automatic lock-on, > 0.5 = lit). */
  skin_track: number;
  /** DSCG HOJ (home on jam) lamp (> 0.5 = lit). */
  hoj: number;
}

/** AN/ARN-118 TACAN panel (device 48). */
interface F4ETacanState {
  /** Channel tens / hundreds knob 0..12. */
  tens: number;
  /** Channel ones knob 0..9. */
  ones: number;
  /** Channel X / Y: 0 = X, 1 = Y. */
  xy: number;
  /** Function selector: 0 OFF, 1 REC, 2 T/R, 3 A/A REC, 4 A/A T/R. */
  mode: number;
  /** Volume 0..1. */
  volume: number;
  /** Test button contact. */
  test: number;
  /** Command button contact. */
  command: number;
}
