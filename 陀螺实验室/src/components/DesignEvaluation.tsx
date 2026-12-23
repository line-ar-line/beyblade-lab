import { useEffect, useMemo, useState } from 'react';
import { ArrowDownToLine, ArrowUpRight, ChevronDown, ClipboardCheck, LoaderCircle, Search } from 'lucide-react';
import { ROLES } from '../types';
import type { AssemblyConfig, PartDefinition, Role } from '../types';

interface BaselinePart {
  id: string; name: string; role: Role;
  massG: number; heightMm: number; diameterEnvelopeMm: number;
  comZMm: number; radialCOMOffsetMm: number; radiusOfGyrationZMm: number;
  IzzKgM2: number;
}
interface BaselineSnapshot {
  schemaVersion: number; sourcePath: string; sourceSha256: string;
  sourceModifiedAt: string; copiedAt: string; densityGcm3: number; parts: BaselinePart[];
}
interface Props {
  configs: [AssemblyConfig, AssemblyConfig] | null;
  parts: PartDefinition[];
  metrics: { massG: number; inertia: number; heightMm: number; radiusMm: number }[];
  onEdit: (index: 0 | 1) => void;
  onInspect: (id: string) => void;
}
const fixed = (n: number, digits = 2) => Number.isFinite(n) ? n.toFixed(digits) : '—';
const scientific = (n: number) => Number.isFinite(n) ? n.toExponential(3) : '—';

