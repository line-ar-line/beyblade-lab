const keys = ['air','groundNormal','groundSliding','groundTorsional','groundRolling','wallNormal','wallSliding','wallTorsional','wallRolling','opponentNormal','opponentSliding','opponentTorsional','opponentRolling'];
export function energyAuditReport() {
  const workJ = Object.fromEntries(keys.map(key => [key, 0]));
  Object.assign(workJ, { air: -.01, groundSliding: -.02, opponentNormal: -.04 });
  const selected = { bodyIndex: 0, name: 'A',
    initial: { rotationJ: 1, translationJ: .2, potentialJ: .1, totalJ: 1.3 },
    final: { rotationJ: .9, translationJ: .23, potentialJ: .1, totalJ: 1.23 },
    delta: { rotationJ: -.1, translationJ: .03, potentialJ: 0, totalJ: -.07 },
    workJ, totalWorkJ: -.07, residualJ: 0 };
  return { version: 1, bodyIndex: 0, eventTimeSec: .5,
    window: { requestedStartSec: .48, requestedEndSec: .58, startSec: .48, endSec: .58, clipped: false, clippingReason: '' },
    selected, bodies: [selected], pairContacts: [],
    ranking: keys.map(key => ({ key, label: key, workJ: workJ[key], outflowJ: Math.max(0, -workJ[key]) })),
    reliability: { status: 'exploratory', absoluteResidualJ: 0, relativeToEnergyChange: 0, relativeToGrossWork: 0,
      quadratureSensitivityJ: .0001, maximumConstraintPowerMismatchW: .0001, trajectoryMatched: true,
      physicalStepConvergence: false, rankingTentative: true, warnings: ['未验证物理步长收敛'] },
    sampling: { method: 'checkpoint-replay', nativeSamples: 1200, integrator: 'RK4', preset: 'fast', originalBatchingPreserved: true },
    contactBoundary: { start: [{ bodyIndex: 0, ground: true, wall: false, opponent: false }], end: [{ bodyIndex: 0, ground: true, wall: false, opponent: false }] },
    simplifications: [{ name: '刚体', level: 'rigid-body', description: '不模拟弹性变形' }], notes: [] };
}

export function convergedEnergyAuditReport(levelCount = 3) {
  const report = energyAuditReport();
  report.version = 2;
  Object.assign(report.reliability, { status: 'usable', physicalStepConvergence: true, quadratureSensitivityJ: null, trajectorySource: 'refined-replay' });
  Object.assign(report.sampling, { method: 'rk4-stage-augmented-work', originalBatchingPreserved: false, originalRefreshCadencePreserved: true });
  const scalar = value => ({ coarseJ: value, fineJ: value, differenceJ: 0, toleranceJ: 1e-7, passed: true });
  report.convergence = {
    status: 'passed', method: 'common-window-h-refinement', commonWindow: { startSec: .48, endSec: .58 },
    initialStateHash: 'a'.repeat(64), baselineTrajectoryMatched: true, refreshPolicy: 'native-start at original refresh times',
    levels: Array.from({ length: levelCount }, (_, index) => 2 ** index).map(refinement => ({ refinement, nativeSteps: 1200 * refinement, minimumDtSec: 1 / 12000 / refinement,
      maximumDtSec: 1 / 12000 / refinement, computeSeconds: .01, selected: structuredClone(report.selected),
      bodies: structuredClone(report.bodies), pairContacts: [], maximumConstraintPowerMismatchW: 0, maximumStateDifferenceFromOriginal: 0 })),
    comparisons: Array.from({ length: levelCount - 1 }, (_, index) => 2 ** index).map(refinement => ({ coarseRefinement: refinement, fineRefinement: refinement * 2,
      passed: refinement >= 2, trendStable: refinement >= 2, residualsPassed: true, constraintPowerPassed: true, maximumNormalizedDifference: 0,
      channels: keys.map(key => ({ bodyIndex: 0, key, ...scalar(report.selected.workJ[key]), signStable: true })),
      energyComponents: ['rotationJ', 'translationJ', 'potentialJ', 'totalJ'].map(key => ({ bodyIndex: 0, key, ...scalar(report.selected.delta[key]) })), pairs: [] })),
    tolerances: { absoluteJ: 1e-7, relative: .01, absoluteResidualJ: 1e-7, relativeResidual: .01 },
    dominant: { status: 'supported', key: 'opponentNormal', label: '对手法向接触', marginJ: .02, uncertaintyJ: 1e-7, reason: 'validated inside this model' },
    baseline: { selected: structuredClone(report.selected), quadratureMethod: 'RK4-stage' }, notes: [] };
  refreshStability(report);
  return report;
}

export function refreshStability(report) {
  const convergence = report.convergence, levels = convergence.levels.slice(-3), tolerances = convergence.tolerances;
  const scalar = valuesJ => {
    const minimumJ = Math.min(...valuesJ), maximumJ = Math.max(...valuesJ), magnitude = Math.max(...valuesJ.map(Math.abs));
    const spreadJ = maximumJ - minimumJ, toleranceJ = tolerances.absoluteJ + tolerances.relative * magnitude;
    const signStable = minimumJ >= 0 || maximumJ <= 0 || magnitude <= tolerances.absoluteJ;
    return { valuesJ, minimumJ, maximumJ, spreadJ, toleranceJ, signStable, passed: signStable && spreadJ <= toleranceJ };
  };
  const channels = keys.map(key => ({ bodyIndex: 0, key, ...scalar(levels.map(level => level.bodies[0].workJ[key])) }));
  const energyComponents = ['rotationJ', 'translationJ', 'potentialJ', 'totalJ'].map(key => ({ bodyIndex: 0, key, ...scalar(levels.map(level => level.bodies[0].delta[key])) }));
  convergence.stability = { method: 'finest-three-level-envelope', refinements: levels.map(level => level.refinement),
    passed: true, maxNormalizedSpread: Math.max(...[...channels, ...energyComponents].map(row => row.spreadJ / row.toleranceJ)),
    residualsPassed: true, constraintPowerPassed: true, channels, energyComponents, pairs: [] };
}
