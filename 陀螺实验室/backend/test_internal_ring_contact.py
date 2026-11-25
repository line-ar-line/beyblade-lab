"""Contact-policy boundaries and process-global callback lifecycle regressions."""
import concurrent.futures
import gc
import hashlib
import itertools
import json
from pathlib import Path
import threading
import tempfile
import unittest
from unittest.mock import patch
import weakref

import mujoco
import numpy as np
from aiohttp.test_utils import TestClient,TestServer
from scipy.spatial import ConvexHull

from .engine import NativeBattle
from .geometry import AssemblyLibrary
from .internal_ring_contact import NativeUnionContactOracle, parse_request
from .server import create_app

def box(a,b,body):
    vertices=np.array(list(itertools.product([a,b],[-1,1],[-1,1])),float)
    return {'body':body,'vertices':vertices,'equations':ConvexHull(vertices).equations,
            'minimum':vertices.min(axis=0),'maximum':vertices.max(axis=0)}


def synthetic_library(root):
    """Temporary analytic disks for callback tests; never published as CAD parts.

    Each source polygon disk equals its center disk plus sampled outer sectors.
    This isolates the process-global callback lifecycle from withdrawn designs.
    """
    root=Path(root);(root/'meshes').mkdir()
    angles=np.linspace(0,2*np.pi,49)
    def disk(radius):
        vertices=np.array([[radius*np.cos(a),radius*np.sin(a),z] for z in [-2,2] for a in angles[:-1]])
        hull=ConvexHull(vertices);faces=hull.simplices.copy()
        triangles=vertices[faces]
        inward=np.einsum('ij,ij->i',np.cross(triangles[:,1]-triangles[:,0],triangles[:,2]-triangles[:,0]),hull.equations[:,:3])<0
        faces[inward]=faces[inward][:,[0,2,1]]
        return {'positions':vertices.reshape(-1).tolist(),'indices':faces.reshape(-1).tolist()}
    def write(name,data):
        raw=json.dumps(data,sort_keys=True).encode();(root/'meshes'/name).write_bytes(raw)
        return {'meshPath':f'/meshes/{name}','sha256':hashlib.sha256(raw).hexdigest()}
    center=write('fixture-center.json',disk(24))
    validation=write('fixture-validation.json',{'allPassed':True,'syntheticFixture':True,'basis':'same polygon source decomposed into center and outer sectors'})
    parts=[]
    for suffix,radius in [('a',36),('b',35)]:
        mesh=write(f'fixture-{suffix}.json',disk(radius));volume=4*.5*48*radius**2*np.sin(2*np.pi/48)
        profile={'units':'mm','innerRadiusMm':24,'anglesDegrees':np.rad2deg(angles).tolist(),
                 'sections':[{'zMm':z,'outerRadiusMm':[radius]*49} for z in [-2,2]],
                 'centerMesh':center,'validationPath':validation['meshPath'],'validationSha256':validation['sha256']}
        parts.append({'id':f'fixture-ring-{suffix}','name':'合成圆盘回调测试件','role':'ring','meshUrl':mesh['meshPath'],
                      'volumeMm3':volume,'centerOfMass':[0,0,0],'inertiaZMm5':volume*radius**2/2,
                      'inertiaTensorMm5':np.diag([volume*(3*radius**2+16)/12]*2+[volume*radius**2/2]).tolist(),
                      'defaultTransform':{'position':[0,0,0],'rotation':[0,0,0]},'nativeOuterLoftProfile':profile})
    (root/'catalog.json').write_text(json.dumps({'parts':parts}))
    return root


def fixture_config(part='fixture-ring-a'):
    return {'name':part,'density':1.24,'selections':{'ring':part},'transforms':{}}


class OracleBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.oracle=NativeUnionContactOracle({1:box(-1,0,1),2:box(-.1,1,1),3:box(-1,0,2),4:box(-.1,1,2)})
        self.x=np.zeros((3,3));self.R=np.tile(np.eye(3).reshape(1,9),(3,1))

    def test_internal_plane_rejected_but_true_outer_plane_and_unknown_feature_retained(self):
        internal=self.oracle._side(1,[0,0,0],[1,0,0],self.x,self.R,1e-6)
        exterior=self.oracle._side(2,[.001,0,0],[1,0,0],self.x,self.R,1e-6)
        unknown=self.oracle._side(1,[0,.001,0],np.array([1,1,0])/np.sqrt(2),self.x,self.R,1e-6)
        self.assertTrue(internal[0]);self.assertFalse(exterior[0]);self.assertFalse(unknown[0])
        self.assertEqual(unknown[1]['status'],'unknown-witness-or-feature-alignment')

    def test_strict_inside_does_not_delete_boundary_or_unexited_own_hull(self):
        # At y=1 mm the adjacent block is only tangent, not strict interior.
        tangent=self.oracle._side(1,[0,.001,0],[1,0,0],self.x,self.R,1e-6)
        unexited=self.oracle._side(1,[-.0000015,0,0],[1,0,0],self.x,self.R,1e-6)
        self.assertFalse(tangent[0]);self.assertFalse(unexited[0])

    def test_api_is_opt_in_and_threshold_is_fixed(self):
        self.assertFalse(parse_request(None));self.assertFalse(parse_request({'enabled':False}))
        self.assertTrue(parse_request({'enabled':True,'probeDistanceM':1e-6}))
        for value in [True,{'enabled':'true'},{'enabled':True,'probeDistanceM':1e-5},{'enabled':True,'tolerance':1}]:
            with self.assertRaises(ValueError):parse_request(value)


class LifecycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory=tempfile.TemporaryDirectory();cls.root=synthetic_library(cls.directory.name)
        library=AssemblyLibrary(cls.root,collision_options={'method':'cad-loft','quality':'study','maxPieces':128,'roles':['ring']})
        cls.specs=[library.assemble(fixture_config(part)) for part in ['fixture-ring-a','fixture-ring-b']]

    @classmethod
    def tearDownClass(cls):cls.directory.cleanup()

    def setUp(self):
        self.assertIsNone(mujoco.get_mjcb_control());self.battles=[]

    def tearDown(self):
        for battle in self.battles:battle.close()
        self.assertIsNone(mujoco.get_mjcb_control())

    def battle(self,enabled=True,one=False,floor=False,walls=False):
        launches=[{'rpm':6000,'direction':1,'speed':.6,'angle':0 if i==0 else 180,'x':x,'y':0,'tilt':0,'nutation':0,'phase':37} for i,x in enumerate([-.055,.055])]
        settings={'surface':'flat','radius':.33 if floor else 2,'friction':0,'collisionFriction':0,'torsionalFriction':0,'rollingFriction':0,'spinDrag':0,'restitution':.6}
        s=NativeBattle(self.specs[:1] if one else self.specs,launches[:1] if one else launches,settings,floor=floor,walls=walls,gravity=[0,0,0],adjudicate=False,precision={'preset':'study','maxAngleStepDegrees':.25,'baseTimestep':1/48000,'minContactScaleMm':.3},internal_ring_contact_filter={'enabled':enabled})
        self.battles.append(s);return s

    def test_default_disabled_and_unsupported_ring_rejected_without_callback(self):
        s=self.battle(False)
        self.assertFalse(s.snapshot()['stats']['internalRingContactFilter']['active'])
        self.assertIsNone(mujoco.get_mjcb_control())
        spec=self.specs[0];rows=spec.collision_info
        try:
            spec.collision_info=[{**row,'method':'convex'} if row['role']=='ring' else row for row in rows]
            with self.assertRaisesRegex(ValueError,'CAD-loft'):self.battle(True)
        finally:spec.collision_info=rows
        self.assertIsNone(mujoco.get_mjcb_control())

    def test_two_battles_interleave_and_close_without_cross_routing(self):
        a,b=self.battle(),self.battle()
        for _ in range(5):a.advance(.0002);b.advance(.0002)
        np.testing.assert_array_equal(a.data.qpos,b.data.qpos)
        np.testing.assert_array_equal(a.data.qvel,b.data.qvel)
        self.assertEqual(a._internal_ring_filter.callback_calls,b._internal_ring_filter.callback_calls)
        a.close();self.assertFalse(a.snapshot()['stats']['internalRingContactFilter']['active'])
        self.assertTrue(b.snapshot()['stats']['internalRingContactFilter']['active'])
        b.advance(.0002);b.close();self.assertIsNone(mujoco.get_mjcb_control())
        with self.assertRaisesRegex(RuntimeError,'已关闭'):a.advance(.001)

    def test_two_native_battles_execute_concurrently_and_unknown_data_is_untouched(self):
        model=mujoco.MjModel.from_xml_string('<mujoco><worldbody><body><freejoint/><geom type="sphere" size=".01"/></body></worldbody></mujoco>')
        data=mujoco.MjData(model)
        a,b=self.battle(),self.battle();barrier=threading.Barrier(2)
        def work(s):barrier.wait();s.advance(.002)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            jobs=[pool.submit(work,s) for s in [a,b]]
            for job in jobs:job.result(timeout=30)
        np.testing.assert_array_equal(a.data.qpos,b.data.qpos)
        np.testing.assert_array_equal(a.data.qvel,b.data.qvel)
        count=a._internal_ring_filter.callback_calls
        mujoco.mj_forward(model,data)
        self.assertEqual(count,a._internal_ring_filter.callback_calls)

    def test_external_callback_conflict_and_replacement_are_explicit_and_preserved(self):
        def external(model,data):pass
        mujoco.set_mjcb_control(external)
        try:
            with self.assertRaisesRegex(RuntimeError,'外部回调'):self.battle()
            self.assertIs(mujoco.get_mjcb_control(),external)
        finally:mujoco.set_mjcb_control(None)

    def test_external_replacement_during_native_batch_invalidates_before_publication(self):
        s=self.battle();original=mujoco.mj_step
        def external(model,data):pass
        def replaced(*args,**kwargs):
            result=original(*args,**kwargs);mujoco.set_mjcb_control(external);return result
        try:
            with patch.object(mujoco,'mj_step',side_effect=replaced):
                with self.assertRaisesRegex(RuntimeError,'本批次结果作废'):s.advance(.00001)
            self.assertTrue(s._closed);self.assertEqual(s.steps,0)
            self.assertIs(mujoco.get_mjcb_control(),external)
        finally:mujoco.set_mjcb_control(None)
        s=self.battle();mujoco.set_mjcb_control(external)
        try:
            with self.assertRaisesRegex(RuntimeError,'本批次结果作废'):s.advance(.001)
            self.assertTrue(s._closed);self.assertIs(mujoco.get_mjcb_control(),external)
        finally:mujoco.set_mjcb_control(None)

    def test_native_exception_closes_route_and_gc_does_not_keep_battle_alive(self):
        s=self.battle()
        with patch.object(s,'_advance',side_effect=RuntimeError('injected native failure')):
            with self.assertRaisesRegex(RuntimeError,'injected'):s.advance(.001)
        self.assertFalse(s._internal_ring_filter.active());self.assertIsNone(mujoco.get_mjcb_control())
        s=self.battle();battle_ref=weakref.ref(s);filter_ref=weakref.ref(s._internal_ring_filter)
        self.battles.remove(s);del s;gc.collect()
        self.assertIsNone(battle_ref());self.assertIsNone(filter_ref());self.assertIsNone(mujoco.get_mjcb_control())

    def test_callback_exception_is_sticky_and_raised_only_after_native_returns(self):
        s=self.battle()
        with patch.object(s._internal_ring_filter.oracle,'classify',side_effect=AssertionError('injected oracle failure')):
            with self.assertRaisesRegex(RuntimeError,'回调失败.*injected oracle failure'):
                s.advance(.036)
        self.assertTrue(s._closed);self.assertTrue(s.snapshot()['stats']['internalRingContactFilter']['invalid'])
        self.assertIsNone(mujoco.get_mjcb_control())

    def test_custom_ring_cannot_borrow_public_cad_loft_validation(self):
        catalog=json.loads((self.root/'catalog.json').read_text())
        part=next(row for row in catalog['parts'] if row['id']=='fixture-ring-a')
        definition={**part,'id':'custom-borrowed-ring'}
        mesh=json.loads((self.root/part['meshUrl'].lstrip('/')).read_text());mesh['positions'][0]+=1
        payload={'customParts':[{'definition':definition,'mesh':mesh}],
                 'assemblies':[fixture_config(definition['id'])],
                 'collisionGeometry':{'method':'cad-loft','quality':'study','maxPieces':128,'roles':['ring']},
                 'simulationPrecision':{'preset':'study'},'internalRingContactFilter':{'enabled':True}}
        with self.assertRaisesRegex(ValueError,'CAD-loft'):
            NativeBattle.from_payload(payload,self.root)
        self.assertIsNone(mujoco.get_mjcb_control())

    def test_floor_wall_and_nonring_contacts_are_never_classified_or_deleted(self):
        a,b=self.battle(True,True,True,True),self.battle(False,True,True,True)
        for s in [a,b]:
            s.data.qpos[0]=.31
            s.data.qpos[2]-=.00006
        with patch.object(a._internal_ring_filter.oracle,'classify',side_effect=AssertionError('non-ring classified')):
            mujoco.mj_forward(a.model,a.data);mujoco.mj_forward(b.model,b.data)
        self.assertGreater(a.data.ncon,0);self.assertEqual(a.data.ncon,b.data.ncon)
        world_names=set()
        for ca,cb in zip(a.data.contact[:a.data.ncon],b.data.contact[:b.data.ncon]):
            np.testing.assert_array_equal(ca.pos,cb.pos);np.testing.assert_array_equal(ca.frame,cb.frame);self.assertEqual(ca.dist,cb.dist)
            for g in ca.geom:
                if a.model.geom_bodyid[g]==0:world_names.add(mujoco.mj_id2name(a.model,mujoco.mjtObj.mjOBJ_GEOM,int(g)))
        self.assertIn('flat_floor',world_names);self.assertTrue(any(name.startswith('wall_') for name in world_names))
        self.assertEqual(a._internal_ring_filter.classified,0);self.assertEqual(a._internal_ring_filter.culled,0)


class FilterProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory=tempfile.TemporaryDirectory();self.root=synthetic_library(self.directory.name)

    async def asyncTearDown(self):self.directory.cleanup()

    async def test_health_and_ready_echo_actual_opt_in_and_reset_releases_old_route(self):
        self.assertIsNone(mujoco.get_mjcb_control())
        config=fixture_config()
        async with TestClient(TestServer(create_app(self.root))) as client:
            self.assertTrue((await (await client.get('/health')).json())['capabilities']['internalRingContactFilter'])
            ws=await client.ws_connect('/ws')
            payload={'command':'reset','requestId':51,'assemblies':[config],'simulationPrecision':{'preset':'study'},'collisionGeometry':{'method':'cad-loft','quality':'study','maxPieces':128,'roles':['ring']},'internalRingContactFilter':{'enabled':True,'probeDistanceM':1e-6}}
            await ws.send_json(payload);ready=await ws.receive_json(timeout=10)
            self.assertEqual(ready['type'],'ready');actual=ready['stats']['internalRingContactFilter']
            self.assertTrue(actual['enabled']);self.assertTrue(actual['active']);self.assertEqual(actual['callbackCalls'],0)
            for key in ['policyHash','implementationHash','unionDescriptorHash']:self.assertRegex(actual[key],r'^[0-9a-f]{64}$')
            payload['requestId']=52;payload.pop('internalRingContactFilter')
            await ws.send_json(payload);ready=await ws.receive_json(timeout=10)
            self.assertEqual(ready['type'],'ready');self.assertFalse(ready['stats']['internalRingContactFilter']['enabled'])
            self.assertIsNone(mujoco.get_mjcb_control());await ws.close()
        self.assertIsNone(mujoco.get_mjcb_control())


if __name__=='__main__':unittest.main()
