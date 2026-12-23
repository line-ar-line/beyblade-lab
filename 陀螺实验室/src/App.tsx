import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { ChangeEvent, ReactNode } from 'react';
import {
  ArrowDownToLine, ArrowLeftRight, ArrowUpRight, Box, Boxes, ChartNoAxesCombined, Check, ChevronDown,
  CircleHelp, Crosshair, Expand, Eye, EyeOff, FileBox, FolderOpen, Grid2X2,
  Layers3, LoaderCircle, Pause, Play, RotateCcw, Search, Settings2,
  ShieldCheck, Swords, Timer, Trash2, Upload, X,
} from 'lucide-react';
import { assemblyMetrics, cadMassG, createConfig, deleteCustomPart, importPart, installPart, loadCatalog, loadCustomParts, slottedRing } from './lib/library';
import { effectiveAirDrag, restoreAirDrag } from './lib/air-drag';
import { contactFidelityUnavailableReason, hasCadLoftProfile, hasVerifiedNativeContactStatus, restoreContactFidelity, restoreInternalRingContactFilter } from './lib/contact-fidelity';
import type { ContactFidelity } from './lib/contact-fidelity';
import { tipSummary } from './lib/tip-summary';
import { AS3047_PAIR, ROLES } from './types';
import type { AirDragSettings, ArenaSettings, AssemblyConfig, BackendStatus, BattleSnapshot, Catalog, LaunchSettings, PartDefinition, Role, Transform, WorkspaceMode } from './types';
import type { BattleOptions, ViewportHandle } from './viewport-types';
import type { EnergyAuditOptions, EnergyAuditQuery } from './lib/energy-audit';
import MassCalibration from './components/MassCalibration';

const LabViewport = lazy(() => import('./components/LabViewport'));
const DesignEvaluation = lazy(() => import('./components/DesignEvaluation'));
const SpinTest = lazy(() => import('./components/SpinTest'));
const EnergyAnalysis = lazy(() => import('./components/EnergyAnalysis'));
type LabMode = WorkspaceMode | 'evaluation' | 'spin';
const STORAGE_KEY = 'spin-lab.workspace.v1';
const STORAGE_VERSION = 2;
const DEFAULT_ARENA: ArenaSettings = { radius: .33, bowlDepth: .025, wallHeight: .12, surface: 'bowl', friction: .1, collisionFriction: .18, torsionalFriction: .00003, rollingFriction: .00001, restitution: .6, spinDrag: .035 };
const DEFAULT_LAUNCHES: [LaunchSettings, LaunchSettings] = [
  { rpm: 4800, direction: 1, speed: .24, angle: 0, x: -.105, y: 0, tilt: 2.5, tiltAzimuth: 0, nutation: .4, heightMm: 0 },
  { rpm: 4800, direction: -1, speed: .24, angle: 180, x: .105, y: .012, tilt: 4, tiltAzimuth: 180, nutation: .6, heightMm: 0 },
];
const EMPTY_SNAPSHOT: BattleSnapshot = { time: 0, bodies: [], collisions: 0, energy: 0, events: [] };
const MODES: { id: LabMode; name: string; icon: typeof Boxes }[] = [
  { id: 'assembly', name: '装配台', icon: Boxes },
  { id: 'library', name: '零件库', icon: FileBox },
  { id: 'battle', name: '对战模拟', icon: Swords },
  { id: 'spin', name: '自转测试', icon: Timer },
  { id: 'evaluation', name: '设计评估', icon: ChartNoAxesCombined },
];
const finite = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);
const clamp = (v: number, min: number, max: number) => Math.max(min, Math.min(max, v));
const fmt = (n: number, digits = 1) => Number.isFinite(n) ? n.toFixed(digits) : '—';
const clone = <T,>(value: T): T => structuredClone(value);
function partTitle(part?: PartDefinition) {
  if (!part) return '';
  if (part.id === 'p2-baseline') return '初版圆环 · 原版';
  if (part.id === 'p4-baseline') return '原始底座 · 无陀尖';
  if (part.role === 'ring' && !part.custom && !part.originalRingId) return part.name + ' · 原版';
  return part.name;
}
const BACKEND_LABELS: Record<BackendStatus['state'], string> = { connecting: '连接中', ready: '已就绪', running: '正在计算', paused: '已暂停', offline: '未连接', error: '计算错误', finished: '已结束' };

function TipContactInfo({ part }: { part?: PartDefinition }) {
  const tip = tipSummary(part);
  return <div className={`tip-contact-info ${tip.missing ? 'no-tip' : ''}`}><span className={`tip-profile-icon ${part?.tipContact?.profile === 'flat' || tip.missing ? 'is-flat' : ''}`} aria-hidden="true"><i /></span><div><b>{tip.title}</b><p>{tip.detail}</p></div></div>;
}

function SteelStackInfo({ part, parts, loaded, onChange, onSelect }: {
  part: PartDefinition; parts: PartDefinition[]; loaded: boolean;
  onChange: (loaded: boolean) => void; onSelect: (id: string) => void;
}) {
  const pair = parts.find(p => p.id === AS3047_PAIR);
  if (!pair) return null;
  const pairMass = cadMassG(pair, 1.24);
  if (part.role === 'weight') return <div className="steel-stack">
    <div className="section-title"><h3>两片成组装卸</h3><span>{fmt(pairMass, 2)} g</span></div>
    <p>单片内径 30、外径 47、厚 1 mm。预览将两片分开展示，装入槽内后总厚 2 mm。</p>
    <p>应用到原版战斗环时，自动换成同款双片槽版。</p>
  </div>;
  const shell = slottedRing(parts, part.id);
  if (!shell) return null;
  const originalId = part.originalRingId;
  if (!originalId) return <div className="steel-stack">
    <p>原版环体 · 实心 PLA 估重 {fmt(cadMassG(part, 1.24), 2)} g</p>
    <button className="quiet-button full-width" type="button" onClick={() => { onChange(true); onSelect(shell.id); }}>
      <Layers3 size={14} />查看同款双片槽版
    </button>
  </div>;
  const shellMass = cadMassG(part, 1.24);
  return <div className="steel-stack">
    <div className="section-title"><h3>SKF AS3047</h3><button type="button" onClick={() => onSelect(originalId)}>查看原版</button></div>
    <div className="weight-options" role="group" aria-label="预览钢片装配">
      <button type="button" aria-pressed={!loaded} onClick={() => onChange(false)}>空槽</button>
      <button type="button" aria-pressed={loaded} onClick={() => onChange(true)}>装入两片</button>
    </div>
    <dl className="specs-list">
      <div><dt>PLA 环体</dt><dd>{fmt(shellMass, 2)} g</dd></div>
      <div><dt>钢片 × 2</dt><dd>{loaded ? '+' + fmt(pairMass, 2) + ' g' : '未安装'}</dd></div>
      <div><dt>预览估重</dt><dd>{fmt(shellMass + (loaded ? pairMass : 0), 2)} g</dd></div>
    </dl>
    <p>单片 30 × 47 × 1 mm，装好后由 part5 或 part6 压住内沿。估重按实心 PLA 计算。</p>
    <button className="quiet-button full-width" type="button" onClick={() => onSelect(pair.id)}>单独查看钢片</button>
  </div>;
}

function ringReplacement(id: string) {
  if (id === 'p2-as3047') return 'p2-as3047-grooved';
  if (/^p2-(cadquery|steel|grooved|(s2|s4|w4)(-grooved)?)$/.test(id)) return 'p2-baseline';
  if (/^ring-gale-(round1|v1|v2)$/.test(id)) return 'ring-gale-final';
  return id;
}

function ringMigrationNotice(configs: unknown[]) {
  const sources = configs as Partial<AssemblyConfig>[];
  if (sources.some(source => {
    const id = source?.selections?.ring;
    return id && id !== 'p2-as3047' && ringReplacement(id) !== id;
  })) return '旧版战斗环已换为对应的正式原版，可在配重钢片栏安装 AS3047。';
  if (sources.some(source => source?.massOverridesG?.['p2-as3047'] !== undefined)) {
    return '原总成已拆为环体和钢片，请分别录入两者的实测质量。';
  }
  return '';
}

