import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';
import ts from 'typescript';
import { nativeSnapshot } from '../src/lib/native-frame.ts';
import * as contactFidelity from '../src/lib/contact-fidelity.ts';
import * as energyAudit from '../src/lib/energy-audit.ts';
import { convergedEnergyAuditReport, energyAuditReport } from './fixtures/energy-audit-report.mjs';

// Execute the actual client. Only the browser transport/timer and the unused
// custom-part mesh loader are replaced; frame conversion uses its real module.
const clientSource = readFileSync(new URL('../src/lib/native-client.ts', import.meta.url), 'utf8');
const compiledClient = ts.transpileModule(clientSource, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS },
}).outputText;

const assembly = name => ({
  name, density: 1.24,
  selections: { body: 'p1-baseline', ring: 'ring-gale-final', cap: 'p3-baseline', tip: 'p4-tip-small-ball', lock: 'p5-baseline' },
  transforms: Object.fromEntries(['body', 'ring', 'cap', 'tip', 'lock'].map(role => [role, { position: [0, 0, 0], rotation: [0, 0, 0] }])),
  visible: { body: true, ring: true, cap: true, tip: true, lock: true },
});
const arena = { surface: 'flat', radius: .33, bowlDepth: .025, wallHeight: .12, friction: .1, collisionFriction: .18, torsionalFriction: .00003, rollingFriction: .00001, restitution: .6, spinDrag: .035 };
const launches = [
  { rpm: 6000, direction: 1, speed: 3, angle: 0, x: 0, y: 0, tilt: 0, tiltAzimuth: 0, nutation: 0, heightMm: 200 },
  { rpm: 4800, direction: -1, speed: .2, angle: 180, x: .1, y: 0, tilt: 4, tiltAzimuth: 180, nutation: .6, heightMm: 0 },
];
const packet = (requestId, changes = {}) => ({
  type: 'ready', requestId, time: 0, running: false, energy: 1, collisions: 0,
  bodies: [{ position: [0, 0, .2], quaternion: [1, 0, 0, 0], angularVelocity: [0, 0, 100], linearVelocity: [3, 0, 0] }],
  stats: { engine:'MuJoCo',dt:1/12000,steps:0,simulationPrecision:contactFidelity.physicsContactSettings('fast').simulationPrecision },
  assemblies: [{collisionGeometry:[{role:'ring',partId:'ring-gale-final',method:'convex',sourceHash:'a'.repeat(64),pieces:1}]}],
  ...changes,
});

function harness(t) {
  const timers = new Map();
  const frames = [], statuses = [], errors = [];
  const timerDurations = [];
  let nextTimer = 0;
  class FakeSocket {
    static CONNECTING = 0;
    static OPEN = 1;
    static instances = [];
    readyState = FakeSocket.CONNECTING;
    sent = [];
    constructor() { FakeSocket.instances.push(this); }
    send(value) { this.sent.push(JSON.parse(value)); }
    open() { this.readyState = FakeSocket.OPEN; this.onopen(); }
    receive(value) { this.onmessage({ data: JSON.stringify(value) }); }
    close() { this.readyState = 3; this.onclose?.(); }
  }
  const context = {
    Error, exports: {}, WebSocket: FakeSocket, performance, AbortSignal,
    fetch: async () => ({ok:true,json:async () => ({capabilities:{collisionMethods:['convex'],integrators:['RK4'],multiCCD:[false],nativeCCD:[true]}})}),
    window: { setTimeout: (callback, duration) => { const id = ++nextTimer; timers.set(id, callback); timerDurations.push(duration); return id; } },
    clearTimeout: id => timers.delete(id),
    require: name => {
      if (name === './native-frame') return { nativeSnapshot };
      if (name === './contact-fidelity') return contactFidelity;
      if (name === './energy-audit') return energyAudit;
      if (name === './library.ts') return { loadMesh: async () => { throw new Error('These built-in fixtures must not load custom meshes.'); } };
      throw new Error(`Unexpected client dependency: ${name}`);
    },
  };
  vm.createContext(context);
  vm.runInContext(compiledClient, context, { filename: 'native-client.js' });
  const client = new context.exports.NativePhysicsClient(
    (snapshot, running) => frames.push({ snapshot, running }),
    status => statuses.push(status), message => errors.push(message),
  );
  t.after(() => client.dispose());
  return {
    client, frames, statuses, errors, timers, timerDurations,
    configure: () => client.configure([assembly('A'), assembly('B')], [], arena, launches, 1, 'spin'),
    currentSocket: () => FakeSocket.instances.at(-1),
    reconnect() {
      this.currentSocket().close();
      assert.equal(timers.size, 1, 'a closed socket must schedule one reconnect');
      const [id, callback] = timers.entries().next().value;
      timers.delete(id);
      callback();
      const socket = this.currentSocket();
      socket.open();
      return socket;
    },
  };
}

