import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import ts from 'typescript';
import { restoreAirDrag } from '../src/lib/air-drag.ts';
import { hasCadLoftProfile, restoreContactFidelity, restoreInternalRingContactFilter } from '../src/lib/contact-fidelity.ts';
import { AS3047_PAIR, ROLES } from '../src/types.ts';

const source = readFileSync(new URL('../src/App.tsx', import.meta.url), 'utf8');
const ast = ts.createSourceFile('App.tsx', source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
const topNames = new Set(['finite', 'clamp', 'clone', 'STORAGE_VERSION', 'DEFAULT_ARENA', 'isWithdrawnPart', 'hasWithdrawnSelections', 'ringReplacement', 'ringMigrationNotice', 'migrateWithdrawnContactSettings', 'restoreConfig', 'normalizeContactParameters', 'restoreArena', 'restoreLaunches', 'storedArena']);
const pick = (nodes, names) => nodes.filter(node => ts.isFunctionDeclaration(node) ? names.has(node.name?.text) :
  ts.isVariableStatement(node) && node.declarationList.declarations.some(decl => names.has(decl.name.getText(ast))));
const app = ast.statements.find(node => ts.isFunctionDeclaration(node) && node.name?.text === 'App');
const declarations = [...pick(ast.statements, topNames), ...pick(app.body.statements, new Set(['exportConfig', 'openConfiguration']))].map(node => node.getText(ast)).join('\n');
const executable = ts.transpileModule(declarations + '\nglobalThis.handlers = { exportConfig, openConfiguration, storedArena, restoreConfig, migrateWithdrawnContactSettings };', {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None },
}).outputText;
const arena = { radius: .33, bowlDepth: .025, wallHeight: .12, surface: 'bowl', friction: .1, collisionFriction: .18, torsionalFriction: .00003, rollingFriction: .00001, restitution: .6, spinDrag: .035 };
const parts = ROLES.filter(role => role.id !== 'weight').map(({ id }) => ({ id: `${id}-test`, role: id, defaultTransform: { position: [0, 0, 0], rotation: [0, 0, 0] } }));
const config = { name: '测试装配', selections: { ...Object.fromEntries(parts.map(part => [part.role, part.id])), weight: '' },
  transforms: { ...Object.fromEntries(parts.map(part => [part.role, structuredClone(part.defaultTransform)])), weight: structuredClone(parts.find(part => part.role === 'ring').defaultTransform) },
  visible: Object.fromEntries(ROLES.map(({ id }) => [id, true])), density: 1.24 };
const launches = [0, 1].map(index => ({ rpm: 5000, direction: index ? -1 : 1, speed: .2, angle: 0, x: 0, y: 0, tilt: 2, tiltAzimuth: 0, nutation: 0, heightMm: 0 }));

function harness(contactFidelity = 'verified', filterInternalRingFaces = false) {
  let blob;
  const updates = {}, errors = [];
  const context = { Error, structuredClone, Blob, AS3047_PAIR, ROLES, restoreAirDrag, hasCadLoftProfile, restoreContactFidelity, restoreInternalRingContactFilter,
    configs: [structuredClone(config), structuredClone(config)], parts, arena: structuredClone(arena), launches: structuredClone(launches), experiment: 'spin', contactFidelity, filterInternalRingFaces,
    setConfigs: value => { updates.configs = value; }, setArena: value => { updates.arena = value; },
    setLaunches: value => { updates.launches = value; }, setExperiment: value => { updates.experiment = value; },
    setContactFidelity: value => { updates.contactFidelity = value; }, setFilterInternalRingFaces: value => { updates.filterInternalRingFaces = value; }, setNotice: value => { updates.notice = value; }, setError: value => errors.push(value), resetBattle: () => { updates.reset = true; },
    URL: { createObjectURL: value => { blob = value; return 'blob:test'; }, revokeObjectURL: () => {} },
    document: { createElement: () => ({ click() {} }) }, setTimeout: fn => { fn(); },
  };
  vm.createContext(context); vm.runInContext(executable, context);
  return { ...context.handlers, updates, errors, exported: async () => JSON.parse(await blob.text()) };
}

test('real application export/import retains verified mode, both assemblies, arena radius and experiment', async () => {
  const h = harness(); h.exportConfig(); const payload = await h.exported();
  assert.equal(payload.version, 2); assert.equal(payload.contactFidelity, 'verified');
  await h.openConfiguration({ target: { files: [{ text: async () => JSON.stringify(payload) }], value: 'test.json' } });
  assert.equal(h.errors.length, 0); assert.equal(h.updates.contactFidelity, 'verified');
  assert.equal(h.updates.arena.radius, .33); assert.equal(h.updates.experiment, 'spin'); assert.equal(h.updates.reset, true);
  assert.deepEqual(JSON.parse(JSON.stringify(h.updates.configs)), payload.configs);
});

