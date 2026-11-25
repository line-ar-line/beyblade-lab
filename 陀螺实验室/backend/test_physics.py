from __future__ import annotations

import asyncio
import json
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from aiohttp.test_utils import TestClient, TestServer
import mujoco
import numpy as np

from .engine import BASE_TIMESTEP, MAX_ANGLE_STEP, NativeBattle
from .geometry import AssemblyLibrary, RigidSpec
from .server import Session, create_app


def arena(**changes):
    return {'radius':.22, 'bowlDepth':0, 'friction':.35, 'restitution':.25, 'spinDrag':0, **changes}


def launch(**changes):
    return {'rpm':4000, 'direction':1, 'speed':0, 'angle':0, 'x':0, 'y':0, 'tilt':0, 'tiltAzimuth':0, 'nutation':0, **changes}


def top(name='test'):
    angles = np.linspace(0, math.tau, 64, endpoint=False)
    support = [[0, 0, 0], [0, 0, .004], [.002, 0, .002], [-.002, 0, .002], [0, .002, .002], [0, -.002, .002]]
    support += [[.03 * math.cos(a), .03 * math.sin(a), z] for a in angles for z in [.016, .024]]
    return RigidSpec(name, .035, np.array([0., 0., .018]), np.diag([4.5e-6, 4.5e-6, 8e-6]),
                     [{'type': 'sphere', 'pos': [0, 0, .002], 'size': [.002], 'name':'tip'}, {'type': 'cylinder', 'pos': [0, 0, .020], 'size': [.03, .004], 'name':'ring'}], np.asarray(support))


def sphere(radius=.005,mass=.02):
    return RigidSpec('ball',mass,np.zeros(3),np.eye(3)*.4*mass*radius**2,
                     [{'type':'sphere','size':[radius],'name':'tip'}],np.array([[radius,0,0],[-radius,0,0],[0,radius,0],[0,-radius,0],[0,0,radius],[0,0,-radius]]))


def momentum(engine):
    result = np.zeros(3)
    for spec, body in zip(engine.specs, engine.body_ids):
        velocity = np.zeros(6)
        mujoco.mj_objectVelocity(engine.model, engine.data, mujoco.mjtObj.mjOBJ_BODY, body, velocity, 0)
        r = engine.data.xmat[body].reshape(3, 3)
        result += r @ spec.inertia @ r.T @ velocity[:3]
    return result


