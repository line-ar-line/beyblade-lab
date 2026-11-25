import test from 'node:test';
import assert from 'node:assert/strict';
import { restoreContactFidelity, restoreInternalRingContactFilter, physicsContactSettings, hasCadLoftProfile, hasVerifiedNativeContactStatus, contactFidelityUnavailableReason, verifyNativeContactSettings } from '../src/lib/contact-fidelity.ts';

const descriptor = {
  profilePath: '/meshes/example/profile.json', sha256: 'a'.repeat(64), units: 'mm',
  sourceStepSha256: 'b'.repeat(64), validationPath: '/meshes/example/validation.json',
  validationSha256: 'c'.repeat(64), centerMesh: { meshPath: '/meshes/example/center.json', sha256: 'd'.repeat(64), closed: true },
};
const parts = [
  { id: 'verified-ring', role: 'ring', name: '已验证测试环', nativeOuterLoftProfile: descriptor },
  { id: 'unsupported-ring', role: 'ring', name: '普通测试环' },
];
const configs = [{ selections: { ring: 'verified-ring' } }, { selections: { ring: 'unsupported-ring' } }];
const capabilities = { collisionMethods: ['convex', 'cad-loft'], integrators: ['implicitfast', 'RK4'], multiCCD: [false, true], nativeCCD: [true, false] };

test('the research filter defaults off, requires explicit support and cannot run on whole convex geometry', () => {
  assert.equal(restoreInternalRingContactFilter(undefined,true),false);
  for (const value of [true,false]) assert.equal(restoreInternalRingContactFilter(value,true),value);
  assert.throws(() => restoreInternalRingContactFilter('true',true),/内部切面/);
  assert.deepEqual(physicsContactSettings('verified',true).internalRingContactFilter,{enabled:true,probeDistanceM:.000001});
  assert.equal(physicsContactSettings('verified').internalRingContactFilter.enabled,false);
  assert.throws(() => physicsContactSettings('fast',true),/CAD 外缘/);
  assert.match(contactFidelityUnavailableReason('verified',configs,parts,'spin',capabilities,true),/内部切面过滤/);
  assert.equal(contactFidelityUnavailableReason('verified',configs,parts,'spin',{...capabilities,internalRingContactFilter:true},true),null);
});

test('a request cannot claim filtering until actual routing, fixed probe and strategy identities are confirmed', () => {
  const status = {enabled:true,active:true,closed:false,probeDistanceM:.000001,policyHash:'a'.repeat(64),implementationHash:'b'.repeat(64)};
  const reply = filter => ({stats:{simulationPrecision:physicsContactSettings('verified').simulationPrecision,...(filter === undefined ? {} : {internalRingContactFilter:filter})},
    assemblies:[{collisionGeometry:[{role:'ring',partId:'verified-ring',method:'cad-loft',geometryHash:'c'.repeat(64),pieces:128}]}]});
  assert.doesNotThrow(() => verifyNativeContactSettings('verified',reply(status),['verified-ring'],true));
  for (const filter of [undefined,{...status,enabled:false},{...status,active:false},{...status,closed:true},{...status,probeDistanceM:.00001},{...status,policyHash:''},{...status,implementationHash:'unknown'}]) {
    assert.throws(() => verifyNativeContactSettings('verified',reply(filter),['verified-ring'],true),/内部切面过滤/);
  }
  assert.doesNotThrow(() => verifyNativeContactSettings('verified',reply(undefined),['verified-ring'],false));
  assert.throws(() => verifyNativeContactSettings('verified',reply(status),['verified-ring'],false),/与请求不一致/);
});

