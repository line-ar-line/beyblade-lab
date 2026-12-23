import { useEffect, useRef, useState } from 'react';
import { ArrowDownToLine, ChartNoAxesCombined, LoaderCircle, X } from 'lucide-react';
import type { EnergyAuditAvailability, EnergyAuditOptions, EnergyAuditProgress, EnergyAuditQuery, EnergyAuditReport } from '../lib/energy-audit';
import EnergyModelScope from './EnergyModelScope';
import EnergyConvergence from './EnergyConvergence';

interface Props {
  availability?: EnergyAuditAvailability;
  names: string[];
  surface: 'bowl' | 'flat';
  contactFidelity: 'fast' | 'verified';
  analyze: (query: EnergyAuditQuery, options?: EnergyAuditOptions) => Promise<EnergyAuditReport>;
  onClose: () => void;
}

const WORK_LABELS: Record<string, string> = {
  air: '空气 / 角阻尼', groundNormal: '地面法向接触', groundSliding: '地面滑动摩擦',
  groundTorsional: '地面扭转摩擦', groundRolling: '地面滚动摩擦',
  wallNormal: '围墙法向接触', wallSliding: '围墙滑动摩擦',
  wallTorsional: '围墙扭转摩擦', wallRolling: '围墙滚动摩擦',
  opponentNormal: '对手法向接触', opponentSliding: '对手切向接触',
  opponentTorsional: '对手扭转接触', opponentRolling: '对手滚动接触',
};
const mj = (joules: number, signed = false) => {
  const value = joules * 1000;
  const magnitude = Math.abs(value);
  const digits = magnitude >= 100 ? 2 : magnitude >= 1 ? 3 : 5;
  return `${signed && value > 0 ? '+' : ''}${value.toFixed(digits)}`;
};
const ratio = (value: number | null | undefined) => value == null || !Number.isFinite(value) ? '接近抵消，比例不稳定' : `${(value * 100).toFixed(2)}%`;

