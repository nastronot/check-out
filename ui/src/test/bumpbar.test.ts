import { describe, expect, it } from 'vitest';
import {
  actionLabel,
  FLASH_MS,
  groupActions,
  isFlashing,
  isNewPress,
  routeFromHash,
  showBumpbarNav,
  defaultLights,
  keyCss,
  keyTip,
  withKey,
  withMaster,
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
};

const aurora: BumpPad = {
  ...m4220,
  id: 'aurora',
  name: 'momokai Aurora',
  layers: ['tap'],
  shift: null,
  buttons: [
    { id: 'k1', legend: 'F13', color: 'dark' },
    { id: 'k2', legend: 'F14', color: 'dark' },
  ],
  cols: 3,
  knob: 'volume · push mute (desktop)',
  has_lights: true,
};

const L: BumpLights = {
  on: true,
  brightness: 255,
  keys: { k1: { color: '#ff8000', level: 255 }, k2: { color: '#ffffff', level: 51 } },
};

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

describe('defaultLights', () => {
  it('is on at full brightness with every key white at full level', () => {
    expect(defaultLights(aurora)).toEqual({
      on: true,
      brightness: 255,
      keys: { k1: { color: '#ffffff', level: 255 }, k2: { color: '#ffffff', level: 255 } },
    });
  });
});

describe('withKey', () => {
  it('changes one key and leaves the input alone', () => {
    const next = withKey(L, 'k2', { color: '#00ff00' });
    expect(next.keys.k2).toEqual({ color: '#00ff00', level: 51 });
    expect(next.keys.k1).toEqual(L.keys.k1);
    expect(L.keys.k2.color).toBe('#ffffff');
  });
});

describe('withMaster', () => {
  it('changes on or brightness only', () => {
    expect(withMaster(L, { on: false })).toEqual({ ...L, on: false });
    expect(withMaster(L, { brightness: 10 }).keys).toBe(L.keys);
  });
});

describe('keyCss', () => {
  it('is the colour at full strength when level and brightness are full', () => {
    expect(keyCss(L, 'k1')).toBe('rgb(255 128 0 / 1)');
  });
  it('fades with the key level and the master brightness', () => {
    expect(keyCss(L, 'k2')).toBe('rgb(255 255 255 / 0.2)');
    expect(keyCss({ ...L, brightness: 51 }, 'k1')).toBe('rgb(255 128 0 / 0.2)');
  });
  it('is null when off or unknown', () => {
    expect(keyCss({ ...L, on: false }, 'k1')).toBeNull();
    expect(keyCss(null, 'k1')).toBeNull();
    expect(keyCss(L, 'k9')).toBeNull();
  });
});
