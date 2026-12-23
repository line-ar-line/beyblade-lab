import { useEffect, useRef, useState } from 'react';
import { ArrowDownToLine, Layers3, LoaderCircle, Play, Square } from 'lucide-react';
import { bodies, combinations, DEFAULT_RPM, exportTrials, formatSeconds, loadReference, mean, measuredMean, runTrial, tips } from '../lib/spin-trials';
import type { Combination, Frame, Measurements, Results } from '../lib/spin-trials';
import type { PartDefinition } from '../types';
import type { BattleOptions } from '../viewport-types';
import SpinReplay from './SpinReplay';
import './spin-test.css';

const storageKey = 'spin-lab.spin-measurements.v1.';
const emptyTimes = ['', '', ''];

function compareTime(average: number | null, duration?: number | null) {
  if (average == null || duration == null) return '已有实测范围约 60–90 秒。';
  const difference = average - duration;
  if (Math.abs(difference) < .1) return '实测均值与模拟相差不到 0.1 秒。';
  return '均值比模拟' + (difference > 0 ? '长 ' : '短 ') + formatSeconds(Math.abs(difference)) + ' 秒。';
}

function loadMeasurements(rpm: number) {
  const records: Measurements = {};
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey + rpm) ?? '{}');
    for (const { key } of combinations) {
      const row = saved?.[key];
      if (Array.isArray(row) && row.length === 3 && row.every(time =>
        typeof time === 'string' && (time === '' || Number.isFinite(Number(time)) && Number(time) > 0))) {
        records[key] = row;
      }
    }
  } catch { /* A fresh session can still record times and export a CSV. */ }
  return records;
}

interface SheetProps {
  parts: PartDefinition[];
  item: Combination;
  select: (item: Combination) => void;
  results: Results;
  records: Measurements;
  running: boolean;
}

function Comparison({ parts, item, select, results, records, running }: SheetProps) {
  const [measured, setMeasured] = useState(false);
  const values = combinations.map(({ key }) => measured ? measuredMean(records[key]) : results[key]?.duration);
  const scale = Math.max(90, ...values.map(value => value ?? 0));
  const completeMean = (group: typeof values) => group.every(value => value != null) ? mean(group) : null;

  return <section className="spin-card spin-comparison">
    <div className="spin-card-title">
      <h2>自转时长 <small>秒</small></h2>
      <div className="spin-switch" role="group" aria-label="时长数据">
        <button type="button" aria-pressed={!measured} onClick={() => setMeasured(false)}>模拟</button>
        <button type="button" aria-pressed={measured} onClick={() => setMeasured(true)}>实测均值</button>
      </div>
    </div>
    <table aria-label={measured ? '实测平均自转时长，单位秒' : '模拟自转时长，单位秒'}>
      <thead><tr>
        <th scope="col">主体 / 陀尖</th>
        {tips.map(tip => <th scope="col" key={tip.id}>{tip.name}<small>{tip.code}</small></th>)}
        <th scope="col">均值</th>
      </tr></thead>
      <tbody>{bodies.map((body, row) => {
        const start = row * tips.length;
        return <tr key={body.id}>
          <th scope="row"><div>
            <img alt="" src={parts.find(p => p.id === body.id)?.previewUrl} />
            <span>{body.name}<small>{body.code}</small></span>
          </div></th>
          {tips.map((tip, col) => {
            const choice = combinations[start + col];
            const value = values[start + col];
            const selected = choice === item;
            const trial = results[choice.key];
            const active = running && selected && !measured;
            const timeout = !measured && trial?.duration === null;
            const label = active ? '计算中' : timeout ? '≥' + trial.limit : formatSeconds(value);
            return <td key={tip.id}>
              <button type="button" aria-pressed={selected} disabled={running} onClick={() => select(choice)}
                aria-label={body.name + ' ' + tip.name + ' ' + label + (value != null && !active ? ' 秒' : '')}>
                {active ? <LoaderCircle size={16} className="spin-busy" /> : label}
                {value != null && !active && <span className="spin-bar"><i style={{ width: (value / scale) * 100 + '%' }} /></span>}
              </button>
            </td>;
          })}
          <td>{formatSeconds(completeMean(values.slice(start, start + tips.length)))}</td>
        </tr>;
      })}</tbody>
      <tfoot><tr><th scope="row">均值</th>
        {tips.map((tip, col) => <td key={tip.id}>{formatSeconds(completeMean(values.filter((_, i) => i % tips.length === col)))}</td>)}
        <td>{formatSeconds(completeMean(values))}</td>
      </tr></tfoot>
    </table>
  </section>;
}

