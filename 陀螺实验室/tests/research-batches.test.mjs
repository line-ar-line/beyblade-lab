import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { canonical, conditionKey, conditionLabel, hasCompletePhysicalSnapshot, matchCounts, parseResearchBatch, parseResearchFiles } from '../src/lib/research-batches.ts';

const match = (id, seed, changes={}) => ({
  matchId:id,status:'complete',scenario:{assemblyIds:['A','B'],seed,swapped:false,resourceMode:'same-rpm',directions:[1,1],arena:{surface:'flat',friction:.1},collisionGeometry:{method:'convex'},simulationPrecision:{preset:'preview'}},
  outcome:{reason:'ring-out',winnerIds:['A'],loserIds:['B'],draw:false},...changes,
});
const batch = records => parseResearchBatch({records});

test('actual internal-face policy separates conditions while callback counters do not', () => {
  const enabled = {enabled:true,active:true,closed:false,probeDistanceM:.000001,policyHash:'a'.repeat(64),implementationHash:'b'.repeat(64),culled:0};
  const record = match('filtered',1);
  record.scenario.internalRingContactFilter = {enabled:true,probeDistanceM:.000001};
  record.initial = {stats:{internalRingContactFilter:{...enabled}}};
  record.final = {stats:{internalRingContactFilter:{...enabled,culled:173}}};
  const parsed = batch([record]).records[0];
  assert.equal(parsed.valid,true); assert.match(conditionLabel(parsed),/内部切面过滤开/);
  const counters = structuredClone(parsed); counters.initial.stats.internalRingContactFilter.culled = 9;
  assert.equal(conditionKey(parsed),conditionKey(counters));
  const policy = structuredClone(parsed); policy.initial.stats.internalRingContactFilter.policyHash = 'c'.repeat(64);
  assert.notEqual(conditionKey(parsed),conditionKey(policy));
  const disabled = structuredClone(parsed); disabled.scenario.internalRingContactFilter.enabled = false;
  disabled.initial.stats.internalRingContactFilter = {...enabled,enabled:false,active:false};
  assert.notEqual(conditionKey(parsed),conditionKey(disabled));
  assert.match(conditionLabel(disabled),/内部切面过滤关/);
});

test('unconfirmed, unrequested or changed filtering is invalid and cannot count as a victory', () => {
  const enabled = {enabled:true,active:true,closed:false,probeDistanceM:.000001,policyHash:'a'.repeat(64),implementationHash:'b'.repeat(64)};
  const requested = match('x',1);
  requested.scenario.internalRingContactFilter = {enabled:true,probeDistanceM:.000001};
  for (const changes of [
    {},
    {initial:{stats:{internalRingContactFilter:enabled}}},
    {initial:{stats:{internalRingContactFilter:enabled}},final:{stats:{internalRingContactFilter:{...enabled,policyHash:'c'.repeat(64)}}}},
    {initial:{stats:{internalRingContactFilter:{...enabled,active:false}}},final:{stats:{internalRingContactFilter:enabled}}},
  ]) {
    const records = batch([{...structuredClone(requested),...changes}]).records;
    assert.equal(records[0].valid,false); assert.match(records[0].invalidReason,/内部切面过滤/);
    assert.equal(matchCounts(records,'A').wins,0);
  }
  const unrequested = batch([match('y',2,{initial:{stats:{internalRingContactFilter:enabled}}})]).records[0];
  assert.equal(unrequested.valid,false); assert.match(unrequested.invalidReason,/未启用请求不一致/);
});

test('real frozen pilot remains four timeout draws from two seed clusters',()=>{
  const real=parseResearchBatch(JSON.parse(fs.readFileSync(new URL('./fixtures/headless-v1-pilot.json',import.meta.url))));
  assert.equal(real.records.length,4);
  assert.equal(new Set(real.records.map(row=>conditionKey(row,real))).size,1);
  const stats=matchCounts(real.records,'hex-small-ball');
  assert.equal(stats.wins,0);assert.equal(stats.losses,0);assert.equal(stats.draws,4);assert.equal(stats.invalid,0);
  assert.equal(stats.scoreRate,.5);assert.equal(stats.winRate,0);assert.equal(stats.interval.low,.5);assert.equal(stats.interval.high,.5);
  assert.equal(stats.seeds,2);assert.equal(stats.interval.degenerate,true);
  assert.ok(real.records.every(hasCompletePhysicalSnapshot));
});

