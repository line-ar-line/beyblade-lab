import { memo, useEffect, useMemo, useRef, useState } from 'react';
import type { ChangeEvent } from 'react';
import { ArrowDownToLine, ChartNoAxesCombined, ChevronDown, FolderOpen, LoaderCircle, RotateCcw } from 'lucide-react';
import { conditionKey, conditionLabel, hasCompletePhysicalSnapshot, matchCounts, parseResearchBatch, parseResearchFiles } from '../lib/research-batches';
import type { BatchIndexEntry, MatchCounts, ResearchBatch } from '../lib/research-batches';

const percentage = (value: number | null) => value === null ? '—' : `${(value * 100).toFixed(1)}%`;
const kindLabel = { smoke: '流程冒烟', pilot: '试运行', research: '研究批次', import: '本机导入' };
function intervalLabel(count: MatchCounts) {
  if (!count.interval) return '不足 2 个 seed 簇';
  if (count.interval.degenerate) return '重采样退化 · 暂不能推断';
  return `${percentage(count.interval.low)}–${percentage(count.interval.high)}`;
}

function BatchEvaluation() {
  const input = useRef<HTMLInputElement>(null);
  const [entries, setEntries] = useState<BatchIndexEntry[]>([]);
  const [imports, setImports] = useState<{ key: string; batch: ResearchBatch }[]>([]);
  const [selected, setSelected] = useState('');
  const [batch, setBatch] = useState<ResearchBatch | null>(null);
  const [condition, setCondition] = useState('');
  const [comparison, setComparison] = useState<[string, string] | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    fetch('/data/research/batches/index.json', { signal: controller.signal, cache: 'no-store' }).then(async response => {
      if (!response.ok) throw new Error(`批次索引读取失败（${response.status}）。`);
      const data = await response.json() as { schemaVersion: number; batches: BatchIndexEntry[] };
      if (data.schemaVersion !== 1 || !Array.isArray(data.batches)) throw new Error('批次索引格式不正确。');
      if (!controller.signal.aborted) { setEntries(data.batches); setSelected(current => current.startsWith('local-') || data.batches.some(entry => entry.id === current) ? current : data.batches[0]?.id || ''); if (!data.batches.length) setLoading(false); }
    }).catch(caught => { if (!controller.signal.aborted) { setError(caught instanceof Error ? caught.message : '批次索引读取失败。'); setLoading(false); } });
    return () => controller.abort();
  }, [refresh]);

  useEffect(() => {
    const local = imports.find(item => item.key === selected);
    if (local) { setBatch(local.batch); setLoading(false); setCondition(''); setComparison(null); return; }
    const entry = entries.find(item => item.id === selected);
    if (!entry) return;
    const controller = new AbortController();
    setLoading(true); setError(''); setBatch(null); setCondition(''); setComparison(null);
    fetch(entry.url, { signal: controller.signal, cache: 'no-store' }).then(async response => {
      if (!response.ok) throw new Error(`研究批次读取失败（${response.status}）。`);
      const data = parseResearchBatch(await response.json(), entry.label);
      if (!controller.signal.aborted) setBatch(data);
    }).catch(caught => { if (!controller.signal.aborted) setError(caught instanceof Error ? caught.message : '研究批次读取失败。'); }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [selected, entries, imports, refresh]);

  async function importFiles(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.currentTarget.files || []); event.currentTarget.value = '';
    if (!files.length) return;
    if (files.reduce((sum, file) => sum + file.size, 0) > 50 * 1024 * 1024) { setError('单批次文件合计不能超过 50 MB，请拆分后导入。'); return; }
    try {
      const data = parseResearchFiles(await Promise.all(files.map(async file => ({ name: file.name, text: await file.text() }))));
      const key = `local-${Date.now()}`;
      setImports(old => [...old, { key, batch: data }]); setSelected(key); setError('');
    } catch (caught) { setError(caught instanceof Error ? caught.message : '研究批次导入失败。'); }
  }

  const conditions = useMemo(() => {
    const values = new Map<string, string>();
    for (const record of batch?.records || []) values.set(conditionKey(record, batch || undefined), conditionLabel(record));
    return [...values].map(([key, label]) => ({ key, label }));
  }, [batch]);
  const activeCondition = conditions.some(item => item.key === condition) ? condition : conditions[0]?.key || '';
  const records = useMemo(() => batch?.records.filter(row => conditionKey(row, batch) === activeCondition) || [], [batch, activeCondition]);
  const ids = useMemo(() => [...new Set(records.flatMap(row => row.scenario.assemblyIds))].sort(), [records]);
  const analysis = useMemo(() => ids.map(id => {
    const count = matchCounts(records, id);
    const opponents = ids.filter(other => other !== id).map(other => ({ id: other, count: matchCounts(records, id, other, false) })).filter(item => item.count.valid > 0);
    const rates = opponents.map(item => item.count.scoreRate!);
    return { id, count, opponents, macro: rates.length ? rates.reduce((a, b) => a + b, 0) / rates.length : null, worst: rates.length ? Math.min(...rates) : null };
  }), [ids, records]);
  const matrix = useMemo(() => ids.map(id => ids.map(other => other === id ? null : matchCounts(records, id, other, false))), [records, ids]);
  const pair = useMemo(() => comparison ? matchCounts(records, comparison[0], comparison[1]) : null, [records, comparison]);
  const valid = records.filter(row => row.valid);
  const invalid = records.filter(row => !row.valid);
  const draws = valid.filter(row => row.outcome.draw).length;
  const completeSnapshots = batch?.records.filter(hasCompletePhysicalSnapshot).length || 0;
  const partialSnapshots = batch?.records.filter(row => row.initial?.assemblies?.length && !hasCompletePhysicalSnapshot(row)).length || 0;
  const name = (id: string) => batch?.manifest?.plan?.assemblies?.[id]?.name || id;

  function downloadBatch() {
    if (!batch) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(batch, null, 2)], { type: 'application/json' }));
    const anchor = document.createElement('a'); anchor.href = url; anchor.download = `${batch.id}.json`; anchor.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return <section className="evaluation-batches" aria-labelledby="batch-title">
    <div className="evaluation-baseline-heading"><div><span className="eyebrow">BATCH EXPERIMENTS</span><h2 id="batch-title">研究批次与对战矩阵</h2><p>按实际胜负记录汇总；超时为平局，计算无效另列。</p></div><div className="batch-actions"><button type="button" className="quiet-button" onClick={() => setRefresh(value => value + 1)}><RotateCcw size={12} />刷新归档</button><button type="button" className="quiet-button" onClick={() => input.current?.click()}><FolderOpen size={12} />导入批次</button></div></div>
    <div className="batch-selectors"><label className="select-field"><span>研究批次</span><select aria-label="选择研究批次" value={selected} onChange={event => { setSelected(event.currentTarget.value); setError(''); }}><option value="" disabled>选择已归档批次</option>{entries.map(entry => <option key={entry.id} value={entry.id}>{kindLabel[entry.kind]} · {entry.label} · {entry.matches} 局</option>)}{imports.map(item => <option key={item.key} value={item.key}>本机导入 · {item.batch.label}</option>)}</select></label><label className="select-field"><span>固定实验条件</span><select aria-label="选择评估条件" value={activeCondition} disabled={!conditions.length} onChange={event => { setCondition(event.currentTarget.value); setComparison(null); }}>{conditions.length ? conditions.map((item, index) => <option key={item.key} value={item.key}>条件 {index + 1} · {item.label}</option>) : <option value="">等待逐局记录</option>}</select></label></div>
    <input ref={input} type="file" accept=".json,.jsonl,application/json" multiple hidden onChange={event => void importFiles(event)} />
    {error && <p className="batch-error" role="alert">{error}</p>}
    {loading ? <div className="evaluation-data-message" role="status"><LoaderCircle size={18} /><p>正在读取真实实验归档…</p></div> : !batch ? <div className="evaluation-pending"><ChartNoAxesCombined size={25} /><div><h3>等待评估数据</h3><p>导入归档批次 JSON，或同时选择 run.json 与 results.jsonl。summary.json 不含 seed 簇信息。</p></div></div> : <>
      <div className={`batch-context batch-context-${batch.kind}`}><b>{kindLabel[batch.kind]}</b><span>{batch.kind === 'smoke' || batch.kind === 'pilot' ? '用于验证流程与观察参数，不作设计排名。' : batch.kind === 'import' ? '导入文件尚未确认实验用途，请核对计划与条件；不作为已验证设计排名。' : '本批次结果仅对应下列固定模型与实验条件。'}</span><button type="button" className="quiet-button" onClick={downloadBatch}><ArrowDownToLine size={11} />导出逐局数据</button></div>
      <div className="batch-totals"><div><span>已归档 / 当前条件</span><b>{batch.records.length}<small>/ {records.length} 局</small></b></div><div><span>有效对局</span><b>{valid.length}</b></div><div><span>平局</span><b>{draws}</b></div><div className={invalid.length ? 'has-invalid' : ''}><span>无效计算</span><b>{invalid.length}</b></div><div><span>有效 seed 簇</span><b>{new Set(valid.map(row => row.scenario.seed)).size}</b></div></div>
      <div className="evaluation-table-scroll" tabIndex={0} role="region" aria-label="研究批次胜平负与得分率统计"><table className="evaluation-table batch-statistics"><thead><tr><th scope="col">装配</th><th scope="col">胜 / 平 / 负</th><th scope="col">有效 / 无效</th><th scope="col">seed 簇</th><th scope="col">得分率</th><th scope="col">95% 得分簇区间</th><th scope="col">对手等权得分率</th><th scope="col">最差对手得分率</th><th scope="col">胜率 · 次要</th></tr></thead><tbody>{analysis.map(item => <tr key={item.id}><th scope="row"><b>{name(item.id)}</b><small>{item.id}</small></th><td>{item.count.wins} / {item.count.draws} / {item.count.losses}</td><td>{item.count.valid} / {item.count.invalid}</td><td>{item.count.seeds}</td><td><b>{percentage(item.count.scoreRate)}</b></td><td>{intervalLabel(item.count)}</td><td>{percentage(item.macro)}<small> · {item.opponents.length} 对手</small></td><td>{percentage(item.worst)}</td><td>{percentage(item.count.winRate)}</td></tr>)}</tbody></table></div>
      <p className="evaluation-table-note">主指标得分率 =（胜 + 0.5 × 平）/ 有效对局；次要胜率 = 胜 / 有效对局。无效计算不算负局。得分率区间以 seed 为整簇重采样 2,000 次，同 seed 的换边和跨对手对局一起保留。少于 2 簇或重采样退化时不报告可靠区间；小簇数仍只有探索意义。对手等权得分率是各已测对手得分率的平均，未测对手不填值。</p>
      <div className="batch-matrix-heading"><h3>对手矩阵</h3><span>每格：行装配的 胜 / 平 / 负；点击查看该配对区间</span></div>
      <div className="evaluation-table-scroll" tabIndex={0} role="region" aria-label="不同装配的对手矩阵"><table className="evaluation-table batch-matrix"><thead><tr><th scope="col">行装配 → 列对手</th>{ids.map(id => <th key={id} scope="col" title={name(id)}>{id}</th>)}</tr></thead><tbody>{ids.map((id, row) => <tr key={id}><th scope="row" title={name(id)}>{id}</th>{ids.map((other, column) => { const count = matrix[row][column]; return <td key={other}>{!count ? <span className="matrix-diagonal">—</span> : count.valid || count.invalid ? <button type="button" aria-label={`${name(id)} 对 ${name(other)}的配对统计`} aria-pressed={comparison?.[0] === id && comparison?.[1] === other} onClick={() => setComparison([id, other])}><b>{count.wins} / {count.draws} / {count.losses}</b><small>n={count.valid} · 无效 {count.invalid}</small></button> : <span className="matrix-unmeasured">未评估</span>}</td>; })}</tr>)}</tbody></table></div>
      {comparison && pair && <div className="batch-pair-detail" role="status"><b>{name(comparison[0])} → {name(comparison[1])}</b><span>有效 {pair.valid} 局 · {pair.seeds} 个 seed 簇 · 得分率 {percentage(pair.scoreRate)} · 胜率 {percentage(pair.winRate)}</span><span>95% 得分率 seed 簇区间：{intervalLabel(pair)}</span></div>}
      {invalid.length > 0 && <details className="batch-invalid"><summary>无效计算详情 · {invalid.length} 局 <ChevronDown size={12} /></summary>{invalid.map(row => <article key={row.matchId}><b>{row.matchId} · seed {row.scenario.seed}</b><p>{row.invalidReason}</p></article>)}</details>}
      <details className="evaluation-provenance batch-provenance"><summary>实验条件、物性与来源 <ChevronDown size={12} /></summary><dl><div><dt>批次</dt><dd>{batch.id} · {batch.sourcePath || '本机文件导入'}</dd></div><div><dt>引擎</dt><dd>MuJoCo {batch.manifest?.engineVersion || '未提供版本'}</dd></div><div><dt>计划 hash</dt><dd>{batch.manifest?.planHash || '未提供 manifest'}</dd></div><div><dt>代码 hash</dt><dd>{batch.manifest?.engineCodeHash || '未提供 manifest'}</dd></div><div><dt>归档时间</dt><dd>{batch.archivedAt ? new Date(batch.archivedAt).toLocaleString('zh-CN', { hour12: false }) : '未标明'}</dd></div><div><dt>重复记录</dt><dd>{batch.duplicateRows} 条；同 matchId 且实验身份一致时使用最后一条记录。</dd></div><div><dt>物性快照</dt><dd>{completeSnapshots} 局包含完整双装配质量、质心、惯量、配件和源几何信息，已核对同一装配 ID 的已提供字段一致。{partialSnapshots > 0 ? ` ${partialSnapshots} 局只有部分物性，不能完整核验。` : ''}{completeSnapshots + partialSnapshots < batch.records.length ? ` ${batch.records.length - completeSnapshots - partialSnapshots} 局未提供物性，不能核验。` : ''} 实际场地快照不同或缺失时分别统计。</dd></div></dl><pre>{JSON.stringify({ condition: activeCondition ? JSON.parse(activeCondition) : {}, sourceHashes: batch.sourceHashes, purpose: batch.manifest?.plan?.purpose }, null, 2)}</pre></details>
    </>}
  </section>;
}

export default memo(BatchEvaluation);