export default function DesignEvaluation({ configs, parts, metrics, onEdit, onInspect }: Props) {
  const [baseline, setBaseline] = useState<BaselineSnapshot | null>(null);
  const [error, setError] = useState('');
  const [request, setRequest] = useState(0);
  const [role, setRole] = useState<Role | 'all'>('all');
  const [query, setQuery] = useState('');
  const available = useMemo(() => new Set(parts.map(part => part.id)), [parts]);

  useEffect(() => {
    const controller = new AbortController();
    setError('');
    fetch('/data/research/baseline-properties.json', { signal: controller.signal }).then(async response => {
      if (!response.ok) throw new Error(`基线物性读取失败（${response.status}）。`);
      const data = await response.json() as BaselineSnapshot;
      if (data.schemaVersion !== 1 || !Array.isArray(data.parts) || !Number.isFinite(data.densityGcm3)) throw new Error('基线物性文件格式不正确。');
      if (!controller.signal.aborted) setBaseline(data);
    }).catch(caught => {
      if (!controller.signal.aborted) setError(caught instanceof Error ? caught.message : '基线物性读取失败。');
    });
    return () => controller.abort();
  }, [request]);

  const rows = useMemo(() => baseline?.parts.filter(part => available.has(part.id) && (role === 'all' || part.role === role) && `${part.id} ${part.name}`.toLowerCase().includes(query.trim().toLowerCase())) || [], [baseline, available, role, query]);

  return <section className="design-evaluation" aria-label="设计评估">
    <div className="evaluation-heading"><div><span className="eyebrow">DESIGN EVALUATION</span><h1>设计评估</h1><p>核对当前配件的质量、尺寸与惯量，支持实物测量校准。</p></div><span className="evaluation-status"><ClipboardCheck size={14} />当前配件物性</span></div>

    <div className="evaluation-assemblies">{([0, 1] as const).map(index => {
      const config = configs?.[index];
      const calibrated = config ? ROLES.filter(item => config.massOverridesG?.[config.selections[item.id]] !== undefined).length : 0;
      return <article className={`evaluation-assembly evaluation-assembly-${index}`} key={index}>
        <div className="evaluation-assembly-title"><span className={`pilot-letter pilot-${index}`}>{index ? 'B' : 'A'}</span><div><small>当前模拟输入</small><h2>{config?.name || '正在载入装配…'}</h2></div><button className="icon-button" type="button" aria-label={`编辑陀螺${index ? 'B' : 'A'}质量与装配`} disabled={!config} onClick={() => onEdit(index)}><ArrowUpRight size={17} /></button></div>
        <dl><div><dt>组合质量</dt><dd>{fixed(metrics[index]?.massG)}<small>g</small></dd></div><div><dt>组合总高</dt><dd>{fixed(metrics[index]?.heightMm)}<small>mm</small></dd></div><div><dt>绕装配轴惯量 Izz</dt><dd className="small-value">{scientific(metrics[index]?.inertia)}<small>kg·m²</small></dd></div></dl>
        {config && <p>{parts.find(p => p.id === config.selections.ring)?.name} · {config.selections.weight ? 'SKF AS3047 × 2' : '未装钢片'}</p>}
        <p>{calibrated ? `${calibrated}/${Object.values(config?.selections ?? {}).filter(Boolean).length} 个配件使用实测质量。` : '质量按各自材料密度估算，可在装配台逐件校准。'}</p>
      </article>;
    })}</div>

    <section className="evaluation-experiment" aria-labelledby="experiment-plan-title">
      <div className="section-title"><h2 id="experiment-plan-title">实物对照实验</h2><ClipboardCheck size={17} /></div>
      <ol>
        <li><b>先称零件，再核对整机</b><p>将双片槽环体和两片钢片分开称重，分别录入环体质量和两片合计质量。组装后再称一次，核对整机质量。</p></li>
        <li><b>先标定单陀螺衰减</b><p>固定陀尖与场地，建议按 3000 / 4800 / 6000 RPM 各做 5 次，记录实际初始转速、转速随时间变化和倾倒时间。先调阻尼与摩擦，再做碰撞比较。</p></li>
        <li><b>一次只替换一个因素</b><p>以一套装配为对照，先比较战斗环，再比较陀尖。每对方案建议做 10 组配对试验，交换 A/B 位置，使用相同的实测发射条件与预先规定的终止条件。</p></li>
        <li><b>检查数值与参数敏感性</b><p>用无画面批处理核对时间步长收敛，再分别改变测量误差范围内的质量、初始转速与摩擦。若结论随小扰动翻转，应增加测量和重复次数。</p></li>
      </ol>
      <p className="micro-copy">以上次数用于试运行。对战差异与重复波动确定后，再决定正式样本量。中空或明显偏心的实物还需核对重心和惯量；质量校准不能修复内部质量分布。</p>
    </section>

    <section className="evaluation-pending" aria-label="对战评估进展"><ClipboardCheck size={25} /><div><h3>对战选型结果待验证</h3><p>目前没有足以指导实物选型的可靠对战结论。B、R、T 研究系列已撤下，旧研究矩阵已归档。</p></div></section>

    <section className="evaluation-baseline" aria-labelledby="baseline-title">
      <div className="evaluation-baseline-heading"><div><h2 id="baseline-title">零件基线物性</h2><p>实心 PLA {fixed(baseline?.densityGcm3 ?? 1.24)} g/cm³ · 钢片 7.85 g/cm³ · 环体与两片钢片分列</p></div><a className="quiet-button" href="/data/research/baseline-properties.csv" download><ArrowDownToLine size={13} />下载原始 CSV</a></div>
      <div className="evaluation-filters"><label className="search-field"><Search size={14} /><input aria-label="搜索基线物性零件" placeholder="搜索零件名称或 ID" value={query} onChange={event => setQuery(event.currentTarget.value)} /></label><label className="evaluation-role-filter"><select aria-label="筛选基线物性类型" value={role} onChange={event => setRole(event.currentTarget.value as Role | 'all')}><option value="all">全部配件</option>{ROLES.map(item => <option value={item.id} key={item.id}>{item.label}</option>)}</select><ChevronDown size={12} /></label><span>{rows.length} / {baseline?.parts.length ?? 0} 件</span></div>
      {error ? <div className="evaluation-data-message" role="alert"><p>{error}</p><button className="quiet-button" type="button" onClick={() => setRequest(value => value + 1)}>重新读取</button></div> : !baseline ? <div className="evaluation-data-message" role="status"><LoaderCircle size={19} /><p>正在读取零件基线物性…</p></div> : <>
        <div className="evaluation-table-scroll" tabIndex={0} role="region" aria-label="基线物性表，可横向滚动"><table className="evaluation-table"><thead><tr><th scope="col">零件</th><th scope="col">质量 <small>g</small></th><th scope="col">高度 <small>mm</small></th><th scope="col">包络直径 <small>mm</small></th><th scope="col">质心 Z <small>mm</small></th><th scope="col">径向偏心 <small>mm</small></th><th scope="col">回转半径 kz <small>mm</small></th><th scope="col">Izz <small>kg·m²</small></th></tr></thead><tbody>{rows.map(part => <tr key={part.id}><th scope="row"><button type="button" disabled={!available.has(part.id)} onClick={() => onInspect(part.id)}><b>{part.name}</b><small>{part.id}</small></button></th><td>{fixed(part.massG, 3)}</td><td>{fixed(part.heightMm)}</td><td>{fixed(part.diameterEnvelopeMm)}</td><td>{fixed(part.comZMm, 3)}</td><td>{fixed(part.radialCOMOffsetMm, 4)}</td><td>{fixed(part.radiusOfGyrationZMm, 3)}</td><td>{scientific(part.IzzKgM2)}</td></tr>)}</tbody></table>{rows.length === 0 && <div className="evaluation-data-message"><p>没有匹配的基线零件。</p><button className="quiet-button" type="button" onClick={() => { setQuery(''); setRole('all'); }}>清除筛选</button></div>}</div>
        <p className="evaluation-table-note">表中双片槽版按空槽环体计算。装片后的质量和惯量见上方的 A/B 组合。质心 Z 是各零件的源坐标值，不能直接比较为整机的接地重心高度；kz = √(Izz/m)，描述质量绕轴分布。</p>
        <details className="evaluation-provenance"><summary>数据来源与版本 <ChevronDown size={12} /></summary><dl><div><dt>来源</dt><dd>{baseline.sourcePath}</dd></div><div><dt>源文件时间</dt><dd>{new Date(baseline.sourceModifiedAt).toLocaleString('zh-CN', { hour12: false })}</dd></div><div><dt>SHA-256</dt><dd>{baseline.sourceSha256}</dd></div></dl><a href="/data/research/baseline-properties.json" download>下载带来源信息的 JSON <ArrowDownToLine size={11} /></a></details>
      </>}
    </section>
  </section>;
}
