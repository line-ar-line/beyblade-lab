import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
import ts from 'typescript';
import { nativeSnapshot } from '../src/lib/native-frame.ts';
import { contactFidelityUnavailableReason, physicsContactSettings, verifyNativeContactSettings } from '../src/lib/contact-fidelity.ts';
import { readEnergyAuditProgress, readEnergyAuditReport, validateEnergyAuditQuery } from '../src/lib/energy-audit.ts';

const descriptor = { profilePath: '/profile.json', sha256: 'a'.repeat(64), units: 'mm', sourceStepSha256: 'b'.repeat(64),
  validationPath: '/validation.json', validationSha256: 'c'.repeat(64), centerMesh: { meshPath: '/center.json', sha256: 'd'.repeat(64), closed: true } };
const parts = [{ id: 'supported', name: '测试环', role: 'ring', nativeOuterLoftProfile: descriptor }];
const configs = [{ selections: { ring: 'supported' } }, { selections: { ring: 'supported' } }];
const source = readFileSync(new URL('../src/lib/native-client.ts', import.meta.url), 'utf8');
const executable = ts.transpileModule(source.replace(/^import .*\n/gm, '').replace('export class NativePhysicsClient', 'class NativePhysicsClient') + '\nglobalThis.NativePhysicsClient = NativePhysicsClient;', {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.None },
}).outputText;

function harness(health = { capabilities: { collisionMethods: ['convex', 'cad-loft'], integrators: ['implicitfast', 'RK4'], multiCCD: [false, true], nativeCCD: [true, false] } }) {
  const sockets = [], statuses = [], errors = [], frames = [];
  class Socket {
    static CONNECTING = 0; static OPEN = 1;
    readyState = 0; sent = [];
    constructor() { sockets.push(this); }
    send(raw) { this.sent.push(JSON.parse(raw)); }
    open() { this.readyState = 1; this.onopen(); }
    receive(frame) { this.onmessage({ data: JSON.stringify(frame) }); }
    close() { this.readyState = 3; this.onclose?.(); }
  }
  const context = { Error, WebSocket: Socket, fetch: async () => ({ ok: true, json: async () => health }), AbortSignal,
    window: { setTimeout }, clearTimeout, performance, nativeSnapshot, readEnergyAuditProgress, readEnergyAuditReport, validateEnergyAuditQuery,
    loadMesh: async () => { throw new Error('No custom mesh expected'); }, contactFidelityUnavailableReason, physicsContactSettings, verifyNativeContactSettings };
  vm.createContext(context); vm.runInContext(executable, context);
  const client = new context.NativePhysicsClient((frame, running) => frames.push({ frame, running }), status => statuses.push(status), message => errors.push(message));
  return { client, sockets, statuses, errors, frames };
}

function ready(requestId, overrides = {}) {
  return { type: 'ready', requestId, time: 0, running: false, bodies: [], collisions: 0, energy: 0,
    stats: { engine: 'MuJoCo', dt: 1 / 12000, steps: 0, simulationPrecision: physicsContactSettings('verified').simulationPrecision },
    assemblies: [{ collisionGeometry: [{ role: 'ring', partId: 'supported', method: 'cad-loft', geometryHash: 'e'.repeat(64), pieces: 117 }] }], ...overrides };
}

test('filtering is opt-in over the actual reset transport and an old service cannot ignore it', async () => {
  const old = harness();
  await old.client.configure(configs,parts,{},[],1,'spin','verified',true);
  assert.equal(old.sockets.length,0); assert.match(old.errors[0],/内部切面过滤/); old.client.dispose();
  const h = harness({capabilities:{collisionMethods:['convex','cad-loft'],integrators:['RK4'],multiCCD:[false],nativeCCD:[true],internalRingContactFilter:true}});
  await h.client.configure(configs,parts,{},[],1,'spin','verified',true);
  const socket = h.sockets[0]; socket.open(); const request = socket.sent[0];
  assert.equal(request.internalRingContactFilter.enabled,true); assert.equal(request.internalRingContactFilter.probeDistanceM,.000001);
  socket.receive(ready(request.requestId));
  assert.equal(h.frames.length,0); assert.match(h.errors[0],/未确认实际启用内部切面过滤/);
  assert.equal(socket.sent.at(-1).command,'pause'); h.client.dispose();
});

