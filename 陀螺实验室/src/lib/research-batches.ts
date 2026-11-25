export interface ResearchRecord {
  matchId: string;
  scenario: {
    assemblyIds: string[]; seed: number; swapped?: boolean; resourceMode: string;
    directions?: number[]; arena?: Record<string, unknown>;
    collisionGeometry?: Record<string, unknown>; simulationPrecision?: Record<string, unknown>;
    internalRingContactFilter?: { enabled: boolean; probeDistanceM?: number };
  };
  status: string;
  outcome: { reason: string; winnerIds: string[]; loserIds: string[]; draw: boolean; time?: number };
  engineCodeHash?: string; planHash?: string; wallSeconds?: number;
  initial?: { assemblies?: Record<string, unknown>[]; arena?: Record<string, unknown>; stats?: Record<string, unknown> };
  final?: { stats?: Record<string, unknown>; [key: string]: unknown };
  error?: { message?: string };
  valid: boolean; invalidReason?: string;
}
export interface ResearchBatch {
  schemaVersion: 1; id: string; label: string; kind: 'smoke' | 'pilot' | 'research' | 'import';
  sourcePath?: string; sourceHashes?: Record<string, string>; archivedAt?: string;
  manifest?: {
    planHash?: string; engineCodeHash?: string; engineVersion?: string;
    plan?: { name?: string; purpose?: string; assemblies?: Record<string, { name?: string }>; rules?: Record<string, unknown>; launchDefaults?: Record<string, unknown>; airDrag?: Record<string, unknown> };
  };
  records: ResearchRecord[]; duplicateRows: number;
}
export interface BatchIndexEntry { id: string; label: string; kind: ResearchBatch['kind']; url: string; matches: number; archivedAt?: string }
export interface SeedInterval { low: number; high: number; clusters: number; resamples: number; degenerate: boolean }
export interface MatchCounts { wins: number; draws: number; losses: number; invalid: number; valid: number; seeds: number; winRate: number | null; scoreRate: number | null; interval: SeedInterval | null }