class RigidPhysicsTests(unittest.TestCase):
    def test_study_rk4_preserves_torque_free_transverse_gyroscopic_mode(self):
        rigid=top();rigid.com=np.zeros(3);rigid.inertia=np.diag([7e-6,7e-6,12e-6])
        simulation=NativeBattle([rigid],[launch(rpm=6000,nutation=5)],arena(),gravity=[0,0,0],floor=False,walls=False,precision={'preset':'study'})
        initial=simulation.snapshot();initial_h=momentum(simulation)
        final=simulation.advance(1)
        self.assertAlmostEqual(float(np.linalg.norm(simulation.data.qvel[3:5])),5,delta=1e-5)
        self.assertEqual(final['stats']['simulationPrecision']['integrator'],'RK4')
        self.assertLess(np.linalg.norm(momentum(simulation)-initial_h)/np.linalg.norm(initial_h),1e-5)
        self.assertAlmostEqual(final['energy']/initial['energy'],1,delta=1e-7)

    def test_study_rk4_air_drag_matches_linear_and_quadratic_analytic_decay(self):
        rigid=top();rigid.com=np.zeros(3);rigid.inertia=np.diag([7e-6,7e-6,12e-6])
        a,b=.04,.0002
        settings=arena(airDrag={'axialLinear':a,'axialQuadratic':b,'transverseLinear':0,'transverseQuadratic':0})
        simulation=NativeBattle([rigid],[launch(rpm=6000)],settings,gravity=[0,0,0],floor=False,walls=False,precision={'preset':'study'})
        initial=simulation.snapshot();w0=initial['bodies'][0]['omega']
        final=simulation.advance(5);decay=math.exp(-a*final['time'])
        exact=w0*decay/(1+b*w0/a*(1-decay))
        self.assertAlmostEqual(final['bodies'][0]['omega']/exact,1,delta=5e-6)
        self.assertLess(final['energy'],initial['energy'])

    def test_snapshot_current_pose_energy_matches_eccentric_full_tensor_analytic_value(self):
        from scipy.spatial.transform import Rotation
        rigid=top()
        rigid.com=np.array([.004,-.002,.018])
        rigid.inertia=np.array([[4.5e-6,.3e-6,.2e-6],[.3e-6,5e-6,-.15e-6],[.2e-6,-.15e-6,8e-6]])
        simulation=NativeBattle([rigid],[launch()],arena(),floor=False,walls=False)
        reference_rotation=Rotation.from_euler('xyz',[47,-21,73],degrees=True)
        xyzw=reference_rotation.as_quat()
        origin=np.array([.12,-.04,.23]);linear=np.array([.6,-.3,.2]);omega=np.array([13.,-27.,431.])
        simulation.data.qpos[:]=[*origin,xyzw[3],*xyzw[:3]]
        simulation.data.qvel[:]=[*linear,*omega]
        qpos=simulation.data.qpos.copy();qvel=simulation.data.qvel.copy();mass_matrix=simulation.data.M.copy()
        rotated_com=reference_rotation.apply(rigid.com)
        com_velocity=linear+np.cross(reference_rotation.apply(omega),rotated_com)
        exact=.5*omega@rigid.inertia@omega+.5*rigid.mass*np.dot(com_velocity,com_velocity)+rigid.mass*9.81*(origin[2]+rotated_com[2])
        actual=simulation.snapshot()['energy']
        self.assertAlmostEqual(actual,exact,places=12)
        np.testing.assert_array_equal(simulation.data.qpos,qpos)
        np.testing.assert_array_equal(simulation.data.qvel,qvel)
        np.testing.assert_array_equal(simulation.data.M,mass_matrix)

    def test_extra_snapshot_observations_do_not_change_integrated_state(self):
        simulations=[NativeBattle([top()],[launch(tilt=17,nutation=3,rpm=5200,speed=.4)],arena(),precision={'preset':'study'}) for _ in range(2)]
        for _ in range(4):
            for _ in range(5):simulations[1].snapshot()
            for simulation in simulations:simulation.advance(.01)
        np.testing.assert_array_equal(simulations[0].data.qpos,simulations[1].data.qpos)
        np.testing.assert_array_equal(simulations[0].data.qvel,simulations[1].data.qvel)

    def test_free_principal_axis_remains_fixed_and_preserves_energy(self):
        simulation = NativeBattle([top()], [launch(tilt=32, tiltAzimuth=41, rpm=4800)], arena(), gravity=[0, 0, 0], floor=False, walls=False)
        initial = simulation.snapshot()
        initial_axis = simulation.data.xmat[simulation.body_ids[0]].reshape(3, 3)[:, 2].copy()
        final = simulation.advance(.4)
        final_axis = simulation.data.xmat[simulation.body_ids[0]].reshape(3, 3)[:, 2]
        self.assertGreater(float(np.dot(initial_axis, final_axis)), 1 - 1e-10)
        self.assertAlmostEqual(final['energy'] / initial['energy'], 1, delta=1e-7)
        self.assertEqual(simulation.model.nv, 6)
        self.assertEqual(simulation.model.nq, 7)

    def test_full_tensor_torque_free_rotation_conserves_world_angular_momentum(self):
        rigid = top()
        rigid.inertia = np.array([[4.5e-6, .3e-6, .2e-6], [.3e-6, 5e-6, -.15e-6], [.2e-6, -.15e-6, 8e-6]])
        simulation = NativeBattle([rigid], [launch(tilt=24, nutation=8, rpm=3000)], arena(), gravity=[0, 0, 0], floor=False, walls=False)
        initial_h = momentum(simulation)
        initial_energy = simulation.snapshot()['energy']
        simulation.advance(.25)
        self.assertLess(np.linalg.norm(momentum(simulation) - initial_h) / np.linalg.norm(initial_h), .006)
        self.assertAlmostEqual(simulation.snapshot()['energy'] / initial_energy, 1, delta=.006)

    def test_tilted_spinning_contact_precesses_under_gravity(self):
        simulation = NativeBattle([top()], [launch(tilt=15, rpm=4800)], arena(), walls=False)
        initial = simulation.data.xmat[simulation.body_ids[0]].reshape(3, 3)[:, 2].copy()
        final = simulation.advance(.5)
        axis = simulation.data.xmat[simulation.body_ids[0]].reshape(3, 3)[:, 2]
        heading_change = math.atan2(axis[1], axis[0]) - math.atan2(initial[1], initial[0])
        self.assertGreater(abs(heading_change), math.radians(5), 'gravity/contact must change shaft azimuth')
        self.assertLess(final['bodies'][0]['tilt'], 45, 'spin should keep the contacting top approximately upright')
        self.assertGreater(abs(final['bodies'][0]['rpm']), 3500)

    def test_low_spin_body_physically_falls_and_lands_on_its_ring(self):
        simulation = NativeBattle([top()], [launch(rpm=0, tilt=15)], arena(), walls=False)
        final = simulation.advance(1.5)
        body = final['bodies'][0]
        self.assertGreater(body['tilt'], 25, 'a low-spin inclined top must tip far enough for its ring to land')
        self.assertTrue(body['toppled'])
        self.assertEqual(body['contactState'], 'upper-body')
        self.assertGreater(simulation.data.ncon, 0)
        self.assertGreater(body['position'][2], -.005)
        self.assertLess(np.linalg.norm(body['linearVelocity']), .15)

    def test_three_dimensional_collision_remains_finite_and_exchanges_momentum(self):
        simulation = NativeBattle([top('A'), top('B')], [launch(x=-.065, speed=.6, tilt=8, nutation=1), launch(x=.065, speed=.6, angle=180, tilt=11, direction=-1)], arena(), walls=False)
        initial = simulation.snapshot()['energy']
        max_energy = initial
        for _ in range(45):
            state = simulation.advance(1 / 30)
            max_energy = max(max_energy, state['energy'])
            for body in state['bodies']:
                self.assertTrue(np.isfinite(body['position'] + body['quaternion'] + body['angularVelocity']).all())
                self.assertAlmostEqual(np.linalg.norm(body['quaternion']), 1, delta=1e-9)
                self.assertGreater(body['position'][2], -.04)
        self.assertGreater(state['collisions'], 0)
        self.assertLess(max_energy, initial * 1.15)
        self.assertLess(state['energy'], initial)

    def test_native_air_drag_dissipates_energy_without_ground(self):
        settings = arena()
        settings['spinDrag'] = .8
        simulation = NativeBattle([top()], [launch()], settings, gravity=[0, 0, 0], floor=False, walls=False)
        initial = simulation.snapshot()['energy']
        final = simulation.advance(.5)
        self.assertLess(final['energy'], initial * .6)
        self.assertGreater(final['energy'], 0)

    def test_max_launch_rpm_uses_at_most_six_degrees_per_native_step(self):
        simulation = NativeBattle([top()], [launch(rpm=30000)], arena(), gravity=[0, 0, 0], floor=False, walls=False)
        state = simulation.advance(.02)
        self.assertLessEqual(state['stats']['dt'] * abs(state['bodies'][0]['omega']), MAX_ANGLE_STEP * (1 + 1e-10))
        self.assertLessEqual(state['stats']['dt'], BASE_TIMESTEP)

    def test_launch_is_radially_clamped_using_the_rotated_body_envelope(self):
        simulation = NativeBattle([top()], [launch(x=.105, y=.08, tilt=20)], arena(radius=.095, restitution=1))
        state = simulation.snapshot()
        rigid = simulation.specs[0]
        rotation = simulation.data.xmat[simulation.body_ids[0]].reshape(3, 3)
        points = rigid.support_vertices @ rotation.T + np.asarray(state['bodies'][0]['position'])
        self.assertLess(np.max(np.linalg.norm(points[:, :2], axis=1)), .095)

    def test_heightfield_bowl_generates_real_gravity_contact_and_downhill_rolling(self):
        radius, mass = .003, .01
        sphere = RigidSpec('ball', mass, np.zeros(3), np.eye(3) * .4 * mass * radius**2,
                           [{'type':'sphere','pos':[0,0,0],'size':[radius],'name':'tip'}], np.array([[radius,0,0],[-radius,0,0],[0,radius,0],[0,-radius,0],[0,0,radius],[0,0,-radius]]))
        simulation = NativeBattle([sphere], [launch(x=.1, rpm=0)], arena(bowlDepth=.025), walls=False)
        self.assertEqual(simulation.model.nhfield, 1)
        final = simulation.advance(.2)
        position = final['bodies'][0]['position']
        self.assertLess(position[0], .095)
        self.assertAlmostEqual(position[2], float(simulation.surface_height(position[0],position[1]))+radius, delta=.0002)
        self.assertGreater(simulation.data.ncon, 0)


