// Thin fetch wrappers over the FastAPI control surface. Same-origin /api/* in
// production; proxied to :8000 by vite in dev.

import type {
  AppState,
  AudioDevice,
  CommandRef,
  Health,
  Library,
  LibraryGlyph,
  LibraryMessage,
  NewsCatalogue,
  Status,
} from './types';
import type { BumpBar, BumpLights, BumpMap } from './bumpbar';

const JSON_HEADERS = { 'Content-Type': 'application/json' };

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    throw new Error(`${init?.method ?? 'GET'} ${url} → ${res.status}`);
  }
  return (await res.json()) as T;
}

export const getStatus = () => req<Status>('/api/status');
export const getState = () => req<AppState>('/api/state');
export const getHealth = () => req<Health>('/api/health');

/** Each news topic's feeds (outlet names); the headlines come from status. */
export const getNews = () => req<{ topics: NewsCatalogue }>('/api/news');

/** Audio input devices for the spectrum SOURCE selector (from devices.json). */
export const getDevices = () => req<{ devices: AudioDevice[] }>('/api/devices');

/** Merge-patch a partial desired state; returns the full persisted state. */
export const putState = (patch: Partial<AppState>) =>
  req<AppState>('/api/state', {
    method: 'PUT',
    headers: JSON_HEADERS,
    body: JSON.stringify(patch),
  });

/** Queue a one-shot daemon command (self_test | reset | redefine_glyphs). */
export const postCommand = (action: string, args: Record<string, unknown> = {}) =>
  req<{ command: CommandRef }>('/api/command', {
    method: 'POST',
    headers: JSON_HEADERS,
    body: JSON.stringify({ action, args }),
  });

// --- library (saved messages + glyphs) ------------------------------------
export const getLibrary = () => req<Library>('/api/library');

export const saveMessage = (item: Partial<LibraryMessage>) =>
  req<LibraryMessage>('/api/library/messages', {
    method: 'POST',
    headers: JSON_HEADERS,
    body: JSON.stringify(item),
  });

export const deleteMessage = (id: string) =>
  req<{ ok: boolean }>(`/api/library/messages/${id}`, { method: 'DELETE' });

/** Recall a saved message onto the live state; returns the new state. */
export const recallMessage = (id: string) =>
  req<AppState>(`/api/library/messages/${id}/recall`, { method: 'POST' });

export const saveGlyph = (name: string, rows: number[]) =>
  req<LibraryGlyph>('/api/library/glyphs', {
    method: 'POST',
    headers: JSON_HEADERS,
    body: JSON.stringify({ name, rows }),
  });

export const deleteGlyph = (id: string) =>
  req<{ ok: boolean }>(`/api/library/glyphs/${id}`, { method: 'DELETE' });

/** Persist a new glyph order (drag-to-reorder); returns the reordered glyphs. */
export const reorderGlyphs = (ids: string[]) =>
  req<{ glyphs: LibraryGlyph[] }>('/api/library/glyphs/order', {
    method: 'POST',
    headers: JSON_HEADERS,
    body: JSON.stringify({ ids }),
  });

// --- bump bar (v1.9.0) -----------------------------------------------------
/** Bump bar page: map + action catalogue + the service's status. */
export const getBumpbar = () => req<BumpBar>('/api/bumpbar');

/** Store the whole key map; the service picks it up on the next press. */
export const putBumpbarMap = (map: BumpMap) =>
  req<BumpMap>('/api/bumpbar/map', {
    method: 'PUT',
    headers: JSON_HEADERS,
    body: JSON.stringify(map),
  });

export const resetBumpbarMap = () =>
  req<BumpMap>('/api/bumpbar/map/reset', { method: 'POST' });

/** Store the pad's backlight; the service sends it to the pad. Returns the stored lights. */
export const putBumpbarLights = (lights: BumpLights) =>
  req<BumpLights>('/api/bumpbar/lights', {
    method: 'PUT',
    headers: JSON_HEADERS,
    body: JSON.stringify(lights),
  });
