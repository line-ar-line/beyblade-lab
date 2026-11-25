import type {
  ArenaSettings,
  BattleBody,
  BattleSnapshot,
  LaunchSettings,
  PhysicalTop,
  Vec2,
} from '../types.ts';

const TAU = Math.PI * 2;
const DT = 1 / 960;
const MAX_ANGLE_STEP = Math.PI / 30; // 6° per contact sample, including high-RPM blades.
const GRAVITY = 9.81;
const STOP_OMEGA = Math.PI; // 30 RPM
const CONTACT_SLOP = 0.000002;

type Top = PhysicalTop & { inverseMass: number; inverseInertia: number };
type Contact = { nx: number; ny: number; depth: number; x: number; y: number };

const finite = (value: number, fallback: number) => Number.isFinite(value) ? value : fallback;
const clamp = (value: number, low: number, high: number) => Math.max(low, Math.min(high, value));
const cross = (ax: number, ay: number, bx: number, by: number) => ax * by - ay * bx;

/** Monotone-chain hull also makes locally imported geometry safe to use here. */
function convexHull(input: Vec2[], radius: number): Vec2[] {
  const unique = new Map<string, Vec2>();
  for (const p of input) {
    if (Number.isFinite(p[0]) && Number.isFinite(p[1])) unique.set(`${p[0]},${p[1]}`, [p[0], p[1]]);
  }
  const points = [...unique.values()].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  if (points.length < 3) return Array.from({ length: 40 }, (_, i) => [Math.cos(i * TAU / 40) * radius, Math.sin(i * TAU / 40) * radius]);
  const turn = (a: Vec2, b: Vec2, c: Vec2) => cross(b[0] - a[0], b[1] - a[1], c[0] - a[0], c[1] - a[1]);
  const lower: Vec2[] = [], upper: Vec2[] = [];
  for (const p of points) {
    while (lower.length > 1 && turn(lower[lower.length - 2], lower[lower.length - 1], p) <= 0) lower.pop();
    lower.push(p);
  }
  for (let i = points.length - 1; i >= 0; i--) {
    const p = points[i];
    while (upper.length > 1 && turn(upper[upper.length - 2], upper[upper.length - 1], p) <= 0) upper.pop();
    upper.push(p);
  }
  lower.pop(); upper.pop();
  const result = lower.concat(upper);
  return result.length >= 3 ? result : Array.from({ length: 40 }, (_, i) => [Math.cos(i * TAU / 40) * radius, Math.sin(i * TAU / 40) * radius]);
}

function worldHull(body: BattleBody, top: Top): Vec2[] {
  const c = Math.cos(body.angle), s = Math.sin(body.angle);
  return top.hull.map(([x, y]) => [body.x + c * x - s * y, body.y + s * x + c * y]);
}

function support(points: Vec2[], nx: number, ny: number, maximum: boolean): Vec2 {
  let extreme = maximum ? -Infinity : Infinity;
  for (const [x, y] of points) {
    const projection = x * nx + y * ny;
    extreme = maximum ? Math.max(extreme, projection) : Math.min(extreme, projection);
  }
  let x = 0, y = 0, count = 0;
  for (const p of points) {
    if (Math.abs(p[0] * nx + p[1] * ny - extreme) < 1e-8) { x += p[0]; y += p[1]; count++; }
  }
  return [x / count, y / count];
}