test('ring-out survives automatic reconnect until an explicit reset, which permits a new start', async t => {
  const h = harness(t);
  await h.configure();
  const original = h.currentSocket();
  original.open();
  const reset = original.sent[0];
  assert.equal(reset.command, 'reset');
  assert.equal(reset.assemblies.length, 1);
  assert.equal(reset.launches.length, 1);
  assert.equal(reset.launches[0].heightMm, 200);
  assert.equal(reset.launches[0].speed, 3);
  original.receive(packet(reset.requestId));
  h.client.setRunning(true);
  assert.equal(original.sent.at(-1).command, 'start');

  original.receive(packet(reset.requestId, {
    type: 'frame', time: .12,
    result: { reason: 'ring-out', time: .12, loserIndices: [0], message: '陀螺 A 出场。' },
  }));
  const finished = h.frames.at(-1).snapshot;
  assert.equal(finished.result.reason, 'ring-out');
  assert.equal(h.statuses.at(-1).state, 'finished');
  const frameCount = h.frames.length;

  const reconnected = h.reconnect();
  assert.equal(reconnected.sent.length, 0, 'automatic reconnect must not reset a finished round');
  assert.equal(h.statuses.at(-1).state, 'finished');
  assert.equal(h.frames.length, frameCount, 'the last result and pose must remain visible');
  assert.equal(h.frames.at(-1).snapshot, finished);
  h.client.setRunning(true);
  assert.equal(reconnected.sent.length, 0, 'a finished round must not silently restart');

  await h.configure();
  const explicitReset = reconnected.sent.at(-1);
  assert.equal(explicitReset.command, 'reset');
  assert.ok(explicitReset.requestId > reset.requestId);
  reconnected.receive(packet(explicitReset.requestId));
  assert.equal(h.statuses.at(-1).state, 'ready');
  assert.equal(h.frames.at(-1).snapshot.result, undefined);
  h.client.setRunning(true);
  assert.equal(reconnected.sent.at(-1).command, 'start');
  assert.equal(h.errors.length, 0);
});

test('an unfinished single-top round still resets normally after automatic reconnect', async t => {
  const h = harness(t);
  await h.configure();
  const original = h.currentSocket();
  original.open();
  const reset = original.sent[0];
  original.receive(packet(reset.requestId));
  h.client.setRunning(true);
  const reconnected = h.reconnect();
  assert.equal(reconnected.sent[0].command, 'reset');
  assert.equal(reconnected.sent[0].assemblies.length, 1);
  reconnected.receive(packet(reset.requestId));
  assert.equal(h.statuses.at(-1).state, 'ready');
  h.client.setRunning(true);
  assert.equal(reconnected.sent.at(-1).command, 'start');
  assert.equal(h.errors.length, 0);
});

test('native reset retains explicit drag coefficients including zero, without folding in legacy damping', async t => {
  const h = harness(t);
  const airDrag = { axialLinear: 0, transverseLinear: .12, axialQuadratic: .00003, transverseQuadratic: 0 };
  await h.client.configure([assembly('A'), assembly('B')], [], { ...arena, spinDrag: .8, airDrag }, launches, 1, 'battle');
  h.currentSocket().open();
  const reset = h.currentSocket().sent[0];
  assert.deepEqual(reset.arena.airDrag, airDrag);
  assert.equal(reset.arena.spinDrag, .8);
  assert.equal(reset.assemblies.length, 2);
  const reconnected = h.reconnect();
  assert.deepEqual(reconnected.sent[0].arena.airDrag, airDrag);
  assert.equal(h.errors.length, 0);
});

