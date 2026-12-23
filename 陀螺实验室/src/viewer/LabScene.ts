import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { assemblyMetrics, loadMesh } from '../lib/library';
import { NativePhysicsClient } from '../lib/native-client';
import { NativePosePlayback } from './pose-playback';
import type { DisplayPose } from './pose-playback';
import { AS3047_PAIR, ROLES } from '../types';
import type { AssemblyConfig, BattleSnapshot, PartDefinition, Role } from '../types';
import type { LabViewportProps, ViewportHandle } from '../viewport-types';
import type { EnergyAuditOptions, EnergyAuditQuery } from '../lib/energy-audit';

const DEG = Math.PI / 180;
const EXPLOSION: Record<Role, number> = { cap: 42, lock: 23, weight: 11, ring: 5, body: -14, tip: -35 };
const VIEWS = { iso: [1, -1.45, 1.12], top: [0, -.001, 1], front: [0, -1, 0], bottom: [0, -.001, -1] } as const;
type Piece = { mesh: THREE.Mesh<THREE.BufferGeometry, THREE.MeshStandardMaterial>; edges: THREE.LineSegments; role: Role; part: PartDefinition; team: number; layer: number };

/** Real CAD geometry and a single imperative animation loop, independent of React renders. */
export class LabScene implements ViewportHandle {
  private readonly renderer: THREE.WebGLRenderer;
  private readonly scene = new THREE.Scene();
  private readonly camera = new THREE.PerspectiveCamera(36, 1, .1, 10000);
  private readonly controls: OrbitControls;
  private readonly content = new THREE.Group();
  private readonly arena = new THREE.Group();
  private readonly grid = new THREE.GridHelper(320, 32, 0x344d61, 0x203244);
  private readonly axes = new THREE.AxesHelper(25);
  private readonly observer: ResizeObserver;
  private readonly geometryCache = new Map<string, Promise<THREE.BufferGeometry>>();
  private readonly edgeCache = new Map<string, THREE.EdgesGeometry>();
  private pieces: Piece[] = [];
  private tops: THREE.Group[] = [];
  private props?: LabViewportProps;
  private contentKey = '';
  private simulationKey = '';
  private arenaKey = '';
  private latestNative?: BattleSnapshot;
  private readonly playback = new NativePosePlayback();
  private needsRender = true;
  private readonly native = new NativePhysicsClient((snapshot, running) => {
    this.latestNative = snapshot;
    const now = performance.now();
    this.playback.push(snapshot, running, now);
    this.needsRender = true;
    if (!running || snapshot.time === 0 || now - this.lastTelemetry > 250) {
      this.lastTelemetry = now; this.props?.onSnapshot(snapshot);
    }
    if (snapshot.time === 0) this.updateLaunchMarkers();
  }, status => this.props?.onBackendStatus(status), message => this.props?.onError(message));
  private revision = 0;
  private disposed = false;
  private frame = 0;
  private lastFrame = 0;
  private lastTelemetry = 0;
  private previewAngle = 0;
  private trialPose?: DisplayPose;
  private pointerStart = new THREE.Vector2();
  private fitPending = true;

  constructor(private readonly host: HTMLDivElement, private readonly loading: (busy: boolean) => void) {
    // Screenshots explicitly render immediately before capture; retaining the
    // drawing buffer on every frame would add a permanent GPU copy cost.
    this.renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.setClearColor('#111e2b');
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.35;
    this.renderer.domElement.setAttribute('aria-label', '三维陀螺视口：拖动旋转，滚轮缩放，右键平移，点击选择零件');
    this.renderer.domElement.setAttribute('role', 'img');
    host.appendChild(this.renderer.domElement);
    this.camera.up.set(0, 0, 1);
    this.camera.position.set(120, -180, 135);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = .12;
    this.controls.addEventListener('change', this.controlsChanged);
    this.controls.minDistance = 8;
    this.controls.maxDistance = 5000;
    this.controls.target.set(0, 0, 10);
    this.scene.add(new THREE.HemisphereLight(0xeaf4ff, 0x34465b, 2.6));
    const key = new THREE.DirectionalLight(0xfff3dd, 3.8);
    key.position.set(100, -150, 240);
    const fill = new THREE.DirectionalLight(0x9fceff, 2.1);
    fill.position.set(-140, 100, 110);
    const rim = new THREE.DirectionalLight(0xffffff, 1.4);
    rim.position.set(30, 180, -50);
    this.scene.add(key, fill, rim, this.content, this.arena, this.grid, this.axes);
    this.grid.rotation.x = Math.PI / 2;
    this.grid.position.z = -7;
    this.axes.position.set(-65, -65, -6.8);
    this.observer = new ResizeObserver(this.resize);
    this.observer.observe(host);
    this.renderer.domElement.addEventListener('pointerdown', this.pointerDown);
    this.renderer.domElement.addEventListener('pointerup', this.pointerUp);
    this.renderer.domElement.addEventListener('webglcontextlost', this.contextLost);
    this.resize();
    this.frame = requestAnimationFrame(this.animate);
  }

