import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';
import ts from 'typescript';
import { effectiveAirDrag, restoreAirDrag } from '../src/lib/air-drag.ts';

const legacy = { surface: 'flat', radius: .33, bowlDepth: .025, wallHeight: .12, friction: .1, collisionFriction: .18, torsionalFriction: .00003, rollingFriction: .00001, restitution: .6, spinDrag: .035 };
const explicit = { axialLinear: .02, transverseLinear: .1, axialQuadratic: .00003, transverseQuadratic: .0001 };

// Use the application's real arena recovery function, without mounting React.
// Dependencies are its real air-drag parser and the unchanged local utilities.
const source = readFileSync(new URL('../src/App.tsx', import.meta.url), 'utf8');
const ast = ts.createSourceFile('App.tsx', source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
const names = new Set(['finite', 'clone', 'normalizeContactParameters', 'restoreArena']);
const declarations = ast.statements.filter(node =>
  ts.isFunctionDeclaration(node) ? names.has(node.name?.text) :
    ts.isVariableStatement(node) && node.declarationList.declarations.some(decl => names.has(decl.name.getText(ast))),
).map(node => node.getText(ast)).join('\n');
assert.ok(declarations.includes('function restoreArena('));
const context = { structuredClone, restoreAirDrag };
vm.createContext(context);
vm.runInContext(ts.transpileModule(`${declarations}\nglobalThis.restoreArena = restoreArena;`, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None },
}).outputText, context);
const restoreArena = (...args) => JSON.parse(JSON.stringify(context.restoreArena(...args)));

test('old arena files use uniform legacy linear drag with no quadratic contribution', () => {
  assert.deepEqual(effectiveAirDrag(legacy), { axialLinear: .035, transverseLinear: .035, axialQuadratic: 0, transverseQuadratic: 0 });
  const loaded = restoreArena(legacy, { ...legacy, airDrag: explicit }, true);
  assert.equal(loaded.airDrag, undefined, 'an old configuration must clear an explicit fallback');
  assert.deepEqual(effectiveAirDrag(loaded), effectiveAirDrag(legacy));
});

test('explicit four-axis drag replaces legacy and preserves all-zero settings', () => {
  const zeros = { axialLinear: 0, transverseLinear: 0, axialQuadratic: 0, transverseQuadratic: 0 };
  assert.deepEqual(effectiveAirDrag({ spinDrag: .8, airDrag: zeros }), zeros);
  assert.deepEqual(restoreArena({ ...legacy, airDrag: zeros }, legacy, true).airDrag, zeros);
  assert.deepEqual(effectiveAirDrag({ spinDrag: .8, airDrag: explicit }), explicit);
});

test('export and strict import retain independently calibrated drag coefficients', () => {
  const exported = JSON.parse(JSON.stringify({ ...legacy, airDrag: explicit }));
  const loaded = restoreArena(exported, legacy, true);
  assert.deepEqual(loaded.airDrag, explicit);
  loaded.airDrag.axialLinear = .9;
  assert.equal(exported.airDrag.axialLinear, .02, 'restored settings must be independent objects');
});

test('linear and quadratic limits accept their documented inclusive boundaries', () => {
  const boundaries = { axialLinear: 100, transverseLinear: 0, axialQuadratic: .1, transverseQuadratic: 0 };
  assert.deepEqual(restoreAirDrag(boundaries, true), boundaries);
  assert.deepEqual(restoreArena({ ...legacy, airDrag: boundaries }, legacy, true).airDrag, boundaries);
});

test('strict import rejects incomplete, nonnumeric, negative, nonfinite and excessive coefficients', () => {
  const cases = [null, [], 'drag', {}, { ...explicit, transverseLinear: undefined },
    { ...explicit, axialLinear: '0.1' }, { ...explicit, axialLinear: -.001 },
    { ...explicit, transverseLinear: 100.001 }, { ...explicit, axialQuadratic: .100001 },
    { ...explicit, transverseQuadratic: NaN }, { ...explicit, axialLinear: Infinity }];
  for (const airDrag of cases) {
    assert.throws(() => restoreAirDrag(airDrag, true), /空气阻力参数/);
    assert.throws(() => restoreArena({ ...legacy, airDrag }, legacy, true), /空气阻力参数/);
  }
});

test('damaged local storage drops the whole explicit object and falls back to legacy', () => {
  const damaged = { ...explicit, axialQuadratic: -1 };
  const loaded = restoreArena({ ...legacy, airDrag: damaged }, { ...legacy, airDrag: explicit });
  assert.equal(loaded.airDrag, undefined);
  assert.deepEqual(effectiveAirDrag(loaded), effectiveAirDrag(legacy));
});

test('adding air drag preserves contact normalization and does not mutate saved data', () => {
  const saved = { ...legacy, friction: 0, airDrag: explicit };
  const loaded = restoreArena(saved, legacy, true);
  assert.equal(loaded.torsionalFriction, 0);
  assert.equal(loaded.rollingFriction, 0);
  assert.deepEqual(loaded.airDrag, explicit);
  assert.equal(saved.torsionalFriction, legacy.torsionalFriction);
});