test('one percent playback speed survives reset, readiness, and a live speed change', async t => {
  const h = harness(t);
  await h.client.configure([assembly('A'), assembly('B')], [], arena, launches, .01, 'spin');
  const socket = h.currentSocket();
  socket.open();
  const reset = socket.sent[0];
  assert.equal(reset.command, 'reset');
  assert.equal(reset.timeScale, .01);
  socket.receive(packet(reset.requestId));
  assert.equal(socket.sent.at(-1).command, 'speed');
  assert.equal(socket.sent.at(-1).value, .01);
  h.client.setTimeScale(.25);
  h.client.setTimeScale(.01);
  assert.equal(socket.sent.at(-1).command, 'speed');
  assert.equal(socket.sent.at(-1).value, .01);
  assert.equal(h.errors.length, 0);
});

async function auditReady(t) {
  const h = harness(t);
  await h.configure();
  const socket = h.currentSocket(); socket.open();
  const requestId = socket.sent[0].requestId;
  socket.receive(packet(requestId, { time: 1, energyAudit: { available: true, retainedStartTime: 0, retainedEndTime: 1, events: [{ time: .5, label: 'A/B' }] } }));
  return { ...h, socket, requestId };
}
const auditQuery = { bodyIndex: 0, eventTimeSec: .5, beforeMs: 20, afterMs: 80 };

test('energy audit reuses the live socket and matches independent responses by run, audit and body', async t => {
  const h = await auditReady(t);
  const frameCount = h.frames.length, statusCount = h.statuses.length;
  const result = h.client.analyzeEnergy(auditQuery), command = h.socket.sent.at(-1);
  assert.deepEqual({ ...command, auditId: undefined }, { command: 'energy-audit', auditId: undefined, ...auditQuery });
  assert.equal(h.timers.size, 1);
  h.socket.receive({ type: 'energy-audit', requestId: h.requestId - 1, auditId: command.auditId, report: energyAuditReport() });
  h.socket.receive({ type: 'energy-audit', requestId: h.requestId, auditId: 'stale', report: energyAuditReport() });
  assert.equal(h.timers.size, 1, 'unrelated responses must leave the pending query intact');
  h.socket.receive({ type: 'energy-audit', requestId: h.requestId, auditId: command.auditId, report: energyAuditReport() });
  assert.equal((await result).selected.workJ.air, -.01);
  assert.equal(h.timers.size, 0);
  assert.equal(h.frames.length, frameCount);
  assert.equal(h.statuses.length, statusCount);
  h.client.setRunning(true);
  assert.equal(h.socket.sent.at(-1).command, 'start');
  assert.equal(h.errors.length, 0);
});

test('audit errors and malformed reports reject only analysis and preserve a usable live session', async t => {
  for (const invalid of ['backend', 'schema']) {
    const h = await auditReady(t);
    const result = h.client.analyzeEnergy(auditQuery), command = h.socket.sent.at(-1);
    const rejected = assert.rejects(result, invalid === 'backend' ? /未找到时间窗/ : /数据不完整/);
    h.socket.receive(invalid === 'backend'
      ? { type: 'energy-audit-error', requestId: h.requestId, auditId: command.auditId, message: '未找到时间窗' }
      : { type: 'energy-audit', requestId: h.requestId, auditId: command.auditId, report: { version: 1 } });
    await rejected;
    assert.equal(h.timers.size, 0);
    h.client.setRunning(true);
    assert.equal(h.socket.sent.at(-1).command, 'start');
    assert.equal(h.errors.length, 0);
    assert.notEqual(h.statuses.at(-1).state, 'error');
  }
});