test('side swaps remain in their original seed cluster',()=>{
  const records=[];
  for(let i=0;i<10;i++){
    records.push(match(`a${i}`,1));
    records.push(match(`b${i}`,2,{outcome:{reason:'ring-out',winnerIds:['B'],loserIds:['A'],draw:false}}));
  }
  const stats=matchCounts(batch(records).records,'A');
  assert.equal(stats.valid,20);assert.equal(stats.seeds,2);assert.equal(stats.winRate,.5);
  assert.equal(stats.interval.low,0);assert.equal(stats.interval.high,1);assert.equal(stats.interval.degenerate,false);
});

test('solver failures are invalid and never become losses or enlarge win-rate denominator',()=>{
  const records=batch([match('ok',1),match('bad',2,{status:'error',error:{message:'solver failure'},outcome:{reason:'solver-or-setup-error',winnerIds:[],loserIds:[],draw:false}})]).records;
  const stats=matchCounts(records,'A');
  assert.equal(stats.wins,1);assert.equal(stats.valid,1);assert.equal(stats.invalid,1);assert.equal(stats.losses,0);assert.equal(stats.winRate,1);
});

test('timeout with an invented winner is rejected regardless of final RPM',()=>{
  const records=batch([match('timeout',1,{outcome:{reason:'timeout',winnerIds:['A'],loserIds:['B'],draw:false},final:{bodies:[{rpm:9000},{rpm:10}]}})]).records;
  assert.equal(records[0].valid,false);assert.match(records[0].invalidReason,/超时/);
  assert.equal(matchCounts(records,'A').wins,0);
});

test('simultaneous spin stop is a draw even when both IDs appear as losers',()=>{
  const records=batch([match('both',1,{outcome:{reason:'spin-stop',winnerIds:[],loserIds:['A','B'],draw:true}})]).records;
  const stats=matchCounts(records,'A');assert.equal(stats.draws,1);assert.equal(stats.losses,0);assert.equal(stats.valid,1);
});

test('retry log uses last record per match ID',()=>{
  const data=batch([match('same',1,{status:'error'}),match('same',1)]);
  assert.equal(data.records.length,1);assert.equal(data.duplicateRows,1);assert.equal(data.records[0].valid,true);
});

test('conflicting engine hash is kept as invalid instead of pooled',()=>{
  const data=parseResearchBatch({manifest:{engineCodeHash:'frozen'},records:[match('bad',1,{engineCodeHash:'other'})]});
  assert.equal(data.records[0].valid,false);assert.match(data.records[0].invalidReason,/代码 hash/);
});

test('outcome IDs must belong to the actual match',()=>{
  const data=batch([match('wrong',1,{outcome:{reason:'ring-out',winnerIds:['C'],loserIds:['B'],draw:false}})]);
  assert.equal(data.records[0].valid,false);
});

test('run.json and results.jsonl import is order independent and retains rules',()=>{
  const manifest={planHash:'p',plan:{version:1,name:'actual plan',rules:{timeoutSeconds:20}}};
  const files=[{name:'results.jsonl',text:JSON.stringify(match('one',1))+'\n'},{name:'run.json',text:JSON.stringify(manifest)}];
  const data=parseResearchFiles(files);
  assert.equal(data.records.length,1);assert.equal(data.manifest.plan.rules.timeoutSeconds,20);
  assert.equal(parseResearchFiles(files.reverse()).records[0].matchId,'one');
});

test('summary-only and manifest-only imports give an actionable error',()=>{
  assert.throws(()=>parseResearchFiles([{name:'summary.json',text:'{"matches":4}'}]),/逐局记录/);
  assert.throws(()=>parseResearchFiles([{name:'run.json',text:'{"planHash":"p","plan":{"version":1}}'}]),/同时选择/);
});

test('corrupt JSONL line cannot silently disappear from an imported batch',()=>{
  assert.throws(()=>parseResearchFiles([{name:'results.jsonl',text:JSON.stringify(match('one',1))+'\n{"broken":'}]),/第 2 行/);
});

test('same assembly ID cannot hide changing actual mass or source geometry',()=>{
  const initial={assemblies:[{massKg:.03,centerOfMass:[0,0,.01],inertiaTensor:[[1,0,0],[0,1,0],[0,0,2]],collisionGeometry:[{partId:'ring',sourceHash:'source1'}]},{}]};
  const first=match('one',1,{initial});
  const changed=structuredClone(first);changed.matchId='two';changed.initial.assemblies[0].massKg=.04;
  assert.throws(()=>batch([first,changed]),/实际物性快照不一致/);
  changed.initial.assemblies[0].massKg=.03;changed.initial.assemblies[0].collisionGeometry[0].sourceHash='source2';
  assert.throws(()=>batch([first,changed]),/实际物性快照不一致/);
});