  update(props: LabViewportProps) {
    this.needsRender = true;
    const previousMode = this.props?.mode;
    if (props.trialPose && !this.props?.trialPose) this.camera.position.set(120, -180, 89);
    this.props = props;
    this.grid.visible = props.showGrid && props.mode !== 'battle';
    this.axes.visible = this.grid.visible && !props.trialPose;
    if (!props.trialPose) this.grid.position.set(0, 0, -7);
    this.arena.visible = props.mode === 'battle';
    const configs = props.mode === 'battle' ? props.configs.slice(0, props.battle.experiment === 'spin' ? 1 : 2) : [props.configs[props.activeConfig]];
    const key = JSON.stringify([props.mode, props.mode === 'library' ? [props.selectedPartId, props.previewWeight] : configs.map(c => c.selections), props.mode === 'battle' ? props.battle.arenaPart?.id : null]);
    if (key !== this.contentKey) {
      this.contentKey = key;
      this.fitPending = previousMode !== props.mode || props.mode === 'library' || this.pieces.length === 0;
      void this.build();
    }
    this.pruneGeometry();
    this.applyTransforms();
    const simKey = JSON.stringify([props.configs, props.battle.generation, props.battle.arena, props.battle.launches, props.battle.experiment, props.battle.contactFidelity, props.battle.filterInternalRingFaces]);
    if (props.mode === 'battle' && simKey !== this.simulationKey) {
      this.simulationKey = simKey;
      this.latestNative = undefined;
      this.playback.clear();
      const arenaKey = JSON.stringify([props.battle.arena.surface, props.battle.arena.radius, props.battle.arena.bowlDepth, props.battle.arena.wallHeight]);
      const refitArena = arenaKey !== this.arenaKey;
      this.arenaKey = arenaKey;
      this.buildArena();
      if (refitArena) this.fit();
      void this.native.configure(props.configs, props.parts, props.battle.arena, props.battle.launches, props.battle.timeScale, props.battle.experiment, props.battle.contactFidelity, props.battle.filterInternalRingFaces);
      this.applyBattle();
    }
    this.native.setRunning(props.mode === 'battle' && props.battle.running);
    this.native.setTimeScale(props.battle.timeScale);
    this.updateMaterials();
  }

  private async geometry(part: PartDefinition, layer = 0) {
    const key = layer ? part.id + '#upper' : part.id;
    let pending = this.geometryCache.get(key);
    if (!pending) {
      pending = loadMesh(part).then(data => {
        const geometry = new THREE.BufferGeometry();
        const slice = data.layers?.[layer];
        const coordinates = (values: number[]) => slice
          ? values.slice(slice.vertexStart * 3, (slice.vertexStart + slice.vertexCount) * 3)
          : values;
        geometry.setAttribute('position', new THREE.Float32BufferAttribute(coordinates(data.positions), 3));
        geometry.setIndex(slice
          ? data.indices.slice(slice.indexStart, slice.indexStart + slice.indexCount).map(index => index - slice.vertexStart)
          : data.indices);
        if (data.colorBands) {
          const colors = new Float32Array(data.positions.length);
          for (const { start, count, color } of data.colorBands) {
            const linear = new THREE.Color(color);
            for (let i = start; i < start + count; i++) linear.toArray(colors, i * 3);
          }
          geometry.setAttribute('color', new THREE.BufferAttribute(colors, 3));
        }
        if (data.normals) geometry.setAttribute('normal', new THREE.Float32BufferAttribute(coordinates(data.normals), 3));
        else geometry.computeVertexNormals();
        geometry.computeBoundingBox();
        geometry.computeBoundingSphere();
        if (this.disposed) geometry.dispose();
        return geometry;
      });
      this.geometryCache.set(key, pending);
      pending.catch(() => this.geometryCache.delete(key));
    }
    return pending;
  }

