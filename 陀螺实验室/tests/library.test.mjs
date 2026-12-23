import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { AS3047_PAIR } from '../src/types.ts';
import { assemblyMetrics, createConfig, installPart, deleteCustomPart, meshMassProperties, physicalTop } from '../src/lib/library.ts';

const close = (actual, expected, epsilon=1e-9) => assert.ok(Math.abs(actual-expected)<=epsilon, `${actual} ≠ ${expected}`);
const closeVector = (actual, expected, epsilon=1e-9) => expected.forEach((value,index)=>close(actual[index],value,epsilon));
const tetrahedron = {
  positions:[1,2,3, 3,2,3, 1,5,3, 1,2,7],
  indices:[0,2,1, 0,1,3, 0,3,2, 1,2,3],
};
const box = (min,max) => ({
  positions:[min[0],min[1],min[2], max[0],min[1],min[2], max[0],max[1],min[2], min[0],max[1],min[2], min[0],min[1],max[2], max[0],min[1],max[2], max[0],max[1],max[2], min[0],max[1],max[2]],
  indices:[0,2,1,0,3,2,4,5,6,4,6,7,0,1,5,0,5,4,1,2,6,1,6,5,2,3,7,2,7,6,3,0,4,3,4,7],
});
const part = (changes={}) => ({
  id:'test',name:'解析几何测试件',code:'T',role:'body',partNumber:1,family:'test',historical:false,meshUrl:'',stepUrl:'',
  dimensions:[2,4,6],volumeMm3:48,inertiaZMm5:80,centerOfMass:[3,4,5],inertiaTensorMm5:[[208,0,0],[0,160,0],[0,0,80]],
  bounds:[[2,2,2],[4,6,8]],radiusMm:Math.hypot(4,6),hull:[[2,2],[4,2],[4,6],[2,6]],color:'#fff',
  defaultTransform:{position:[0,0,0],rotation:[0,0,0]},...changes,
});
const config = (parts,transforms={}) => ({
  name:'test',density:1,
  selections:Object.fromEntries(parts.map(p=>[p.role,p.id])),
  transforms:Object.fromEntries(parts.map(p=>[p.role,transforms[p.role]||p.defaultTransform])),
  visible:{body:true,ring:true,cap:true,tip:true,lock:true},
});

test('closed asymmetric tetrahedron yields analytic volume, centroid and full central tensor',()=>{
  const properties=meshMassProperties(tetrahedron);
  assert.equal(properties.closed,true);
  assert.equal(properties.estimated,false);
  close(properties.volumeMm3,4);
  closeVector(properties.centerOfMass,[1.5,2.75,4]);
  close(properties.inertiaZMm5,1.95);
  [[3.75,.3,.4],[.3,3,.6],[.4,.6,1.95]].forEach((row,i)=>closeVector(properties.inertiaTensorMm5[i],row));
  assert.notDeepEqual(properties.centerOfMass,[2,3.5,5],'centroid must not be replaced by the bounding-box midpoint');
});

test('globally reversing closed triangle winding preserves mass properties',()=>{
  const reversed={positions:tetrahedron.positions,indices:[]};
  for(let i=0;i<tetrahedron.indices.length;i+=3)reversed.indices.push(tetrahedron.indices[i],tetrahedron.indices[i+2],tetrahedron.indices[i+1]);
  const expected=meshMassProperties(tetrahedron),actual=meshMassProperties(reversed);
  assert.equal(actual.closed,true);assert.equal(actual.estimated,false);
  close(actual.volumeMm3,expected.volumeMm3);
  closeVector(actual.centerOfMass,expected.centerOfMass);
  expected.inertiaTensorMm5.forEach((row,i)=>closeVector(actual.inertiaTensorMm5[i],row));
});

test('unindexed STL-style triangles weld into the same closed solid',()=>{
  const positions=tetrahedron.indices.flatMap(index=>tetrahedron.positions.slice(index*3,index*3+3));
  const properties=meshMassProperties({positions,indices:Array.from({length:positions.length/3},(_,i)=>i)});
  assert.equal(properties.closed,true);assert.equal(properties.estimated,false);
  close(properties.volumeMm3,4);closeVector(properties.centerOfMass,[1.5,2.75,4]);close(properties.inertiaZMm5,1.95);
});

test('open mesh is clearly marked as estimated and has finite positive approximate properties',()=>{
  const open=box([0,0,0],[10,20,30]);open.indices=open.indices.slice(6);
  const properties=meshMassProperties(open);
  assert.equal(properties.closed,false);assert.equal(properties.estimated,true);
  assert.ok(Number.isFinite(properties.volumeMm3)&&properties.volumeMm3>0);
  assert.ok(Number.isFinite(properties.inertiaZMm5)&&properties.inertiaZMm5>0);
  assert.ok(properties.centerOfMass.every(Number.isFinite));
  for(let axis=0;axis<3;axis++)assert.ok(Number.isFinite(properties.inertiaTensorMm5[axis][axis])&&properties.inertiaTensorMm5[axis][axis]>0);
  assert.ok(typeof properties.note==='string'&&properties.note.length>0,'the estimation must carry a user-facing explanation');
});

test('closed topology with zero enclosed volume is explicitly estimated',()=>{
  const properties=meshMassProperties({positions:[0,0,0,2,0,0,0,3,0,.5,.5,0],indices:tetrahedron.indices});
  assert.equal(properties.closed,true);assert.equal(properties.estimated,true);
  assert.ok(properties.volumeMm3>0&&Number.isFinite(properties.inertiaZMm5));
  assert.match(properties.note,/0\.001/);
});

test('built-in parts cannot be deleted through the custom-part operation',async()=>{
  await assert.rejects(deleteCustomPart('p1-baseline'),/内置零件/);
});

