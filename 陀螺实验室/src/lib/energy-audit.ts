export interface EnergyAuditAvailability {
  available: boolean;
  retainedStartTime: number;
  retainedEndTime: number;
  events: { time: number; label: string }[];
  reason?: string;
}

export interface EnergyAuditQuery {
  bodyIndex: 0 | 1;
  eventTimeSec?: number;
  beforeMs: number;
  afterMs: number;
  accuracy?: 'quick' | 'converged';
  maxRefinement?: 4 | 8 | 16 | 32 | 64;
  budgetSeconds?: number;
}

export interface EnergyAuditProgress {
  phase: 'baseline' | 'refinement' | 'comparison';
  refinement: number;
  completedLevels: number;
  totalLevels: number;
  elapsedSeconds: number;
  message: string;
}
export interface EnergyAuditOptions { signal?: AbortSignal; onProgress?: (progress: EnergyAuditProgress) => void }

export interface EnergyTerms { rotationJ: number; translationJ: number; potentialJ: number; totalJ: number }
export const ENERGY_WORK_KEYS = ['air', 'groundNormal', 'groundSliding', 'groundTorsional', 'groundRolling',
  'wallNormal', 'wallSliding', 'wallTorsional', 'wallRolling', 'opponentNormal', 'opponentSliding', 'opponentTorsional', 'opponentRolling'] as const;
export type EnergyWorkKey = typeof ENERGY_WORK_KEYS[number];
export interface BodyEnergyAudit {
  bodyIndex: number;
  name: string;
  initial: EnergyTerms;
  final: EnergyTerms;
  delta: EnergyTerms;
  workJ: Record<EnergyWorkKey, number>;
  totalWorkJ: number;
  residualJ: number;
}
export interface EnergyPairContact {
  bodyIndices: [number, number]; workOnBodiesJ: [number, number]; normalNetWorkJ: number; frictionNetWorkJ: number; totalNetWorkJ: number;
}
export interface EnergyConvergenceScalar {
  coarseJ: number; fineJ: number; differenceJ: number; toleranceJ: number; passed: boolean;
}
export interface EnergyStabilityScalar {
  valuesJ: [number, number, number]; minimumJ: number; maximumJ: number; spreadJ: number; toleranceJ: number; signStable: boolean; passed: boolean;
}
export interface EnergyAuditStability {
  method: 'finest-three-level-envelope';
  refinements: [number, number, number];
  passed: boolean;
  maxNormalizedSpread: number;
  residualsPassed: boolean;
  constraintPowerPassed: boolean;
  channels: (EnergyStabilityScalar & { bodyIndex: number; key: EnergyWorkKey })[];
  energyComponents: (EnergyStabilityScalar & { bodyIndex: number; key: 'rotationJ' | 'translationJ' | 'potentialJ' | 'totalJ' })[];
  pairs: (EnergyStabilityScalar & { bodyIndices: [number, number]; key: string })[];
}
export interface EnergyAuditConvergence {
  status: 'passed' | 'not-converged' | 'budget-limited';
  method: string;
  commonWindow: { startSec: number; endSec: number };
  initialStateHash: string;
  baselineTrajectoryMatched: true;
  refreshPolicy: string;
  levels: { refinement: number; nativeSteps: number; minimumDtSec: number; maximumDtSec: number; computeSeconds: number;
    selected: BodyEnergyAudit; bodies: BodyEnergyAudit[]; pairContacts: EnergyPairContact[];
    maximumConstraintPowerMismatchW: number; maximumStateDifferenceFromOriginal: number }[];
  comparisons: { coarseRefinement: number; fineRefinement: number; passed: boolean; trendStable: boolean; residualsPassed: boolean; constraintPowerPassed: boolean; maximumNormalizedDifference: number;
    channels: (EnergyConvergenceScalar & { bodyIndex: number; key: EnergyWorkKey; signStable: boolean })[];
    energyComponents: (EnergyConvergenceScalar & { bodyIndex: number; key: 'rotationJ' | 'translationJ' | 'potentialJ' | 'totalJ' })[];
    pairs: (EnergyConvergenceScalar & { bodyIndices: [number, number]; key: string })[] }[];
  tolerances: { absoluteJ: number; relative: number; absoluteResidualJ: number; relativeResidual: number };
  dominant: { status: 'supported' | 'undetermined'; key: EnergyWorkKey | null; label: string | null; marginJ: number; uncertaintyJ: number; reason: string };
  baseline: { selected: BodyEnergyAudit; quadratureMethod: 'RK4-stage' };
  stability?: EnergyAuditStability;
  notes: string[];
}
export interface EnergyAuditReport {
  version: 1 | 2;
  bodyIndex: 0 | 1;
  eventTimeSec: number;
  window: { requestedStartSec: number; requestedEndSec: number; startSec: number; endSec: number; clipped: boolean; clippingReason: string };
  selected: BodyEnergyAudit;
  bodies: BodyEnergyAudit[];
  pairContacts: EnergyPairContact[];
  ranking: { key: EnergyWorkKey; label: string; workJ: number; outflowJ: number }[];
  reliability: { status: 'usable' | 'exploratory'; absoluteResidualJ: number; relativeToEnergyChange: number | null;
    relativeToGrossWork: number | null; /** Legacy rectangle/trapezoid diagnostic; null in stage-matched v2. */ quadratureSensitivityJ: number | null; maximumConstraintPowerMismatchW: number;
    trajectoryMatched: boolean; physicalStepConvergence: boolean; rankingTentative: true; warnings: string[];
    trajectorySource?: 'refined-replay';
    tentativeDominantKey?: string | null; leftRectangleDifferenceJ?: number; rightRectangleDifferenceJ?: number; relativeToInitialEnergy?: number | null };
  sampling: { method: string; nativeSamples: number; integrator: string; preset: string; originalBatchingPreserved: boolean; originalRefreshCadencePreserved?: true };
  contactBoundary: { start: EnergyContactBoundary[]; end: EnergyContactBoundary[]; basis?: string };
  simplifications: { name: string; level: string; description: string }[];
  notes: string[];
  convergence?: EnergyAuditConvergence;
}
export interface EnergyContactBoundary { bodyIndex: number; ground: boolean; wall: boolean; opponent: boolean }

