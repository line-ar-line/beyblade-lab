import type { BattleBody, BattleSnapshot, Vec3 } from '../types.ts';
import { readEnergyAuditAvailability } from './energy-audit.ts';

interface NativeBody {
  position: number[]; quaternion: number[]; angularVelocity: number[];
  linearVelocity: number[]; rpm?: number; tilt?: number; active?: boolean; collisions?: number;
  toppled?: boolean; contactState?: 'tip' | 'upper-body' | 'airborne'; outOfBounds?: boolean;
}
export interface NativeFrame {
  type: 'ready' | 'frame'; requestId: number; time: number; running: boolean;
  bodies: NativeBody[]; collisions: number; energy: number;
  events?: {time: number; text: string}[];
  stats?: BattleSnapshot['stats'] & { realTimeFactor?: number }; diagnostics?: string[];
  result?: BattleSnapshot['result'];
  energyAudit?: unknown;
}

function finiteVector(value: number[], length: number) {
  return Array.isArray(value) && value.length === length && value.every(Number.isFinite);
}

/** MuJoCo streams wxyz; Three.js renders xyzw. No dynamics are computed here. */
export function nativeSnapshot(frame: NativeFrame): BattleSnapshot {
  if (!Number.isFinite(frame.time) || !Number.isFinite(frame.energy) || !Array.isArray(frame.bodies)) throw new Error('本机物理服务返回了无效状态。');
  const bodies: BattleBody[] = frame.bodies.map(body => {
    if (!finiteVector(body.position, 3) || !finiteVector(body.quaternion, 4) || !finiteVector(body.angularVelocity, 3) || !finiteVector(body.linearVelocity, 3)) throw new Error('本机物理姿态数据不完整。');
    const length = Math.hypot(...body.quaternion);
    if (length < 1e-8) throw new Error('本机物理服务返回了无效旋转。');
    const [w, x, y, z] = body.quaternion.map(v => v / length);
    const axis: Vec3 = [2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y)];
    const spin = body.angularVelocity.reduce((sum, value, i) => sum + value * axis[i], 0);
    return {
      x: body.position[0], y: body.position[1], vx: body.linearVelocity[0], vy: body.linearVelocity[1],
      angle: Math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z)), omega: spin,
      active: body.active ?? true, stopped: Math.abs(spin) < Math.PI,
      collisions: body.collisions || 0,
      position: body.position.slice() as Vec3, quaternion: [x, y, z, w],
      angularVelocity: body.angularVelocity.slice() as Vec3,
      linearVelocity: body.linearVelocity.slice() as Vec3,
      tilt: Number.isFinite(body.tilt) ? body.tilt : Math.acos(Math.max(-1, Math.min(1, axis[2]))) * 180 / Math.PI,
      toppled: body.toppled, contactState: body.contactState, outOfBounds: body.outOfBounds,
    };
  });
  return { time: frame.time, bodies, collisions: frame.collisions || 0, energy: frame.energy,
    events: frame.events || [], stats: frame.stats ? { ...frame.stats, rtf: frame.stats.rtf ?? frame.stats.realTimeFactor } : undefined, diagnostics: frame.diagnostics,
    result: frame.result ? { ...frame.result, loserIndices: [...frame.result.loserIndices] } : undefined,
    energyAudit: readEnergyAuditAvailability(frame.energyAudit) };
}