test('assembly height uses source bounds and applies placement only once',()=>{
  const body=part({id:'body',role:'body',dimensions:[10,10,10],bounds:[[-5,-5,-5],[5,5,5]],centerOfMass:[0,0,0]});
  const ring=part({id:'ring',role:'ring',partNumber:2,dimensions:[20,20,2],bounds:[[-10,-10,0],[10,10,2]],centerOfMass:[0,0,1]});
  const metrics=assemblyMetrics(config([body,ring],{ring:{position:[0,0,8],rotation:[0,0,0]}}),[body,ring]);
  close(metrics.heightMm,15);
});

test('assembly rotates the central tensor and applies the parallel-axis term exactly once',()=>{
  // A 2×4×6 mm solid box has geometric central tensor diag(208,160,80).
  // Rx(90°) changes world Izz to 160; COM becomes [13,-10,6] after placement.
  const solid=part();
  const metrics=assemblyMetrics(config([solid],{body:{position:[10,-5,2],rotation:[90,0,0]}}),[solid]);
  close(metrics.massG,.048,1e-12);
  close(metrics.inertia,(160+48*(13**2+10**2))*1e-12,1e-16);
  close(metrics.heightMm,4);
});

test('analytic box mesh confirms centroidal inertia independently of assembly fixtures',()=>{
  const properties=meshMassProperties(box([2,2,2],[4,6,8]));
  close(properties.volumeMm3,48);
  closeVector(properties.centerOfMass,[3,4,5]);
  [[208,0,0],[0,160,0],[0,0,80]].forEach((row,i)=>closeVector(properties.inertiaTensorMm5[i],row,1e-8));
});

test('measured mass scales analytical box inertia without changing its geometry',()=>{
  const solid=part({dimensions:[20,40,60],bounds:[[-10,-20,-30],[10,20,30]],
    volumeMm3:48000,inertiaZMm5:8000000,centerOfMass:[0,0,0],
    inertiaTensorMm5:[[20800000,0,0],[0,16000000,0],[0,0,8000000]]});
  const original=config([solid]);
  const measured={...original,massOverridesG:{test:96}};
  const base=assemblyMetrics(original,[solid]);
  const calibrated=assemblyMetrics(measured,[solid]);
  close(base.massG,48,1e-12);
  close(calibrated.massG,96,1e-12);
  close(calibrated.inertia,base.inertia*2,1e-16);
  close(calibrated.heightMm,base.heightMm);
  close(calibrated.radiusMm,base.radiusMm);
});

test('measured mass is scoped to the selected part id and independent assembly',()=>{
  const first=part({id:'first',centerOfMass:[0,0,0]});
  const replacement=part({id:'replacement',centerOfMass:[0,0,0]});
  const calibrated={...config([first]),massOverridesG:{first:.096}};
  const swapped={...calibrated,selections:{...calibrated.selections,body:'replacement'}};
  close(assemblyMetrics(calibrated,[first,replacement]).massG,.096);
  close(assemblyMetrics(swapped,[first,replacement]).massG,.048);
  close(assemblyMetrics(config([first]),[first]).massG,.048);
});

test('physicalTop projects the fully tilted 3D ring envelope and encloses it in its radius',()=>{
  const ring=part({id:'ring',role:'ring',partNumber:2,dimensions:[20,40,10],bounds:[[-10,-20,-3],[10,20,7]],hull:[[-10,-20],[10,-20],[10,20],[-10,20]],centerOfMass:[0,0,2],radiusMm:Math.hypot(10,20)});
  const top=physicalTop(config([ring],{ring:{position:[5,-2,0],rotation:[90,0,0]}}),[ring]);
  const xs=top.hull.map(p=>p[0]*1000),ys=top.hull.map(p=>p[1]*1000);
  close(Math.min(...xs),-5);close(Math.max(...xs),15);
  close(Math.min(...ys),-9);close(Math.max(...ys),1);
  for(const p of top.hull)assert.ok(Math.hypot(...p)<=top.radius+1e-12,'the broad-phase radius must contain every projected vertex');
});


test('each official ring accepts the same removable pair, independently of print density and visibility', () => {
  const parts = JSON.parse(readFileSync(new URL('../public/catalog.json', import.meta.url))).parts;
  const pair = parts.find(p => p.id === AS3047_PAIR);
  const shells = parts.filter(p => p.originalRingId);
  const rings = parts.filter(p => p.role === 'ring');
  const originals = rings.filter(p => !p.originalRingId);
  assert.ok(originals.some(p => p.id === 'ring-j'));
  assert.equal(shells.length, originals.length);
  assert.deepEqual(new Set(shells.map(p => p.originalRingId)), new Set(originals.map(p => p.id)));
  const pairMass = 2 * Math.PI * (23.5 ** 2 - 15 ** 2) * .00785;
  for (const shell of shells) {
    const original = rings.find(p => p.id === shell.originalRingId);
    const top = createConfig(parts, 'test', original.id);
    assert.equal(top.selections.weight, '');
    installPart(top, pair, parts);
    assert.equal(top.selections.ring, shell.id);
    top.density = 1.1;
    top.visible.weight = false;
    const loaded = assemblyMetrics(top, parts);
    top.selections.weight = '';
    const empty = assemblyMetrics(top, parts);
    close(loaded.massG - empty.massG, pairMass);
    close(loaded.inertia - empty.inertia, pairMass * (15 ** 2 + 23.5 ** 2) / 2 * 1e-9, 1e-14);
    close(loaded.heightMm, empty.heightMm);
    installPart(top, pair, parts);
    top.massOverridesG = { [pair.id]: 15.8 };
    close(assemblyMetrics(top, parts).massG - empty.massG, 15.8);
    installPart(top, original, parts);
    assert.equal(top.selections.weight, '');
  }
});