test('old v2 files without the field recover fast mode; unknown modes reject before changing the workspace', async () => {
  const h = harness(); h.exportConfig(); const payload = await h.exported(); delete payload.contactFidelity;
  await h.openConfiguration({ target: { files: [{ text: async () => JSON.stringify(payload) }], value: 'old.json' } });
  assert.equal(h.updates.contactFidelity, 'fast'); assert.equal(h.updates.arena.radius, .33);
  const bad = harness(); payload.contactFidelity = 'unrecognized';
  await bad.openConfiguration({ target: { files: [{ text: async () => JSON.stringify(payload) }], value: 'bad.json' } });
  assert.equal(Object.keys(bad.updates).length, 0); assert.equal(bad.errors.length, 1);
});

test('saved v2 arena radius stays unchanged while the existing v1 migration still applies once', () => {
  const h = harness();
  assert.equal(h.storedArena({ version: 2, arena }).radius, .33);
  assert.ok(Math.abs(h.storedArena({ version: 1, arena: { ...arena, radius: .22 } }).radius - .33) < 1e-14);
});

test('actual export/import preserves the research filter and old files explicitly disable it', async () => {
  const h = harness('verified', true); h.exportConfig(); const payload = await h.exported();
  assert.equal(payload.filterInternalRingFaces, true);
  await h.openConfiguration({ target: { files: [{ text: async () => JSON.stringify(payload) }], value: 'research.json' } });
  assert.equal(h.errors.length, 0); assert.equal(h.updates.filterInternalRingFaces, true);
  assert.deepEqual(JSON.parse(JSON.stringify(h.updates.launches)), payload.launches);
  delete payload.filterInternalRingFaces;
  const old = harness('verified', true);
  await old.openConfiguration({ target: { files: [{ text: async () => JSON.stringify(payload) }], value: 'old.json' } });
  assert.equal(old.errors.length, 0); assert.equal(old.updates.filterInternalRingFaces, false);
});

test('invalid or incompatible filter import leaves the current workspace intact', async () => {
  const source = harness(); source.exportConfig(); const payload = await source.exported();
  for (const change of [{ filterInternalRingFaces: 'true' }, { filterInternalRingFaces: true, contactFidelity: 'fast' }]) {
    const h = harness();
    await h.openConfiguration({ target: { files: [{ text: async () => JSON.stringify({ ...payload, ...change }) }], value: 'bad.json' } });
    assert.equal(h.errors.length, 1); assert.equal(Object.keys(h.updates).length, 0);
    assert.match(h.errors[0], /内部切面过滤/);
  }
});

test('withdrawn research parts fall back per slot without transferring their placement or mass calibration', async () => {
  const h = harness(); h.exportConfig(); const payload = await h.exported();
  const saved = payload.configs[0];
  saved.name = '保留的用户组合'; saved.density = 1.3;
  saved.selections.body = 'B02-mid-rim'; saved.selections.ring = 'R06-print-outer'; saved.selections.tip = 'T06-point-ring-040';
  for (const role of ['body', 'ring', 'tip']) saved.transforms[role] = { position: [999, 999, 999], rotation: [30, 40, 50] };
  saved.transforms.cap.position = [1, 2, 3]; saved.visible.tip = false;
  saved.massOverridesG = { 'T06-point-ring-040': 2.2, 'cap-test': 1.1 };
  await h.openConfiguration({ target: { files: [{ text: async () => JSON.stringify(payload) }], value: 'withdrawn.json' } });
  assert.equal(h.errors.length, 0);
  const restored = JSON.parse(JSON.stringify(h.updates.configs));
  assert.equal(restored[0].name, saved.name); assert.equal(restored[0].density, 1.3);
  for (const role of ['body', 'ring', 'tip']) {
    assert.equal(restored[0].selections[role], config.selections[role]);
    assert.deepEqual(restored[0].transforms[role], config.transforms[role]);
  }
  assert.deepEqual(restored[0].transforms.cap.position, [1, 2, 3]);
  assert.equal(restored[0].visible.tip, false);
  assert.deepEqual(restored[0].massOverridesG, { 'cap-test': 1.1 });
  assert.deepEqual(restored[1], payload.configs[1]);
  assert.deepEqual(JSON.parse(JSON.stringify(h.updates.arena)), payload.arena);
  assert.deepEqual(JSON.parse(JSON.stringify(h.updates.launches)), payload.launches);
});