function polygonContact(a: BattleBody, ta: Top, b: BattleBody, tb: Top): Contact | null {
  const dx = b.x - a.x, dy = b.y - a.y;
  if (dx * dx + dy * dy > (ta.radius + tb.radius) ** 2) return null;
  const pa = worldHull(a, ta), pb = worldHull(b, tb);
  let smallest = Infinity, nx = 1, ny = 0;
  for (const polygon of [pa, pb]) {
    for (let i = 0; i < polygon.length; i++) {
      const p = polygon[i], q = polygon[(i + 1) % polygon.length];
      const length = Math.hypot(q[0] - p[0], q[1] - p[1]);
      if (length < 1e-12) continue;
      const ax = -(q[1] - p[1]) / length, ay = (q[0] - p[0]) / length;
      let amin = Infinity, amax = -Infinity, bmin = Infinity, bmax = -Infinity;
      for (const v of pa) { const dot = v[0] * ax + v[1] * ay; amin = Math.min(amin, dot); amax = Math.max(amax, dot); }
      for (const v of pb) { const dot = v[0] * ax + v[1] * ay; bmin = Math.min(bmin, dot); bmax = Math.max(bmax, dot); }
      const depth = Math.min(amax, bmax) - Math.max(amin, bmin);
      if (depth <= 0) return null;
      if (depth < smallest) { smallest = depth; nx = ax; ny = ay; }
    }
  }
  if (nx * dx + ny * dy < 0) { nx = -nx; ny = -ny; }
  const sa = support(pa, nx, ny, true), sb = support(pb, nx, ny, false);
  return { nx, ny, depth: smallest, x: (sa[0] + sb[0]) / 2, y: (sa[1] + sb[1]) / 2 };
}

/** SI units internally. Geometry is a rotating XY convex envelope; tops remain upright. */
export class BattleSimulation {
  private readonly tops: Top[];
  private readonly arena: ArenaSettings;
  private readonly bodies: BattleBody[];
  private steps = 0;
  private accumulator = 0;
  private collisionCount = 0;
  private readonly events: { time: number; text: string }[] = [];
  private readonly lastContact = new Map<string, number>();

  constructor(tops: PhysicalTop[], launches: LaunchSettings[], arena: ArenaSettings) {
    this.arena = {
      ...arena,
      radius: clamp(finite(arena.radius, .22), .06, 10),
      bowlDepth: clamp(finite(arena.bowlDepth, .025), 0, 1),
      friction: clamp(finite(arena.friction, .2), 0, 2),
      restitution: clamp(finite(arena.restitution, .6), 0, 1),
      spinDrag: clamp(finite(arena.spinDrag, .04), 0, 10),
    };
    this.tops = tops.map((top) => {
      const mass = Math.max(.000001, finite(top.mass, .03));
      const requestedRadius = clamp(finite(top.radius, .034), .001, this.arena.radius * .8);
      const hull = convexHull(top.hull ?? [], requestedRadius);
      const radius = Math.max(requestedRadius, ...hull.map(([x, y]) => Math.hypot(x, y)));
      const inertia = Math.max(1e-12, finite(top.inertia, mass * radius * radius / 2));
      return { ...top, mass, radius, inertia, hull, inverseMass: 1 / mass, inverseInertia: 1 / inertia };
    });
    this.bodies = this.tops.map((top, i) => {
      const launch = launches[i];
      const launchAngle = finite(launch?.angle, i ? 180 : 0) * Math.PI / 180;
      const speed = clamp(finite(launch?.speed, .45), 0, 20);
      let x = finite(launch?.x, (i ? 1 : -1) * .10), y = finite(launch?.y, 0);
      const distance = Math.hypot(x, y), maxDistance = Math.max(0, this.arena.radius - top.radius - .0001);
      if (distance > maxDistance) { x *= maxDistance / distance; y *= maxDistance / distance; }
      const omega = clamp(finite(launch?.rpm, 3500), 0, 30000) * TAU / 60 * (launch?.direction === -1 ? -1 : 1);
      return { x, y, vx: Math.cos(launchAngle) * speed, vy: Math.sin(launchAngle) * speed, angle: 0, omega, active: true, stopped: Math.abs(omega) < STOP_OMEGA, collisions: 0 };
    });
  }

  step(seconds: number): BattleSnapshot {
    this.accumulator += clamp(finite(seconds, 0), 0, .1);
    while (this.accumulator + 1e-12 >= DT) {
      this.substep();
      this.accumulator -= DT;
    }
    return this.snapshot();
  }

