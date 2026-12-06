import { describe, expect, it } from 'vitest';
import {
  actionLabel,
  FLASH_MS,
  groupActions,
  isFlashing,
  isNewPress,
  routeFromHash,
  showBumpbarNav,
  hueCss,
  keyTip,
  knownEffect,
  lightsOn,
  withLights,
  type BumpAction,
  type BumpLights,
  type BumpPad,
} from '../lib/bumpbar';

const acts: BumpAction[] = [
  { id: 'none', label: 'nothing', group: 'checkout', hint: '', repeat: false },
  { id: 'lock', label: 'lock screen', group: 'system', hint: '', repeat: false },
  { id: 'mode_next', label: 'next mode', group: 'checkout', hint: '', repeat: false },
];

describe('routeFromHash', () => {
  it('maps #/bumpbar to the bump bar page, anything else to the board', () => {
    expect(routeFromHash('#/bumpbar')).toBe('bumpbar');
    expect(routeFromHash('')).toBe('board');
    expect(routeFromHash('#/')).toBe('board');
    expect(routeFromHash('#/nope')).toBe('board');
  });
});

describe('showBumpbarNav', () => {
  it('hides the link on a machine whose service never ran', () => {
    expect(showBumpbarNav(false, 'board')).toBe(false);
    expect(showBumpbarNav(true, 'board')).toBe(true);
    expect(showBumpbarNav(false, 'bumpbar')).toBe(true);
  });
});

describe('groupActions', () => {
  it('splits check-out and system, keeping catalogue order', () => {
    const g = groupActions(acts);
    expect(g.checkout.map((a) => a.id)).toEqual(['none', 'mode_next']);
    expect(g.system.map((a) => a.id)).toEqual(['lock']);
  });
});

describe('actionLabel', () => {
  it('uses the catalogue label and falls back to the id', () => {
    expect(actionLabel(acts, 'lock')).toBe('lock screen');
    expect(actionLabel(acts, 'gone')).toBe('gone');
  });
});

describe('isFlashing', () => {
  // The flash starts when the PAGE sees a new press, not at the press time:
  // the 500 ms poll can arrive after a 400 ms window measured from the press.
  it('is on for FLASH_MS after the page saw the press, then off', () => {
    expect(isFlashing(1000, 1010)).toBe(true);
    expect(isFlashing(1000, 1000 + FLASH_MS + 1)).toBe(false);
    expect(isFlashing(null, 1000)).toBe(false);
  });
});

describe('isNewPress', () => {
  it('is true only when the press stamp changes to a real value', () => {
    expect(isNewPress(null, '2026-09-28T12:00:00Z')).toBe(true);
    expect(isNewPress('2026-09-28T12:00:00Z', '2026-09-28T12:00:00Z')).toBe(false);
    expect(isNewPress('2026-09-28T12:00:00Z', '2026-09-28T12:00:01Z')).toBe(true);
    expect(isNewPress('2026-09-28T12:00:00Z', null)).toBe(false);
  });
});

// --- per pad + lights (v1.12.0) ---------------------------------------------
const tipActs: BumpAction[] = [
  { id: 'mode_next', label: 'next mode', group: 'checkout', hint: '', repeat: false },
  { id: 'media_next', label: 'next track', group: 'system', hint: '', repeat: false },
  { id: 'mode_prev', label: 'previous mode', group: 'checkout', hint: '', repeat: false },
];

const m4220: BumpPad = {
  id: 'm4220',
  name: 'TG3 M4220',
  layers: ['tap', 'shift'],
  shift: 'shift',
  buttons: [
    { id: 'next', legend: 'NEXT', color: 'grey' },
    { id: 'shift', legend: '', color: 'dark' },
  ],
  cols: 2,
  knob: null,
  has_lights: false,
  effects: [],
};

const aurora: BumpPad = {
  ...m4220,
  id: 'aurora',
  name: 'momokai Aurora',
  layers: ['tap'],
  shift: null,
  buttons: [{ id: 'k1', legend: 'F13', color: 'dark' }],
  cols: 3,
  knob: 'volume · push mute (desktop)',
  has_lights: true,
  effects: [
    { id: 0, label: 'off', uses_speed: false },
    { id: 1, label: 'solid', uses_speed: false },
  ],
};

const L: BumpLights = { effect: 1, brightness: 255, hue: 0, sat: 0, speed: 127 };

describe('keyTip', () => {
  it('shows only the tap action on a pad without shift', () => {
    expect(keyTip(aurora, { tap: { k1: 'mode_prev' } }, tipActs, 'k1')).toBe('previous mode');
  });
  it('shows both layers on the M4220', () => {
    const map = { tap: { next: 'mode_next' }, shift: { next: 'media_next' } };
    expect(keyTip(m4220, map, tipActs, 'next')).toBe('next mode  ·  shift: next track');
  });
  it('explains the shift key', () => {
    expect(keyTip(m4220, { tap: {}, shift: {} }, tipActs, 'shift')).toBe('Shift: tap it, then a key');
  });
});

describe('lightsOn', () => {
  it('is off for effect 0 or no lights', () => {
    expect(lightsOn({ ...L, effect: 0 })).toBe(false);
    expect(lightsOn(null)).toBe(false);
  });
  it('is on for any other effect', () => {
    expect(lightsOn(L)).toBe(true);
  });
});

describe('withLights', () => {
  it('returns a new object with the patch applied', () => {
    const next = withLights(L, { brightness: 10 });
    expect(next).toEqual({ ...L, brightness: 10 });
    expect(next).not.toBe(L);
    expect(L.brightness).toBe(255);
  });
});

describe('hueCss', () => {
  it('is white at saturation 0', () => {
    expect(hueCss(L)).toBe('hsl(0 0% 100%)');
  });
  it('scales hue and saturation from 0-255', () => {
    expect(hueCss({ ...L, hue: 128, sat: 255 })).toBe('hsl(180 100% 50%)');
  });
});

describe('knownEffect', () => {
  // The pad may hold an effect the list does not name (before the bench, or
  // after a firmware change): saving it back would be refused.
  it('turns an unlisted effect into solid', () => {
    expect(knownEffect(aurora, { ...L, effect: 23 })).toEqual({ ...L, effect: 1 });
  });
  it('keeps a listed effect and off', () => {
    expect(knownEffect(aurora, L)).toBe(L);
    expect(knownEffect(aurora, { ...L, effect: 0 }).effect).toBe(0);
  });
});
