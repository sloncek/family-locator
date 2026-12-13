// Family Locator card v2.17.0  https://github.com/sloncek/family-locator
// custom:people-map-card -> live family map (Map / Satellite / 3D), trips, alerts, saved places, phones
(() => {
  const ML_VER = '6.4.1';
  const CARD_VER = '2.17.0';
  // Served by the integration itself (no CDN): works without internet access to unpkg and can't be swapped out.
  const ML_JS = `/family_locator_static/maplibre-gl.mjs?v=${ML_VER}`;
  const ML_CSS = `/family_locator_static/maplibre-gl.css?v=${ML_VER}`;
  const COLORS = ['#4fd1ff', '#ff6bd6', '#ffb020', '#3ddc84', '#a78bfa', '#ff7a59', '#f9f871'];
  const EMPTY = { type: 'FeatureCollection', features: [] };
  const STACK_BELOW = 700; // px of card width: narrower than this, the map goes on top and the lists underneath
  // Where a person's location comes from. Choosing a source per person is an idea from
  // Family Map by woody4165 (github.com/VicB3C/family-map), a project derived from Family Locator.
  const SRC_EN = { owntracks: 'OwnTracks', findmy: 'iPhone Find My', google: 'Google Maps', app: 'Home Assistant app', other: 'Other tracker' };
  const SRC = new Proxy(SRC_EN, { get: (o, k) => (o[k] == null ? undefined : tr(o[k])) });
  const SRC_ICON = { owntracks: 'mdi:lock', findmy: 'mdi:apple', google: 'mdi:google-maps', app: 'mdi:home-assistant', other: 'mdi:crosshairs-gps' };
  const GMAPS_GUIDE = 'https://github.com/sloncek/family-locator/blob/main/docs/google-maps.md';

  // Translations: the English text is the key; other languages are loaded from i18n/<code>.json.
  // Placeholders like {name} are filled in after translating. Missing phrases fall back to English.
  const I18N = { lang: 'en', dict: {}, loading: null };
  const LANGS = ['de', 'es', 'fr', 'it', 'nl', 'pt', 'pl', 'sv', 'da', 'nb', 'fi', 'cs'];
  const tr = (s, v) => {
    let r = I18N.dict[s] || s;
    if (v) r = r.replace(/\{(\w+)\}/g, (m, k) => (v[k] != null ? v[k] : m));
    return r;
  };
  // English for 1, the plural phrase otherwise (good enough for the languages we ship).
  const tn = (n, one, many, v) => tr(n === 1 ? one : many, Object.assign({ n }, v || {}));
  const pickLang = (want) => {
    const w = String(want || 'en').toLowerCase().replace(/_/g, '-');
    if (w === 'no' || w === 'nn') return 'nb';
    const base = w.split('-')[0];
    return LANGS.includes(base) ? base : 'en';
  };
  const LOC = () => (I18N.lang === 'en' ? [] : I18N.locale || I18N.lang);
  // One language per page (the dictionary is shared by every card). Every card that asks is told when it's ready.
  function loadLang(want, onReady) {
    const code = pickLang(want);
    let loc = want && code !== 'en' ? String(want).replace(/_/g, '-') : undefined;
    try { if (loc) Intl.getCanonicalLocales(loc); } catch (e) { loc = code; }
    I18N.locale = loc;
    I18N.waiting = I18N.waiting || new Set();
    if (I18N.loading && I18N.loading.code === code) { I18N.waiting.add(onReady); return; }
    if (code === I18N.lang) { I18N.loading = null; return; }
    const done = (dict) => {
      I18N.loading = null;
      I18N.lang = code;
      I18N.dict = dict || {};
      const cbs = [...I18N.waiting, onReady];
      I18N.waiting.clear();
      for (const cb of new Set(cbs)) { try { cb(); } catch (e) { /* a card that went away */ } }
    };
    if (code === 'en') { done({}); return; }
    const req = { code };
    I18N.loading = req;
    I18N.waiting.add(onReady);
    fetch(`/family_locator_static/i18n/${code}.json?v=${CARD_VER}`)
      .then((r) => (r.ok ? r.json() : {}))
      .catch(() => ({}))
      .then((d) => { if (I18N.loading === req) done(d); });
  }
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  // Parked and fine: the latest sign of life (OwnTracks or the phone's Home Assistant app). Otherwise the last location.
  const seenAt = (st) => (st && st.attributes && ((!FL_STATUS[st.attributes.status] && st.attributes.last_checked) || st.attributes.last_seen)) || (st && st.last_updated);
  const FL_STATUS_EN = { no_signal: 'No signal', phone_dead: 'Phone off or battery dead', location_off: 'Location turned off', waiting_for_phone: 'Waiting for phone to connect' };
  const FL_STATUS = new Proxy(FL_STATUS_EN, { get: (o, k) => (o[k] == null ? undefined : tr(o[k])) });
  // A person with a Family Locator phone is placed by that phone only. Without this, a second
  // tracker (like the Home Assistant app still sharing location) makes them jump between spots.
  // flOwners maps a Home Assistant person to their Family Locator tracker, even when that tracker
  // was never added to the person in Home Assistant, so nobody shows up twice (#13).
  let flOwners = {}, flOwnersKey = '';
  let flCache = { src: null, key: null, out: null };
  const setFlOwners = (o) => { flOwners = o; flOwnersKey = JSON.stringify(o); };
  const flView = (h) => {
    if (!h || !h.states) return h;
    if (flCache.src === h.states && flCache.key === flOwnersKey) return flCache.out === h.states ? h : Object.assign(Object.create(Object.getPrototypeOf(h)), h, { states: flCache.out });
    const states = h.states;
    let out = null;
    for (const [id, st] of Object.entries(states)) {
      if (!id.startsWith('person.')) continue;
      const dts = st.attributes.device_trackers || [];
      const own = flOwners[id];
      const list = own && states[own] && !dts.includes(own) ? [own, ...dts] : dts;
      const fl = list.find((t) => t.startsWith('device_tracker.') && states[t] && (t.startsWith('device_tracker.family_locator_') || states[t].attributes.member_id) && states[t].attributes.latitude != null);
      if (list === dts && (!fl || st.attributes.source === fl)) continue;
      out = out || Object.assign({}, states);
      if (!fl) { out[id] = Object.assign({}, st, { attributes: Object.assign({}, st.attributes, { device_trackers: list }) }); continue; }
      const ft = states[fl];
      out[id] = Object.assign({}, st, {
        state: ft.state,
        last_updated: ft.last_updated,
        attributes: Object.assign({}, st.attributes, { latitude: ft.attributes.latitude, longitude: ft.attributes.longitude, gps_accuracy: ft.attributes.gps_accuracy, source: fl, device_trackers: list }),
      });
    }
    flCache = { src: states, key: flOwnersKey, out: out || states };
    return out ? Object.assign(Object.create(Object.getPrototypeOf(h)), h, { states: out }) : h;
  };
  const placeName = (st) => (st === 'home' ? tr('Home') : st === 'not_home' ? tr('Away') : (st === 'unknown' || st === 'unavailable') ? tr('No location yet') : st);
  const initials = (n) => String(n).split(/\s+/).map((x) => x[0] || '').slice(0, 2).join('').toUpperCase();
  const ago = (t) => {
    const m = Math.round((Date.now() - new Date(t).getTime()) / 60000);
    if (m < 1) return tr('just now');
    if (m < 60) return tr('{n} min ago', { n: m });
    const h = Math.round(m / 60);
    if (h < 24) return tr('{n} hr ago', { n: h });
    return tr('{n} d ago', { n: Math.round(h / 24) });
  };
  const miles = (a1, o1, a2, o2) => {
    const r = (x) => (x * Math.PI) / 180, R = 3958.8;
    const dA = r(a2 - a1), dO = r(o2 - o1);
    const q = Math.sin(dA / 2) ** 2 + Math.cos(r(a1)) * Math.cos(r(a2)) * Math.sin(dO / 2) ** 2;
    return 2 * R * Math.asin(Math.min(1, Math.sqrt(q)));
  };
  const mi = (p, q) => miles(p.lat, p.lon, q.lat, q.lon);
  // A tracker's "speed" in m/s, only from trackers known to report m/s: Family Locator's own and the
  // Home Assistant app. Others (Traccar, car integrations...) use km/h, mph or knots, so a 44 km/h
  // reading would show as 99 mph. For those, speed is worked out from movement instead.
  const speedMs = (h, eid) => {
    const st = eid && h.states[eid];
    if (!st || st.attributes.speed == null) return null;
    const v = +st.attributes.speed;
    if (isNaN(v) || v < 0) return null;
    if (st.attributes.member_id) return v;
    const e = h.entities && h.entities[eid];
    return e && e.platform === 'mobile_app' ? v : null;
  };
  const fmtTime = (x) => new Date(x).toLocaleTimeString(LOC(), { hour: 'numeric', minute: '2-digit' });
  // Units follow Home Assistant's unit system (metric: km/h and km), or the card's `units:` option.
  const U = { metric: false };
  const KM = 1.609344;
  const spd = (mph) => Math.round(U.metric ? mph * KM : mph);
  const spdU = () => (U.metric ? 'km/h' : 'mph');
  const distNum = (mi) => (U.metric ? mi * KM : mi);
  const dist = (mi) => { const v = distNum(mi); return (v < 10 ? v.toFixed(1) : String(Math.round(v))) + (U.metric ? ' km' : ' mi'); };
  const short = (ms) => {
    const m = Math.max(1, Math.round(ms / 60000));
    if (m < 60) return tr('{n} min', { n: m });
    const hr = Math.round(m / 60);
    return hr < 24 ? tr('{n} hr', { n: hr }) : tr('{n} d', { n: Math.round(hr / 24) });
  };
  const fmtDur = (ms) => {
    const m = Math.max(1, Math.round(ms / 60000));
    if (m < 60) return tr('{n} min', { n: m });
    return tr('{n} hr', { n: Math.floor(m / 60) }) + (m % 60 ? ' ' + tr('{n} min', { n: m % 60 }) : '');
  };
  const dayLabel = (t) => {
    const d = new Date(t), n = new Date();
    const sd = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
    const diff = Math.round((sd(n) - sd(d)) / 864e5);
    if (diff === 0) return tr('Today');
    if (diff === 1) return tr('Yesterday');
    return d.toLocaleDateString(LOC(), { weekday: 'long', month: 'short', day: 'numeric' });
  };

  let mlPromise = null;
  function loadMapLibre() {
    if (window.maplibregl) return Promise.resolve(window.maplibregl);
    if (mlPromise) return mlPromise;
    mlPromise = import(ML_JS)
      .then((m) => (window.maplibregl = m.default || m))
      .catch((err) => { mlPromise = null; throw err; });
    return mlPromise;
  }

  async function makeCard(cfg, hass) {
    if (!window.loadCardHelpers) throw new Error('Card helpers unavailable');
    const helpers = await window.loadCardHelpers();
    if (cfg.type && cfg.type.startsWith('custom:')) {
      await Promise.race([customElements.whenDefined(cfg.type.slice(7)), new Promise((r) => setTimeout(r, 8000))]);
    }
    const el = helpers.createCardElement(cfg);
    if (hass) el.hass = hass;
    return el;
  }

  const newExternalState = () => ({
    enabled: false, generation: 0, controllers: new Set(),
    snapQ: Promise.resolve(), lastSnapReq: 0, snapMem: new Map(),
    geoQ: Promise.resolve(), lastGeoReq: 0, geoMem: new Map(),
  });
  const staleExternalRequest = () => Object.assign(new Error('External location request is stale'), { name: 'AbortError' });
  function setExternalState(state, enabled, force = false) {
    if (!force && state.enabled === enabled) return false;
    state.enabled = enabled;
    state.generation++;
    for (const controller of state.controllers) controller.abort();
    state.controllers.clear();
    state.snapMem.clear();
    state.geoMem.clear();
    state.snapQ = Promise.resolve();
    state.geoQ = Promise.resolve();
    state.lastSnapReq = 0;
    state.lastGeoReq = 0;
    return true;
  }
  function externalFetch(state, url, options = {}, generation = state.generation) {
    if (!state.enabled || generation !== state.generation) return Promise.reject(staleExternalRequest());
    const controller = new AbortController();
    state.controllers.add(controller);
    return fetch(url, { ...options, signal: controller.signal })
      .then((response) => {
        if (!state.enabled || generation !== state.generation) throw staleExternalRequest();
        return response;
      })
      .finally(() => state.controllers.delete(controller));
  }
  // Purge location caches written by older versions; never persist locations again.
  try {
    Object.keys(localStorage).filter((k) => k.startsWith('fl.snap.') || k.startsWith('fl.geo.'))
      .forEach((k) => localStorage.removeItem(k));
  } catch (e) { /* storage unavailable */ }

  function buildStyle(state) {
    if (!state.enabled) return { version: 8, sources: {}, layers: [{ id: 'bg', type: 'background', paint: { 'background-color': '#0b1424' } }] };
    const ESRI = 'https://server.arcgisonline.com/ArcGIS/rest/services';
    return {
      version: 8,
      sources: {
        dark: { type: 'raster', tiles: [`${ESRI}/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}`], tileSize: 256, maxzoom: 16, attribution: 'Esri, HERE, Garmin, © OpenStreetMap contributors' },
        darkref: { type: 'raster', tiles: [`${ESRI}/Canvas/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}`], tileSize: 256, maxzoom: 16 },
        sat: { type: 'raster', tiles: ['https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}'], tileSize: 256, maxzoom: 19, attribution: 'Imagery © Esri, Maxar, Earthstar Geographics' },
        roads: { type: 'raster', tiles: [`${ESRI}/Reference/World_Transportation/MapServer/tile/{z}/{y}/{x}`], tileSize: 256, maxzoom: 19 },
        labels: { type: 'raster', tiles: [`${ESRI}/Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}`], tileSize: 256, maxzoom: 19 },
        omt: { type: 'vector', url: 'https://tiles.openfreemap.org/planet', attribution: '© OpenFreeMap' },
      },
      layers: [
        { id: 'bg', type: 'background', paint: { 'background-color': '#0b1424' } },
        { id: 'dark', type: 'raster', source: 'dark' },
        { id: 'darkref', type: 'raster', source: 'darkref' },
        { id: 'sat', type: 'raster', source: 'sat', layout: { visibility: 'none' } },
        { id: 'roads', type: 'raster', source: 'roads', layout: { visibility: 'none' }, paint: { 'raster-opacity': 0.55 } },
        { id: 'labels', type: 'raster', source: 'labels', layout: { visibility: 'none' } },
        {
          id: 'bld', type: 'fill-extrusion', source: 'omt', 'source-layer': 'building', minzoom: 14, layout: { visibility: 'none' },
          filter: ['!=', ['get', 'hide_3d'], true],
          paint: {
            'fill-extrusion-color': ['interpolate', ['linear'], ['coalesce', ['get', 'render_height'], 6], 0, '#c9d6e3', 60, '#8fb4d9', 200, '#4fd1ff'],
            'fill-extrusion-height': ['interpolate', ['linear'], ['zoom'], 14, 0, 15.5, ['coalesce', ['get', 'render_height'], 6]],
            'fill-extrusion-base': ['coalesce', ['get', 'render_min_height'], 0],
            'fill-extrusion-opacity': 0.8,
          },
        },
      ],
    };
  }

  function circle(lat, lon, rM) {
    const c = [], dLat = rM / 111320, dLon = rM / (111320 * Math.cos((lat * Math.PI) / 180));
    for (let i = 0; i <= 48; i++) {
      const a = (i / 48) * 2 * Math.PI;
      c.push([lon + dLon * Math.cos(a), lat + dLat * Math.sin(a)]);
    }
    return c;
  }

  // Break a trail where the phone went quiet and jumped a long way, so no fake straight lines.
  function splitLines(pts) {
    const out = [];
    let cur = [];
    for (let i = 0; i < pts.length; i++) {
      const p = pts[i], q = pts[i - 1];
      if (q && p.t - q.t > 30 * 60e3 && mi(q, p) > 1) {
        if (cur.length > 1) out.push(cur);
        cur = [];
      }
      cur.push([p.lon, p.lat]);
    }
    if (cur.length > 1) out.push(cur);
    return out;
  }

  // Top speed of a trip that a single bad GPS fix or a wrong unit can't blow up (a 1.5 mile city
  // trip once showed "top 99 mph"). Speed from movement is measured over 45+ second stretches so
  // GPS jitter averages out. A reported speed only counts when it agrees with how far they moved.
  // Drop single fixes that jump out and straight back (a bad GPS reading), for distance and speed.
  function despike(seg) {
    if (seg.length < 3) return seg;
    const out = [seg[0]];
    for (let i = 1; i < seg.length - 1; i++) {
      const p = out[out.length - 1], q = seg[i], r = seg[i + 1];
      const there = mi(p, q) + mi(q, r), direct = mi(p, r);
      const hrs = Math.max(1 / 3600, (r.t - p.t) / 3600e3);
      if (there > direct * 2.5 + 0.05 && there / hrs > 60) continue; // out and back faster than 60 mph: not a real U-turn
      out.push(q);
    }
    out.push(seg[seg.length - 1]);
    return out;
  }
  function topSpeed(seg, avgMph) {
    seg = despike(seg);
    const win = [];
    for (let i = 0, j = 1; i < seg.length - 1; i++) {
      if (j <= i) j = i + 1;
      while (j < seg.length - 1 && seg[j].t - seg[i].t < 45e3) j++;
      const dt = (seg[j].t - seg[i].t) / 3600e3;
      if (dt < 30 / 3600 || dt > 0.25) continue;
      let dd = 0;
      for (let k = i + 1; k <= j; k++) dd += mi(seg[k - 1], seg[k]);
      win.push(dd / dt);
    }
    win.sort((x, y) => x - y);
    // Second-fastest stretch, so one leftover jump in the data can't set the record.
    let vCalc = win.length ? win[Math.max(0, win.length - 2)] : 0;
    vCalc = Math.min(vCalc, Math.max(avgMph * 3, avgMph + 25), 120);
    const rep = seg.filter((p) => p.spd != null).map((p) => p.spd * 2.23694);
    if (!rep.length) return Math.max(vCalc, avgMph);
    const cap = Math.max(vCalc * 1.5 + 10, avgMph * 2.5 + 10);
    const ok = rep.filter((v) => v <= cap);
    // Most readings implausible: the tracker isn't reporting in m/s, so ignore its speeds.
    if (ok.length < rep.length * 0.7) return Math.max(vCalc, avgMph);
    return Math.max(avgMph, ok.reduce((m, v) => Math.max(m, v), 0));
  }

  // Stops = stayed within ~200 m for 8+ minutes. Trips = the movement between stops.
  function detectTrips(pts) {
    if (pts.length < 2) return [];
    const R = 0.12, MIN = 8 * 60e3;
    const stops = [];
    let a = 0;
    for (let i = 1; i <= pts.length; i++) {
      const p = pts[i];
      if (p && mi(pts[a], p) < R) continue;
      const t0 = pts[a].t, lastIn = pts[i - 1].t;
      let leave = lastIn;
      if (p) {
        const gap = p.t - lastIn;
        const travel = (mi(pts[i - 1], p) / 25) * 3600e3 + 60e3;
        if (gap > 5 * 60e3) leave = Math.max(lastIn, p.t - travel);
      } else {
        leave = Date.now();
      }
      if (leave - t0 >= MIN) stops.push({ a, b: i - 1, t0, t1: leave, open: !p });
      a = i;
    }
    const trips = [];
    const mk = (i0, i1, t0, t1, live, partial) => {
      const seg = pts.slice(i0, i1 + 1);
      if (seg.length < 2) return;
      const clean = despike(seg);
      let d = 0;
      for (let k = 1; k < clean.length; k++) d += mi(clean[k - 1], clean[k]);
      if (d < 0.25) return;
      const dur = Math.max(60e3, t1 - t0);
      const avgMph = d / (dur / 3600e3);
      trips.push({ pts: seg, t0, t1, dist: d, maxMph: topSpeed(seg, avgMph), avgMph, live, partial, from: seg[0], to: seg[seg.length - 1] });
    };
    const last = pts[pts.length - 1];
    if (!stops.length) {
      mk(0, pts.length - 1, pts[0].t, last.t, Date.now() - last.t < 15 * 60e3, true);
    } else {
      if (stops[0].a > 0) mk(0, stops[0].a, pts[0].t, stops[0].t0, false, true);
      for (let k = 0; k < stops.length - 1; k++) mk(stops[k].b, stops[k + 1].a, stops[k].t1, stops[k + 1].t0, false, false);
      const L = stops[stops.length - 1];
      if (!L.open && L.b < pts.length - 1) mk(L.b, pts.length - 1, L.t1, last.t, true, false);
    }
    return trips.reverse();
  }

  /* ---------- road snapping (public OSRM servers for now; swap for a self-hosted one later) ---------- */
  const SNAP_URL = {
    car: 'https://router.project-osrm.org/match/v1/driving/',
    foot: 'https://routing.openstreetmap.de/routed-foot/match/v1/driving/',
  };
  function snapQueued(state, generation, fn) {
    const p = state.snapQ.then(async () => {
      if (!state.enabled || state.generation !== generation) throw staleExternalRequest();
      const wait = state.lastSnapReq + 1100 - Date.now();
      if (wait > 0) await new Promise((r) => setTimeout(r, wait));
      if (!state.enabled || state.generation !== generation) throw staleExternalRequest();
      state.lastSnapReq = Date.now();
      return fn();
    });
    state.snapQ = p.catch(() => {});
    return p;
  }
  const snapKey = (t) => 'fl.snap.v2.' + Math.round(t.t0) + '.' + t.pts.length + '.' + Math.round(t.to.lat * 1e4) + '.' + Math.round(t.to.lon * 1e4);
  function snapSave(state, key, val) { state.snapMem.set(key, val); }
  // Road snapping that leaves off-road stretches alone: a point counts as on a road only when the
  // matcher places it within 30 m of where the phone was, and a hop between two points only follows
  // the road when the road path is not a big detour. Everything else is drawn exactly as recorded.
  const OFFROAD_M = 30;
  async function snapTrip(t, state) {
    if (!state.enabled) return null;
    const generation = state.generation;
    const key = snapKey(t);
    const mem = state.snapMem.get(key);
    if (mem && mem.coords) return mem;
    if (mem && mem.fail && Date.now() - mem.fail < 5 * 60e3) return null;
    const base = t.maxMph && t.maxMph < 12 ? SNAP_URL.foot : SNAP_URL.car;
    const pts = [];
    for (const p of t.pts) { const q = pts[pts.length - 1]; if (!q || mi(q, p) > 0.01) pts.push(p); }
    if (pts.length < 2) return null;
    const coords = [];
    const add = (c) => { const q = coords[coords.length - 1]; if (!q || q[0] !== c[0] || q[1] !== c[1]) coords.push(c); };
    let meters = 0, matched = false, offroad = 0;
    try {
      for (let i = 0; i < pts.length - 1; i += 89) {
        const chunk = pts.slice(i, i + 90);
        if (chunk.length < 2) break;
        let prev = 0;
        const ts = chunk.map((p) => { let v = Math.round(p.t / 1000); if (v <= prev) v = prev + 1; prev = v; return v; });
        const url = base + chunk.map((p) => p.lon.toFixed(6) + ',' + p.lat.toFixed(6)).join(';')
          + '?geometries=geojson&overview=false&steps=true&gaps=ignore'
          + '&timestamps=' + ts.join(';') + '&radiuses=' + chunk.map(() => 40).join(';');
        const res = await snapQueued(state, generation, async () => {
          const r = await externalFetch(state, url, {}, generation);
          if (!r.ok && r.status !== 400) throw new Error('road matching ' + r.status);
          return r.json();
        });
        if (!state.enabled || state.generation !== generation) return null;
        const tp = (res.code === 'Ok' && res.tracepoints) || [];
        const ms = (res.code === 'Ok' && res.matchings) || [];
        const on = chunk.map((p, k) => {
          const x = tp[k];
          return !!(x && x.location && mi(p, { lat: x.location[1], lon: x.location[0] }) * 1609.34 <= OFFROAD_M);
        });
        add([chunk[0].lon, chunk[0].lat]);
        for (let k = 0; k < chunk.length - 1; k++) {
          const a = tp[k], b = tp[k + 1], p = chunk[k], q = chunk[k + 1];
          const straight = mi(p, q) * 1609.34;
          let leg = null;
          if (on[k] && on[k + 1] && a && b && a.matchings_index === b.matchings_index && b.waypoint_index === a.waypoint_index + 1) {
            leg = ms[a.matchings_index] && ms[a.matchings_index].legs && ms[a.matchings_index].legs[a.waypoint_index];
            if (leg && leg.distance > straight * 2.5 + 150) leg = null; // road path is a big detour: they cut across
          }
          if (leg) {
            matched = true;
            meters += leg.distance || 0;
            for (const s of leg.steps || []) for (const c of (s.geometry && s.geometry.coordinates) || []) add(c);
          } else {
            offroad += straight;
            meters += straight;
            add([q.lon, q.lat]);
          }
        }
      }
    } catch (e) {
      if (state.enabled && state.generation === generation) state.snapMem.set(key, { fail: Date.now() });
      return null;
    }
    if (!matched && !offroad) { state.snapMem.set(key, { fail: Date.now() }); return null; }
    const val = { coords, miles: meters / 1609.34, offroadMiles: offroad / 1609.34 };
    state.snapMem.set(key, val);
    if (!t.live && matched) snapSave(state, key, val); // nothing matched at all: try the road service again next time
    return val;
  }

  async function driveHome(lat, lon, hLat, hLon, state) {
    if (!state.enabled) throw new Error("External location services disabled");
    const generation = state.generation;
    const url = SNAP_URL.car.replace('/match/', '/route/') + lon.toFixed(5) + ',' + lat.toFixed(5) + ';' + hLon.toFixed(5) + ',' + hLat.toFixed(5) + '?overview=false';
    const res = await snapQueued(state, generation, async () => {
      const response = await externalFetch(state, url, {}, generation);
      return response.json();
    });
    if (!state.enabled || state.generation !== generation) throw staleExternalRequest();
    if (res.code !== 'Ok' || !res.routes || !res.routes.length) throw new Error('no route');
    return { mi: res.routes[0].distance / 1609.34, min: res.routes[0].duration / 60 };
  }

  /* ---------- address + business names (public OpenStreetMap lookup for now; swap for self-hosted later) ---------- */
  const GEO_URL = 'https://nominatim.openstreetmap.org/reverse?format=jsonv2&addressdetails=1&zoom=18';
  const geoKey = (lat, lon) => 'fl.geo.' + (+lat).toFixed(4) + ',' + (+lon).toFixed(4);
  function geoCached(state, lat, lon) {
    const k = geoKey(lat, lon);
    if (state.geoMem.has(k)) return state.geoMem.get(k);
    return undefined;
  }
  function geoLabel(j) {
    const a = j.address || {};
    const street = [a.house_number, a.road].filter(Boolean).join(' ');
    const town = a.city || a.town || a.village || a.hamlet || a.suburb || '';
    const biz = j.name && j.category && !['highway', 'place', 'boundary', 'landuse', 'railway', 'natural', 'waterway'].includes(j.category) ? j.name : '';
    const addr = [street, town].filter(Boolean).join(', ') || String(j.display_name || '').split(',').slice(0, 2).join(',');
    return { name: biz, addr, road: a.road || '', short: biz || street || town || addr };
  }
  function reverseGeo(lat, lon, state) {
    if (!state.enabled) return Promise.resolve(null);
    const generation = state.generation;
    const k = geoKey(lat, lon);
    const c = geoCached(state, lat, lon);
    if (c !== undefined) return Promise.resolve(c);
    if (state.geoMem.has(k + 'p')) return state.geoMem.get(k + 'p');
    const failAt = state.geoMem.get(k + 'f');
    if (failAt && Date.now() - failAt < 5 * 60e3) return Promise.resolve(null);
    const run = state.geoQ.then(async () => {
      if (!state.enabled || state.generation !== generation) throw staleExternalRequest();
      const wait = state.lastGeoReq + 1200 - Date.now();
      if (wait > 0) await new Promise((r) => setTimeout(r, wait));
      if (!state.enabled || state.generation !== generation) throw staleExternalRequest();
      state.lastGeoReq = Date.now();
      const r = await externalFetch(state, `${GEO_URL}&lat=${(+lat).toFixed(5)}&lon=${(+lon).toFixed(5)}`, {}, generation);
      if (!r.ok) throw new Error('address lookup ' + r.status);
      return r.json();
    });
    state.geoQ = run.catch(() => {});
    const p = run.then((j) => {
      if (!state.enabled || state.generation !== generation) return null;
      const v = j && !j.error ? geoLabel(j) : null;
      state.geoMem.set(k, v);
      return v;
    }).catch(() => {
      if (state.enabled && state.generation === generation) state.geoMem.set(k + 'f', Date.now());
      return null;
    });
    state.geoMem.set(k + 'p', p);
    p.finally(() => {
      if (state.geoMem.get(k + 'p') === p) state.geoMem.delete(k + 'p');
    });
    return p;
  }

  /* ---------- alert rules ---------- */
  const DAYS = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'];
  const DAY_NAME_EN = { mon: 'Mon', tue: 'Tue', wed: 'Wed', thu: 'Thu', fri: 'Fri', sat: 'Sat', sun: 'Sun' };
  const DAY_NAME = new Proxy(DAY_NAME_EN, { get: (o, k) => (o[k] == null ? undefined : tr(o[k])) });
  const RULE_ICON = { arrive: 'mdi:map-marker-check', leave: 'mdi:map-marker-off', not_left: 'mdi:clock-alert-outline', not_arrived: 'mdi:clock-alert-outline' };
  const fmtClock = (hhmm) => {
    const [hh, mm] = String(hhmm || '00:00').split(':').map(Number);
    const d = new Date();
    d.setHours(hh || 0, mm || 0, 0, 0);
    return d.toLocaleTimeString(LOC(), { hour: 'numeric', minute: '2-digit' });
  };
  const subsOf = (m) => m.subs || (m.owner ? { [m.owner]: m.notify || [] } : {});
  const daysLabel = (days) => {
    const s = DAYS.filter((d) => (days || []).includes(d));
    if (s.length === 7) return tr('Every day');
    if (s.join() === 'mon,tue,wed,thu,fri') return tr('Weekdays (Mon–Fri)');
    if (s.join() === 'sat,sun') return tr('Weekends');
    return s.map((d) => DAY_NAME[d]).join(', ');
  };

  /* ---------------- Family Locator page ---------------- */
  const PM_CSS = `
  :host{display:block;height:100%}
  .wrap{height:100%;box-sizing:border-box;display:flex;flex-direction:column;gap:12px;padding:14px 16px 30px;color:#e8f4ff;font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
    background:radial-gradient(1200px 600px at 85% -10%,rgba(40,120,200,.28),transparent 60%),radial-gradient(900px 500px at -10% 110%,rgba(120,60,220,.22),transparent 60%),#070d18}
  header{display:flex;align-items:center;gap:10px}
  .back{all:unset;cursor:pointer;touch-action:manipulation;-webkit-tap-highlight-color:transparent;width:48px;height:48px;border-radius:50%;display:grid;place-items:center;background:rgba(255,255,255,.06);border:1px solid rgba(79,209,255,.3);color:#4fd1ff;flex:0 0 auto}
  .ttl{flex:1;display:flex;align-items:center;gap:8px;font-size:20px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;min-width:0}
  .ttl span{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .ttl ha-icon{color:#4fd1ff;filter:drop-shadow(0 0 6px #4fd1ff);flex:0 0 auto}
  .seg{display:flex;background:rgba(8,18,32,.75);border:1px solid rgba(79,209,255,.3);border-radius:12px;padding:3px;backdrop-filter:blur(8px)}
  .seg button{border:0;background:none;color:#9fb6cc;font:600 13px system-ui,sans-serif;padding:7px 11px;border-radius:9px;cursor:pointer;display:flex;align-items:center;gap:5px}
  .seg button ha-icon{--mdc-icon-size:16px}
  .seg button.on{background:rgba(79,209,255,.22);color:#fff;box-shadow:inset 0 0 0 1px rgba(79,209,255,.6)}
  .body{flex:1;min-height:0;display:grid;grid-template-columns:1.75fr 1fr;gap:14px}
  .mapbox{position:relative;min-height:0;border-radius:18px;overflow:hidden;border:1px solid rgba(79,209,255,.3);box-shadow:0 0 30px rgba(79,209,255,.14);background:#0b1424}
  .map{position:absolute;inset:0}
  .map canvas{touch-action:none;outline:none}
  .map>*{--ha-card-border-radius:0;--ha-card-border-width:0;--ha-card-box-shadow:none}
  .modes{position:absolute;top:10px;right:10px;z-index:3}
  .recenter{all:unset;position:absolute;top:58px;right:10px;z-index:3;width:38px;height:38px;border-radius:12px;display:grid;place-items:center;cursor:pointer;background:rgba(8,18,32,.75);border:1px solid rgba(79,209,255,.3);color:#4fd1ff;backdrop-filter:blur(8px)}
  .mapnote{position:absolute;left:50%;bottom:14px;transform:translateX(-50%);z-index:4;display:none;padding:8px 14px;border-radius:12px;background:rgba(8,18,32,.88);border:1px solid rgba(79,209,255,.4);font-size:13px;max-width:85%;text-align:center}
  .mapnote.show{display:block}
  .tripcard{position:absolute;left:10px;right:10px;bottom:10px;z-index:4;display:none;padding:12px 14px;border-radius:16px;background:rgba(8,18,32,.88);border:1px solid rgba(79,209,255,.45);backdrop-filter:blur(10px);box-shadow:0 0 20px rgba(0,0,0,.4)}
  .tripcard.show{display:block}
  .tclose{all:unset;position:absolute;top:8px;right:8px;width:30px;height:30px;border-radius:50%;display:grid;place-items:center;cursor:pointer;background:rgba(255,255,255,.08);color:#c5d6e6}
  .route{display:flex;align-items:center;gap:6px;font-size:14px;font-weight:600;color:#e8f4ff;min-width:0;flex-wrap:wrap;margin-top:4px}
  .route ha-icon{--mdc-icon-size:16px;color:#7fa3c2}
  .route.big{font-size:15px;padding-right:34px}
  .route .dot{width:10px;height:10px;border-radius:50%;display:inline-block;border:2px solid #fff}
  .dot.a{background:#3ddc84}.dot.b{background:#ff5470}
  .sub{font-size:12px;color:#8aa3b8;margin-top:3px}
  .stats{display:grid;grid-template-columns:repeat(4,1fr);gap:6px;margin-top:10px}
  .stats div{background:rgba(255,255,255,.05);border-radius:10px;padding:6px 4px;text-align:center}
  .stats b{display:block;font-size:17px;color:#fff}
  .stats span{font-size:11px;color:#8aa3b8;text-transform:uppercase;letter-spacing:.06em}
  .side{min-height:0;overflow-y:auto;display:flex;flex-direction:column;gap:8px;padding-right:2px}
  .sec{font-size:12px;letter-spacing:.16em;text-transform:uppercase;color:#7fa3c2;margin:6px 2px 0}
  .person,.trip,.allback{all:unset;box-sizing:border-box;cursor:pointer}
  .person{display:flex;gap:12px;padding:12px;border-radius:16px;background:rgba(255,255,255,.05);border:1px solid rgba(255,255,255,.08);transition:all .2s}
  .person:active,.trip:active{transform:scale(.99)}
  .av{position:relative;flex:0 0 46px;height:46px;border-radius:50%;display:grid;place-items:center;background:linear-gradient(135deg,#1f6fb2,#6a3fd1);font-weight:700;font-size:16px;box-shadow:0 0 0 2px var(--c,#4fd1ff)}
  .av img{width:100%;height:100%;border-radius:50%;object-fit:cover}
  .av i{position:absolute;right:-2px;bottom:-2px;width:13px;height:13px;border-radius:50%;border:2px solid #070d18;background:#6b7c8f}
  .av.sm{flex-basis:38px;height:38px;font-size:14px}
  .home .av i{background:#3ddc84;box-shadow:0 0 8px #3ddc84}.away .av i{background:#ffb020}.zone .av i{background:#4fd1ff;box-shadow:0 0 8px #4fd1ff}.off .av i{background:#ff6b6b}.drive .av i{background:#c084fc;box-shadow:0 0 8px #c084fc}
  .info{flex:1;min-width:0}
  .row1{display:flex;justify-content:space-between;gap:8px;align-items:baseline}
  .nm{font-weight:700;font-size:16px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .st{font-size:13px;font-weight:700;color:#4fd1ff;white-space:nowrap}
  .home .st{color:#3ddc84}.away .st{color:#ffb020}.off .st{color:#ff7a7a}.drive .st{color:#c084fc}
  .addr{font-size:13px;color:#c5d6e6;margin-top:4px;display:flex;gap:4px;align-items:flex-start;line-height:1.35}
  .addr ha-icon{--mdc-icon-size:15px;color:#7fa3c2;flex:0 0 auto}
  .chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px}
  .chip{display:inline-flex;align-items:center;gap:4px;font-size:12px;padding:3px 8px;border-radius:999px;background:rgba(255,255,255,.07);color:#d7e6f3}
  .chip ha-icon{--mdc-icon-size:14px}
  .chip.moving{background:rgba(79,209,255,.22);color:#fff}.chip.low{background:rgba(255,90,90,.2);color:#ffb3b3}.chip.dim{color:#8aa3b8}
  .chip.go{background:rgba(79,209,255,.14);color:#4fd1ff}
  .chip.bad{background:rgba(255,90,90,.18);color:#ffb3b3}
  .dweek{display:flex;align-items:center;justify-content:space-between;gap:8px;text-align:center;padding:4px 0}
  .dweek button[disabled]{opacity:.3;pointer-events:none}
  .dtiles{display:grid;grid-template-columns:repeat(4,1fr);gap:6px}
  .dtile{all:unset;box-sizing:border-box;cursor:pointer;display:flex;flex-direction:column;align-items:center;gap:2px;padding:10px 4px;border-radius:14px;background:rgba(255,255,255,.05);border:1px solid rgba(255,255,255,.08);text-align:center}
  .dtile.on{border-color:#4fd1ff;background:rgba(79,209,255,.12)}
  .dtile ha-icon{--mdc-icon-size:18px;color:#7fa3c2}
  .dtile b{font-size:20px;color:#fff}
  .dtile b i{font-style:normal;font-size:11px;margin-left:3px}.dtile b i.up{color:#ff8a8a}.dtile b i.down{color:#3ddc84}
  .dtile span{font-size:11px;color:#8aa3b8;line-height:1.2}
  .dchart{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;align-items:end;padding:4px 2px 0}
  .dbar{all:unset;box-sizing:border-box;cursor:pointer;display:flex;flex-direction:column;align-items:center;gap:4px}
  .dbar div{width:60%;border-radius:6px 6px 2px 2px;background:rgba(127,163,194,.45)}
  .dbar.on div{background:#4fd1ff}
  .dbar b{font-size:13px;color:#fff}.dbar span{font-size:11px;color:#8aa3b8;text-align:center}
  .help{font-size:12px;color:#ffcf8a;margin-top:6px;line-height:1.4}
  .place{display:flex;align-items:center;gap:10px;padding:10px 12px;border-radius:14px;background:rgba(255,255,255,.04);border:1px solid rgba(255,255,255,.06)}
  .place ha-icon{color:#4fd1ff}
  .pn{flex:1;font-weight:600}
  .pw{font-size:13px;color:#c5d6e6;text-align:right}
  .dim{color:#6f879c}
  .hint{font-size:12px;color:#7fa3c2;padding:4px 2px 8px;line-height:1.4}
  .empty{padding:14px;border-radius:14px;background:rgba(255,255,255,.04);color:#c5d6e6;font-size:14px}
  .sech{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-top:6px}
  .form{display:flex;flex-direction:column;gap:9px;padding:14px;border-radius:16px;background:rgba(255,255,255,.04);border:1px solid rgba(79,209,255,.25)}
  .fh{font-size:18px;font-weight:700}
  label.f{font-size:12px;color:#7fa3c2;text-transform:uppercase;letter-spacing:.1em;margin-top:4px}
  .in{box-sizing:border-box;width:100%;min-width:0;padding:10px 12px;border-radius:12px;background:#0f1b2d;border:1px solid rgba(79,209,255,.3);color:#e8f4ff;font:15px system-ui,sans-serif;outline:none}
  .in:focus{border-color:#4fd1ff}
  .row{display:flex;gap:8px;align-items:center}
  .row .in{flex:1}
  .days{display:flex;gap:6px;flex-wrap:wrap}
  .day,.btn,.geo{all:unset;box-sizing:border-box;cursor:pointer}
  .day{padding:8px 10px;border-radius:10px;background:rgba(255,255,255,.06);font-weight:600;font-size:13px;color:#9fb6cc}
  .day.on{background:rgba(79,209,255,.25);color:#fff;box-shadow:inset 0 0 0 1px #4fd1ff}
  .btn{text-align:center;padding:11px 14px;border-radius:12px;font-weight:700;font-size:14px;background:#4fd1ff;color:#04121f;display:inline-flex;align-items:center;justify-content:center;gap:6px;flex:1}
  .btn ha-icon{--mdc-icon-size:18px}
  .btn.ghost{background:rgba(255,255,255,.08);color:#c5d6e6}
  .btn.small{padding:6px 10px;font-size:13px;flex:0 0 auto;border-radius:10px}
  .btn.danger{color:#ff8a8a}
  .chk{display:flex;align-items:center;gap:8px;font-size:14px;color:#e8f4ff}
  .chk input{width:18px;height:18px;accent-color:#4fd1ff}
  .row.acts{flex-wrap:wrap}
  .maponly .side,.maponly .hours{display:none}
  .maponly .body{display:flex;flex-direction:column}
  .maponly .mapbox{flex:1;min-height:320px}
  @media (max-width:700px) and (orientation:portrait){
    .maponly .mapbox{height:calc(100vh - 140px);height:calc(100dvh - 140px)}
  }
  .picks{display:flex;flex-direction:column;gap:6px;padding:2px 0 4px 26px}
  .geo{display:block;padding:8px 10px;border-radius:10px;background:rgba(255,255,255,.05);font-size:13px;line-height:1.35}
  .msg{font-size:13px;color:#ffcf8a;line-height:1.4}
  .rule{display:flex;align-items:center;gap:10px;padding:10px 12px;border-radius:14px;background:rgba(255,255,255,.04);border:1px solid rgba(255,255,255,.06)}
  .rule>ha-icon{color:#4fd1ff;flex:0 0 auto}
  .rule .rt{flex:1;min-width:0;font-size:14px;font-weight:600}
  .rule.off{opacity:.55}
  .place .btn.small{margin-left:6px}
  .dd{all:unset;box-sizing:border-box;cursor:pointer;-webkit-tap-highlight-color:transparent;display:flex;align-items:center;gap:10px;width:100%;padding:12px 14px;margin-top:6px;border-radius:14px;background:rgba(255,255,255,.04);border:1px solid rgba(255,255,255,.08)}
  .dd .ddt{font-size:12px;letter-spacing:.16em;text-transform:uppercase;color:#7fa3c2}
  .dd .dds{flex:1;text-align:right;font-size:13px;color:#c5d6e6;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .dd.warn .dds{color:#ffb020}
  .dd ha-icon,.phr ha-icon{color:#7fa3c2;transition:transform .2s;flex:0 0 auto}
  .dd.open ha-icon,.ph.open .phr ha-icon{transform:rotate(180deg)}
  .ddb{display:flex;flex-direction:column;gap:8px;margin-top:8px}
  .ddb .row{flex-wrap:wrap}
  .ph{border-radius:14px;background:rgba(255,255,255,.04);border:1px solid rgba(255,255,255,.06)}
  .phr{all:unset;box-sizing:border-box;cursor:pointer;-webkit-tap-highlight-color:transparent;display:flex;align-items:center;gap:10px;width:100%;padding:11px 12px}
  .phr .pn{flex:0 1 auto;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .phr .pw{flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .ph .dot{width:9px;height:9px;border-radius:50%;flex:0 0 auto}
  .ph .dot.ok{background:#3ddc84;box-shadow:0 0 6px #3ddc84}
  .ph .dot.bad{background:#ffb020;box-shadow:0 0 6px #ffb020}
  .phx{padding:0 12px 10px 31px;display:flex;flex-direction:column;gap:8px}
  .phx .pw{text-align:left}
  .phx .pw.warnx{color:#ffb020}
  .srcopt.cur{border:1px solid rgba(61,220,132,.5);border-radius:14px}
  .srcopt.off{opacity:.55;cursor:default}
  .srcopt{background:rgba(255,255,255,.04);border-radius:14px}
  .srcopt ha-icon{color:#4fd1ff}
  .form.warn .wi{display:flex;gap:10px;align-items:flex-start;font-size:14px;line-height:1.45;margin:4px 0}
  .form.warn .wi ha-icon{flex:0 0 auto;--mdc-icon-size:20px}
  .form.warn .fh ha-icon{--mdc-icon-size:22px;vertical-align:-4px}
  .crosshair{position:absolute;left:50%;top:50%;width:30px;height:30px;margin:-15px 0 0 -15px;z-index:3;pointer-events:none;display:none;border:2px solid #fff;border-radius:50%;box-shadow:0 0 0 2px rgba(0,0,0,.4),0 0 12px #4fd1ff}
  .crosshair::after{content:'';position:absolute;left:50%;top:50%;width:6px;height:6px;margin:-3px 0 0 -3px;border-radius:50%;background:#4fd1ff}
  .crosshair.show{display:block}
  .lite .hours{display:none}
  .kid{display:inline-block;margin-left:6px;padding:1px 6px;border-radius:6px;background:rgba(255,176,32,.2);color:#ffb020;font-size:11px;font-weight:700;letter-spacing:.06em;vertical-align:middle}
  .allback{display:inline-flex;align-items:center;gap:2px;color:#4fd1ff;font-weight:600;font-size:14px;padding:4px 2px}
  .tphead{display:flex;align-items:center;gap:12px;padding:4px 2px}
  .trip{display:block;padding:12px;border-radius:16px;background:rgba(255,255,255,.05);border:1px solid rgba(255,255,255,.08);transition:all .2s}
  .trip.sel{border-color:#4fd1ff;background:rgba(79,209,255,.1);box-shadow:0 0 18px rgba(79,209,255,.25)}
  .trip.live{border-color:rgba(61,220,132,.6)}
  .follow{display:flex;gap:14px;align-items:center;padding-right:34px}
  .spd{flex:0 0 76px;height:76px;border-radius:50%;border:3px solid #4fd1ff;display:grid;place-content:center;text-align:center;box-shadow:0 0 18px rgba(79,209,255,.45);background:rgba(79,209,255,.08)}
  .spd b{font-size:28px;line-height:1;color:#fff}
  .spd span{font-size:11px;color:#8aa3b8;text-transform:uppercase;letter-spacing:.08em}
  .fi{min-width:0;flex:1}
  .mode{display:flex;gap:6px;align-items:center;font-weight:700;font-size:15px;color:#3ddc84}
  .mode ha-icon{--mdc-icon-size:18px}
  .mode.stopped{color:#ffb020}
  .where{font-size:15px;font-weight:600;margin-top:3px;color:#e8f4ff;line-height:1.3}
  .where .sub{font-weight:400;font-size:13px;color:#c5d6e6}
  .chip.follow-go{background:rgba(61,220,132,.18);color:#3ddc84}
  .tt{display:flex;justify-content:space-between;font-size:13px;color:#9fb6cc;font-weight:600}
  .lv{color:#3ddc84;animation:blink 1.6s infinite}
  @keyframes blink{50%{opacity:.4}}
  .pm{position:absolute;width:44px;height:44px;cursor:pointer}
  .pm .pav{position:absolute;inset:0;border-radius:50%;border:3px solid var(--c);background:#0b1424;display:grid;place-items:center;font:700 14px system-ui,sans-serif;color:#fff;box-shadow:0 0 14px var(--c);overflow:hidden}
  .pm .pav img{width:100%;height:100%;object-fit:cover}
  :host([offscreen]) *{animation-play-state:paused!important}
  .pm .pulse{position:absolute;inset:-10px;border-radius:50%;background:var(--c);opacity:.35;animation:pulse 2.2s ease-out infinite;pointer-events:none}
  @keyframes pulse{0%{transform:scale(.5);opacity:.5}100%{transform:scale(1.6);opacity:0}}
  .pm .pst{position:absolute;bottom:52px;left:50%;transform:translateX(-50%);white-space:nowrap;padding:3px 8px;border-radius:10px;background:rgba(8,18,32,.92);border:1px solid rgba(255,255,255,.18);font:600 11.5px system-ui,sans-serif;color:#e8f4ff;box-shadow:0 2px 8px rgba(0,0,0,.4);pointer-events:none}
  .pm .pst.drive{color:#3ddc84;border-color:rgba(61,220,132,.5)}
  .pm .pst.home{color:#4fd1ff}
  .pm .pst.off{color:#ffb020;border-color:rgba(255,176,32,.5)}
  .pm .ptag{position:absolute;top:50px;left:50%;transform:translateX(-50%);white-space:nowrap;padding:2px 8px;border-radius:8px;background:rgba(8,18,32,.88);border:1px solid var(--c);font:600 12px system-ui,sans-serif;color:#fff}
  .pm .needle{display:none;position:absolute;left:50%;top:50%;height:2px;margin-top:-1px;transform-origin:0 50%;background:var(--c);box-shadow:0 0 4px rgba(0,0,0,.8);pointer-events:none;z-index:-1}
  .pm .needle::after{content:'';position:absolute;right:-5px;top:-4px;width:10px;height:10px;border-radius:50%;background:var(--c);border:2px solid #fff;box-sizing:border-box;box-shadow:0 0 6px rgba(0,0,0,.7)}
  .pm.grp .needle{display:block}
  .pm.grp .pulse,.pm.grp .pst{display:none}
  .pm.grp .ptag{top:46px;font-size:11px;padding:1px 6px}
  .pm.grp:hover,.pm.grp.top{z-index:5}
  .pin{width:16px;height:16px;border-radius:50%;border:3px solid #fff;box-shadow:0 0 10px rgba(0,0,0,.7)}
  .pin.a{background:#3ddc84}.pin.b{background:#ff5470}
  .maplibregl-ctrl-group{background:rgba(8,18,32,.8)!important;border:1px solid rgba(79,209,255,.3);box-shadow:none!important}
  .maplibregl-ctrl-group button+button{border-top:1px solid rgba(79,209,255,.2)!important}
  .maplibregl-ctrl-group button .maplibregl-ctrl-icon{filter:invert(1) hue-rotate(180deg)}
  .maplibregl-ctrl-attrib{background:rgba(8,18,32,.7)!important;color:#9fb6cc}
  .maplibregl-ctrl-attrib a{color:#9fb6cc}
  .wrap.mobile{height:auto;min-height:100%;padding:12px 12px 56px}
  .mobile .body{display:flex;flex-direction:column}
  .mobile .mapbox{height:56vh;flex:0 0 auto}
  .mobile .side{overflow:visible}
  .mobile .ttl{font-size:17px}
  .mobile .seg button{padding:7px 9px}
  .mobile .modes span{display:none}
  .mobile .stats b{font-size:15px}
  @media (max-width:700px) and (orientation:portrait){
    .wrap{height:auto;min-height:100%;padding:12px 12px 56px}
    .body{display:flex;flex-direction:column}
    .mapbox{height:56vh;flex:0 0 auto}
    .side{overflow:visible}
    .ttl{font-size:17px}
    .seg button{padding:7px 9px}
    .modes span{display:none}
    .stats b{font-size:15px}
  }`;

  class PeopleMapCard extends HTMLElement {
    constructor() {
      super();
      this._external = newExternalState();
      this._identityEpoch = 0;
      this._accessEpoch = 0;
    }

    setConfig(c) {
      this._config = Object.assign({ hours: 24 }, c || {});
      this._hours = Number(this._config.hours) || 24;
      let m = null;
      try { m = localStorage.getItem('familyLocator.mode'); } catch (e) { m = null; }
      this._mode = ['map', 'sat', '3d'].includes(m) ? m : this._config.map_mode || 'sat';
      this._panel = 'people';
      this._person = null;
      this._trip = null;
      this._hist = {};
      this._markers = {};
      this._pins = {};
      this._persons = [];
      this._me = null;        // what this login may see and do (from Family Locator)
      this._hidden = [];      // people an admin hid from the map (from Family Locator)
      this._meReady = false;
      this._followTrail = false;
      this._sig = '';
    }
    set hass(h) {
      const uid = h.user && h.user.id;
      if (this._sessionUser !== uid) {
        this._sessionUser = uid;
        this._identityEpoch++;
        this._accessEpoch++;
        this._flPollToken = null;
        this._flBusy = false;
        this._permissionKey = null;
        setExternalState(this._external, false, true);
        if (this._mapObj) {
          this._mapObj.remove();
          this._mapObj = null; this._mapReady = false; this._mapInit = false;
          this._markers = {}; this._pins = {};
        }
        this._hist = {}; this._drive = {}; this._fl = []; this._flAt = 0;
        this._me = null; this._meReady = false;
      }
      const u = this._config.units;
      U.metric = u === 'metric' || (u !== 'imperial' && !!(h.config && h.config.unit_system && h.config.unit_system.length === 'km'));
      this._raw = h;
      this._hass = flView(h);
      // Language: the card's `language:` option, else the user's Home Assistant language.
      const cl = this._config.language;
      loadLang(cl && cl !== 'auto' ? cl : (h.locale && h.locale.language) || h.language, () => this._langReady());
      if (!this._root) this._init();
      else if (this._lang !== I18N.lang) this._langReady();
      if (this._fbMap) this._fbMap.hass = h;
      this._queue();
    }
    // perf: only refresh the map while its page is on screen, and at most once a second
    _queue() {
      if (!this._io) {
        this._io = new IntersectionObserver((es) => {
          const v = es.some((e) => e.isIntersecting);
          if (v === this._vis) return;
          this._vis = v; this.toggleAttribute('offscreen', !v);
          if (v) { this._sig = ''; this._update(); if (this._mapObj) this._mapObj.resize(); }
        });
        this._io.observe(this);
      }
      if (this._vis === false && this._mapReady) return;
      if (this._qt) return;
      this._qt = setTimeout(() => { this._qt = null; this._update(); }, this._mapReady ? 1000 : 50);
    }
    getCardSize() { return 10; }
    connectedCallback() {
      clearInterval(this._tick);
      this._tick = setInterval(() => { if (this._vis === false) return; this._sig = ''; this._update(); }, 30000);
      if (this._mapObj) setTimeout(() => this._mapObj.resize(), 150);
    }
    disconnectedCallback() { clearInterval(this._tick); }

    _init() {
      this._root = this.attachShadow({ mode: 'open' });
      this._lang = I18N.lang;
      const mobile = this._stacked();
      const modes = [['map', 'mdi:map', tr('Map')], ['sat', 'mdi:satellite-variant', tr('Satellite')], ['3d', 'mdi:city-variant-outline', tr('3D')]];
      this._root.innerHTML = `<link rel="stylesheet" href="${ML_CSS}"><style>${PM_CSS}</style>
        <div class="wrap ${mobile ? 'mobile' : ''} ${this._lite() ? 'lite' : ''} ${this._config.map_only ? 'maponly' : ''}">
          <header>
            <button class="back" title="${tr('Back')}"><ha-icon icon="mdi:chevron-left"></ha-icon></button>
            <div class="ttl"><ha-icon icon="mdi:radar"></ha-icon><span class="ttlt">${esc(this._config.title || tr('Family Locator'))}</span></div>
            <div class="seg hours">${[[24, '24h'], [72, '3d'], [168, '7d']].map(([v, l]) => `<button data-h="${v}">${tr(l)}</button>`).join('')}</div>
          </header>
          <div class="body">
            <div class="mapbox">
              <div class="map"></div>
              <div class="seg modes">${modes.map(([v, i, l]) => `<button data-m="${v}"><ha-icon icon="${i}"></ha-icon><span>${l}</span></button>`).join('')}</div>
              <button class="recenter" title="${tr('Re-center')}"><ha-icon icon="mdi:crosshairs-gps"></ha-icon></button>
              <div class="crosshair"></div>
              <div class="tripcard"></div>
              <div class="mapnote"></div>
            </div>
            <div class="side"></div>
          </div>
        </div>`;
      const r = this._root;
      // Tap = pointerup on touch screens (some wall-display browsers drop the click); ignore the click that follows.
      const bk = r.querySelector('.back');
      const fireBack = () => { const t = Date.now(); if (t - (this._bkAt || 0) < 600) return; this._bkAt = t; this._goBack(); };
      bk.addEventListener('pointerup', (e) => { if (e.pointerType !== 'mouse') fireBack(); });
      bk.addEventListener('touchend', (e) => { if (e.cancelable) e.preventDefault(); fireBack(); }, { passive: false });
      bk.addEventListener('click', fireBack);
      r.querySelectorAll('.hours button').forEach((b) => b.addEventListener('click', () => {
        this._hours = +b.dataset.h;
        this._trip = null;
        this._refresh(true);
      }));
      r.querySelectorAll('.modes button').forEach((b) => b.addEventListener('click', () => this._setMode(b.dataset.m)));
      r.querySelector('.recenter').addEventListener('click', () => this._draw(true));
      r.querySelector('.side').addEventListener('click', (e) => this._sideClick(e));
      r.querySelector('.side').addEventListener('input', (e) => this._formInput(e));
      r.querySelector('.side').addEventListener('change', (e) => this._formInput(e));
      r.querySelector('.side').addEventListener('keydown', (e) => { if (e.key === 'Enter' && e.target.name === 'q') { e.preventDefault(); this._placeSearch(); } });
      r.querySelector('.tripcard').addEventListener('click', (e) => {
        if (!e.target.closest('.tclose')) return;
        // Closing a trip goes back to following the person; closing the live view goes back to everyone.
        if (this._trip != null || this._followTrail || !this._tapFollows()) this._backToPerson();
        else this._toEveryone();
      });
      this._initMap();
    }

    _langReady() {
      if (!this._root) return;
      this._lang = I18N.lang;
      this._relabel();
      this._sig = '';
      this._update();
      if (this._form) this._showForm();
    }

    // Static labels made once in _init: refresh them when the language arrives.
    _relabel() {
      const r = this._root;
      const lab = { map: 'Map', sat: 'Satellite', '3d': '3D' };
      r.querySelectorAll('.modes button').forEach((b) => { const sp = b.querySelector('span'); if (sp) sp.textContent = tr(lab[b.dataset.m]); });
      const hl = { 24: '24h', 72: '3d', 168: '7d' };
      r.querySelectorAll('.hours button').forEach((b) => { b.textContent = tr(hl[b.dataset.h]); });
      r.querySelector('.back').title = tr('Back');
      r.querySelector('.recenter').title = tr('Re-center');
      r.querySelector('.ttlt').textContent = this._config.title || tr('Family Locator');
    }

    _refresh(fit) {
      this._sig = '';
      this._update();
      this._draw(fit);
    }

    _goBack() {
      if (this._form) { this._form = this._form.back || null; this._showForm(); return; }
      if (this._trip != null || this._followTrail) return this._backToPerson();
      if (this._panel === 'driving') { this._panel = this._drv && this._drv.back ? 'trips' : 'people'; this._drv = null; return this._refresh(true); }
      if (this._panel === 'trips') return this._toEveryone();
      let n = this, sw = null;
      for (let i = 0; i < 25 && n; i++) { n = n.parentNode || n.host; if (n && typeof n.go === 'function' && /SWIPE/.test(n.tagName || '')) { sw = n; break; } }
      if (sw) sw.go(0);
      else if (history.length > 1) history.back();
    }

    _openPerson(pid) {
      if (this._lite()) {
        const a = this._hass.states[pid] && this._hass.states[pid].attributes;
        if (this._mapReady && a && a.latitude != null) this._mapObj.easeTo({ center: [a.longitude, a.latitude], zoom: 16, duration: 800 });
        return;
      }
      this._panel = 'trips';
      this._person = pid;
      this._trip = null;
      this._followTrail = false;
      // Tapping someone jumps to where they are right now and follows them live. Their trips are listed
      // beside the map; nothing is drawn on the map until one is tapped. (on_person_tap: trail = the old view.)
      this._follow = this._tapFollows();
      if (this._follow) this._watch(pid);
      if (this._canHist(pid)) this._ensureHist(pid, true);
      this._refresh(true);
    }

    // Back from a trip to the person: following them live again.
    _backToPerson() {
      this._trip = null;
      this._followTrail = false;
      this._follow = this._tapFollows();
      if (this._follow) this._watch(this._person);
      this._refresh(true);
    }

    _toEveryone() {
      this._panel = 'people';
      this._person = null;
      this._trip = null;
      this._follow = false;
      this._followTrail = false;
      this._refresh(true);
    }

    _sideClick(e) {
      const act = e.target.closest('[data-act]');
      if (act) { this._act(act.dataset.act, act); return; }
      const t = e.target.closest('[data-trip]');
      if (t) {
        const rec = this._hist[this._person];
        const picked = rec && rec.trips ? rec.trips.find((x) => x.t0 === +t.dataset.trip) : null;
        if (picked && picked.live) { this._follow = true; this._followTrail = true; this._trip = null; this._watch(this._person); }
        else { this._follow = false; this._followTrail = false; this._trip = +t.dataset.trip; }
        this._refresh(true);
        if (this._stacked() || (window.innerWidth <= 700 && window.innerHeight > window.innerWidth)) this._root.querySelector('.mapbox').scrollIntoView({ behavior: 'smooth', block: 'start' });
        return;
      }
      const p = e.target.closest('[data-person]');
      if (p) { this._openPerson(p.dataset.person); return; }
      if (e.target.closest('.allback')) this._toEveryone();
    }

    _setMode(m) {
      this._mode = m;
      try { localStorage.setItem('familyLocator.mode', m); } catch (e) { /* storage not available */ }
      this._root.querySelectorAll('.modes button').forEach((b) => b.classList.toggle('on', b.dataset.m === m));
      this._applyMode(true);
    }

    /* ---------- map ---------- */
    async _initMap() {
      if (this._mapInit) return;
      this._mapInit = true;
      const el = this._root.querySelector('.map');
      const home = this._hass.states['zone.home'];
      const center = home ? [home.attributes.longitude, home.attributes.latitude] : [-98.58, 39.83];
      try {
        const ml = await loadMapLibre();
        const map = new ml.Map({ container: el, style: buildStyle(this._external), center, zoom: 13, maxZoom: 19.5, maxPitch: 70, attributionControl: false, antialias: false });
        map.addControl(new ml.NavigationControl({ visualizePitch: true }), 'top-left');
        map.addControl(new ml.AttributionControl({ compact: true }), 'bottom-right');
        this._ml = ml;
        this._mapObj = map;
        map.on('error', (e) => console.warn('Family Locator map:', e && e.error ? e.error.message : e));
        map.on('load', () => {
          const lay = { 'line-join': 'round', 'line-cap': 'round' };
          map.addSource('zones', { type: 'geojson', data: EMPTY });
          map.addSource('trails', { type: 'geojson', data: EMPTY });
          map.addSource('trip', { type: 'geojson', data: EMPTY });
          map.addLayer({ id: 'zone-fill', type: 'fill', source: 'zones', paint: { 'fill-color': '#4fd1ff', 'fill-opacity': 0.12 } });
          map.addLayer({ id: 'zone-line', type: 'line', source: 'zones', paint: { 'line-color': '#4fd1ff', 'line-width': 1.6, 'line-opacity': 0.8, 'line-dasharray': [2, 2] } });
          map.addLayer({ id: 'trail-glow', type: 'line', source: 'trails', layout: lay, paint: { 'line-color': ['get', 'color'], 'line-width': 12, 'line-blur': 8, 'line-opacity': 0.35 } });
          map.addLayer({ id: 'trail', type: 'line', source: 'trails', layout: lay, paint: { 'line-color': ['get', 'color'], 'line-width': 4, 'line-opacity': 0.95 } });
          map.addLayer({ id: 'trip-glow', type: 'line', source: 'trip', layout: lay, paint: { 'line-color': ['get', 'color'], 'line-width': 16, 'line-blur': 10, 'line-opacity': 0.4 } });
          map.addLayer({ id: 'trip-casing', type: 'line', source: 'trip', layout: lay, paint: { 'line-color': '#ffffff', 'line-width': 8, 'line-opacity': 0.9 } });
          map.addLayer({ id: 'trip-line', type: 'line', source: 'trip', layout: lay, paint: { 'line-color': ['get', 'color'], 'line-width': 5 } });
          map.addSource('filled', { type: 'geojson', data: EMPTY });
          map.addLayer({ id: 'filled-line', type: 'line', source: 'filled', layout: lay, paint: { 'line-color': '#ffffff', 'line-width': 3, 'line-dasharray': [0.5, 2], 'line-opacity': 0.95 } });
          this._mapReady = true;
          this._applyMode(false);
          this._draw(true);
        });
        new ResizeObserver(() => map.resize()).observe(this._root.querySelector('.mapbox'));
        // Map on top and lists underneath whenever the card itself is narrow (a dashboard column on a big screen,
        // a phone), not only when the whole window is a phone. layout: stacked / side forces one or the other.
        new ResizeObserver(() => this._layout()).observe(this);
      } catch (e) {
        this._fallback(e);
      }
    }

    async _fallback(err) {
      if (!this._external.enabled) {
        this._root.querySelector(".mapnote").textContent = "Map unavailable. External location services are disabled.";
        this._root.querySelector(".mapnote").classList.add("show");
        return;
      }
      this._mapFailed = true;
      this._root.querySelector('.modes').style.display = 'none';
      this._root.querySelector('.recenter').style.display = 'none';
      const note = this._root.querySelector('.mapnote');
      note.textContent = tr("The 3D map couldn't start on this screen ({err}), so the basic map is shown.", { err: err && err.message ? err.message : err });
      note.classList.add('show');
      try {
        const box = this._root.querySelector('.mapbox');
        const ratio = Math.max(20, Math.round((box.clientHeight / Math.max(1, box.clientWidth)) * 100));
        const ents = Object.keys(this._hass.states).filter((id) => id.startsWith('zone.') || ((id.startsWith('person.') || [].concat(this._config.trackers || []).includes(id)) && this._canSee(id))).map((e) => ({ entity: e }));
        const el = await makeCard({ type: 'map', entities: ents, hours_to_show: 0, theme_mode: 'dark', aspect_ratio: ratio + '%', auto_fit: true }, this._hass);
        const host = this._root.querySelector('.map');
        host.innerHTML = '';
        host.appendChild(el);
        this._fbMap = el;
      } catch (e) { /* nothing else to show */ }
    }

    _applyMode(animate) {
      this._root.querySelectorAll('.modes button').forEach((b) => b.classList.toggle('on', b.dataset.m === this._mode));
      if (!this._mapReady) return;
      const map = this._mapObj, m = this._mode;
      const vis = (id, on) => { if (map.getLayer(id)) map.setLayoutProperty(id, 'visibility', on ? 'visible' : 'none'); };
      vis('dark', m === 'map');
      vis('darkref', m === 'map');
      vis('sat', m !== 'map');
      vis('roads', m !== 'map');
      vis('labels', m !== 'map');
      vis('bld', m === '3d');
      const opts = { pitch: m === '3d' ? 60 : 0, bearing: m === '3d' ? (map.getBearing() || -20) : 0, duration: animate ? 1000 : 0 };
      if (m === '3d' && map.getZoom() < 15.5) {
        opts.zoom = 16.3;
        const focus = this._focusPoint();
        if (focus) opts.center = focus;
      }
      map.easeTo(opts);
    }

    _focusPoint() {
      const h = this._hass;
      const t = this._selTrip();
      if (t) return [t.to.lon, t.to.lat];
      const list = this._person ? [this._person] : this._persons;
      for (const pid of list) {
        const a = h.states[pid] && h.states[pid].attributes;
        if (a && a.latitude != null) return [a.longitude, a.latitude];
      }
      return null;
    }

    _color(pid) {
      const i = Math.max(0, this._persons.indexOf(pid));
      return COLORS[i % COLORS.length];
    }

    _zonesGeo() {
      const h = this._hass, feats = [];
      for (const [id, s] of Object.entries(h.states)) {
        if (!id.startsWith('zone.')) continue;
        const a = s.attributes;
        if (a.passive || a.latitude == null) continue;
        feats.push({ type: 'Feature', properties: { name: a.friendly_name }, geometry: { type: 'Polygon', coordinates: [circle(a.latitude, a.longitude, a.radius || 100)] } });
      }
      const f = this._form;
      if (f && f.kind === 'place' && f.lat != null) feats.push({ type: 'Feature', properties: { name: 'new' }, geometry: { type: 'Polygon', coordinates: [circle(f.lat, f.lon, +f.radius || 100)] } });
      return { type: 'FeatureCollection', features: feats };
    }

    _draw(fit) {
      if (!this._mapReady) return;
      const map = this._mapObj, h = this._hass, ml = this._ml;
      map.getSource('zones').setData(this._zonesGeo());
      const shown = this._person ? [this._person] : this._persons;
      const trip = this._selTrip();
      const trail = [];
      const showTrail = !trip && this._person && (!this._follow || this._followTrail) && this._canHist(this._person);
      if (showTrail) {
        for (const pid of [this._person]) {
          const rec = this._hist[pid];
          const a = h.states[pid] && h.states[pid].attributes;
          const color = this._color(pid);
          if (rec && rec.trips && rec.trips.length) {
            for (const t of (this._follow ? rec.trips.filter((x) => x.live) : rec.trips)) {
              const line = (t.snap || t.pts.map((p) => [p.lon, p.lat])).slice();
              if (t.live && a && a.latitude != null) line.push([+a.longitude, +a.latitude]);
              if (line.length > 1) trail.push({ type: 'Feature', properties: { color }, geometry: { type: 'LineString', coordinates: line } });
            }
          } else {
            const pts = (rec && rec.pts ? rec.pts : []).slice();
            if (a && a.latitude != null) pts.push({ t: Date.now(), lat: +a.latitude, lon: +a.longitude });
            for (const line of splitLines(pts)) trail.push({ type: 'Feature', properties: { color }, geometry: { type: 'LineString', coordinates: line } });
          }
        }
      }
      map.getSource('trails').setData({ type: 'FeatureCollection', features: trail });
      map.getSource('trip').setData(trip ? { type: 'FeatureCollection', features: [{ type: 'Feature', properties: { color: this._color(this._person) }, geometry: { type: 'LineString', coordinates: trip.snap || trip.pts.map((p) => [p.lon, p.lat]) } }] } : EMPTY);
      const fpts = trip ? trip.pts : showTrail && this._hist[this._person] ? this._hist[this._person].pts || [] : [];
      const fsegs = [];
      for (let i = 1; i < fpts.length; i++) if (fpts[i].bf) fsegs.push([[fpts[i - 1].lon, fpts[i - 1].lat], [fpts[i].lon, fpts[i].lat]]);
      if (map.getSource('filled')) map.getSource('filled').setData(fsegs.length ? { type: 'FeatureCollection', features: [{ type: 'Feature', properties: {}, geometry: { type: 'MultiLineString', coordinates: fsegs } }] } : EMPTY);
      for (const k of ['a', 'b']) if (this._pins[k]) { this._pins[k].remove(); this._pins[k] = null; }
      if (trip) {
        const pin = (cls, p) => {
          const el = document.createElement('div');
          el.className = 'pin ' + cls;
          return new ml.Marker({ element: el }).setLngLat([p.lon, p.lat]).addTo(map);
        };
        this._pins.a = pin('a', trip.from);
        if (!trip.live) this._pins.b = pin('b', trip.to);
      }
      this._drawLive();
      if (fit) this._fit(trip, shown);
    }

    _drawLive() {
      if (!this._mapReady) return;
      const map = this._mapObj, ml = this._ml, h = this._hass;
      const shown = new Set(this._person ? [this._person] : this._persons);
      for (const pid of Object.keys(this._markers)) {
        if (!this._persons.includes(pid)) { this._markers[pid].remove(); delete this._markers[pid]; }
      }
      for (const pid of this._persons) {
        const a = h.states[pid].attributes;
        const want = shown.has(pid) && a.latitude != null;
        let m = this._markers[pid];
        if (!want) {
          if (m) { m.remove(); delete this._markers[pid]; }
          continue;
        }
        if (!m) {
          const el = document.createElement('div');
          el.className = 'pm';
          el.addEventListener('click', (ev) => { ev.stopPropagation(); this._openPerson(pid); });
          m = this._markers[pid] = new ml.Marker({ element: el }).setLngLat([a.longitude, a.latitude]).addTo(map);
        }
        const el = m.getElement();
        const name = a.friendly_name || pid;
        const pic = a.entity_picture ? `<img src="${esc(a.entity_picture)}" alt="">` : esc(initials(name));
        const pst = this._statusOf(pid);
        const html = `<div class="needle"></div><div class="pulse"></div><div class="pst ${pst.cls}">${esc(this._pinStatus(pid))}</div><div class="pav">${pic}</div><div class="ptag">${esc(String(name).split(' ')[0])}</div>`;
        if (el._h !== html) { el.innerHTML = html; el._h = html; }
        el.style.setProperty('--c', this._color(pid));
        m.setLngLat([a.longitude, a.latitude]);
        if (this._follow && pid === this._person) {
          const k = a.latitude + ',' + a.longitude;
          if (this._fLast !== k) { this._fLast = k; map.easeTo({ center: [a.longitude, a.latitude], duration: 900 }); }
        }
      }
      this._spread();
    }

    // People at the same spot: fan their pins out around it, each with a pointer line back to
    // where they really are (like Life360), instead of stacking them on top of each other.
    _spread() {
      const map = this._mapObj;
      if (!map || !this._mapReady) return;
      if (!this._spreadHooked) {
        this._spreadHooked = true;
        const again = () => { if (!this._spreadRaf) this._spreadRaf = requestAnimationFrame(() => { this._spreadRaf = 0; this._spread(); }); };
        map.on('zoom', again);
        map.on('rotate', again);
        map.on('pitch', again);
      }
      const items = Object.entries(this._markers).map(([pid, m]) => ({ pid, m, p: map.project(m.getLngLat()) }));
      const NEAR = 46; // a pin is 44 px across
      const group = items.map((_, i) => i);
      const root = (i) => (group[i] === i ? i : (group[i] = root(group[i])));
      for (let i = 0; i < items.length; i++) {
        for (let j = i + 1; j < items.length; j++) {
          if (Math.hypot(items[i].p.x - items[j].p.x, items[i].p.y - items[j].p.y) < NEAR) group[root(j)] = root(i);
        }
      }
      const groups = {};
      items.forEach((it, i) => (groups[root(i)] = groups[root(i)] || []).push(it));
      for (const g of Object.values(groups)) {
        // Same order every time, so pins don't swap places as people update.
        g.sort((x, y) => this._persons.indexOf(x.pid) - this._persons.indexOf(y.pid));
        const n = g.length;
        const cx = g.reduce((s2, it) => s2 + it.p.x, 0) / n, cy = g.reduce((s2, it) => s2 + it.p.y, 0) / n;
        const r = n === 1 ? 0 : Math.max(n === 2 ? 42 : 56, (n * 62) / (2 * Math.PI)); // room for name tags
        g.forEach((it, k) => {
          const el = it.m.getElement();
          if (n === 1) {
            it.m.setOffset([0, 0]);
            el.classList.remove('grp');
            return;
          }
          // Spread evenly, starting above the spot; two people sit side by side.
          const ang = n === 2 ? (k ? 0 : Math.PI) : -Math.PI / 2 + (k * 2 * Math.PI) / n;
          const dx = cx - it.p.x + r * Math.cos(ang), dy = cy - it.p.y + r * Math.sin(ang);
          it.m.setOffset([dx, dy]);
          el.classList.add('grp');
          const nd = el.querySelector('.needle');
          if (nd) {
            nd.style.width = Math.max(0, Math.hypot(dx, dy) - 3) + 'px';
            nd.style.transform = `rotate(${Math.atan2(-dy, -dx)}rad)`;
          }
        });
      }
    }

    _fit(trip, shown) {
      const map = this._mapObj, h = this._hass;
      if (this._follow && this._person) {
        const fa = h.states[this._person].attributes;
        if (fa.latitude != null) {
          this._fLast = fa.latitude + ',' + fa.longitude;
          map.easeTo({ center: [fa.longitude, fa.latitude], zoom: this._mode === '3d' ? 17 : 16, duration: 800 });
          return;
        }
      }
      const b = new this._ml.LngLatBounds();
      let n = 0;
      const add = (lon, lat) => { b.extend([lon, lat]); n++; };
      const liveTrip = !trip && this._person && this._hist[this._person] && this._hist[this._person].trips ? this._hist[this._person].trips.find((t) => t.live) : null;
      if (trip) trip.pts.forEach((p) => add(p.lon, p.lat));
      else if (liveTrip) {
        liveTrip.pts.forEach((p) => add(p.lon, p.lat));
        const la = h.states[this._person].attributes;
        if (la.latitude != null) add(la.longitude, la.latitude);
      } else {
        for (const pid of shown) {
          const a = h.states[pid] && h.states[pid].attributes;
          if (a && a.latitude != null) add(a.longitude, a.latitude);
          if (this._person) {
            const rec = this._hist[pid];
            (rec && rec.pts ? rec.pts : []).forEach((p) => add(p.lon, p.lat));
          }
        }
      }
      if (!n) {
        const z = h.states['zone.home'];
        if (z) add(z.attributes.longitude, z.attributes.latitude);
      }
      if (!n) return;
      const ne = b.getNorthEast(), sw = b.getSouthWest();
      const deep = this._mode === '3d';
      if (Math.abs(ne.lat - sw.lat) < 0.0005 && Math.abs(ne.lng - sw.lng) < 0.0005) {
        map.easeTo({ center: b.getCenter(), zoom: deep ? 16.5 : 15, duration: 800 });
        return;
      }
      const card = this._root.querySelector('.tripcard');
      // Room for the status label above each pin and the name below it.
      const bottom = card.classList.contains('show') ? card.offsetHeight + 40 : 70;
      map.fitBounds(b, { padding: { top: 110, bottom, left: 90, right: 90 }, maxZoom: deep ? 17 : 15.5, duration: 800 });
    }

    /* ---------- history + trips ---------- */
    _trk(pid) {
      if (pid.startsWith('device_tracker.')) return pid;
      const h = this._hass, a = h.states[pid].attributes;
      if (a.source && h.states[a.source]) return a.source;
      const list = a.device_trackers || [];
      return list.find((t) => h.states[t] && h.states[t].attributes.latitude != null) || list[0];
    }

    _flPresent() {
      const h = this._hass;
      return Object.keys(h.states).some((id) => id.startsWith('device_tracker.family_locator_')) || !!(h.config && (h.config.components || []).includes('family_locator'));
    }

    _flPoll() {
      if (this._flBusy || !this._hass) return;
      const h = this._hass;
      if (!this._flPresent()) return;
      if (this._flAt && Date.now() - this._flAt < 30000) return;
      this._flBusy = true;
      const requestId = {};
      const identityEpoch = this._identityEpoch;
      const uid = this._sessionUser;
      this._flPollToken = requestId;
      h.callWS({ type: 'family_locator/members' }).then((r) => {
        if (this._identityEpoch !== identityEpoch || this._sessionUser !== uid || this._flPollToken !== requestId) return;
        const allowed = r.external_location_services === true;
        const permissionKey = JSON.stringify([r.me, r.members.map((m) => m.id)]);
        if (this._permissionKey !== permissionKey) {
          this._permissionKey = permissionKey;
          this._accessEpoch++;
          this._hist = {}; this._drive = {};
          setExternalState(this._external, allowed, true);
        } else if (this._external.enabled !== allowed) {
          setExternalState(this._external, allowed);
        }
        const mapHasExternalSources = !!(this._mapObj && this._mapObj.getStyle().sources.sat);
        if (this._mapObj && mapHasExternalSources !== allowed) {
          this._mapObj.remove(); this._markers = {}; this._pins = {}; this._mapObj = null; this._mapReady = false; this._mapInit = false; this._initMap();
        }
        this._fl = r.members || []; this._flOk = true; this._me = r.me || null; this._hidden = r.hidden || []; this._flOwners(); })
        .catch(() => {
          if (this._identityEpoch !== identityEpoch || this._flPollToken !== requestId) return;
          this._flOk = false;
          this._accessEpoch++;
          this._permissionKey = null;
          this._me = null; this._hidden = []; this._fl = [];
          this._hist = {}; this._drive = {};
          const wasEnabled = this._external.enabled;
          setExternalState(this._external, false, true);
          if (wasEnabled && this._mapObj) {
            this._mapObj.remove(); this._markers = {}; this._pins = {}; this._mapObj = null; this._mapReady = false; this._mapInit = false; this._initMap();
          }
        })
        .finally(() => {
          if (this._flPollToken !== requestId) return;
          this._flBusy = false; this._meReady = true; this._flAt = Date.now(); this._sig = ''; this._update();
        });
    }

    /* ---------- permissions (an admin sets them per login; Family Locator enforces them too) ---------- */
    _uid() { return this._hass.user && this._hass.user.id; }
    _realAdmin() { return !!(this._hass.user && this._hass.user.is_admin); }
    _isOwn(pid) {
      const s = this._hass.states[pid];
      return !!(s && s.attributes.user_id && s.attributes.user_id === this._uid());
    }
    _canSee(pid) {
      if (this._realAdmin() || this._isOwn(pid)) return true;
      if (!this._me) return !this._flPresent(); // hide everyone until we know
      if (this._me.see === 'all') return true;
      const ids = new Set(this._me.see || []);
      if (ids.has(pid)) return true;
      const a = this._hass.states[pid] && this._hass.states[pid].attributes;
      return !!(a && (a.device_trackers || []).some((t) => ids.has(t)));
    }
    _canHist(pid) {
      if (this._realAdmin()) return true;
      if (!this._me) return !this._flPresent();
      if (this._isOwn(pid)) return this._me.history !== 'none';
      return this._me.history === 'all' && this._canSee(pid);
    }
    _canLive(pid) {
      if (this._realAdmin()) return true;
      if (!this._me) return !this._flPresent();
      return !!this._me.live && this._canSee(pid);
    }
    _tapFollows() { return this._config.on_person_tap !== 'trail'; }
    // Hidden by an admin on the map (applies to every login), or by the card's own exclude list.
    _excluded(pid) { return [].concat(this._config.exclude || []).includes(pid); }
    _isHidden(pid) { return this._excluded(pid) || this._hidden.includes(pid); }

    _flMemberOf(pid) {
      const trk = pid && this._trk(pid);
      const st = trk && this._hass.states[trk];
      return st && st.attributes.member_id ? st.attributes.member_id : null;
    }

    _watch(pid) {
      if (!this._canLive(pid)) return;
      const mid = this._flMemberOf(pid);
      if (mid) this._hass.callWS({ type: 'family_locator/watch', member: mid, minutes: 15 }).catch(() => {});
    }

    // The Family Locator tracker of a member. Found by its member_id, since Home Assistant may have
    // given it a different entity id (for example _2 after a person was removed and added again).
    _flTrkOf(mid) {
      const st = (this._raw || this._hass).states;
      for (const id of Object.keys(st)) if (id.startsWith('device_tracker.') && st[id].attributes.member_id === mid) return id;
      return 'device_tracker.family_locator_' + mid;
    }

    // Which Home Assistant person each Family Locator phone belongs to, so a person and their phone
    // show up once, not twice (#13). Uses the profile chosen when they were added. For phones added
    // without one, a person with the same first name counts, if exactly one matches.
    _flOwners() {
      const raw = this._raw || this._hass;
      if (!raw) return;
      const st = raw.states, own = {}, taken = new Set();
      const isFl = (t) => t.startsWith('device_tracker.family_locator_') || (st[t] && st[t].attributes.member_id);
      for (const [id, s] of Object.entries(st)) if (id.startsWith('person.') && (s.attributes.device_trackers || []).some(isFl)) taken.add(id);
      const first = (n) => String(n || '').trim().split(/\s+/)[0].toLowerCase();
      const fix = [];
      for (const m of this._fl || []) {
        const trk = this._flTrkOf(m.id);
        if (!st[trk]) continue;
        if (Object.values(st).some((s) => s.entity_id && s.entity_id.startsWith('person.') && (s.attributes.device_trackers || []).includes(trk))) continue;
        let pid = m.person && st[m.person] ? m.person : null;
        if (pid) fix.push([pid, trk]);
        else {
          const hits = Object.keys(st).filter((id) => id.startsWith('person.') && !taken.has(id) && !own[id] && first(st[id].attributes.friendly_name) === first(m.name));
          if (hits.length === 1) pid = hits[0];
        }
        if (pid && !own[pid]) { own[pid] = trk; taken.add(pid); }
      }
      setFlOwners(own);
      this._hass = flView(raw);
      // Phones set up for a chosen profile but never attached to it (a failed save, or an older
      // version): attach them now, once per page load. Needs an admin; others just see the merged view.
      if (this._realAdmin()) {
        this._fixed = this._fixed || new Set();
        for (const [pid, trk] of fix) {
          if (this._fixed.has(trk)) continue;
          this._fixed.add(trk);
          this._flLinkPerson(pid, trk, true).catch(() => {});
        }
      }
    }

    async _flLinkPerson(pid, trk, add) {
      const h = this._hass;
      const list = await h.callWS({ type: 'person/list' });
      const p = (list.storage || []).find((x) => 'person.' + x.id === pid);
      if (!p) return;
      const cur = p.device_trackers || [];
      const next = add ? [trk, ...cur.filter((t) => t !== trk)] : cur.filter((t) => t !== trk);
      await h.callWS({ type: 'person/update', person_id: p.id, name: p.name, user_id: p.user_id || null, device_trackers: next, picture: p.picture || null });
    }

    _devEnt(trk, suffix) {
      const h = this._hass;
      const reg = h.entities && trk ? h.entities[trk] : null;
      if (!reg || !reg.device_id) return null;
      for (const [eid, e] of Object.entries(h.entities)) if (e.device_id === reg.device_id && eid.endsWith(suffix)) return eid;
      return null;
    }

    _ensureHist(pid, force) {
      if (this._lite() || !this._canHist(pid)) return;
      const trk = this._trk(pid);
      if (!trk) return;
      const key = trk + '|' + this._hours;
      const cur = this._hist[pid];
      const lu = this._hass.states[trk] ? this._hass.states[trk].last_updated : '';
      if (cur && cur.loading && cur.key === key) return;
      if (!force && cur && cur.key === key && cur.fetched && (cur.lu === lu || Date.now() - cur.fetched < 60000)) return;
      const rec = cur && cur.key === key ? cur : { key, pts: [], geo: [], trips: [] };
      rec.loading = true;
      rec.lu = lu;
      this._hist[pid] = rec;
      const accessEpoch = this._accessEpoch;
      this._fetchHist(trk, pid, accessEpoch).then(({ pts, geo }) => {
        if (accessEpoch !== this._accessEpoch || !this._canHist(pid)) return;
        rec.pts = pts;
        rec.geo = geo;
        rec.trips = detectTrips(pts);
        rec.ok = true;
        this._snapTrips(rec);
        rec.err = null;
      }).catch((e) => {
        if (accessEpoch !== this._accessEpoch) return;
        rec.err = (e && e.message) || String(e);
      }).finally(() => {
        if (accessEpoch !== this._accessEpoch) return;
        rec.loading = false;
        rec.fetched = Date.now();
        if (this._hist[pid] !== rec) return;
        this._sig = '';
        this._update();
        this._draw(false);
      });
    }

    _ensureDrive(pid) {
      if (this._lite()) return;
      const h = this._hass, s = h.states[pid], a = s.attributes, home = h.states['zone.home'];
      if (!home || home.attributes.latitude == null || a.latitude == null || s.state === 'home') return;
      const ft = h.states[this._trk(pid)];
      if (ft && ft.attributes.member_id) return; // Family Locator works this out on the server
      this._drive = this._drive || {};
      const key = (+a.latitude).toFixed(3) + ',' + (+a.longitude).toFixed(3);
      const cur = this._drive[pid];
      if (cur && (cur.loading || (cur.key === key && cur.ok) || Date.now() - cur.at < 120000)) return;
      const rec = { key, loading: true, at: Date.now(), mi: cur ? cur.mi : null, min: cur ? cur.min : null };
      this._drive[pid] = rec;
      const accessEpoch = this._accessEpoch;
      driveHome(+a.latitude, +a.longitude, +home.attributes.latitude, +home.attributes.longitude, this._external)
        .then((r) => {
          if (accessEpoch !== this._accessEpoch || this._drive[pid] !== rec) return;
          rec.mi = r.mi; rec.min = r.min; rec.ok = true;
        })
        .catch(() => {})
        .finally(() => {
          if (accessEpoch !== this._accessEpoch || this._drive[pid] !== rec) return;
          rec.loading = false; rec.at = Date.now(); this._sig = ''; this._update();
        });
    }

    _snapTrips(rec) {
      const accessEpoch = this._accessEpoch;
      for (const t of rec.trips) {
        snapTrip(t, this._external).then((s) => {
          if (accessEpoch !== this._accessEpoch || !s || !s.coords) return;
          t.snap = s.coords;
          if (s.miles > 0.05) {
            t.dist = s.miles;
            t.avgMph = t.dist / (Math.max(60e3, t.t1 - t.t0) / 3600e3);
          }
          clearTimeout(this._rdT);
          this._rdT = setTimeout(() => { this._sig = ''; this._update(); this._draw(false); }, 300);
        }).catch(() => {});
      }
    }

    // Family Locator phones: points stored by the time the phone recorded them (offline stretches backfill).
    async _fetchHist(trk, pid, accessEpoch) {
      if (accessEpoch !== this._accessEpoch || !this._canHist(pid)) throw staleExternalRequest();
      const h = this._hass, st = h.states[trk];
      if (!st || !st.attributes.member_id) {
        const data = await this._fetchRec(trk);
        if (accessEpoch !== this._accessEpoch || !this._canHist(pid)) throw staleExternalRequest();
        return data;
      }
      const start = Math.floor(Date.now() / 1000 - this._hours * 3600);
      const r = await h.callWS({ type: 'family_locator/track', member: st.attributes.member_id, start });
      if (accessEpoch !== this._accessEpoch || !this._canHist(pid)) throw staleExternalRequest();
      const F = r.fields, ix = (k) => F.indexOf(k);
      const iT = ix('tst'), iLa = ix('lat'), iLo = ix('lon'), iA = ix('acc'), iV = ix('vel'), iB = ix('backfilled');
      const fl = [];
      for (const row of r.points) {
        if (row[iA] != null && row[iA] > 250) continue;
        const p = { t: row[iT] * 1000, lat: row[iLa], lon: row[iLo], spd: row[iV] != null ? Math.max(0, row[iV]) / 3.6 : null, bf: !!row[iB] };
        const q = fl[fl.length - 1];
        if (q) {
          const d = mi(q, p), hrs = Math.max((p.t - q.t) / 3600e3, 1 / 3600);
          if (d > 0.5 && d / hrs > 150) continue;
        }
        fl.push(p);
      }
      // Before this phone joined Family Locator, use the person's older tracker for the rest of the window.
      let old = { pts: [], geo: [] };
      const a = pid && h.states[pid] ? h.states[pid].attributes : {};
      const prev = (a.device_trackers || []).find((t) => t !== trk && h.states[t] && h.states[t].attributes.source_type === 'gps');
      const firstT = fl.length ? fl[0].t : Date.now();
      if (prev && firstT > Date.now() - this._hours * 3600e3 + 60e3) {
        try { old = await this._fetchRec(prev); } catch (e) { /* older history is optional */ }
      }
      return { pts: old.pts.filter((p) => p.t < firstT - 1000).concat(fl), geo: old.geo };
    }

    async _fetchRec(trk) {
      const geoE = this._devEnt(trk, '_geocoded_location');
      const end = new Date(), start = new Date(end.getTime() - this._hours * 3600e3);
      const ids = [trk];
      if (geoE) ids.push(geoE);
      const r = await this._hass.callWS({
        type: 'history/history_during_period',
        start_time: start.toISOString(),
        end_time: end.toISOString(),
        entity_ids: ids,
        include_start_time_state: true,
        significant_changes_only: false,
        minimal_response: false,
        no_attributes: false,
      });
      let lastA = {};
      const raw = [];
      const ent = this._hass.entities && this._hass.entities[trk];
      const msOk = !!(ent && ent.platform === 'mobile_app'); // only the Home Assistant app's speed is known to be m/s
      for (const e of r[trk] || []) {
        const a = e.a || lastA;
        lastA = a;
        const t = (e.lu != null ? e.lu : e.lc || 0) * 1000;
        if (a.latitude == null || a.longitude == null) continue;
        if (a.gps_accuracy != null && +a.gps_accuracy > 250) continue;
        const spd = msOk && a.speed != null && !isNaN(+a.speed) && +a.speed >= 0 ? +a.speed : null;
        raw.push({ t, lat: +a.latitude, lon: +a.longitude, spd });
      }
      raw.sort((x, y) => x.t - y.t);
      const pts = [];
      for (const p of raw) {
        const q = pts[pts.length - 1];
        if (q) {
          const d = mi(q, p), hrs = Math.max((p.t - q.t) / 3600e3, 1 / 3600);
          if (d > 0.5 && d / hrs > 150) continue;
          if (d < 0.003 && p.t - q.t < 60000) continue;
        }
        pts.push(p);
      }
      const geo = ((geoE && r[geoE]) || []).map((e) => ({ t: (e.lu != null ? e.lu : e.lc || 0) * 1000, s: e.s }));
      return { pts, geo };
    }

    _selTrip() {
      if (this._trip == null || !this._person) return null;
      const rec = this._hist[this._person];
      return (rec && rec.trips ? rec.trips : []).find((t) => t.t0 === this._trip) || null;
    }

    _zoneAt(lat, lon) {
      let best = null, br = Infinity;
      for (const [id, s] of Object.entries(this._hass.states)) {
        if (!id.startsWith('zone.')) continue;
        const a = s.attributes;
        if (a.passive || a.latitude == null) continue;
        const r = a.radius || 100;
        if (miles(lat, lon, a.latitude, a.longitude) * 1609.34 <= r + 60 && r < br) { br = r; best = id === 'zone.home' ? tr('Home') : a.friendly_name || id; }
      }
      return best;
    }

    _place(p, t, geo) {
      const z = this._zoneAt(p.lat, p.lon);
      if (z) return z;
      let best = null, bd = Infinity;
      for (const g of geo || []) {
        const d = Math.abs(g.t - t);
        if (d < bd) { bd = d; best = g; }
      }
      if (best && bd < 20 * 60e3 && best.s && !['unknown', 'unavailable'].includes(best.s)) return String(best.s).split(/[,\n]/)[0];
      const g = geoCached(this._external, p.lat, p.lon);
      if (g) return g.short;
      if (g === undefined) {
        reverseGeo(p.lat, p.lon, this._external).then((v) => { if (v) { clearTimeout(this._gT); this._gT = setTimeout(() => { this._sig = ''; this._update(); }, 400); } });
        return tr('Looking up address…');
      }
      return p.lat.toFixed(4) + ', ' + p.lon.toFixed(4);
    }

    /* ---------- side panel ---------- */
    _update() {
      const h = this._hass;
      if (!h || !this._root) return;
      // Only people with a phone (at least one tracker) belong on the map. Logins for wall displays,
      // MQTT or other apps get a person in Home Assistant too, but there's nothing to track.
      const all = Object.keys(h.states).filter((id) => id.startsWith('person.') && (h.states[id].attributes.device_trackers || []).length).sort();
      const linked = new Set(all.flatMap((p) => h.states[p].attributes.device_trackers || []));
      for (const id of Object.keys(h.states).sort()) if (id.startsWith('device_tracker.family_locator_') && !linked.has(id)) all.push(id);
      // Extra trackers from the card's trackers: option (Traccar, a car tracker, ...), shown like a person. (#8)
      for (const id of [].concat(this._config.trackers || [])) {
        if (typeof id === 'string' && id.startsWith('device_tracker.') && h.states[id] && !linked.has(id) && !all.includes(id)) all.push(id);
      }
      const everyone = all.filter((p) => !this._isHidden(p));
      this._everyone = everyone;
      this._hiddenNow = all.filter((p) => this._isHidden(p));
      this._flPoll();
      const persons = everyone.filter((p) => this._canSee(p));
      this._persons = persons;
      if (this._person && !persons.includes(this._person)) { this._person = null; this._panel = 'people'; this._trip = null; }
      this._root.querySelectorAll('.hours button').forEach((b) => b.classList.toggle('on', +b.dataset.h === this._hours));
      this._root.querySelectorAll('.modes button').forEach((b) => b.classList.toggle('on', b.dataset.m === this._mode));
      for (const p of persons) if (this._canHist(p)) this._ensureHist(p, false);
      for (const p of persons) this._ensureDrive(p);
      if (!this._mapFailed) {
        const located = persons.filter((p) => h.states[p].attributes.latitude != null);
        const note = this._root.querySelector('.mapnote');
        note.textContent = located.length ? '' : tr('Waiting for phones to share their location…');
        note.classList.toggle('show', !located.length);
      }
      this._drawLive();
      const sig = persons.map((id) => { const s = h.states[id]; return id + s.state + s.last_updated + (this._isKidPerson(id) ? 'k' : ''); }).join('|') + (this._flash || '')
        + '#' + this._panel + this._person + this._trip + this._hours + this._follow + this._followTrail + JSON.stringify(this._me) + this._hidden.join(',') + I18N.lang
        + (this._follow && this._person ? '#' + ((h.states[this._trk(this._person)] || {}).last_updated || '') : '')
        + '#' + Object.values(this._hist).map((r) => r.fetched + (r.loading ? 'l' : '')).join(',')
        + '#' + (this._isAdmin() ? this._ruleSigNow() + Object.keys(h.states).filter((z) => z.startsWith('zone.')).join(',') + this._confirm : '');
      if (this._isAdmin() && !this._rulesLoading && this._ruleSigNow() !== this._rulesSig) this._loadRules();
      if (sig === this._sig) return;
      this._sig = sig;
      if (!this._form) this._renderSide();
      this._renderTripCard();
    }

    _avatar(pid, sm) {
      const a = this._hass.states[pid].attributes;
      const pic = a.entity_picture ? `<img src="${esc(a.entity_picture)}" alt="">` : esc(initials(a.friendly_name || pid));
      return `<div class="av${sm ? ' sm' : ''}" style="--c:${this._color(pid)}">${pic}<i></i></div>`;
    }

    // Lite (location-only) mode is for the Shelly wall screen itself: a touch screen that isn't a phone.
    // Phones and computers opening the same dashboard get the full page with trip history and alerts.
    _stacked() {
      const l = String(this._config.layout || 'auto').toLowerCase();
      if (l === 'stacked') return true;
      if (l === 'side') return false;
      if (this._config.mobile) return true;
      const w = this.getBoundingClientRect().width;
      return w > 0 && w < STACK_BELOW;
    }

    _layout() {
      const wrap = this._root && this._root.querySelector('.wrap');
      if (!wrap) return;
      const on = this._stacked();
      if (wrap.classList.contains('mobile') !== on) {
        wrap.classList.toggle('mobile', on);
        if (this._mapObj) requestAnimationFrame(() => this._mapObj.resize());
      }
    }

    _lite() {
      if (!this._config.lite) return false;
      if (this._config.lite === 'always') return true;
      const touch = (navigator.maxTouchPoints || 0) > 0 || 'ontouchstart' in window;
      const minSide = Math.min(screen.width || 0, screen.height || 0);
      return touch && minSide >= 600;
    }

    _isAdmin() { return !this._lite() && !!(this._hass.user && this._hass.user.is_admin) && !this._meIsKid(); }

    _first(pid) { return String((this._hass.states[pid] && this._hass.states[pid].attributes.friendly_name) || pid).split(' ')[0]; }

    _zoneName(z) { return z === 'zone.home' ? tr('Home') : (this._hass.states[z] && this._hass.states[z].attributes.friendly_name) || z; }

    _zones() {
      return Object.keys(this._hass.states).filter((id) => id.startsWith('zone.'))
        .sort((a, b) => (a === 'zone.home' ? -1 : b === 'zone.home' ? 1 : this._zoneName(a).localeCompare(this._zoneName(b))))
        .map((id) => ({ id, name: this._zoneName(id) }));
    }

    _myPhones() {
      const h = this._hass, uid = h.user && h.user.id, out = [];
      const notify = (h.services && h.services.notify) || {};
      for (const pid of this._persons) {
        const a = h.states[pid].attributes;
        if (!uid || a.user_id !== uid) continue;
        for (const t of a.device_trackers || []) {
          const svc = 'mobile_app_' + t.split('.')[1];
          if (notify[svc]) out.push({ svc, name: (h.states[t] && h.states[t].attributes.friendly_name) || svc, main: t === a.source });
        }
      }
      return out;
    }

    _ruleText(m) {
      const who = this._first(m.person), place = this._zoneName(m.zone);
      if (m.type === 'arrive') return tr('{who} arrives at {place}', { who, place });
      if (m.type === 'leave') return tr('{who} leaves {place}', { who, place });
      if (m.type === 'not_left') return tr("{who} hasn't left {place} by {time}", { who, place, time: fmtClock(m.time) });
      return tr("{who} hasn't arrived at {place} by {time}", { who, place, time: fmtClock(m.time) });
    }

    _ruleSigNow() {
      return Object.entries(this._hass.states)
        .filter(([e, s]) => e.startsWith('automation.') && String(s.attributes.id || '').startsWith('fl_'))
        .map(([e, s]) => e + s.state).join(',');
    }

    async _loadRules() {
      if (!this._isAdmin() || this._rulesLoading) return;
      this._rulesLoading = true;
      const sigAtStart = this._ruleSigNow();
      try {
        const h = this._hass, out = {};
        for (const [eid, s] of Object.entries(h.states)) {
          const id = String(s.attributes.id || '');
          if (!eid.startsWith('automation.') || !id.startsWith('fl_')) continue;
          const prev = this._rules && this._rules[eid];
          let cfg = prev && prev.id === id ? prev.cfg : null;
          if (!cfg) { try { cfg = await h.callApi('GET', 'config/automation/config/' + id); } catch (e) { cfg = null; } }
          if (cfg) out[eid] = { id, entity: eid, cfg };
        }
        this._rules = out;
      } finally {
        this._rulesLoading = false;
        this._rulesSig = sigAtStart;
        if (!this._form) { this._sig = ''; this._update(); }
      }
    }

    _rulesHtml(which) {
      const uid = this._hass.user && this._hass.user.id;
      const list = Object.values(this._rules || {}).filter((r) => r.cfg.variables && r.cfg.variables.fl_rule).map((r) => {
        const m = r.cfg.variables.fl_rule;
        return { r, m, subs: subsOf(m) };
      });
      const rows = list.filter(({ m, subs }) => (which === 'others' ? m.owner !== uid && !subs[uid] : m.owner === uid || !!subs[uid]));
      if (!rows.length) {
        return which === 'others' ? '' : `<div class="hint">${tr("No alerts yet. Example: get a notification if your child hasn't left a house by 7:30 AM on school days. Only the parents who sign up for an alert get it.")}</div>`;
      }
      return rows.map(({ r, m, subs }) => {
        const on = this._hass.states[r.entity] && this._hass.states[r.entity].state === 'on';
        const mineOwner = m.owner === uid;
        const others = Object.keys(subs).filter((u) => u !== uid).map((u) => this._userName(u));
        const meta = [daysLabel(m.days)];
        if (!mineOwner) meta.push(tr('set up by {name}', { name: this._userName(m.owner) }));
        if (which !== 'others' && others.length) meta.push(tr('also {names}', { names: others.join(', ') }));
        if (!on) meta.push(tr('paused'));
        let btns;
        if (which === 'others') btns = `<button class="btn small" data-act="rule-join" data-id="${esc(r.entity)}">${tr('Get these too')}</button>`;
        else if (mineOwner) btns = `<button class="btn small ghost" data-act="rule-toggle" data-id="${esc(r.entity)}">${on ? tr('Pause') : tr('Resume')}</button>
          <button class="btn small ghost danger" data-act="rule-del" data-id="${esc(r.entity)}">${this._confirm === r.entity ? tr('Tap again') : tr('Delete')}</button>`;
        else btns = `<button class="btn small ghost" data-act="rule-leave" data-id="${esc(r.entity)}">${tr('Stop getting')}</button>`;
        return `<div class="rule ${on ? '' : 'off'}"><ha-icon icon="${RULE_ICON[m.type] || 'mdi:bell'}"></ha-icon><div class="rt">${esc(this._ruleText(m))}<div class="sub">${esc(meta.join(' · '))}</div></div>${btns}</div>`;
      }).join('');
    }

    _userName(uid) {
      for (const pid of this._persons) if (this._hass.states[pid].attributes.user_id === uid) return this._first(pid);
      return tr('another parent');
    }

    _isKidPerson(pid) {
      const e = this._hass.entities && this._hass.entities[pid];
      const labels = (e && e.labels) || [];
      return labels.includes('kid') || (!!this._kidId && labels.includes(this._kidId));
    }

    _meIsKid() {
      const uid = this._hass.user && this._hass.user.id;
      return this._persons.some((p) => this._hass.states[p].attributes.user_id === uid && this._isKidPerson(p));
    }

    async _saveRule(entity, rule) {
      const r = this._rules && this._rules[entity];
      if (!r) return;
      const cfg = this._ruleAutomation(r.id, rule);
      await this._hass.callApi('POST', 'config/automation/config/' + r.id, cfg);
      r.cfg = cfg;
    }

    _ruleAutomation(id, r) {
      const who = this._first(r.person), place = this._zoneName(r.zone), clock = r.time ? fmtClock(r.time) : '';
      const inZone = { condition: 'zone', entity_id: r.person, zone: r.zone };
      let triggers, msg;
      const conditions = [];
      if (r.type === 'arrive') {
        triggers = [{ trigger: 'zone', entity_id: r.person, zone: r.zone, event: 'enter' }];
        msg = tr('{who} arrived at {place}', { who, place });
      } else if (r.type === 'leave') {
        triggers = [{ trigger: 'zone', entity_id: r.person, zone: r.zone, event: 'leave' }];
        msg = tr('{who} left {place}', { who, place });
      } else {
        triggers = [{ trigger: 'time', at: r.time.length === 5 ? r.time + ':00' : r.time }];
        if (r.type === 'not_left') { conditions.push(inZone); msg = tr("{who} hasn't left {place} yet (it's {time})", { who, place, time: clock }); }
        else { conditions.push({ condition: 'not', conditions: [inZone] }); msg = tr("{who} hasn't arrived at {place} yet (it's {time})", { who, place, time: clock }); }
      }
      if (r.days.length < 7) conditions.push({ condition: 'time', weekday: r.days });
      const phones = [...new Set(Object.values(subsOf(r)).flat())];
      const actions = phones.map((svc) => ({
        action: 'notify.' + svc,
        data: { title: 'Family Locator', message: msg, data: { tag: id, clickAction: '/mobile-dashboard/home', priority: 'high', ttl: 0, channel: 'Family Locator alerts' } },
      }));
      return {
        id,
        alias: 'Family Alert: ' + this._ruleText(r),
        description: 'Made on the Family Locator page. Only notifies the phones picked by the person who set it up.',
        mode: 'single',
        variables: { fl_rule: r },
        triggers,
        conditions,
        actions,
      };
    }

    _newAlert(person) {
      const phones = this._myPhones();
      const main = phones.find((p) => p.main) || phones[0];
      const zones = this._zones();
      const other = zones.find((z) => z.id !== 'zone.home') || zones[0];
      this._form = {
        kind: 'alert',
        person: person || this._persons.find((p) => this._hass.states[p].attributes.user_id !== (this._hass.user && this._hass.user.id)) || this._persons[0],
        type: 'not_left',
        zone: other ? other.id : 'zone.home',
        time: '07:30',
        days: ['mon', 'tue', 'wed', 'thu', 'fri'],
        notify: main ? [main.svc] : [],
      };
      this._showForm();
    }

    _alertFormHtml() {
      const f = this._form, h = this._hass, phones = this._myPhones();
      const types = [['not_left', tr("Hasn't left a place by a certain time")], ['not_arrived', tr("Hasn't arrived at a place by a certain time")], ['arrive', tr('Arrives at a place')], ['leave', tr('Leaves a place')]];
      const zones = this._zones();
      if (f.zone && !zones.find((z) => z.id === f.zone)) zones.push({ id: f.zone, name: f.zoneLabel || tr('New place') });
      const timed = f.type === 'not_left' || f.type === 'not_arrived';
      return `<div class="form">
        <div class="fh">${tr('New alert')}</div>
        <label class="f">${tr('Who')}</label>
        <select class="in" name="person">${this._persons.map((p) => `<option value="${esc(p)}" ${f.person === p ? 'selected' : ''}>${esc(h.states[p].attributes.friendly_name || p)}</option>`).join('')}</select>
        <label class="f">${tr('Alert me when they…')}</label>
        <select class="in" name="type">${types.map(([v, l]) => `<option value="${v}" ${f.type === v ? 'selected' : ''}>${l}</option>`).join('')}</select>
        <label class="f">${tr('Place')}</label>
        <div class="row"><select class="in" name="zone">${zones.map((z) => `<option value="${esc(z.id)}" ${f.zone === z.id ? 'selected' : ''}>${esc(z.name)}</option>`).join('')}</select><button class="btn small ghost" data-act="new-place">${tr('+ New place')}</button></div>
        ${timed ? `<label class="f">${tr('By this time')}</label><input class="in" type="time" name="time" value="${esc(f.time)}">` : ''}
        <label class="f">${tr('On these days')}</label>
        <div class="days">${DAYS.map((d) => `<button class="day ${f.days.includes(d) ? 'on' : ''}" data-act="day" data-day="${d}">${DAY_NAME[d]}</button>`).join('')}</div>
        ${timed ? `<div class="hint">${tr("It only alerts if they're actually at that place at that time, so weeks they're somewhere else are skipped on their own.")}</div>` : ''}
        <label class="f">${tr('Send to')}</label>
        ${phones.length ? phones.map((p) => `<label class="chk"><input type="checkbox" name="notify" value="${esc(p.svc)}" ${f.notify.includes(p.svc) ? 'checked' : ''}>${esc(p.name)}</label>`).join('') : `<div class="msg">${tr("Your account has no phone with the Home Assistant app signed in, so there's nowhere to send this alert.")}</div>`}
        <div class="hint">${tr('Only the phones you pick here get this alert. Nobody else is notified.')}</div>
        ${f.err ? `<div class="msg">${esc(f.err)}</div>` : ''}
        <div class="row"><button class="btn ghost" data-act="cancel">${tr('Cancel')}</button><button class="btn" data-act="save-alert">${f.saving ? tr('Saving…') : tr('Save alert')}</button></div>
      </div>`;
    }

    _placeFormHtml() {
      const f = this._form;
      const sizes = U.metric
        ? [[50, tr('Small (about 50 m) – a house')], [100, tr('Medium (about 100 m) – a house and garden')], [200, tr('Large (about 200 m) – a school or shop')], [400, tr('Extra large (about 400 m) – a campus')]]
        : [[50, tr('Small (about 150 ft) – a house')], [100, tr('Medium (about 330 ft) – a house and yard')], [200, tr('Large (about 650 ft) – a school or store')], [400, tr('Extra large (about ¼ mile) – a campus')]];
      return `<div class="form">
        <div class="fh">${tr('New place')}</div>
        <label class="f">${tr('Name')}</label>
        <input class="in" name="name" placeholder="${esc(tr("e.g. Dad's house, Lincoln Elementary"))}" value="${esc(f.name)}">
        <label class="f">${tr('Find the address')}</label>
        <div class="row"><input class="in" name="q" placeholder="${esc(tr('Street address or place name'))}" value="${esc(f.q)}"><button class="btn small" data-act="search">${tr('Search')}</button></div>
        ${f.searching ? `<div class="sub">${tr('Searching…')}</div>` : ''}
        ${(f.results || []).map((r, i) => `<button class="geo" data-act="geo-pick" data-i="${i}">${esc(r.display_name)}</button>`).join('')}
        <button class="btn ghost" data-act="use-center"><ha-icon icon="mdi:crosshairs"></ha-icon>${tr('Or use the spot in the middle of the map')}</button>
        ${f.lat != null ? `<div class="sub">${tr("Spot set. It's shown with the red pin and circle on the map.")}</div>` : ''}
        <label class="f">${tr('Size')}</label>
        <select class="in" name="radius">${sizes.map(([v, l]) => `<option value="${v}" ${+f.radius === v ? 'selected' : ''}>${l}</option>`).join('')}</select>
        ${f.err ? `<div class="msg">${esc(f.err)}</div>` : ''}
        <div class="row"><button class="btn ghost" data-act="cancel">${tr('Cancel')}</button><button class="btn" data-act="save-place">${f.saving ? tr('Saving…') : tr('Save place')}</button></div>
      </div>`;
    }

    _showForm() {
      const side = this._root.querySelector('.side');
      if (!this._form) { this._drawPreview(); this._sig = ''; this._update(); return; }
      const k = this._form.kind;
      side.innerHTML = k === 'alert' ? this._alertFormHtml() : k === 'fladd' ? this._flAddFormHtml() : k === 'fllink' ? this._flLinkHtml()
        : k === 'access' ? this._accessFormHtml() : k === 'acclist' ? this._accListHtml() : k === 'source' ? this._sourceFormHtml() : k === 'srcwarn' ? this._srcWarnHtml() : k === 'fmlink' ? this._fmLinkHtml() : this._placeFormHtml();
      this._drawPreview();
    }

    _drawPreview() {
      const ch = this._root.querySelector('.crosshair');
      const f = this._form;
      if (ch) ch.classList.toggle('show', !!(f && f.kind === 'place'));
      if (!this._mapReady) return;
      this._mapObj.getSource('zones').setData(this._zonesGeo());
      if (this._pins.p) { this._pins.p.remove(); this._pins.p = null; }
      if (f && f.kind === 'place' && f.lat != null) {
        const el = document.createElement('div');
        el.className = 'pin b';
        this._pins.p = new this._ml.Marker({ element: el }).setLngLat([f.lon, f.lat]).addTo(this._mapObj);
      }
    }

    _formInput(e) {
      const t = e.target, f = this._form;
      if (!f || !t.name) return;
      if (t.name === 'notify') {
        f.notify = t.checked ? [...new Set([...f.notify, t.value])] : f.notify.filter((x) => x !== t.value);
        return;
      }
      if (t.name === 'seeid') {
        f.see = t.checked ? [...new Set([...f.see, t.value])] : f.see.filter((x) => x !== t.value);
        return;
      }
      if (t.type === 'checkbox') { f[t.name] = t.checked; return; }
      f[t.name] = t.value;
      if (e.type === 'change' && (t.name === 'type' || t.name === 'zone' || t.name === 'person' || t.name === 'seemode' || t.name === 'src')) this._showForm();
      if (t.name === 'radius') this._drawPreview();
    }

    async _placeSearch() {
      const f = this._form;
      if (!f || !f.q || !f.q.trim()) return;
      const accessEpoch = this._accessEpoch;
      f.searching = true;
      f.results = [];
      f.err = null;
      this._showForm();
      try {
        if (!this._external.enabled) throw new Error('External location services disabled');
        const r = await externalFetch(this._external, 'https://nominatim.openstreetmap.org/search?format=jsonv2&limit=5' + (/^[a-z]{2}$/i.test(this._hass.config.country || '') ? '&countrycodes=' + this._hass.config.country.toLowerCase() : '') + '&q=' + encodeURIComponent(f.q.trim()));
        const results = r.ok ? await r.json() : [];
        if (accessEpoch !== this._accessEpoch || !this._external.enabled) {
          f.searching = false;
          return;
        }
        f.results = results;
        if (!f.results.length) f.err = tr('No matches. Try adding the city, or move the map to the spot and use the middle of the map.');
      } catch (e) {
        if (accessEpoch !== this._accessEpoch) {
          f.searching = false;
          return;
        }
        f.err = tr("Address search isn't available right now. Move the map to the spot and use the middle of the map instead.");
      }
      f.searching = false;
      if (this._form === f) this._showForm();
    }

    async _act(act, el) {
      const h = this._hass, f = this._form;
      if (act === 'new-alert') return this._newAlert(el.dataset.for);
      if (act === 'acc-open') return this._openAccess(el.dataset.uid, el.dataset.pid, f && f.kind === 'acclist' ? f : null);
      if (act === 'acc-others') return this._openAccList();
      if (act === 'hide-person' || act === 'unhide-person') {
        const pid = el.dataset.id, hide = act === 'hide-person';
        if (hide && this._confirm !== 'hide:' + pid) {
          this._confirm = 'hide:' + pid;
          clearTimeout(this._confirmT);
          this._confirmT = setTimeout(() => { this._confirm = null; this._sig = ''; this._update(); }, 4000);
          this._sig = '';
          return this._update();
        }
        this._confirm = null;
        try {
          const r = await h.callWS({ type: 'family_locator/hidden/set', entity_id: pid, hidden: hide });
          this._hidden = r.hidden || [];
          this._flash = hide ? tr('{name} is hidden from the map for everyone. Admins can show them again at the bottom of the People list.', { name: this._first(pid) }) : tr('{name} is back on the map.', { name: this._first(pid) });
        } catch (e) { this._flash = tr("Couldn't change that: {err}", { err: ((e && e.message) || e) }); }
        if (hide) { this._panel = 'people'; this._person = null; this._trip = null; this._follow = false; this._followTrail = false; }
        this._refresh(true);
        return;
      }
      if (act === 'acc-save' && f && !f.saving) {
        f.saving = true;
        f.err = null;
        this._showForm();
        try {
          await h.callWS({ type: 'family_locator/access/set', user_id: f.uid, see: f.seemode === 'all' ? 'all' : f.see, history: f.history, live: !!f.live });
          if (f.back) return this._openAccList();
          this._form = null;
          this._flash = tr("Saved. {name}'s login now: {summary}.", { name: f.pid ? this._first(f.pid) : f.name, summary: this._permSummary({ see: f.seemode === 'all' ? 'all' : f.see, history: f.history, live: !!f.live }).toLocaleLowerCase(LOC()) });
          this._panel = 'people';
          this._person = null;
          this._follow = false;
          this._followTrail = false;
          this._trip = null;
          return this._showForm();
        } catch (e) {
          f.saving = false;
          f.err = tr("Couldn't save: {err}", { err: ((e && e.message) || e) });
          return this._showForm();
        }
      }
      if (act === 'noop') return;
      if (act === 'fm-link') {
        const m = (this._fl || []).find((x) => x.id === el.dataset.id);
        if (!m) return;
        try {
          const r = await h.callWS({ type: 'family_locator/findmy_link', member: m.id, mode: el.dataset.mode || 'backup' });
          this._flAt = 0;
          this._form = { kind: 'fmlink', name: m.name, url: r.url, expires: r.expires };
        } catch (e) { this._flash = tr("Couldn't create the link: {err}", { err: ((e && e.message) || e) }); }
        return this._showForm();
      }
      if (act === 'fm-stop') {
        const m = (this._fl || []).find((x) => x.id === el.dataset.id);
        if (!m) return;
        const key = 'fms:' + m.id;
        if (this._confirm !== key) {
          this._confirm = key;
          clearTimeout(this._confirmT);
          this._confirmT = setTimeout(() => { this._confirm = null; this._sig = ''; this._update(); }, 4000);
          this._sig = '';
          return this._update();
        }
        this._confirm = null;
        try {
          await h.callWS({ type: 'family_locator/findmy_stop', member: m.id });
          this._flash = tr('Find My stopped for {name}. Their Apple sign-in was deleted.', { name: m.name.split(' ')[0] });
        } catch (e) { this._flash = tr("That didn't work: {err}", { err: ((e && e.message) || e) }); }
        this._flAt = 0;
        this._sig = '';
        return this._update();
      }
      if (act === 'src-open') {
        const m = (this._fl || []).find((x) => x.id === el.dataset.id);
        if (!m) return;
        this._form = { kind: 'source', mid: m.id, name: m.name, list: null };
        this._showForm();
        try {
          const r = await h.callWS({ type: 'family_locator/sources', member: m.id });
          if (this._form && this._form.kind === 'source') { this._form.list = r.sources; this._form.current = r.current; }
        } catch (e) { if (this._form) this._form.err = tr("Couldn't list the trackers: {err}", { err: ((e && e.message) || e) }); }
        return this._showForm();
      }
      if (act === 'src-pick' && f && f.kind === 'source') {
        const c = (f.list || []).find((x) => x.id === el.dataset.id);
        if (!c) return;
        if (c.kind !== 'owntracks') {
          this._form = { kind: 'srcwarn', mode: 'set', mid: f.mid, name: f.name, src: c.id, kind2: c.kind, ready: !!c.ready, back: f };
          return this._showForm();
        }
        try {
          await h.callWS({ type: 'family_locator/set_source', member: f.mid, source: 'owntracks' });
          this._flash = c.ready ? tr('{name} is back on OwnTracks.', { name: f.name.split(' ')[0] }) : tr('{name} is set to OwnTracks. Tap their phone and choose Send link so they can connect it.', { name: f.name.split(' ')[0] });
          this._form = null;
        } catch (e) { f.err = tr("Couldn't switch: {err}", { err: ((e && e.message) || e) }); }
        this._flAt = 0;
        return this._showForm();
      }
      if (act === 'src-confirm' && f && f.kind === 'srcwarn' && !f.saving) {
        f.saving = true;
        f.err = null;
        this._showForm();
        try {
          if (f.mode === 'add' && f.src === 'findmy') {
            const r = await h.callWS({ type: 'family_locator/add', name: f.name, kid: f.kid2, person: f.person, source: 'findmy' });
            if (f.person) await this._flLinkPerson(f.person, this._flTrkOf(r.member.id), true);
            this._flAt = 0;
            this._form = { kind: 'fmlink', name: r.member.name, url: r.invite.url, expires: r.invite.expires };
            return this._showForm();
          } else if (f.mode === 'set' && f.src === 'findmy' && !f.ready) {
            // Find My isn't set up for them yet: they sign in on a link, and it switches once they're done.
            const r = await h.callWS({ type: 'family_locator/findmy_link', member: f.mid, mode: 'only' });
            this._flAt = 0;
            this._form = { kind: 'fmlink', name: f.name, url: r.url, expires: r.expires };
            return this._showForm();
          } else if (f.mode === 'add') {
            const r = await h.callWS({ type: 'family_locator/add', name: f.name, kid: f.kid2, person: f.person, source: f.src });
            await this._flLinkPerson(f.person, this._flTrkOf(r.member.id), true);
            this._flash = tr('{name} is on the map, located by {source}.', { name: f.name.split(' ')[0], source: SRC[f.kind2] || SRC.other });
          } else {
            await h.callWS({ type: 'family_locator/set_source', member: f.mid, source: f.src });
            this._flash = tr('{name} is now located by {source}.', { name: f.name.split(' ')[0], source: SRC[f.kind2] || SRC.other });
          }
          this._form = null;
        } catch (e) { f.saving = false; f.err = tr("That didn't work: {err}", { err: ((e && e.message) || e) }); }
        this._flAt = 0;
        return this._showForm();
      }
      if (act === 'fl-toggle') { this._phonesOpen = !this._phonesOpen; this._sig = ''; return this._update(); }
      if (act === 'fl-row') { this._phoneOpen = this._phoneOpen === el.dataset.id ? null : el.dataset.id; this._sig = ''; return this._update(); }
      if (act === 'drv-open') return this._openDriving(el.dataset.id, el.dataset.back || null);
      if (act === 'drv-back') { this._goBack(); return; }
      if (act === 'drv-week' && this._drv) {
        const n = (this._drv.r ? this._drv.r.weeks.length : 4);
        this._drv.w = Math.max(0, Math.min(n - 1, this._drv.w + +el.dataset.d));
        this._sig = ''; return this._update();
      }
      if (act === 'drv-metric' && this._drv) { this._drv.k = el.dataset.k; this._sig = ''; return this._update(); }
      if (act === 'fl-add') { this._form = { kind: 'fladd', name: '', person: '', kid: false }; return this._showForm(); }
      if (act === 'fl-save' && f && !f.saving) {
        if (!String(f.name || '').trim()) { f.err = tr('Type their name.'); return this._showForm(); }
        if (f.src && f.src !== 'owntracks' && (f.person || f.src === 'findmy')) {
          this._form = { kind: 'srcwarn', mode: 'add', name: f.name.trim(), kid2: !!f.kid, person: f.person || null, src: f.src,
            kind2: f.src === 'findmy' ? 'findmy' : this._trackerKind(f.src), back: f };
          return this._showForm();
        }
        f.saving = true;
        f.err = null;
        this._showForm();
        try {
          const r = await h.callWS({ type: 'family_locator/add', name: f.name.trim(), kid: !!f.kid, person: f.person || null, findmy_backup: !!f.fmbackup });
          if (f.person) await this._flLinkPerson(f.person, this._flTrkOf(r.member.id), true);
          this._flAt = 0;
          this._form = { kind: 'fllink', name: r.member.name, url: r.invite.url, expires: r.invite.expires };
        } catch (e) { f.saving = false; f.err = tr("Couldn't create the link: {err}", { err: ((e && e.message) || e) }); }
        return this._showForm();
      }
      if (act === 'fl-link' || act === 'fl-del') {
        const m = (this._fl || []).find((x) => x.id === el.dataset.id);
        if (!m) return;
        const key = (act === 'fl-del' ? 'fl:' : 'fll:') + m.id;
        if ((act === 'fl-del' || m.connected) && this._confirm !== key) {
          this._confirm = key;
          clearTimeout(this._confirmT);
          this._confirmT = setTimeout(() => { this._confirm = null; this._sig = ''; this._update(); }, 4000);
          this._sig = '';
          return this._update();
        }
        this._confirm = null;
        try {
          if (act === 'fl-del') {
            if (m.person) await this._flLinkPerson(m.person, this._flTrkOf(m.id), false);
            await h.callWS({ type: 'family_locator/remove', member: m.id });
          } else {
            const r = await h.callWS({ type: 'family_locator/invite', member: m.id });
            this._form = { kind: 'fllink', name: m.name, url: r.url, expires: r.expires };
            this._flAt = 0;
            return this._showForm();
          }
        } catch (e) { this._flash = tr("That didn't work: {err}", { err: ((e && e.message) || e) }); }
        this._flAt = 0;
        this._sig = '';
        return this._update();
      }
      if (act === 'fl-copy' && f) {
        try { await navigator.clipboard.writeText(f.url); f.copied = true; } catch (e) { /* long-press the box to copy instead */ }
        return this._showForm();
      }
      if (act === 'fl-share' && f) {
        try { await navigator.share({ title: tr('Join Family Locator'), text: tr('Hi {name}! Tap this link on your phone to join our Family Locator:', { name: f.name.split(' ')[0] }), url: f.url }); } catch (e) { /* cancelled */ }
        return;
      }
      if (act === 'new-place') {
        const back = f && f.kind === 'alert' ? f : null;
        this._form = { kind: 'place', name: '', q: '', results: [], lat: null, lon: null, radius: 100, back };
        return this._showForm();
      }
      if (act === 'cancel') { this._form = f && f.back ? f.back : null; return this._showForm(); }
      if (act === 'day' && f) {
        const d = el.dataset.day;
        f.days = f.days.includes(d) ? f.days.filter((x) => x !== d) : [...f.days, d];
        return this._showForm();
      }
      if (act === 'search') return this._placeSearch();
      if (act === 'geo-pick' && f) {
        const r = (f.results || [])[+el.dataset.i];
        if (!r) return;
        f.lat = +r.lat;
        f.lon = +r.lon;
        if (!f.name && r.name) f.name = r.name;
        f.results = [];
        f.err = null;
        if (this._mapReady) this._mapObj.flyTo({ center: [f.lon, f.lat], zoom: 17 });
        return this._showForm();
      }
      if (act === 'use-center' && f && this._mapReady) {
        const c = this._mapObj.getCenter();
        f.lat = c.lat;
        f.lon = c.lng;
        f.err = null;
        return this._showForm();
      }
      if (act === 'save-alert' && f && !f.saving) {
        const timed = f.type === 'not_left' || f.type === 'not_arrived';
        f.err = !f.notify.length ? tr('Pick at least one phone to send the alert to.') : !f.days.length ? tr('Pick at least one day.') : timed && !f.time ? tr('Pick a time.') : null;
        if (f.err) return this._showForm();
        f.saving = true;
        this._showForm();
        const id = 'fl_' + Date.now();
        const rule = { owner: h.user.id, person: f.person, type: f.type, zone: f.zone, time: timed ? f.time : null, days: DAYS.filter((d) => f.days.includes(d)), subs: { [h.user.id]: f.notify } };
        try {
          await h.callApi('POST', 'config/automation/config/' + id, this._ruleAutomation(id, rule));
          this._form = null;
          this._rulesSig = '';
          this._showForm();
        } catch (e) {
          f.saving = false;
          f.err = tr("Couldn't save the alert: {err}", { err: ((e && e.body && e.body.message) || (e && e.message) || e) });
          this._showForm();
        }
        return;
      }
      if (act === 'save-place' && f && !f.saving) {
        f.err = !String(f.name || '').trim() ? tr('Give the place a name.') : f.lat == null ? tr('Search for the address, or move the map and use the middle of the map.') : null;
        if (f.err) return this._showForm();
        f.saving = true;
        this._showForm();
        try {
          const z = await h.callWS({ type: 'zone/create', name: f.name.trim(), latitude: f.lat, longitude: f.lon, radius: +f.radius, icon: 'mdi:map-marker', passive: false });
          const back = f.back;
          if (back) { back.zone = 'zone.' + z.id; back.zoneLabel = f.name.trim(); }
          this._form = back || null;
          this._showForm();
        } catch (e) {
          f.saving = false;
          f.err = tr("Couldn't save the place: {err}", { err: ((e && e.message) || e) });
          this._showForm();
        }
        return;
      }
      if (act === 'rule-join' || act === 'rule-leave') {
        const r = this._rules && this._rules[el.dataset.id];
        if (!r) return;
        const m = r.cfg.variables.fl_rule;
        const subs = { ...subsOf(m) };
        if (act === 'rule-join') {
          const phones = this._myPhones();
          const main = phones.filter((p) => p.main);
          const pick = (main.length ? main : phones).map((p) => p.svc);
          if (!pick.length) { this._flash = tr("Your account has no phone with the Home Assistant app signed in, so there's nowhere to send alerts."); this._sig = ''; return this._update(); }
          subs[h.user.id] = pick;
        } else {
          delete subs[h.user.id];
        }
        const rule = { ...m, subs };
        delete rule.notify;
        try { await this._saveRule(el.dataset.id, rule); } catch (e) { this._flash = tr("Couldn't update that alert: {err}", { err: ((e && e.message) || e) }); }
        this._sig = '';
        return this._update();
      }
      if (act === 'kid-toggle') {
        const pid = el.dataset.id;
        const makeKid = !this._isKidPerson(pid);
        try {
          let kidId = this._kidId || 'kid';
          const labels = await h.callWS({ type: 'config/label_registry/list' });
          const found = labels.find((l) => l.label_id === 'kid' || String(l.name).toLowerCase() === 'kid');
          if (found) kidId = found.label_id;
          else if (makeKid) kidId = (await h.callWS({ type: 'config/label_registry/create', name: 'Kid', icon: 'mdi:human-child', color: 'amber' })).label_id;
          this._kidId = kidId;
          const ent = h.entities && h.entities[pid];
          const cur = (ent && ent.labels) || [];
          const next = makeKid ? [...new Set([...cur, kidId])] : cur.filter((x) => x !== kidId && x !== 'kid');
          await h.callWS({ type: 'config/entity_registry/update', entity_id: pid, labels: next });
          const uidK = h.states[pid].attributes.user_id;
          if (makeKid && uidK && uidK !== h.user.id) {
            const users = await h.callWS({ type: 'config/auth/list' });
            const u = users.find((x) => x.id === uidK);
            if (u && (u.group_ids || []).includes('system-admin')) await h.callWS({ type: 'config/auth/update', user_id: uidK, group_ids: ['system-users'] });
          }
          this._flash = makeKid ? tr("{name} is now marked as a kid. Their login can't change settings or alerts.", { name: this._first(pid) }) : tr('{name} is no longer marked as a kid. To let them manage alerts too, turn on Administrator for their login in Settings → People.', { name: this._first(pid) });
        } catch (e) {
          this._flash = tr("Couldn't change that: {err}", { err: ((e && e.message) || e) });
        }
        this._sig = '';
        return this._update();
      }
      if (act === 'rule-toggle') {
        const on = h.states[el.dataset.id] && h.states[el.dataset.id].state === 'on';
        return h.callService('automation', on ? 'turn_off' : 'turn_on', { entity_id: el.dataset.id });
      }
      if (act === 'rule-del' || act === 'place-del') {
        const id = el.dataset.id;
        if (this._confirm !== id) {
          this._confirm = id;
          clearTimeout(this._confirmT);
          this._confirmT = setTimeout(() => { this._confirm = null; this._sig = ''; this._update(); }, 4000);
          this._sig = '';
          return this._update();
        }
        this._confirm = null;
        try {
          if (act === 'rule-del') {
            const r = this._rules && this._rules[id];
            if (r) await h.callApi('DELETE', 'config/automation/config/' + r.id);
            if (this._rules) delete this._rules[id];
          } else {
            const list = await h.callWS({ type: 'zone/list' });
            const name = this._zoneName(id);
            const item = list.find((z) => 'zone.' + z.id === id) || list.find((z) => z.name === name);
            if (item) await h.callWS({ type: 'zone/delete', zone_id: item.id });
          }
        } catch (e) { /* leave it; the list refreshes from Home Assistant */ }
        this._sig = '';
        return this._update();
      }
    }

    _renderSide() {
      const side = this._root.querySelector('.side');
      if (this._panel === 'driving' && this._drv) side.innerHTML = this._drivingHtml();
      else if (this._panel === 'trips' && this._person) side.innerHTML = this._tripsHtml();
      else {
        const admin = this._isAdmin();
        if (this._flash && !this._flashT) this._flashT = setTimeout(() => { this._flash = null; this._flashT = null; this._sig = ''; this._update(); }, 10000);
        side.innerHTML = `<div class="sec">${tr('People')}</div>${this._peopleHtml()}${admin ? this._hiddenHtml() : ''}`
          + (this._flash ? `<div class="msg">${esc(this._flash)}</div>` : '')
          + (admin ? `<div class="sech"><div class="sec">${tr('My alerts')}</div><button class="btn small ghost" data-act="new-alert">${tr('+ New alert')}</button></div>${this._rulesHtml('mine')}` : '')
          + (admin && this._rulesHtml('others') ? `<div class="sec">${tr("Other parents' alerts")}</div>${this._rulesHtml('others')}<div class="hint">${tr('Tap “Get these too” to also get an alert on your phone. You can stop any time.')}</div>` : '')
          + `<div class="sech"><div class="sec">${tr('Saved places')}</div>${admin ? `<button class="btn small ghost" data-act="new-place">${tr('+ Add place')}</button>` : ''}</div>${this._placesHtml()}`
          + (admin && this._flOk ? this._phonesHtml() : '');
      }
    }

    _peopleHtml() {
      const h = this._hass, home = h.states['zone.home'];
      if (!this._persons.length) return `<div class="empty">${tr('No people yet. Add them in Settings → People.')}</div>`;
      return this._persons.map((id) => {
        const s = h.states[id], a = s.attributes;
        const name = a.friendly_name || id;
        const { status, cls, fls, has, trk, tState } = this._statusOf(id);
        const ts = tState || s;
        const ageMin = (Date.now() - new Date(seenAt(ts)).getTime()) / 60000;
        const chips = [];
        const ms = tState ? speedMs(h, trk) : null;
        if (has && ms != null && ageMin < 15) {
          const mph = +ms * 2.23694;
          chips.push(`<span class="chip ${mph >= 5 ? 'moving' : ''}"><ha-icon icon="${mph >= 5 ? 'mdi:speedometer' : 'mdi:map-marker'}"></ha-icon>${mph >= 1 ? spd(mph) + ' ' + spdU() : tr('Stopped')}</span>`);
        }
        if (has && home && s.state !== 'home' && home.attributes.latitude != null) {
          // Distance home by road: from Family Locator when it has it, else worked out here. Never a straight line.
          const fa = tState && tState.attributes;
          const dr = fa && fa.drive_home_miles != null ? { mi: +fa.drive_home_miles, min: +fa.drive_home_minutes } : this._drive && this._drive[id];
          if (dr && dr.mi != null) chips.push(`<span class="chip"><ha-icon icon="mdi:car"></ha-icon>${tr('{dist} · {time} from home', { dist: dist(dr.mi), time: fmtDur(dr.min * 60000) })}</span>`);
          else chips.push(`<span class="chip dim"><ha-icon icon="mdi:car"></ha-icon>${tr('Working out the drive home…')}</span>`);
        }
        const batE = this._devEnt(trk, '_battery_level');
        const bat = batE ? h.states[batE] : null;
        const bRaw = bat ? parseFloat(bat.state) : tState && tState.attributes.battery_level != null ? +tState.attributes.battery_level : NaN;
        if (!isNaN(bRaw)) {
          const b = Math.round(bRaw);
          const ic = b >= 95 ? 'mdi:battery' : 'mdi:battery-' + Math.max(10, Math.round(b / 10) * 10);
          chips.push(`<span class="chip ${b <= 20 ? 'low' : ''}"><ha-icon icon="${ic}"></ha-icon>${b}%</span>`);
        }
        if (has) chips.push(`<span class="chip dim"><ha-icon icon="mdi:update"></ha-icon>${fls ? tr('last seen {ago}', { ago: ago(seenAt(ts)) }) : ago(seenAt(ts))}</span>`);
        const rec = this._hist[id];
        if (rec && rec.ok) chips.push(`<span class="chip go"><ha-icon icon="mdi:routes"></ha-icon>${tn(rec.trips.length, '{n} trip', '{n} trips')} ›</span>`);
        const geoE = this._devEnt(trk, '_geocoded_location');
        const geo = geoE ? h.states[geoE] : null;
        let addrTxt = geo && !['unknown', 'unavailable', ''].includes(geo.state) ? geo.state : null;
        if (!addrTxt && has && !geoE && s.state === 'not_home') {
          const g = geoCached(this._external, +a.latitude, +a.longitude);
          if (g) addrTxt = g.name ? g.name + ', ' + g.addr : g.addr || g.short;
          else if (g === undefined) reverseGeo(+a.latitude, +a.longitude, this._external).then((v) => { if (v) { this._sig = ''; this._update(); } });
        }
        const addr = addrTxt ? `<div class="addr"><ha-icon icon="mdi:map-marker-outline"></ha-icon><span>${esc(addrTxt)}</span></div>` : '';
        const flm = tState && tState.attributes.member_id;
        const help = flm ? (tState.attributes.status === 'waiting_for_phone' ? `<div class="help">${tr('Waiting for their phone to connect. Send them a setup link from the Phones section below.')}</div>` : '')
          : has ? '' : '<div class="help">' + tr("Location isn't on for this phone yet. Send them a Family Locator setup link from the Phones section below.")
            + (this._isAdmin() && this._flOk ? ' ' + tr('Not someone you track? Tap them and choose Hide from map.') : '') + '</div>';
        return `<button class="person ${cls}" data-person="${esc(id)}">${this._avatar(id)}<div class="info"><div class="row1"><span class="nm">${esc(name)}</span><span class="st">${esc(status)}</span></div>${addr}<div class="chips">${chips.join('')}</div>${help}</div></button>`;
      }).join('');
    }

    // One person's status, shared by the People list and the label above their pin.
    _statusOf(id) {
      const h = this._hass, s = h.states[id], a = s.attributes;
      const trk = this._trk(id);
      const tState = trk ? h.states[trk] : null;
      const has = a.latitude != null && a.longitude != null;
      let status = !has && (s.state === 'unknown' || s.state === 'unavailable') ? tr('Location off') : placeName(s.state);
      const fls = tState && FL_STATUS[tState.attributes.status];
      if (fls) status = fls;
      // On the move and not at a saved place: say how they're moving instead of just "Away".
      let moving = false, mph = null;
      if (!fls && has && s.state === 'not_home') {
        const rec = this._hist[id], liveTrip = rec && rec.trips ? rec.trips.find((x) => x.live) : null;
        const mv = tState || s, sp = speedMs(h, tState ? trk : id);
        const fresh = Date.now() - new Date(seenAt(mv)).getTime() < 3 * 60e3;
        if (fresh && sp != null) mph = sp * 2.23694;
        if (liveTrip) { status = this._moveLabel(id, liveTrip, true); moving = true; }
        else if (mph != null && mph >= 10) { status = tr('Driving'); moving = true; }
      }
      let cls = !has && s.state !== 'home' && s.state !== 'not_home' ? 'off' : s.state === 'home' ? 'home' : s.state === 'not_home' ? 'away' : 'zone';
      if (fls) cls = 'off';
      else if (moving) cls = 'drive';
      return { status, cls, fls, has, moving, mph, trk, tState };
    }

    // The short line above someone's pin: "Driving · 45 mph", "Home · 2 hr", "No signal".
    _pinStatus(id) {
      const s = this._hass.states[id];
      const st = this._statusOf(id);
      if (st.cls === 'off') return st.status;
      if (st.moving) return st.status + (st.mph != null && st.mph >= 1 ? ` · ${spd(st.mph)} ${spdU()}` : '');
      const since = s.last_changed || s.last_updated;
      return st.status + (since ? ' · ' + short(Date.now() - new Date(since).getTime()) : '');
    }

    _phonesHtml() {
      const lbl = { live: tr('Live'), online: tr('Online'), stationary: tr('Online'), no_signal: tr('No signal'), phone_dead: tr('Phone off'), location_off: tr('Location off'), waiting_for_phone: tr('Not connected yet') };
      const ok = (m) => ['live', 'online', 'stationary'].includes(m.status);
      const list = this._fl || [];
      const open = !!this._phonesOpen;
      // Collapsed: one line with a summary. Tap to open the list.
      const good = list.filter(ok).length, bad = list.length - good;
      const sum = list.length ? tn(list.length, '{n} phone', '{n} phones') + ' · ' + (bad ? tn(bad, '{n} needs attention', '{n} need attention') : tr('all connected')) : tr('None yet');
      let html = `<button class="dd ${open ? 'open' : ''} ${bad ? 'warn' : ''}" data-act="fl-toggle"><span class="ddt">${tr('Phones')}</span><span class="dds">${esc(sum)}</span><ha-icon icon="mdi:chevron-down"></ha-icon></button>`;
      if (!open) return html;
      const rows = list.map((m) => {
        const plat = m.platform === 'ios' ? 'iPhone' : m.platform === 'android' ? 'Android' : '';
        const seen = m.last ? ago(m.last.tst * 1000) : '';
        const kind = m.source_kind || 'owntracks', ot = kind === 'owntracks';
        const fmi = m.findmy || null;
        const st = (m.status === 'waiting_for_phone' && !ot ? tr(kind === 'findmy' ? 'Waiting for Find My' : 'Waiting for tracker') : (lbl[m.status] || m.status))
          + (ot && m.invite_pending && !m.connected ? ' · ' + tr('link sent') : '')
          + (fmi && fmi.backup_active ? ' · ' + tr('via Find My') : '')
          + (fmi && fmi.state === 'reauth' ? ' · ' + tr('Find My sign-in expired') : '');
        const again = this._confirm === 'fll:' + m.id;
        const del = this._confirm === 'fl:' + m.id;
        // A row opens by itself while one of its buttons is waiting for "Tap again".
        const ro = this._phoneOpen === m.id || again || del;
        return `<div class="ph ${ro ? 'open' : ''}">
          <button class="phr" data-act="fl-row" data-id="${esc(m.id)}"><span class="dot ${ok(m) ? 'ok' : 'bad'}"></span><span class="pn">${esc(m.name)}</span><span class="pw">${esc([st, seen].filter(Boolean).join(' · '))}</span><ha-icon icon="mdi:chevron-down"></ha-icon></button>
          ${ro ? `<div class="phx">${this._fmLine(m)}<div class="pw"><ha-icon icon="${SRC_ICON[kind] || SRC_ICON.other}" style="--mdc-icon-size:15px;vertical-align:-2px"></ha-icon> ${esc([SRC[kind] || SRC.other, ot ? plat : '', ot ? (m.encrypted ? '🔒 ' + tr('encrypted') : tr('not encrypted yet')) : tr('not encrypted')].filter(Boolean).join(' · '))}</div><div class="row">
            ${ot ? `<button class="btn small ghost" data-act="fl-link" data-id="${esc(m.id)}">${again ? tr('Tap again') : m.connected ? tr('New phone') : tr('Send link')}</button>` : ''}
            ${m.connected ? `<button class="btn small ghost" data-act="drv-open" data-id="${esc(m.id)}"><ha-icon icon="mdi:steering"></ha-icon>${tr('Driving')}</button>` : ''}
            <button class="btn small ghost" data-act="src-open" data-id="${esc(m.id)}">${tr('Change source')}</button>
            ${this._fmButtons(m)}
            <button class="btn small ghost danger" data-act="fl-del" data-id="${esc(m.id)}">${del ? tr('Tap again') : tr('Remove')}</button></div></div>` : ''}
        </div>`;
      }).join('');
      html += `<div class="ddb">${rows || `<div class="empty">${tr('No phones yet. Tap “Add person” to send someone a setup link.')}</div>`}
        <div class="row"><button class="btn small ghost" data-act="fl-add">${tr('+ Add person')}</button><button class="btn small ghost" data-act="acc-others"><ha-icon icon="mdi:account-lock-outline"></ha-icon>${tr('Permissions')}</button></div>
        <div class="hint">${tr('Tap a phone for New phone, Change source or Remove. Each person gets a one-time setup link for the free OwnTracks app (iPhone or Android). Links expire after 24 hours. “New phone” makes a fresh link and disconnects their old phone. Permissions covers wall displays and other logins.')}</div></div>`;
      return html;
    }

    _hiddenHtml() {
      const list = this._hiddenNow || [];
      if (!list.length) return '';
      const h = this._hass;
      return `<div class="sec">${tr('Hidden from the map')}</div>` + list.map((p) => {
        const name = (h.states[p] && h.states[p].attributes.friendly_name) || p;
        const btn = this._excluded(p) ? `<div class="pw">${tr("Hidden by this card's exclude setting")}</div>` : `<div class="pw">${tr('Hidden for everyone')}</div><button class="btn small ghost" data-act="unhide-person" data-id="${esc(p)}">${tr('Show')}</button>`;
        return `<div class="place"><ha-icon icon="mdi:eye-off-outline"></ha-icon><div class="pn">${esc(name)}</div>${btn}</div>`;
      }).join('');
    }

    /* ---------- permissions forms (admins only) ---------- */
    _permSummary(p) {
      const see = p.see === 'all' ? tr('Sees everyone') : tn(p.see.length, 'Sees {n} person + themselves', 'Sees {n} people + themselves');
      const hist = { all: tr('all trips'), own: tr('own trips only'), none: tr('no trips') }[p.history] || p.history;
      return `${see} · ${hist} · ${p.live ? tr('can follow live') : tr('no live')}`;
    }

    async _loadLogins() {
      const r = await this._hass.callWS({ type: 'family_locator/access/list' });
      this._logins = r.logins || [];
      return this._logins;
    }

    async _openAccess(uid, pid, back) {
      const f = { kind: 'access', uid, pid: pid || null, loading: true, back: back || null };
      this._form = f;
      this._showForm();
      try {
        const u = (await this._loadLogins()).find((x) => x.id === uid);
        if (!u) f.err = tr("That login doesn't exist any more.");
        else Object.assign(f, { name: u.name, admin: u.admin, seemode: u.perms.see === 'all' ? 'all' : 'some', see: u.perms.see === 'all' ? [] : u.perms.see.slice(), history: u.perms.history, live: !!u.perms.live });
      } catch (e) { f.err = tr("Couldn't load the permissions: {err}", { err: ((e && e.message) || e) }); }
      f.loading = false;
      if (this._form === f) this._showForm();
    }

    async _openAccList() {
      const f = { kind: 'acclist', loading: true, logins: [] };
      this._form = f;
      this._showForm();
      try { f.logins = await this._loadLogins(); } catch (e) { f.err = tr("Couldn't load the logins: {err}", { err: ((e && e.message) || e) }); }
      f.loading = false;
      if (this._form === f) this._showForm();
    }

    _accListHtml() {
      const f = this._form;
      const done = `<div class="row"><button class="btn ghost" data-act="cancel">${tr('Done')}</button></div>`;
      if (f.loading) return `<div class="form"><div class="fh">${tr('Other logins')}</div><div class="sub">${tr('Loading…')}</div></div>`;
      const rows = (f.logins || []).filter((u) => !u.phone && !u.admin).map((u) => `<div class="place"><ha-icon icon="mdi:tablet-dashboard"></ha-icon><div class="pn">${esc(u.name || tr('Unnamed login'))}</div><div class="pw">${esc(this._permSummary(u.perms))}</div>
          <button class="btn small ghost" data-act="acc-open" data-uid="${esc(u.id)}">${tr('Change')}</button></div>`).join('');
      return `<div class="form"><div class="fh">${tr('Other logins')}</div>
        <div class="sub">${tr("Logins without a phone, like a wall display, a kitchen tablet or a login for MQTT. They aren't on the map, and they see everything by default so a family screen just works. Tap Change to limit one. People with a phone are changed from their page: tap them, then Permissions.")}</div>
        ${f.err ? `<div class="msg">${esc(f.err)}</div>` : rows || `<div class="empty">${tr("No logins without a phone. Administrators always see everything, so they aren't listed.")}</div>`}
        ${done}</div>`;
    }

    _accessFormHtml() {
      const f = this._form, h = this._hass;
      const title = f.pid ? this._first(f.pid) : f.name || tr('this login');
      const cancel = `<button class="btn ghost" data-act="cancel">${f.admin || f.name == null ? tr('Done') : tr('Cancel')}</button>`;
      if (f.loading) return `<div class="form"><div class="fh">${tr('Permissions')}</div><div class="sub">${tr('Loading…')}</div></div>`;
      if (f.name == null) return `<div class="form"><div class="fh">${tr('Permissions')}</div><div class="msg">${esc(f.err || tr('Something went wrong.'))}</div><div class="row">${cancel}</div></div>`;
      if (f.admin) {
        return `<div class="form"><div class="fh">${tr('Permissions for {name}', { name: esc(title) })}</div>
          <div class="sub">${tr("{name}'s login is an administrator, so it can see and do everything. To limit it, turn off Administrator for that login in Settings → People first (or mark {name} as a kid).", { name: esc(title) })}</div>
          <div class="row">${cancel}</div></div>`;
      }
      const people = (this._everyone || []).filter((p) => !(h.states[p] && h.states[p].attributes.user_id === f.uid));
      const nm = (p) => (h.states[p] && h.states[p].attributes.friendly_name) || p;
      const hist = [['all', tr('Trips of everyone they can see')], ['own', tr('Only their own trips')], ['none', tr('No trip history')]];
      return `<div class="form">
        <div class="fh">${tr('Permissions for {name}', { name: esc(title) })}</div>
        <div class="sub">${tr('Home Assistant login: {name}. They can always see themselves. Only admins can change this.', { name: esc(f.name) })}</div>
        <label class="f">${tr('Who they can see on the map')}</label>
        <label class="chk"><input type="radio" name="seemode" value="all" ${f.seemode === 'all' ? 'checked' : ''}>${tr('Everyone')}</label>
        <label class="chk"><input type="radio" name="seemode" value="some" ${f.seemode === 'some' ? 'checked' : ''}>${tr('Only the people I pick')}</label>
        ${f.seemode === 'some' ? `<div class="picks">${people.map((p) => `<label class="chk"><input type="checkbox" name="seeid" value="${esc(p)}" ${f.see.includes(p) ? 'checked' : ''}>${esc(nm(p))}</label>`).join('') || `<div class="empty">${tr('Nobody else to pick yet.')}</div>`}</div>` : ''}
        <label class="f">${tr('Trip history')}</label>
        <select class="in" name="history">${hist.map(([v, l]) => `<option value="${v}" ${f.history === v ? 'selected' : ''}>${l}</option>`).join('')}</select>
        <label class="chk"><input type="checkbox" name="live" ${f.live ? 'checked' : ''}>${tr('Can follow people live')}</label>
        <div class="hint">${tr('Following someone live switches their phone to high-accuracy tracking for 15 minutes. Without this, {name} still sees where people are, just not the faster updates.', { name: esc(title) })}</div>
        <div class="hint">${tr("Family Locator blocks any trip history or live tracking that isn't allowed here. Home Assistant itself still lets every login see where people are right now (for example on its own Map and History pages), so this is right for a friend's kid or a guest, but it isn't a locked door.")}</div>
        ${f.err ? `<div class="msg">${esc(f.err)}</div>` : ''}
        <div class="row">${cancel}<button class="btn" data-act="acc-save">${f.saving ? tr('Saving…') : tr('Save')}</button></div>
      </div>`;
    }

    _flAddFormHtml() {
      const f = this._form, h = this._hass;
      const linked = new Set((this._fl || []).map((m) => m.person).filter(Boolean));
      const opts = Object.keys(h.states).filter((p) => p.startsWith('person.') && !linked.has(p)).sort();
      return `<div class="form">
        <div class="fh">${tr('Add a person')}</div>
        <label class="f">${tr('Name')}</label>
        <input class="in" name="name" placeholder="${esc(tr('e.g. Alex, Grandma'))}" value="${esc(f.name)}">
        <label class="f">${tr('Their Home Assistant profile (optional)')}</label>
        <select class="in" name="person"><option value="">${tr('None, just show their phone on the map')}</option>${opts.map((p) => `<option value="${esc(p)}" ${f.person === p ? 'selected' : ''}>${esc(h.states[p].attributes.friendly_name || p)}</option>`).join('')}</select>
        <div class="hint">${tr("Pick their profile if they already have one here. They don't need a Home Assistant account to be on the map.")}</div>
        ${this._srcPickerHtml(f)}
        <label class="chk"><input type="checkbox" name="kid" ${f.kid ? 'checked' : ''}>${tr('This is a kid')}</label>
        ${f.err ? `<div class="msg">${esc(f.err)}</div>` : ''}
        <div class="row"><button class="btn ghost" data-act="cancel">${tr('Cancel')}</button><button class="btn" data-act="fl-save">${f.saving ? tr('Adding…') : (f.src && f.src !== 'owntracks') ? tr('Add {name}', { name: esc(String(f.name || '').trim().split(' ')[0] || tr('person')) }) : tr('Create setup link')}</button></div>
      </div>`;
    }

    // The GPS trackers on a Home Assistant person that could locate them instead of OwnTracks.
    _personTrackers(pid) {
      const h = this._hass, st = h.states[pid];
      if (!st) return [];
      return (st.attributes.device_trackers || []).filter((t) => !t.startsWith('device_tracker.family_locator_') && h.states[t]
        && h.states[t].attributes.latitude != null && (h.states[t].attributes.source_type || 'gps') === 'gps')
        .map((t) => ({ id: t, kind: this._trackerKind(t), name: h.states[t].attributes.friendly_name || t }));
    }

    _trackerKind(t) {
      const e = this._hass.entities && this._hass.entities[t];
      const plat = (e && e.platform) || '';
      if (plat === 'google_maps' || t.startsWith('device_tracker.google_maps_')) return 'google';
      if (plat === 'mobile_app') return 'app';
      return 'other';
    }

    _srcPickerHtml(f) {
      const trk = f.person ? this._personTrackers(f.person) : [];
      const first = esc(String(f.name || '').trim().split(' ')[0] || tr('them'));
      const src = f.src || 'owntracks';
      const opts = [['owntracks', tr('OwnTracks app with a setup link (most private and accurate)')],
        ['findmy', tr('iPhone Find My: they sign in to Apple on their link (nothing to install)')],
        ...trk.map((t) => [t.id, `${SRC[t.kind]}: ${t.name}`])];
      return `<label class="f">${tr('How to find {name}', { name: first })}</label>
        <select class="in" name="src">${opts.map(([v, l]) => `<option value="${esc(v)}" ${src === v ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>
        ${src === 'owntracks' ? `<label class="chk"><input type="checkbox" name="fmbackup" ${f.fmbackup ? 'checked' : ''}>${tr('Also use Find My as a backup (iPhone)')}</label>
        <div class="hint">${tr("If OwnTracks gets closed, Find My keeps them on the map and they're reminded to open OwnTracks. They sign in to Apple themselves on their setup link; you never see their password.")}</div>` : ''}
        ${f.person && src !== 'findmy' && !trk.some((t) => t.kind === 'google') ? `<div class="hint">${tr('No Google Maps tracker on this profile yet.')} <a href="${GMAPS_GUIDE}" target="_blank" rel="noopener">${tr('How to add one')}</a>.</div>` : ''}`;
    }

    // Find My state on a person's phone row.
    _fmLine(m) {
      const f = m.findmy;
      if (!f) return '';
      if (!f.set) return `<div class="pw"><ha-icon icon="mdi:apple" style="--mdc-icon-size:15px;vertical-align:-2px"></ha-icon> ${tr('Find My: link sent, waiting for them to sign in')}</div>`;
      const role = f.only ? tr('Find My') : tr('Find My backup');
      const state = f.state === 'reauth' ? tr('Apple sign-in expired') : f.backup_active
        ? tr('in use since {time}', { time: f.ot_quiet_since ? new Date(f.ot_quiet_since * 1000).toLocaleTimeString(LOC(), { hour: 'numeric', minute: '2-digit' }) : '' })
        : f.only ? tr('ready') : tr('ready, OwnTracks is working');
      return `<div class="pw ${f.state === 'reauth' ? 'warnx' : ''}"><ha-icon icon="mdi:apple" style="--mdc-icon-size:15px;vertical-align:-2px"></ha-icon> ${esc(role)}: ${esc(f.device || 'iPhone')} · ${esc(state)}</div>`;
    }

    _fmButtons(m) {
      const f = m.findmy;
      const stop = this._confirm === 'fms:' + m.id;
      if (!f || !f.set) {
        if ((m.source_kind || 'owntracks') !== 'owntracks') return '';
        return `<button class="btn small ghost" data-act="fm-link" data-mode="backup" data-id="${esc(m.id)}">${f && f.link_pending ? tr('New Find My link') : tr('Add Find My backup')}</button>`;
      }
      return `${f.state === 'reauth' ? `<button class="btn small" data-act="fm-link" data-mode="${f.only ? 'only' : 'backup'}" data-id="${esc(m.id)}">${tr('Reconnect Find My')}</button>` : ''}
        <button class="btn small ghost danger" data-act="fm-stop" data-id="${esc(m.id)}">${stop ? tr('Tap again') : tr('Stop Find My')}</button>`;
    }

    _fmLinkHtml() {
      const f = this._form, first = f.name.split(' ')[0];
      const exp = new Date(f.expires * 1000).toLocaleString(LOC(), { weekday: 'short', hour: 'numeric', minute: '2-digit' });
      return `<div class="form">
        <div class="fh"><ha-icon icon="mdi:apple"></ha-icon> ${tr('Find My link for {name}', { name: esc(f.name) })}</div>
        <div class="sub">${tr("Send this to {name}'s iPhone. They open it and sign in to their own Apple Account; you never see their password. It works once and expires {when}.", { name: esc(first), when: esc(exp) })}</div>
        <input class="in" readonly value="${esc(f.url)}">
        ${f.copied ? `<div class="sub">${tr('Copied.')}</div>` : ''}
        <div class="row">${navigator.share ? `<button class="btn" data-act="fl-share">${tr('Share…')}</button>` : ''}<button class="btn ghost" data-act="fl-copy">${tr('Copy link')}</button></div>
        <div class="row"><button class="btn ghost" data-act="cancel">${tr('Done')}</button></div>
      </div>`;
    }

    _sourceFormHtml() {
      const f = this._form, first = esc(String(f.name).split(' ')[0]);
      let rows = `<div class="empty">${tr('Looking for trackers…')}</div>`;
      if (f.err) rows = `<div class="msg">${esc(f.err)}</div>`;
      else if (f.list) {
        rows = f.list.map((c) => {
          const cur = c.id === f.current;
          const note = cur ? tr('In use now') : c.in_use_by ? tr('Already locates someone else') : !c.ready ? (c.kind === 'owntracks' || c.kind === 'findmy' ? tr('Needs a setup link') : tr('No location yet')) : c.last ? tr('Last report {ago}', { ago: ago(c.last * 1000) }) : '';
          const off = !cur && (c.in_use_by || (!c.ready && c.kind !== 'owntracks' && c.kind !== 'findmy'));
          return `<button class="phr srcopt ${cur ? 'cur' : ''} ${off ? 'off' : ''}" data-act="${off || cur ? 'noop' : 'src-pick'}" data-id="${esc(c.id)}">
            <ha-icon icon="${SRC_ICON[c.kind] || SRC_ICON.other}"></ha-icon><span class="pn">${esc(c.kind === 'owntracks' ? 'OwnTracks' : SRC[c.kind] || SRC.other)}<br><span class="dim" style="font-weight:400;font-size:12px">${esc(c.kind === 'owntracks' ? (c.encrypted ? tr('Encrypted · crash check') : '') : c.name)}</span></span>
            <span class="pw">${esc(note)}</span>${cur ? '<ha-icon icon="mdi:check"></ha-icon>' : ''}</button>`;
        }).join('');
        if (!f.list.some((c) => c.kind === 'google')) rows += `<div class="hint">${tr('No Google Maps tracker for {name} yet.', { name: first })} <a href="${GMAPS_GUIDE}" target="_blank" rel="noopener">${tr('How to set one up')}</a>.</div>`;
      }
      return `<div class="form">
        <div class="fh">${tr('Change source for {name}', { name: first })}</div>
        <div class="sub">${tr("Where {name}'s location comes from. Trips so far are kept whichever you pick.", { name: first })}</div>
        <div class="ddb">${rows}</div>
        <div class="row"><button class="btn ghost" data-act="cancel">${tr('Cancel')}</button></div>
      </div>`;
    }

    // Shown before anyone is moved off OwnTracks: what they lose, in plain words.
    _srcWarnHtml() {
      const f = this._form, first = esc(String(f.name).split(' ')[0]), kind = f.kind2;
      const item = (icon, color, b, x) => `<div class="wi"><ha-icon icon="${icon}" style="color:${color}"></ha-icon><span><b>${tr(b)}</b> ${tr(x, { name: first })}</span></div>`;
      const red = '#ff6b6b', amber = '#ffb020';
      const items = kind === 'findmy' ? [
        item('mdi:lock-open-variant-outline', amber, 'Not end-to-end encrypted.', "{name}'s location comes from Apple's Find My. They sign in to their own Apple Account on their link, and your Home Assistant keeps Apple's session (never their password)."),
        item('mdi:map-marker-off-outline', amber, 'Less exact.', 'Find My is checked about once a minute while they move and every few minutes otherwise, so trips are rougher and following live is slower.'),
        item('mdi:car-emergency', amber, 'No crash check.', 'Find My doesn\'t report often enough for it to work.'),
        item('mdi:connection', amber, 'Apple can end the session.', '{name} then signs in again from a new link; you get a reminder.'),
      ] : kind === 'google' ? [
        item('mdi:lock-open-variant-outline', red, 'Not encrypted.', "Google sees {name}'s location before your Home Assistant does."),
        item('mdi:map-marker-off-outline', amber, 'Less accurate.', 'No speed, rougher trips, and arrive/leave alerts can go off by mistake.'),
        item('mdi:car-emergency', amber, 'No crash check.', 'Google doesn\'t report often enough for it to work.'),
        item('mdi:connection', amber, 'Can stop without warning.', 'Google can sign Home Assistant out, and {name} shows "No signal" until it\'s set up again.'),
      ] : kind === 'app' ? [
        item('mdi:lock-open-variant-outline', amber, 'Not end-to-end encrypted.', 'The Home Assistant app sends locations straight to your Home Assistant over a secure connection, but they aren\'t locked on the phone the way OwnTracks does it.'),
        item('mdi:map-marker-off-outline', amber, 'Less often.', 'The app reports when it decides to, so trips are rougher and following live is slower.'),
        item('mdi:car-emergency', amber, 'No crash check.', 'It needs OwnTracks\' frequent reports.'),
      ] : [
        item('mdi:lock-open-variant-outline', red, 'Not encrypted by Family Locator.', 'How private it is depends on that tracker.'),
        item('mdi:map-marker-off-outline', amber, 'Accuracy varies.', 'How often it reports and how exact it is depend on that tracker.'),
        item('mdi:car-emergency', amber, 'No crash check.', 'It needs OwnTracks\' frequent reports.'),
      ];
      return `<div class="form warn">
        <div class="fh"><ha-icon icon="mdi:alert-outline" style="color:${amber}"></ha-icon> ${tr(f.mode === 'add' ? 'Add {name} with {source}?' : 'Switch {name} to {source}?', { name: first, source: esc(SRC[kind] || SRC.other) })}</div>
        <div class="sub">${tr("{name}'s location will come from {source} instead of OwnTracks. Here's what changes:", { name: first, source: esc(SRC[kind] || SRC.other) })}</div>
        ${items.join('')}
        <div class="sub">${f.mode === 'add' ? '' : tr('Trips so far are kept.') + ' '}${tr('You can switch to OwnTracks anytime.')}</div>
        ${f.err ? `<div class="msg">${esc(f.err)}</div>` : ''}
        <div class="row"><button class="btn" data-act="cancel">${f.mode === 'add' ? tr('Use OwnTracks') : tr('Keep OwnTracks')}</button><button class="btn ghost" data-act="src-confirm">${f.saving ? tr('Saving…') : tr(f.mode === 'add' ? 'Add with {source}' : 'Switch to {source}', { source: esc(SRC[kind] || SRC.other) })}</button></div>
      </div>`;
    }

    _flLinkHtml() {
      const f = this._form, first = f.name.split(' ')[0];
      const exp = new Date(f.expires * 1000).toLocaleString(LOC(), { weekday: 'short', hour: 'numeric', minute: '2-digit' });
      return `<div class="form">
        <div class="fh">${tr('Setup link for {name}', { name: esc(f.name) })}</div>
        <div class="sub">${tr("Send this to {name}'s phone. They open it, install OwnTracks, and tap Connect. It works once and expires {when}.", { name: esc(first), when: esc(exp) })}</div>
        <input class="in" readonly value="${esc(f.url)}">
        ${f.copied ? `<div class="sub">${tr('Copied.')}</div>` : ''}
        <div class="row">${navigator.share ? `<button class="btn" data-act="fl-share">${tr('Share…')}</button>` : ''}<button class="btn ghost" data-act="fl-copy">${tr('Copy link')}</button></div>
        <div class="row"><button class="btn ghost" data-act="cancel">${tr('Done')}</button></div>
      </div>`;
    }

    _placesHtml() {
      const h = this._hass;
      const zones = Object.keys(h.states).filter((id) => id.startsWith('zone.')).sort((a, b) => (a === 'zone.home' ? -1 : b === 'zone.home' ? 1 : a.localeCompare(b)));
      return zones.map((z) => {
        const a = h.states[z].attributes;
        const who = (a.persons || []).filter((p) => this._persons.includes(p)).map((p) => String((h.states[p] && h.states[p].attributes.friendly_name) || p).split(' ')[0]);
        const del = this._isAdmin() && z !== 'zone.home' ? `<button class="btn small ghost danger" data-act="place-del" data-id="${esc(z)}">${this._confirm === z ? tr('Tap again') : tr('Remove')}</button>` : '';
        return `<div class="place"><ha-icon icon="${esc(a.icon || 'mdi:map-marker')}"></ha-icon><div class="pn">${esc(z === 'zone.home' ? tr('Home') : a.friendly_name || z)}</div><div class="pw">${who.length ? esc(who.join(', ')) : `<span class="dim">${tr('Nobody')}</span>`}</div>${del}</div>`;
      }).join('') + `<div class="hint">${tr('Tap a person (or their pin on the map) to jump to where they are and follow them live. Tap one of their trips to see it on the map.')}</div>`;
    }

    _tripsHtml() {
      const h = this._hass, pid = this._person, a = h.states[pid].attributes;
      const rec = this._hist[pid];
      const trips = rec && rec.trips ? rec.trips : [];
      const total = trips.reduce((x, t) => x + t.dist, 0);
      const range = tr({ 24: 'last 24 hours', 72: 'last 3 days', 168: 'last 7 days' }[this._hours] || 'selected time');
      const first = String(a.friendly_name || pid).split(' ')[0];
      let html = `<button class="allback"><ha-icon icon="mdi:chevron-left"></ha-icon>${tr('Everyone')}</button>
        <div class="tphead">${this._avatar(pid, true)}<div><div class="nm">${tr("{name}'s trips", { name: esc(first) })}</div><div class="sub">${tn(trips.length, '{n} trip', '{n} trips')} · ${dist(total)} · ${range}</div></div></div>`
        + (this._flMemberOf(pid) && this._canHist(pid) ? `<div class="row"><button class="btn small" data-act="drv-open" data-id="${esc(this._flMemberOf(pid))}" data-back="${esc(pid)}"><ha-icon icon="mdi:steering"></ha-icon>${tr('Driving report')}</button></div>` : '')
        + (this._isAdmin() ? `<div class="row acts"><button class="btn small ghost" data-act="new-alert" data-for="${esc(pid)}">${tr('+ New alert for {name}', { name: esc(first) })}</button>${a.user_id && a.user_id !== this._hass.user.id ? `<button class="btn small ghost" data-act="kid-toggle" data-id="${esc(pid)}">${this._isKidPerson(pid) ? tr('Kid ✓ (tap to undo)') : tr('Mark as kid')}</button><button class="btn small ghost" data-act="acc-open" data-uid="${esc(a.user_id)}" data-pid="${esc(pid)}"><ha-icon icon="mdi:account-lock-outline"></ha-icon>${tr('Permissions')}</button>` : ''}${!this._isOwn(pid) && this._flOk ? `<button class="btn small ghost" data-act="hide-person" data-id="${esc(pid)}"><ha-icon icon="mdi:eye-off-outline"></ha-icon>${this._confirm === 'hide:' + pid ? tr('Tap again to hide') : tr('Hide from map')}</button>` : ''}</div>` : '');
      if (!this._canHist(pid)) return html + `<div class="empty">${tr('Trip history for {name} is turned off for your login. An admin can change this under Permissions.', { name: esc(first) })}</div>`;
      if (!this._trk(pid)) return html + `<div class="empty">${tr("No phone is sharing {name}'s location, so there are no trips yet.", { name: esc(first) })}${this._isAdmin() ? ' ' + tr("Send them a setup link from the Phones section, or if this isn't someone you track, tap Hide from map.") : ''}</div>`;
      if (!rec || (!rec.ok && !rec.err)) return html + `<div class="empty">${tr('Loading trips…')}</div>`;
      if (!rec.ok && rec.err) return html + `<div class="empty">${tr("Couldn't load the location history: {err}", { err: esc(rec.err) })}</div>`;
      if (!trips.length) return html + `<div class="empty">${tr('No trips in the {range}. Trips show up here once the phone has shared its location while driving or walking somewhere.', { range })}</div>`;
      let day = '';
      for (const t of trips) {
        const dl = dayLabel(t.t0);
        if (dl !== day) { day = dl; html += `<div class="sec">${esc(dl)}</div>`; }
        const from = t.partial ? tr('Earlier') : this._place(t.from, t.t0, rec.geo);
        const to = t.live ? this._moveLabel(pid, t) : this._place(t.to, t.t1, rec.geo);
        html += `<button class="trip ${t.live ? 'live' : ''} ${this._trip === t.t0 || (this._followTrail && t.live) ? 'sel' : ''}" data-trip="${t.t0}">
          <div class="tt"><span>${fmtTime(t.t0)} – ${t.live ? tr('now') : fmtTime(t.t1)}</span>${t.live ? `<span class="lv">● ${tr('Live')}</span>` : ''}</div>
          <div class="route"><span>${esc(from)}</span><ha-icon icon="mdi:arrow-right"></ha-icon><span>${esc(to)}</span></div>
          <div class="chips">${t.live ? `<span class="chip follow-go"><ha-icon icon="mdi:crosshairs-gps"></ha-icon>${tr('Tap to see the route so far')}</span>` : ''}<span class="chip"><ha-icon icon="mdi:map-marker-distance"></ha-icon>${dist(t.dist)}</span><span class="chip"><ha-icon icon="mdi:timer-outline"></ha-icon>${fmtDur(t.t1 - t.t0)}</span>${t.avgMph >= 2 ? `<span class="chip"><ha-icon icon="mdi:speedometer"></ha-icon>${tr('avg {speed}', { speed: spd(t.avgMph) + ' ' + spdU() })}</span>` : ''}${t.maxMph >= 5 && spd(t.maxMph) > spd(t.avgMph) ? `<span class="chip"><ha-icon icon="mdi:speedometer-medium"></ha-icon>${tr('top {unit}', { unit: spd(t.maxMph) + ' ' + spdU() })}</span>` : ''}${t.pts.some((p) => p.bf) ? `<span class="chip dim"><ha-icon icon="mdi:signal-off"></ha-icon>${tr('Filled in after no signal')}</span>` : ''}</div>
        </button>`;
      }
      return html;
    }

    /* ---------- driving report (family_locator/driving_report, scored by driving.py) ---------- */
    _openDriving(mid, backPid) {
      this._panel = 'driving';
      this._drv = { mid, back: backPid, w: 3, k: 'drives', r: null, err: null };
      this._trip = null;
      this._follow = false;
      this._hass.callWS({ type: 'family_locator/driving_report', member: mid, weeks: 4 })
        .then((r) => { if (this._drv && this._drv.mid === mid) { this._drv.r = r; this._drv.w = r.weeks.length - 1; } })
        .catch((e) => { if (this._drv) this._drv.err = (e && e.message) || 'error'; })
        .finally(() => { this._sig = ''; this._update(); });
      this._refresh(false);
    }

    _drivingHtml() {
      const d = this._drv, m = (this._fl || []).find((x) => x.id === d.mid);
      const name = m ? String(m.name).split(' ')[0] : d.mid;
      let html = `<button class="allback" data-act="drv-back"><ha-icon icon="mdi:chevron-left"></ha-icon>Back</button>`;
      if (d.err) return html + `<div class="empty">Couldn't load the driving report: ${esc(d.err)}</div>`;
      if (!d.r) return html + `<div class="empty">Working out ${esc(name)}'s driving…</div>`;
      const weeks = d.r.weeks, wk = weeks[d.w], prev = weeks[d.w - 1], T = wk.totals;
      const wkLabel = (w, i) => {
        if (i === weeks.length - 1) return 'This week';
        if (i === weeks.length - 2) return 'Last week';
        const f = (s) => new Date(s * 1000).toLocaleDateString([], { month: 'numeric', day: 'numeric' });
        return f(w.start) + '–' + f(w.end - 86400);
      };
      const since = new Date(wk.start * 1000).toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric' });
      html += `<div class="tphead"><div class="av sm">${esc(name.slice(0, 1))}</div><div><div class="nm">${esc(name)}'s driving</div>
        <div class="sub">${T.miles.toFixed(1)} mi · Top speed ${T.top_mph} mph</div></div></div>
        <div class="dweek"><button class="btn small ghost" data-act="drv-week" data-d="-1" ${d.w === 0 ? 'disabled' : ''}><ha-icon icon="mdi:chevron-left"></ha-icon></button>
          <div><b>${esc(wkLabel(wk, d.w))}</b><div class="sub">${d.w === weeks.length - 1 ? 'Since ' + esc(since) : esc(since) + ' week'}</div></div>
          <button class="btn small ghost" data-act="drv-week" data-d="1" ${d.w === weeks.length - 1 ? 'disabled' : ''}><ha-icon icon="mdi:chevron-right"></ha-icon></button></div>`;
      const tiles = [['drives', 'All drives', 'mdi:steering'], ['speeding', 'Speeding', 'mdi:speedometer'], ['hard_brake', 'Hard braking', 'mdi:car-brake-alert'], ['rapid_accel', 'Rapid accel', 'mdi:rocket-launch']];
      html += '<div class="dtiles">' + tiles.map(([k, lbl, ic]) => {
        const v = T[k], pv = prev ? prev.totals[k] : null;
        const tr = pv == null || pv === v ? '' : `<i class="${v > pv ? 'up' : 'down'}">${v > pv ? '▲' : '▼'}</i>`;
        return `<button class="dtile ${d.k === k ? 'on' : ''}" data-act="drv-metric" data-k="${k}"><ha-icon icon="${ic}"></ha-icon><b>${v}${tr}</b><span>${lbl}</span></button>`;
      }).join('') + '</div>';
      const kname = { drives: '# of drives', speeding: 'Speeding events', hard_brake: 'Hard braking events', rapid_accel: 'Rapid acceleration events' }[d.k];
      const max = Math.max(1, ...weeks.map((w) => w.totals[d.k]));
      html += `<div class="sec">${kname}</div><div class="dchart">` + weeks.map((w, i) =>
        `<button class="dbar ${i === d.w ? 'on' : ''}" data-act="drv-week" data-d="${i - d.w}"><b>${w.totals[d.k]}</b><div style="height:${Math.round((w.totals[d.k] / max) * 70) + 3}px"></div><span>${esc(wkLabel(w, i))}</span></button>`
      ).join('') + '</div>';
      html += `<div class="hint">Speeding = ${d.r.speeding_mph} mph or faster for 10+ seconds. Braking and acceleration come from the phone's GPS speed, so they're most complete on drives tracked live. Life360's “distracted driving” needs phone-use data OwnTracks doesn't have.</div>`;
      if (!wk.drives.length) return html + '<div class="empty">No drives this week.</div>';
      let day = '', lookups = 0;
      const place = (named, pt) => {
        if (named) return named;
        const g = geoCached(this._external, pt.lat, pt.lon);
        if (g) return g.name || g.road || g.short || g.addr;
        if (g === undefined && lookups++ < 3) reverseGeo(pt.lat, pt.lon, this._external).then((v) => { if (v) { this._sig = ''; this._update(); } });
        return 'Somewhere';
      };
      const badge = { speeding: ['mdi:speedometer', 'speeding'], hard_brake: ['mdi:car-brake-alert', 'hard brake'], rapid_accel: ['mdi:rocket-launch', 'rapid accel'] };
      for (const dr of [...wk.drives].reverse()) {
        const dl = dayLabel(dr.t0 * 1000);
        if (dl !== day) { day = dl; html += `<div class="sec">${esc(dl)}</div>`; }
        const ev = Object.entries(dr.events || {}).filter(([, n]) => n).map(([k, n]) => `<span class="chip bad"><ha-icon icon="${badge[k][0]}"></ha-icon>${n} ${badge[k][1]}</span>`).join('');
        const peak = wk.events.filter((e) => e.kind === 'speeding' && e.tst >= dr.t0 - 30 && e.tst <= dr.t1 + 5).map((e) => e.peak_mph);
        html += `<div class="trip"><div class="tt"><span>${fmtTime(dr.t0 * 1000)} – ${fmtTime(dr.t1 * 1000)}</span></div>
          <div class="route"><span>${esc(place(dr.from_place, dr.from))}</span><ha-icon icon="mdi:arrow-right"></ha-icon><span>${esc(place(dr.to_place, dr.to))}</span></div>
          <div class="chips"><span class="chip"><ha-icon icon="mdi:map-marker-distance"></ha-icon>${dr.miles.toFixed(1)} mi</span><span class="chip"><ha-icon icon="mdi:timer-outline"></ha-icon>${fmtDur(dr.minutes * 60e3)}</span><span class="chip ${peak.length ? 'bad' : ''}"><ha-icon icon="mdi:speedometer"></ha-icon>top ${dr.top_mph} mph</span>${ev}</div></div>`;
      }
      return html;
    }

    _renderFollow(tc) {
      const h = this._hass, pid = this._person, s = h.states[pid], a = s.attributes;
      const close = `<button class="tclose" title="${esc(tr('Stop following'))}"><ha-icon icon="mdi:close"></ha-icon></button>`;
      if (a.latitude == null) { tc.innerHTML = close + `<div class="sub">${tr('Waiting for this phone to share its location…')}</div>`; tc.classList.add('show'); return; }
      const trk = this._trk(pid);
      const st = (trk && h.states[trk]) || s;
      let mph = null;
      const sms = speedMs(h, trk || pid);
      if (sms != null) mph = sms * 2.23694;
      const fresh = Date.now() - new Date(seenAt(st)).getTime() < 5 * 60e3;
      const moving = fresh && mph != null && mph >= 1.5;
      const rec = this._hist[pid];
      const live = rec && rec.trips ? rec.trips.find((t) => t.live) : null;
      let modeK = moving ? (mph >= 10 ? 'drive' : 'walk') : 'stop';
      if (moving && live) modeK = this._moveKind(pid, live);
      const mode = tr({ drive: 'Driving', walk: 'Walking', stop: 'Stopped', drive_stopped: 'Driving (stopped)' }[modeK]);
      const icon = modeK.startsWith('drive') ? 'mdi:car' : modeK === 'walk' ? 'mdi:walk' : 'mdi:map-marker';
      const lat = +a.latitude, lon = +a.longitude;
      const zone = s.state !== 'not_home' && s.state !== 'unknown' ? placeName(s.state) : null;
      const g = geoCached(this._external, lat, lon);
      const last = this._fgLast;
      const farFromLast = !last || miles(lat, lon, last.lat, last.lon) > 0.2;
      if (g === undefined && (!moving || (farFromLast && (!last || Date.now() - last.at > 30000)))) {
        this._fgLast = { lat, lon, at: Date.now(), label: last ? last.label : null };
        reverseGeo(lat, lon, this._external).then((v) => {
          if (!v) return;
          if (this._fgLast) this._fgLast.label = v;
          this._sig = '';
          this._update();
        });
      } else if (g) {
        this._fgLast = { lat, lon, at: Date.now(), label: g };
      }
      const lbl = g || (this._fgLast && this._fgLast.label);
      let where;
      if (zone) where = `<b>${esc(zone)}</b>${lbl && lbl.addr ? `<div class="sub">${esc(lbl.addr)}</div>` : ''}`;
      else if (lbl && moving) where = tr('Near {place}', { place: esc(lbl.road || lbl.addr || lbl.short) });
      else if (lbl && lbl.name) where = `<b>${esc(lbl.name)}</b><div class="sub">${esc(lbl.addr)}</div>`;
      else if (lbl) where = `<b>${esc(lbl.addr || lbl.short)}</b>`;
      else where = tr('Looking up address…');
      tc.innerHTML = `${close}<div class="follow">
          <div class="spd"><b>${moving ? spd(mph) : 0}</b><span>${spdU()}</span></div>
          <div class="fi"><div class="mode ${moving ? '' : 'stopped'}"><ha-icon icon="${icon}"></ha-icon>${esc(mode)}</div>
          <div class="where">${where}</div>
          <div class="sub">${FL_STATUS[st.attributes.status] ? esc(FL_STATUS[st.attributes.status]) + ' · ' + tr('last seen {ago}', { ago: ago(seenAt(st)) }) : tr('Updated {ago}', { ago: ago(seenAt(st)) })}</div></div>
        </div>`;
      tc.classList.add('show');
    }

    _moveLabel(pid, t, noStopped) {
      const k = this._moveKind(pid, t);
      return tr({ drive: 'Driving', walk: 'Walking', drive_stopped: noStopped ? 'Driving' : 'Driving (stopped)' }[k]);
    }

    _moveKind(pid, t) {
      const trk = this._trk(pid);
      const st = trk ? this._hass.states[trk] : null;
      let mph = null;
      const sms = st ? speedMs(this._hass, trk) : null;
      if (sms != null && Date.now() - new Date(seenAt(st)).getTime() < 5 * 60e3) mph = sms * 2.23694;
      const drivingTrip = t.maxMph >= 15;
      if (mph != null && mph >= 10) return 'drive';
      if (mph != null && mph >= 1.5) return drivingTrip ? 'drive' : 'walk';
      if (drivingTrip) return mph != null ? 'drive_stopped' : 'drive';
      return 'walk';
    }

    _renderTripCard() {
      const tc = this._root.querySelector('.tripcard');
      if (this._follow && this._person) { this._renderFollow(tc); return; }
      const t = this._selTrip();
      if (!t) { tc.classList.remove('show'); tc.innerHTML = ''; return; }
      const rec = this._hist[this._person];
      const from = t.partial ? tr('Earlier') : this._place(t.from, t.t0, rec.geo);
      const to = t.live ? this._moveLabel(this._person, t) : this._place(t.to, t.t1, rec.geo);
      tc.innerHTML = `<button class="tclose" title="${esc(tr('Close trip'))}"><ha-icon icon="mdi:close"></ha-icon></button>
        <div class="route big"><span class="dot a"></span><span>${esc(from)}</span><ha-icon icon="mdi:arrow-right"></ha-icon><span class="dot b"></span><span>${esc(to)}</span></div>
        <div class="sub">${esc(dayLabel(t.t0))} · ${fmtTime(t.t0)} – ${t.live ? tr('now') : fmtTime(t.t1)}</div>
        <div class="stats"><div><b>${distNum(t.dist).toFixed(1)}</b><span>${U.metric ? 'km' : tr('miles')}</span></div><div><b>${fmtDur(t.t1 - t.t0)}</b><span>${tr('time')}</span></div><div><b>${spd(t.avgMph)}</b><span>${tr('avg {unit}', { unit: spdU() })}</span></div><div><b>${t.maxMph ? spd(t.maxMph) : '–'}</b><span>${tr('top {unit}', { unit: spdU() })}</span></div></div>`;
      tc.classList.add('show');
    }
  }

  if (!customElements.get('people-map-card')) customElements.define('people-map-card', PeopleMapCard);
  window.customCards = window.customCards || [];
  window.customCards.push(
    { type: 'people-map-card', name: 'Family Locator', description: 'Private family locator: live map, trips, alerts, crash check and phone setup links' }
  );
})();
