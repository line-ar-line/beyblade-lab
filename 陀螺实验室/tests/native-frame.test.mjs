import assert from 'node:assert/strict';
import test from 'node:test';
import { nativeSnapshot } from '../src/lib/native-frame.ts';

const frame = body => ({type:'frame',requestId:3,time:.5,running:true,energy:2,collisions:1,bodies:[{
  position:[.1,.2,.03],quaternion:[1,0,0,0],linearVelocity:[0,0,0],angularVelocity:[0,0,100],...body,
}]});

test('native wxyz orientation becomes xyzw while retaining the assembly datum position',()=>{
  const s=Math.SQRT1_2;
  const body=nativeSnapshot(frame({quaternion:[s,0,s,0],angularVelocity:[100,0,0]})).bodies[0];
  assert.ok(body.quaternion.every((v,i)=>Math.abs(v-[0,s,0,s][i])<1e-14));
  assert.deepEqual(body.position,[.1,.2,.03]);
  assert.ok(Math.abs(body.omega-100)<1e-10);
  assert.ok(Math.abs(body.tilt-90)<1e-10);
});

test('transverse angular velocity is not counted as axial RPM and native contact status is preserved',()=>{
  const body=nativeSnapshot(frame({quaternion:[2,0,0,0],angularVelocity:[20,30,100],toppled:true,contactState:'upper-body'})).bodies[0];
  assert.equal(body.omega,100);
  assert.deepEqual(body.quaternion,[0,0,0,1]);
  assert.equal(body.toppled,true);
  assert.equal(body.contactState,'upper-body');
});

test('invalid native poses are rejected before reaching the renderer',()=>{
  assert.throws(()=>nativeSnapshot(frame({quaternion:[0,0,0,0]})),/旋转/);
  assert.throws(()=>nativeSnapshot(frame({position:[NaN,0,0]})),/姿态/);
  assert.throws(()=>nativeSnapshot(frame({angularVelocity:[0,0]})),/姿态/);
});

test('single-top result and ring-out state survive transport without sharing the loser array',()=>{
  const packet=frame({outOfBounds:true,active:false});
  packet.running=false;
  packet.result={reason:'ring-out',time:.5,loserIndices:[0],message:'陀螺 A 出场，模拟已结束。'};
  packet.stats={engine:'MuJoCo',dt:1/12000,steps:3,ringOutRule:'wall-hull-slice-over-rim-v1'};
  const snapshot=nativeSnapshot(packet);
  assert.equal(snapshot.bodies.length,1);
  assert.equal(snapshot.bodies[0].outOfBounds,true);
  assert.equal(snapshot.bodies[0].active,false);
  assert.deepEqual(snapshot.result,packet.result);
  assert.equal(snapshot.stats.ringOutRule,'wall-hull-slice-over-rim-v1');
  snapshot.result.loserIndices.push(1);
  assert.deepEqual(packet.result.loserIndices,[0]);
});
