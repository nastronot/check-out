// Bump bar page: types for /api/bumpbar and the pure helpers the page uses.

export type BumpGroup = 'checkout' | 'system';
export type Layer = 'tap' | 'shift';

export interface BumpAction {
  id: string;
  label: string;
  group: BumpGroup;
  hint: string;
  repeat: boolean;
}

export interface BumpButton {
  id: string;
  legend: string;
  color: 'red' | 'green' | 'grey' | 'blue' | 'dark';
}

/** The key map: one entry per layer the pad has (the Aurora has only `tap`). */
export type BumpMap = Partial<Record<Layer, Record<string, string>>>;

export interface BumpEffect {
  id: number;
  label: string;
  uses_speed: boolean;
}

/** The pad's backlight, each 0-255; effect 0 is off. */
export interface BumpLights {
  effect: number;
  brightness: number;
  hue: number;
  sat: number;
  speed: number;
}

/** The machine's pad (CHECKOUT_BUMPBAR): its keys, layers and what it can do. */
export interface BumpPad {
  id: string;
  name: string;
  layers: Layer[];
  shift: string | null;
  buttons: BumpButton[];
  cols: number;
  knob: string | null;
  has_lights: boolean;
  effects: BumpEffect[];
}

export interface BumpPress {
  button: string;
  layer: Layer;
  action: string;
  at: string;
}

export interface BumpStatus {
  alive: boolean;
  connected: boolean;
  device: string | null;
  layer: Layer;
  last_press: BumpPress | null;
  error: string | null;
  updated_at: string;
  pad?: string;
  lights?: BumpLights | null;
  lights_error?: string | null;
}

export interface BumpBar {
  installed: boolean;
  alive: boolean;
  status: BumpStatus | null;
  pad: BumpPad | null;
  pad_error: string | null;
  lights: BumpLights | null;
  map: BumpMap;
  map_error: string | null;
  defaults: BumpMap;
  actions: BumpAction[];
  buttons: BumpButton[];
  shift: string | null;
  layers: Layer[];
}

export type Route = 'board' | 'bumpbar';

/** Hash routing, no router: `#/bumpbar` is the bump bar page, the rest the board. */
export function routeFromHash(hash: string): Route {
  return hash === '#/bumpbar' ? 'bumpbar' : 'board';
}

/** The masthead link shows where a bump bar service has run (dad), never on a
 *  machine without a bar (work) — unless you are already on the page. */
export function showBumpbarNav(installed: boolean, route: Route): boolean {
  return installed || route === 'bumpbar';
}

export function groupActions(actions: BumpAction[]): Record<BumpGroup, BumpAction[]> {
  return {
    checkout: actions.filter((a) => a.group === 'checkout'),
    system: actions.filter((a) => a.group === 'system'),
  };
}

export function actionLabel(actions: BumpAction[], id: string): string {
  return actions.find((a) => a.id === id)?.label ?? id;
}

/** How long a key on the drawing lights after the real key is pressed. */
export const FLASH_MS = 400;

/** Whether a key lit at `start` (page time, ms) is still lit at `now`. */
export function isFlashing(start: number | null, now = Date.now()): boolean {
  if (start === null) return false;
  return now - start >= 0 && now - start <= FLASH_MS;
}

/** A press the page has not flashed yet: the status's press stamp changed. */
export function isNewPress(seen: string | null, at: string | null | undefined): boolean {
  return !!at && at !== seen;
}

/** A key's actions, for its hover tooltip: the tap action, plus the shift
 *  action on a pad that has a shift layer. */
export function keyTip(pad: BumpPad, map: BumpMap, actions: BumpAction[], id: string): string {
  if (pad.shift !== null && id === pad.shift) return 'Shift: tap it, then a key';
  const tap = actionLabel(actions, map.tap?.[id] ?? '');
  if (!pad.layers.includes('shift')) return tap;
  return `${tap}  ·  shift: ${actionLabel(actions, map.shift?.[id] ?? '')}`;
}

export const OFF_EFFECT = 0;

export function lightsOn(l: BumpLights | null): boolean {
  return !!l && l.effect !== OFF_EFFECT;
}

export function withLights(l: BumpLights, patch: Partial<BumpLights>): BumpLights {
  return { ...l, ...patch };
}

/** The lights' colour as CSS. QMK scales hue and saturation to 0-255; with no
 *  saturation the LEDs are white, so lightness runs 100% (white) to 50%. */
export function hueCss(l: BumpLights): string {
  const h = Math.round((l.hue * 360) / 256);
  const s = Math.round((l.sat * 100) / 255);
  return `hsl(${h} ${s}% ${100 - Math.round(s / 2)}%)`;
}

/** Lights whose effect the pad lists; an unlisted one (the pad's own value
 *  before the bench, or after a firmware change) becomes solid, so saving it
 *  back is never refused. Off (0) is always listed. */
export function knownEffect(pad: BumpPad, l: BumpLights): BumpLights {
  if (l.effect === OFF_EFFECT || pad.effects.some((x) => x.id === l.effect)) return l;
  return { ...l, effect: 1 };
}