const invalid = () => new Error('本机服务返回的能量分析数据不完整或格式不兼容。');
function record(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw invalid();
  return value as Record<string, unknown>;
}
function number(value: unknown): asserts value is number { if (typeof value !== 'number' || !Number.isFinite(value)) throw invalid(); }
function string(value: unknown): asserts value is string { if (typeof value !== 'string') throw invalid(); }
function boolean(value: unknown): asserts value is boolean { if (typeof value !== 'boolean') throw invalid(); }
function list(value: unknown, maximum = 200): unknown[] { if (!Array.isArray(value) || value.length > maximum) throw invalid(); return value; }
function strings(value: unknown) { list(value).forEach(string); }
function index(value: unknown): asserts value is 0 | 1 { if (value !== 0 && value !== 1) throw invalid(); }
function terms(value: unknown) { const item = record(value); for (const key of ['rotationJ', 'translationJ', 'potentialJ', 'totalJ']) number(item[key]); }
function body(value: unknown) {
  const item = record(value); index(item.bodyIndex); string(item.name);
  terms(item.initial); terms(item.final); terms(item.delta);
  const work = record(item.workJ); ENERGY_WORK_KEYS.forEach(key => number(work[key]));
  number(item.totalWorkJ); number(item.residualJ);
}
function pairContacts(value: unknown) {
  list(value, 1).forEach(value => {
    const pair = record(value), indices = list(pair.bodyIndices, 2), work = list(pair.workOnBodiesJ, 2);
    if (indices.length !== 2 || work.length !== 2 || indices[0] === indices[1]) throw invalid();
    indices.forEach(index); work.forEach(number);
    for (const key of ['normalNetWorkJ', 'frictionNetWorkJ', 'totalNetWorkJ']) number(pair[key]);
  });
}
function bodySet(value: unknown, selectedIndex: unknown) {
  const bodies = list(value, 2); if (!bodies.length) throw invalid(); bodies.forEach(body);
  if (!bodies.some(value => record(value).bodyIndex === selectedIndex) || new Set(bodies.map(value => record(value).bodyIndex)).size !== bodies.length) throw invalid();
  return bodies;
}