interface Progress {
  current: number;
  count: number;
  frames: Frame[];
}

export default function SpinTest({ parts, battle }: { parts: PartDefinition[]; battle: BattleOptions }) {
  const [selected, setSelected] = useState(combinations[3]);
  const [speed, setSpeed] = useState(String(DEFAULT_RPM));
  const rpm = Number(speed);
  const valid = Number.isInteger(rpm) && rpm >= 300 && rpm <= 12000;
  const [reference, setReference] = useState<Results>({});
  const [runs, setRuns] = useState<{ rpm: number; results: Results }>({ rpm: DEFAULT_RPM, results: {} });
  const [records, setRecords] = useState(() => loadMeasurements(DEFAULT_RPM));
  const [progress, setProgress] = useState<Progress>();
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [saveError, setSaveError] = useState(false);
  const active = useRef<AbortController | null>(null);
  const results = { ...(rpm === DEFAULT_RPM ? reference : {}), ...(runs.rpm === rpm ? runs.results : {}) };
  const trial = results[selected.key];
  const times = records[selected.key] ?? emptyTimes;
  const avg = measuredMean(times);
  const available = [...bodies, ...tips].every(choice => parts.some(part => part.id === choice.id))
    && ['p2-baseline', 'p3-baseline', 'p5-baseline'].every(id => parts.some(part => part.id === id));

  useEffect(() => {
    const controller = new AbortController();
    loadReference(parts, controller.signal).then(setReference).catch(() => {
      if (!controller.signal.aborted) setMessage('预计算结果不可用，可用本机后端运行测试。');
    });
    return () => {
      controller.abort();
      active.current?.abort();
    };
  }, [parts]);

  if (!available) return <div className="spin-alert">自转测试缺少所需零件，请更新本机零件库。</div>;

  function changeSpeed(value: string) {
    setSpeed(value);
    setRecords(loadMeasurements(Number(value)));
    setMessage('');
    setError('');
    setSaveError(false);
  }

  function record(index: number, value: string) {
    if (value && (!Number.isFinite(Number(value)) || Number(value) <= 0)) return;
    const next = { ...records, [selected.key]: times.map((time, i) => i === index ? value : time) };
    setRecords(next);
    try {
      localStorage.setItem(storageKey + rpm, JSON.stringify(next));
      setSaveError(false);
    } catch { setSaveError(true); }
  }

  async function run(queue: Combination[]) {
    if (!valid || active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setError('');
    setMessage('');
    try {
      for (const [index, item] of queue.entries()) {
        const update = (frames: Frame[]) => {
          if (!controller.signal.aborted) setProgress({ current: index + 1, count: queue.length, frames });
        };
        setSelected(item);
        update([]);
        const result = await runTrial(item, rpm, controller.signal, update);
        if (controller.signal.aborted) return;
        setRuns(previous => ({ rpm, results: {
          ...(previous.rpm === rpm ? previous.results : {}), [item.key]: result,
        } }));
      }
      setMessage(queue.length === 1 ? '本组模拟已完成' : '12 组模拟已完成');
    } catch (caught) {
      if (!controller.signal.aborted) setError(caught instanceof TypeError
        ? '无法连接本机物理后端。请通过启动实验室.py 启动完整模式。'
        : caught instanceof Error ? caught.message : '本次模拟中断。');
    } finally {
      if (active.current === controller) {
        active.current = null;
        setProgress(undefined);
      }
    }
  }

  function stop() {
    active.current?.abort();
    active.current = null;
    setProgress(undefined);
    setMessage('已停止，已完成的结果可继续查看。');
  }

  return <div className="spin-page">
    <header className="spin-heading">
      <div><h1>平地自转测试</h1><p>初版 P2 圆环 · PLA · 无钢片 <span /> 初始倾角 0° · 水平初速 0</p></div>
      <div className="spin-actions">
        <label>初速 <input type="number" min={300} max={12000} step={1} value={speed} disabled={!!progress}
          aria-label="初始转速（转/分）" aria-invalid={!valid} onChange={e => changeSpeed(e.target.value)} /> 转/分</label>
        {rpm !== DEFAULT_RPM && !progress && <button className="spin-reset" type="button" onClick={() => changeSpeed(String(DEFAULT_RPM))}>恢复 4800</button>}
        {progress ? <button type="button" className="quiet-button" onClick={stop}><Square size={13} />停止计算 {progress.current}/{progress.count}</button> : <>
          <button type="button" className="primary-button" disabled={!valid} onClick={() => run([selected])}><Play size={14} fill="currentColor" />运行本组</button>
          <button type="button" className="quiet-button" disabled={!valid} onClick={() => run(combinations)}><Layers3 size={15} />运行全部 12 组</button>
        </>}
        <button type="button" className="quiet-button" disabled={!valid || !!progress} onClick={() => exportTrials(rpm, results, records)}><ArrowDownToLine size={15} />导出 CSV</button>
      </div>
    </header>
    {!valid && <p className="spin-alert" role="alert">请输入 300 到 12000 之间的整数转速。</p>}
    {error && <p className="spin-alert" role="alert">{error}</p>}
    <div className="spin-columns">
      <div className="spin-left">
        <Comparison parts={parts} item={selected} select={setSelected} results={results} records={records} running={!!progress} />
        <section className="spin-card spin-record">
          <div className="spin-card-title">
            <h2>实测记录 <small>秒</small></h2>
            <span>{selected.body.code} · {selected.tip.name}</span>
          </div>
          <div className="spin-times">
            {times.map((time, index) => <label key={index}>第 {index + 1} 次
              <input type="number" inputMode="decimal" placeholder="—" step="any" min="0.01" value={time}
                disabled={!valid || !!progress} onChange={e => record(index, e.target.value)} />
            </label>)}
            <div>实测均值<b>{formatSeconds(avg)}</b></div>
          </div>
          {saveError ? <p className="spin-alert" role="alert">本机存储失败，请导出 CSV 留存。</p>
            : <p>实测按初速和组合保存在本机。{compareTime(avg, trial?.duration)}</p>}
        </section>
      </div>
      <SpinReplay parts={parts} battle={battle} item={selected} rpm={valid ? rpm : 0} trial={trial}
        live={progress?.frames} reference={trial === reference[selected.key]} />
    </div>
    <div className="spin-notes">
      <p>总转速连续 1 秒低于 30 转/分时，计时回溯到这 1 秒的起点。单组最长模拟 180 秒。</p>
      <span role="status">{progress
        ? '正在计算 ' + progress.current + ' / ' + progress.count + ' · ' + selected.body.code + ' ' + selected.tip.name
        : message || (rpm === DEFAULT_RPM ? '4800 转/分 = 每秒 80 转' : '')}</span>
      <details><summary>模拟条件与计时方法</summary>
        <p>固定 P2 初版圆环、P3 顶盖和 P5 上侧配合件。所有部件按同一刚体运动，初始章动和水平速度均为零。平面无围墙。三种陀尖分别采用半径 6 mm、2.4 mm 的球冠和直径 1.2 mm 的平面。</p>
        <p>按均匀实心 PLA（1.24 g/cm³）估算质量、重心和惯量。地面滑动摩擦系数 0.10，滚动摩擦长度 0.01 mm，扭转摩擦基准长度 0.03 mm。球冠按 2 GPa 等效弹性模量估算接触面积，短平柱由圆柱与平面直接接触。空气线性阻尼取 0.03 s⁻¹。模型参数为估计值，实测数据仅用于对照。</p>
        <p>曲线显示绕自身轴的转速。停转按包含倾倒和滚动的总转速判定，每 0.05 秒检查一次。首次倾斜到 15° 单独记录。超时组和未测组以空值参与导出，整行或整列测齐后显示均值。</p>
      </details>
    </div>
  </div>;
}