test('active filter state reaches the UI, and mid-run deactivation or strategy replacement stops rendering', async () => {
  const health = {capabilities:{collisionMethods:['cad-loft'],integrators:['RK4'],multiCCD:[false],nativeCCD:[true],internalRingContactFilter:true}};
  const filter = {enabled:true,active:true,closed:false,probeDistanceM:.000001,policyHash:'a'.repeat(64),implementationHash:'b'.repeat(64)};
  for (const mutation of [{active:false},{policyHash:'c'.repeat(64)}]) {
    const h = harness(health);
    await h.client.configure(configs,parts,{},[],1,'spin','verified',true);
    const socket = h.sockets[0]; socket.open(); const request = socket.sent[0];
    const initial = ready(request.requestId);
    initial.stats.internalRingContactFilter = {...filter};
    socket.receive(initial);
    assert.equal(h.errors.length,0); assert.equal(h.frames.length,1);
    assert.equal(h.statuses.at(-1).internalRingContactFilter.active,true);
    socket.receive({...initial,type:'frame',time:.1,stats:{...initial.stats,internalRingContactFilter:{...filter,...mutation}}});
    assert.equal(h.frames.length,1); assert.equal(h.errors.length,1); assert.equal(socket.sent.at(-1).command,'pause');
    h.client.dispose();
  }
});

test('fast explicitly transmits convex geometry with corrected RK4 and only the participating assembly', async () => {
  const h = harness();
  await h.client.configure(configs, parts, {}, [{ rpm: 5000 }, { rpm: 6000 }], 1, 'spin', 'fast');
  const socket = h.sockets[0]; socket.open();
  const payload = socket.sent[0];
  assert.equal(payload.command, 'reset'); assert.equal(payload.assemblies.length, 1); assert.equal(payload.launches.length, 1);
  assert.equal(payload.collisionGeometry.method, 'convex'); assert.equal(payload.simulationPrecision.maxAngleStepDegrees, 3);
  assert.equal(payload.simulationPrecision.integrator, 'RK4');
  assert.equal(payload.simulationPrecision.multiCCD, false);
  assert.equal(payload.simulationPrecision.nativeCCD, true);
  socket.receive(ready(payload.requestId, {
    stats: { engine: 'MuJoCo', dt: 1 / 12000, steps: 0, simulationPrecision: physicsContactSettings('fast').simulationPrecision },
    assemblies: [{ collisionGeometry: [{ role: 'ring', partId: 'supported', method: 'convex', sourceHash: 'e'.repeat(64), pieces: 1 }] }],
  }));
  assert.equal(h.statuses.at(-1).contactFidelity, 'fast'); assert.equal(h.errors.length, 0);
  h.client.dispose();
});

test('fast also blocks an old service and cannot accept a silently retained implicitfast model', async () => {
  const old = harness({ ok: true });
  await old.client.configure(configs, parts, {}, [], 1, 'spin', 'fast');
  assert.equal(old.sockets.length, 0); assert.match(old.errors[0], /RK4/); old.client.dispose();
  const h = harness();
  await h.client.configure(configs, parts, {}, [], 1, 'spin', 'fast');
  const socket = h.sockets[0]; socket.open(); const payload = socket.sent[0];
  const wrong = ready(payload.requestId, {
    stats: { engine: 'MuJoCo', dt: 1 / 12000, steps: 0, simulationPrecision: { ...physicsContactSettings('fast').simulationPrecision, integrator: 'implicitfast' } },
  });
  socket.receive(wrong);
  assert.equal(h.frames.length, 0); assert.equal(h.statuses.at(-1).state, 'error');
  assert.equal(h.statuses.at(-1).contactFidelity, undefined); assert.equal(socket.sent.at(-1).command, 'pause'); h.client.dispose();
});

test('verified cannot send a reset to an old service without capability metadata', async () => {
  const h = harness({ ok: true });
  await h.client.configure(configs, parts, {}, [], 1, 'spin', 'verified');
  assert.equal(h.sockets.length, 0); assert.match(h.errors[0], /当前物理服务/);
  assert.equal(h.statuses.at(-1).state, 'error'); assert.equal(h.statuses.at(-1).contactFidelity, undefined);
  h.client.dispose();
});

test('verified reset is acknowledged only after native geometry and precision agree', async () => {
  const h = harness();
  await h.client.configure(configs, parts, {}, [], 1, 'spin', 'verified');
  const socket = h.sockets[0]; socket.open(); const payload = socket.sent[0];
  assert.equal(payload.collisionGeometry.method, 'cad-loft'); assert.equal(payload.collisionGeometry.maxPieces, 128);
  assert.equal(payload.simulationPrecision.preset, 'study'); assert.equal(payload.simulationPrecision.maxAngleStepDegrees, 1);
  assert.equal(payload.simulationPrecision.integrator, 'RK4');
  assert.equal(payload.simulationPrecision.multiCCD, false);
  assert.equal(payload.simulationPrecision.nativeCCD, true);
  assert.equal(h.statuses.at(-1).contactFidelity, undefined);
  socket.receive(ready(payload.requestId));
  assert.equal(h.statuses.at(-1).contactFidelity, 'verified');
  assert.equal(h.statuses.at(-1).integrator, 'RK4');
  assert.equal(h.statuses.at(-1).multiCCD, false);
  assert.equal(h.statuses.at(-1).nativeCCD, true);
  h.client.setRunning(true); assert.equal(socket.sent.at(-1).command, 'start');
  assert.equal(h.errors.length, 0); h.client.dispose();
});