  private async build() {
    const props = this.props!;
    const revision = ++this.revision;
    this.loading(true);
    try {
      const jobs: Pick<Piece, 'part' | 'role' | 'team' | 'layer'>[] = [];
      const addPart = (part: PartDefinition | undefined, team: number) => {
        if (!part) return;
        jobs.push({ part, role: part.role, team, layer: 0 });
        if (part.role === 'weight') jobs.push({ part, role: part.role, team, layer: 1 });
      };
      if (props.mode === 'library') {
        const part = props.parts.find(p => p.id === props.selectedPartId);
        addPart(part, 0);
        if (part?.originalRingId && props.previewWeight) addPart(props.parts.find(p => p.id === AS3047_PAIR), 0);
      } else {
        const configs = props.mode === 'battle' ? props.configs.slice(0, props.battle.experiment === 'spin' ? 1 : 2) : [props.configs[props.activeConfig]];
        configs.forEach((config, team) => ROLES.forEach(({ id: role }) => {
          const part = props.parts.find(p => p.id === config.selections[role]);
          addPart(part, team);
        }));
      }
      const geometries = await Promise.all(jobs.map(job => this.geometry(job.part, job.layer)));
      const arenaGeometry = props.mode === 'battle' && props.battle.arenaPart ? await this.geometry(props.battle.arenaPart) : null;
      if (this.disposed || revision !== this.revision) return;
      this.clearContent();
      this.pruneGeometry();
      this.tops = Array.from({ length: props.mode === 'battle' && props.battle.experiment !== 'spin' ? 2 : 1 }, () => new THREE.Group());
      this.tops.forEach(top => this.content.add(top));
      this.pieces = jobs.map((job, index) => {
        const material = new THREE.MeshStandardMaterial({ color: job.part.color, metalness: .34, roughness: .42, side: THREE.DoubleSide });
        material.vertexColors = geometries[index].hasAttribute('color');
        const mesh = new THREE.Mesh(geometries[index], material);
        mesh.userData.role = job.role;
        const edgeKey = job.layer ? job.part.id + '#upper' : job.part.id;
        let edgeGeometry = this.edgeCache.get(edgeKey);
        if (!edgeGeometry) {
          edgeGeometry = new THREE.EdgesGeometry(geometries[index], 30);
          this.edgeCache.set(edgeKey, edgeGeometry);
        }
        const edges = new THREE.LineSegments(edgeGeometry, new THREE.LineBasicMaterial({ color: 0x12212e, transparent: true, opacity: .28 }));
        mesh.add(edges);
        this.tops[job.team].add(mesh);
        return { ...job, mesh, edges };
      });
      if (arenaGeometry) {
        const mesh = new THREE.Mesh(arenaGeometry, new THREE.MeshStandardMaterial({ color: 0x8195ae, transparent: true, opacity: .38, metalness: .1, roughness: .6, side: THREE.DoubleSide, depthWrite: false }));
        mesh.userData.customArena = true;
        this.content.add(mesh);
      }
      this.applyTransforms();
      this.updateMaterials();
      this.needsRender = true;
      if (props.mode === 'battle') this.applyBattle();
      if (this.fitPending) this.fit();
    } catch (error) {
      if (!this.disposed && revision === this.revision) this.props?.onError(error instanceof Error ? error.message : '三维模型加载失败。');
    } finally { if (!this.disposed && revision === this.revision) this.loading(false); }
  }