function convergenceScalar(value: unknown) {
  const scalar = record(value);
  for (const key of ['coarseJ', 'fineJ', 'differenceJ', 'toleranceJ']) number(scalar[key]);
  boolean(scalar.passed);
  if ((scalar.toleranceJ as number) <= 0 || (scalar.differenceJ as number) < 0) throw invalid();
  const expected = Math.abs((scalar.fineJ as number) - (scalar.coarseJ as number));
  const rounding = 1e-10 * Math.max(1, Math.abs(expected), Math.abs(scalar.differenceJ as number));
  if (Math.abs(expected - (scalar.differenceJ as number)) > rounding
    || scalar.passed && Math.abs(scalar.differenceJ as number) > (scalar.toleranceJ as number) * (1 + 1e-9)) throw invalid();
  return scalar;
}
function sameNumber(a: unknown, b: unknown) {
  number(a); number(b);
  if (Math.abs(a - b) > 1e-10 * Math.max(1, Math.abs(a), Math.abs(b))) throw invalid();
}
function sameBody(a: unknown, b: unknown) {
  const first = record(a), second = record(b);
  if (first.bodyIndex !== second.bodyIndex || first.name !== second.name) throw invalid();
  for (const term of ['initial', 'final', 'delta']) for (const key of ['rotationJ', 'translationJ', 'potentialJ', 'totalJ']) sameNumber(record(first[term])[key], record(second[term])[key]);
  for (const key of ENERGY_WORK_KEYS) sameNumber(record(first.workJ)[key], record(second.workJ)[key]);
  sameNumber(first.totalWorkJ, second.totalWorkJ); sameNumber(first.residualJ, second.residualJ);
}

function stabilityScalar(value: unknown, expected: unknown[], tolerances: Record<string, unknown>) {
  const row = record(value), values = list(row.valuesJ, 3);
  if (values.length !== 3) throw invalid(); values.forEach(number);
  for (const key of ['minimumJ', 'maximumJ', 'spreadJ', 'toleranceJ']) number(row[key]);
  boolean(row.signStable); boolean(row.passed);
  values.forEach((value, index) => sameNumber(value, expected[index]));
  const minimum = Math.min(...values as number[]), maximum = Math.max(...values as number[]), spread = maximum - minimum;
  const magnitude = Math.max(...(values as number[]).map(Math.abs));
  const tolerance = (tolerances.absoluteJ as number) + (tolerances.relative as number) * magnitude;
  sameNumber(row.minimumJ, minimum); sameNumber(row.maximumJ, maximum); sameNumber(row.spreadJ, spread); sameNumber(row.toleranceJ, tolerance);
  const signStable = minimum >= 0 || maximum <= 0 || magnitude <= (tolerances.absoluteJ as number);
  if (row.spreadJ as number < 0 || (row.toleranceJ as number) <= 0 || row.signStable !== signStable
    || row.passed && (!signStable || spread > tolerance * (1 + 1e-9))) throw invalid();
  return row;
}

