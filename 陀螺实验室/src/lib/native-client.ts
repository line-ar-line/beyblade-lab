import type { ArenaSettings, AssemblyConfig, BackendStatus, BattleSnapshot, LaunchSettings, PartDefinition, ExperimentMode } from '../types.ts';
import { loadMesh } from './library.ts';
import { nativeSnapshot } from './native-frame';
import { contactFidelityUnavailableReason, physicsContactSettings, verifyNativeContactSettings } from './contact-fidelity';
import type { ContactCapabilities, ContactFidelity } from './contact-fidelity';

export class NativePhysicsClient {
  private socket: WebSocket | null = null;
  private requestId = 0;
  private pending: Record<string, unknown> | null = null;
  private configured = false;
  private finished = false;
  private disposed = false;
  private running = false;
  private timeScale = 1;
  private reconnectTimer = 0;
  private reconnectDelay = 1000;
  private lastStatusKey = '';
  private lastStatusTime = 0;
  private capabilities?: ContactCapabilities;
  private requestedFidelity: ContactFidelity = 'fast';
  private requestedInternalRingFilter = false;
  private actualFilterIdentity?: string;
  private actualFidelity?: ContactFidelity;
  private ringIds: string[] = [];
  private rejected = false;

  constructor(
    private readonly onFrame: (snapshot: BattleSnapshot, running: boolean) => void,
    private readonly onStatus: (status: BackendStatus) => void,
    private readonly onError: (message: string) => void,
  ) {}

  async configure(configs: [AssemblyConfig, AssemblyConfig], parts: PartDefinition[], arena: ArenaSettings, launches: [LaunchSettings, LaunchSettings], timeScale: number, experiment: ExperimentMode, contactFidelity: ContactFidelity = 'fast', filterInternalRingFaces = false) {
    if (this.configured) this.send({ command: 'pause' });
    const requestId = ++this.requestId;
    this.configured = false; this.finished = false; this.pending = null; this.timeScale = timeScale;
    this.capabilities = undefined; this.actualFidelity = undefined; this.actualFilterIdentity = undefined; this.requestedFidelity = contactFidelity; this.requestedInternalRingFilter = filterInternalRingFaces; this.rejected = false;
    this.reportStatus({ state: 'connecting', message: '正在为本机 3D 引擎准备装配…' });
    try {
      const assemblies = experiment === 'spin' ? configs.slice(0, 1) : configs;
      this.ringIds = assemblies.map(config => config.selections.ring);
      const selected = new Set(assemblies.flatMap(config => Object.values(config.selections)));
      const [customParts, health] = await Promise.all([
        Promise.all(parts.filter(part => part.custom && selected.has(part.id)).map(async definition => ({ definition, mesh: await loadMesh(definition) }))),
        fetch('http://127.0.0.1:5187/health', { signal: AbortSignal.timeout(5000) }).then(response => response.ok ? response.json() : null).catch(() => null),
      ]);
      if (this.disposed || requestId !== this.requestId) return;
      if (Array.isArray(health?.capabilities?.collisionMethods) && health.capabilities.collisionMethods.every((method: unknown) => typeof method === 'string')) {
        this.capabilities = { collisionMethods: [...health.capabilities.collisionMethods] };
      }
      if (Array.isArray(health?.capabilities?.integrators) && health.capabilities.integrators.every((integrator: unknown) => typeof integrator === 'string')) {
        this.capabilities = { ...this.capabilities, integrators: [...health.capabilities.integrators] };
      }
      if (Array.isArray(health?.capabilities?.multiCCD) && health.capabilities.multiCCD.every((value: unknown) => typeof value === 'boolean')) {
        this.capabilities = { ...this.capabilities, multiCCD: [...health.capabilities.multiCCD] };
      }
      if (Array.isArray(health?.capabilities?.nativeCCD) && health.capabilities.nativeCCD.every((value: unknown) => typeof value === 'boolean')) {
        this.capabilities = { ...this.capabilities, nativeCCD: [...health.capabilities.nativeCCD] };
      }
      if (typeof health?.capabilities?.internalRingContactFilter === 'boolean') {
        this.capabilities = { ...this.capabilities, internalRingContactFilter: health.capabilities.internalRingContactFilter };
      }
      const unavailable = contactFidelityUnavailableReason(contactFidelity, configs, parts, experiment, this.capabilities, filterInternalRingFaces);
      if (unavailable) throw new Error(unavailable);
      this.pending = { command: 'reset', requestId, assemblies, launches: experiment === 'spin' ? launches.slice(0, 1) : launches, arena, timeScale, customParts, ...physicsContactSettings(contactFidelity, filterInternalRingFaces) };
      if (this.socket?.readyState === WebSocket.OPEN) this.send(this.pending);
      else this.connect();
    } catch (error) {
      if (this.disposed || requestId !== this.requestId) return;
      this.running = false; this.rejected = true;
      const message = error instanceof Error ? error.message : '准备物理模型失败。';
      this.reportStatus({ state: 'error', message }); this.onError(message);
    }
  }

  setRunning(value: boolean) {
    if (value && (this.finished || this.rejected)) return;
    if (value === this.running) return;
    this.running = value;
    if (this.configured) this.send({ command: value ? 'start' : 'pause' });
  }
  setTimeScale(value: number) { if (value === this.timeScale) return; this.timeScale = value; if (this.configured) this.send({ command: 'speed', value }); }

