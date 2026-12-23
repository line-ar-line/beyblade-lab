import type { PartDefinition, Vec3 } from '../types.ts';
import { interpolateNativePose } from '../viewer/pose-playback.ts';
import type { DisplayPose } from '../viewer/pose-playback.ts';

export const DEFAULT_RPM = 4800;
export const bodies = [
  { id: 'p1-smooth-high', code: 'P1-HC', name: '高重心' },
  { id: 'p1-smooth-mid', code: 'P1-MC', name: '中重心' },
  { id: 'p1-smooth-low', code: 'P1-LC', name: '低重心' },
  { id: 'p1-smooth-triwave', code: 'P1-TW', name: '三瓣流线' },
];
export const tips = [
  { id: 'p4-tip-wide-ball', code: 'P4-WB', name: '宽球冠' },
  { id: 'p4-tip-small-ball', code: 'P4-SB', name: '小球冠' },
  { id: 'p4-tip-flat', code: 'P4-F', name: '短平柱' },
];
export const combinations = bodies.flatMap(body => tips.map(tip => ({
  body, tip, key: body.code + '/' + tip.code,
})));
export type Combination = typeof combinations[number];
export type Frame = [seconds: number, rpm: number, tilt: number, position: Vec3, orientation: DisplayPose['quaternion'], velocity: Vec3];
export interface Trial {
  body: string;
  tip: string;
  rpm: number;
  duration: number | null;
  limit: number;
  firstTilt: number | null;
  massG: number;
  centerMm: number;
  inertiaGmm2: number;
  torsionMm: number;
  engine: string;
  frames: Frame[];
}
export type Results = Partial<Record<string, Trial>>;
export type Measurements = Partial<Record<string, string[]>>;

const tenths = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: 1, maximumFractionDigits: 1, useGrouping: false });
export function formatSeconds(value: number | null | undefined) {
  return value == null ? '—' : tenths.format(value);
}

export function mean(values: (number | null | undefined)[]) {
  const numbers = values.filter((value): value is number => value != null && Number.isFinite(value));
  return numbers.length ? numbers.reduce((sum, value) => sum + value, 0) / numbers.length : null;
}

export function measuredMean(values: string[] = []) {
  return mean(values.map(Number).filter(value => value > 0));
}

export async function loadReference(parts: PartDefinition[], signal: AbortSignal): Promise<Results> {
  const response = await fetch(import.meta.env.BASE_URL + 'data/spin-4800.json', { signal });
  if (!response.ok) throw new Error('无法读取预计算结果。');
  const data: { parts: PartDefinition[]; results: Trial[] } = await response.json();
  for (const saved of data.parts) {
    const current = parts.find(part => part.id === saved.id);
    if (JSON.stringify(current) !== JSON.stringify(saved)) throw new Error('预计算使用的零件已更新。');
  }
  const results: Results = {};
  for (const item of combinations) {
    const trial = data.results.find(r => r.body === item.body.id && r.tip === item.tip.id && r.rpm === DEFAULT_RPM);
    if (!trial?.frames.length) throw new Error('预计算结果不完整。');
    results[item.key] = trial;
  }
  return results;
}

type Packet = { type: 'frames'; frames: Frame[] } | { type: 'error'; message: string }
  | ({ type: 'done' } & Omit<Trial, 'frames'>);

export async function runTrial(item: Combination, rpm: number, signal: AbortSignal, onFrames: (frames: Frame[]) => void): Promise<Trial> {
  const query = new URLSearchParams({ body: item.body.id, tip: item.tip.id, rpm: String(rpm) });
  const response = await fetch('http://127.0.0.1:5187/spin-trial?' + query, { method: 'POST', signal });
  if (response.status === 400) throw new Error(await response.text());
  if (!response.ok || !response.body) throw new Error('请用最新版启动器重新启动本机物理后端。');
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = '';
  const frames: Frame[] = [];
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) throw new Error('自转计算中断，可重跑本组。');
      const lines = (buffer + value).split('\n');
      buffer = lines.pop()!;
      for (const line of lines) {
        const packet: Packet = JSON.parse(line);
        if (packet.type === 'error') throw new Error(packet.message);
        if (packet.type === 'frames') {
          frames.push(...packet.frames);
          onFrames(frames.slice());
        } else {
          if (packet.body !== item.body.id || packet.tip !== item.tip.id || packet.rpm !== rpm || !frames.length) {
            throw new Error('返回数据与本次试验设置不符，请重跑本组。');
          }
          const end = packet.duration ?? packet.limit;
          return { ...packet, frames: frames.filter(frame => frame[0] <= end) };
        }
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
  }
}

function pose(frame: Frame) {
  return { position: frame[3], quaternion: frame[4], angularVelocity: frame[5] };
}

export function frameAt(frames: Frame[], time: number) {
  let low = 0;
  let high = frames.length - 1;
  while (high - low > 1) {
    const mid = Math.floor((low + high) / 2);
    if (frames[mid][0] <= time) low = mid;
    else high = mid;
  }
  const a = frames[low], b = frames[high];
  const interval = b[0] - a[0];
  const fraction = interval ? Math.max(0, Math.min(1, (time - a[0]) / interval)) : 0;
  return {
    pose: interpolateNativePose(pose(a), pose(b), interval, fraction)!,
    rpm: a[1] + (b[1] - a[1]) * fraction,
    tilt: a[2] + (b[2] - a[2]) * fraction,
  };
}

export function exportTrials(rpm: number, results: Results, records: Measurements) {
  const rows = [['主体', '陀尖', '战斗环', '材料', '地面', '初始倾角(°)', '设定初速(rpm)', '模拟时长(s)',
    '计时终点', '首次倾斜15°(s)', '整机质量(g)', '重心离地(mm)', '轴向惯量(g·mm²)', '扭转摩擦长度(mm)',
    '实测1(s)', '实测2(s)', '实测3(s)', '实测均值(s)', '引擎']];
  for (const { body, tip, key } of combinations) {
    const trial = results[key];
    const times = records[key] ?? ['', '', ''];
    const end = trial?.duration == null ? (trial ? trial.limit + '秒未停' : '未运行') : '总转速低于30rpm持续1秒的起点';
    rows.push([body.code + ' ' + body.name, tip.code + ' ' + tip.name, 'P2 初版圆环', 'PLA', '平地', '0',
      String(rpm), trial?.duration?.toFixed(2) ?? '', end, trial?.firstTilt?.toFixed(2) ?? '',
      trial?.massG.toFixed(3) ?? '', trial?.centerMm.toFixed(3) ?? '', trial?.inertiaGmm2.toFixed(2) ?? '',
      trial?.torsionMm.toFixed(6) ?? '', ...times.map(value => Number(value) > 0 ? String(Number(value)) : ''),
      measuredMean(times)?.toFixed(2) ?? '', trial?.engine ?? '']);
  }
  const csv = '\uFEFF' + rows.map(row => row.join(',')).join('\r\n');
  const link = document.createElement('a');
  link.download = '平地自转测试-' + rpm + 'rpm.csv';
  link.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}
