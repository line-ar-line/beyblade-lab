import test from 'node:test';
import assert from 'node:assert/strict';
import { BattleSimulation } from '../src/lib/physics.ts';

const disc = (radius=.03, mass=.03, count=48) => ({
  radius, mass, inertia: .5 * mass * radius ** 2,
  hull: Array.from({length:count},(_,i)=>[radius*Math.cos(i*Math.PI*2/count),radius*Math.sin(i*Math.PI*2/count)]),
});
const arena = (changes={}) => ({radius:2,bowlDepth:0,friction:0,restitution:1,spinDrag:0,...changes});
const launch = (changes={}) => ({rpm:0,direction:1,speed:0,angle:0,x:0,y:0,...changes});
const advance = (simulation,seconds,dt=1/60) => {
  let snapshot=simulation.snapshot();
  const steps=Math.round(seconds/dt);
  for(let i=0;i<steps;i++)snapshot=simulation.step(dt);
  return snapshot;
};

test('isolated elastic collision conserves linear momentum and kinetic energy',()=>{
  const tops=[disc(.03,.025),disc(.03,.04)];
  const sim=new BattleSimulation(tops,[launch({x:-.08,speed:.6}),launch({x:.08,speed:.2,angle:180})],arena());
  const initial=sim.snapshot(),final=advance(sim,.5);
  const momentum=(s)=>s.bodies.reduce((v,b,i)=>[v[0]+tops[i].mass*b.vx,v[1]+tops[i].mass*b.vy],[0,0]);
  const p0=momentum(initial),p1=momentum(final);
  assert.ok(final.collisions>=1,'an actual collision must occur');
  assert.ok(Math.abs(p1[0]-p0[0])<1e-10);
  assert.ok(Math.abs(p1[1]-p0[1])<1e-10);
  assert.ok(Math.abs(final.energy-initial.energy)<1e-9,`${initial.energy} -> ${final.energy}`);
});

test('inelastic collision dissipates energy without increasing total energy',()=>{
  const sim=new BattleSimulation([disc(),disc()],[launch({x:-.08,speed:.5}),launch({x:.08,speed:.5,angle:180})],arena({restitution:.45}));
  const initial=sim.snapshot().energy;
  const final=advance(sim,.4);
  assert.ok(final.collisions>=1);
  assert.ok(final.energy<initial*.7);
  assert.ok(final.energy>=0);
});

test('contact friction couples tangential motion and opposite spins',()=>{
  const setup=(friction)=>new BattleSimulation([disc(),disc()],[launch({x:-.075,speed:.45,rpm:3000}),launch({x:.075,speed:.45,angle:180,rpm:2000,direction:-1})],arena({friction,restitution:.7}));
  const free=advance(setup(0),.35),gripping=advance(setup(.4),.35);
  assert.ok(gripping.collisions>=1);
  assert.ok(Math.abs(gripping.bodies[0].omega-free.bodies[0].omega)>1,'spin must respond to contact friction');
  assert.ok(Math.abs(gripping.bodies[0].vy-free.bodies[0].vy)>.01,'friction must also alter the trajectory');
  assert.ok(gripping.energy<free.energy);
});

test('spinning polygon and bowl remain finite and inside the arena for 60 seconds',()=>{
  const asymmetric={...disc(.034,.035,3),hull:[[.034,0],[-.023,.027],[-.027,-.025]]};
  const settings=arena({radius:.21,bowlDepth:.025,friction:.2,restitution:.62,spinDrag:.045});
  const sim=new BattleSimulation([asymmetric,disc(.032,.028)],[launch({x:-.10,y:.035,speed:.75,angle:18,rpm:5000}),launch({x:.10,y:-.035,speed:.65,angle:198,rpm:4500,direction:-1})],settings);
  const initialEnergy=sim.snapshot().energy;
  let maximumEnergy=initialEnergy;
  for(let i=0;i<3600;i++){
    const state=sim.step(1/60);
    maximumEnergy=Math.max(maximumEnergy,state.energy);
    for(const b of state.bodies){
      for(const key of ['x','y','vx','vy','angle','omega'])assert.ok(Number.isFinite(b[key]),`${key} at ${state.time}`);
      assert.ok(Math.hypot(b.x,b.y)<settings.radius+.002);
    }
  }
  const end=sim.snapshot();
  assert.ok(end.time>59.99);
  assert.ok(maximumEnergy<initialEnergy*1.02,`${maximumEnergy} exceeds ${initialEnergy}`);
  assert.ok(end.energy<initialEnergy*.1);
  assert.ok(end.events.length<=12);
});

test('identical inputs and frame intervals give identical results',()=>{
  const args=[[disc(),disc()],[launch({x:-.1,speed:.55,rpm:3200}),launch({x:.1,speed:.5,angle:180,rpm:3000,direction:-1})],arena({radius:.22,bowlDepth:.025,friction:.2,restitution:.6,spinDrag:.04})];
  const a=new BattleSimulation(...args),b=new BattleSimulation(...args);
  for(let i=0;i<300;i++){a.step(1/60);b.step(1/60);}
  assert.deepEqual(a.snapshot(),b.snapshot());
});

test('fixed substeps are independent of ordinary frame partitioning',()=>{
  const args=[[disc()],[launch({x:.08,speed:.45,angle:90,rpm:3500})],arena({radius:.22,bowlDepth:.025,friction:.2,restitution:.6,spinDrag:.04})];
  const a=advance(new BattleSimulation(...args),2,1/60),b=advance(new BattleSimulation(...args),2,1/120);
  assert.deepEqual(a,b);
});

test('4800 RPM narrow polygon sweeps into a target between fixed-step endpoint poses',()=>{
  // At 4800 RPM a 1/960 s step spans 30°. A 2 mm wide, 100 mm long
  // blade misses this 4 mm target at both 0° and 30°, but strikes it at 15°.
  const blade={radius:.051,mass:.03,inertia:.03*(.1**2+.002**2)/12,hull:[[-.05,-.001],[.05,-.001],[.05,.001],[-.05,.001]]};
  const phase=15*Math.PI/180;
  const sim=new BattleSimulation([blade,disc(.002,.005)],[launch({rpm:4800}),launch({x:.048*Math.cos(phase),y:.048*Math.sin(phase)})],arena({restitution:.6}));
  const initial=sim.snapshot(),after=sim.step(1/960);
  assert.equal(initial.collisions,0);
  assert.ok(after.collisions>=1,'a rotating shoulder must hit even though the fixed-step endpoint hulls do not overlap');
  assert.ok(Math.hypot(after.bodies[1].vx,after.bodies[1].vy)>.01,'the swept contact must transfer momentum to the target');
  assert.ok(after.energy<=initial.energy*(1+1e-10),'the high-speed collision must not manufacture energy');
  assert.ok(after.bodies.every(b=>[b.x,b.y,b.vx,b.vy,b.angle,b.omega].every(Number.isFinite)));
});

test('step clamps long frames and snapshots cannot mutate the simulation',()=>{
  const sim=new BattleSimulation([disc()],[launch({rpm:1000})],arena());
  const snapshot=sim.step(100);
  assert.ok(snapshot.time<=.100001);
  snapshot.bodies[0].x=100;
  snapshot.events.push({time:0,text:'injected'});
  assert.notEqual(sim.snapshot().bodies[0].x,100);
  assert.equal(sim.snapshot().events.length,0);
  assert.deepEqual(sim.step(NaN),sim.snapshot());
});