  private connect() {
    if (this.disposed || this.socket && (this.socket.readyState === WebSocket.CONNECTING || this.socket.readyState === WebSocket.OPEN)) return;
    clearTimeout(this.reconnectTimer);
    this.reportStatus({ state: 'connecting', message: '正在连接本机 3D 物理服务…' });
    const socket = new WebSocket('ws://127.0.0.1:5187/ws');
    this.socket = socket;
    socket.onopen = () => {
      if (this.disposed || socket !== this.socket) { socket.close(); return; }
      this.reconnectDelay = 1000;
      if (this.finished) {
        this.reportStatus({ state: 'finished', message: '本局已出场结束，重置后可开始新实验。' });
        return;
      }
      if (this.pending) this.send(this.pending);
    };
    socket.onmessage = event => {
      if (this.disposed || socket !== this.socket || this.rejected) return;
      try {
        const frame = JSON.parse(event.data);
        if (frame.requestId !== undefined && frame.requestId !== this.requestId) return;
        if (frame.type === 'error') {
          this.running = false; this.configured = false;
          this.actualFidelity = undefined; this.pending = null; this.rejected = true;
          this.reportStatus({ state: 'error', message: frame.message || '本机 3D 计算失败。' });
          this.onError(frame.message || '本机 3D 计算失败。'); return;
        }
        if (frame.type !== 'ready' && frame.type !== 'frame') return;
        if (frame.type === 'ready') {
          verifyNativeContactSettings(this.requestedFidelity, frame, this.ringIds, this.requestedInternalRingFilter);
          this.actualFidelity = this.requestedFidelity;
          const filter = frame.stats?.internalRingContactFilter;
          this.actualFilterIdentity = filter ? `${filter.policyHash}:${filter.implementationHash}:${filter.probeDistanceM}` : undefined;
        }
        const snapshot = nativeSnapshot(frame);
        if (this.requestedInternalRingFilter && frame.type === 'frame') {
          verifyNativeContactSettings(this.requestedFidelity, frame, this.ringIds, true);
          const filter = snapshot.stats!.internalRingContactFilter!;
          if (`${filter.policyHash}:${filter.implementationHash}:${filter.probeDistanceM}` !== this.actualFilterIdentity) throw new Error('本局内部切面过滤策略发生变化，已停止实验。');
        }
        if (snapshot.result) { this.finished = true; this.running = false; }
        this.onFrame(snapshot, !!frame.running);
        if (frame.type === 'ready') {
          this.configured = true;
          this.send({ command: 'speed', value: this.timeScale });
          if (this.running && !this.finished) this.send({ command: 'start' });
        }
        this.reportStatus({
          state: snapshot.result ? 'finished' : frame.running ? 'running' : frame.time > 0 ? 'paused' : 'ready',
          message: snapshot.result ? snapshot.result.message : frame.running ? '本机原生引擎计算中' : frame.time > 0 ? '本机模拟已暂停' : '本机 3D 引擎就绪',
          engine: snapshot.stats?.engine || 'MuJoCo', rtf: snapshot.stats?.rtf,
          integrator: snapshot.stats?.simulationPrecision?.integrator,
          multiCCD: snapshot.stats?.simulationPrecision?.multiCCD,
          nativeCCD: snapshot.stats?.simulationPrecision?.nativeCCD,
          internalRingContactFilter: snapshot.stats?.internalRingContactFilter,
        });
      } catch (error) {
        this.running = false; this.configured = false; this.pending = null; this.actualFidelity = undefined; this.rejected = true;
        this.send({ command: 'pause' });
        const message = error instanceof Error ? error.message : '无法读取本机物理状态。';
        this.reportStatus({ state: 'error', message }); this.onError(message);
      }
    };
    socket.onerror = () => {};
    socket.onclose = () => {
      if (this.disposed || socket !== this.socket) return;
      this.socket = null; this.configured = false; this.running = false;
      this.actualFidelity = undefined; this.capabilities = undefined;
      this.reportStatus({ state: 'offline', message: '本机物理服务未连接，请双击启动陀螺实验室。' });
      this.reconnectTimer = window.setTimeout(() => this.connect(), this.reconnectDelay);
      this.reconnectDelay = Math.min(this.reconnectDelay * 1.5, 10000);
    };
  }
  private reportStatus(status: BackendStatus) {
    const key = `${status.state}:${status.message}:${status.engine || ''}:${status.integrator || ''}:${status.multiCCD ?? ''}:${status.nativeCCD ?? ''}:${status.internalRingContactFilter?.active ?? ''}`, now = performance.now();
    if (key === this.lastStatusKey && now - this.lastStatusTime < 1000) return;
    this.lastStatusKey = key; this.lastStatusTime = now; this.onStatus({ ...status, capabilities: this.capabilities, contactFidelity: this.actualFidelity });
  }
  private send(message: Record<string, unknown>) { if (this.socket?.readyState === WebSocket.OPEN) this.socket.send(JSON.stringify(message)); }
  dispose() {
    this.disposed = true; clearTimeout(this.reconnectTimer);
    this.socket?.close(); this.socket = null; this.pending = null;
  }
}
