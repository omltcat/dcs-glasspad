/** Import primitives.js after loading client.js to also expose the primitives on GlassPad. */
interface Window {
  GlassPad: typeof glassPadClient & { primitives?: typeof import("./primitives.js") };
}

/** Common button, rocker and switch behavior supplied by mountDefault. */
interface DefaultContact {
  /** Supply the switch position reported by the simulator. */
  receive(position: string): void;
  /** Update lamp brightness independently of contact. */
  setLit(brightness: boolean | number): void;
  /** Reset position and pending requests on disconnect. */
  setConnected(online: boolean): void;
  /** Stop position updates and outgoing commands. */
  dispose(): void;
}

/** One binding owns one property. Rendering must never dispatch input. */
type PrimitiveSyncOptions<T> = {
  initial: T;
  render: (value: T) => void;
  send?: (value: T) => void;
} & (
  | { mode: "local" | "authoritative" }
  | { mode: "optimistic"; timeoutMs?: number; equals?: (target: T, sample: T) => boolean }
  | { mode: "while-active"; isActive: () => boolean }
);

/** Session boundaries invalidate pending corrections and cached samples. */
interface PrimitiveSync<T> {
  request(value: T): void;
  receive(value: T): void;
  cancel(): void;
  setConnected(online: boolean): void;
  dispose(): void;
}

/** Relative ticks, fractional movement or an absolute bounded position. */
type WheelMotion = { count: number } | { delta: number } | { value: number };

/** A pointer hit is a direction, a button contact or a selector index. */
type SwitchPosition = "up" | "down" | "left" | "right" | "center";
type ContactPosition = SwitchPosition | number;

/** A keyboard switch click has no direction. Only switches report a swipe flag. */
interface PrimitiveHandlers {
  onPress?: (position: ContactPosition, event: PointerEvent) => void;
  onRelease?: (position: ContactPosition, event: PointerEvent, cancelled: boolean) => void;
  /** Switches select on mouse down (or quadrant click / drag on 4-way) or a short directional swipe. Keyboard activation supplies null. */
  onSelect?: (position: ContactPosition | null, event: MouseEvent, swipe?: boolean, step?: 1 | -1) => void;
  /** Selectors report every new detent, including spring returns. Overrides onSelect. */
  onDetent?: (index: number, step: 1 | -1, event: MouseEvent) => void;
  /** Use optimistic when setState({index}) receives simulator reports. */
  selectorFeedback?: "local" | "optimistic";
  /** Fires once on lift or cancellation after a pointer selected a switch position. */
  onSwitchRelease?: (position: SwitchPosition, event: PointerEvent, cancelled: boolean) => void;
  /** Encoders report a signed count of whole clicks. One update can cross several. */
  onDelta?: (motion: WheelMotion) => void;
  isAtSoftLimit?: (direction: number) => boolean;
  onLocalValue?: (value: number) => void;
  onInteractStart?: () => void;
  onInteractStop?: () => void;
}

/** Narrow with "isMoving" in handle before calling wheel-specific methods. */
type MountedPrimitive = ReturnType<typeof import("./primitives.js").mount>;
type MountedWheel = Extract<MountedPrimitive, { isMoving(): boolean }>;