def make_library_fixture(root: Path):
    (root / 'meshes').mkdir()
    mesh = {'positions': [2,2,2, 4,2,2, 4,6,2, 2,6,2, 2,2,8, 4,2,8, 4,6,8, 2,6,8], 'indices': [0,2,1,0,3,2,4,5,6,4,6,7,0,1,5,0,5,4,1,2,6,1,6,5,2,3,7,2,7,6,3,0,4,3,4,7]}
    part = {'id': 'box', 'name': 'box', 'meshUrl': '/meshes/box.json', 'volumeMm3': 48, 'centerOfMass': [3,4,5], 'dimensions': [2,4,6], 'inertiaTensorMm5': [[208,0,0],[0,160,0],[0,0,80]], 'defaultTransform': {'position': [0,0,0], 'rotation': [0,0,0]}}
    (root / 'catalog.json').write_text(json.dumps({'parts': [part]}))
    (root / 'meshes/box.json').write_text(json.dumps(mesh))
    return {'name': 'fixture', 'density': 1, 'selections': {'body': 'box'}, 'transforms': {'body': {'position': [10,-5,2], 'rotation': [90,0,0]}}}


class GeometryTests(unittest.TestCase):
    def test_full_assembly_tensor_is_about_aggregate_com_not_source_origin(self):
        with tempfile.TemporaryDirectory() as directory:
            config = make_library_fixture(Path(directory))
            spec = AssemblyLibrary(Path(directory)).assemble(config)
            np.testing.assert_allclose(spec.com, [.013, -.010, .006], atol=1e-14)
            np.testing.assert_allclose(spec.inertia, np.diag([208, 80, 160]) * 1e-12, atol=1e-18)
            self.assertAlmostEqual(spec.mass, .000048)