function stability(value: unknown, levels: unknown[], bodyIndices: unknown[], tolerances: Record<string, unknown>) {
  const result = record(value);
  if (result.method !== 'finest-three-level-envelope' || levels.length < 3) throw invalid();
  const finest = levels.slice(-3).map(record), refinements = list(result.refinements, 3);
  if (refinements.length !== 3 || refinements.some((value, i) => value !== finest[i].refinement)) throw invalid();
  boolean(result.passed); boolean(result.residualsPassed); boolean(result.constraintPowerPassed); number(result.maxNormalizedSpread);
  if (result.maxNormalizedSpread < 0) throw invalid();
  const channels = list(result.channels, 26), energies = list(result.energyComponents, 8), pairs = list(result.pairs, 5);
  if (channels.length !== bodyIndices.length * ENERGY_WORK_KEYS.length || energies.length !== bodyIndices.length * 4) throw invalid();
  const rows: Record<string, unknown>[] = [], identifiers = new Set<string>();
  const bodyValues = (bodyIndex: unknown, category: 'workJ' | 'delta', key: string) => finest.map(level => {
    const body = list(level.bodies, 2).find(body => record(body).bodyIndex === bodyIndex);
    return record(record(body)[category])[key];
  });
  channels.forEach(value => {
    const entry = record(value); index(entry.bodyIndex);
    if (!bodyIndices.includes(entry.bodyIndex) || !ENERGY_WORK_KEYS.includes(entry.key as EnergyWorkKey)) throw invalid();
    const id = `${entry.bodyIndex}:${entry.key}`; if (identifiers.has(id)) throw invalid(); identifiers.add(id);
    rows.push(stabilityScalar(entry, bodyValues(entry.bodyIndex, 'workJ', entry.key as string), tolerances));
  });
  identifiers.clear();
  energies.forEach(value => {
    const entry = record(value); index(entry.bodyIndex);
    if (!bodyIndices.includes(entry.bodyIndex) || !['rotationJ', 'translationJ', 'potentialJ', 'totalJ'].includes(entry.key as string)) throw invalid();
    const id = `${entry.bodyIndex}:${entry.key}`; if (identifiers.has(id)) throw invalid(); identifiers.add(id);
    rows.push(stabilityScalar(entry, bodyValues(entry.bodyIndex, 'delta', entry.key as string), tolerances));
  });
  const pairIds = new Set(finest.flatMap(level => list(level.pairContacts, 1).map(pair => list(record(pair).bodyIndices, 2).join(':'))));
  if (pairs.length !== pairIds.size * 5) throw invalid();
  identifiers.clear();
  pairs.forEach(value => {
    const entry = record(value), indices = list(entry.bodyIndices, 2);
    if (indices.length !== 2 || indices[0] === indices[1]) throw invalid(); indices.forEach(index);
    const pairId = indices.join(':'); string(entry.key);
    if (!pairIds.has(pairId) || !['normalNetWorkJ', 'frictionNetWorkJ', 'totalNetWorkJ', 'workOnBody0J', 'workOnBody1J'].includes(entry.key)) throw invalid();
    const id = `${pairId}:${entry.key}`; if (identifiers.has(id)) throw invalid(); identifiers.add(id);
    const values = finest.map(level => {
      const pair = list(level.pairContacts, 1).find(pair => list(record(pair).bodyIndices, 2).join(':') === pairId);
      if (!pair) return 0;
      return entry.key === 'workOnBody0J' ? list(record(pair).workOnBodiesJ, 2)[0]
        : entry.key === 'workOnBody1J' ? list(record(pair).workOnBodiesJ, 2)[1] : record(pair)[entry.key as string];
    });
    rows.push(stabilityScalar(entry, values, tolerances));
  });
  const maximumSpread = Math.max(0, ...rows.map(row => (row.spreadJ as number) / (row.toleranceJ as number)));
  sameNumber(result.maxNormalizedSpread, maximumSpread);
  const residualsPass = finest.every(level => list(level.bodies, 2).every(value => {
    const body = record(value), work = record(body.workJ);
    const gross = ENERGY_WORK_KEYS.reduce((sum, key) => sum + Math.abs(work[key] as number), 0);
    return Math.abs(body.residualJ as number) <= (tolerances.absoluteResidualJ as number) + (tolerances.relativeResidual as number) * gross;
  }));
  const powerPass = finest.every(level => (level.maximumConstraintPowerMismatchW as number) <= 1e-6);
  if (result.residualsPassed && !residualsPass || result.constraintPowerPassed && !powerPass
    || result.passed && (!result.residualsPassed || !result.constraintPowerPassed || maximumSpread > 1 + 1e-9 || rows.some(row => !row.passed || !row.signStable))) throw invalid();
  return result;
}