test('audit requires readiness, a paused participating body and retained history', async t => {
  const early = harness(t);
  await assert.rejects(early.client.analyzeEnergy(auditQuery), /尚未就绪/);
  const h = await auditReady(t);
  await assert.rejects(h.client.analyzeEnergy({ ...auditQuery, bodyIndex: 1 }), /未参与/);
  h.client.setRunning(true);
  await assert.rejects(h.client.analyzeEnergy(auditQuery), /先暂停/);
  h.client.setRunning(false);
  h.socket.receive(packet(h.requestId, { type: 'frame', time: 1, energyAudit: { available: false, retainedStartTime: 0, retainedEndTime: 1, events: [], reason: '历史已过期' } }));
  await assert.rejects(h.client.analyzeEnergy(auditQuery), /历史已过期/);
  assert.equal(h.errors.length, 0);
});

test('reset, disconnect and disposal cancel pending audit promises and clear timers', async t => {
  for (const action of ['reset', 'disconnect', 'dispose']) {
    const h = await auditReady(t), result = h.client.analyzeEnergy(auditQuery);
    const rejected = assert.rejects(result, action === 'reset' ? /已重置/ : action === 'disconnect' ? /断开/ : /已关闭/);
    if (action === 'reset') await h.configure();
    else if (action === 'disconnect') h.socket.close();
    else h.client.dispose();
    await rejected;
    assert.equal(h.timers.size, action === 'disconnect' ? 1 : 0, 'only reconnect may leave a timer');
  }
});

test('audit timeout rejects the promise and late responses cannot settle a later query', async t => {
  const h = await auditReady(t), first = h.client.analyzeEnergy(auditQuery), firstCommand = h.socket.sent.at(-1);
  await assert.rejects(h.client.analyzeEnergy(auditQuery), /正在计算/);
  const rejected = assert.rejects(first, /120 秒/);
  const [timerId, callback] = h.timers.entries().next().value; h.timers.delete(timerId); callback();
  await rejected;
  const second = h.client.analyzeEnergy(auditQuery), secondCommand = h.socket.sent.at(-1);
  assert.notEqual(firstCommand.auditId, secondCommand.auditId);
  h.socket.receive({ type: 'energy-audit', requestId: h.requestId, auditId: firstCommand.auditId, report: energyAuditReport() });
  assert.equal(h.timers.size, 1);
  h.socket.receive({ type: 'energy-audit', requestId: h.requestId, auditId: secondCommand.auditId, report: energyAuditReport() });
  assert.equal((await second).version, 1);
  assert.equal(h.errors.length, 0);
});

test('precision progress is request-bound and never changes live frames, status or the absolute deadline', async t => {
  const h = await auditReady(t), progress = [];
  const frames = h.frames.length, statuses = h.statuses.length;
  const query = { ...auditQuery, accuracy: 'converged', maxRefinement: 16, budgetSeconds: 120 };
  const result = h.client.analyzeEnergy(query, { onProgress: value => progress.push(value) }), command = h.socket.sent.at(-1);
  assert.equal(command.accuracy, 'converged'); assert.equal(command.maxRefinement, 16); assert.equal(command.budgetSeconds, 120);
  assert.equal(h.timerDurations.at(-1), 125000);
  const update = { type: 'energy-audit-progress', requestId: h.requestId, auditId: command.auditId,
    progress: { phase: 'refinement', refinement: 4, completedLevels: 2, totalLevels: 5, elapsedSeconds: 1, message: 'h/4' } };
  h.socket.receive({ ...update, auditId: 'stale' }); h.socket.receive({ ...update, requestId: -1 });
  assert.equal(progress.length, 0);
  h.socket.receive(update);
  assert.equal(progress.length, 1); assert.equal(progress[0].refinement, 4);
  assert.equal(h.frames.length, frames); assert.equal(h.statuses.length, statuses);
  assert.equal(h.timerDurations.length, 1, 'progress cannot extend the total budget');
  h.socket.receive({ type: 'energy-audit', requestId: h.requestId, auditId: command.auditId, report: convergedEnergyAuditReport() });
  assert.equal((await result).convergence.status, 'passed');
});