class PublishedAssetTests(unittest.TestCase):
    root = Path(__file__).resolve().parents[1] / 'public'

    def test_finite_flat_floor_contact_normals_and_com_do_not_invent_horizontal_force(self):
        class NormalProbe(NativeBattle):
            def __init__(self,*args,**kwargs):
                self.maximum_horizontal_normal=0.
                super().__init__(*args,**kwargs)
            def _record_contacts(self):
                super()._record_contacts()
                for index,contact in enumerate(self.data.contact[:self.data.ncon]):
                    force=np.zeros(6);mujoco.mj_contactForce(self.model,self.data,index,force)
                    if force[0]>1e-6:
                        self.maximum_horizontal_normal=max(self.maximum_horizontal_normal,float(np.linalg.norm(contact.frame[:2])))
        config=self.config('p4-tip-flat')
        spec=AssemblyLibrary(self.root).assemble(config)
        simulation=NormalProbe([spec],[launch(rpm=6000,tilt=8,tiltAzimuth=17)],arena(radius=.33,friction=0,collisionFriction=0,torsionalFriction=0,rollingFriction=0),walls=False,precision={'preset':'study'})
        state=simulation.advance(.25)
        self.assertLess(simulation.maximum_horizontal_normal,1e-6)
        self.assertLess(float(np.linalg.norm(state['bodies'][0]['linearVelocity'][:2])),1e-5)
        self.assertFalse(state['stats']['simulationPrecision']['multiCCD'])
        self.assertTrue(state['stats']['simulationPrecision']['nativeCCD'])

    def config(self, tip, body='p1-baseline', ring='ring-gale-final'):
        return {'name':tip,'density':1.24,'selections':{'body':body,'ring':ring,'cap':'p3-baseline','tip':tip,'lock':'p5-baseline'},'transforms':{}}

    def test_real_wide_spherical_cap_has_separate_ground_representations(self):
        spec = AssemblyLibrary(self.root).assemble(self.config('p4-tip-wide-ball'))
        cap = next(geom for geom in spec.geoms if geom.get('analyticBackup'))
        upper = next(geom for geom in spec.geoms if geom.get('name')=='tip_upper')
        self.assertLessEqual(np.max(cap['vertices'][:,2]), -.00755 + 1e-10)
        self.assertGreaterEqual(np.min(upper['vertices'][:,2]), -.00755 - 1e-10)
        simulation = NativeBattle([spec],[launch()],arena(),walls=False)
        body, sphere, *_ = simulation._clip_ids[0]
        backup = simulation._backup_ids[body][0]
        self.assertEqual(int(simulation.model.geom_contype[sphere]),4)
        self.assertEqual(int(simulation.model.geom_conaffinity[backup])&1,0)
        # At 60° the supporting sphere point lies above the real 40.68° cap.
        joint = simulation.model.body_jntadr[body]
        address = simulation.model.jnt_qposadr[joint]
        simulation.data.qpos[address+3:address+7] = [math.cos(math.pi/6),0,math.sin(math.pi/6),0]
        mujoco.mj_forward(simulation.model,simulation.data)
        simulation._update_analytic_tips()
        self.assertEqual(int(simulation.model.geom_contype[sphere]),0)
        self.assertEqual(int(simulation.model.geom_conaffinity[backup])&1,1)

    def test_all_three_actual_tip_assemblies_run_with_dissipation(self):
        for tip in ('p4-tip-flat','p4-tip-small-ball','p4-tip-wide-ball'):
            with self.subTest(tip=tip):
                simulation = NativeBattle.from_payload({'assemblies':[self.config(tip)],'launches':[launch(rpm=4800,tilt=8,speed=.3)],'arena':arena(bowlDepth=.025,friction=.2,spinDrag=.04)},self.root)
                initial = simulation.snapshot()['energy']
                for _ in range(20):
                    final = simulation.advance(.025)
                    self.assertTrue(np.isfinite(final['bodies'][0]['position']+final['bodies'][0]['angularVelocity']).all())
                    self.assertLess(final['energy'],initial*1.02)
                self.assertLess(final['energy'],initial)

    def test_new_body_variants_and_spherical_tips_collide_in_native_engine(self):
        configs = [self.config('p4-tip-small-ball','p1-trilobe','ring-gale-final'),self.config('p4-tip-wide-ball','p1-spiral-shell','ring-h')]
        simulation = NativeBattle.from_payload({'assemblies':configs,'launches':[launch(x=-.085,speed=.8,tilt=5),launch(x=.085,speed=.8,angle=180,tilt=6,direction=-1)],'arena':arena(bowlDepth=.025,friction=.2,spinDrag=.04)},self.root)
        self.assertEqual(simulation.model.nv,12)
        for _ in range(30):
            state=simulation.advance(.025)
            self.assertTrue(np.isfinite(simulation.data.qpos).all())
        self.assertGreater(state['collisions'],0)


