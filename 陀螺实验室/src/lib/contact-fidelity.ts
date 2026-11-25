import type { AssemblyConfig, BackendStatus, ExperimentMode, PartDefinition } from '../types.ts';

export type ContactFidelity = 'fast' | 'verified';
export interface ContactCapabilities { collisionMethods?: string[]; integrators?: string[]; multiCCD?: boolean[]; nativeCCD?: boolean[]; internalRingContactFilter?: boolean }
export interface CadLoftProfileDescriptor {
  profilePath: string;
  sha256: string;
  units: 'mm';
  sourceStepSha256: string;
  validationPath: string;
  validationSha256: string;
  centerMesh: { meshPath: string; sha256: string; closed: true };
}

export interface PhysicsContactSettings {
  collisionGeometry: {
    method: 'convex' | 'cad-loft'; quality: 'preview' | 'study';
    maxPieces?: number; roles: ['ring']; useCadPartitions: false;
  };
  simulationPrecision: {
    preset: 'preview' | 'study'; baseTimestep: number;
    maxAngleStepDegrees: number; minContactScaleMm: number;
    integrator: 'RK4' | 'implicitfast';
    multiCCD: false;
    nativeCCD: true;
  };
  diagnosticsLevel: 'none';
  internalRingContactFilter: { enabled: boolean; probeDistanceM: 0.000001 };
}

export function restoreContactFidelity(value: unknown, strict = false): ContactFidelity {
  if (value === undefined || value === 'fast') return 'fast';
  if (value === 'verified') return 'verified';
  if (strict) throw new Error('接触精度必须为 fast（快速预览）或 verified（CAD 外缘细分）。');
  return 'fast';
}

export function restoreInternalRingContactFilter(value: unknown, strict = false): boolean {
  if (value === undefined) return false;
  if (typeof value === 'boolean') return value;
  if (strict) throw new Error('内部切面过滤必须为布尔值。');
  return false;
}

/** A pre-upgrade/HMR ready state may confirm geometry without confirming the new model. */
export function hasVerifiedNativeContactStatus(status: Pick<BackendStatus, 'contactFidelity' | 'integrator' | 'multiCCD' | 'nativeCCD'>): boolean {
  return status.contactFidelity === 'verified' && status.integrator === 'RK4' && status.multiCCD === false && status.nativeCCD === true;
}

/** Only builds an explicit request; capability checks must run before sending. */
export function physicsContactSettings(fidelity: ContactFidelity, filterInternalFaces = false): PhysicsContactSettings {
  if (filterInternalFaces && fidelity !== 'verified') throw new Error('内部切面过滤需要 CAD 外缘细分模式。');
  const verified = fidelity === 'verified';
  return {
    collisionGeometry: {
      method: verified ? 'cad-loft' : 'convex', quality: verified ? 'study' : 'preview',
      ...(verified ? { maxPieces: 128 } : {}), roles: ['ring'], useCadPartitions: false,
    },
    simulationPrecision: {
      preset: verified ? 'study' : 'preview', baseTimestep: 1 / 12000,
      maxAngleStepDegrees: verified ? 1 : 3, minContactScaleMm: 1.2,
      integrator: 'RK4',
      multiCCD: false,
      nativeCCD: true,
    },
    diagnosticsLevel: 'none',
    internalRingContactFilter: { enabled: filterInternalFaces, probeDistanceM: 0.000001 },
  };
}

const object = (value: unknown): value is Record<string, unknown> => !!value && typeof value === 'object' && !Array.isArray(value);
const hash = (value: unknown): value is string => typeof value === 'string' && /^[a-f0-9]{64}$/i.test(value);
const path = (value: unknown): value is string => typeof value === 'string' && value.startsWith('/') && value.length > 1;

/** The backend performs file/hash/CAD checks; this only checks declared support. */
export function hasCadLoftProfile(part: PartDefinition | undefined): boolean {
  const descriptor: unknown = (part as PartDefinition & { nativeOuterLoftProfile?: unknown } | undefined)?.nativeOuterLoftProfile;
  if (!object(descriptor) || !object(descriptor.centerMesh)) return false;
  return descriptor.units === 'mm' && path(descriptor.profilePath) && hash(descriptor.sha256) &&
    hash(descriptor.sourceStepSha256) && path(descriptor.validationPath) && hash(descriptor.validationSha256) &&
    path(descriptor.centerMesh.meshPath) && hash(descriptor.centerMesh.sha256) && descriptor.centerMesh.closed === true;
}

