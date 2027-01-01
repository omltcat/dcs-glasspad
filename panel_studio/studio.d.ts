/**
 * Ambient TypeScript declarations for Panel Studio's panel-based pack system,
 * isolated stage bridge, and primitive inspectors. Intentionally has no
 * top-level import/export so types are shared across panel_studio/*.js and
 * panel_studio/inspectors/*.js under jsconfig.json checkJs mode.
 */

/** Primitive types with dedicated Studio inspector panels. */
type StudioPrimitiveKind =
  | "button"
  | "rocker"
  | "switch"
  | "selector"
  | "encoder"
  | "dial"
  | "lamp"
  | "screen"
  | "fixed_display";

/** Simulated screen/tablet aspect presets for verifying uniform panel scaling. */
type StudioViewportPreset =
  | "fit"
  | "ipad_4_3"
  | "tablet_16_10"
  | "desktop_16_9"
  | "portrait_3_4";

/** Optional stage backdrop configuration supplied by a pack or panel. */
interface StudioBackdropSpec {
  color?: string;
  texture?: boolean;
}

/** One author-defined panel (or multi-panel page layout) inside ``pack.json``. */
interface StudioPanelSpec {
  id: string;
  tabLabel?: string;
  title: string;
  hint?: string;
  template: string;
  aspect?: string;
  sizing?: "panel" | "fill";
  stylesheets?: string[];
  backdrop?: StudioBackdropSpec;
  /** Optional map of control ``data-gp-id`` -> ``<template>`` ID for button ``.gp-layer-down`` SVG. */
  downOverrides?: Record<string, string>;
  /** Optional map of screen ``data-gp-id`` -> list of ``data-demo`` display modes. */
  screenModes?: Record<string, string[]>;
}

/** Full declarative manifest stored in ``aircraft/<id>/studio/pack.json``. */
interface StudioPackManifest {
  name: string;
  kind?: "example" | "aircraft";
  description?: string;
  stylesheets?: string[];
  templates: string;
  backdrop?: StudioBackdropSpec;
  panels: StudioPanelSpec[];
}

/** Summary entry returned by ``GET /api/packs``. */
interface StudioPackSummary {
  id: string;
  name: string;
  kind: "example" | "aircraft";
  baseUrl: string;
  manifestUrl: string;
  error?: string;
}

/** Loaded pack manifest together with parsed ``<template>`` HTML strings. */
interface LoadedStudioPack {
  summary: StudioPackSummary;
  manifest: StudioPackManifest;
  templates: Map<string, string>;
  cacheKey: number;
}

/** Single key/value readout cell in the bottom telemetry strip. */
interface TelemetryField {
  key: string;
  value: string;
  wide?: boolean;
}

/** Options controlling how ``stage.renderPanel()`` mounts content. */
interface StageRenderOptions {
  mode: "panel" | "empty";
  sizing?: "panel" | "fill";
  aspectRatio?: number;
  emptyMessage?: string;
}

/** One mounted ``[data-gp-type]`` primitive discovered inside the active panel. */
interface MountedStudioControl {
  id: string;
  type: string;
  label: string;
  el: HTMLElement;
  handle: MountedPrimitive;
  isOutput: boolean;
  /** Original ``data-*`` attributes snapshot taken before any Studio edits. */
  initialDataset: Record<string, string | undefined>;
  /** Original inline ``style.cssText`` snapshot restored cleanly on Reset. */
  initialInlineStyle: string;
  /** CSS custom properties explicitly overridden via Studio controls. */
  overrides: Map<string, string>;
  /** Per-control inspector runtime state (timers, sync bindings, object URLs). */
  runtime: Record<string, unknown>;
}

/** Non-wheel primitive handle returned by ``stage.mountContact()``. */
type StudioContactHandle = Exclude<MountedPrimitive, MountedWheel>;