function download(report: EnergyAuditReport) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' }));
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = `SPIN-LAB-energy-${report.bodyIndex ? 'B' : 'A'}-${report.window.startSec.toFixed(4)}.json`;
  document.body.appendChild(anchor); anchor.click(); anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export default function EnergyAnalysis({ availability, names, surface, contactFidelity, analyze, onClose }: Props) {
  const dialog = useRef<HTMLElement>(null);
  const alive = useRef(true);
  const request = useRef<AbortController | null>(null);
  const [bodyIndex, setBodyIndex] = useState<0 | 1>(0);
  const [event, setEvent] = useState(() => availability?.events.length ? 'latest' : 'current');
  const [duration, setDuration] = useState(10);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [report, setReport] = useState<EnergyAuditReport | null>(null);
  const [progress, setProgress] = useState<EnergyAuditProgress | null>(null);

  useEffect(() => {
    alive.current = true;
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const focusable = () => Array.from(dialog.current?.querySelectorAll<HTMLElement>('button:not(:disabled), a[href], input:not(:disabled), select:not(:disabled), [tabindex="0"]') || []);
    focusable()[0]?.focus();
    const handle = (keyboard: KeyboardEvent) => {
      if (keyboard.key === 'Escape') { keyboard.preventDefault(); onClose(); }
      if (keyboard.key !== 'Tab') return;
      const items = focusable(), first = items[0], last = items[items.length - 1];
      if (!first) { keyboard.preventDefault(); return; }
      if (keyboard.shiftKey && (document.activeElement === first || !dialog.current?.contains(document.activeElement))) { keyboard.preventDefault(); last.focus(); }
      else if (!keyboard.shiftKey && (document.activeElement === last || !dialog.current?.contains(document.activeElement))) { keyboard.preventDefault(); first.focus(); }
    };
    document.addEventListener('keydown', handle);
    return () => { alive.current = false; request.current?.abort(); document.removeEventListener('keydown', handle); previous?.focus(); };
  }, [onClose]);

  function clear() { setReport(null); setError(''); }
  async function calculate() {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    clear(); setBusy(true); setProgress(null);
    try {
      const events = availability?.events || [];
      const beforeMs = duration * .2, afterMs = duration * .8;
      const eventTimeSec = event === 'latest' ? (events.length ? Math.max(...events.map(item => item.time)) : undefined) : event === 'current' ? Math.max(availability?.retainedStartTime || 0, (availability?.retainedEndTime || 0) - afterMs / 1000) : Number(event);
      const next = await analyze({ bodyIndex, eventTimeSec, beforeMs, afterMs, accuracy: 'converged', maxRefinement: 64, budgetSeconds: 120 }, {
        signal: controller.signal,
        onProgress: nextProgress => { if (alive.current && request.current === controller) setProgress(nextProgress); },
      });
      if (alive.current && request.current === controller) setReport(next);
    } catch (caught) { if (alive.current && request.current === controller) setError(caught instanceof Error ? caught.message : '能量分析失败，请重新尝试。'); }
    finally { if (alive.current && request.current === controller) { request.current = null; setBusy(false); } }
  }

  const rows = report ? Object.entries(report.selected.workJ).map(([key, workJ]) => ({ key, workJ, label: WORK_LABELS[key] || key })) : [];
  const maximum = Math.max(1e-12, ...rows.map(row => Math.abs(row.workJ)));
  const negative = rows.filter(row => row.workJ < -1e-12).sort((a, b) => a.workJ - b.workJ);
  const convergence = report?.version === 2 ? report.convergence : undefined;
  const usable = convergence ? convergence.status === 'passed' && report?.reliability.physicalStepConvergence === true
    : report?.reliability.status === 'usable' && report.reliability.trajectoryMatched;
  const uncertainty = report ? report.reliability.absoluteResidualJ + (report.reliability.quadratureSensitivityJ ?? 0) : 0;
  const distinguished = convergence ? usable && convergence.dominant.status === 'supported'
    : usable && !!negative[0] && -negative[0].workJ > (negative[1] ? -negative[1].workJ : 0) + 2 * uncertainty;
  const dominantLabel = convergence?.dominant.label || negative[0]?.label;
  const lastComparison = convergence?.comparisons.at(-1);
  const stability = convergence?.stability;
  const maximumWorkDifference = Math.max(0, ...(stability
    ? stability.channels.filter(row => row.bodyIndex === report?.bodyIndex).map(row => row.spreadJ)
    : lastComparison?.channels.filter(row => row.bodyIndex === report?.bodyIndex).map(row => Math.abs(row.differenceJ)) || []));

  return <div className="modal-backdrop energy-backdrop" onMouseDown={mouse => { if (mouse.target === mouse.currentTarget) onClose(); }}>
    <section className="modal energy-modal" ref={dialog} role="dialog" aria-modal="true" aria-labelledby="energy-analysis-title">
      <div className="modal-heading"><div><span className="eyebrow">COLLISION ENERGY</span><h2 id="energy-analysis-title">碰撞能量去了哪里</h2></div><button type="button" className="icon-button" aria-label="关闭碰撞能量分析" onClick={onClose}><X size={20} /></button></div>
      <p className="energy-intro">分析某个陀螺的机械能收支。传给对手、变成平动或抬升，都不能直接算成耗散。原模拟已暂停；计算在独立副本中进行。</p>
      <p className="energy-assumption">结果针对当前模拟参数；未称重和标定接触参数时，不代表树脂实物的损耗比例。</p>
      <div className="energy-controls">
        <label><span>分析对象</span><select aria-label="能量分析对象" disabled={busy} value={bodyIndex} onChange={change => { setBodyIndex(Number(change.target.value) as 0 | 1); clear(); }}>{names.map((name, index) => <option key={index} value={index}>陀螺 {index ? 'B' : 'A'} · {name}</option>)}</select></label>
        <label><span>分析位置</span><select aria-label="能量分析碰撞" disabled={busy} value={event} onChange={change => { setEvent(change.target.value); clear(); }}><option value="latest" disabled={!availability?.events.length}>最近一次已记录碰撞</option>{availability?.events.map(item => <option key={item.time} value={String(item.time)}>{item.time.toFixed(4)} s · {item.label}</option>)}<option value="current">当前暂停时刻之前</option></select></label>
        <label><span>请求窗口</span><select aria-label="能量分析窗口" disabled={busy} value={duration} onChange={change => { setDuration(Number(change.target.value)); clear(); }}><option value={10}>10 ms（前 2 / 后 8）</option><option value={100}>100 ms（前 20 / 后 80）</option><option value={200}>200 ms（前 40 / 后 160）</option></select></label>
      </div>
      <div className="energy-run"><button type="button" className="primary-button" disabled={busy || !availability?.available} onClick={() => void calculate()}>{busy ? <LoaderCircle size={17} className="energy-spinner" /> : <ChartNoAxesCombined size={17} />}{busy ? '正在精密复核…' : '精密复核能量收支'}</button>{busy && <button type="button" className="quiet-button energy-cancel" onClick={() => request.current?.abort()}>取消复核</button>}{availability?.available ? <p>保留区间 {availability.retainedStartTime.toFixed(3)}–{availability.retainedEndTime.toFixed(3)} s；碰撞时间来自原局接触记录。窗口会裁剪到已有轨迹。</p> : <p>{availability?.reason || '请先运行一段对战；若服务尚未支持能量分析，请重启新版后端。'}</p>}</div>
      {busy && <div role="status" className="energy-working"><p>{progress?.message || '正在核对原局，再逐级缩小步长。计算只在暂停后的副本中进行。'}</p>{progress && <><progress aria-label="步长复核进度" max={progress.totalLevels} value={progress.completedLevels} /><p>已完成 {progress.completedLevels} / {progress.totalLevels} 级 · 当前 h/{progress.refinement} · {progress.elapsedSeconds.toFixed(1)} s</p></>}</div>}
      {error && <p role="alert" className="energy-error">{error}</p>}

      {report && <div className="energy-results">
        <div className="energy-result-heading"><div><h3>陀螺 {report.bodyIndex ? 'B' : 'A'} · {report.window.startSec.toFixed(4)}–{report.window.endSec.toFixed(4)} s</h3><p>所有能量以 mJ 显示；负功表示能量从该陀螺移出，正功表示移入。</p></div><button type="button" className="quiet-button" onClick={() => download(report)}><ArrowDownToLine size={15} />下载分析 JSON</button></div>
        {convergence && <p className="energy-reference-note">主报告取最细步长的参考重演；原局 h 级另行逐位核对，原模拟没有改变。</p>}
        {report.window.clipped && <p className="energy-caveat">窗口已裁剪：{report.window.clippingReason || '只使用当前保留且已实际运行的轨迹。'}</p>}
        {(report.contactBoundary.start.some(boundary => boundary.opponent) || report.contactBoundary.end.some(boundary => boundary.opponent)) && <p className="energy-caveat">窗口起点或终点仍与对手接触，尚不是完整分离的碰撞区间，法向净功尤其受窗口边界影响。</p>}
        <div className="energy-deltas">{([['rotationJ', '转动能变化'], ['translationJ', '平动能变化'], ['potentialJ', '重力势能变化'], ['totalJ', '总机械能变化']] as const).map(([key, label]) => <div key={key}><span>{label}</span><b className={report.selected.delta[key] < 0 ? 'energy-negative' : 'energy-positive'}>{mj(report.selected.delta[key], true)}<small>mJ</small></b></div>)}</div>
        <div className={`energy-judgement ${usable ? 'energy-usable' : ''}`}><b>{convergence ? usable ? distinguished ? '本窗口主项得到步长复核支持' : '步长筛查通过，主项仍无法区分' : '尚未确认收敛，暂不判断主导项' : '原步长估计，尚未完成步长复核'}</b><p>{distinguished ? `在当前模型与窗口内，${convergence ? '较细参考重演支持' : '暂估'}最大的净移出项为“${dominantLabel}”，不等于该项全部变成热。` : '需要结合接触双方做功、窗口边界和积分误差判断；这里不把单体机械能下降全部记为耗散。'}</p><p>窗口可能包含多次碰撞和碰撞后的地面耗能，不能直接等同于某次碰撞的瞬时损失。</p></div>
        <EnergyConvergence report={report} />
        <section className="energy-work-section"><h3>单体各来源做功</h3><div className="energy-work-chart" role="group" aria-label="单个陀螺的各项接触与阻尼净功，负值移出，正值移入">{rows.map(row => <div className="energy-work-row" key={row.key}><span>{row.label}</span><div className="energy-bar-track"><i className={row.workJ < 0 ? 'energy-bar-negative' : 'energy-bar-positive'} style={{ width: `${Math.abs(row.workJ) / maximum * 100}%` }} /></div><b className={row.workJ < 0 ? 'energy-negative' : 'energy-positive'}>{mj(row.workJ, true)}</b></div>)}</div><p>法向项包含软接触压入与回弹的净作用，不能直接命名为材料阻尼损失。对手切向项对单体也可能为正，表示接触向它传入能量。</p></section>
        {report.pairContacts.length > 0 && <section className="energy-pair-section"><h3>接触双方核对</h3><div className="energy-table-scroll"><table><thead><tr><th scope="col">接触对</th><th scope="col">对第一枚做功</th><th scope="col">对第二枚做功</th><th scope="col">法向净功和</th><th scope="col">摩擦净功和</th></tr></thead><tbody>{report.pairContacts.map(pair => <tr key={pair.bodyIndices.join('-')}><th scope="row">{pair.bodyIndices.map(index => `陀螺 ${'ABCD'[index]}`).join(' / ')}</th><td>{mj(pair.workOnBodiesJ[0], true)}</td><td>{mj(pair.workOnBodiesJ[1], true)}</td><td>{mj(pair.normalNetWorkJ, true)}</td><td>{mj(pair.frictionNetWorkJ, true)}</td></tr>)}</tbody></table></div><p>一方做负功、另一方做正功，可以看出能量传递。双方摩擦净功和的负值是本模型摩擦机械耗能的估计；法向净功和还受软接触储能与释放影响。不能唯一分配成每枚陀螺各自的“热损耗”。</p></section>}
        <section className="energy-quality"><h3>收支与误差检查</h3><p className="energy-equation">Δ机械能 {mj(report.selected.delta.totalJ, true)} ＝ 各项净功 {mj(report.selected.totalWorkJ, true)} ＋ 未闭合量 {mj(report.selected.residualJ, true)} mJ</p><dl><div><dt>未闭合量绝对值</dt><dd>{mj(report.reliability.absoluteResidualJ)} mJ</dd></div><div><dt>相对机械能净变化</dt><dd>{ratio(report.reliability.relativeToEnergyChange)}</dd></div><div><dt>相对各项功绝对值之和</dt><dd>{ratio(report.reliability.relativeToGrossWork)}</dd></div><div><dt>{stability ? '最细三级的分项功最大范围' : convergence ? '最细两级的分项功最大差' : '采样积分敏感度'}</dt><dd>{convergence ? lastComparison ? `${mj(maximumWorkDifference)} mJ` : '尚无两级可比较' : report.reliability.quadratureSensitivityJ === null ? '未单独估计' : `${mj(report.reliability.quadratureSensitivityJ)} mJ`}</dd></div><div><dt>{convergence ? '基准 h 与原局核对' : '原局轨迹核对'}</dt><dd>{report.reliability.trajectoryMatched ? '匹配' : '未通过'}</dd></div><div><dt>功率取样计数</dt><dd>{report.sampling.nativeSamples.toLocaleString('zh-CN')} 次 · {report.sampling.integrator}</dd></div></dl><p>{convergence ? '功使用与推进一致的 RK4 四阶段权重累计。跨步长差异同时包含轨迹与离散积分影响，不是独立的纯求积误差；未闭合量也不是未知热损耗。' : '未闭合量含离散积分与功采样误差，不能当成未知热损耗。起点采样的敏感度比较不是物理时间步收敛验证。'}收支闭合与步长筛查不能代替材料实验验证。</p>{report.reliability.warnings.length > 0 && <ul>{report.reliability.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>}</section>
      </div>}
      <EnergyModelScope surface={surface} contactFidelity={contactFidelity} />
    </section>
  </div>;
}