test('a pre-upgrade ready status cannot claim RK4 or disabled multiCCD after HMR', () => {
  assert.equal(hasVerifiedNativeContactStatus({ contactFidelity: 'verified' }), false);
  assert.equal(hasVerifiedNativeContactStatus({ contactFidelity: 'verified', integrator: 'RK4' }), false);
  assert.equal(hasVerifiedNativeContactStatus({ contactFidelity: 'verified', multiCCD: false }), false);
  assert.equal(hasVerifiedNativeContactStatus({ contactFidelity: 'verified', integrator: 'implicitfast', multiCCD: false }), false);
  assert.equal(hasVerifiedNativeContactStatus({ contactFidelity: 'verified', integrator: 'RK4', multiCCD: true }), false);
  assert.equal(hasVerifiedNativeContactStatus({ contactFidelity: 'fast', integrator: 'RK4', multiCCD: false }), false);
  assert.equal(hasVerifiedNativeContactStatus({ contactFidelity: 'verified', integrator: 'RK4', multiCCD: false }), false);
  assert.equal(hasVerifiedNativeContactStatus({ contactFidelity: 'verified', integrator: 'RK4', multiCCD: false, nativeCCD: false }), false);
  assert.equal(hasVerifiedNativeContactStatus({ contactFidelity: 'verified', integrator: 'RK4', multiCCD: false, nativeCCD: true }), true);
});

test('old configurations retain fast mode, known choices survive JSON round trips, unknown choices reject strict import', () => {
  assert.equal(restoreContactFidelity(undefined, true), 'fast');
  for (const mode of ['fast', 'verified']) assert.equal(restoreContactFidelity(JSON.parse(JSON.stringify({ contactFidelity: mode })).contactFidelity, true), mode);
  for (const invalid of [null, {}, true, 'study', 'coacd']) assert.throws(() => restoreContactFidelity(invalid, true), /接触精度/);
});

test('fast and verified map to explicit geometry and genuinely different precision', () => {
  const fast = physicsContactSettings('fast'), verified = physicsContactSettings('verified');
  assert.deepEqual(fast.collisionGeometry, { method: 'convex', quality: 'preview', roles: ['ring'], useCadPartitions: false });
  assert.deepEqual(verified.collisionGeometry, { method: 'cad-loft', quality: 'study', maxPieces: 128, roles: ['ring'], useCadPartitions: false });
  assert.equal(fast.simulationPrecision.maxAngleStepDegrees, 3);
  assert.equal(verified.simulationPrecision.maxAngleStepDegrees, 1);
  assert.equal(verified.simulationPrecision.baseTimestep, 1 / 12000);
  assert.equal(verified.simulationPrecision.minContactScaleMm, 1.2);
  assert.equal(fast.simulationPrecision.integrator, 'RK4');
  assert.equal(verified.simulationPrecision.integrator, 'RK4');
  assert.equal(fast.simulationPrecision.multiCCD, false);
  assert.equal(verified.simulationPrecision.multiCCD, false);
  assert.equal(fast.simulationPrecision.nativeCCD, true);
  assert.equal(verified.simulationPrecision.nativeCCD, true);
  assert.equal(fast.diagnosticsLevel, 'none');
  fast.collisionGeometry.roles.push('body');
  assert.deepEqual(physicsContactSettings('fast').collisionGeometry.roles, ['ring']);
});

test('verified requires declared and complete CAD metadata, never a hardcoded model ID', () => {
  assert.equal(hasCadLoftProfile(parts[0]), true);
  assert.equal(hasCadLoftProfile(parts[1]), false);
  assert.equal(hasCadLoftProfile({ id: 'unverified-ring-fixture', role: 'ring' }), false);
  for (const change of [{ sha256: '' }, { units: 'm' }, { validationSha256: null }, { centerMesh: { ...descriptor.centerMesh, closed: false } }]) {
    assert.equal(hasCadLoftProfile({ ...parts[0], nativeOuterLoftProfile: { ...descriptor, ...change } }), false);
  }
});

test('both modes require the corrected native model while verified also requires CAD support', () => {
  assert.match(contactFidelityUnavailableReason('verified', configs, parts, 'spin'), /当前物理服务/);
  assert.match(contactFidelityUnavailableReason('verified', configs, parts, 'spin', { collisionMethods: ['convex'] }), /当前物理服务/);
  assert.match(contactFidelityUnavailableReason('verified', configs, parts, 'spin', { collisionMethods: ['cad-loft'] }), /RK4/);
  assert.match(contactFidelityUnavailableReason('verified', configs, parts, 'spin', { collisionMethods: ['cad-loft'], integrators: ['implicitfast'] }), /RK4/);
  assert.match(contactFidelityUnavailableReason('verified', configs, parts, 'spin', { collisionMethods: ['cad-loft'], integrators: ['RK4'] }), /多点凸体接触/);
  assert.match(contactFidelityUnavailableReason('verified', configs, parts, 'spin', { collisionMethods: ['cad-loft'], integrators: ['RK4'], multiCCD: [true] }), /多点凸体接触/);
  assert.match(contactFidelityUnavailableReason('verified', configs, parts, 'spin', { collisionMethods: ['cad-loft'], integrators: ['RK4'], multiCCD: [false] }), /原生碰撞检测/);
  assert.match(contactFidelityUnavailableReason('fast', configs, parts, 'battle'), /RK4/);
  assert.equal(contactFidelityUnavailableReason('fast', configs, parts, 'battle', capabilities), null);
});