test('conditions distinguish resource rules, air drag, integration, contact and directions',()=>{
  const record=batch([match('one',1)]).records[0];const base=conditionKey(record);
  for(const scenario of [{...record.scenario,resourceMode:'same-spin-energy'},{...record.scenario,directions:[1,-1]},{...record.scenario,arena:{surface:'flat',friction:.2}},{...record.scenario,simulationPrecision:{preset:'research'}},{...record.scenario,collisionGeometry:{method:'coacd',threshold:.1}}])assert.notEqual(conditionKey({...record,scenario}),base);
  assert.notEqual(conditionKey(record,{manifest:{plan:{airDrag:{enabled:true}}}}),conditionKey(record,{manifest:{plan:{airDrag:{enabled:false}}}}));
  assert.notEqual(conditionKey(record,{manifest:{plan:{rules:{timeoutSeconds:20}}}}),conditionKey(record,{manifest:{plan:{rules:{timeoutSeconds:30}}}}));
});

test('RK4 and multiCCD choices remain separate conditions without relabeling old batches',()=>{
  const old=match('old',1);
  assert.equal(conditionLabel(old),'同 RPM · 同向 · 整体凸包 · preview · 平面');
  const fine={...old,scenario:{...old.scenario,simulationPrecision:{preset:'study',integrator:'RK4',multiCCD:false,nativeCCD:true}}};
  const implicit={...fine,scenario:{...fine.scenario,simulationPrecision:{...fine.scenario.simulationPrecision,integrator:'implicitfast'}}};
  const multi={...fine,scenario:{...fine.scenario,simulationPrecision:{...fine.scenario.simulationPrecision,multiCCD:true}}};
  const native={...fine,scenario:{...fine.scenario,simulationPrecision:{...fine.scenario.simulationPrecision,nativeCCD:false}}};
  assert.equal(new Set([old,fine,implicit,multi,native].map(row=>conditionKey(row))).size,5);
  assert.match(conditionLabel(fine),/study \/ RK4 \/ 多点凸体接触关/);
  assert.match(conditionLabel(multi),/多点凸体接触开/);
  assert.match(conditionLabel(native),/原生检测关/);
});

test('canonical objects ignore JSON property ordering',()=>{
  assert.equal(canonical({b:2,a:{y:2,x:1}}),canonical({a:{x:1,y:2},b:2}));
});

test('unmeasured opponents have no fabricated rate or interval',()=>{
  const stats=matchCounts(batch([match('one',1)]).records,'A','C');
  assert.equal(stats.valid,0);assert.equal(stats.winRate,null);assert.equal(stats.scoreRate,null);assert.equal(stats.interval,null);
});

test('primary score gives draws half a point and its seed interval differs from win-rate interval',()=>{
  const records=batch([match('win',1),match('draw',2,{outcome:{reason:'timeout',winnerIds:[],loserIds:[],draw:true}})]).records;
  const stats=matchCounts(records,'A');
  assert.equal(stats.winRate,.5);assert.equal(stats.scoreRate,.75);
  assert.equal(stats.interval.low,.5);assert.equal(stats.interval.high,1);
  const other=matchCounts(records,'B');
  assert.equal(other.scoreRate,.25);assert.equal(other.winRate,0);
});

test('actual native arena including resolved air drag separates otherwise identical declared conditions',()=>{
  const first=batch([match('one',1,{initial:{arena:{surface:'flat',friction:.1,airDrag:{axialLinear:.03}}}})]).records[0];
  const changed=structuredClone(first);changed.matchId='two';changed.initial.arena.airDrag.axialLinear=.2;
  assert.notEqual(conditionKey(first),conditionKey(changed));
  changed.initial.arena=undefined;
  assert.notEqual(conditionKey(first),conditionKey(changed),'missing actual conditions cannot be treated as a verified identical arena');
});

test('retry deduplication rejects changed scenario identity or conflicting code identity',()=>{
  const first=match('same',1);
  for(const changed of [match('same',2),{...match('same',1),scenario:{...first.scenario,assemblyIds:['A','C']}},
    {...match('same',1),scenario:{...first.scenario,arena:{surface:'flat',friction:.8}}}])assert.throws(()=>batch([first,changed]),/实验身份/);
  assert.throws(()=>batch([{...first,engineCodeHash:'one'},{...first,engineCodeHash:'two'}]),/实验身份/);
});

test('two participants sharing one assembly ID cannot produce valid pairwise statistics',()=>{
  const invalid=batch([match('self',1,{scenario:{...match('self',1).scenario,assemblyIds:['A','A']},outcome:{reason:'timeout',winnerIds:[],loserIds:[],draw:true}})]).records[0];
  assert.equal(invalid.valid,false);assert.match(invalid.invalidReason,/ID 必须不同/);
  assert.equal(matchCounts([invalid],'A').valid,0);
});

