export type Role = 'body' | 'ring' | 'cap' | 'tip' | 'lock' | 'weight';
export const AS3047_PAIR = 'skf-as3047-pair';
export type Vec3 = [number, number, number];
export type Vec2 = [number, number];
export interface Transform { position: Vec3; rotation: Vec3 }
export interface TipContact {
  profile: 'flat' | 'sphere' | 'mesh' | 'radial-profile' | 'compound'; radiusMm?: number; lowestZMm: number;
  flatRadiusMm?: number; sphereCenterMm?: Vec3; capMaxZMm?: number;
  sphereRadiusMm?: number; cornerRadiusMm?: number; coneShoulderRadiusMm?: number;
  ringPlaneZMm?: number; ringInnerRadiusMm?: number; ringOuterRadiusMm?: number;
  ringCornerRadiusMm?: number; centralProtrusionMm?: number;
  description?: string;
}
export interface PartDefinition {
  id: string; name: string; code: string; role: Role; partNumber: number;
  family: string; historical: boolean; meshUrl: string; stepUrl: string;
  dimensions: Vec3; volumeMm3: number; inertiaZMm5: number; centerOfMass: Vec3;
  radiusMm: number; hull: Vec2[]; color: string; defaultTransform: Transform;
  previewUrl?: string; custom?: boolean; inertiaTensorMm5?: number[][];
  bounds?: [Vec3, Vec3]; geometryEstimated?: boolean; geometryNote?: string;
  originalRingId?: string;
  densityGcm3?: number;
  tipContact?: TipContact;
}
export interface MeshData {
  positions: number[]; indices: number[]; normals?: number[];
  layers?: { vertexStart: number; vertexCount: number; indexStart: number; indexCount: number }[];
  colorBands?: { start: number; count: number; color: string }[];
}
export interface Catalog { parts: PartDefinition[]; assemblyNote: string; units: string }
export interface AssemblyConfig {
  name: string; selections: Record<Role, string>; transforms: Record<Role, Transform>;
  visible: Record<Role, boolean>; density: number;
  massOverridesG?: Record<string, number>;
}
export type WorkspaceMode = 'assembly' | 'library' | 'battle';
export type ExperimentMode = 'battle' | 'spin';
export interface AirDragSettings {
  axialLinear: number; transverseLinear: number;
  axialQuadratic: number; transverseQuadratic: number;
}
export interface ArenaSettings {
  surface: 'bowl' | 'flat'; radius: number; bowlDepth: number; wallHeight: number;
  friction: number; collisionFriction: number; restitution: number; spinDrag: number;
  torsionalFriction: number; rollingFriction: number;
  airDrag?: AirDragSettings;
}
export interface LaunchSettings {
  rpm: number; direction: 1 | -1; speed: number; angle: number; x: number; y: number;
  tilt?: number; tiltAzimuth?: number; nutation?: number; heightMm?: number;
}
export interface PhysicalTop {
  mass: number; inertia: number; radius: number; hull: Vec2[];
  height?: number;
}
export interface BattleBody {
  x: number; y: number; vx: number; vy: number; angle: number; omega: number;
  active: boolean; stopped: boolean; collisions: number;
  position?: Vec3; quaternion?: [number, number, number, number];
  angularVelocity?: Vec3; linearVelocity?: Vec3; tilt?: number;
  toppled?: boolean; contactState?: 'tip' | 'upper-body' | 'airborne'; outOfBounds?: boolean;
}
export interface BattleResult {
  reason: 'ring-out'; time: number; loserIndices: number[]; message: string;
}
export interface BattleSnapshot {
  energyAudit?: import('./lib/energy-audit').EnergyAuditAvailability;
  time: number; bodies: BattleBody[]; collisions: number; energy: number;
  events: {time: number; text: string}[];
  stats?: { engine: string; dt: number; steps: number; computeMs?: number; rtf?: number; ringOutRule?: string;
    simulationPrecision?: { integrator?: 'RK4' | 'implicitfast'; multiCCD?: boolean; nativeCCD?: boolean; [key: string]: unknown };
    internalRingContactFilter?: { enabled: boolean; active: boolean; closed: boolean; probeDistanceM: number;
      policyHash: string; implementationHash: string; culled?: number; rebuilds?: number; [key: string]: unknown } };
  diagnostics?: string[];
  result?: BattleResult;
}
export interface BackendStatus {
  state: 'connecting' | 'ready' | 'running' | 'paused' | 'finished' | 'offline' | 'error';
  message: string; engine?: string; rtf?: number;
  capabilities?: { collisionMethods?: string[]; integrators?: string[]; multiCCD?: boolean[]; nativeCCD?: boolean[]; internalRingContactFilter?: boolean };
  contactFidelity?: 'fast' | 'verified';
  integrator?: 'RK4' | 'implicitfast';
  multiCCD?: boolean;
  nativeCCD?: boolean;
  internalRingContactFilter?: NonNullable<BattleSnapshot['stats']>['internalRingContactFilter'];
}
export const ROLES: { id: Role; label: string; subtitle: string; color: string }[] = [
  {id:'cap',label:'锁轴 / 顶盖',subtitle:'part3',color:'#8fa9c9'},
  {id:'lock',label:'上侧配合件',subtitle:'part5 / part6',color:'#b7c6d6'},
  {id:'ring',label:'战斗环',subtitle:'part2',color:'#f2a85a'},
  {id:'weight',label:'配重钢片',subtitle:'SKF AS3047',color:'#c2cdd9'},
  {id:'body',label:'中心主体',subtitle:'part1',color:'#83aaa7'},
  {id:'tip',label:'底座 / 一体陀尖',subtitle:'part4',color:'#8798bb'},
];