class ArenaContactTests(unittest.TestCase):
    def test_flat_surface_is_level_and_has_no_support_outside_its_finite_disk(self):
        settings=arena(surface='flat',radius=.1,bowlDepth=.06)
        inside=NativeBattle([sphere()],[launch(rpm=0)],settings,walls=False,adjudicate=False)
        outside=NativeBattle([sphere()],[launch(x=.12,rpm=0)],settings,walls=False,adjudicate=False)
        self.assertAlmostEqual(inside.snapshot()['bodies'][0]['position'][2],.00504,places=8)
        self.assertAlmostEqual(outside.surface_height(.12,0),0)
        supported=inside.advance(.1)['bodies'][0]
        falling=outside.advance(.1)['bodies'][0]
        self.assertGreater(supported['position'][2],.0049)
        self.assertLess(falling['position'][2],-.03,'the disk must not behave as an infinite plane')
        self.assertEqual(falling['contactState'],'airborne')

    def test_ground_sliding_friction_dissipates_energy_and_generates_rolling(self):
        simulations=[]
        for mu in (0,.4):
            simulations.append(NativeBattle([sphere()],[launch(rpm=0,speed=.5)],arena(surface='flat',friction=mu,torsionalFriction=0,rollingFriction=0,collisionFriction=0),walls=False))
        frictionless,gripping=[simulation.advance(.2) for simulation in simulations]
        self.assertLess(gripping['energy'],frictionless['energy']*.85)
        self.assertGreater(abs(gripping['bodies'][0]['angularVelocity'][1]),20)
        self.assertLess(gripping['bodies'][0]['linearVelocity'][0],frictionless['bodies'][0]['linearVelocity'][0]-.05)

    def test_zero_ground_friction_really_preserves_spin_without_hidden_torsion(self):
        simulation=NativeBattle([sphere()],[launch(rpm=3000)],arena(surface='flat',friction=0,torsionalFriction=0,rollingFriction=0,collisionFriction=0),walls=False)
        initial=simulation.snapshot()['bodies'][0]['rpm']
        final=simulation.advance(.8)
        self.assertAlmostEqual(final['bodies'][0]['rpm'],initial,delta=1e-8)
        self.assertGreater(simulation.data.ncon,0)
        self.assertTrue(all(contact.dim==1 for contact in simulation.data.contact[:simulation.data.ncon]))

    def test_torsional_and_rolling_coefficients_have_independent_physical_effects(self):
        for field,parameters in [('torsionalFriction',{'rpm':3000}),('rollingFriction',{'rpm':0,'speed':.25,'angle':90,'nutation':-50})]:
            with self.subTest(coefficient=field):
                settings=arena(surface='flat',friction=.2,torsionalFriction=.00001,rollingFriction=0,collisionFriction=0)
                baseline=NativeBattle([sphere()],[launch(**parameters)],settings,walls=False)
                settings[field]=.0001
                dissipative=NativeBattle([sphere()],[launch(**parameters)],settings,walls=False)
                free=baseline.advance(.2)
                dragging=dissipative.advance(.2)
                self.assertLess(dragging['energy'],free['energy']*.98)

    def test_effective_parameters_disclose_native_minimum_and_contact_dimensions(self):
        simulation=NativeBattle([sphere()],[launch(rpm=0)],arena(surface='flat',torsionalFriction=0,rollingFriction=.000003),walls=False)
        final=simulation.advance(.02)
        self.assertEqual(simulation.arena['rollingFriction'],.00001)
        self.assertEqual(simulation.arena['torsionalFriction'],.00001)
        self.assertEqual(final['arena'],simulation.arena)
        self.assertTrue(any('6 维接触' in text for text in final['diagnostics']))
        self.assertGreater(simulation.data.ncon,0)
        self.assertEqual(simulation.data.contact[0].dim,6)
        self.assertAlmostEqual(simulation.data.contact[0].friction[3],.00001)
        for torsion,rolling,expected in [(0,0,3),(.00003,0,4),(.00003,.00001,6)]:
            sim=NativeBattle([sphere()],[launch(rpm=0)],arena(surface='flat',torsionalFriction=torsion,rollingFriction=rolling),walls=False)
            sim.advance(.02)
            self.assertEqual(sim.data.contact[0].dim,expected)

    def test_restitution_changes_actual_head_on_bounce_and_energy_loss(self):
        results=[]
        for coefficient in (.1,.6,.8,1.):
            ball=sphere(.03,.03)
            simulation=NativeBattle([ball,ball],[launch(x=-.06,rpm=0,speed=.5),launch(x=.06,rpm=0,speed=.5,angle=180)],arena(radius=2,friction=2,collisionFriction=0,restitution=coefficient),gravity=[0,0,0],floor=False,walls=False)
            initial=simulation.snapshot()['energy']
            final=simulation.advance(.15)
            self.assertGreater(final['collisions'],0)
            self.assertLess(final['bodies'][0]['linearVelocity'][0],0)
            self.assertGreater(final['bodies'][1]['linearVelocity'][0],0)
            self.assertAlmostEqual(sum(body['linearVelocity'][0] for body in final['bodies']),0,delta=1e-9)
            results.append(final['energy']/initial)
        self.assertTrue(all(a<b for a,b in zip(results,results[1:])))
        self.assertLess(results[0],.12)
        self.assertLess(results[2],.8)
        self.assertAlmostEqual(results[3],1,delta=.003)

    def test_ground_response_is_independent_of_ring_restitution(self):
        finals=[]
        for coefficient in (0,1):
            simulation=NativeBattle([sphere()],[launch(rpm=0,heightMm=20)],arena(surface='flat',restitution=coefficient,friction=0,torsionalFriction=0,rollingFriction=0),walls=False)
            finals.append(simulation.advance(.25))
        np.testing.assert_allclose(finals[0]['bodies'][0]['position'],finals[1]['bodies'][0]['position'],rtol=0,atol=1e-12)
        np.testing.assert_allclose(finals[0]['bodies'][0]['linearVelocity'],finals[1]['bodies'][0]['linearVelocity'],rtol=0,atol=1e-12)

    def test_collision_friction_changes_spin_and_deflection_separately_from_ground_mu(self):
        results=[]
        for ground_mu,collision_mu in [(0,0),(0,.5),(2,.5)]:
            ball=sphere(.03,.03)
            simulation=NativeBattle([ball,ball],[launch(x=-.06,rpm=3000,speed=.5),launch(x=.06,rpm=3000,speed=.5,angle=180)],arena(radius=2,friction=ground_mu,collisionFriction=collision_mu,restitution=.6),gravity=[0,0,0],floor=False,walls=False)
            results.append(simulation.advance(.15))
        free,gripping,other_ground=results
        self.assertLess(gripping['energy'],free['energy']*.99)
        self.assertGreater(abs(gripping['bodies'][0]['angularVelocity'][2]-free['bodies'][0]['angularVelocity'][2]),10)
        self.assertGreater(abs(gripping['bodies'][0]['linearVelocity'][1]),.01)
        self.assertEqual(gripping['bodies'],other_ground['bodies'])

    def test_low_restitution_wall_bounce_really_dissipates_more_energy(self):
        results=[]
        for coefficient in (.1,.8):
            simulation=NativeBattle([sphere()],[launch(x=.30,rpm=0,speed=1)],arena(surface='flat',radius=.33,friction=0,torsionalFriction=0,rollingFriction=0,collisionFriction=0,restitution=coefficient))
            final=simulation.advance(.12)
            self.assertIsNone(final['result'])
            self.assertLess(final['bodies'][0]['linearVelocity'][0],0)
            results.append(final)
        self.assertLess(results[0]['energy'],results[1]['energy']*.5)
        self.assertLess(abs(results[0]['bodies'][0]['linearVelocity'][0]),abs(results[1]['bodies'][0]['linearVelocity'][0])*.5)

    def test_real_flight_over_the_wall_ends_and_freezes_the_round(self):
        simulation=NativeBattle([sphere()],[launch(x=.30,rpm=0,speed=2,heightMm=250)],arena(surface='flat',radius=.33,wallHeight=.12))
        final=simulation.advance(.2)
        self.assertIsNotNone(final['result'])
        self.assertEqual(final['result']['reason'],'ring-out')
        self.assertEqual(final['result']['loserIndices'],[0])
        self.assertTrue(final['bodies'][0]['outOfBounds'])
        self.assertLess(final['time'],.03)
        self.assertGreater(simulation._world_com(0)[0],.34)
        self.assertGreater(final['bodies'][0]['position'][2],.20,'the body must fly over the wall rather than tunnel through it')
        positions=simulation.data.qpos.copy()
        for _ in range(3):
            self.assertEqual(simulation.advance(1),final)
            np.testing.assert_array_equal(simulation.data.qpos,positions)

    def test_normal_wall_bounce_and_partial_ring_protrusion_do_not_lose(self):
        settings=arena(surface='flat',radius=.33,wallHeight=.12,friction=0,torsionalFriction=0,rollingFriction=0)
        normal=NativeBattle([sphere()],[launch(x=.30,rpm=0,speed=2)],settings)
        bounced=normal.advance(.2)
        self.assertIsNone(bounced['result'])
        self.assertLess(bounced['bodies'][0]['linearVelocity'][0],0)
        self.assertFalse(bounced['bodies'][0]['outOfBounds'])
        protruding=NativeBattle([top()],[launch(x=.25,rpm=0,heightMm=250)],settings)
        address=protruding.model.jnt_qposadr[protruding.model.body_jntadr[protruding.body_ids[0]]]
        protruding.data.qpos[address]=.32
        mujoco.mj_forward(protruding.model,protruding.data)
        state=protruding.advance(.002)
        self.assertGreater(np.max(protruding.specs[0].support_vertices[:,0])+.32,.33)
        self.assertIsNone(state['result'],'only a COM crossing may lose the round')
        self.assertFalse(state['bodies'][0]['outOfBounds'])


