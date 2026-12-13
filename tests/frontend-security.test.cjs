const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

// Evaluate the shipped card with a minimal browser surface. Expose functions only in this test VM.
function loadCard() {
  const stored = { 'fl.snap.old': 'sensitive route', 'fl.geo.old': 'home address', 'familyLocator.mode': 'map' };
  const writes = [], requests = [];
  let Card;
  const source = fs.readFileSync('custom_components/family_locator/frontend/family-locator.js', 'utf8')
    .replace("  if (!customElements.get('people-map-card'))", "  globalThis.audit = { buildStyle, snapTrip, driveHome, reverseGeo, snapSave, geoCached, snapMem, geoMem, setExternal: (v) => { externalServices = v; } };\n  if (!customElements.get('people-map-card'))");
  const context = {
    HTMLElement: class {}, window: {},
    customElements: { get: () => undefined, define: (_, value) => { Card = value; } },
    localStorage: {
      ...stored,
      getItem: (key) => stored[key],
      removeItem: (key) => { delete stored[key]; },
      setItem: (key, value) => { writes.push(key); stored[key] = value; },
    },
    fetch: async (url) => { requests.push(url); throw new Error('Unexpected request'); },
    setTimeout, clearTimeout, console,
  };
  vm.runInNewContext(source, context);
  return { ...context.audit, Card, stored, writes, requests };
}

test('legacy location caches are purged, ordinary UI preference remains', () => {
  const c = loadCard();
  assert.equal(c.stored['fl.snap.old'], undefined);
  assert.equal(c.stored['fl.geo.old'], undefined);
  assert.equal(c.stored['familyLocator.mode'], 'map');
});

test('default mode has no external map sources or coordinate requests', async () => {
  const c = loadCard();
  assert.equal(Object.keys(c.buildStyle().sources).length, 0);
  assert.equal(await c.snapTrip({}), null);
  assert.equal(await c.reverseGeo(46, 14), null);
  await assert.rejects(c.driveHome(46, 14, 45, 13), /disabled/);
  assert.equal(c.requests.length, 0);
});

test('route cache stays in memory', () => {
  const c = loadCard();
  c.snapSave('test', { coords: [[14, 46]] });
  assert.equal(c.snapMem.get('test').coords[0][0], 14);
  assert.equal(c.writes.length, 0);
});

test('map sources require an explicit server grant', () => {
  const c = loadCard();
  c.setExternal(true);
  assert.ok(c.buildStyle().sources.sat);
  c.setExternal(false);
  assert.equal(Object.keys(c.buildStyle().sources).length, 0);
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