/** Keep the requested mode intact; an unsupported mode blocks, never downgrades. */
export function contactFidelityUnavailableReason(
  fidelity: ContactFidelity,
  configs: [AssemblyConfig, AssemblyConfig],
  parts: PartDefinition[],
  experiment: ExperimentMode,
  capabilities?: ContactCapabilities,
  filterInternalFaces = false,
): string | null {
  if (!capabilities?.integrators?.includes('RK4')) {
    return '当前物理服务尚不支持所需的 RK4 积分。请更新或重启本机服务。';
  }
  if (!capabilities.multiCCD?.includes(false)) {
    return '当前物理服务尚不能确认关闭多点凸体接触。请更新或重启本机服务。';
  }
  if (!capabilities.nativeCCD?.includes(true)) {
    return '当前物理服务尚不能确认原生碰撞检测设置。请更新或重启本机服务。';
  }
  if (filterInternalFaces && fidelity !== 'verified') return '内部切面过滤需要 CAD 外缘细分模式。';
  if (filterInternalFaces && capabilities.internalRingContactFilter !== true) return '当前物理服务尚不支持内部切面过滤，请更新或重启本机服务。';
  if (fidelity === 'fast') {
    return capabilities.collisionMethods?.includes('convex') ? null : '当前物理服务尚不支持快速预览的凸包接触。请更新或重启本机服务。';
  }
  if (!capabilities.collisionMethods?.includes('cad-loft')) {
    return '当前物理服务尚不支持 CAD 外缘细分。请更新或重启本机服务，或选择快速预览。';
  }
  const participating = experiment === 'spin' ? configs.slice(0, 1) : configs;
  const unsupported = participating.flatMap((config, index) => {
    const ring = parts.find(part => part.id === config.selections.ring && part.role === 'ring');
    return hasCadLoftProfile(ring) ? [] : [`陀螺 ${index === 0 ? 'A' : 'B'}：${ring?.name || config.selections.ring}`];
  });
  return unsupported.length ? `${unsupported.join('；')}尚无经过 CAD 验证的细分接触数据。请更换战斗环或选择快速预览。` : null;
}

/** Do not label a requested mode as active until the actual native reply agrees. */
export function verifyNativeContactSettings(fidelity: ContactFidelity, frame: unknown, ringIds: string[], filterInternalFaces = false): void {
  if (!object(frame) || !object(frame.stats) || !object(frame.stats.simulationPrecision)) {
    throw new Error('物理服务未返回实际积分精度，请更新或重启本机服务。');
  }
  const expected = physicsContactSettings(fidelity).simulationPrecision;
  const actual = frame.stats.simulationPrecision;
  for (const [key, value] of Object.entries(expected)) {
    if (actual[key] !== value) throw new Error('物理服务返回的实际积分精度与请求不一致，已停止实验。');
  }
  const filter = frame.stats.internalRingContactFilter;
  if (filterInternalFaces) {
    if (fidelity !== 'verified' || !object(filter) || filter.enabled !== true || filter.active !== true || filter.closed !== false ||
      filter.probeDistanceM !== 0.000001 || !hash(filter.policyHash) || !hash(filter.implementationHash)) {
      throw new Error('物理服务未确认实际启用内部切面过滤，已停止实验。');
    }
  } else if (filter !== undefined && (!object(filter) || filter.enabled !== false || filter.active !== false)) {
    throw new Error('物理服务返回的内部切面过滤设置与请求不一致，已停止实验。');
  }
  if (!Array.isArray(frame.assemblies) || frame.assemblies.length !== ringIds.length || frame.assemblies.some((assembly, index) => {
    if (!object(assembly) || !Array.isArray(assembly.collisionGeometry)) return true;
    const rings = assembly.collisionGeometry.filter(item => object(item) && item.role === 'ring');
    if (rings.length !== 1) return true;
    const ring = rings[0] as Record<string, unknown>;
    if (fidelity === 'fast') return ring.partId !== ringIds[index] || ring.method !== 'convex' || ring.pieces !== 1 || !hash(ring.sourceHash);
    return ring.partId !== ringIds[index] || ring.method !== 'cad-loft' || !hash(ring.geometryHash) ||
      typeof ring.pieces !== 'number' || !Number.isInteger(ring.pieces) || ring.pieces <= 1 || ring.pieces > 128;
  })) throw new Error('物理服务未确认所选战斗环的接触几何，已停止实验。');
}
