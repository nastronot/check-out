<script lang="ts">
  import { onDestroy, onMount } from 'svelte';
  import { getBumpbar, putBumpbarLights, putBumpbarMap, resetBumpbarMap } from '../api';
  import {
    actionLabel,
    groupActions,
    hueCss,
    isFlashing,
    isNewPress,
    keyTip,
    knownEffect,
    lightsOn,
    OFF_EFFECT,
    withLights,
    type BumpBar,
    type BumpButton,
    type BumpLights,
    type BumpMap,
    type Layer,
  } from '../bumpbar';

  // The bump bar page: the real pad drawn as it looks (legends only), one panel
  // to remap the selected key, and a one-line status under the pad.
  // The web only WRITES bumpbar.json; the service picks it up on the next press.
  let data: BumpBar | null = null;
  let loadError = '';
  let saveError = '';
  let selected = 'next';
  let now = Date.now();

  // Map generation: bumped by every save. A poll SENT before a save must not
  // put the old map back when it lands after the save finished.
  let mapGen = 0;
  // Key flash: starts when the page first sees a new press (see isFlashing).
  let seenPress: string | null = null;
  let flashStart: number | null = null;
  let flashKey = '';
  let firstPoll = true;

  async function poll(): Promise<void> {
    const gen = mapGen;
    try {
      const fresh = await getBumpbar();
      data = gen !== mapGen && data ? { ...fresh, map: data.map, lights: data.lights } : fresh;
      const p = fresh.status?.last_press ?? null;
      if (p && isNewPress(seenPress, p.at)) {
        // The first poll only records the press already there: no stale flash.
        if (!firstPoll) {
          flashStart = Date.now();
          flashKey = p.button;
        }
        seenPress = p.at;
      }
      firstPoll = false;
      loadError = '';
    } catch (e) {
      loadError = String(e);
    }
  }

  let pollTimer: ReturnType<typeof setInterval>;
  let clockTimer: ReturnType<typeof setInterval>;
  onMount(() => {
    void poll();
    pollTimer = setInterval(() => void poll(), 500);
    clockTimer = setInterval(() => (now = Date.now()), 100);
  });
  onDestroy(() => {
    clearInterval(pollTimer);
    clearInterval(clockTimer);
  });

  async function store(write: () => Promise<BumpMap>): Promise<void> {
    mapGen += 1;
    try {
      const stored = await write();
      mapGen += 1;
      if (data) data = { ...data, map: stored };
      saveError = '';
    } catch (e) {
      saveError = String(e);
      await poll();
    }
  }

  function setAction(layer: Layer, button: string, e: Event): void {
    if (!data) return;
    const value = (e.currentTarget as HTMLSelectElement).value;
    const next = { ...data.map, [layer]: { ...(data.map[layer] ?? {}), [button]: value } };
    data = { ...data, map: next };
    void store(() => putBumpbarMap(next));
  }

  const resetMap = () => void store(resetBumpbarMap);

  // --- lights (a pad that has them: the Aurora) ------------------------------
  // What the page shows: the stored lights, else what the pad reports, else
  // the factory look. Every control commits on release (one save per drag).
  const FACTORY_LIGHTS: BumpLights = { effect: 1, brightness: 200, hue: 0, sat: 0, speed: 127 };
  let lastEffect = 1;

  async function setLights(patch: Partial<BumpLights>): Promise<void> {
    if (!data) return;
    const next = withLights(shown, patch);
    data = { ...data, lights: next };
    mapGen += 1;
    try {
      const stored = await putBumpbarLights(next);
      mapGen += 1;
      if (data) data = { ...data, lights: stored };
      saveError = '';
    } catch (e) {
      saveError = String(e);
      await poll();
    }
  }

  function num(e: Event): number {
    return Number((e.currentTarget as HTMLInputElement | HTMLSelectElement).value);
  }

  function toggleLights(e: Event): void {
    const on = (e.currentTarget as HTMLInputElement).checked;
    void setLights({ effect: on ? lastEffect : OFF_EFFECT });
  }

  function legendOf(b: BumpButton | undefined | null): string {
    if (!b) return '';
    return b.legend || 'SHIFT';
  }

  function hintOf(id: string): string {
    return data?.actions.find((a) => a.id === id)?.hint ?? '';
  }

  // The key's actions, shown on hover (the drawing itself stays clean).
  function tipOf(b: BumpButton): string {
    if (!data?.pad) return '';
    return keyTip(data.pad, data.map, data.actions, b.id);
  }

  function ago(at: string, t: number): string {
    const s = Math.max(0, Math.round((t - Date.parse(at)) / 1000));
    if (Number.isNaN(s)) return '';
    if (s < 60) return `${s}s ago`;
    if (s < 3600) return `${Math.floor(s / 60)}m ago`;
    return `${Math.floor(s / 3600)}h ago`;
  }

  $: status = data?.status ?? null;
  $: press = status?.last_press ?? null;
  $: hit = isFlashing(flashStart, now) ? flashKey : '';
  // The grey key glows while the one-shot shift is armed (3 s, or until used).
  $: shiftArmed = !!status?.connected && status?.layer === 'shift';
  $: groups = groupActions(data?.actions ?? []);
  $: pad = data?.pad ?? null;
  // A pad without the remembered key (the Aurora has no NEXT): select its first.
  $: if (pad && !pad.buttons.some((b) => b.id === selected)) selected = pad.buttons[0]?.id ?? '';
  $: current = pad?.buttons.find((b) => b.id === selected) ?? null;
  $: isShift = !!pad && pad.shift !== null && selected === pad.shift;
  $: oneLayer = (pad?.layers.length ?? 0) === 1;
  $: shown = pad
    ? knownEffect(pad, data?.lights ?? status?.lights ?? FACTORY_LIGHTS)
    : FACTORY_LIGHTS;
  $: if (shown.effect !== OFF_EFFECT) lastEffect = shown.effect;
  $: litEffects = pad?.effects.filter((x) => x.id !== OFF_EFFECT) ?? [];
  $: usesSpeed = !!pad?.effects.find((x) => x.id === shown.effect)?.uses_speed;
  $: connected = !!data?.alive && !!status?.connected;
  $: errorText = saveError || data?.map_error || status?.error || status?.lights_error || '';
  $: barState = !data
    ? ''
    : data.pad_error
      ? data.pad_error
      : !data.installed
      ? 'no bump bar service on this machine'
      : !data.alive
        ? 'service stopped'
        : connected
          ? 'connected'
          : 'unplugged';