const object = (value: unknown): value is Record<string, unknown> => Boolean(value) && typeof value === 'object' && !Array.isArray(value);
const stringArray = (value: unknown): value is string[] => Array.isArray(value) && value.every(item => typeof item === 'string' && item.length > 0);
export function canonical(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(',')}]`;
  if (object(value)) return `{${Object.keys(value).sort().map(key => `${JSON.stringify(key)}:${canonical(value[key])}`).join(',')}}`;
  return JSON.stringify(value) ?? 'null';
}

function contactIdentity(item: unknown): unknown {
  if (!object(item)) return null;
  return { partId: item.partId, role: item.role, component: item.component, method: item.method,
    sourceHash: item.sourceHash, geometryHash: item.geometryHash, pieces: item.pieces,
    maxHullVertices: item.maxHullVertices,
    partitions: Array.isArray(item.partitions) ? item.partitions.map(contactIdentity) : undefined };
}

function collisionPolicy(record: ResearchRecord, assemblyId: string): unknown {
  const model = record.scenario.collisionGeometry;
  return object(model?.collisionByAssembly) ? model.collisionByAssembly[assemblyId] : model;
}

function filterIdentity(value: unknown): unknown {
  if (!object(value)) return value;
  return { enabled:value.enabled, active:value.active, probeDistanceM:value.probeDistanceM,
    policyHash:value.policyHash, implementationHash:value.implementationHash };
}

function normalizeRecord(value: unknown, index: number, manifest?: ResearchBatch['manifest']): ResearchRecord {
  if (!object(value) || !object(value.scenario) || !stringArray(value.scenario.assemblyIds) || value.scenario.assemblyIds.length !== 2) throw new Error(`第 ${index + 1} 条记录缺少完整的双陀螺装配 ID。`);
  const source = value as unknown as ResearchRecord;
  const issues: string[] = [];
  if (new Set(source.scenario.assemblyIds).size !== 2) issues.push('双陀螺装配 ID 必须不同，才能识别双方胜负');
  if (typeof source.matchId !== 'string' || !source.matchId) issues.push('缺少 matchId');
  if (!Number.isSafeInteger(source.scenario.seed)) issues.push('缺少有效整数 seed');
  if (typeof source.scenario.resourceMode !== 'string') issues.push('缺少发射资源规则');
  if (source.status !== 'complete') issues.push(source.error?.message || `计算状态：${source.status || '未知'}`);
  const outcome = source.outcome;
  if (!object(outcome) || !stringArray(outcome.winnerIds) || !stringArray(outcome.loserIds) || typeof outcome.draw !== 'boolean' || typeof outcome.reason !== 'string') issues.push('胜负记录不完整');
  else {
    const ids = new Set(source.scenario.assemblyIds);
    if ([...outcome.winnerIds, ...outcome.loserIds].some(id => !ids.has(id))) issues.push('胜负 ID 不属于本局装配');
    if (outcome.draw && outcome.winnerIds.length) issues.push('平局记录同时包含胜者');
    if (!outcome.draw && source.status === 'complete' && (outcome.winnerIds.length !== 1 || !outcome.loserIds.length)) issues.push('非平局未给出唯一胜者与负者');
    if (!outcome.draw && outcome.winnerIds.some(id => outcome.loserIds.includes(id))) issues.push('同一装配同时记为胜者和负者');
    if (outcome.reason === 'timeout' && !outcome.draw) issues.push('超时必须保持平局');
  }
  if (manifest?.planHash && source.planHash && source.planHash !== manifest.planHash) issues.push('实验计划 hash 不一致');
  if (manifest?.engineCodeHash && source.engineCodeHash && source.engineCodeHash !== manifest.engineCodeHash) issues.push('物理代码 hash 不一致');
  const requestedFilter = source.scenario.internalRingContactFilter;
  const initialFilter = source.initial?.stats?.internalRingContactFilter;
  const finalFilter = source.final?.stats?.internalRingContactFilter;
  if (requestedFilter !== undefined && (!object(requestedFilter) || typeof requestedFilter.enabled !== 'boolean')) issues.push('内部切面过滤请求无效');
  if (requestedFilter?.enabled === true) {
    const hash = (value: unknown) => typeof value === 'string' && /^[a-f0-9]{64}$/i.test(value);
    for (const actual of [initialFilter,finalFilter]) {
      if (!object(actual) || actual.enabled !== true || actual.active !== true || actual.closed !== false ||
        actual.probeDistanceM !== .000001 || !hash(actual.policyHash) || !hash(actual.implementationHash)) {
        issues.push('内部切面过滤请求未由实际初末状态确认'); break;
      }
    }
    if (canonical(filterIdentity(initialFilter)) !== canonical(filterIdentity(finalFilter))) issues.push('本局内部切面过滤策略改变');
  } else if ([initialFilter,finalFilter].some(actual => actual !== undefined && (!object(actual) || actual.enabled !== false || actual.active !== false))) {
    issues.push('实际内部切面过滤与未启用请求不一致');
  }
  return {
    ...source, matchId: source.matchId || `invalid-row-${index + 1}`,
    outcome: object(outcome) ? outcome : { reason: 'invalid-record', winnerIds: [], loserIds: [], draw: false },
    valid: issues.length === 0, invalidReason: issues.length ? issues.join('；') : undefined,
  };
}

export function parseResearchBatch(value: unknown, label = '导入批次'): ResearchBatch {
  const source = Array.isArray(value) ? { records: value } : value;
  if (!object(source) || !Array.isArray(source.records)) throw new Error('需要包含 records 的批次 JSON，或同时选择 run.json 与 results.jsonl。summary.json 不包含 seed，不能用于此评估。');
  if (source.records.length > 20000) throw new Error('单批次超过 20,000 条记录，请拆分后导入。');
  const manifest = object(source.manifest) ? source.manifest as ResearchBatch['manifest'] : undefined;
  const unique = new Map<string, ResearchRecord>();
  let duplicateRows = 0;
  source.records.forEach((value, index) => {
    const record = normalizeRecord(value, index, manifest);
    const previous = unique.get(record.matchId);
    if (previous) {
      if (canonical(previous.scenario) !== canonical(record.scenario) ||
        previous.planHash && record.planHash && previous.planHash !== record.planHash ||
        previous.engineCodeHash && record.engineCodeHash && previous.engineCodeHash !== record.engineCodeHash) {
        throw new Error(`同一 matchId ${record.matchId} 的实验身份/条件改变，不能按重试覆盖；请分开批次或修正 ID。`);
      }
      duplicateRows++;
    }
    unique.set(record.matchId, record);
  });
  const physicalVersions = new Map<string, string>();
  const contactVersions = new Map<string, string>();
  for (const record of unique.values()) {
    record.initial?.assemblies?.forEach((assembly, index) => {
      const id = record.scenario.assemblyIds[index];
      const components = Array.isArray(assembly.components) ? assembly.components.map(component => {
        if (!object(component)) return null;
        return { id: component.partId, massG: component.massG, center: component.sourceCenterOfMassMm, tensor: component.assemblyCentralInertiaTensor };
      }) : [];
      const geometry = Array.isArray(assembly.collisionGeometry) ? assembly.collisionGeometry.map(item => object(item) ? { id: item.partId, sourceHash: item.sourceHash } : null) : [];
      const signature = canonical({ mass: assembly.massKg, center: assembly.centerOfMass, tensor: assembly.inertiaTensor, components, geometry });
      if (physicalVersions.has(id) && physicalVersions.get(id) !== signature) throw new Error(`同一装配 ${id} 的实际物性快照不一致，请分成不同批次/装配 ID 后导入。`);
      physicalVersions.set(id, signature);
      if (Array.isArray(assembly.collisionGeometry) && assembly.collisionGeometry.length) {
        const policy = canonical({ id, policy: collisionPolicy(record, id), precision: record.scenario.simulationPrecision,
          internalRingContactFilter: filterIdentity(record.initial?.stats?.internalRingContactFilter),
          engineCodeHash: record.engineCodeHash || manifest?.engineCodeHash });
        const contact = canonical(assembly.collisionGeometry.map(contactIdentity));
        if (contactVersions.has(policy) && contactVersions.get(policy) !== contact) throw new Error(`同一装配 ${id} 在同一接触策略下的实际碰撞几何不一致，不能合并统计。`);
        contactVersions.set(policy, contact);
      }
    });
  }
  const kind = ['smoke', 'pilot', 'research'].includes(String(source.kind)) ? source.kind as ResearchBatch['kind'] : 'import';
  return {
    schemaVersion: 1, id: typeof source.id === 'string' ? source.id : `import-${manifest?.planHash?.slice(0, 12) || Date.now()}`,
    label: typeof source.label === 'string' ? source.label : manifest?.plan?.name || label,
    kind, manifest, records: [...unique.values()], duplicateRows,
    sourcePath: typeof source.sourcePath === 'string' ? source.sourcePath : undefined,
    sourceHashes: object(source.sourceHashes) ? source.sourceHashes as Record<string, string> : undefined,
    archivedAt: typeof source.archivedAt === 'string' ? source.archivedAt : undefined,
  };
}

export function parseResearchFiles(files: { name: string; text: string }[]): ResearchBatch {
  let manifest: ResearchBatch['manifest'];
  let bundle: unknown;
  const records: unknown[] = [];
  for (const file of files) {
    if (file.name.toLowerCase().endsWith('.jsonl')) {
      file.text.split(/\r?\n/).forEach((line, index) => {
        if (!line.trim()) return;
        try { records.push(JSON.parse(line)); } catch { throw new Error(`${file.name} 第 ${index + 1} 行不是完整 JSON；请使用已完成的归档快照。`); }
      });
    } else {
      let data: unknown;
      try { data = JSON.parse(file.text); } catch { throw new Error(`${file.name} 不是有效 JSON。`); }
      if (object(data) && object(data.plan) && typeof data.planHash === 'string') manifest = data as ResearchBatch['manifest'];
      else if (object(data) && Array.isArray(data.records) || Array.isArray(data)) {
        if (bundle) throw new Error('请一次导入一个研究批次。');
        bundle = data;
      } else throw new Error(`${file.name} 不含逐局记录。请选择归档批次 JSON，或 run.json 与 results.jsonl。`);
    }
  }
  if (bundle && (records.length || manifest)) throw new Error('批次 JSON 和 run.json/results.jsonl 请分别导入。');
  if (manifest && !files.some(file => file.name.toLowerCase().endsWith('.jsonl'))) throw new Error('run.json 仅包含配置，请同时选择该批次的 results.jsonl。');
  return parseResearchBatch(bundle || { manifest, records }, files.map(file => file.name).join(' + '));
}

export function conditionKey(record: ResearchRecord, batch?: ResearchBatch): string {
  const s = record.scenario;
  const plan = batch?.manifest?.plan;
  return canonical({ resource: s.resourceMode, directions: s.directions, arena: s.arena, actualArena: record.initial?.arena, collision: s.collisionGeometry, precision: s.simulationPrecision, internalRingContactFilter:s.internalRingContactFilter, actualInternalRingContactFilter:filterIdentity(record.initial?.stats?.internalRingContactFilter), airDrag: plan?.airDrag, rules: plan?.rules, launchDefaults: plan?.launchDefaults, planHash: batch?.manifest?.planHash || record.planHash, engineCodeHash: batch?.manifest?.engineCodeHash || record.engineCodeHash });
}
export function conditionLabel(record: ResearchRecord): string {
  const s = record.scenario;
  const resource = ({ 'same-rpm': '同 RPM', 'same-spin-energy': '同旋转能', 'same-angular-momentum': '同角动量' } as Record<string, string>)[s.resourceMode] || s.resourceMode;
  const direction = s.directions?.length === 2 ? s.directions[0] === s.directions[1] ? '同向' : '异向' : '未标明旋向';
  const labelPolicy = (value: unknown) => {
    const policy = object(value) ? value : {};
    const method = policy.method === 'coacd' ? '凸分解' : policy.method === 'convex' ? '整体凸包' : policy.method === 'cad-loft' ? 'CAD 外缘细分' : String(policy.method || '未标明碰撞');
    return `${method}${typeof policy.maxPieces === 'number' ? `≤${policy.maxPieces}块` : ''}`;
  };
  const mapping = s.collisionGeometry?.collisionByAssembly;
  const collision = object(mapping) ? `逐装配：${Object.keys(mapping).sort().map(id => `${id} ${labelPolicy(mapping[id])}`).join(' / ')}` : labelPolicy(s.collisionGeometry);
  const integrator = typeof s.simulationPrecision?.integrator === 'string' ? ` / ${s.simulationPrecision.integrator}` : '';
  const multiCCD = typeof s.simulationPrecision?.multiCCD === 'boolean' ? ` / 多点凸体接触${s.simulationPrecision.multiCCD ? '开' : '关'}` : '';
  const nativeCCD = typeof s.simulationPrecision?.nativeCCD === 'boolean' ? ` / 原生检测${s.simulationPrecision.nativeCCD ? '开' : '关'}` : '';
  const actualFilter = record.initial?.stats?.internalRingContactFilter;
  const filter = object(actualFilter) && typeof actualFilter.enabled === 'boolean' ? ` / 内部切面过滤${actualFilter.enabled ? '开' : '关'}` : s.internalRingContactFilter?.enabled ? ' / 内部切面过滤请求开·未确认' : '';
  return `${resource} · ${direction} · ${collision} · ${String(s.simulationPrecision?.preset || '未标明精度')}${integrator}${multiCCD}${nativeCCD}${filter} · ${s.arena?.surface === 'flat' ? '平面' : s.arena?.surface === 'bowl' ? '浅碗' : '未标明场地'}`;
}

function seedInterval(records: ResearchRecord[], id: string, resamples = 2000): SeedInterval | null {
  const clusters = new Map<number, { score: number; n: number }>();
  for (const row of records) {
    const cluster = clusters.get(row.scenario.seed) || { score: 0, n: 0 };
    cluster.n++; cluster.score += row.outcome.draw ? .5 : row.outcome.winnerIds.includes(id) ? 1 : 0;
    clusters.set(row.scenario.seed, cluster);
  }
  const samples = [...clusters].sort(([a], [b]) => a - b).map(([, sample]) => sample);
  if (samples.length < 2) return null;
  let state = 0x213ab1d;
  const random = () => { state = (Math.imul(state, 1664525) + 1013904223) >>> 0; return state / 4294967296; };
  const rates: number[] = [];
  for (let i = 0; i < resamples; i++) {
    let score = 0, n = 0;
    for (let j = 0; j < samples.length; j++) { const sample = samples[Math.floor(random() * samples.length)]; score += sample.score; n += sample.n; }
    rates.push(score / n);
  }
  rates.sort((a, b) => a - b);
  return { low: rates[Math.floor((resamples - 1) * .025)], high: rates[Math.ceil((resamples - 1) * .975)], clusters: samples.length, resamples, degenerate: rates[0] === rates[rates.length - 1] };
}

export function matchCounts(records: ResearchRecord[], id: string, opponent?: string, includeInterval = true): MatchCounts {
  const relevant = records.filter(row => row.scenario.assemblyIds.includes(id) && (!opponent || row.scenario.assemblyIds.includes(opponent)));
  const valid = relevant.filter(row => row.valid);
  const wins = valid.filter(row => row.outcome.winnerIds.includes(id)).length;
  const draws = valid.filter(row => row.outcome.draw).length;
  const losses = valid.filter(row => !row.outcome.draw && row.outcome.loserIds.includes(id)).length;
  return { wins, draws, losses, invalid: relevant.length - valid.length, valid: valid.length, seeds: new Set(valid.map(row => row.scenario.seed)).size, winRate: valid.length ? wins / valid.length : null, scoreRate: valid.length ? (wins + .5 * draws) / valid.length : null, interval: includeInterval ? seedInterval(valid, id) : null };
}

export function hasCompletePhysicalSnapshot(record: ResearchRecord): boolean {
  const finite = (value: unknown) => typeof value === 'number' && Number.isFinite(value);
  const vector = (value: unknown) => Array.isArray(value) && value.length === 3 && value.every(finite);
  const assemblies = record.initial?.assemblies;
  return Array.isArray(assemblies) && assemblies.length === 2 && assemblies.every(assembly => object(assembly) &&
    finite(assembly.massKg) && (assembly.massKg as number) > 0 && vector(assembly.centerOfMass) &&
    Array.isArray(assembly.inertiaTensor) && assembly.inertiaTensor.length === 3 && assembly.inertiaTensor.every(vector) &&
    Array.isArray(assembly.collisionGeometry) && assembly.collisionGeometry.length > 0 && assembly.collisionGeometry.every(item => object(item) && typeof item.partId === 'string' && typeof item.sourceHash === 'string' && item.sourceHash.length > 0) &&
    Array.isArray(assembly.components) && assembly.components.length > 0 && assembly.components.every(item => object(item) && typeof item.partId === 'string' && finite(item.massG) && vector(item.sourceCenterOfMassMm) && Array.isArray(item.assemblyCentralInertiaTensor) && item.assemblyCentralInertiaTensor.length === 3 && item.assemblyCentralInertiaTensor.every(vector)));
}
