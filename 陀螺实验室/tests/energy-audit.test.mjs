import assert from 'node:assert/strict';
import test from 'node:test';
import { readEnergyAuditAvailability, readEnergyAuditProgress, readEnergyAuditReport, validateEnergyAuditQuery } from '../src/lib/energy-audit.ts';
import { nativeSnapshot } from '../src/lib/native-frame.ts';
import { convergedEnergyAuditReport, energyAuditReport, refreshStability } from './fixtures/energy-audit-report.mjs';

test('optional audit availability reaches telemetry without sharing mutable event records', () => {
  const availability = { available: true, retainedStartTime: .1, retainedEndTime: 1, events: [{ time: .5, label: 'A/B' }] };
  const metadata = readEnergyAuditAvailability(availability);
  assert.deepEqual(metadata, availability);
  metadata.events[0].label = 'edited';
  assert.equal(availability.events[0].label, 'A/B');
  assert.equal(readEnergyAuditAvailability(undefined), undefined);
});

test('malformed optional audit metadata disables analysis without rejecting a live frame', () => {
  const frame = { type: 'frame', requestId: 1, time: 1, running: false, energy: 1, collisions: 0, bodies: [], energyAudit: { available: true, retainedStartTime: NaN } };
  const snapshot = nativeSnapshot(frame);
  assert.equal(snapshot.time, 1);
  assert.equal(snapshot.energyAudit.available, false);
  assert.match(snapshot.energyAudit.reason, /格式/);
});

test('complete audit reports retain signed work, uncertainty flags and nullable relative residuals', () => {
  const report = energyAuditReport();
  report.reliability.relativeToEnergyChange = null;
  const parsed = readEnergyAuditReport(report, 0);
  assert.equal(parsed.selected.workJ.opponentNormal, -.04);
  assert.equal(parsed.reliability.physicalStepConvergence, false);
  assert.equal(parsed.reliability.rankingTentative, true);
  assert.equal(parsed.reliability.relativeToEnergyChange, null);
});

test('wrong-body, nonfinite, incomplete, or falsely strengthened reports cannot be presented', () => {
  for (const change of [r => r.bodyIndex = 1, r => r.selected.workJ.air = Infinity,
    r => delete r.selected.final, r => r.reliability.physicalStepConvergence = true,
    r => r.reliability.rankingTentative = false, r => r.sampling.originalBatchingPreserved = false]) {
    const report = energyAuditReport(); change(report);
    assert.throws(() => readEnergyAuditReport(report, 0), /能量分析数据/);
  }
});

test('queries allow 100/200 ms windows and reject invalid bodies, times and unbounded work', () => {
  validateEnergyAuditQuery({ bodyIndex: 0, eventTimeSec: .5, beforeMs: 20, afterMs: 80 });
  validateEnergyAuditQuery({ bodyIndex: 1, beforeMs: 40, afterMs: 160 });
  for (const query of [{ bodyIndex: 2, beforeMs: 20, afterMs: 80 }, { bodyIndex: 0, beforeMs: -1, afterMs: 80 },
    { bodyIndex: 0, beforeMs: 0, afterMs: 0 }, { bodyIndex: 0, beforeMs: 500, afterMs: 1000 },
    { bodyIndex: 0, eventTimeSec: NaN, beforeMs: 20, afterMs: 80 }]) assert.throws(() => validateEnergyAuditQuery(query));
});

test('v2 convergence keeps stage-matched integration separate from legacy rectangle sensitivity', () => {
  const report = convergedEnergyAuditReport();
  const parsed = readEnergyAuditReport(report, 0);
  assert.equal(parsed.version, 2);
  assert.equal(parsed.reliability.physicalStepConvergence, true);
  assert.equal(parsed.reliability.quadratureSensitivityJ, null);
  assert.equal(parsed.convergence.levels.length, 3);
  assert.equal(parsed.convergence.comparisons[0].passed, false, 'early coarse comparison need not pass');
  assert.equal(parsed.convergence.comparisons[1].trendStable, true);
  assert.equal(parsed.sampling.originalBatchingPreserved, false);
});

