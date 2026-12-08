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

/** One key's light: a colour and its own level (0-255). */
export interface KeyLight {
  color: string; // #rrggbb
  level: number;
}

/** The pad's lights: on/off and a master brightness (0-255) for the whole pad,
 *  and every key's colour and level. A key shows at colour × level × brightness. */
export interface BumpLights {
  on: boolean;
  brightness: number;
  keys: Record<string, KeyLight>;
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

/** What a pad with lights starts as: on at full brightness (255; the pad caps
 *  it at 200 itself), every key white at full level (the firmware's default). */
export function defaultLights(pad: BumpPad): BumpLights {
  const keys: Record<string, KeyLight> = {};
  for (const b of pad.buttons) keys[b.id] = { color: '#ffffff', level: 255 };
  return { on: true, brightness: 255, keys };
}

export function withKey(l: BumpLights, id: string, patch: Partial<KeyLight>): BumpLights {
  return { ...l, keys: { ...l.keys, [id]: { ...l.keys[id], ...patch } } };
}

export function withMaster(l: BumpLights, patch: { on?: boolean; brightness?: number }): BumpLights {
  return { ...l, ...patch };
}

/** A key's light for the drawing: its colour, with opacity standing for
 *  level × brightness (the page is dark, so fading to transparent reads like
 *  dimming). Null when the lights are off or the key is unknown. */
export function keyCss(l: BumpLights | null, id: string): string | null {
  const k = l?.on ? l.keys[id] : undefined;
  if (!l || !k) return null;
  const n = (i: number) => parseInt(k.color.slice(i, i + 2), 16);
  const a = Math.round(((k.level / 255) * l.brightness) / 255 * 100) / 100;
  return `rgb(${n(1)} ${n(3)} ${n(5)} / ${a})`;
}
