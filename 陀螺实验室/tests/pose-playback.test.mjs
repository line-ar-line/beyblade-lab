import assert from 'node:assert/strict';
import test from 'node:test';
import { interpolateNativePose, NativePosePlayback } from '../src/viewer/pose-playback.ts';

const near = (actual, expected, epsilon = 1e-10) => actual.forEach((value, i) => assert.ok(Math.abs(value - expected[i]) < epsilon, `${actual} != ${expected}`));
const body = (position, quaternion, angularVelocity = [0, 0, 0]) => ({ position, quaternion, angularVelocity });
const snapshot = (time, position = [0, 0, 0], quaternion = [0, 0, 0, 1]) => ({ time, bodies: [body(position, quaternion)], energy: 1, collisions: 0, events: [] });

test('display interpolation preserves multiple high-speed turns between 30 Hz packets', () => {
  const omega = 6000 * Math.PI / 30, elapsed = 1 / 30, angle = omega * elapsed;
  const previous = body([0, 0, 0], [0, 0, 0, 1], [0, 0, omega]);
  const current = body([.03, 0, 0], [0, 0, Math.sin(angle / 2), Math.cos(angle / 2)], [0, 0, omega]);
  for (const fraction of [.1, .25, .5, .75, .9]) {
    const pose = interpolateNativePose(previous, current, elapsed, fraction);
    near(pose.position, [.03 * fraction, 0, 0]);
    near(pose.quaternion, [0, 0, Math.sin(angle * fraction / 2), Math.cos(angle * fraction / 2)]);
  }
});

test('world angular velocity pre-multiplies a tilted assembly orientation', () => {
  const s = Math.SQRT1_2;
  const previous = body([0, 0, 0], [0, s, 0, s], [Math.PI, 0, 0]);
  const current = body([0, 0, 0], [s, 0, s, 0], [Math.PI, 0, 0]);
  const pose = interpolateNativePose(previous, current, 1, .5);
  near(pose.quaternion, [.5, .5, .5, .5]);
});

test('displayed endpoints stay exact and telemetry poses are never mutated', () => {
  const previous = Object.freeze(body(Object.freeze([0, 0, 0]), Object.freeze([0, 0, 0, 1]), Object.freeze([0, 0, 100])));
  const current = Object.freeze(body(Object.freeze([1, 2, 3]), Object.freeze([0, 0, 1, 0]), Object.freeze([0, 0, 110])));
  assert.equal(interpolateNativePose(previous, current, .1, -.5).quaternion, previous.quaternion);
  assert.equal(interpolateNativePose(previous, current, .1, 2).quaternion, current.quaternion);
  near(interpolateNativePose(previous, current, .1, .5).position, [.5, 1, 1.5]);
  assert.deepEqual(previous.position, [0, 0, 0]);
  assert.deepEqual(current.quaternion, [0, 0, 1, 0]);
});

test('playback fills the space between packets, never predicts beyond the latest physics pose', () => {
  const playback = new NativePosePlayback();
  playback.push(snapshot(0), false, 100);
  playback.push(snapshot(1 / 30, [1, 0, 0]), true, 140);
  near(playback.pose(0, 160, true).position, [.5, 0, 0]);
  near(playback.pose(0, 200, true).position, [1, 0, 0]);
  // A pause must immediately show the actual latest state.
  near(playback.pose(0, 160, false).position, [1, 0, 0]);
});

test('reset, stop, ring-out, and a long transport stall discard interpolation history', () => {
  for (const state of ['reset', 'stop', 'ring-out', 'stall']) {
    const playback = new NativePosePlayback();
    playback.push(snapshot(1), true, 100);
    const next = snapshot(state === 'reset' ? 0 : 2, [1, 0, 0]);
    if (state === 'ring-out') next.result = { reason: 'ring-out', time: 2, loserIndices: [0], message: 'end' };
    playback.push(next, state !== 'stop', state === 'stall' ? 500 : 140);
    near(playback.pose(0, state === 'stall' ? 500 : 140, true).position, [1, 0, 0]);
    playback.clear();
    assert.equal(playback.pose(0, 160, true), undefined);
  }
});

test('same-time command echoes do not restart or skip an active display interval', () => {
  const playback = new NativePosePlayback();
  playback.push(snapshot(1), true, 100);
  playback.push(snapshot(2, [1, 0, 0]), true, 140);
  near(playback.pose(0, 160, true).position, [.5, 0, 0]);
  playback.push(snapshot(2, [1, 0, 0]), true, 160);
  near(playback.pose(0, 160, true).position, [.5, 0, 0]);
  near(playback.pose(0, 180, true).position, [1, 0, 0]);
});

test('pause and resume stay at real poses until the next running interval is available', () => {
  const playback = new NativePosePlayback();
  playback.push(snapshot(1), true, 100);
  playback.push(snapshot(2, [1, 0, 0]), true, 140);
  playback.push(snapshot(2, [1, 0, 0]), false, 160);
  near(playback.pose(0, 160, true).position, [1, 0, 0]);
  playback.push(snapshot(2, [1, 0, 0]), true, 170);
  near(playback.pose(0, 170, true).position, [1, 0, 0]);
  playback.push(snapshot(3, [2, 0, 0]), true, 210);
  near(playback.pose(0, 230, true).position, [1.5, 0, 0]);
});

test('single-top and battle body-count changes show new geometry without stale history', () => {
  const playback = new NativePosePlayback();
  playback.push(snapshot(1), true, 100);
  const battle = snapshot(2, [1, 0, 0]);
  battle.bodies.push(body([2, 0, 0], [0, 0, 0, 1]));
  playback.push(battle, true, 140);
  near(playback.pose(0, 140, true).position, [1, 0, 0]);
  near(playback.pose(1, 140, true).position, [2, 0, 0]);
  playback.push(snapshot(3, [3, 0, 0]), true, 180);
  near(playback.pose(0, 180, true).position, [3, 0, 0]);
  assert.equal(playback.pose(1, 180, true), undefined);
});