test('a convex reply to verified pauses and stays rejected instead of resending a convex reset', async () => {
  const h = harness();
  await h.client.configure(configs, parts, {}, [], 1, 'spin', 'verified');
  const socket = h.sockets[0]; socket.open(); const payload = socket.sent[0];
  const wrong = ready(payload.requestId); wrong.assemblies[0].collisionGeometry[0].method = 'convex';
  socket.receive(wrong);
  assert.equal(h.statuses.at(-1).state, 'error'); assert.equal(h.statuses.at(-1).contactFidelity, undefined);
  assert.equal(socket.sent.at(-1).command, 'pause'); assert.equal(h.frames.length, 0);
  socket.receive({ ...ready(payload.requestId), type: 'frame' });
  assert.equal(h.statuses.at(-1).state, 'error'); assert.equal(h.frames.length, 0);
  assert.equal(socket.sent.filter(item => item.command === 'reset').length, 1);
  h.client.dispose();
});

test('verified requires RK4 capability and rejects a ready reply that silently uses implicitfast', async () => {
  const old = harness({ capabilities: { collisionMethods: ['convex', 'cad-loft'], integrators: ['implicitfast'] } });
  await old.client.configure(configs, parts, {}, [], 1, 'spin', 'verified');
  assert.equal(old.sockets.length, 0); assert.match(old.errors[0], /RK4/); old.client.dispose();
  const h = harness();
  await h.client.configure(configs, parts, {}, [], 1, 'spin', 'verified');
  const socket = h.sockets[0]; socket.open(); const payload = socket.sent[0];
  const wrong = ready(payload.requestId); wrong.stats.simulationPrecision.integrator = 'implicitfast';
  socket.receive(wrong);
  assert.equal(h.frames.length, 0); assert.equal(h.statuses.at(-1).state, 'error');
  assert.equal(h.statuses.at(-1).contactFidelity, undefined); assert.equal(h.statuses.at(-1).integrator, undefined);
  assert.equal(socket.sent.at(-1).command, 'pause');
  h.client.setRunning(true); assert.equal(socket.sent.at(-1).command, 'pause'); h.client.dispose();
});

test('verified requires disabled multiCCD capability and rejects an enabled actual model', async () => {
  const old = harness({ capabilities: { collisionMethods: ['cad-loft'], integrators: ['RK4'] } });
  await old.client.configure(configs, parts, {}, [], 1, 'spin', 'verified');
  assert.equal(old.sockets.length, 0); assert.match(old.errors[0], /多点凸体接触/); old.client.dispose();
  const h = harness();
  await h.client.configure(configs, parts, {}, [], 1, 'spin', 'verified');
  const socket = h.sockets[0]; socket.open(); const payload = socket.sent[0];
  const wrong = ready(payload.requestId); wrong.stats.simulationPrecision.multiCCD = true;
  socket.receive(wrong);
  assert.equal(h.frames.length, 0); assert.equal(h.statuses.at(-1).state, 'error');
  assert.equal(h.statuses.at(-1).contactFidelity, undefined); assert.equal(h.statuses.at(-1).multiCCD, undefined);
  assert.equal(socket.sent.at(-1).command, 'pause'); h.client.dispose();
});

test('verified requires native CCD capability and rejects an actual disabled native detector', async () => {
  const old = harness({ capabilities: { collisionMethods: ['cad-loft'], integrators: ['RK4'], multiCCD: [false] } });
  await old.client.configure(configs, parts, {}, [], 1, 'spin', 'verified');
  assert.equal(old.sockets.length, 0); assert.match(old.errors[0], /原生碰撞检测/); old.client.dispose();
  const h = harness();
  await h.client.configure(configs, parts, {}, [], 1, 'spin', 'verified');
  const socket = h.sockets[0]; socket.open(); const payload = socket.sent[0];
  const wrong = ready(payload.requestId); wrong.stats.simulationPrecision.nativeCCD = false;
  socket.receive(wrong);
  assert.equal(h.frames.length, 0); assert.equal(h.statuses.at(-1).state, 'error');
  assert.equal(h.statuses.at(-1).contactFidelity, undefined); assert.equal(h.statuses.at(-1).nativeCCD, undefined);
  assert.equal(socket.sent.at(-1).command, 'pause'); h.client.dispose();
});