/** A flag alone cannot promote a legacy or incomplete report into convergence evidence. */
function convergence(value: unknown, report: Record<string, unknown>) {
  const result = record(value);
  if (!['passed', 'not-converged', 'budget-limited'].includes(result.status as string)) throw invalid();
  string(result.method); string(result.refreshPolicy); string(result.initialStateHash);
  if (!/^[a-f0-9]{64}$/i.test(result.initialStateHash) || result.baselineTrajectoryMatched !== true) throw invalid();
  const common = record(result.commonWindow), window = record(report.window);
  number(common.startSec); number(common.endSec);
  if (common.startSec < 0 || common.endSec <= common.startSec || Math.abs(common.startSec - (window.startSec as number)) > 1e-8 || Math.abs(common.endSec - (window.endSec as number)) > 1e-8) throw invalid();
  const reportBodyIndices = list(report.bodies, 2).map(value => record(value).bodyIndex);
  const levels = list(result.levels, 7); if (!levels.length) throw invalid();
  levels.forEach((value, levelIndex) => {
    const level = record(value);
    if (level.refinement !== 2 ** levelIndex) throw invalid();
    for (const key of ['nativeSteps', 'minimumDtSec', 'maximumDtSec', 'computeSeconds', 'maximumConstraintPowerMismatchW', 'maximumStateDifferenceFromOriginal']) number(level[key]);
    if (!Number.isInteger(level.nativeSteps) || (level.nativeSteps as number) < 1 || (level.minimumDtSec as number) <= 0
      || (level.maximumDtSec as number) < (level.minimumDtSec as number) || (level.computeSeconds as number) < 0
      || (level.maximumConstraintPowerMismatchW as number) < 0 || (level.maximumStateDifferenceFromOriginal as number) < 0) throw invalid();
    body(level.selected); if (record(level.selected).bodyIndex !== report.bodyIndex) throw invalid();
    const bodies = bodySet(level.bodies, report.bodyIndex);
    if (bodies.length !== reportBodyIndices.length || bodies.some((body, index) => record(body).bodyIndex !== reportBodyIndices[index])) throw invalid();
    pairContacts(level.pairContacts);
    if (levelIndex > 0) {
      const base = record(levels[0]);
      if (level.nativeSteps !== (base.nativeSteps as number) * (level.refinement as number)) throw invalid();
      sameNumber((level.minimumDtSec as number) * (level.refinement as number), base.minimumDtSec);
      sameNumber((level.maximumDtSec as number) * (level.refinement as number), base.maximumDtSec);
    }
  });
  if (record(levels[0]).maximumStateDifferenceFromOriginal !== 0 || record(report.reliability).trajectoryMatched !== true) throw invalid();
  sameBody(report.selected, record(levels[levels.length - 1]).selected);
  list(report.bodies, 2).forEach((body, index) => sameBody(body, list(record(levels[levels.length - 1]).bodies, 2)[index]));
  const comparisons = list(result.comparisons, 6);
  if (comparisons.length !== levels.length - 1) throw invalid();
  comparisons.forEach((value, comparisonIndex) => {
    const comparison = record(value);
    const coarse = record(levels[comparisonIndex]), fine = record(levels[comparisonIndex + 1]);
    if (comparison.coarseRefinement !== 2 ** comparisonIndex || comparison.fineRefinement !== 2 ** (comparisonIndex + 1)) throw invalid();
    boolean(comparison.passed); boolean(comparison.trendStable); boolean(comparison.residualsPassed); boolean(comparison.constraintPowerPassed); number(comparison.maximumNormalizedDifference);
    if (comparison.maximumNormalizedDifference < 0) throw invalid();
    const channels = list(comparison.channels, 26), energies = list(comparison.energyComponents, 8);
    if (channels.length !== reportBodyIndices.length * ENERGY_WORK_KEYS.length || energies.length !== reportBodyIndices.length * 4) throw invalid();
    const identifiers = new Set<string>();
    channels.forEach(value => {
      const channel = convergenceScalar(value); index(channel.bodyIndex); boolean(channel.signStable);
      if (!reportBodyIndices.includes(channel.bodyIndex) || !ENERGY_WORK_KEYS.includes(channel.key as EnergyWorkKey)) throw invalid();
      const coarseBody = list(coarse.bodies, 2).find(body => record(body).bodyIndex === channel.bodyIndex);
      const fineBody = list(fine.bodies, 2).find(body => record(body).bodyIndex === channel.bodyIndex);
      sameNumber(channel.coarseJ, record(record(coarseBody).workJ)[channel.key as string]);
      sameNumber(channel.fineJ, record(record(fineBody).workJ)[channel.key as string]);
      const id = `${channel.bodyIndex}:${channel.key}`; if (identifiers.has(id)) throw invalid(); identifiers.add(id);
      if (comparison.passed && (!channel.passed || !channel.signStable)) throw invalid();
    });
    identifiers.clear();
    energies.forEach(value => {
      const energy = convergenceScalar(value); index(energy.bodyIndex);
      if (!reportBodyIndices.includes(energy.bodyIndex) || !['rotationJ', 'translationJ', 'potentialJ', 'totalJ'].includes(energy.key as string)) throw invalid();
      const coarseBody = list(coarse.bodies, 2).find(body => record(body).bodyIndex === energy.bodyIndex);
      const fineBody = list(fine.bodies, 2).find(body => record(body).bodyIndex === energy.bodyIndex);
      sameNumber(energy.coarseJ, record(record(coarseBody).delta)[energy.key as string]);
      sameNumber(energy.fineJ, record(record(fineBody).delta)[energy.key as string]);
      const id = `${energy.bodyIndex}:${energy.key}`; if (identifiers.has(id)) throw invalid(); identifiers.add(id);
      if (comparison.passed && !energy.passed) throw invalid();
    });
    list(comparison.pairs, 5).forEach(value => {
      const pair = convergenceScalar(value), indices = list(pair.bodyIndices, 2);
      if (indices.length !== 2 || indices[0] === indices[1]) throw invalid(); indices.forEach(index); string(pair.key);
      if (comparison.passed && !pair.passed) throw invalid();
    });
    if (comparison.passed && (!comparison.trendStable || !comparison.residualsPassed || !comparison.constraintPowerPassed || comparison.maximumNormalizedDifference > 1 + 1e-9)) throw invalid();
  });
  const tolerances = record(result.tolerances);
  for (const key of ['absoluteJ', 'relative', 'absoluteResidualJ', 'relativeResidual']) { number(tolerances[key]); if ((tolerances[key] as number) < 0) throw invalid(); }
  if ((tolerances.absoluteJ as number) <= 0 || (tolerances.absoluteResidualJ as number) <= 0) throw invalid();
  const passed = result.status === 'passed';
  const evidence = result.stability === undefined ? undefined : stability(result.stability, levels, reportBodyIndices, tolerances);
  if (passed && !evidence) throw new Error('精密报告缺少三层稳定性证据，请重启更新后的本机后端再复核。');
  if (passed && !evidence?.passed) throw invalid();
  if (record(report.reliability).physicalStepConvergence !== passed) throw invalid();
  if (record(report.reliability).status !== (passed ? 'usable' : 'exploratory')) throw invalid();
  const dominant = record(result.dominant);
  if (dominant.status !== 'supported' && dominant.status !== 'undetermined') throw invalid();
  for (const key of ['marginJ', 'uncertaintyJ']) number(dominant[key]);
  // A negative conservative gap means the competing cross-level envelopes
  // overlap. Preserve it as evidence for an undetermined result.
  if ((dominant.uncertaintyJ as number) < 0) throw invalid();
  string(dominant.reason);
  if (dominant.status === 'supported') {
    if (!passed || !ENERGY_WORK_KEYS.includes(dominant.key as EnergyWorkKey) || (dominant.marginJ as number) <= 2 * (dominant.uncertaintyJ as number)) throw invalid(); string(dominant.label);
  } else {
    if (dominant.key !== null) throw invalid(); if (dominant.label !== null) string(dominant.label);
  }
  const baseline = record(result.baseline); body(baseline.selected);
  if (record(baseline.selected).bodyIndex !== report.bodyIndex || baseline.quadratureMethod !== 'RK4-stage') throw invalid();
  sameBody(baseline.selected, record(levels[0]).selected);
  strings(result.notes);
}

