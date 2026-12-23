import type { EnergyAuditReport } from '../lib/energy-audit';
import EnergyStability from './EnergyStability';

const labels: Record<string, string> = {
  air: '空气 / 角阻尼', groundNormal: '地面法向', groundSliding: '地面滑动',
  groundTorsional: '地面扭转', groundRolling: '地面滚动', wallNormal: '围墙法向',
  wallSliding: '围墙滑动', wallTorsional: '围墙扭转', wallRolling: '围墙滚动',
  opponentNormal: '对手法向', opponentSliding: '对手切向', opponentTorsional: '对手扭转', opponentRolling: '对手滚动',
  rotationJ: '转动能变化', translationJ: '平动能变化', potentialJ: '势能变化', totalJ: '总机械能变化',
};
const stepLabel = (refinement: number) => refinement === 1 ? 'h（原步长）' : `h/${refinement}`;
const mJ = (value: number) => (value * 1000).toLocaleString('zh-CN', { maximumFractionDigits: 6 });

export default function EnergyConvergence({ report }: { report: EnergyAuditReport }) {
  const convergence = report.convergence;
  if (report.version !== 2 || !convergence) return null;
  const last = convergence.comparisons.at(-1);
  const channels = last?.channels.filter(row => row.bodyIndex === report.bodyIndex && (row.coarseJ !== 0 || row.fineJ !== 0)) || [];
  const failedEnergy = last?.energyComponents.filter(row => !row.passed) || [];
  const failedPair = last?.pairs.filter(row => !row.passed) || [];
  const failedOther = last?.channels.filter(row => row.bodyIndex !== report.bodyIndex && !row.passed) || [];
  const passed = convergence.status === 'passed';
  const stability = convergence.stability;

  return <section className="energy-convergence" aria-labelledby="energy-convergence-title">
    <div className="energy-convergence-heading"><h3 id="energy-convergence-title">功积分与步长复核</h3><span className={passed ? 'energy-positive' : 'energy-negative'}>{passed ? '本窗口通过逐项筛查' : convergence.status === 'budget-limited' ? '预算内未确认收敛' : '尚未通过逐项筛查'}</span></div>
    <p>功按 RK4 四个阶段的接触力与速度积分。各级从同一检查点出发，使用共同时间窗并固定参数刷新时刻，再分别比较双方的能量变化、各项功和接触对收支。</p>
    <p className="energy-reference-note">原步长 h 用于核对原局；更细步长是独立参考重演。以下主报告使用最细一级结果，没有改写原局。</p>
    <div className="energy-table-scroll"><table className="energy-levels"><thead><tr><th scope="col">步长级别</th><th scope="col">最大步长 <small>μs</small></th><th scope="col">原生步数</th><th scope="col">Δ机械能 <small>mJ</small></th><th scope="col">未闭合量 <small>mJ</small></th><th scope="col">计算 <small>s</small></th></tr></thead><tbody>{convergence.levels.map(level => <tr key={level.refinement}><th scope="row">{stepLabel(level.refinement)}</th><td>{(level.maximumDtSec * 1e6).toFixed(3)}</td><td>{level.nativeSteps.toLocaleString('zh-CN')}</td><td>{mJ(level.selected.delta.totalJ)}</td><td>{mJ(level.selected.residualJ)}</td><td>{level.computeSeconds.toFixed(2)}</td></tr>)}</tbody></table></div>
    {stability && <EnergyStability stability={stability} />}
    <details className="energy-channel-check" open={!stability}><summary>相邻两级诊断{stability ? '（不单独决定结论）' : ''}</summary>
    <div className="energy-comparison-results">{convergence.comparisons.map(comparison => <div key={comparison.fineRefinement}><span>{stepLabel(comparison.coarseRefinement)} 与 {stepLabel(comparison.fineRefinement)}</span><b className={comparison.passed ? 'energy-positive' : 'energy-negative'}>{comparison.passed ? '两级差检查通过' : !comparison.residualsPassed ? '收支残差未过' : !comparison.constraintPowerPassed ? '功率核对未过' : comparison.maximumNormalizedDifference > 1 ? '分项差异偏大' : '差值变化非单调'}</b><small>最差分项差 / 允许差：{comparison.maximumNormalizedDifference.toFixed(2)} 倍</small></div>)}</div>
    {last && <details className="energy-channel-check"><summary>查看 {stepLabel(last.coarseRefinement)} 与 {stepLabel(last.fineRefinement)} 的逐项功差</summary><p>表内显示所选陀螺。总判定同时核对另一枚陀螺、能量分量与接触对；允许差是数值筛查阈值，不是实物误差界。</p><div className="energy-table-scroll"><table><thead><tr><th scope="col">来源</th><th scope="col">较粗级 <small>mJ</small></th><th scope="col">较细级 <small>mJ</small></th><th scope="col">绝对差 <small>mJ</small></th><th scope="col">允许差 <small>mJ</small></th><th scope="col">检查</th></tr></thead><tbody>{channels.map(row => <tr key={row.key}><th scope="row">{labels[row.key] || row.key}</th><td>{mJ(row.coarseJ)}</td><td>{mJ(row.fineJ)}</td><td>{mJ(Math.abs(row.differenceJ))}</td><td>{mJ(row.toleranceJ)}</td><td className={row.passed ? 'energy-positive' : 'energy-negative'}>{row.passed ? '通过' : !row.signStable ? '符号变化' : '差异偏大'}</td></tr>)}</tbody></table></div>
      {(failedEnergy.length > 0 || failedPair.length > 0 || failedOther.length > 0) && <div className="energy-other-checks"><b>其他尚未通过的核对</b><ul>{failedEnergy.map((row, index) => <li key={`energy-${index}`}>陀螺 {'ABCD'[row.bodyIndex]} · {labels[row.key] || row.key}：差 {mJ(Math.abs(row.differenceJ))} mJ，允许 {mJ(row.toleranceJ)} mJ</li>)}{failedOther.map((row, index) => <li key={`other-${index}`}>陀螺 {'ABCD'[row.bodyIndex]} · {labels[row.key] || row.key}：差 {mJ(Math.abs(row.differenceJ))} mJ，允许 {mJ(row.toleranceJ)} mJ</li>)}{failedPair.map((row, index) => <li key={`pair-${index}`}>接触对 {row.bodyIndices.map(value => 'ABCD'[value]).join('/')} · {row.key}：差 {mJ(Math.abs(row.differenceJ))} mJ，允许 {mJ(row.toleranceJ)} mJ</li>)}</ul></div>}
    </details>}
    </details>
    <p className="energy-dominant-reason">{convergence.dominant.reason}</p>
    {passed && (convergence.dominant.marginJ !== 0 || convergence.dominant.uncertaintyJ > 0) ? <p>{stability ? '跨三级的保守领先差为' : '第一与第二净移出项的差为'} {mJ(convergence.dominant.marginJ)} mJ，判断使用的数值余量为 {mJ(convergence.dominant.uncertaintyJ)} mJ。{stability && convergence.dominant.marginJ < 0 ? '负值表示候选与竞争通道的跨级范围重叠。' : ''}{stability ? '主项还需在最细三级保持一致，并越过三级范围与残差余量。' : '误差随细化的趋势也参与筛查。'}</p> : <p>尚未判定主项间隔与数值余量，具体原因见上述说明。</p>}
    <p>通过表示这段轨迹在当前模型内满足所列数值筛查；不证明整场战斗、接触外形或树脂材料损耗已经验证。法向净功仍包含压入与回弹。</p>
  </section>;
}