class RingOutGeometryTests(unittest.TestCase):
    def simulation(self, spec=None, **settings):
        simulation = NativeBattle([spec if spec is not None else sphere()], [launch(rpm=0)],
                                  arena(surface='flat', radius=.33, wallHeight=.12, **settings),
                                  gravity=[0, 0, 0], floor=False)
        self.addCleanup(simulation.close)
        return simulation

    @staticmethod
    def pose(simulation, position, orientation=(1, 0, 0, 0)):
        # Deliberately do not mj_forward: adjudication must use current qpos,
        # rather than the last renderer/contact transform cached in xmat.
        simulation.data.qpos[:3] = position
        simulation.data.qpos[3:7] = orientation

    @staticmethod
    def beam():
        half = np.array([.003, .003, .03])
        points = np.array([[x, y, z] for x in [-half[0], half[0]] for y in [-half[1], half[1]] for z in [0, .06]])
        mass = .02
        inertia = mass / 3 * np.diag([half[1] ** 2 + half[2] ** 2, half[0] ** 2 + half[2] ** 2, half[0] ** 2 + half[1] ** 2])
        return RigidSpec('tilted beam', mass, np.array([0., 0., .03]), inertia,
                         [{'type': 'box', 'size': half, 'pos': [0, 0, .03], 'name': 'ring'}], points)

    def test_low_com_crossing_without_over_wall_evidence_does_not_end(self):
        simulation = self.simulation()
        self.pose(simulation, [.35, 0, .04])
        self.assertGreater(simulation._world_com(0)[0], .34)
        self.assertFalse(simulation._check_ring_out())
        self.assertIsNone(simulation.result)

    def test_high_jump_inside_does_not_arm_a_later_low_escape(self):
        simulation = self.simulation()
        self.pose(simulation, [.1, 0, .3])
        self.assertFalse(simulation._check_ring_out())
        self.pose(simulation, [.35, 0, .04])
        self.assertFalse(simulation._check_ring_out())
        self.assertIsNone(simulation.result)

    def test_high_exterior_pose_without_rim_passage_does_not_invent_evidence(self):
        simulation = self.simulation()
        self.pose(simulation, [.36, 0, .3])
        self.assertFalse(simulation._check_ring_out())
        self.assertIsNone(simulation.result)

    def test_disabled_adjudication_does_not_record_rim_passage(self):
        simulation = self.simulation()
        simulation.adjudicate = False
        self.pose(simulation, [.334, 0, .15])
        self.assertFalse(simulation._check_ring_out())
        self.assertFalse(simulation._ring_out_over_wall[0])
        self.pose(simulation, [.344, 0, .15])
        self.assertFalse(simulation._check_ring_out())
        self.assertIsNone(simulation.result)

    def test_tilted_wall_slice_can_clear_with_tip_still_below_top_inside(self):
        simulation = self.simulation(self.beam())
        orientation = [math.cos(math.pi / 6), 0, math.sin(math.pi / 6), 0]
        self.pose(simulation, [.315, 0, .115], orientation)
        rotation = np.empty(9)
        mujoco.mju_quat2Mat(rotation, np.asarray(orientation))
        world = simulation.specs[0].support_vertices @ rotation.reshape(3, 3).T + simulation.data.qpos[:3]
        self.assertLess(np.min(world[:, 2]), .12)
        self.assertGreater(simulation._world_com(0)[0], .34)
        self.assertTrue(simulation._check_ring_out())
        self.assertEqual(simulation.result['loserIndices'], [0])

    def test_high_com_with_low_tip_in_wall_slice_does_not_end(self):
        simulation = self.simulation(self.beam())
        orientation = [math.cos(math.pi / 6), 0, math.sin(math.pi / 6), 0]
        self.pose(simulation, [.334, 0, .11], orientation)
        com = simulation._world_com(0)
        self.assertGreater(com[0], .34)
        self.assertGreater(com[2], .12)
        self.assertFalse(simulation._check_ring_out())
        self.assertIsNone(simulation.result)

    def test_return_inside_clears_prior_rim_evidence(self):
        simulation = self.simulation()
        for position in ([.334, 0, .15], [.2, 0, .15], [.35, 0, .04]):
            self.pose(simulation, position)
            self.assertFalse(simulation._check_ring_out())
        self.assertIsNone(simulation.result)

    def test_low_wall_contact_clears_prior_rim_evidence(self):
        simulation = self.simulation()
        for position in ([.334, 0, .15], [.334, 0, .04], [.35, 0, .04]):
            self.pose(simulation, position)
            self.assertFalse(simulation._check_ring_out())
        self.assertIsNone(simulation.result)

    def test_outside_descent_retains_a_real_rim_passage(self):
        simulation = self.simulation()
        self.pose(simulation, [.334, 0, .15])
        self.assertFalse(simulation._check_ring_out())
        self.pose(simulation, [.344, 0, .04])
        self.assertTrue(simulation._check_ring_out())
        self.assertEqual(simulation.result['reason'], 'ring-out')

    def test_flat_and_bowl_use_the_actual_wall_top(self):
        for surface, depth in [('flat', 0.), ('bowl', .025)]:
            with self.subTest(surface=surface):
                simulation = NativeBattle([sphere()], [launch(rpm=0)],
                                          arena(surface=surface, radius=.33, wallHeight=.12, bowlDepth=depth),
                                          gravity=[0, 0, 0], floor=False)
                self.addCleanup(simulation.close)
                self.assertEqual(simulation.snapshot()['stats']['ringOutRule'], 'wall-hull-slice-over-rim-v1')
                expected_top = .12 + depth
                walls = np.flatnonzero(simulation.model.geom_contype == 8)
                self.assertEqual(len(walls), 64)
                np.testing.assert_allclose(simulation.model.geom_pos[walls, 2] + simulation.model.geom_size[walls, 2], expected_top, atol=1e-14)
                self.pose(simulation, [.334, 0, expected_top + .004])
                self.assertFalse(simulation._check_ring_out())
                self.pose(simulation, [.344, 0, expected_top + .004])
                self.assertFalse(simulation._check_ring_out(), 'a slice 1 mm below the rim must not arm passage')
                self.pose(simulation, [.2, 0, expected_top + .02])
                self.assertFalse(simulation._check_ring_out())
                self.pose(simulation, [.334, 0, expected_top + .006])
                self.assertFalse(simulation._check_ring_out())
                self.pose(simulation, [.344, 0, expected_top + .006])
                self.assertTrue(simulation._check_ring_out())

    def test_wall_segment_corner_uses_its_rotated_footprints(self):
        for angle in [0., math.pi / 64]:
            with self.subTest(angle=angle):
                simulation = self.simulation()
                radial = np.array([math.cos(angle), math.sin(angle)])
                self.pose(simulation, [*(.334 * radial), .15])
                self.assertFalse(simulation._check_ring_out())
                self.pose(simulation, [*(.344 * radial), .15])
                self.assertTrue(simulation._check_ring_out())

    def test_clipping_includes_face_interior_at_wall_corners(self):
        triangle = np.array([[-2., -2., -1.], [2., -2., -1.], [0., 2., 3.]])
        half = np.array([.5, .5])
        self.assertTrue(np.all(np.any(np.abs(triangle[:, :2]) > half, axis=1)))
        clipped = NativeBattle._clip_wall_footprint(triangle, half)
        self.assertGreaterEqual(len(clipped), 3)
        self.assertAlmostEqual(min(point[2] for point in clipped), .5)
        self.assertTrue(all(np.all(np.abs(point[:2]) <= half + 1e-12) for point in clipped))

    def test_open_arena_without_wall_keeps_radial_boundary(self):
        for options in ({'walls': False}, {}):
            with self.subTest(options=options):
                settings = arena(surface='flat', radius=.33, wallHeight=0 if not options else .12)
                simulation = NativeBattle([sphere()], [launch(rpm=0)], settings, floor=False, **options)
                self.addCleanup(simulation.close)
                self.assertEqual(simulation.snapshot()['stats']['ringOutRule'], 'open-arena-com-radius-v1')
                self.pose(simulation, [.35, 0, .04])
                self.assertTrue(simulation._check_ring_out())
                self.assertIn('质心越过场地外边界', simulation.result['message'])
                self.assertNotIn('围壁上沿', simulation.result['message'])