  private applyTransforms() {
    const props = this.props;
    if (!props) return;
    this.tops.forEach(top => { top.quaternion.identity(); top.position.set(0, 0, 0); top.visible = true; });
    for (const piece of this.pieces) {
      const config: AssemblyConfig = props.configs[props.mode === 'battle' ? piece.team : props.activeConfig];
      const transform = config.transforms[piece.role === 'weight' ? 'ring' : piece.role] || piece.part.defaultTransform;
      if (props.mode === 'library') {
        const separation = props.selectedPartId === AS3047_PAIR ? 5 * piece.layer : 0;
        piece.mesh.position.set(0, 0, separation);
        piece.mesh.rotation.set(0, 0, 0);
        piece.mesh.visible = true;
      } else {
        piece.mesh.position.fromArray(transform.position);
        piece.mesh.rotation.set(transform.rotation[0] * DEG, transform.rotation[1] * DEG, transform.rotation[2] * DEG, 'XYZ');
        if (props.mode === 'assembly') piece.mesh.position.z += (EXPLOSION[piece.role] + 5 * piece.layer) * props.explode;
        piece.mesh.visible = props.mode === 'battle' || config.visible[piece.role];
      }
    }
    if (props.mode === 'battle') {
      this.applyBattle();
    } else if (props.trialPose) {
      this.applyTrial(props.trialPose.current);
    }
  }

  private updateMaterials() {
    const props = this.props!;
    for (const piece of this.pieces) {
      const material = piece.mesh.material;
      const selected = props.mode === 'assembly' && props.highlightRole === piece.role;
      material.color.set(material.vertexColors ? '#ffffff' : piece.part.color);
      if (props.mode === 'battle' && piece.role === 'ring') material.color.set(piece.team === 0 ? '#eda85d' : '#6ec8c7');
      material.emissive.set(selected ? '#b96a24' : '#000000');
      material.emissiveIntensity = selected ? .15 : 0;
      material.wireframe = props.wireframe;
      material.transparent = props.xray;
      material.opacity = props.xray ? selected ? .7 : .23 : 1;
      material.depthWrite = !props.xray;
      piece.edges.visible = !props.wireframe;
      const lines = piece.edges.material as THREE.LineBasicMaterial;
      lines.opacity = props.xray ? .44 : .25;
      lines.color.set(props.xray ? '#b3cadb' : '#13212f');
    }
  }