/** Optional metadata must never make a valid live physics frame fail. */
export function readEnergyAuditAvailability(value: unknown): EnergyAuditAvailability | undefined {
  if (value === undefined) return undefined;
  try {
    const item = record(value);
    boolean(item.available); number(item.retainedStartTime); number(item.retainedEndTime);
    if (item.retainedStartTime < 0 || item.retainedEndTime < item.retainedStartTime) throw invalid();
    const events = list(item.events).map(value => { const event = record(value); number(event.time); string(event.label); return { time: event.time, label: event.label }; });
    if (item.reason !== undefined) string(item.reason);
    return { available: item.available, retainedStartTime: item.retainedStartTime, retainedEndTime: item.retainedEndTime, events, ...(item.reason === undefined ? {} : { reason: item.reason }) };
  } catch {
    return { available: false, retainedStartTime: 0, retainedEndTime: 0, events: [], reason: '本机服务的能量分析元数据格式不兼容。' };
  }
}

export function validateEnergyAuditQuery(query: EnergyAuditQuery) {
  index(query.bodyIndex); number(query.beforeMs); number(query.afterMs);
  if (query.beforeMs < 0 || query.beforeMs > 100 || query.afterMs <= 0 || query.afterMs > 300) throw new Error('碰撞前时间窗须为 0–100 ms，碰撞后时间窗须大于 0 且不超过 300 ms。');
  if (query.eventTimeSec !== undefined) { number(query.eventTimeSec); if (query.eventTimeSec < 0) throw new Error('碰撞时间不能小于 0。'); }
  if (query.accuracy !== undefined && query.accuracy !== 'quick' && query.accuracy !== 'converged') throw new Error('未知能量分析精度。');
  if (query.maxRefinement !== undefined && ![4, 8, 16, 32, 64].includes(query.maxRefinement)) throw new Error('精密分析最大细化倍数须为 4、8、16、32 或 64。');
  if (query.budgetSeconds !== undefined) { number(query.budgetSeconds); if (query.budgetSeconds < 10 || query.budgetSeconds > 120) throw new Error('精密分析计算预算须为 10–120 秒。'); }
}

