/** Values consumed by the AP strip after normalization in backend/commands.py. */
interface C130Autopilot {
  ref_mode: string;
  ref_value: string | null;
  alt_sel: string | null;
  baro: string | null;
  baro_unit: string | null;
  hdg_cur: number | null;
  hdg_sel: string | null;
  crs_sel: string | null;
  cdi_src: string | null;
  mode_lights: Record<string, number>;
  annun: Record<string, number>;
  afcs: {
    eng_p: boolean;
    eng_cp: boolean;
    turn: number;
    pitch: number;
    pitch_off: number;
    lat_off: number;
  };
}

/** A positioned CNI glyph run, optionally associated with a calibratable toggle. */
interface C130Element {
  guid: string;
  text: string;
  x: number;
  y: number;
  align?: string;
  font?: string;
  invert?: boolean;
  group_id?: string | null;
  option_idx?: number | null;
  toggle_state?: string;
  show_q?: boolean;
  q_side?: string;
  user_tapped?: boolean;
}

/** Fields used by the tablet from the selected seat's state message. */
interface C130State {
  type: "state";
  connected: boolean;
  aircraft: string;
  page_id: string | null;
  live_feed?: boolean;
  lights: Record<string, number>;
  ap: C130Autopilot;
  elements: C130Element[];
  toggle_groups: {
    group_id: string;
    options: { option_idx: number; guid: string }[];
  }[];
}