/** Same-origin bridge exposed by ``stage.html`` on ``iframe.contentWindow.studioStage``. */
interface StageBridge {
  /** Set ``<base href>`` and replace pack stylesheets, waiting for load/error. */
  setPackEnvironment(baseUrl: string, stylesheets: string[]): Promise<void>;
  /** Apply backdrop solid color and optional weathered texture overlay. */
  setBackdrop(color: string, texture: boolean): void;
  /** Apply simulated tablet/screen viewport preset and panel scale percentage. */
  setViewport(preset: StudioViewportPreset, scalePct: number): void;
  /** Toggle global selection highlight and wireframe bounds overlays. */
  setDebugFlags(opts: { showAllBounds?: boolean; highlightSelected?: boolean }): void;
  /** Render a panel template HTML string (or empty/error message) inside ``#stage-viewport``. */
  renderPanel(html: string, options: StageRenderOptions): HTMLElement;
  /** Mark a single control element as selected for the highlight outline. */
  setSelectedElement(el: HTMLElement | null): void;
  /** Briefly highlight a hovered layer node from the Inspector Layer Tree. */
  setHoverElement(el: Element | null): void;
  /** Install/refresh dynamic inner bevel SVG filter for ``el`` in the stage realm. */
  refreshLighting(el: HTMLElement): Promise<void>;
  /** Register capture-phase selection handler (including fallback hit-testing on outputs). */
  setSelectHandler(cb: (el: HTMLElement) => void): void;
  /** Parse an HTML string inside the iframe document realm and return a fragment. */
  parseFragment(html: string): DocumentFragment;
  /** Mount a primitive using the iframe's own ``primitives.js`` module instance. */
  mount(el: HTMLElement, handlers?: PrimitiveHandlers): MountedPrimitive;
  /** Mount a non-wheel contact control and verify its handle type. */
  mountContact(el: HTMLElement, handlers?: PrimitiveHandlers): StudioContactHandle;
  /** Create a sync binding using the iframe's own ``primitives.js`` module instance. */
  sync<T>(options: PrimitiveSyncOptions<T>): PrimitiveSync<T>;
  /** Query a single element inside ``root`` (or stage viewport) in the iframe realm. */
  query(selector: string, root?: ParentNode): Element | null;
  /** Query all matching elements inside ``root`` (or stage viewport) in the iframe realm. */
  queryAll(selector: string, root?: ParentNode): Element[];
  /** Cross-realm check for iframe ``HTMLElement`` instances. */
  isEl(node: unknown): node is HTMLElement;
  /** Cross-realm check for iframe ``HTMLCanvasElement`` instances. */
  isCanvas(node: unknown): node is HTMLCanvasElement;
  /** Cross-realm check for iframe ``HTMLImageElement`` instances. */
  isImg(node: unknown): node is HTMLImageElement;
  /** Read computed styles from the iframe window. */
  getComputedStyle(el: Element): CSSStyleDeclaration;
  /** Create an object URL in the iframe realm (for local screenshot previews). */
  createObjectURL(file: Blob): string;
  /** Revoke an object URL previously created in the iframe realm. */
  revokeObjectURL(url: string): void;
}

/** Shared context passed to primitive inspectors. */
interface InspectorContext {
  stage: StageBridge;
  pack: LoadedStudioPack;
  panel: StudioPanelSpec;
  panelEl: HTMLElement;
  controls: MountedStudioControl[];
  setTelemetry(fields: TelemetryField[]): void;
  onControlChanged(control: MountedStudioControl): void;
}

/** Lifecycle contract implemented by every module under ``panel_studio/inspectors/``. */
interface PrimitiveInspector {
  /** Wire live interactive behavior for ``control`` without writing inline CSS overrides. */
  mountControl(control: MountedStudioControl, ctx: InspectorContext): void;
  /** Bind the sidebar inspector panel to ``control``, reading ``getComputedStyle`` defaults. */
  select(control: MountedStudioControl, ctx: InspectorContext): void;
  /** Clear Studio overrides and restore ``control`` back to its skin CSS defaults. */
  resetControl(control: MountedStudioControl, ctx: InspectorContext): void;
  /** Serialize tuned CSS custom properties for Copy CSS tokens. */
  getCssTokens(control: MountedStudioControl, ctx: InspectorContext): string;
  /** Detach sidebar event listeners without stopping live stage behavior. */
  unselect(): void;
  /** Clean up timers, sync bindings, and temporary object URLs when unloading a panel. */
  disposeControl(control: MountedStudioControl): void;
}

interface Window {
  studioStage?: StageBridge;
}