  snapshot(): BattleSnapshot {
    let energy = 0;
    for (let i = 0; i < this.bodies.length; i++) {
      const b = this.bodies[i], top = this.tops[i];
      energy += .5 * top.mass * (b.vx * b.vx + b.vy * b.vy) + .5 * top.inertia * b.omega * b.omega;
      energy += top.mass * GRAVITY * this.arena.bowlDepth * (b.x * b.x + b.y * b.y) / (this.arena.radius * this.arena.radius);
    }
    return { time: this.steps * DT, bodies: this.bodies.map((b) => ({ ...b })), collisions: this.collisionCount, energy, events: this.events.map((event) => ({ ...event })) };
  }

  private event(key: string, text: string, cooldown: number): boolean {
    const time = this.steps * DT;
    if (time - (this.lastContact.get(key) ?? -Infinity) < cooldown) return false;
    this.lastContact.set(key, time);
    this.events.unshift({ time, text });
    this.events.length = Math.min(this.events.length, 12);
    return true;
  }

  private substep() {
    this.steps++;
    // Keep the public clock on fixed ticks so 60 Hz / 120 Hz frame partitions
    // remain identical. Subdivide each tick as needed to sample rotating wings.
    let remaining = DT;
    while (remaining > 1e-12) {
      let fastest = 0;
      for (const body of this.bodies) fastest = Math.max(fastest, Math.abs(body.omega));
      const dt = Math.min(remaining, fastest > 0 ? MAX_ANGLE_STEP / fastest : remaining);
      this.integrate(dt);
      remaining -= dt;
    }
  }

  private integrate(dt: number) {
    const bowlAcceleration = 2 * GRAVITY * this.arena.bowlDepth / this.arena.radius ** 2;
    for (const b of this.bodies) {
      b.vx -= bowlAcceleration * b.x * dt / 2;
      b.vy -= bowlAcceleration * b.y * dt / 2;
      b.x += b.vx * dt; b.y += b.vy * dt;
      b.angle = ((b.angle + b.omega * dt) % TAU + TAU) % TAU;
    }
    // Iterating the constraints handles simultaneous wall/top contacts without a velocity clamp.
    for (let iteration = 0; iteration < 2; iteration++) {
      for (let i = 0; i < this.bodies.length; i++) this.wallContact(i);
      for (let i = 0; i < this.bodies.length; i++) {
        for (let j = i + 1; j < this.bodies.length; j++) this.topContact(i, j);
      }
    }
    for (let i = 0; i < this.bodies.length; i++) {
      const b = this.bodies[i];
      b.vx -= bowlAcceleration * b.x * dt / 2;
      b.vy -= bowlAcceleration * b.y * dt / 2;
      const linearDamping = Math.exp(-this.arena.friction * .7 * dt);
      b.vx *= linearDamping; b.vy *= linearDamping;
      b.omega *= Math.exp(-(this.arena.spinDrag + this.arena.friction * .12) * dt);
      const wasStopped = b.stopped;
      b.stopped = Math.abs(b.omega) < STOP_OMEGA;
      if (b.stopped && (this.arena.friction > 0 || this.arena.spinDrag > 0)) {
        b.omega *= Math.exp(-6 * dt);
        const settling = Math.exp(-3 * dt);
        b.vx *= settling; b.vy *= settling;
        if (Math.abs(b.omega) < .01) b.omega = 0;
      }
      if (b.stopped && !wasStopped) this.event(`stop:${i}`, `陀螺 ${i === 0 ? 'A' : i === 1 ? 'B' : i + 1} 转速降至 30 RPM 以下`, 1);
      b.active = !b.stopped || Math.hypot(b.vx, b.vy) > .006;
    }
  }