class SessionTimeScaleTests(unittest.IsolatedAsyncioTestCase):
    class Socket:
        closed = False

        def __init__(self):
            self.messages = []

        async def send_str(self, value):
            self.messages.append(json.loads(value))

    class Engine:
        result = None

        def __init__(self, socket):
            self.socket = socket
            self.durations = []

        def snapshot(self):
            return {'time': 0}

        def advance(self, seconds):
            self.durations.append(seconds)
            self.socket.closed = True

        def close(self):
            pass

    async def test_reset_accepts_one_percent_speed(self):
        socket = self.Socket()
        session = Session(socket, Path('.'))
        engine = self.Engine(socket)
        with patch('backend.server.NativeBattle.from_payload', return_value=engine), patch.object(Session, 'loop', new_callable=AsyncMock):
            try:
                await session.command({'command': 'reset', 'requestId': 41, 'timeScale': .01})
                self.assertEqual(session.time_scale, .01)
                self.assertEqual(socket.messages[-1]['type'], 'ready')
                self.assertEqual(socket.messages[-1]['timeScale'], .01)
            finally:
                await session.close()

    async def test_speed_and_config_accept_one_percent_speed(self):
        socket = self.Socket()
        session = Session(socket, Path('.'))
        session.engine = self.Engine(socket)
        try:
            for message in ({'command': 'speed', 'value': .01}, {'command': 'config', 'timeScale': .01}):
                with self.subTest(command=message['command']):
                    session.time_scale = .25
                    await session.command(message)
                    self.assertEqual(session.time_scale, .01)
                    self.assertEqual(socket.messages[-1]['timeScale'], .01)
        finally:
            await session.close()

    async def test_loop_passes_one_percent_frame_duration_to_engine(self):
        socket = self.Socket()
        session = Session(socket, Path('.'))
        engine = self.Engine(socket)
        session.engine = engine
        session.running = True
        session.time_scale = .01
        try:
            await session.loop(session.generation)
            self.assertEqual(engine.durations, [.01 / 30])
        finally:
            await session.close()


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def test_ring_out_pauses_native_stream_and_start_cannot_resume_until_reset(self):
        with tempfile.TemporaryDirectory() as directory:
            config=make_library_fixture(Path(directory))
            async with TestClient(TestServer(create_app(Path(directory)))) as client:
                ws=await client.ws_connect('/ws')
                payload={'command':'reset','requestId':30,'assemblies':[config],'launches':[launch(x=.30,rpm=0,speed=2,heightMm=250)],'arena':arena(surface='flat',radius=.33,wallHeight=.12),'timeScale':1}
                await ws.send_json(payload)
                self.assertEqual((await ws.receive_json(timeout=5))['type'],'ready')
                await ws.send_json({'command':'start'})
                for _ in range(10):
                    frame=await ws.receive_json(timeout=5)
                    if frame.get('result'):
                        break
                self.assertEqual(frame['result']['reason'],'ring-out')
                self.assertFalse(frame['running'])
                ended_time=frame['time']
                await ws.send_json({'command':'start'})
                error=await ws.receive_json(timeout=5)
                self.assertEqual(error['type'],'error')
                self.assertIn('重置',error['message'])
                await ws.send_json({'command':'pause'})
                frozen=await ws.receive_json(timeout=5)
                self.assertFalse(frozen['running'])
                self.assertEqual(frozen['time'],ended_time)
                payload['requestId']=31
                payload['launches']=[launch(rpm=0)]
                await ws.send_json(payload)
                ready=await ws.receive_json(timeout=5)
                self.assertEqual(ready['type'],'ready')
                self.assertIsNone(ready['result'])
                self.assertEqual(ready['time'],0)
                await ws.close()

    async def test_reset_is_paused_and_frames_keep_session_request_id(self):
        with tempfile.TemporaryDirectory() as directory:
            config = make_library_fixture(Path(directory))
            async with TestClient(TestServer(create_app(Path(directory)))) as client:
                health = await client.get('/health')
                self.assertTrue((await health.json())['native'])
                ws = await client.ws_connect('/ws')
                payload = {'command': 'reset', 'requestId': 11, 'assemblies': [config], 'launches': [launch(rpm=1000)], 'arena': arena(), 'timeScale': .25}
                await ws.send_json(payload)
                ready = await ws.receive_json(timeout=10)
                self.assertEqual(ready['type'], 'ready')
                self.assertEqual(ready['requestId'], 11)
                self.assertFalse(ready['running'])
                self.assertEqual(ready['stats']['dofs'], 6)
                await ws.send_json({'command': 'start'})
                frame = await ws.receive_json(timeout=5)
                self.assertEqual(frame['type'], 'frame')
                self.assertTrue(frame['running'])
                self.assertEqual(frame['requestId'], 11)
                payload['requestId'] = 12
                await ws.send_json(payload)
                for _ in range(8):
                    frame = await ws.receive_json(timeout=10)
                    if frame['type'] == 'ready':
                        break
                self.assertEqual(frame['type'], 'ready')
                self.assertEqual(frame['requestId'], 12)
                self.assertEqual(frame['time'], 0)
                await ws.send_json({'command': 'step', 'seconds': .01})
                frame = await ws.receive_json(timeout=5)
                self.assertEqual(frame['requestId'], 12)
                self.assertGreater(frame['time'], 0)
                self.assertFalse(frame['running'])
                await ws.close()


if __name__ == '__main__':
    unittest.main()
