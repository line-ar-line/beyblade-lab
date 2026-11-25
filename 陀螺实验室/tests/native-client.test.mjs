import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';
import ts from 'typescript';
import { nativeSnapshot } from '../src/lib/native-frame.ts';
import * as contactFidelity from '../src/lib/contact-fidelity.ts';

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
    window: { setTimeout: callback => { const id = ++nextTimer; timers.set(id, callback); return id; } },
    clearTimeout: id => timers.delete(id),
    require: name => {
      if (name === './native-frame') return { nativeSnapshot };
      if (name === './contact-fidelity') return contactFidelity;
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
    client, frames, statuses, errors,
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