  private buildArena() {
    this.clearGroup(this.arena, true);
    const { radius, bowlDepth, surface, wallHeight } = this.props!.battle.arena;
    const r = radius * 1000, depth = surface === 'flat' ? 0 : bowlDepth * 1000;
    const height = wallHeight * 1000;
    const positions: number[] = [], indices: number[] = [];
    const rings = 28, segments = 128;
    for (let i = 0; i <= rings; i++) {
      const t = i / rings;
      for (let j = 0; j <= segments; j++) {
        const angle = j / segments * Math.PI * 2;
        positions.push(r * t * Math.cos(angle), r * t * Math.sin(angle), depth * t * t - .6);
      }
    }
    for (let i = 0; i < rings; i++) for (let j = 0; j < segments; j++) {
      const a = i * (segments + 1) + j, b = a + segments + 1;
      indices.push(a, b, a + 1, b, b + 1, a + 1);
    }
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
    geometry.setIndex(indices); geometry.computeVertexNormals();
    this.arena.add(new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({ color: 0x263c50, roughness: .65, metalness: .25, side: THREE.DoubleSide })));
    const wall = new THREE.Mesh(new THREE.CylinderGeometry(r + 4, r + 4, height, 128, 1, true), new THREE.MeshStandardMaterial({ color: 0x446279, side: THREE.DoubleSide, roughness: .38, metalness: .45, transparent: true, opacity: .18, depthWrite: false }));
    wall.rotation.x = Math.PI / 2; wall.position.z = depth + height / 2;
    this.arena.add(wall);
    this.arena.add(new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(Array.from({ length: 128 }, (_, i) => new THREE.Vector3((r + 4) * Math.cos(i * Math.PI / 64), (r + 4) * Math.sin(i * Math.PI / 64), depth + height))), new THREE.LineBasicMaterial({ color: 0x88abc1, transparent: true, opacity: .6 })));
    for (const t of [.33, .66, 1]) {
      const line = new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(Array.from({ length: 128 }, (_, i) => new THREE.Vector3(r * t * Math.cos(i * Math.PI / 64), r * t * Math.sin(i * Math.PI / 64), depth * t * t + .1))), new THREE.LineBasicMaterial({ color: t === 1 ? 0x79a2bb : 0x43627b, transparent: true, opacity: .65 }));
      this.arena.add(line);
    }
    for (const team of this.props!.battle.experiment === 'spin' ? [0] : [0, 1]) {
      const launch = this.props!.battle.launches[team];
      let x = launch.x, y = launch.y;
      const limit = Math.max(0, radius - assemblyMetrics(this.props!.configs[team], this.props!.parts).radiusMm / 1000 - .0001);
      const distance = Math.hypot(x, y);
      if (distance > limit) { x *= limit / distance; y *= limit / distance; }
      const marker = new THREE.Mesh(new THREE.RingGeometry(8, 10, 32), new THREE.MeshBasicMaterial({ color: team === 0 ? 0xedaa60 : 0x6cc9c6, transparent: true, opacity: .6, side: THREE.DoubleSide }));
      marker.userData.launchTeam = team;
      marker.position.set(x * 1000, y * 1000, depth * ((x ** 2 + y ** 2) / radius ** 2) + .4);
      this.arena.add(marker);
    }
  }

  private updateLaunchMarkers() {
    if (!this.latestNative || !this.props) return;
    const { radius, bowlDepth, surface } = this.props.battle.arena;
    const depth = surface === 'flat' ? 0 : bowlDepth;
    this.arena.children.forEach(marker => {
      const team = marker.userData.launchTeam;
      if (team === undefined) return;
      const body = this.latestNative?.bodies[team]; if (!body) return;
      marker.position.set(body.x * 1000, body.y * 1000, depth * 1000 * (body.x ** 2 + body.y ** 2) / radius ** 2 + .1);
    });
  }

  private applyBattle(now = performance.now()) {
    if (!this.props) return;
    this.tops.forEach((top, i) => {
      const pose = this.playback.pose(i, now, this.props!.battle.running);
      top.visible = !!pose;
      if (!pose) return;
      top.position.fromArray(pose.position).multiplyScalar(1000);
      top.quaternion.fromArray(pose.quaternion);
    });
  }

  private applyTrial(pose: DisplayPose) {
    const top = this.tops[0];
    if (!top) return;
    // Follow the shaft horizontally. Keep actual height, orientation and ground motion.
    const [x, y, z] = pose.position;
    this.grid.position.set(-x * 1000, -y * 1000, 0);
    top.position.set(0, 0, z * 1000);
    top.quaternion.fromArray(pose.quaternion).normalize();
    this.trialPose = pose;
    this.needsRender = true;
  }

  private animate = (now: number) => {
    if (this.disposed) return;
    const dt = this.lastFrame ? Math.min((now - this.lastFrame) / 1000, .05) : 0;
    this.lastFrame = now;
    const props = this.props;
    if (props?.mode === 'battle') {
      this.applyBattle(now);
    } else if (props?.trialPose && this.trialPose !== props.trialPose.current) {
      this.applyTrial(props.trialPose.current);
    } else if (props && props.spinRpm > 0) {
      this.previewAngle = (this.previewAngle + dt * props.spinRpm * Math.PI / 30) % (Math.PI * 2);
      this.tops.forEach(top => { top.rotation.z = this.previewAngle; });
    }
    const cameraChanged = this.controls.update();
    const animated = props?.mode === 'battle' ? props.battle.running : !!props && props.spinRpm > 0;
    if (!document.hidden && (animated || cameraChanged || this.needsRender)) {
      this.renderer.render(this.scene, this.camera);
      this.needsRender = false;
    }
    this.frame = requestAnimationFrame(this.animate);
  };

  fit = () => {
    const bounds = this.props?.mode === 'battle' ? new THREE.Box3().setFromObject(this.arena) : new THREE.Box3().setFromObject(this.content);
    if (bounds.isEmpty()) return;
    const center = bounds.getCenter(new THREE.Vector3());
    const size = bounds.getSize(new THREE.Vector3());
    const radius = Math.max(size.length() / 2, 15);
    const fov = this.camera.fov * DEG;
    const padding = this.props?.trialPose ? .87 : 1.05;
    const distance = radius / Math.sin(Math.min(fov, 2 * Math.atan(Math.tan(fov / 2) * this.camera.aspect)) / 2) * padding;
    const direction = this.camera.position.clone().sub(this.controls.target).normalize();
    this.controls.target.copy(center);
    this.camera.position.copy(center).addScaledVector(direction, distance);
    this.camera.near = Math.max(.05, distance / 1000); this.camera.far = Math.max(10000, distance * 10);
    this.camera.updateProjectionMatrix(); this.controls.update();
    this.needsRender = true;
  };

  setView = (view: keyof typeof VIEWS) => {
    const distance = this.camera.position.distanceTo(this.controls.target);
    const direction = new THREE.Vector3(...VIEWS[view]).normalize();
    this.camera.position.copy(this.controls.target).addScaledVector(direction, distance);
    this.camera.up.set(0, 0, 1); this.controls.update();
    this.needsRender = true;
  };

  screenshot = () => {
    this.renderer.render(this.scene, this.camera);
    this.renderer.domElement.toBlob(blob => {
      if (!blob) { this.props?.onError('截图生成失败，请重试。'); return; }
      const url = URL.createObjectURL(blob), anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = `SPIN-LAB-${new Date().toISOString().replace(/[:.]/g, '-')}.png`;
      document.body.appendChild(anchor); anchor.click(); anchor.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    }, 'image/png');
  };

  analyzeEnergy = (query: EnergyAuditQuery, options?: EnergyAuditOptions) => this.native.analyzeEnergy(query, options);

  private resize = () => {
    this.needsRender = true;
    const width = Math.max(1, this.host.clientWidth), height = Math.max(1, this.host.clientHeight);
    this.renderer.setSize(width, height);
    this.camera.aspect = width / height; this.camera.updateProjectionMatrix();
  };
  private controlsChanged = () => { this.needsRender = true; };
  private contextLost = (event: Event) => { event.preventDefault(); this.props?.onError('三维绘图上下文已丢失，请刷新页面重新载入。'); };
  private pointerDown = (event: PointerEvent) => { this.pointerStart.set(event.clientX, event.clientY); };
  private pointerUp = (event: PointerEvent) => {
    if (event.button !== 0 || this.props?.mode !== 'assembly' || this.pointerStart.distanceTo(new THREE.Vector2(event.clientX, event.clientY)) > 5) return;
    const bounds = this.renderer.domElement.getBoundingClientRect();
    const point = new THREE.Vector2((event.clientX - bounds.left) / bounds.width * 2 - 1, 1 - (event.clientY - bounds.top) / bounds.height * 2);
    const ray = new THREE.Raycaster(); ray.setFromCamera(point, this.camera);
    const hits = ray.intersectObjects(this.pieces.filter(p => p.mesh.visible).map(p => p.mesh), false);
    const role = hits[0]?.object.userData.role as Role | undefined;
    if (role) this.props?.onSelectRole(role);
  };

  private clearGroup(group: THREE.Group, geometries: boolean) {
    group.traverse(object => {
      if (object instanceof THREE.Mesh || object instanceof THREE.Line) {
        if (geometries) object.geometry.dispose();
        const materials = Array.isArray(object.material) ? object.material : [object.material];
        materials.forEach(material => material.dispose());
      }
    });
    group.clear();
  }
  private clearContent() { this.clearGroup(this.content, false); this.pieces = []; this.tops = []; }
  private pruneGeometry() {
    const known = new Set(this.props?.parts.map(part => part.id));
    const displayed = new Set(this.pieces.map(piece => piece.part.id));
    for (const [id, pending] of this.geometryCache) {
      const partId = id.split('#')[0];
      if (known.has(partId) || displayed.has(partId)) continue;
      this.geometryCache.delete(id);
      void pending.then(geometry => geometry.dispose()).catch(() => {});
      this.edgeCache.get(id)?.dispose();
      this.edgeCache.delete(id);
    }
  }
  dispose() {
    this.disposed = true; this.revision++;
    this.native.dispose();
    cancelAnimationFrame(this.frame); this.observer.disconnect();
    this.controls.removeEventListener('change', this.controlsChanged); this.controls.dispose();
    this.renderer.domElement.removeEventListener('pointerdown', this.pointerDown);
    this.renderer.domElement.removeEventListener('pointerup', this.pointerUp);
    this.renderer.domElement.removeEventListener('webglcontextlost', this.contextLost);
    this.clearContent(); this.clearGroup(this.arena, true);
    this.geometryCache.forEach(promise => { void promise.then(geometry => geometry.dispose()).catch(() => {}); });
    this.edgeCache.forEach(geometry => geometry.dispose());
    this.grid.geometry.dispose(); (this.grid.material as THREE.Material).dispose();
    this.axes.geometry.dispose(); (this.axes.material as THREE.Material).dispose();
    this.renderer.dispose(); this.renderer.domElement.remove();
  }
}