test('browser recovery handles a missing selection per slot while strict import still rejects unknown custom parts', async () => {
  const h = harness(); const saved = structuredClone(config);
  saved.selections.body = 'missing-part'; saved.transforms.body.position = [99, 0, 0]; saved.transforms.cap.position = [0, 1, 0];
  const restored = JSON.parse(JSON.stringify(h.restoreConfig(saved, config, parts)));
  assert.deepEqual(restored.transforms.body, config.transforms.body);
  assert.deepEqual(restored.transforms.cap, saved.transforms.cap);
  h.exportConfig(); const payload = await h.exported(); payload.configs[0] = saved; delete h.updates.notice;
  await h.openConfiguration({ target: { files: [{ text: async () => JSON.stringify(payload) }], value: 'unknown.json' } });
  assert.equal(h.errors.length, 1); assert.match(h.errors[0], /missing-part/);
  assert.equal(Object.keys(h.updates).length, 0);
});

test('withdrawn participating rings migrate verified settings to supported fast mode with an explicit notice', async () => {
  for (const ring of ['R01-low-recoil', 'R01_smooth']) {
    const h = harness('verified', true); h.exportConfig(); const payload = await h.exported();
    payload.configs[0].selections.ring = ring;
    await h.openConfiguration({ target: { files: [{ text: async () => JSON.stringify(payload) }], value: 'retired-verified.json' } });
    assert.equal(h.errors.length, 0); assert.equal(h.updates.contactFidelity, 'fast');
    assert.equal(h.updates.filterInternalRingFaces, false);
    assert.match(h.updates.notice, /原细分战斗环已撤下.*快速预览.*关闭内部切面过滤/);
    assert.deepEqual(JSON.parse(JSON.stringify(h.updates.launches)), payload.launches);
    assert.deepEqual(JSON.parse(JSON.stringify(h.updates.arena)), payload.arena);
  }
});

test('contact migration ignores inactive B and unrelated slot replacements and preserves supported requested settings', () => {
  const h = harness(), restored = [structuredClone(config), structuredClone(config)];
  const saved = structuredClone(restored); saved[1].selections.ring = 'R01-low-recoil';
  assert.equal(h.migrateWithdrawnContactSettings(saved, restored, parts, 'spin', 'verified', true).migrated, false);
  assert.equal(h.migrateWithdrawnContactSettings(saved, restored, parts, 'battle', 'verified', true).migrated, true);
  const bodyOnly = structuredClone(restored); bodyOnly[0].selections.body = 'B01-low-skirt';
  const unrelated = h.migrateWithdrawnContactSettings(bodyOnly, restored, parts, 'battle', 'verified', true);
  assert.equal(unrelated.contactFidelity, 'verified'); assert.equal(unrelated.filterInternalRingFaces, true); assert.equal(unrelated.migrated, false);
  const descriptor = { units: 'mm', profilePath: '/profile', sha256: 'a'.repeat(64), sourceStepSha256: 'b'.repeat(64), validationPath: '/proof', validationSha256: 'c'.repeat(64), centerMesh: { meshPath: '/center', sha256: 'd'.repeat(64), closed: true } };
  const supported = parts.map(part => part.role === 'ring' ? { ...part, nativeOuterLoftProfile: descriptor } : part);
  assert.equal(h.migrateWithdrawnContactSettings(saved, restored, supported, 'battle', 'verified', true).migrated, false);
  assert.equal(h.migrateWithdrawnContactSettings(saved, restored, parts, 'battle', 'fast', false).migrated, false);
});


test('old five-slot configs and the former AS3047 assembly restore without duplicating the insert', () => {
  const h = harness();
  const catalog = JSON.parse(readFileSync(new URL('../public/catalog.json', import.meta.url))).parts;
  const old = structuredClone(config);
  old.selections = { body: 'p1-baseline', ring: 'p2-as3047', cap: 'p3-baseline', tip: 'p4-tip-small-ball', lock: 'p5-baseline' };
  delete old.transforms.weight;
  delete old.visible.weight;
  old.transforms.ring.position = [0, 0, 11.8];
  const loaded = h.restoreConfig(old, config, catalog, true);
  assert.equal(loaded.selections.ring, 'p2-as3047-grooved');
  assert.equal(loaded.selections.weight, AS3047_PAIR);
  assert.deepEqual(loaded.transforms.weight, old.transforms.ring);
  const restored = h.restoreConfig(JSON.parse(JSON.stringify(loaded)), config, catalog, true);
  assert.deepEqual(restored.selections, loaded.selections);
  old.selections.ring = 'p2-as3047-grooved';
  assert.equal(h.restoreConfig(old, loaded, catalog, true).selections.weight, '');
  old.selections.ring = 'p2-baseline';
  old.selections.weight = AS3047_PAIR;
  assert.throws(() => h.restoreConfig(old, config, catalog, true), /双片槽/);
  old.selections.ring = 'p2-w4';
  delete old.selections.weight;
  assert.equal(h.restoreConfig(old, loaded, catalog, true).selections.ring, 'p2-baseline');
});