test('single-top ignores preserved B; battle requires both A and B and keeps the requested mode unchanged', () => {
  const before = structuredClone(configs);
  assert.equal(contactFidelityUnavailableReason('verified', configs, parts, 'spin', capabilities), null);
  assert.match(contactFidelityUnavailableReason('verified', configs, parts, 'battle', capabilities), /陀螺 B：普通测试环/);
  assert.deepEqual(configs, before);
  assert.equal(contactFidelityUnavailableReason('verified', [configs[0], configs[0]], parts, 'battle', capabilities), null);
});

test('verified rejects native replies that silently use convex geometry, a different ring or preview precision', () => {
  const valid = { stats: { simulationPrecision: physicsContactSettings('verified').simulationPrecision },
    assemblies: [{ collisionGeometry: [{ role: 'ring', partId: 'verified-ring', method: 'cad-loft', geometryHash: 'e'.repeat(64), pieces: 117 }] }] };
  assert.doesNotThrow(() => verifyNativeContactSettings('verified', valid, ['verified-ring']));
  assert.throws(() => verifyNativeContactSettings('fast', {}, ['verified-ring']), /精度/);
  for (const edit of [
    frame => { delete frame.stats; },
    frame => { frame.stats.simulationPrecision.maxAngleStepDegrees = 3; },
    frame => { frame.stats.simulationPrecision.integrator = 'implicitfast'; },
    frame => { delete frame.stats.simulationPrecision.integrator; },
    frame => { frame.stats.simulationPrecision.multiCCD = true; },
    frame => { delete frame.stats.simulationPrecision.multiCCD; },
    frame => { frame.stats.simulationPrecision.nativeCCD = false; },
    frame => { delete frame.stats.simulationPrecision.nativeCCD; },
    frame => { frame.assemblies[0].collisionGeometry[0].method = 'convex'; },
    frame => { frame.assemblies[0].collisionGeometry[0].partId = 'other-ring'; },
    frame => { frame.assemblies[0].collisionGeometry[0].geometryHash = ''; },
    frame => { frame.assemblies[0].collisionGeometry.push({ ...frame.assemblies[0].collisionGeometry[0], method: 'convex' }); },
    frame => { frame.assemblies[0].collisionGeometry[0].pieces = 129; },
    frame => { frame.assemblies = []; },
  ]) {
    const frame = structuredClone(valid); edit(frame);
    assert.throws(() => verifyNativeContactSettings('verified', frame, ['verified-ring']), /精度|几何/);
  }
});

test('fast keeps convex geometry but requires actual RK4 and corrected contact flags', () => {
  const valid = { stats: { simulationPrecision: physicsContactSettings('fast').simulationPrecision },
    assemblies: [{ collisionGeometry: [{ role: 'ring', partId: 'unsupported-ring', method: 'convex', sourceHash: 'e'.repeat(64), pieces: 1 }] }] };
  assert.doesNotThrow(() => verifyNativeContactSettings('fast', valid, ['unsupported-ring']));
  for (const edit of [frame => { frame.stats.simulationPrecision.integrator = 'implicitfast'; },
    frame => { frame.stats.simulationPrecision.multiCCD = true; },
    frame => { frame.stats.simulationPrecision.nativeCCD = false; },
    frame => { frame.assemblies[0].collisionGeometry[0].partId = 'wrong-ring'; },
    frame => { frame.assemblies[0].collisionGeometry[0].method = 'cad-loft'; }]) {
    const frame = structuredClone(valid); edit(frame);
    assert.throws(() => verifyNativeContactSettings('fast', frame, ['unsupported-ring']), /精度|几何/);
  }
});
