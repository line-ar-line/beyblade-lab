import type { EnergyAuditStability } from '../lib/energy-audit';

const labels: Record<string, string> = {
  air: '空气 / 角阻尼', groundNormal: '地面法向', groundSliding: '地面滑动',
  groundTorsional: '地面扭转', groundRolling: '地面滚动', wallNormal: '围墙法向',
  wallSliding: '围墙滑动', wallTorsional: '围墙扭转', wallRolling: '围墙滚动',
  opponentNormal: '对手法向', opponentSliding: '对手切向', opponentTorsional: '对手扭转', opponentRolling: '对手滚动',
  rotationJ: '转动能变化', translationJ: '平动能变化', potentialJ: '势能变化', totalJ: '总机械能变化',
  normalNetWorkJ: '法向净功和', frictionNetWorkJ: '摩擦净功和', totalNetWorkJ: '接触净功和',
};
const mJ = (value: number) => (value * 1000).toLocaleString('zh-CN', { maximumFractionDigits: 6 });
const stepLabel = (value: number) => value === 1 ? 'h' : `h/${value}`;

export default function EnergyStability({ stability }: { stability: EnergyAuditStability }) {
  const rows = [
    ...stability.channels.map(row => ({ ...row, label: `陀螺 ${'AB'[row.bodyIndex]} · ${labels[row.key] || row.key}` })),
    ...stability.energyComponents.map(row => ({ ...row, label: `陀螺 ${'AB'[row.bodyIndex]} · ${labels[row.key] || row.key}` })),
    ...stability.pairs.map(row => ({ ...row, label: `接触对 ${row.bodyIndices.map(index => 'AB'[index]).join('/')} · ${labels[row.key] || (row.key.startsWith('workOnBody') ? `对陀螺 ${'AB'[row.bodyIndices[Number(row.key[10])]]} 做功` : row.key)}` })),
  ].sort((a, b) => b.spreadJ / b.toleranceJ - a.spreadJ / a.toleranceJ);
  const active = rows.filter(row => row.minimumJ !== 0 || row.maximumJ !== 0);
  const failures = rows.filter(row => !row.passed);
  const showRows = (items: typeof rows) => <div className="energy-table-scroll"><table className="energy-stability-table"><thead><tr><th scope="col">核对项</th><th scope="col">三级最小 <small>mJ</small></th><th scope="col">三级最大 <small>mJ</small></th><th scope="col">范围 <small>mJ</small></th><th scope="col">允许差 <small>mJ</small></th><th scope="col">检查</th></tr></thead><tbody>{items.map(row => <tr key={row.label}><th scope="row">{row.label}</th><td>{mJ(row.minimumJ)}</td><td>{mJ(row.maximumJ)}</td><td>{mJ(row.spreadJ)}</td><td>{mJ(row.toleranceJ)}</td><td className={row.passed ? 'energy-positive' : 'energy-negative'}>{row.passed ? '通过' : !row.signStable ? '符号变化' : '范围偏大'}</td></tr>)}</tbody></table></div>;

  return <section className="energy-stability" aria-labelledby="energy-stability-title">
    <div className="energy-convergence-heading"><h4 id="energy-stability-title">最细三级稳定范围</h4><b className={stability.passed ? 'energy-positive' : 'energy-negative'}>{stability.passed ? '通过' : '尚未通过'}</b></div>
    <p>比较 {stability.refinements.map(stepLabel).join('、')}。每个来源都以三级最大值减最小值核对，容差仍为 0.001 mJ ＋ 三级结果绝对值最大值的 2%。同时检查双方能量、交换功、符号及收支；只看最后两级接近还不够。</p>
    <p className="energy-reference-note">最差范围 / 允许差：<b>{stability.maxNormalizedSpread.toFixed(2)} 倍</b>。接触启停可使细化结果小幅往返变化，因此不要求每次相邻差都单调缩小；三级结果仍必须共同落入同一允许范围。</p>
    {!stability.residualsPassed && <p className="energy-negative">三级中仍有能量收支残差超过门槛。</p>}
    {!stability.constraintPowerPassed && <p className="energy-negative">接触功率与广义约束功率的核对仍未通过。</p>}
    <p>{failures.length ? `${failures.length} 项尚未通过；以下优先显示范围相对最大的核对项。` : '以下显示范围最接近门槛的核对项，完整记录可展开查看或下载 JSON。'}</p>
    {showRows(active.slice(0, Math.max(4, Math.min(failures.length, 8))))}
    <details className="energy-channel-check"><summary>查看全部 {rows.length} 项三级范围与门槛</summary>{showRows(rows)}</details>
    <p>这是当前窗口和模型的有界步长敏感度检查，不是数学上的收敛证明或实物误差界。</p>
  </section>;
}