export function readEnergyAuditProgress(value: unknown): EnergyAuditProgress {
  const progress = record(value);
  if (!['baseline', 'refinement', 'comparison'].includes(progress.phase as string)) throw invalid();
  for (const key of ['refinement', 'completedLevels', 'totalLevels', 'elapsedSeconds']) number(progress[key]);
  if (!Number.isInteger(progress.refinement) || (progress.refinement as number) < 0 || (progress.refinement as number) > 64
    || !Number.isInteger(progress.completedLevels) || !Number.isInteger(progress.totalLevels)
    || (progress.totalLevels as number) < 1 || (progress.totalLevels as number) > 7 || (progress.completedLevels as number) < 0
    || (progress.completedLevels as number) > (progress.totalLevels as number) || (progress.elapsedSeconds as number) < 0) throw invalid();
  string(progress.message);
  return progress as unknown as EnergyAuditProgress;
}

export function readEnergyAuditReport(value: unknown, expectedBodyIndex?: 0 | 1): EnergyAuditReport {
  const item = record(value);
  if (item.version !== 1 && item.version !== 2) throw invalid();
  index(item.bodyIndex); number(item.eventTimeSec);
  if (expectedBodyIndex !== undefined && item.bodyIndex !== expectedBodyIndex) throw invalid();
  const window = record(item.window);
  for (const key of ['requestedStartSec', 'requestedEndSec', 'startSec', 'endSec']) number(window[key]);
  if ((window.startSec as number) < 0 || (window.endSec as number) < (window.startSec as number)) throw invalid();
  boolean(window.clipped); string(window.clippingReason);
  body(item.selected);
  if (record(item.selected).bodyIndex !== item.bodyIndex) throw invalid();
  bodySet(item.bodies, item.bodyIndex); pairContacts(item.pairContacts);
  list(item.ranking, ENERGY_WORK_KEYS.length).forEach(value => {
    const entry = record(value); if (!ENERGY_WORK_KEYS.includes(entry.key as EnergyWorkKey)) throw invalid();
    string(entry.label); number(entry.workJ); number(entry.outflowJ); if (entry.outflowJ < 0) throw invalid();
  });
  const reliability = record(item.reliability);
  if (reliability.status !== 'usable' && reliability.status !== 'exploratory') throw invalid();
  for (const key of ['absoluteResidualJ', 'maximumConstraintPowerMismatchW']) number(reliability[key]);
  if (item.version === 1 || reliability.quadratureSensitivityJ !== null) number(reliability.quadratureSensitivityJ);
  for (const key of ['relativeToEnergyChange', 'relativeToGrossWork']) if (reliability[key] !== null) number(reliability[key]);
  boolean(reliability.trajectoryMatched);
  boolean(reliability.physicalStepConvergence);
  if (item.version === 1 && (reliability.physicalStepConvergence !== false || item.convergence !== undefined)
    || reliability.rankingTentative !== true) throw invalid();
  if (reliability.trajectorySource !== undefined && reliability.trajectorySource !== 'refined-replay') throw invalid();
  if (reliability.tentativeDominantKey !== undefined && reliability.tentativeDominantKey !== null) string(reliability.tentativeDominantKey);
  for (const key of ['leftRectangleDifferenceJ', 'rightRectangleDifferenceJ']) if (reliability[key] !== undefined) number(reliability[key]);
  if (reliability.relativeToInitialEnergy !== undefined && reliability.relativeToInitialEnergy !== null) number(reliability.relativeToInitialEnergy);
  strings(reliability.warnings);
  const sampling = record(item.sampling);
  for (const key of ['method', 'integrator', 'preset']) string(sampling[key]);
  number(sampling.nativeSamples); if (!Number.isInteger(sampling.nativeSamples) || sampling.nativeSamples < 0) throw invalid();
  if (item.version === 1) { if (sampling.originalBatchingPreserved !== true) throw invalid(); }
  else {
    if (sampling.originalBatchingPreserved !== false || sampling.originalRefreshCadencePreserved !== true
      || sampling.integrator !== 'RK4' || sampling.method !== 'rk4-stage-augmented-work' || reliability.trajectorySource !== 'refined-replay') throw invalid();
    convergence(item.convergence, item);
  }
  const contactBoundary = record(item.contactBoundary);
  if (contactBoundary.basis !== undefined) string(contactBoundary.basis);
  for (const side of ['start', 'end']) list(contactBoundary[side], 2).forEach(value => {
    const boundary = record(value); index(boundary.bodyIndex); for (const key of ['ground', 'wall', 'opponent']) boolean(boundary[key]);
  });
  list(item.simplifications).forEach(value => { const entry = record(value); for (const key of ['name', 'level', 'description']) string(entry[key]); });
  strings(item.notes);
  return item as unknown as EnergyAuditReport;
}
