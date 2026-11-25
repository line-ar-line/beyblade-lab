import type { AirDragSettings, ArenaSettings } from '../types';

export function effectiveAirDrag(arena: Pick<ArenaSettings, 'spinDrag' | 'airDrag'>): AirDragSettings {
  return arena.airDrag ? { ...arena.airDrag } : {
    axialLinear: arena.spinDrag,
    transverseLinear: arena.spinDrag,
    axialQuadratic: 0,
    transverseQuadratic: 0,
  };
}

export function restoreAirDrag(value: unknown, strict = false): AirDragSettings | undefined {
  if (value === undefined) return undefined;
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    if (strict) throw new Error('空气阻力参数必须包含四个非负系数。');
    return undefined;
  }
  const source = value as Record<string, unknown>;
  const result = {} as AirDragSettings;
  for (const key of ['axialLinear', 'transverseLinear', 'axialQuadratic', 'transverseQuadratic'] as const) {
    const next = source[key];
    const max = key.endsWith('Linear') ? 100 : .1;
    if (typeof next !== 'number' || !Number.isFinite(next) || next < 0 || next > max) {
      if (strict) throw new Error(`空气阻力参数 ${key} 必须在 0 至 ${max} 之间。`);
      return undefined;
    }
    result[key] = next;
  }
  return result;
}
