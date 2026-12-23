import type { BattleBody, BattleSnapshot, Vec3 } from '../types.ts';

type Quaternion = [number, number, number, number];
export interface DisplayPose { position: Vec3; quaternion: Quaternion }
type PoseSample = Pick<BattleBody, 'position' | 'quaternion' | 'angularVelocity'>;

/** Advance an xyzw orientation using angular velocity in WORLD coordinates. */
function rotate(q: Quaternion, velocity: Vec3 | undefined, seconds: number): Quaternion {
  if (!velocity || !seconds) return q;
  const speed = Math.hypot(...velocity);
  if (speed < 1e-12) return q;
  const scale = Math.sin(speed * seconds / 2) / speed;
  const [x, y, z] = velocity.map(value => value * scale), w = Math.cos(speed * seconds / 2);
  return [w * q[0] + x * q[3] + y * q[2] - z * q[1],
    w * q[1] - x * q[2] + y * q[3] + z * q[0],
    w * q[2] + x * q[1] - y * q[0] + z * q[3],
    w * q[3] - x * q[0] - y * q[1] - z * q[2]];
}

function slerp(a: Quaternion, b: Quaternion, t: number): Quaternion {
  let dot = a.reduce((sum, value, i) => sum + value * b[i], 0);
  const sign = dot < 0 ? -1 : 1;
  dot = Math.min(1, Math.abs(dot));
  const angle = Math.acos(dot), sine = Math.sin(angle);
  const wa = sine < 1e-6 ? 1 - t : Math.sin((1 - t) * angle) / sine;
  const wb = sign * (sine < 1e-6 ? t : Math.sin(t * angle) / sine);
  const q = a.map((value, i) => value * wa + b[i] * wb) as Quaternion;
  const length = Math.hypot(...q);
  return q.map(value => value / length) as Quaternion;
}

/**
 * Display only: interpolate actual endpoints without changing recorded physics.
 * Ordinary quaternion slerp loses full turns at 6000 RPM / 30 Hz. Advancing
 * both endpoint orientations with their measured velocities preserves those
 * turns, then slerp only corrects the small difference between the predictions.
 */
export function interpolateNativePose(previous: PoseSample, current: PoseSample, elapsed: number, fraction: number): DisplayPose | undefined {
  if (!previous.position || !previous.quaternion || !current.position || !current.quaternion) return undefined;
  const t = Math.max(0, Math.min(1, fraction));
  if (t === 0) return { position: previous.position, quaternion: previous.quaternion };
  if (t === 1) return { position: current.position, quaternion: current.quaternion };
  return {
    position: previous.position.map((value, i) => value + (current.position![i] - value) * t) as Vec3,
    quaternion: slerp(rotate(previous.quaternion, previous.angularVelocity, elapsed * t),
      rotate(current.quaternion, current.angularVelocity, -elapsed * (1 - t)), t),
  };
}

/** One received frame of display latency, with no extrapolation past a collision. */
export class NativePosePlayback {
  private previous?: BattleSnapshot;
  private current?: BattleSnapshot;
  private receivedAt = 0;
  private intervalMs = 1000 / 30;
  private playing = false;

  clear() { this.previous = this.current = undefined; this.playing = false; this.receivedAt = 0; }

  push(snapshot: BattleSnapshot, running: boolean, receivedAt: number) {
    // A speed command can echo the same physical state while playback is
    // midway between packets. Keep that display interval instead of jumping
    // to its endpoint and starting it again.
    if (running && this.playing && !snapshot.result && snapshot.time > 0 && snapshot.time === this.current?.time
      && snapshot.bodies.length === this.current.bodies.length) {
      this.current = snapshot;
      return;
    }
    const interval = receivedAt - this.receivedAt;
    this.previous = running && !snapshot.result && this.current && snapshot.time > this.current.time
      && snapshot.bodies.length === this.current.bodies.length && interval > 0 && interval <= 250 ? this.current : undefined;
    this.current = snapshot;
    this.playing = running && !snapshot.result;
    if (this.previous) this.intervalMs = interval;
    this.receivedAt = receivedAt;
  }

  pose(index: number, now: number, running: boolean): DisplayPose | undefined {
    const body = this.current?.bodies[index];
    if (!body?.position || !body.quaternion) return undefined;
    const previous = this.previous?.bodies[index];
    if (!running || !this.playing || !previous || !this.current || !this.previous) return { position: body.position, quaternion: body.quaternion };
    return interpolateNativePose(previous, body, this.current.time - this.previous.time, (now - this.receivedAt) / this.intervalMs);
  }
}