function getStored(): Record<string, unknown> | null {
  try { return JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null'); } catch { return null; }
}

function isWithdrawnPart(id: string): boolean { return /^[BRT]0[1-9](?:[-_]|$)/.test(id); }
function hasWithdrawnSelections(value: unknown): boolean {
  if (!value || typeof value !== 'object') return false;
  const selections = (value as Partial<AssemblyConfig>).selections;
  return Boolean(selections && Object.values(selections).some(id => typeof id === 'string' && isWithdrawnPart(id)));
}

function migrateWithdrawnContactSettings(
  savedConfigs: unknown, configs: [AssemblyConfig, AssemblyConfig], parts: PartDefinition[], experiment: 'spin' | 'battle',
  contactFidelity: ContactFidelity, filterInternalRingFaces: boolean,
): { contactFidelity: ContactFidelity; filterInternalRingFaces: boolean; migrated: boolean } {
  const count = experiment === 'spin' ? 1 : 2;
  const lostRingSupport = Array.isArray(savedConfigs) && configs.some((config, index) => {
    const source = savedConfigs[index] as Partial<AssemblyConfig> | undefined;
    const previousRing = source?.selections?.ring;
    if (index >= count || typeof previousRing !== 'string' || !isWithdrawnPart(previousRing) || previousRing === config.selections.ring) return false;
    return !hasCadLoftProfile(parts.find(part => part.role === 'ring' && part.id === config.selections.ring));
  });
  if (contactFidelity === 'verified' && lostRingSupport) return { contactFidelity: 'fast', filterInternalRingFaces: false, migrated: true };
  return { contactFidelity, filterInternalRingFaces, migrated: false };
}

function restoreConfig(value: unknown, fallback: AssemblyConfig, parts: PartDefinition[], strict = false): AssemblyConfig {
  if (!value || typeof value !== 'object') { if (strict) throw new Error('配置格式不正确。'); return fallback; }
  const source = value as Partial<AssemblyConfig>;
  const result = clone(fallback);
  if (typeof source.name === 'string' && source.name.trim()) result.name = source.name.trim().slice(0, 60);
  if (finite(source.density)) result.density = clamp(source.density, .2, 20);
  delete result.massOverridesG;
  if (source.massOverridesG !== undefined) {
    const overrides = source.massOverridesG;
    if (!overrides || typeof overrides !== 'object' || Array.isArray(overrides)) {
      if (strict) throw new Error('实测质量校准必须是以零件 ID 为键的对象。');
    } else {
      const available = new Set(parts.map(part => part.id));
      const valid: Record<string, number> = {};
      for (const [partId, massG] of Object.entries(overrides)) {
        if (!available.has(partId)) { if (strict && !isWithdrawnPart(partId) && ringReplacement(partId) === partId) throw new Error(`实测质量对应的零件 ${partId} 不在本机零件库。`); continue; }
        if (!finite(massG) || massG < .05 || massG > 1000) { if (strict) throw new Error(`${partId} 的实测质量必须在 0.05 至 1000 g 之间。`); continue; }
        valid[partId] = massG;
      }
      if (Object.keys(valid).length) result.massOverridesG = valid;
    }
  }
  for (const { id } of ROLES) {
    const savedId = source.selections?.[id];
    if (id === 'weight') {
      const weight = source.selections?.ring === 'p2-as3047' ? AS3047_PAIR : savedId;
      const ring = parts.find(p => p.id === result.selections.ring);
      const valid = weight === AS3047_PAIR && ring?.originalRingId && parts.some(p => p.id === weight);
      if (strict && weight && !valid) throw new Error('配重钢片需要同款双片槽战斗环。');
      result.selections.weight = valid ? AS3047_PAIR : '';
      result.transforms.weight = result.transforms.ring;
      result.visible.weight = source.visible?.weight ?? true;
      continue;
    }
    const selected = id === 'ring' && savedId ? ringReplacement(savedId) : savedId;
    let restoreTransform = true;
    if (typeof selected === 'string') {
      const part = parts.find(p => p.id === selected && p.role === id);
      if (!part && strict && !isWithdrawnPart(selected)) throw new Error(`未找到 ${selected}。请先导入配置使用的自定义零件。`);
      if (part) { result.selections[id] = selected; result.transforms[id] = clone(part.defaultTransform); }
      else {
        restoreTransform = false;
        const replacement = parts.find(p => p.id === fallback.selections[id] && p.role === id) || parts.find(p => p.role === id && !p.historical);
        if (replacement) { result.selections[id] = replacement.id; result.transforms[id] = clone(replacement.defaultTransform); }
      }
    } else if (strict) throw new Error('配置缺少必需的装配槽。');
    const transform = source.transforms?.[id];
    if (restoreTransform && transform && ['position', 'rotation'].every(key => {
      const values = transform[key as keyof Transform];
      return Array.isArray(values) && values.length === 3 && values.every(v => finite(v) && Math.abs(v) <= 10000);
    })) result.transforms[id] = clone(transform);
    if (typeof source.visible?.[id] === 'boolean') result.visible[id] = source.visible[id];
  }
  return result;
}

function normalizeContactParameters(arena: ArenaSettings): ArenaSettings {
  const minimum = .00001;
  const collisionFriction = arena.collisionFriction > 0 ? Math.max(arena.collisionFriction, minimum) : 0;
  if (arena.friction === 0) return { ...arena, collisionFriction, torsionalFriction: 0, rollingFriction: 0 };
  const friction = Math.max(arena.friction, minimum);
  const rollingFriction = arena.rollingFriction > 0 ? Math.max(arena.rollingFriction, minimum) : 0;
  const torsionalFriction = arena.torsionalFriction > 0 || rollingFriction > 0 ? Math.max(arena.torsionalFriction, minimum) : 0;
  return { ...arena, friction, collisionFriction, torsionalFriction, rollingFriction };
}

function restoreArena(value: unknown, fallback: ArenaSettings, strict = false): ArenaSettings {
  if (value === undefined) return clone(fallback);
  if (!value || typeof value !== 'object' || Array.isArray(value)) { if (strict) throw new Error('场地参数格式不正确。'); return clone(fallback); }
  const source = value as Record<string, unknown>;
  const result = clone(fallback);
  const limits: Record<Exclude<keyof ArenaSettings, 'surface' | 'airDrag'>, [number, number]> = { radius: [.09, 1.5], bowlDepth: [0, .1], wallHeight: [.005, .5], friction: [0, 2], collisionFriction: [0, 2], torsionalFriction: [0, .01], rollingFriction: [0, .01], restitution: [0, 1], spinDrag: [0, 1] };
  const newFields = new Set(['wallHeight', 'collisionFriction', 'torsionalFriction', 'rollingFriction']);
  for (const key of Object.keys(limits) as (Exclude<keyof ArenaSettings, 'surface' | 'airDrag'>)[]) {
    const next = source[key], [min, max] = limits[key];
    if (next === undefined && newFields.has(key)) continue;
    if (finite(next) && next >= min && next <= max) result[key] = next;
    else if (strict) throw new Error(`场地参数 ${key} 必须在 ${min} 至 ${max} 之间。`);
  }
  if (source.surface === 'bowl' || source.surface === 'flat') result.surface = source.surface;
  else if (source.surface !== undefined && strict) throw new Error('场地模式必须为 bowl 或 flat。');
  delete result.airDrag;
  const airDrag = restoreAirDrag(source.airDrag, strict);
  if (airDrag) result.airDrag = airDrag;
  return normalizeContactParameters(result);
}

function storedArena(stored: Record<string, unknown> | null): ArenaSettings {
  const source = stored?.arena;
  if (!source || typeof source !== 'object') return clone(DEFAULT_ARENA);
  const legacy = !finite(stored?.version) || stored.version < STORAGE_VERSION;
  const values = { ...source } as Record<string, unknown>;
  if (legacy && finite(values.radius)) values.radius = values.radius * 1.5;
  return restoreArena(values, DEFAULT_ARENA);
}

function restoreLaunches(value: unknown, fallback: [LaunchSettings, LaunchSettings], strict = false): [LaunchSettings, LaunchSettings] {
  if (value === undefined) return clone(fallback);
  if (!Array.isArray(value) || value.length !== 2) { if (strict) throw new Error('发射配置必须包含两枚陀螺。'); return clone(fallback); }
  const result = clone(fallback);
  const limits: Record<Exclude<keyof LaunchSettings, 'direction'>, [number, number]> = { rpm: [0, 20000], speed: [0, 3], angle: [-360, 360], x: [-.5, .5], y: [-.5, .5], tilt: [0, 85], tiltAzimuth: [-360, 360], nutation: [0, 50], heightMm: [0, 500] };
  for (const index of [0, 1] as const) {
    const source = value[index];
    if (!source || typeof source !== 'object') { if (strict) throw new Error('发射参数格式不正确。'); continue; }
    if (source.direction === 1 || source.direction === -1) result[index].direction = source.direction;
    else if (strict) throw new Error('旋转方向必须为 1 或 -1。');
    for (const key of Object.keys(limits) as (Exclude<keyof LaunchSettings, 'direction'>)[]) {
      const next = source[key], [min, max] = limits[key];
      if (next === undefined && (key === 'tilt' || key === 'tiltAzimuth' || key === 'nutation' || key === 'heightMm')) { if (key === 'heightMm') result[index].heightMm = 0; continue; }
      if (finite(next) && next >= min && next <= max) result[index][key] = next;
      else if (strict) throw new Error(`发射参数 ${key} 必须在 ${min} 至 ${max} 之间。`);
    }
  }
  return result;
}

function IconButton({ children, label, onClick, active = false, disabled = false }: { children: ReactNode; label: string; onClick: () => void; active?: boolean; disabled?: boolean }) {
  return <button type="button" className={`icon-button ${active ? 'is-active' : ''}`} title={label} aria-label={label} aria-pressed={active} onClick={onClick} disabled={disabled}>{children}</button>;
}

function Field({ label, value, onChange, min, max, step = 1, unit }: { label: string; value: number; onChange: (v: number) => void; min?: number; max?: number; step?: number; unit?: string }) {
  return <label className="number-field"><span>{label}</span><div><input type="number" value={value} min={min} max={max} step={step} onChange={event => { const v = event.currentTarget.valueAsNumber; if (finite(v)) onChange(clamp(v, min ?? -10000, max ?? 10000)); }} /><small>{unit}</small></div></label>;
}

function RangeField({ label, value, onChange, min = 0, max, step = 1, text }: { label: string; value: number; onChange: (v: number) => void; min?: number; max: number; step?: number; text: string }) {
  return <label className="range-field"><span>{label}<b>{text}</b></span><input type="range" min={min} max={max} step={step} value={value} onChange={event => onChange(Number(event.target.value))} /></label>;
}

function Sparkline({ series, single = false }: { series: { a: number; b: number }[]; single?: boolean }) {
  const maximum = Math.max(1000, ...series.flatMap(p => [p.a, p.b]));
  const path = (key: 'a' | 'b') => series.map((point, i) => `${i ? 'L' : 'M'}${(i / Math.max(series.length - 1, 1) * 240).toFixed(2)},${(58 - point[key] / maximum * 48).toFixed(2)}`).join(' ');
  return <svg className="sparkline" viewBox="0 0 240 68" role="img" aria-label={single ? '陀螺A的转速变化曲线' : '两枚陀螺的转速变化曲线'}><path d="M0 58H240M0 34H240M0 10H240" className="chart-grid" />{series.length > 1 ? <><path d={path('a')} className="chart-line chart-a" />{!single && <path d={path('b')} className="chart-line chart-b" />}</> : <text x="120" y="38" textAnchor="middle">启动后显示转速曲线</text>}</svg>;
}

export default function App() {
  const viewer = useRef<ViewportHandle>(null);
  const libraryList = useRef<HTMLDivElement>(null);
  const configInput = useRef<HTMLInputElement>(null);
  const modelInput = useRef<HTMLInputElement>(null);
  const arenaInput = useRef<HTMLInputElement>(null);
  const modalElement = useRef<HTMLElement>(null);
  const lastSampleTime = useRef(-1);
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [parts, setParts] = useState<PartDefinition[]>([]);
  const [configs, setConfigs] = useState<[AssemblyConfig, AssemblyConfig] | null>(null);
  const [mode, setMode] = useState<LabMode>('assembly');
  const [activeConfig, setActiveConfig] = useState<0 | 1>(0);
  const [selectedRole, setSelectedRole] = useState<Role>('ring');
  const [selectedPartId, setSelectedPartId] = useState('ring-gale-final');
  const [previewWeight, setPreviewWeight] = useState(true);
  const [explode, setExplode] = useState(0);
  const [wireframe, setWireframe] = useState(false);
  const [xray, setXray] = useState(false);
  const [showGrid, setShowGrid] = useState(true);
  const [spinRpm, setSpinRpm] = useState(0);
  const [filter, setFilter] = useState('');
  const [roleFilter, setRoleFilter] = useState<Role | 'all'>('all');
  const [showHistory, setShowHistory] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [phase, setPhase] = useState('');
  const [busy, setBusy] = useState(false);
  const [help, setHelp] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const [energyOpen, setEnergyOpen] = useState(false);
  const [importRole, setImportRole] = useState<Exclude<Role, 'weight'>>('ring');
  const [arena, setArena] = useState<ArenaSettings>(DEFAULT_ARENA);
  const [launches, setLaunches] = useState<[LaunchSettings, LaunchSettings]>(DEFAULT_LAUNCHES);
  const [running, setRunning] = useState(false);
  const [generation, setGeneration] = useState(0);
  const [timeScale, setTimeScale] = useState(1);
  const [arenaPartId, setArenaPartId] = useState('');
  const [experiment, setExperiment] = useState<'battle' | 'spin'>('battle');
  const [contactFidelity, setContactFidelity] = useState<ContactFidelity>('fast');
  const [filterInternalRingFaces, setFilterInternalRingFaces] = useState(false);
  const [snapshot, setSnapshot] = useState<BattleSnapshot>(EMPTY_SNAPSHOT);
  const [series, setSeries] = useState<{ a: number; b: number }[]>([]);
  const [backendStatus, setBackendStatus] = useState<BackendStatus>({ state: 'connecting', message: '正在连接本机 3D 刚体后端…' });
  const battleFinished = Boolean(snapshot.result) || backendStatus.state === 'finished';
  const contactUnavailableReason = configs ? contactFidelityUnavailableReason(contactFidelity, configs, parts, experiment, backendStatus.capabilities, filterInternalRingFaces) : null;

  useEffect(() => {
    let cancelled = false;
    Promise.all([loadCatalog(), loadCustomParts().catch(() => [])]).then(([next, custom]) => {
      if (cancelled) return;
      const all = [...next.parts, ...custom.filter(p => !next.parts.some(n => n.id === p.id))];
      const stored = getStored();
      const defaults: [AssemblyConfig, AssemblyConfig] = [createConfig(all, '烈风 · 试验组合', 'ring-gale-final'), createConfig(all, '龙脊 · 对照组合', 'ring-e')];
      const saved = stored?.configs;
      if (Array.isArray(saved) && saved.length === 2) {
        defaults[0] = restoreConfig(saved[0], defaults[0], all);
        defaults[1] = restoreConfig(saved[1], defaults[1], all);
      }
      if (stored?.activeConfig === 1) setActiveConfig(1);
      if (typeof stored?.arenaPartId === 'string' && all.some(p => p.id === stored.arenaPartId)) setArenaPartId(stored.arenaPartId);
      setArena(storedArena(stored));
      setLaunches(restoreLaunches(stored?.launches, DEFAULT_LAUNCHES));
      const nextExperiment = stored?.experiment === 'spin' ? 'spin' : 'battle';
      const restoredFidelity = restoreContactFidelity(stored?.contactFidelity);
      const nextContact = migrateWithdrawnContactSettings(saved, defaults, all, nextExperiment, restoredFidelity, restoredFidelity === 'verified' && restoreInternalRingContactFilter(stored?.filterInternalRingFaces));
      setExperiment(nextExperiment);
      setContactFidelity(nextContact.contactFidelity);
      setFilterInternalRingFaces(nextContact.filterInternalRingFaces);
      if (stored?.contactFidelity !== undefined && stored.contactFidelity !== 'fast' && stored.contactFidelity !== 'verified') setNotice('保存的接触精度无法识别，已恢复快速预览。');
      if (Array.isArray(saved) && saved.some(hasWithdrawnSelections)) setNotice('B、R、T 研究系列已撤下；对应装配槽已替换为保留零件，其余装配和实验设置已保留。');
      if (nextContact.migrated) setNotice('原细分战斗环已撤下，替换环恢复快速预览，内部切面过滤已关闭；其余装配和实验设置已保留。');
      const migration = Array.isArray(saved) && ringMigrationNotice(saved);
      if (migration) setNotice(migration);
      const query = new URLSearchParams(window.location.search);
      const requestedId = query.get('part') || '';
      const requestedPart = ringReplacement(requestedId);
      if (requestedPart && next.parts.some(part => part.id === requestedPart)) {
        setSelectedPartId(requestedPart);
        setPreviewWeight(query.has('weight') ? query.get('weight') !== '0' : requestedId !== 'p2-as3047-grooved');
        setMode('library');
      } else if (query.get('mode') === 'spin') {
        setMode('spin');
      }
      setCatalog(next); setParts(all); setConfigs(defaults);
    }).catch(caught => !cancelled && setError(caught instanceof Error ? caught.message : '零件库加载失败。'));
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    if (!configs) return;
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify({ version: STORAGE_VERSION, configs, activeConfig, arenaPartId, arena, launches, experiment, contactFidelity, filterInternalRingFaces })); } catch { setNotice('浏览器存储空间不足，请导出配置留存。'); }
  }, [configs, activeConfig, arenaPartId, arena, launches, experiment, contactFidelity, filterInternalRingFaces]);

  useEffect(() => { if (!notice) return; const timer = setTimeout(() => setNotice(''), 4000); return () => clearTimeout(timer); }, [notice]);
  useEffect(() => {
    const handle = (event: KeyboardEvent) => {
      if (event.key === 'Escape') { setHelp(false); setEnergyOpen(false); if (!busy) setImportOpen(false); return; }
      if (/INPUT|SELECT|TEXTAREA/.test((event.target as HTMLElement).tagName) || event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.key.toLowerCase() === 'f') viewer.current?.fit();
      if (event.key === ' ' && mode === 'battle' && !help && !importOpen && !energyOpen && !battleFinished && !contactUnavailableReason && (event.target as HTMLElement).tagName !== 'BUTTON' && !['offline', 'error', 'connecting', 'finished'].includes(backendStatus.state)) { event.preventDefault(); setRunning(value => !value); }
    };
    window.addEventListener('keydown', handle); return () => window.removeEventListener('keydown', handle);
  }, [mode, help, importOpen, energyOpen, busy, backendStatus.state, battleFinished, contactUnavailableReason]);

  useEffect(() => {
    if (!help && !importOpen) return;
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const dialog = modalElement.current;
    const focusable = () => Array.from(dialog?.querySelectorAll<HTMLElement>('button:not(:disabled), a[href], input:not(:disabled), select:not(:disabled), [tabindex="0"]') || []);
    focusable()[0]?.focus();
    const trap = (event: KeyboardEvent) => {
      if (event.key !== 'Tab') return;
      const items = focusable();
      const first = items[0], last = items[items.length - 1];
      if (!first) { event.preventDefault(); return; }
      if (event.shiftKey && (document.activeElement === first || !dialog?.contains(document.activeElement))) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && (document.activeElement === last || !dialog?.contains(document.activeElement))) { event.preventDefault(); first.focus(); }
    };
    document.addEventListener('keydown', trap);
    return () => { document.removeEventListener('keydown', trap); previous?.focus(); };
  }, [help, importOpen]);

  const partMap = useMemo(() => new Map(parts.map(p => [p.id, p])), [parts]);
  const selectedPart = partMap.get(selectedPartId);
  useEffect(() => {
    const list = libraryList.current;
    const item = list?.querySelector<HTMLElement>('.library-part.selected');
    if (mode !== 'library' || !list || !item) return;
    const bounds = list.getBoundingClientRect();
    const row = item.getBoundingClientRect();
    if (row.top < bounds.top || row.bottom > bounds.bottom) {
      list.scrollTop += row.top - bounds.top - (bounds.height - row.height) / 2;
    }
  }, [mode, selectedPartId]);
  const current = configs?.[activeConfig];
  const currentPart = current ? partMap.get(current.selections[selectedRole]) : undefined;
  const metrics = useMemo(() => configs ? configs.map(c => assemblyMetrics(c, parts)) : [], [configs, parts]);
  const airDrag = effectiveAirDrag(arena);
  const installedCount = current ? ROLES.filter(({ id }) => current.selections[id]).length : 0;
  const currentShell = current && slottedRing(parts, current.selections.ring);
  const pair = partMap.get(AS3047_PAIR);
  const calibratedPartCount = current ? ROLES.filter(role => current.massOverridesG?.[current.selections[role.id]] !== undefined).length : 0;
  const visibleParts = useMemo(() => parts.filter(part => part.id !== arenaPartId && (showHistory || !part.historical) && (roleFilter === 'all' || part.role === roleFilter) && `${partTitle(part)} ${part.name} ${part.code} part${part.partNumber} ${part.family}`.toLowerCase().includes(filter.toLowerCase())), [parts, showHistory, roleFilter, filter, arenaPartId]);
  const ringOptions = useMemo(() => parts.filter(part => part.role === 'ring' && !part.historical && part.id !== arenaPartId), [parts, arenaPartId]);
  const baseOptions = useMemo(() => parts.filter(part => part.role === 'tip' && !part.historical), [parts]);
  const arenaPart = partMap.get(arenaPartId);
  const battle = useMemo<BattleOptions>(() => ({ arena, launches, running, generation, timeScale, arenaPart, experiment, contactFidelity, filterInternalRingFaces }), [arena, launches, running, generation, timeScale, arenaPart, experiment, contactFidelity, filterInternalRingFaces]);
  const onError = useCallback((message: string) => setError(message), []);
  const onBackendStatus = useCallback((status: BackendStatus) => {
    setBackendStatus(status);
    if (status.state === 'offline' || status.state === 'error' || status.state === 'finished') setRunning(false);
  }, []);
  const onSnapshot = useCallback((next: BattleSnapshot) => {
    setSnapshot(next);
    if (next.result) setRunning(false);
    if (next.time === 0) { lastSampleTime.current = -1; setSeries(old => old.length ? [] : old); return; }
    if (next.time <= lastSampleTime.current) return;
    lastSampleTime.current = next.time;
    setSeries(old => [...old, { a: Math.abs(next.bodies[0]?.omega || 0) * 60 / (2 * Math.PI), b: Math.abs(next.bodies[1]?.omega || 0) * 60 / (2 * Math.PI) }].slice(-160));
  }, []);
  const onSelectRole = useCallback((role: Role) => setSelectedRole(role), []);
  const closeEnergyAnalysis = useCallback(() => setEnergyOpen(false), []);
  const analyzeEnergy = useCallback((query: EnergyAuditQuery, options?: EnergyAuditOptions) => {
    if (!viewer.current) return Promise.reject(new Error('三维物理会话未就绪。'));
    return viewer.current.analyzeEnergy(query, options);
  }, []);

  function resetBattle() { setEnergyOpen(false); setRunning(false); setGeneration(n => n + 1); setSnapshot(EMPTY_SNAPSHOT); setSeries([]); lastSampleTime.current = -1; }
  function switchMode(next: LabMode) { setEnergyOpen(false); setRunning(false); setMode(next); }
  function updateConfig(index: 0 | 1, update: (value: AssemblyConfig) => void) {
    setConfigs(old => { if (!old) return old; const next = clone(old); update(next[index]); next[index].transforms.weight = next[index].transforms.ring; return next; });
    if (mode === 'battle') resetBattle();
  }
  function choosePart(part: PartDefinition, index: 0 | 1 = activeConfig) {
    const withWeight = mode === 'library' ? previewWeight : undefined;
    updateConfig(index, config => installPart(config, part, parts, withWeight));
    setSelectedRole(part.role);
  }
  function toggleWeight(index: 0 | 1, installed: boolean) {
    if (installed && pair) choosePart(pair, index);
    else {
      updateConfig(index, config => { config.selections.weight = ''; });
      setSelectedRole('weight');
    }
  }
  function calibratePartMass(partId: string, massG: number | undefined) {
    if (massG !== undefined && (!finite(massG) || massG < .05 || massG > 1000)) return;
    updateConfig(activeConfig, config => {
      const overrides = { ...config.massOverridesG };
      if (massG === undefined) delete overrides[partId];
      else overrides[partId] = massG;
      if (Object.keys(overrides).length) config.massOverridesG = overrides;
      else delete config.massOverridesG;
    });
  }
  function updateTransform(key: keyof Transform, axis: number, value: number) { updateConfig(activeConfig, config => { config.transforms[selectedRole][key][axis] = value; }); }
  function changeArena<K extends keyof ArenaSettings>(key: K, value: ArenaSettings[K]) {
    setArena(old => {
      const next = normalizeContactParameters({
      ...old, [key]: value,
      ...((key === 'torsionalFriction' || key === 'rollingFriction') && typeof value === 'number' && value > 0 && old.friction === 0 ? { friction: .00001 } : {}),
      ...(key === 'torsionalFriction' && value === 0 ? { rollingFriction: 0 } : {}),
      });
      if (key === 'spinDrag') delete next.airDrag;
      return next;
    }); resetBattle();
  }
  function changeAirDrag(key: keyof AirDragSettings, value: number) {
    setArena(old => ({ ...old, airDrag: { ...effectiveAirDrag(old), [key]: value } })); resetBattle();
  }
  function restoreUniformDrag() {
    setArena(old => { const next = { ...old }; delete next.airDrag; return next; }); resetBattle();
  }
  function changeLaunch(index: 0 | 1, key: keyof LaunchSettings, value: number) {
    setLaunches(old => { const next = clone(old); next[index] = { ...next[index], [key]: value }; return next; }); resetBattle();
  }
  function centerSpin() {
    setLaunches(old => [{ ...old[0], speed: 0, angle: 0, x: 0, y: 0, tilt: 0, tiltAzimuth: 0, nutation: 0, heightMm: 0 }, old[1]]);
    setArena(old => ({ ...old, surface: 'flat' })); resetBattle();
    setNotice('已应用居中平面自转，保留陀螺 A 的转速、旋向与配件。');
  }
  function exportConfig() {
    const payload = { version: STORAGE_VERSION, configs, arena, launches, experiment, contactFidelity, filterInternalRingFaces, note: '单位：实测质量 g；装配和落盘高度 mm / deg；场地与速度 m / m·s⁻¹；摩擦长度 m；线性角速度阻尼 s⁻¹，二次阻力 rad⁻¹；初始倾角/方位 deg；横向角速度扰动 rad/s。airDrag 存在时替代 spinDrag。接触精度 fast=凸包快速预览，verified=战斗环 CAD 外缘细分；两种模式均使用 RK4、原生碰撞检测并关闭多点凸体接触。filterInternalRingFaces 为细分模式的研究性内部切面过滤，缺失默认关闭，需要相应本机服务。自定义零件需在本机已导入。' };
    const url = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' }));
    const anchor = document.createElement('a'); anchor.href = url; anchor.download = 'SPIN-LAB_两套陀螺配置.json'; anchor.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
    setNotice('两套装配配置已导出。');
  }
  async function openConfiguration(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]; event.target.value = ''; if (!file || !configs) return;
    try {
      const data = JSON.parse(await file.text());
      if (![1, STORAGE_VERSION].includes(data.version) || !Array.isArray(data.configs) || data.configs.length !== 2) throw new Error('请选择 SPIN LAB 导出的两套配置 JSON。');
      const next: [AssemblyConfig, AssemblyConfig] = [restoreConfig(data.configs[0], configs[0], parts, true), restoreConfig(data.configs[1], configs[1], parts, true)];
      const nextArena = restoreArena(data.arena, DEFAULT_ARENA, true);
      const nextLaunches = restoreLaunches(data.launches, launches, true);
      const nextContactFidelity = restoreContactFidelity(data.contactFidelity, true);
      const nextInternalRingFilter = restoreInternalRingContactFilter(data.filterInternalRingFaces, true);
      if (nextInternalRingFilter && nextContactFidelity !== 'verified') throw new Error('内部切面过滤需要 CAD 外缘细分模式。');
      if (data.experiment !== undefined && data.experiment !== 'battle' && data.experiment !== 'spin') throw new Error('实验模式必须为 battle 或 spin。');
      const nextExperiment = data.experiment === 'spin' ? 'spin' : 'battle';
      const nextContact = migrateWithdrawnContactSettings(data.configs, next, parts, nextExperiment, nextContactFidelity, nextInternalRingFilter);
      setConfigs(next); setArena(nextArena); setLaunches(nextLaunches); setExperiment(nextExperiment); setContactFidelity(nextContact.contactFidelity); setFilterInternalRingFaces(nextContact.filterInternalRingFaces); resetBattle(); setNotice(ringMigrationNotice(data.configs) || (nextContact.migrated ? '配置已载入；原细分战斗环已撤下，替换环恢复快速预览并关闭内部切面过滤，其余设置保持。' : data.configs.some(hasWithdrawnSelections) ? '配置已载入；已撤下的 B、R、T 零件恢复为保留件，其余设置保持。' : '两套装配、场地、发射参数与接触设置已载入。'));
    } catch (caught) { setError(caught instanceof Error ? caught.message : '配置读取失败。'); }
  }
  async function openModel(event: ChangeEvent<HTMLInputElement>, asArena = false) {
    const file = event.target.files?.[0]; event.target.value = ''; if (!file) return;
    if (file.size > 100 * 1024 * 1024) { setError('模型文件超过 100 MB，请简化后再导入。'); return; }
    setBusy(true); setError(''); setPhase('准备读取本地模型…');
    try {
      const part = await importPart(file, asArena ? 'ring' : importRole, setPhase);
      setParts(old => [...old.filter(p => p.id !== part.id), part]);
      if (asArena) { setArenaPartId(part.id); resetBattle(); setNotice('场地模型已载入；物理表面与围边参数可在右侧校准。'); }
      else { choosePart(part); setSelectedPartId(part.id); setMode('library'); setImportOpen(false); setNotice('模型已加入本机零件库，并应用到当前组合。'); }
    } catch (caught) { setError(caught instanceof Error ? caught.message : '模型导入失败。'); }
    finally { setBusy(false); setPhase(''); }
  }
  async function removeLocalPart(part: PartDefinition) {
    if (!part.custom || busy) return;
    setBusy(true); setPhase('正在移除本地模型…'); setError('');
    try {
      await deleteCustomPart(part.id);
      setConfigs(old => {
        if (!old) return old;
        const next = clone(old);
        for (const config of next) {
          if (config.massOverridesG) delete config.massOverridesG[part.id];
          for (const { id: role } of ROLES) {
          if (config.selections[role] !== part.id) continue;
          const fallback = parts.find(p => role === 'tip' && p.id === 'p4-tip-small-ball') || parts.find(p => p.role === role && !p.custom && p.id.endsWith('-baseline')) || parts.find(p => p.role === role && !p.custom && !p.historical);
          if (fallback) installPart(config, fallback, parts);
          }
        }
        return next;
      });
      if (arenaPartId === part.id) setArenaPartId('');
      setParts(old => old.filter(p => p.id !== part.id));
      setSelectedPartId('ring-gale-final'); resetBattle();
      setNotice('本地模型已移除；使用它的装配槽已恢复基准件。');
    } catch (caught) { setError(caught instanceof Error ? caught.message : '本地模型移除失败。'); }
    finally { setBusy(false); setPhase(''); }
  }
  function startBattle() {
    if (battleFinished || contactUnavailableReason || ['offline', 'error', 'connecting', 'finished'].includes(backendStatus.state)) return;
    setRunning(true);
  }
  function reconnectBackend() { setBackendStatus({ state: 'connecting', message: '正在重新连接本机 3D 刚体后端…' }); resetBattle(); }

  const heading = mode === 'library' ? partTitle(selectedPart) || '选择零件' : mode === 'battle' ? experiment === 'spin' ? '单陀螺 · 自转实验' : '双陀螺 · 运动实验' : current?.name || '装配台';
  const roleMeta = ROLES.find(r => r.id === selectedRole)!;
  const backendUnavailable = backendStatus.state === 'offline' || backendStatus.state === 'error';
  const backendWorking = backendStatus.state === 'running' && running;
  const contenders: (0 | 1)[] = experiment === 'spin' ? [0] : [0, 1];

  return <div className="app-shell">
    <header className="app-header">
      <a className="brand" href="#" onClick={event => event.preventDefault()} aria-label="SPIN LAB 陀螺实验室"><span className="brand-mark"><Layers3 size={23} strokeWidth={1.65} /></span><span><b>SPIN LAB<span className="brand-dot">.</span></b><small>陀螺实验室</small></span><span className="version">LOCAL / 01</span></a>
      <nav className="mode-nav" aria-label="工作模式">{MODES.map(item => <button type="button" key={item.id} className={mode === item.id ? 'active' : ''} onClick={() => switchMode(item.id)}><item.icon size={16} /><span>{item.name}</span></button>)}</nav>
      <div className="header-actions"><span className="local-status"><i />本地已保存</span><button type="button" className="quiet-button import-trigger" onClick={() => setImportOpen(true)} disabled={!configs || busy}><Upload size={15} />导入零件</button><IconButton label="使用说明" onClick={() => setHelp(true)}><CircleHelp size={18} /></IconButton></div>
    </header>

    <main className={`workspace mode-${mode}`}>
      {mode === 'spin' ? <Suspense fallback={<div className="evaluation-data-message"><LoaderCircle size={22} /><p>正在准备自转测试…</p></div>}>
        {catalog && <SpinTest parts={catalog.parts} battle={battle} />}
      </Suspense> : mode === 'evaluation' ? <Suspense fallback={<div className="evaluation-data-message"><LoaderCircle size={22} /><p>正在准备设计评估…</p></div>}><DesignEvaluation configs={configs} parts={parts} metrics={metrics} onEdit={index => { setActiveConfig(index); switchMode('assembly'); }} onInspect={id => {
        setSelectedPartId(id);
        setFilter('');
        setRoleFilter('all');
        setPreviewWeight(false);
        switchMode('library');
      }} /></Suspense> : <>
      <aside className="left-panel panel">
        {mode === 'library' ? <>
          <div className="panel-heading"><div><span className="eyebrow">COMPONENT LIBRARY</span><h2>零件库 <em>{parts.filter(p => p.id !== arenaPartId).length}</em></h2></div><IconButton label="导入零件" onClick={() => setImportOpen(true)}><Upload size={16} /></IconButton></div>
          <div className="library-filters"><label className="search-field"><Search size={15} /><input aria-label="搜索零件" placeholder="搜索名称、方案或编号" value={filter} onChange={event => setFilter(event.target.value)} />{filter && <button type="button" aria-label="清除搜索" onClick={() => setFilter('')}><X size={13} /></button>}</label><div className="filter-row"><select aria-label="零件类型" value={roleFilter} onChange={event => setRoleFilter(event.target.value as Role | 'all')}><option value="all">全部配件</option>{ROLES.map(role => <option key={role.id} value={role.id}>{role.label}</option>)}</select><label className="check-field"><input type="checkbox" checked={showHistory} onChange={event => setShowHistory(event.target.checked)} />历史版</label></div></div>
          <div className="part-list" ref={libraryList}>{visibleParts.map(part => <button type="button" key={part.id} className={`library-part ${selectedPartId === part.id ? 'selected' : ''}`} onClick={() => setSelectedPartId(part.id)}><div className="part-thumb">{part.previewUrl ? <img src={part.previewUrl} alt="" loading="lazy" /> : <Box size={25} />}</div><div><span className="part-code">{part.code} {part.custom && '· 本地导入'}</span><b>{partTitle(part)}</b><small>{part.family}{part.historical ? ' · 历史版本' : ''}</small></div>{selectedPartId === part.id && <span className="selection-dot" />}</button>)}{!visibleParts.length && <div className="empty-list"><Search size={25} /><p>没有找到匹配的零件</p><button type="button" onClick={() => { setFilter(''); setRoleFilter('all'); setShowHistory(true); }}>清除筛选</button></div>}</div>
          <div className="panel-bottom-note"><ShieldCheck size={14} /><span>STEP 实体生成的真实预览网格</span></div>
        </> : mode === 'assembly' ? <>
          <div className="panel-heading"><div><span className="eyebrow">ASSEMBLY WORKBENCH</span><h2>组合装配</h2></div><span className="count-tag">{installedCount} 个配件</span></div>
          <div className="config-tabs" role="group" aria-label="当前陀螺配置">{[0, 1].map(index => <button type="button" key={index} className={activeConfig === index ? 'selected' : ''} onClick={() => setActiveConfig(index as 0 | 1)}><span className={`pilot-letter pilot-${index}`}>{index ? 'B' : 'A'}</span>陀螺 {index ? 'B' : 'A'}{activeConfig === index && <Check size={13} />}</button>)}</div>
          <div className="slots-list">{ROLES.map((role, index) => {
            const part = current ? partMap.get(current.selections[role.id]) : undefined;
            const weightSlot = role.id === 'weight';
            const slotted = currentShell && current?.selections.ring === currentShell.id;
            return <div key={role.id} className={`assembly-slot ${selectedRole === role.id ? 'selected' : ''}`}>
              <button type="button" className="slot-main" onClick={() => setSelectedRole(role.id)}>
                <span className="slot-order">{String(index + 1).padStart(2, '0')}</span>
                <span className="slot-thumb">{part?.previewUrl ? <img src={part.previewUrl} alt="" /> : <Layers3 size={21} />}</span>
                <span className="slot-text"><small>{role.subtitle}</small><b>{role.label}</b></span>
              </button>
              {part && <button type="button" className="slot-visibility"
                title={current?.visible[role.id] ? '仅隐藏显示，仍计入质量' : '显示零件'}
                aria-label={`${current?.visible[role.id] ? '隐藏' : '显示'}${role.label}`}
                onClick={() => updateConfig(activeConfig, config => { config.visible[role.id] = !config.visible[role.id]; })}>
                {current?.visible[role.id] ? <Eye size={14} /> : <EyeOff size={14} />}
              </button>}
              <label className="slot-select">
                {weightSlot ? <select aria-label="替换配重钢片" value={current?.selections.weight || ''}
                  disabled={!currentShell || !pair} onChange={event => toggleWeight(activeConfig, Boolean(event.target.value))}>
                  <option value="">{slotted ? '空槽 · 未安装' : currentShell ? '未安装' : '此战斗环无适配槽'}</option>
                  <option value={AS3047_PAIR}>{slotted ? 'SKF AS3047 × 2' : '装两片并换同款槽版'}</option>
                </select> : <select aria-label={`替换${role.label}`} value={current?.selections[role.id] || ''}
                  onChange={event => { const next = partMap.get(event.target.value); if (next) choosePart(next); }}>
                  {parts.filter(p => p.role === role.id && p.id !== arenaPartId && (!p.historical || p.id === part?.id))
                    .map(p => <option value={p.id} key={p.id}>{partTitle(p)}</option>)}
                </select>}
                <ChevronDown size={12} />
              </label>
            </div>;
          })}</div>
          <div className="assembly-tip"><ArrowLeftRight size={15} /><p>钢片按两片成组装卸。卸下后保留空槽，切回原版可对比完整环体。</p></div>
          <div className="left-export"><button type="button" className="quiet-button" onClick={exportConfig} disabled={!configs}><ArrowDownToLine size={14} />导出配置</button><button type="button" className="quiet-button" onClick={() => configInput.current?.click()} disabled={!configs}><FolderOpen size={14} />载入配置</button></div>
        </> : <>
          <div className="panel-heading"><div><span className="eyebrow">MATCH SETUP</span><h2>{experiment === 'spin' ? '自转配置' : '对战配置'}</h2></div><span className="count-tag">{experiment === 'spin' ? '1 枚陀螺' : '2 枚陀螺'}</span></div>
          <section className="experiment-selector"><label className="select-field"><span>实验模式</span><select aria-label="实验模式" value={experiment} onChange={event => { setExperiment(event.target.value as 'battle' | 'spin'); resetBattle(); }}><option value="battle">双陀螺对战</option><option value="spin">单陀螺自转（A）</option></select></label>{experiment === 'spin' && <><button type="button" className="quiet-button centered-spin" onClick={centerSpin}><Crosshair size={13} />居中自转</button><p className="micro-copy">切为平面，清零 A 的平移、倾角与横向扰动；保留转速和配件。</p></>}</section>
          <div className="battle-contenders">{contenders.map(index => {
            const choice = configs?.[index].selections;
            const shell = choice && slottedRing(parts, choice.ring);
            return <section className={`contender contender-${index}`} key={index}>
              <div className="contender-heading"><span className={`pilot-letter pilot-${index}`}>{index ? 'B' : 'A'}</span><div><h3>{configs?.[index].name || `陀螺 ${index ? 'B' : 'A'}`}</h3><small>{fmt(metrics[index]?.massG || 0)} g · Ø{fmt((metrics[index]?.radiusMm || 0) * 2)} mm</small></div><button type="button" title={`编辑陀螺${index ? 'B' : 'A'}装配`} aria-label={`编辑陀螺${index ? 'B' : 'A'}装配`} onClick={() => { setActiveConfig(index); switchMode('assembly'); }}><ArrowUpRight size={16} /></button></div>
              <label className="select-field"><span>战斗环</span><select aria-label={`陀螺${index ? 'B' : 'A'}战斗环`} value={configs?.[index].selections.ring || ''} onChange={event => { const part = partMap.get(event.target.value); if (part) choosePart(part, index); }}>{ringOptions.map(p => <option key={p.id} value={p.id}>{partTitle(p)}</option>)}</select></label>
              {shell && choice && <label className="select-field contender-tip-select"><span>配重钢片</span>
                <select aria-label={`陀螺${index ? 'B' : 'A'}配重钢片`} value={choice.weight}
                  onChange={event => toggleWeight(index, Boolean(event.target.value))}>
                  <option value="">{choice.ring === shell.id ? '空槽 · 未安装' : '未安装'}</option>
                  <option value={AS3047_PAIR}>{choice.ring === shell.id ? 'SKF AS3047 × 2' : '装两片并换同款槽版'}</option>
                </select>
              </label>}
              <label className="select-field contender-tip-select"><span>part4 底座</span><select aria-label={`陀螺${index ? 'B' : 'A'} part4 底座`} value={configs?.[index].selections.tip || ''} onChange={event => { const part = partMap.get(event.target.value); if (part) choosePart(part, index); }}>{baseOptions.map(p => <option key={p.id} value={p.id}>{p.id === 'p4-baseline' ? '原始底座 · 无陀尖' : p.name}</option>)}</select></label>
              <div className="field-grid"><Field label="起始转速" value={launches[index].rpm} unit="rpm" min={0} max={20000} step={100} onChange={v => changeLaunch(index, 'rpm', v)} /><label className="select-field"><span>旋转方向</span><select aria-label={`陀螺${index ? 'B' : 'A'}旋转方向`} value={launches[index].direction} onChange={event => changeLaunch(index, 'direction', Number(event.target.value))}><option value={1}>逆时针</option><option value={-1}>顺时针</option></select></label><Field label="发射速度" value={launches[index].speed} unit="m/s" min={0} max={3} step={.05} onChange={v => changeLaunch(index, 'speed', v)} /><Field label="发射方向" value={launches[index].angle} unit="°" min={-360} max={360} step={5} onChange={v => changeLaunch(index, 'angle', v)} /></div>
              <div className="launch-attitude"><h4>三维发射姿态</h4><div className="field-grid"><Field label="起始倾角" value={launches[index].tilt ?? 0} unit="°" min={0} max={85} step={.5} onChange={v => changeLaunch(index, 'tilt', v)} /><Field label="倾斜方位" value={launches[index].tiltAzimuth ?? 0} unit="°" min={-360} max={360} step={5} onChange={v => changeLaunch(index, 'tiltAzimuth', v)} /><Field label="横向角速度扰动" value={launches[index].nutation ?? 0} unit="rad/s" min={0} max={50} step={.1} onChange={v => changeLaunch(index, 'nutation', v)} /></div><p className="micro-copy">倾角与横向扰动参与真实三维姿态计算，可调整为 0 观察理想发射。</p></div>
              <details className="launch-position"><summary>初始位置 <ChevronDown size={12} /></summary><div className="field-grid"><Field label="X" value={launches[index].x} unit="m" min={-.5} max={.5} step={.005} onChange={v => changeLaunch(index, 'x', v)} /><Field label="Y" value={launches[index].y} unit="m" min={-.5} max={.5} step={.005} onChange={v => changeLaunch(index, 'y', v)} /><Field label="落盘高度" value={launches[index].heightMm ?? 0} unit="mm" min={0} max={500} step={1} onChange={v => changeLaunch(index, 'heightMm', v)} /></div><p className="micro-copy">相对自动贴地位置抬高后发射，0 mm 表示贴地起始。</p></details>
            </section>;
          })}</div>
          <div className="battle-note"><Crosshair size={15} /><p>发射方向按俯视坐标：0° 朝 +X，90° 朝 +Y。</p></div>
        </>}
      </aside>

      <section className="viewport-section" aria-label="三维工作区">
        <div className="viewport-heading"><span className="eyebrow">{mode === 'assembly' ? 'LIVE ASSEMBLY' : mode === 'library' ? 'STEP GEOMETRY' : 'DYNAMICS PLAYGROUND'}</span><h1>{heading}</h1><p>{mode === 'assembly' ? '在已确认的中心接口上，探索新的整体组合。' : mode === 'library' ? `${selectedPart?.family || '模型库'} · 拖动旋转，滚轮缩放` : experiment === 'spin' ? '独立观察陀螺 A 的自转、接触摩擦与姿态变化。' : '本机三维刚体计算，观察进动、章动与空间碰撞。'}</p></div>
        <div className="viewport-tools"><div className="view-select"><select aria-label="切换视角" defaultValue="iso" onChange={event => viewer.current?.setView(event.target.value as 'iso' | 'top' | 'front' | 'bottom')}><option value="iso">等轴视图</option><option value="top">俯视图</option><option value="front">前视图</option><option value="bottom">底视图</option></select><ChevronDown size={12} /></div><IconButton label="适应视图（F）" onClick={() => viewer.current?.fit()}><Expand size={16} /></IconButton><IconButton label="保存视图截图" onClick={() => viewer.current?.screenshot()}><ArrowDownToLine size={16} /></IconButton></div>
        {configs ? <Suspense fallback={<div className="viewport-loading"><LoaderCircle size={24} /><span>正在准备三维视口…</span></div>}><LabViewport ref={viewer} mode={mode} parts={parts} configs={configs} activeConfig={activeConfig} selectedPartId={selectedPartId} previewWeight={previewWeight} highlightRole={mode === 'assembly' ? selectedRole : null} explode={explode} wireframe={wireframe} xray={xray} showGrid={showGrid} spinRpm={spinRpm} battle={battle} onSelectRole={onSelectRole} onSnapshot={onSnapshot} onError={onError} onBackendStatus={onBackendStatus} /></Suspense> : <div className="viewport-loading"><LoaderCircle size={24} /><span>{error ? '零件库未能载入' : '正在读取本地零件库…'}</span>{error && <button type="button" onClick={() => location.reload()}>重新加载</button>}</div>}
        <div className="viewport-corner top-left"><i /><i /></div><div className="viewport-corner bottom-right"><i /><i /></div>
        {mode === 'battle' ? <div className="battle-hud"><div><span className="hud-label">SIMULATION TIME</span><b>{fmt(snapshot.time, 2)}<small>s</small></b></div>{experiment === 'battle' && <><span className="hud-divider" /><div><span className="hud-label">CONTACTS</span><b>{String(snapshot.collisions).padStart(2, '0')}</b></div></>}<span className={`simulation-state ${backendWorking ? 'live' : ''}`}><i />{battleFinished ? '实验已结束' : backendUnavailable ? '计算已中断' : backendStatus.state === 'connecting' ? '连接后端' : running ? backendWorking ? '正在模拟' : '准备计算' : snapshot.time ? '已暂停' : '等待发射'}</span></div> : <div className="viewport-label"><span className="view-axis"><b>Z</b> ↑</span><span>{mode === 'assembly' ? '同轴装配 · 姿态可校准' : selectedPart ? `${selectedPart.dimensions.map(n => fmt(n)).join(' × ')} mm` : '毫米 / mm'}</span></div>}
        <div className="viewport-bottom"><div className="display-tools">{mode !== 'battle' && <IconButton label="显示网格" active={showGrid} onClick={() => setShowGrid(v => !v)}><Grid2X2 size={16} /></IconButton>}<IconButton label="线框显示" active={wireframe} onClick={() => setWireframe(v => !v)}><Box size={16} /></IconButton><IconButton label="透视内部结构" active={xray} onClick={() => setXray(v => !v)}><Layers3 size={16} /></IconButton><span className="tool-divider" /><span className="mouse-hint">拖动旋转 · 右键平移</span></div>{mode !== 'battle' && <span className="actual-mesh"><i />实际 STEP 几何</span>}</div>
        {mode === 'battle' && snapshot.result && <div className="battle-result" role="status"><span className="eyebrow">RING OUT / {fmt(snapshot.result.time, 2)} s</span><h2>{snapshot.result.loserIndices.map(index => `陀螺 ${index ? 'B' : 'A'}`).join('、')}出场</h2><p>{snapshot.result.message || '已越过场地边界，实验结束。'}</p><button type="button" className="quiet-button" onClick={resetBattle}><RotateCcw size={13} />重置实验</button></div>}
        {mode === 'battle' && <div className="battle-transport"><button type="button" className={`primary-button launch-button ${running ? 'is-running' : ''}`} onClick={() => running ? setRunning(false) : startBattle()} disabled={!configs || battleFinished || !!contactUnavailableReason || backendUnavailable || backendStatus.state === 'connecting' || backendStatus.state === 'finished'}>{running ? <Pause size={16} fill="currentColor" /> : <Play size={16} fill="currentColor" />}{battleFinished || backendStatus.state === 'finished' ? '已结束 · 请重置' : running ? '暂停模拟' : snapshot.time ? '继续模拟' : experiment === 'spin' ? '开始自转' : '开始对战'}</button><IconButton label="重置模拟" onClick={resetBattle}><RotateCcw size={17} /></IconButton><span className="transport-divider" /><div className="speed-controls" role="group" aria-label="模拟速度">{[.01, .1, .25, 1].map(speed => <button type="button" key={speed} className={timeScale === speed ? 'active' : ''} onClick={() => setTimeScale(speed)}>{speed}×</button>)}</div></div>}
      </section>

      <aside className="right-panel panel">
        {mode === 'assembly' && current ? <>
          <div className="panel-heading"><div><span className="eyebrow">PART INSPECTOR</span><h2>{roleMeta.label}</h2></div><span className="inspector-role-dot" style={{ background: roleMeta.color }} /></div>
          <div className="inspector-scroll">
            <section className="inspector-section">
              <div className="section-title"><h3>当前零件</h3><span>{currentPart?.code}</span></div>
              {currentPart ? <>
                <div className="current-part-name">{partTitle(currentPart)}</div>
                <dl className="specs-list">
                  <div><dt>外形尺寸</dt><dd>{currentPart.dimensions.map(v => fmt(v)).join(' × ')} <small>mm</small></dd></div>
                  <div><dt>实体体积</dt><dd>{fmt(currentPart.volumeMm3 / 1000, 2)} <small>cm³</small></dd></div>
                  <div><dt>{selectedRole === 'weight' ? '两片总质量' : currentPart.originalRingId ? '环体质量' : '零件质量'}</dt>
                    <dd>{fmt(current.massOverridesG?.[currentPart.id] ?? cadMassG(currentPart, current.density), 2)} <small>g</small></dd></div>
                </dl>
                <MassCalibration key={`${activeConfig}:${currentPart.id}`} cadMassG={cadMassG(currentPart, current.density)}
                  cadVolumeMm3={currentPart.volumeMm3} geometryEstimated={currentPart.geometryEstimated}
                  measuredMassG={current.massOverridesG?.[currentPart.id]} partName={currentPart.name}
                  isWeight={selectedRole === 'weight'} pilot={activeConfig ? 'B' : 'A'}
                  onChange={massG => calibratePartMass(currentPart.id, massG)} />
              </> : <div className="current-part-name">未安装钢片</div>}
              {selectedRole === 'tip' && <TipContactInfo part={currentPart} />}
              {(selectedRole === 'weight' || selectedRole === 'ring') && currentShell && pair &&
                <div className="steel-stack">
                  <div className="section-title"><h3>SKF AS3047 × 2</h3>
                    <span>{current.selections.weight ? '已安装' : currentShell.id === current.selections.ring ? '空槽' : '原版'}</span>
                  </div>
                  <p>每片 30 × 47 × 1 mm，两片共 {fmt(current.massOverridesG?.[pair.id] ?? cadMassG(pair, current.density), 2)} g。钢片跟随战斗环的位置和角度。</p>
                  <button className="quiet-button full-width" type="button"
                    onClick={() => toggleWeight(activeConfig, !current.selections.weight)}>
                    <Layers3 size={14} />{current.selections.weight ? '卸下两片，保留空槽' : currentShell.id === current.selections.ring ? '装入两片钢片' : '换同款双片槽版并装入钢片'}
                  </button>
                </div>}
              {selectedRole === 'weight' && !currentShell && <p className="micro-copy">请先选择带双片槽的战斗环。</p>}
            </section>
            {selectedRole !== 'weight' && <section className="inspector-section"><div className="section-title"><h3>装配姿态</h3><button type="button" title="恢复建议姿态" onClick={() => currentPart && updateConfig(activeConfig, config => { config.transforms[selectedRole] = clone(currentPart.defaultTransform); })}><RotateCcw size={12} />默认</button></div><p className="section-caption">位移 / mm</p><div className="axis-fields">{['X', 'Y', 'Z'].map((axis, i) => <Field key={axis} label={axis} value={current.transforms[selectedRole].position[i]} step={.1} onChange={v => updateTransform('position', i, v)} />)}</div><p className="section-caption">旋转 / °</p><div className="axis-fields">{['X', 'Y', 'Z'].map((axis, i) => <Field key={axis} label={axis} value={current.transforms[selectedRole].rotation[i]} min={-360} max={360} step={1} onChange={v => updateTransform('rotation', i, v)} />)}</div></section>}
            <section className="inspector-section"><div className="section-title"><h3>查看结构</h3><Layers3 size={13} /></div><RangeField label="爆炸展开" value={explode} max={1} step={.01} text={`${Math.round(explode * 100)}%`} onChange={setExplode} /><RangeField label="旋转预览" value={spinRpm} max={600} step={10} text={`${spinRpm} rpm`} onChange={setSpinRpm} /><p className="micro-copy">慢速几何预览；对战转速在模拟页设置。</p></section><section className="inspector-section"><div className="section-title"><h3>组合参数</h3><span>陀螺 {activeConfig ? 'B' : 'A'}</span></div><label className="text-field"><span>组合名称</span><input aria-label="组合名称" value={current.name} maxLength={60} onChange={event => updateConfig(activeConfig, config => { config.name = event.target.value; })} /></label><Field label="打印件密度" value={current.density} min={.2} max={20} step={.01} unit="g/cm³" onChange={v => updateConfig(activeConfig, config => { config.density = v; })} /><div className="assembly-metrics"><div><span>组合质量</span><b>{fmt(metrics[activeConfig]?.massG || 0)}<small>g</small></b></div><div><span>组合总高</span><b>{fmt(metrics[activeConfig]?.heightMm || 0)}<small>mm</small></b></div></div><p className="micro-copy">{calibratedPartCount ? `${calibratedPartCount}/${installedCount} 个配件使用实测质量，其余按各自的材料密度估算。` : '打印件按所选密度估算，钢片按 7.85 g/cm³ 计算。'}</p></section><section className="assembly-calibration"><ShieldCheck size={15} /><p>{catalog?.assemblyNote || '建议姿态用于同轴装配预览，轴向间隙和锁定转角可按实物校准。'}</p></section></div>
        </> : mode === 'library' ? <>
          <div className="panel-heading"><div><span className="eyebrow">MODEL DETAILS</span><h2>零件信息</h2></div><Box size={17} /></div>
          <div className="inspector-scroll">{selectedPart && <><section className="inspector-section"><span className="model-family-tag">{selectedPart.code} / {selectedPart.family}</span><h3 className="model-detail-title">{partTitle(selectedPart)}</h3><p className="model-detail-subtitle">{ROLES.find(r => r.id === selectedPart.role)?.label} · {selectedPart.role === 'weight' ? '两片一组' : 'part' + selectedPart.partNumber}</p><dl className="specs-list"><div><dt>X</dt><dd>{fmt(selectedPart.dimensions[0], 2)} <small>mm</small></dd></div><div><dt>Y</dt><dd>{fmt(selectedPart.dimensions[1], 2)} <small>mm</small></dd></div><div><dt>Z</dt><dd>{fmt(selectedPart.dimensions[2], 2)} <small>mm</small></dd></div><div><dt>{selectedPart.originalRingId ? '环体体积' : '实体体积'}</dt><dd>{fmt(selectedPart.volumeMm3 / 1000, 2)} <small>cm³</small></dd></div><div><dt>回转包络</dt><dd>Ø{fmt(selectedPart.radiusMm * 2, 2)} <small>mm</small></dd></div></dl>
              <SteelStackInfo part={selectedPart} parts={parts} loaded={previewWeight} onChange={setPreviewWeight}
                onSelect={id => {
                  setFilter('');
                  if (roleFilter !== 'all') setRoleFilter(partMap.get(id)?.role || 'all');
                  setSelectedPartId(id);
                }} />
              {selectedPart.role === 'tip' && <TipContactInfo part={selectedPart} />}</section><section className="inspector-section apply-section"><div className="section-title"><h3>应用到组合</h3><ArrowLeftRight size={13} /></div><div className="apply-buttons">{([0, 1] as const).map(index => <button type="button" className="apply-button" key={index} disabled={selectedPart.role === 'weight' && !slottedRing(parts, configs?.[index].selections.ring || '')} onClick={() => { choosePart(selectedPart, index); setActiveConfig(index); setNotice(`${selectedPart.name} 已应用到陀螺 ${index ? 'B' : 'A'}。`); }}><span className={`pilot-letter pilot-${index}`}>{index ? 'B' : 'A'}</span><span>替换配件</span><ArrowUpRight size={14} /></button>)}</div><button type="button" className="primary-button full-width" disabled={selectedPart.role === 'weight' && !currentShell} onClick={() => { choosePart(selectedPart); switchMode('assembly'); }}><Boxes size={15} />在装配台查看</button>{selectedPart.stepUrl && <a className="quiet-button download-model" href={selectedPart.stepUrl} download><ArrowDownToLine size={14} />{selectedPart.originalRingId ? '下载打印环体 STEP' : selectedPart.role === 'weight' ? '下载两片钢片 STEP' : '下载 STEP'}</a>}{selectedPart.custom && <button type="button" className="delete-model-button" disabled={busy} onClick={() => void removeLocalPart(selectedPart)}><Trash2 size={13} />移除本地模型</button>}</section><section className="inspector-section"><RangeField label="旋转预览" value={spinRpm} max={600} step={10} text={`${spinRpm} rpm`} onChange={setSpinRpm} /></section><div className="library-model-note"><ShieldCheck size={17} /><p>{selectedPart.historical ? '这是保留的历史版本。新外环的中心接口以参数化打印适配基准为准。' : selectedPart.custom ? '本机导入的网格数据已保存在浏览器中。导入模型的单位按毫米处理。' : '模型来自项目 STEP 零件库，可用于装配预览和方案对比。'}</p></div></>}</div>
        </> : <>
          <div className="panel-heading"><div><span className="eyebrow">EXPERIMENT MONITOR</span><h2>实验监视器</h2></div><span className={`live-tag backend-${backendStatus.state}`}>{battleFinished ? '已结束' : BACKEND_LABELS[backendStatus.state]}</span></div>
          <div className="inspector-scroll">
            <section className={`backend-status-card backend-${backendStatus.state}`}><div className="backend-title"><span className="backend-indicator" /><h3>本机 3D 刚体后端</h3><span role="status">{BACKEND_LABELS[backendStatus.state]}</span></div><p>{backendStatus.message}</p>{finite(backendStatus.rtf) && <div className="backend-performance"><span>计算效率</span><b>{fmt(backendStatus.rtf, 2)}×</b></div>}{backendStatus.integrator && <div className="backend-performance"><span>实际积分器</span><b>{backendStatus.integrator}</b></div>}{typeof backendStatus.multiCCD === 'boolean' && <div className="backend-performance"><span>多点凸体接触</span><b>{backendStatus.multiCCD ? '开' : '关'}</b></div>}{backendUnavailable && <button type="button" className="quiet-button" onClick={reconnectBackend}><RotateCcw size={12} />重新连接后端</button>}<small>物理在本机计算，网页显示三维结果。计算效率 1× 表示接近实时，低于 1× 表示求解速度不足。</small><p className="micro-copy">各零件固定为同一刚体。高速对称外形可能出现频闪，使用 0.01× 可看清同步旋转。</p></section>
            <section className="inspector-section contact-fidelity-section">
              <div className="section-title"><h3>接触精度</h3><ShieldCheck size={14} /></div>
              <label className="select-field arena-surface"><span>计算方式</span><select aria-label="接触精度" aria-describedby="contact-fidelity-description" value={contactFidelity} onChange={event => { const next = restoreContactFidelity(event.target.value, true); setContactFidelity(next); if (next === 'fast') setFilterInternalRingFaces(false); setError(''); resetBattle(); }}><option value="fast">快速预览</option><option value="verified">CAD 外缘细分</option></select></label>
              <p id="contact-fidelity-description" className="micro-copy">{contactFidelity === 'fast' ? '使用凸包近似战斗环，计算较快；凹口和弯钩接触会简化。' : '使用经 CAD 检查的战斗环外缘分片，计算较慢。其余配件按各自接触模型处理。'}</p>
              {contactFidelity === 'verified' && <>
                <label className="check-field research-contact-toggle"><input type="checkbox" checked={filterInternalRingFaces} onChange={event => { setFilterInternalRingFaces(event.target.checked); setError(''); resetBattle(); }} aria-describedby="internal-ring-filter-description" />过滤内部切面（研究）</label>
                <p id="internal-ring-filter-description" className="micro-copy">排除分块内部面的虚假撞击。当前研究仍对步长和接触刚度敏感，用于比较模型影响。</p>
              </>}
              {contactUnavailableReason && backendStatus.state !== 'connecting' && <p className="micro-copy" role="status">{contactUnavailableReason}</p>}
              {hasVerifiedNativeContactStatus(backendStatus) && <p className="micro-copy">后端已确认 CAD 细分、RK4 与多点凸体接触关闭。{backendStatus.internalRingContactFilter?.active ? '内部切面过滤已启用。' : '内部切面过滤未启用。'}几何检查与对战性能验证分别记录。</p>}
            </section>
            <section className="inspector-section monitor-section"><div className={`rpm-readings ${experiment === 'spin' ? 'is-single' : ''}`}>{contenders.map(index => <div key={index}><span className={`pilot-indicator indicator-${index}`} />陀螺 {index ? 'B' : 'A'}<b>{Math.round(Math.abs(snapshot.bodies[index]?.omega || 0) * 60 / (2 * Math.PI)).toLocaleString()}<small>rpm</small></b></div>)}</div><Sparkline series={series} single={experiment === 'spin'} /><div className={`attitude-readings ${experiment === 'spin' ? 'is-single' : ''}`}>{contenders.map(index => { const body = snapshot.bodies[index]; const tilt = body?.tilt ?? 0; const toppled = body?.toppled ?? tilt > 60; return <div key={index}><span>陀螺 {index ? 'B' : 'A'} 倾角</span><b>{fmt(tilt, 1)}<small>°</small></b><em className={body?.outOfBounds || toppled ? 'is-fallen' : ''}>{body?.outOfBounds ? '出场' : toppled ? '倾倒' : tilt > 15 ? '倾斜' : '低倾角'}</em></div>; })}</div><p className="micro-copy">倾角为自旋轴与竖直方向的夹角；主体或战斗环触地、或大倾角时标记倾倒，继续观察接触运动。</p><div className="monitor-energy"><span>机械能（含重力势能）</span><b>{fmt(snapshot.energy, 4)} <small>J</small></b></div></section>
            <section className="energy-entry"><button type="button" className="quiet-button" disabled={!configs || backendUnavailable || backendStatus.state === 'connecting' || busy} onClick={() => { setRunning(false); setEnergyOpen(true); }}><ChartNoAxesCombined size={17} />碰撞能量分析</button><p>选择陀螺与近期碰撞，查看接触净功、角阻尼和收支误差。打开后暂停原局。</p></section>
            <section className="inspector-section arena-settings"><div className="section-title"><h3>场地与接触</h3><Settings2 size={14} /></div>
              <label className="select-field arena-surface"><span>场地模式</span><select aria-label="场地模式" value={arena.surface} onChange={event => changeArena('surface', event.target.value as 'bowl' | 'flat')}><option value="bowl">碗形战斗盘</option><option value="flat">有围边平面</option></select></label>
              {arena.surface === 'bowl' && <p className="micro-copy">浅碗接触法向尚未通过数值验收；已完成的法向修正验证覆盖有围边平面。</p>}
              <div className="field-grid"><Field label="场地半径" value={Math.round(arena.radius * 1000)} unit="mm" min={90} max={1500} step={5} onChange={v => changeArena('radius', v / 1000)} /><Field label="围边高度" value={Math.round(arena.wallHeight * 1000)} unit="mm" min={5} max={500} step={5} onChange={v => changeArena('wallHeight', v / 1000)} />{arena.surface === 'bowl' && <Field label="碗底深度" value={Math.round(arena.bowlDepth * 1000)} unit="mm" min={0} max={100} step={1} onChange={v => changeArena('bowlDepth', v / 1000)} />}</div>
              <div className="field-grid"><Field label="地面滑动摩擦" value={arena.friction} unit="μ" min={0} max={2} step={.01} onChange={v => changeArena('friction', v)} /><Field label="环 / 墙恢复参数" value={arena.restitution} min={0} max={1} step={.05} onChange={v => changeArena('restitution', v)} /></div><Field label="角速度阻尼" value={arena.spinDrag} min={0} max={1} step={.005} unit="s⁻¹" onChange={v => changeArena('spinDrag', v)} />
              <p className="micro-copy">撞到围壁后继续模拟；越过围壁上沿并飞到外侧才结束实验。</p>
              <p className="micro-copy">{arena.airDrag ? '当前使用下方分轴参数。修改此统一值会恢复各轴相同的线性阻尼。' : '各轴使用相同的线性阻尼；展开高级设置可分别调整。'}</p>
              <details className="contact-parameters air-drag-parameters"><summary>分轴空气阻力（高级）<ChevronDown size={12} /></summary><div className="field-grid"><Field label="自旋轴线性" value={airDrag.axialLinear} unit="s⁻¹" min={0} max={100} step={.005} onChange={v => changeAirDrag('axialLinear', v)} /><Field label="横向线性" value={airDrag.transverseLinear} unit="s⁻¹" min={0} max={100} step={.005} onChange={v => changeAirDrag('transverseLinear', v)} /><Field label="自旋轴二次" value={airDrag.axialQuadratic} unit="rad⁻¹" min={0} max={.1} step={.00001} onChange={v => changeAirDrag('axialQuadratic', v)} /><Field label="横向二次" value={airDrag.transverseQuadratic} unit="rad⁻¹" min={0} max={.1} step={.00001} onChange={v => changeAirDrag('transverseQuadratic', v)} /></div><p className="micro-copy">自旋轴沿陀螺自身 Z 轴，横向为另外两轴。正系数消耗旋转能量，二次项随角速度增大而增强；这些经验参数尚未用实测标定。</p><p className="micro-copy">修改任一项后，四项分轴参数会替代统一阻尼，二者不会叠加。</p>{arena.airDrag && <button type="button" className="quiet-button air-drag-reset" onClick={restoreUniformDrag}><RotateCcw size={12} />恢复统一阻尼 {fmt(arena.spinDrag, 3)} s⁻¹</button>}</details>
              <details className="contact-parameters"><summary>接触参数与耗能 <ChevronDown size={12} /></summary><Field label="环 / 墙滑动摩擦" value={arena.collisionFriction} unit="μ" min={0} max={2} step={.01} onChange={v => changeArena('collisionFriction', v)} /><div className="field-grid"><Field label="扭转摩擦长度" value={Number((arena.torsionalFriction * 1000).toFixed(6))} unit="mm" min={0} max={10} step={.01} onChange={v => changeArena('torsionalFriction', v / 1000)} /><Field label="滚动摩擦长度" value={Number((arena.rollingFriction * 1000).toFixed(6))} unit="mm" min={0} max={10} step={.01} onChange={v => changeArena('rollingFriction', v / 1000)} /></div><p className="micro-copy">滑动摩擦上限 Fₜ ≤ μN；扭转和滚动参数是长度，越大对应阻力矩越大。此处以 mm 显示，配置文件以 m 保存。非零摩擦长度最小 0.01 mm；滚动阻力启用时同时保留扭转阻力。地面摩擦设 0 会同时关闭扭转和滚动，可单独保留角速度阻尼。</p><p className="micro-copy">地面近似不反弹。环 / 墙恢复参数 e 控制法向回弹；理想正碰的法向相对动能比例为 e²，e=0.6 时约保留 36%。整机自旋与平移仍会交换能量，接触刚度和阻尼的映射需实物标定。</p></details>
              <button type="button" className="quiet-button arena-import" onClick={() => arenaInput.current?.click()} disabled={busy}><Upload size={14} />载入场地 STEP / STL</button>{arenaPart ? <div className="arena-file"><FileBox size={13} /><span title={arenaPart.name}>{arenaPart.name}</span><button type="button" title="恢复参数场地" aria-label="恢复参数场地" onClick={() => { setArenaPartId(''); resetBattle(); }}><X size={13} /></button></div> : <p className="micro-copy">{arena.surface === 'flat' ? '当前使用有围边平面，可进行自转摩擦实验。' : '当前使用可调碗形战斗盘。'}</p>}{arenaPart && <p className="micro-copy">导入模型用于外观；接触使用所选平面或碗形及上方边界参数。</p>}
            </section><section className="inspector-section event-section"><div className="section-title"><h3>碰撞记录</h3><span>{snapshot.events.length} 条</span></div><div className="event-list">{snapshot.events.length ? snapshot.events.slice(0, 12).map((event, i) => <div key={`${event.time}-${i}`}><time>{fmt(event.time, 2)}s</time><p>{event.text}</p></div>) : <div className="empty-events"><Swords size={20} /><p>发射后在这里记录接触事件</p></div>}</div></section><button type="button" className="simulation-model-button" onClick={() => setHelp(true)}><CircleHelp size={14} /><span>本机 3D 刚体 · 倾倒与章动</span><ArrowUpRight size={12} /></button></div>
        </>}
      </aside>
      </>}
    </main>

    <footer className="status-bar"><div><span className={`status-dot ${error ? 'error' : ''}`} /><span>{busy ? phase : error ? '需要处理的问题' : catalog ? '本地工作区已就绪' : '正在载入零件库'}</span></div><div><span>{parts.filter(p => p.id !== arenaPartId).length} 个模型</span><i /><span>单位 mm</span><i /><span>Three.js / STEP</span><button type="button" onClick={() => setHelp(true)}>使用说明 <CircleHelp size={11} /></button></div></footer>
    {notice && <div className="toast" role="status"><Check size={16} />{notice}</div>}
    {error && <div className="error-banner" role="alert"><span>{error}</span><button type="button" aria-label="关闭错误提示" onClick={() => setError('')}><X size={16} /></button></div>}
    {busy && <div className="import-progress" role="status"><LoaderCircle size={18} /><span>{phase}</span></div>}

    {energyOpen && configs && <Suspense fallback={<div className="modal-backdrop"><div className="modal" role="status">正在打开能量分析…</div></div>}><EnergyAnalysis availability={snapshot.energyAudit} names={configs.slice(0, experiment === 'spin' ? 1 : 2).map(config => config.name)} surface={arena.surface} contactFidelity={contactFidelity} analyze={analyzeEnergy} onClose={closeEnergyAnalysis} /></Suspense>}
    {help && <div className="modal-backdrop" onMouseDown={event => { if (event.target === event.currentTarget) setHelp(false); }}><section ref={modalElement} className="modal help-modal" role="dialog" aria-modal="true" aria-labelledby="help-title"><div className="modal-heading"><div><span className="eyebrow">GETTING STARTED</span><h2 id="help-title">从零件，到三维运动。</h2></div><IconButton label="关闭使用说明" onClick={() => setHelp(false)}><X size={18} /></IconButton></div><div className="help-content">
      <article><span>01</span><div><h3>搭建两套陀螺</h3><p>在装配台切换 A / B，选择五个基础配件和可选的两片钢片。安装 SKF AS3047 时会自动选用同款双片槽版，卸下后可测试空槽。隐藏配件只影响显示，卸下才会改变质量。part5 与 part6 是二选一的镜像配合件。原 part4 是无陀尖的底座，新球尖与平尖和底座做成一体，在同一个槽位替换。右侧可校准实物装配位置，爆炸展开只改变显示。</p></div></article>
      <article><span>02</span><div><h3>选择中心主体与 part4 底座</h3><p>在装配台替换 part1 中心主体与 part4 整体底座。part4 可选择原始底座或带小球冠、宽球冠、平柱的整体零件，接触尺寸在零件信息中查看。球面 R 是末端曲率半径，平面接触标注接触面的半径。中心主体的不同几何会改变质量与惯量。它们和初始姿态、摩擦一起影响进动、章动与碰撞后的运动。</p></div></article>
      <article><span>03</span><div><h3>预览真实 STEP 造型</h3><p>零件库使用实体生成的预览网格。支持导入本地 STEP / STP / STL，自定义零件保存在本浏览器。拖动旋转、右键平移、滚轮缩放，按 F 适应视图。</p></div></article>
      <article><span>04</span><div><h3>由本机计算三维刚体运动</h3><p>双陀螺对战与单陀螺自转由本机后端计算三维位置、姿态和角速度，包括陀尖与场地接触、倾倒、进动、章动及陀螺间的空间碰撞。网页负责显示计算结果。起始倾角、倾斜方位和横向角速度扰动均可调整，默认的小倾角与扰动用于观察姿态变化。</p><p>参数改变后会重置实验。暂停保留当前状态；慢放改变播放速度，物理积分精度由后端控制。后端断线会暂停计算，可在监视器点击重新连接。撞到围壁后继续模拟；越过围壁上沿并飞到外侧才结束实验，重置后才能重新开始。</p></div></article>
      <article><span>05</span><div><h3>对比自转与接触耗能</h3><p>单陀螺自转模式仅运行 A，保留 B 的配置。“居中自转”将场地切为平面，清零 A 的平移、起始倾角与横向扰动，保留转速、旋向和配件。双陀螺也可在有围边平面运行。</p><p>地面滑动摩擦上限为 Fₜ ≤ μN，扭转和滚动参数是长度，越大对应阻力矩越大。环 / 墙恢复参数 e 控制法向相对回弹速度；理想正碰该分量动能保留比例为 e²（e=0.6 时约 36%），整机自旋与平移仍会相互转移。MuJoCo 通过接触刚度和阻尼近似映射 e，需要按实物标定。</p><p>居中竖直球尖的理想接触点几乎不滑动，单独调整滑动 μ 对转速的影响可能很小；自旋衰减主要看扭转摩擦和角速度阻尼，倾斜或平面接触时滑动更显著。非零摩擦长度最小 0.01 mm，启用滚动阻力时同时保留扭转阻力。地面摩擦设 0 会同时关闭扭转和滚动，可单独保留角速度阻尼。非零 μ 最小为 0.00001。</p></div></article>
      <div className="help-model-scope"><h3>接触几何与模型范围</h3><p>快速预览使用凸包近似；已验证细分使用有 CAD 检查数据的战斗环外缘分片。陀尖使用所选接触曲面。细分不代表所有细槽都得到解析，柔性、打印填充及断裂不参与计算。预设零件的体积与惯量来自 CAD 实体积分，导入模型使用网格估算；打印件按所选密度估算，SKF AS3047 钢片按 7.85 g/cm³ 估算。请将环体和两片钢片分开称重，在装配台分别录入环体质量与两片总质量。惯量同比缩放，质心和内部质量分布仍按 CAD 假设。</p><p>主体或战斗环触地、或大倾角时标记倾倒，后端继续计算后续接触运动。导入场地目前用于外观展示，接触使用所选碗形战斗盘或有围边平面；后续可按实际场地文件校准。</p></div><p className="help-calibration">{catalog?.assemblyNote}</p>
    </div><button type="button" className="primary-button full-width" onClick={() => setHelp(false)}>开始探索 <ArrowUpRight size={15} /></button></section></div>}

    {importOpen && <div className="modal-backdrop" onMouseDown={event => { if (event.target === event.currentTarget && !busy) setImportOpen(false); }}><section ref={modalElement} className="modal import-modal" role="dialog" aria-modal="true" aria-labelledby="import-title"><div className="modal-heading"><div><span className="eyebrow">LOCAL FILE IMPORT</span><h2 id="import-title">加入你的零件</h2></div><IconButton label="关闭导入" onClick={() => setImportOpen(false)} disabled={busy}><X size={18} /></IconButton></div><p className="modal-description">STEP / STP / STL 在本机解析，加入零件库后可替换到装配中。</p><label className="select-field"><span>分配到装配槽</span><select value={importRole} aria-label="导入零件类型" onChange={event => setImportRole(event.target.value as Exclude<Role, 'weight'>)}>{ROLES.filter(role => role.id !== 'weight').map(role => <option key={role.id} value={role.id}>{role.label} · {role.subtitle}</option>)}</select></label><button type="button" className="file-drop-button" onClick={() => modelInput.current?.click()} disabled={busy}><FolderOpen size={32} strokeWidth={1.4} /><b>{busy ? phase : '选择本地模型文件'}</b><span>STEP / STP / STL · 按毫米读取 · 最大 100 MB</span></button><p className="micro-copy">模型归一至 XY 中心、底部 Z=0，再按槽位建议姿态放置；可在装配台继续校准。</p></section></div>}
    <input ref={configInput} type="file" accept=".json,application/json" hidden onChange={openConfiguration} />
    <input ref={modelInput} type="file" accept=".step,.stp,.stl" hidden onChange={event => void openModel(event)} />
    <input ref={arenaInput} type="file" accept=".step,.stp,.stl" hidden onChange={event => void openModel(event, true)} />
  </div>;
}
