const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

// Evaluate the shipped card with a minimal browser surface. Expose functions only in this test VM.
function loadCard(fetchImpl) {
  const stored = { 'fl.snap.old': 'sensitive route', 'fl.geo.old': 'home address', 'familyLocator.mode': 'map' };
  const writes = [], requests = [];
  let Card;
  const source = fs.readFileSync('custom_components/family_locator/frontend/family-locator.js', 'utf8')
    .replace("  if (!customElements.get('people-map-card'))", "  globalThis.audit = { newExternalState, setExternalState, buildStyle, snapTrip, driveHome, reverseGeo, snapSave, geoCached };\n  if (!customElements.get('people-map-card'))");
  const context = {
    HTMLElement: class {}, window: {},
    customElements: { get: () => undefined, define: (_, value) => { Card = value; } },
    localStorage: {
      ...stored,
      getItem: (key) => stored[key],
      removeItem: (key) => { delete stored[key]; },
      setItem: (key, value) => { writes.push(key); stored[key] = value; },
    },
    fetch: async (url, options) => {
      requests.push({ url, signal: options && options.signal });
      if (fetchImpl) return fetchImpl(url, options);
      throw new Error('Unexpected request');
    },
    AbortController,
    setTimeout, clearTimeout, console,
  };
  vm.runInNewContext(source, context);
  return { ...context.audit, Card, state: context.audit.newExternalState(), stored, writes, requests };
}

test('legacy location caches are purged, ordinary UI preference remains', () => {
  const c = loadCard();
  assert.equal(c.stored['fl.snap.old'], undefined);
  assert.equal(c.stored['fl.geo.old'], undefined);
  assert.equal(c.stored['familyLocator.mode'], 'map');
});

test('default mode has no external map sources or coordinate requests', async () => {
  const c = loadCard();
  assert.equal(Object.keys(c.buildStyle(c.state).sources).length, 0);
  assert.equal(await c.snapTrip({}, c.state), null);
  assert.equal(await c.reverseGeo(46, 14, c.state), null);
  await assert.rejects(c.driveHome(46, 14, 45, 13, c.state), /disabled/);
  assert.equal(c.requests.length, 0);
});

test('route cache stays in memory', () => {
  const c = loadCard();
  c.snapSave(c.state, 'test', { coords: [[14, 46]] });
  assert.equal(c.state.snapMem.get('test').coords[0][0], 14);
  assert.equal(c.writes.length, 0);
});

test('map sources require an explicit server grant', () => {
  const c = loadCard();
  const second = c.newExternalState();
  c.setExternalState(c.state, true);
  assert.ok(c.buildStyle(c.state).sources.sat);
  assert.equal(Object.keys(c.buildStyle(second).sources).length, 0);
  c.setExternalState(c.state, false);
  assert.equal(Object.keys(c.buildStyle(c.state).sources).length, 0);
});

test('permission changes abort external requests and discard stale results', async () => {
  let release, signal;
  const c = loadCard((_url, options) => {
    signal = options.signal;
    return new Promise((resolve) => { release = resolve; });
  });
  c.setExternalState(c.state, true);
  const pending = c.reverseGeo(46, 14, c.state);
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.ok(signal);
  c.setExternalState(c.state, false);
  assert.equal(signal.aborted, true);
  release({ ok: true, json: async () => ({ address: { road: 'Private Street' } }) });
  assert.equal(await pending, null);
  assert.equal(c.geoCached(c.state, 46, 14), undefined);
  assert.equal(c.requests.length, 1);
});

test('late lookup cleanup cannot erase a newer request for the same location', async () => {
  const pending = [];
  const c = loadCard((_url, options) => new Promise((resolve) => pending.push({ resolve, signal: options.signal })));
  c.setExternalState(c.state, true);
  const first = c.reverseGeo(46, 14, c.state);
  await new Promise((resolve) => setTimeout(resolve, 0));
  c.setExternalState(c.state, false);
  c.setExternalState(c.state, true);
  const second = c.reverseGeo(46, 14, c.state);
  await new Promise((resolve) => setTimeout(resolve, 0));
  assert.equal(pending.length, 2);

  pending[0].resolve({ ok: true, json: async () => ({ address: { road: 'Old Street' } }) });
  assert.equal(await first, null);
  assert.equal(c.reverseGeo(46, 14, c.state), second);
  assert.equal(pending.length, 2);

  pending[1].resolve({ ok: true, json: async () => ({ address: { road: 'Current Street' } }) });
  const result = await second;
  assert.equal(result.addr, 'Current Street');
  assert.equal(result.road, 'Current Street');
});

test('integration permissions fail closed while unavailable', () => {
  const c = loadCard();
  const card = new c.Card();
  card.setConfig({});
  card._hass = { user: { id: 'guest', is_admin: false }, states: {}, config: { components: ['family_locator'] } };
  assert.equal(card._canSee('person.other'), false);
  assert.equal(card._canHist('person.other'), false);
  assert.equal(card._canLive('person.other'), false);
});