test('an explicit precision request rejects a legacy response without promoting its flags', async t => {
  const h = await auditReady(t), result = h.client.analyzeEnergy({ ...auditQuery, accuracy: 'converged' });
  const command = h.socket.sent.at(-1), rejected = assert.rejects(result, /不支持精密收敛报告/);
  h.socket.receive({ type: 'energy-audit', requestId: h.requestId, auditId: command.auditId, report: energyAuditReport() });
  await rejected;
  assert.equal(h.errors.length, 0); h.client.setRunning(true); assert.equal(h.socket.sent.at(-1).command, 'start');
});

test('abort cancels work over the same socket, rejects once and ignores late progress and results', async t => {
  const h = await auditReady(t), controller = new AbortController(), progress = [];
  const result = h.client.analyzeEnergy(auditQuery, { signal: controller.signal, onProgress: value => progress.push(value) });
  const command = h.socket.sent.at(-1), rejected = assert.rejects(result, { name: 'AbortError' });
  controller.abort(); await rejected;
  assert.equal(h.socket.sent.at(-1).command, 'energy-audit-cancel'); assert.equal(h.socket.sent.at(-1).auditId, command.auditId);
  assert.equal(h.timers.size, 0);
  h.socket.receive({ type: 'energy-audit-progress', requestId: h.requestId, auditId: command.auditId, progress: {} });
  h.socket.receive({ type: 'energy-audit', requestId: h.requestId, auditId: command.auditId, report: energyAuditReport() });
  assert.equal(progress.length, 0); assert.equal(h.errors.length, 0);
  const sent = h.socket.sent.length;
  await assert.rejects(h.client.analyzeEnergy(auditQuery, { signal: controller.signal }), { name: 'AbortError' });
  assert.equal(h.socket.sent.length, sent, 'an already aborted query must not be sent');
});

test('completed queries detach their abort listener and progress callback exceptions stay isolated', async t => {
  const h = await auditReady(t), controller = new AbortController();
  const result = h.client.analyzeEnergy(auditQuery, { signal: controller.signal, onProgress: () => { throw new Error('UI callback failure'); } });
  const command = h.socket.sent.at(-1);
  h.socket.receive({ type: 'energy-audit-progress', requestId: h.requestId, auditId: command.auditId,
    progress: { phase: 'baseline', refinement: 1, completedLevels: 0, totalLevels: 5, elapsedSeconds: 0, message: 'baseline' } });
  h.socket.receive({ type: 'energy-audit', requestId: h.requestId, auditId: command.auditId, report: energyAuditReport() });
  await result;
  const sent = h.socket.sent.length; controller.abort(); assert.equal(h.socket.sent.length, sent);
  assert.equal(h.errors.length, 0);
});

test('invalid progress cancels analysis while backend cancellation remains an AbortError', async t => {
  for (const invalid of [true, false]) {
    const h = await auditReady(t), result = h.client.analyzeEnergy(auditQuery), command = h.socket.sent.at(-1);
    const rejected = invalid ? assert.rejects(result, /进度格式不兼容/) : assert.rejects(result, { name: 'AbortError' });
    h.socket.receive(invalid ? { type: 'energy-audit-progress', requestId: h.requestId, auditId: command.auditId, progress: {} }
      : { type: 'energy-audit-error', requestId: h.requestId, auditId: command.auditId, cancelled: true, message: '已取消' });
    await rejected;
    assert.equal(h.timers.size, 0); assert.equal(h.errors.length, 0);
    h.client.setRunning(true); assert.equal(h.socket.sent.at(-1).command, 'start');
  }
});

test('resuming live simulation cancels outstanding analysis before sending start', async t => {
  const h = await auditReady(t), result = h.client.analyzeEnergy(auditQuery), rejected = assert.rejects(result, { name: 'AbortError' });
  h.client.setRunning(true); await rejected;
  assert.deepEqual(h.socket.sent.slice(-2).map(command => command.command), ['energy-audit-cancel', 'start']);
  assert.equal(h.timers.size, 0);
});