</script>

<main class="bb">
  <section class="pad">
    {#if !data}
      <p class="muted">{loadError ? `web API: ${loadError}` : 'loading…'}</p>
    {:else if !pad}
      <p class="err">{data.pad_error ?? 'no pad'}</p>
    {:else}
      <!-- The real pad: a brushed plate, its keys with printed legends; the
           M4220 has a status LED hole below, the Aurora a knob above. -->
      <div class="plate" class:plate--knob={!!pad.knob}>
        {#if pad.knob}
          <div class="knob-row">
            <span class="knob" title={pad.knob} aria-label={pad.knob}></span>
            <span class="knob__label">{pad.knob}</span>
          </div>
        {/if}
        <div class="keys" class:keys--square={pad.cols > 2} style="--cols: {pad.cols}">
          {#each pad.buttons as b (b.id)}
            <button
              class="key key--{b.color}"
              class:key--hit={hit === b.id || (b.id === pad.shift && shiftArmed)}
              aria-pressed={selected === b.id}
              aria-label={legendOf(b)}
              title={tipOf(b)}
              on:click={() => (selected = b.id)}
            >
              {#each b.legend.split(' ').filter(Boolean) as word}
                <span>{word}</span>
              {/each}
            </button>
          {/each}
        </div>
        {#if !pad.knob}
          <span
            class="plate__led"
            class:plate__led--idle={connected && !hit}
            class:plate__led--hit={connected && !!hit}
            title={barState}
          ></span>
        {/if}
      </div>

      <!-- One line of status, not a panel. -->
      <p class="status">
        <span class="led" class:led--on={connected} class:led--dead={!connected}></span>
        <span>{barState}</span>
        {#if press && connected}
          <span class="status__sep">·</span>
          <span>
            {press.layer === 'shift' ? 'shift ' : ''}{legendOf(
              pad.buttons.find((x) => x.id === press?.button),
            )} → <span class="readout">{actionLabel(data.actions, press.action)}</span>
          </span>
          <span class="status__ago">{ago(press.at, now)}</span>
        {/if}
      </p>
      {#if errorText}
        <p class="err">{errorText}</p>
      {/if}
    {/if}
  </section>

  <section class="panel">
    <div class="panel__title">
      {current ? legendOf(current) : 'Key'}
      <span class="panel__note">Click a key on the pad to change it.</span>
    </div>
    {#if data && pad && current}
      {#if isShift}
        <p class="note">
          The grey key is a one-shot shift. Tap it, then tap another key within
          3 seconds, and that key does its shift action. Volume and brightness
          steps keep it armed. Tap grey twice to cancel.
        </p>
      {:else}
        {#each pad.layers as layer (layer)}
          <div class="field">
            <label class="field__label" for="act-{layer}">
              {oneLayer ? 'Action' : layer === 'tap' ? 'Tap' : 'Shift mod'}
            </label>
            <select
              id="act-{layer}"
              value={data.map[layer]?.[current.id]}
              on:change={(e) => current && setAction(layer, current.id, e)}
            >
              <optgroup label="check-out">
                {#each groups.checkout as a (a.id)}
                  <option value={a.id}>{a.label}</option>
                {/each}
              </optgroup>
              <optgroup label="system">
                {#each groups.system as a (a.id)}
                  <option value={a.id}>{a.label}</option>
                {/each}
              </optgroup>
            </select>
            <span class="field__hint">{hintOf(data.map[layer]?.[current.id] ?? '')}</span>
          </div>
        {/each}
      {/if}

      {#if pad.has_lights}
        <!-- The pad's backlight. The switch governs the whole group, so it
             sits in the head; each control saves when released. -->
        <div class="group lights">
          <div class="group__head">
            <span class="group__title">Lights</span>
            <span class="group__aside">
              <label class="switch">
                <input type="checkbox" checked={lightsOn(shown)} on:change={toggleLights} />
                <span class="switch__track"></span>
                <span class="switch__label">On</span>
              </label>
            </span>
          </div>
          {#if lightsOn(shown)}
            <div class="ctl-row">
              <label class="ctl-row__name" for="light-effect">Effect</label>
              <select
                id="light-effect"
                value={shown.effect}
                on:change={(e) => void setLights({ effect: num(e) })}
              >
                {#each litEffects as fx (fx.id)}
                  <option value={fx.id}>{fx.label}</option>
                {/each}
              </select>
            </div>
            <div class="field">
              <span class="field__label">Brightness <span class="readout">{shown.brightness}</span></span>
              <input
                class="phosphor-slider"
                type="range"
                min="0"
                max="255"
                aria-label="lights brightness"
                value={shown.brightness}
                on:change={(e) => void setLights({ brightness: num(e) })}
              />
            </div>
            <div class="field">
              <span class="field__label">
                Colour <span class="lights__swatch" style="background: {hueCss(shown)}"></span>
              </span>
              <input
                class="phosphor-slider lights__hue"
                type="range"
                min="0"
                max="255"
                aria-label="lights hue"
                value={shown.hue}
                on:change={(e) => void setLights({ hue: num(e) })}
              />
            </div>
            <div class="field">
              <span class="field__label">Saturation <span class="readout">{shown.sat === 0 ? 'white' : shown.sat}</span></span>
              <input
                class="phosphor-slider"
                type="range"
                min="0"
                max="255"
                aria-label="lights saturation (0 = white)"
                value={shown.sat}
                on:change={(e) => void setLights({ sat: num(e) })}
              />
            </div>
            {#if usesSpeed}
              <div class="field">
                <span class="field__label">Speed <span class="readout">{shown.speed}</span></span>
                <input
                  class="phosphor-slider"
                  type="range"
                  min="0"
                  max="255"
                  aria-label="lights speed"
                  value={shown.speed}
                  on:change={(e) => void setLights({ speed: num(e) })}
                />
              </div>
            {/if}
          {/if}
          {#if !data.lights}
            <span class="field__hint">Showing what the pad has; a change here is saved to the pad.</span>
          {/if}
        </div>
      {/if}
    {:else}
      <p class="muted">loading…</p>
    {/if}
  </section>

  <!-- Every key's two actions at once. A row selects its key, like the pad,
       and lights while that key is pressed on the real bar. -->
  <section class="panel keymap">
    <div class="panel__title">
      Key map
      <button class="btn btn--mini" on:click={resetMap} disabled={!data} title="Put every key back to its default">Reset all</button>
    </div>
    {#if data}
      <div class="map" class:map--one={oneLayer}>
        <div class="map__row map__row--head" aria-hidden="true">
          <span>Key</span>
          <span>{oneLayer ? 'Action' : 'Tap'}</span>
          {#if !oneLayer}<span>Shift</span>{/if}
        </div>
        {#each pad?.buttons ?? [] as b (b.id)}
          <button
            class="map__row"
            class:map__row--hit={hit === b.id || (b.id === pad?.shift && shiftArmed)}
            aria-pressed={selected === b.id}
            on:click={() => (selected = b.id)}
          >
            <span class="map__key"><span class="swatch key--{b.color}"></span>{legendOf(b)}</span>
            {#if pad?.shift !== null && b.id === pad?.shift}
              <span class="map__none">one-shot shift</span>
              <span></span>
            {:else}
              <span>{actionLabel(data.actions, data.map.tap?.[b.id] ?? '')}</span>
              {#if !oneLayer}
                <span>{actionLabel(data.actions, data.map.shift?.[b.id] ?? '')}</span>
              {/if}
            {/if}
          </button>
        {/each}
      </div>
    {/if}
  </section>
</main>

<style>
  /* Portrait side monitors: pad beside the key editor, the key map below.
     The main monitor (2048 wide): all three side by side. */
  .bb {
    display: grid;
    grid-template-columns: 440px minmax(0, 1fr);
    gap: 24px;
    align-items: start;
  }

  .keymap {
    grid-column: 1 / -1;
  }

  @media (min-width: 1600px) {
    .bb {
      grid-template-columns: 440px minmax(0, 560px) minmax(0, 800px);
    }

    .keymap {
      grid-column: auto;
    }
  }

  .muted {
    color: var(--text-faint);
    font-size: 12px;
  }

  /* --- the pad ----------------------------------------------------------- */
  .pad {
    display: flex;
    flex-direction: column;
    align-items: center;
    min-width: 0;
  }

  /* Brushed stainless: fine horizontal grain over a soft top-lit sheen. */
  .plate {
    position: relative;
    width: min(100%, 400px);
    padding: 26px 22px 44px;
    border-radius: 10px;
    background:
      repeating-linear-gradient(0deg, rgba(255, 255, 255, 0.05) 0 1px, rgba(0, 0, 0, 0.03) 1px 2px),
      linear-gradient(180deg, #c9cccd 0%, #a9adaf 38%, #b8bbbc 62%, #9a9ea0 100%);
    box-shadow:
      inset 0 1px 0 rgba(255, 255, 255, 0.7),
      inset 0 -1px 0 rgba(0, 0, 0, 0.25),
      0 1px 0 #6d7173,
      0 14px 34px rgba(0, 0, 0, 0.65);
  }

  .keys {
    display: grid;
    grid-template-columns: repeat(var(--cols, 2), minmax(0, 1fr));
    gap: 14px 12px;
  }

  /* The Aurora's caps are square, 3 across. */
  .keys--square .key {
    aspect-ratio: 1;
  }

  .plate--knob {
    padding-bottom: 26px;
  }

  /* The Aurora's knob above the middle key: drawn, not clickable (the desktop owns it). */
  .knob-row {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 6px;
    margin-bottom: 18px;
  }

  .knob {
    width: 64px;
    height: 64px;
    border-radius: 50%;
    background:
      repeating-conic-gradient(rgba(0, 0, 0, 0.12) 0 2deg, rgba(255, 255, 255, 0.08) 2deg 4deg),
      radial-gradient(circle at 40% 35%, #e4e6e7, #9da1a3 70%);
    box-shadow: 0 0 0 2px rgba(40, 42, 44, 0.45), 0 4px 8px rgba(0, 0, 0, 0.45);
  }

  .knob__label {
    font-size: 10px;
    color: #2a2c2e;
    letter-spacing: 0.04em;
  }

  /* A key cap: glossy plastic in a dark recess, legend printed in black. */
  .key {
    --cap: #d6d6d2;
    appearance: none;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    aspect-ratio: 2.05 / 1;
    padding: 4px 6px;
    border: none;
    border-radius: 5px;
    cursor: pointer;
    font-family: Arial, 'Helvetica Neue', 'Liberation Sans', sans-serif;
    font-weight: 700;
    font-size: clamp(11px, 3.1vw, 14px);
    line-height: 1.12;
    letter-spacing: 0.01em;
    color: #151617;
    background:
      linear-gradient(180deg, rgba(255, 255, 255, 0.34), rgba(255, 255, 255, 0) 42%),
      linear-gradient(180deg, var(--cap), color-mix(in srgb, var(--cap) 82%, black));
    box-shadow:
      0 0 0 2px rgba(40, 42, 44, 0.55),
      inset 0 1px 0 rgba(255, 255, 255, 0.55),
      inset 0 -3px 0 color-mix(in srgb, var(--cap) 70%, black),
      0 3px 5px rgba(0, 0, 0, 0.35);
    transition: transform 0.06s, filter 0.12s, box-shadow 0.12s;
  }

  .key--red { --cap: #d8413a; }
  .key--green { --cap: #2fae57; }
  .key--grey { --cap: #dcdcd8; }
  .key--blue { --cap: #4a8ee0; }
  .key--dark { --cap: #55585b; }

  .key:hover {
    filter: brightness(1.05);
  }

  .key[aria-pressed='true'] {
    outline: 2px solid var(--phosphor);
    outline-offset: 4px;
  }

  /* A press on the REAL bar pushes the drawn key in for FLASH_MS. */
  .key--hit {
    transform: translateY(2px);
    filter: brightness(1.15);
    box-shadow:
      0 0 0 2px rgba(40, 42, 44, 0.55),
      inset 0 1px 0 rgba(255, 255, 255, 0.55),
      inset 0 -1px 0 color-mix(in srgb, var(--cap) 70%, black),
      0 0 18px var(--phosphor);
  }

  /* The bar's status LED behind a small drilled hole. */
  .plate__led {
    position: absolute;
    left: 50%;
    bottom: 17px;
    width: 7px;
    height: 7px;
    margin-left: -3.5px;
    border-radius: 50%;
    background: #3a3d3f;
    box-shadow: inset 0 1px 2px rgba(0, 0, 0, 0.8), 0 1px 0 rgba(255, 255, 255, 0.5);
  }

  .plate__led--idle {
    background: #44e36d;
    box-shadow: 0 0 7px #44e36d, 0 1px 0 rgba(255, 255, 255, 0.5);
  }

  .plate__led--hit {
    background: #ff4b3a;
    box-shadow: 0 0 7px #ff4b3a, 0 1px 0 rgba(255, 255, 255, 0.5);
  }

  .status {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: center;
    gap: 6px 8px;
    margin: 18px 0 0;
    font-size: 12px;
    color: var(--text-mute);
  }

  .status__sep,
  .status__ago {
    color: var(--text-faint);
  }

  .err {
    margin: 8px 0 0;
    font-size: 11px;
    color: var(--amber-warn);
    text-align: center;
  }

  /* --- the key panel ------------------------------------------------------ */
  .note {
    margin: 0;
    font-size: 12px;
    line-height: 1.6;
    color: var(--text-mute);
  }

  select {
    width: 100%;
  }

  /* --- lights -------------------------------------------------------------- */
  .lights {
    margin-top: 18px;
  }

  .lights input[type='range'] {
    width: 100%;
  }

  .lights__swatch {
    display: inline-block;
    width: 14px;
    height: 10px;
    margin-left: 6px;
    border-radius: 2px;
    vertical-align: middle;
    box-shadow: 0 0 0 1px rgba(0, 0, 0, 0.5);
  }

  .lights__hue {
    background: linear-gradient(90deg, red, yellow, lime, cyan, blue, magenta, red);
    border-radius: 4px;
  }

  /* --- the key map --------------------------------------------------------- */
  .map {
    display: flex;
    flex-direction: column;
  }

  .map__row {
    appearance: none;
    display: grid;
    grid-template-columns: 160px minmax(0, 1fr) minmax(0, 1fr);
    gap: 14px;
    align-items: center;
    padding: 7px 8px;
    border: 0;
    border-bottom: 1px solid var(--rule);
    border-radius: 0;
    background: transparent;
    font-family: var(--mono);
    font-size: 12px;
    color: var(--text);
    text-align: left;
    cursor: pointer;
  }

  .map--one .map__row {
    grid-template-columns: 160px minmax(0, 1fr);
  }

  .map__row:hover {
    background: var(--bg-panel-hi);
  }

  .map__row[aria-pressed='true'] {
    background: var(--phosphor-deep);
    color: var(--phosphor-ink);
  }

  .map__row--hit {
    box-shadow: inset 3px 0 0 var(--phosphor);
  }

  .map__row--head {
    cursor: default;
    font-size: 10px;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    color: var(--text-mute);
  }

  .map__row--head:hover {
    background: transparent;
  }

  .map__row:last-child {
    border-bottom: 0;
  }

  .map__key {
    display: flex;
    align-items: center;
    gap: 10px;
    font-size: 11px;
    letter-spacing: 0.06em;
  }

  /* the key's cap colour, from the same --cap the pad uses */
  .swatch {
    flex: none;
    width: 14px;
    height: 10px;
    border-radius: 2px;
    background: var(--cap);
    box-shadow: 0 0 0 1px rgba(0, 0, 0, 0.5);
  }

  .map__none {
    color: var(--text-faint);
  }

  @media (max-width: 600px) {
    .plate {
      padding: 18px 14px 36px;
    }

    .keys {
      gap: 11px 10px;
    }
  }
</style>