test('v2 flags cannot upgrade missing, contradictory or incomplete refinement evidence', () => {
  for (const change of [r => delete r.convergence, r => r.convergence.levels.pop(),
    r => r.convergence.comparisons.at(-1).residualsPassed = false,
    r => r.convergence.comparisons.at(-1).constraintPowerPassed = false,
    r => r.convergence.comparisons.at(-1).channels[0].passed = false,
    r => r.convergence.comparisons.at(-1).channels[0].signStable = false,
    r => r.convergence.comparisons.at(-1).channels.pop(),
    r => r.convergence.comparisons.at(-1).channels[0].differenceJ = 1,
    r => r.convergence.levels[2].refinement = 16,
    r => r.sampling.originalBatchingPreserved = true,
    r => r.convergence.baselineTrajectoryMatched = false]) {
    const report = convergedEnergyAuditReport(); change(report);
    assert.throws(() => readEnergyAuditReport(report), /能量分析数据/);
  }
});

test('cross-level differences stay absolute when a negative signed work becomes more negative', () => {
  const report = convergedEnergyAuditReport();
  report.convergence.levels[1].selected.workJ.air = -.0099999;
  report.convergence.levels[1].bodies[0].workJ.air = -.0099999;
  for (let i = 0; i < report.convergence.comparisons.length; i++) {
    const row = report.convergence.comparisons[i].channels.find(row => row.key === 'air');
    row.coarseJ = report.convergence.levels[i].bodies[0].workJ.air;
    row.fineJ = report.convergence.levels[i + 1].bodies[0].workJ.air;
    row.differenceJ = Math.abs(row.fineJ - row.coarseJ); row.toleranceJ = 1e-6;
    report.convergence.comparisons[i].maximumNormalizedDifference = row.differenceJ / row.toleranceJ;
  }
  refreshStability(report);
  assert.equal(readEnergyAuditReport(report).convergence.status, 'passed');
  report.convergence.comparisons.at(-1).channels.find(row => row.key === 'air').differenceJ *= -1;
  assert.throws(() => readEnergyAuditReport(report), /能量分析数据/);
});

test('an incomplete precision budget is a usable report without a convergence claim or dominant term', () => {
  const report = convergedEnergyAuditReport();
  report.reliability.physicalStepConvergence = false;
  report.reliability.status = 'exploratory';
  report.convergence.status = 'budget-limited';
  report.convergence.levels = report.convergence.levels.slice(0, 1);
  report.convergence.comparisons = [];
  delete report.convergence.stability;
  report.convergence.dominant = { status: 'undetermined', key: null, label: null, marginJ: 0, uncertaintyJ: 0, reason: 'budget' };
  assert.equal(readEnergyAuditReport(report).convergence.status, 'budget-limited');
  report.convergence.dominant.status = 'supported'; report.convergence.dominant.key = 'air'; report.convergence.dominant.label = '空气';
  assert.throws(() => readEnergyAuditReport(report), /能量分析数据/);
});

test('precision queries and progress have bounded work and explicit supported modes', () => {
  validateEnergyAuditQuery({ bodyIndex: 0, beforeMs: 20, afterMs: 80, accuracy: 'converged', maxRefinement: 16, budgetSeconds: 120 });
  for (const extra of [{ accuracy: 'invented' }, { maxRefinement: 128 }, { budgetSeconds: 0 }, { budgetSeconds: 121 }])
    assert.throws(() => validateEnergyAuditQuery({ bodyIndex: 0, beforeMs: 20, afterMs: 80, ...extra }));
  const progress = { phase: 'refinement', refinement: 4, completedLevels: 2, totalLevels: 5, elapsedSeconds: 1, message: '计算 h/4' };
  assert.deepEqual(readEnergyAuditProgress(progress), progress);
  for (const extra of [{ phase: 'fake' }, { completedLevels: 8 }, { totalLevels: 0 }, { elapsedSeconds: Infinity }])
    assert.throws(() => readEnergyAuditProgress({ ...progress, ...extra }));
});