  private topContact(i: number, j: number) {
    const a = this.bodies[i], b = this.bodies[j], ta = this.tops[i], tb = this.tops[j];
    const hit = polygonContact(a, ta, b, tb);
    if (!hit) return;
    const { nx, ny } = hit;
    const rax = hit.x - a.x, ray = hit.y - a.y, rbx = hit.x - b.x, rby = hit.y - b.y;
    const inverseMass = ta.inverseMass + tb.inverseMass;
    const correction = Math.max(0, hit.depth - CONTACT_SLOP) * .8 / inverseMass;
    a.x -= nx * correction * ta.inverseMass; a.y -= ny * correction * ta.inverseMass;
    b.x += nx * correction * tb.inverseMass; b.y += ny * correction * tb.inverseMass;
    const velocity = () => [b.vx - b.omega * rby - a.vx + a.omega * ray, b.vy + b.omega * rbx - a.vy - a.omega * rax];
    const normalVelocity = velocity();
    const vn = normalVelocity[0] * nx + normalVelocity[1] * ny;
    if (vn >= 0) return;
    const ca = cross(rax, ray, nx, ny), cb = cross(rbx, rby, nx, ny);
    const effectiveInverseMass = inverseMass + ca * ca * ta.inverseInertia + cb * cb * tb.inverseInertia;
    const impulse = -(1 + this.arena.restitution) * vn / effectiveInverseMass;
    const apply = (ix: number, iy: number) => {
      a.vx -= ix * ta.inverseMass; a.vy -= iy * ta.inverseMass;
      a.omega -= cross(rax, ray, ix, iy) * ta.inverseInertia;
      b.vx += ix * tb.inverseMass; b.vy += iy * tb.inverseMass;
      b.omega += cross(rbx, rby, ix, iy) * tb.inverseInertia;
    };
    apply(nx * impulse, ny * impulse);
    const tx = -ny, ty = nx, relative = velocity();
    const tangentA = cross(rax, ray, tx, ty), tangentB = cross(rbx, rby, tx, ty);
    const tangentInverseMass = inverseMass + tangentA * tangentA * ta.inverseInertia + tangentB * tangentB * tb.inverseInertia;
    const frictionImpulse = clamp(-(relative[0] * tx + relative[1] * ty) / tangentInverseMass, -this.arena.friction * impulse, this.arena.friction * impulse);
    apply(tx * frictionImpulse, ty * frictionImpulse);
    if (this.event(`pair:${i}:${j}`, `陀螺 ${i === 0 ? 'A' : i + 1} 与 ${j === 1 ? 'B' : j + 1} 发生碰撞`, .08)) {
      this.collisionCount++; a.collisions++; b.collisions++;
    }
  }

  private wallContact(i: number) {
    const b = this.bodies[i], top = this.tops[i];
    if (Math.hypot(b.x, b.y) + top.radius < this.arena.radius) return;
    const points = worldHull(b, top);
    let point = points[0], distance = 0;
    for (const p of points) {
      const d = Math.hypot(p[0], p[1]);
      if (d > distance) { distance = d; point = p; }
    }
    if (distance <= this.arena.radius) return;
    const nx = point[0] / distance, ny = point[1] / distance;
    const rx = point[0] - b.x, ry = point[1] - b.y;
    const correction = Math.max(0, distance - this.arena.radius - CONTACT_SLOP) * .9;
    b.x -= nx * correction; b.y -= ny * correction;
    const contactVelocity = () => [b.vx - b.omega * ry, b.vy + b.omega * rx];
    const v = contactVelocity(), vn = v[0] * nx + v[1] * ny;
    if (vn <= 0) return;
    const rn = cross(rx, ry, nx, ny);
    const impulse = (1 + this.arena.restitution) * vn / (top.inverseMass + rn * rn * top.inverseInertia);
    b.vx -= impulse * nx * top.inverseMass; b.vy -= impulse * ny * top.inverseMass;
    b.omega -= impulse * rn * top.inverseInertia;
    const tx = -ny, ty = nx, rt = cross(rx, ry, tx, ty), after = contactVelocity();
    const tangent = clamp((after[0] * tx + after[1] * ty) / (top.inverseMass + rt * rt * top.inverseInertia), -this.arena.friction * impulse, this.arena.friction * impulse);
    b.vx -= tangent * tx * top.inverseMass; b.vy -= tangent * ty * top.inverseMass;
    b.omega -= tangent * rt * top.inverseInertia;
    this.event(`wall:${i}`, `陀螺 ${i === 0 ? 'A' : i === 1 ? 'B' : i + 1} 碰到场地边缘`, .5);
  }
}