test('partial physical snapshots do not claim complete two-assembly provenance',()=>{
  const row=batch([match('partial',1,{initial:{assemblies:[{massKg:.03}]}})]).records[0];
  assert.equal(hasCompletePhysicalSnapshot(row),false);
  assert.equal(hasCompletePhysicalSnapshot({...row,initial:{assemblies:[{},{}]}}),false);
  assert.equal(hasCompletePhysicalSnapshot({...row,initial:undefined}),false);
});

test('seed bootstrap is independent of imported row ordering and keeps same-seed opponents together',()=>{
  const records=[];
  for(let seed=1;seed<=8;seed++){
    const draw={reason:'timeout',winnerIds:[],loserIds:[],draw:true};
    records.push(match(`B-${seed}`,seed,{outcome:seed<=3?draw:{reason:'ring-out',winnerIds:['A'],loserIds:['B'],draw:false}}));
    records.push(match(`C-${seed}`,seed,{scenario:{...match('x',seed).scenario,assemblyIds:['A','C']},outcome:seed<=3?draw:{reason:'ring-out',winnerIds:['A'],loserIds:['C'],draw:false}}));
  }
  const ordered=matchCounts(batch(records).records,'A');
  const reversed=matchCounts(batch([...records].reverse()).records,'A');
  assert.deepEqual(ordered,reversed);
  assert.equal(ordered.seeds,8);
  const pair=matchCounts(batch(records).records,'A','B');
  assert.deepEqual(ordered.interval,pair.interval,'duplicating perfectly correlated opponents must not create extra independent seed information');
});

test('explicit per-assembly policies have distinct readable labels and remain separate conditions',()=>{
  const model = budget => ({collisionByAssembly:{A:{method:'cad-loft',maxPieces:128},B:{method:'coacd',maxPieces:budget}}});
  const first=match('mapped64',1);first.scenario.collisionGeometry=model(64);first.scenario.simulationPrecision={preset:'study'};
  const second=structuredClone(first);second.matchId='mapped128';second.scenario.collisionGeometry=model(128);
  assert.notEqual(conditionKey(first),conditionKey(second));
  assert.match(conditionLabel(first),/A CAD 外缘细分≤128块/);
  assert.match(conditionLabel(first),/B 凸分解≤64块/);
  assert.match(conditionLabel(second),/B 凸分解≤128块/);
  assert.doesNotMatch(conditionLabel(first),/未标明碰撞/);
  assert.match(conditionLabel(match('old',1)),/整体凸包.*preview/);
});

test('one declared policy cannot conceal a changed actual collider hash or partition geometry',()=>{
  const first=match('first',1,{initial:{assemblies:[{collisionGeometry:[{partId:'ring-a',role:'ring',method:'cad-loft',sourceHash:'source-a',geometryHash:'shape-one',pieces:128,partitions:[{method:'coacd',geometryHash:'center-one'}]}]},{}]}});
  const changed=structuredClone(first);changed.matchId='changed';changed.initial.assemblies[0].collisionGeometry[0].geometryHash='shape-two';
  assert.throws(()=>batch([first,changed]),/实际碰撞几何不一致/);
  changed.initial.assemblies[0].collisionGeometry[0].geometryHash='shape-one';changed.initial.assemblies[0].collisionGeometry[0].partitions[0].geometryHash='center-two';
  assert.throws(()=>batch([first,changed]),/实际碰撞几何不一致/);
});

test('different declared budgets may change accepted hulls while cache timings do not create false physical conflicts',()=>{
  const first=match('first',1,{initial:{assemblies:[{collisionGeometry:[{partId:'ring-a',role:'ring',sourceHash:'source-a',method:'coacd',geometryHash:'shape-64',pieces:64,cacheHit:false,decomposeSeconds:10}]},{}]}});
  first.scenario.collisionGeometry={collisionByAssembly:{A:{method:'coacd',maxPieces:64},B:{method:'convex'}}};
  const second=structuredClone(first);second.matchId='second';second.scenario.collisionGeometry.collisionByAssembly.A.maxPieces=128;
  Object.assign(second.initial.assemblies[0].collisionGeometry[0],{geometryHash:'shape-128',pieces:128});
  const cached=structuredClone(first);cached.matchId='cached';Object.assign(cached.initial.assemblies[0].collisionGeometry[0],{cacheHit:'memory',decomposeSeconds:0});
  assert.equal(batch([first,second,cached]).records.length,3);
});