test('bounded h/64 evidence supports seven levels while old adjacent-trend failures remain diagnostic', () => {
  const report = convergedEnergyAuditReport(7);
  report.convergence.comparisons.at(-1).passed = false;
  report.convergence.comparisons.at(-1).trendStable = false;
  const parsed = readEnergyAuditReport(report);
  assert.equal(parsed.convergence.status, 'passed');
  assert.deepEqual(parsed.convergence.stability.refinements, [16, 32, 64]);
  assert.equal(parsed.convergence.comparisons.at(-1).passed, false);
  for (const maxRefinement of [4, 8, 16, 32, 64]) validateEnergyAuditQuery({ bodyIndex: 0, beforeMs: 2, afterMs: 8, maxRefinement });
  readEnergyAuditProgress({ phase: 'refinement', refinement: 64, completedLevels: 6, totalLevels: 7, elapsedSeconds: 80, message: 'h/64' });
  assert.throws(() => readEnergyAuditReport(convergedEnergyAuditReport(8)), /能量分析数据/);
});

test('legacy v2 flags cannot claim the new three-level stability gate', () => {
  const report = convergedEnergyAuditReport(); delete report.convergence.stability;
  assert.throws(() => readEnergyAuditReport(report), /三层稳定性证据.*重启/);
  report.convergence.status = 'not-converged'; report.reliability.physicalStepConvergence = false; report.reliability.status = 'exploratory';
  report.convergence.dominant = { status: 'undetermined', key: null, label: null, marginJ: 0, uncertaintyJ: 0, reason: 'legacy' };
  assert.equal(readEnergyAuditReport(report).convergence.status, 'not-converged');
});

test('three-level stability verifies its source values, range, tolerance, sign and independent balance checks', () => {
  for (const change of [r => r.convergence.stability.refinements = [2, 4, 8],
    r => r.convergence.stability.passed = false, r => r.convergence.stability.channels.pop(),
    r => r.convergence.stability.channels[0].valuesJ[0] += .01,
    r => r.convergence.stability.channels[0].spreadJ = 1,
    r => r.convergence.stability.channels[0].toleranceJ = 1,
    r => r.convergence.stability.channels[0].signStable = false,
    r => r.convergence.stability.maxNormalizedSpread = .5,
    r => r.convergence.stability.residualsPassed = false,
    r => r.convergence.stability.constraintPowerPassed = false,
    r => r.convergence.levels[1].maximumConstraintPowerMismatchW = .1,
    r => r.convergence.levels[1].bodies[0].residualJ = 1,
    r => r.convergence.dominant.marginJ = 0]) {
    const report = convergedEnergyAuditReport(); change(report);
    assert.throws(() => readEnergyAuditReport(report), /能量分析数据/);
  }
});

test('overlapping candidate and competing intervals retain a negative conservative gap without a dominant claim', () => {
  const report = convergedEnergyAuditReport();
  report.convergence.dominant = { status: 'undetermined', key: null, label: null, marginJ: -.0001, uncertaintyJ: .0002, reason: '跨级区间重叠' };
  assert.equal(readEnergyAuditReport(report).convergence.dominant.marginJ, -.0001);
  report.convergence.dominant.uncertaintyJ = -.0002;
  assert.throws(() => readEnergyAuditReport(report), /能量分析数据/);
  report.convergence.dominant.uncertaintyJ = .0002;
  Object.assign(report.convergence.dominant, { status: 'supported', key: 'air', label: '空气' });
  assert.throws(() => readEnergyAuditReport(report), /能量分析数据/);
});
