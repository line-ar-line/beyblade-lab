import math
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from .collision import CollisionOptions,compound_contains,decompose,signed_volume,cache_artifact
from .drag import AirDrag
from .engine import NativeBattle
from .geometry import AssemblyLibrary,RigidSpec,rotation_xyz
from .radial_contact import radial_layers
from .test_physics import arena,launch,make_library_fixture,sphere,top


def annulus(n=32):
    vertices=[]
    for z in [-4,4]:
        for radius in [15,35]:
            vertices.extend([[radius*math.cos(angle*2*math.pi/n),radius*math.sin(angle*2*math.pi/n),z] for angle in range(n)])
    faces=[]
    for i in range(n):
        j=(i+1)%n
        for a,b,c,d in [(i,j,n+j,n+i),(2*n+i,3*n+i,3*n+j,2*n+j),(i,2*n+i,2*n+j,j),(n+i,n+j,3*n+j,3*n+i)]:faces.extend([[a,b,c],[a,c,d]])
    vertices=np.asarray(vertices,dtype=float);faces=np.asarray(faces,dtype=np.int32)
    if signed_volume(vertices,faces)<0:faces=faces[:,[0,2,1]]
    return vertices,faces


class CollisionAndMassTests(unittest.TestCase):
    def test_as3047_pair_follows_the_ring_and_adds_only_rigid_mass_properties(self):
        library = AssemblyLibrary(Path(__file__).resolve().parents[1] / 'public')
        ring_pose = {'position': [2., 3., 11.8], 'rotation': [7., -8., 15.]}
        config = {'density': 1.05, 'selections': {'ring': 'p2-as3047-grooved'},
                  'transforms': {'ring': ring_pose, 'weight': {'position': [99, 0, 0], 'rotation': [0, 0, 0]}}}
        empty = library.assemble(config)
        config['selections']['weight'] = 'skf-as3047-pair'
        loaded = library.assemble(config)
        pair = loaded.component_info[-1]
        expected_kg = 2 * math.pi * (23.5**2 - 15**2) * 7.85e-6
        self.assertAlmostEqual(loaded.mass - empty.mass, expected_kg, places=11)
        self.assertEqual(len(loaded.geoms), len(empty.geoms))
        np.testing.assert_array_equal(loaded.support_vertices, empty.support_vertices)
        rotation = rotation_xyz(ring_pose['rotation'])
        expected_center = (rotation @ [0, 0, 4.6] + ring_pose['position']) * .001
        np.testing.assert_allclose(pair['assemblyCenterOfMass'], expected_center, atol=1e-12)
        local = rotation.T @ pair['assemblyCentralInertiaTensor'] @ rotation
        self.assertAlmostEqual(local[2, 2], expected_kg * (23.5**2 + 15**2) * .5e-6, places=14)
        config['massOverridesG'] = {'skf-as3047-pair': 15.9}
        self.assertAlmostEqual(library.assemble(config).mass - empty.mass, .0159)
        config['selections']['ring'] = 'p2-baseline'
        with self.assertRaisesRegex(ValueError, '双片槽'):
            library.assemble(config)

    def test_coacd_retains_annulus_hole_and_uses_content_addressed_cache(self):
        vertices,faces=annulus()
        options=CollisionOptions.parse({'method':'coacd','maxPieces':16,'resolution':1000,'iterations':30})
        with tempfile.TemporaryDirectory() as directory:
            pieces,report=decompose(vertices,faces,options,Path(directory))
            occupied=compound_contains(pieces,[[0,0,0],[25,0,0],[40,0,0]])
            self.assertEqual(occupied.tolist(),[False,True,False])
            self.assertGreater(len(pieces),1)
            self.assertEqual(report['axisVoidFilledProbes'],0)
            _,cached=decompose(vertices,faces,options,Path(directory))
            self.assertEqual(cached['geometryHash'],report['geometryHash'])
            self.assertTrue(cached['cacheHit'])
            raw=cache_artifact(report['cacheKey'],report['geometryHash'],Path(directory))
            with np.load(io.BytesIO(raw),allow_pickle=False) as saved:
                self.assertEqual(json.loads(str(saved['metadata']))['geometryHash'],report['geometryHash'])
                np.testing.assert_array_equal(saved['v0'],pieces[0][0])
                np.testing.assert_array_equal(saved['f0'],pieces[0][1])
            with self.assertRaisesRegex(ValueError,'哈希'):
                cache_artifact(report['cacheKey'],'0'*64,Path(directory))

    def test_coacd_rejects_open_source_instead_of_filling_it(self):
        vertices,faces=annulus()
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError,'闭合'):
                decompose(vertices,faces[:-1],CollisionOptions.parse({'method':'coacd'}),Path(directory))

    def test_measured_mass_override_scales_full_central_tensor_and_keeps_com(self):
        with tempfile.TemporaryDirectory() as directory:
            config=make_library_fixture(Path(directory));library=AssemblyLibrary(Path(directory))
            original=library.assemble(config)
            config['massOverridesG']={'box':.096}
            calibrated=library.assemble(config)
            self.assertAlmostEqual(calibrated.mass/original.mass,2)
            np.testing.assert_array_equal(calibrated.com,original.com)
            np.testing.assert_allclose(calibrated.inertia,original.inertia*2,rtol=1e-14)
            self.assertEqual(calibrated.component_info[0]['massSource'],'measured-override')
            self.assertIn('打印填充',calibrated.notes[0])
            config['massOverridesG']={'other-part':99}
            self.assertAlmostEqual(library.assemble(config).mass,original.mass)

    def test_radial_layers_preserve_raised_annulus_and_do_not_bridge_to_low_pole(self):
        profile={'units':'mm','revolvedSolid':True,'ringSides':64,'profile':[[0,-3],[1.06653645,-2.75],[2.3,-2.75],[2.5,-2.55],[3.65,.65]]}
        pieces,report=radial_layers(profile)
        occupied=compound_contains(pieces,[[.2,0,-2.9],[1.2,0,-2.85],[2,0,-2.7]])
        self.assertEqual(occupied.tolist(),[True,False,True])
        self.assertEqual(report['pieces'],3)
        self.assertFalse(report['massPropertiesFromContactLayers'])

    def test_published_contact_mesh_requires_local_meshes_path_and_exact_hash(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            make_library_fixture(root)
            library=AssemblyLibrary(root)
            (root/'meshes').mkdir(exist_ok=True)
            raw=b'{"positions":[0,0,0],"indices":[0,0,0]}'
            target=root/'meshes/contact.json';target.write_bytes(raw)
            component={'meshPath':'/meshes/contact.json','sha256':hashlib.sha256(raw).hexdigest()}
            self.assertEqual(library._contact_mesh('box',component)['positions'],[0,0,0])
            with self.assertRaisesRegex(ValueError,'哈希'):
                library._contact_mesh('box',{**component,'sha256':'0'*64})
            with self.assertRaisesRegex(ValueError,'/meshes/'):
                library._contact_mesh('box',{**component,'meshPath':'/meshes/../catalog.json'})
            with self.assertRaisesRegex(ValueError,'SHA-256'):
                library._contact_mesh('box',{'meshPath':'/meshes/contact.json'})


class AirDragTests(unittest.TestCase):
    def test_per_assembly_override_inherits_global_coefficients_and_changes_free_decay(self):
        first=top('overridden');second=top('global')
        first.air_drag_override={'axialLinear':.2}
        first.air_drag_metadata={'coefficientBasis':'manual','source':'unit free-decay fixture'}
        simulation=NativeBattle([first,second],[launch(x=-.1,rpm=3000),launch(x=.1,rpm=3000)],arena(airDrag={'axialLinear':.1,'transverseLinear':.08}),gravity=[0,0,0],floor=False,walls=False)
        state=simulation.advance(.2)
        self.assertAlmostEqual(state['bodies'][0]['rpm']/3000,math.exp(-.2*.2),delta=.0001)
        self.assertAlmostEqual(state['bodies'][1]['rpm']/3000,math.exp(-.1*.2),delta=.0001)
        self.assertEqual(state['assemblies'][0]['airDrag']['transverseLinear'],.08)
        self.assertEqual(state['assemblies'][0]['airDragMetadata']['source'],'unit free-decay fixture')
        self.assertEqual(state['assemblies'][1]['airDragMetadata']['coefficientBasis'],'uniform-normalized')

    def test_arbitrary_nondiagonal_inertia_orientation_and_omega_always_dissipate(self):
        random=np.random.default_rng(6293)
        for _ in range(300):
            a=random.normal(size=(3,3));tensor=(a@a.T+np.eye(3))*.000001
            omega=random.normal(size=3)*500
            settings=AirDrag(*random.uniform([0,0,0,0],[2,3,.01,.02]))
            torque=settings.torque(omega,tensor)
            rotation=rotation_xyz(random.uniform(-180,180,3))
            self.assertLessEqual(float(np.dot(rotation@torque,rotation@omega)),1e-12)
            self.assertTrue(np.all(settings.damping(omega,tensor)>=0))

    def test_default_linear_drag_exactly_matches_legacy_isotropic_torque(self):
        tensor=np.array([[4e-6,.2e-6,.1e-6],[.2e-6,5e-6,-.15e-6],[.1e-6,-.15e-6,8e-6]])
        omega=np.array([2.,-3.,400.])
        np.testing.assert_allclose(AirDrag.parse(None,.04).torque(omega,tensor),-.04*tensor[2,2]*omega,rtol=0,atol=1e-20)

    def test_native_quadratic_axis_decay_matches_analytic_free_rotation(self):
        rigid=top();initial_rpm=3000
        settings=arena(spinDrag=0,airDrag={'axialLinear':.1,'transverseLinear':.4,'axialQuadratic':.001,'transverseQuadratic':.002})
        simulation=NativeBattle([rigid],[launch(rpm=initial_rpm,tilt=32)],settings,gravity=[0,0,0],floor=False,walls=False)
        final=simulation.advance(.5)
        initial=initial_rpm*math.pi/30
        factor=math.exp(-.1*.5)
        expected=initial*factor/(1+(.001*initial/.1)*(1-factor))
        self.assertAlmostEqual(final['bodies'][0]['omega']/expected,1,delta=.001)
        self.assertLess(final['bodies'][0]['airPowerW'],0)


class PrecisionTests(unittest.TestCase):
    def test_mechanism_collection_is_opt_in_and_does_not_change_native_trajectory(self):
        variants=[]
        for diagnostics in ('none','contacts','full'):
            simulation=NativeBattle([top()],[launch(rpm=6000,tilt=3,nutation=.4)],arena(surface='flat'),precision={'preset':'study'},diagnostics_level=diagnostics)
            state=simulation.advance(.03)
            variants.append((simulation.data.qpos.copy(),simulation.data.qvel.copy(),state))
        for qpos,qvel,state in variants[1:]:
            np.testing.assert_array_equal(qpos,variants[0][0]);np.testing.assert_array_equal(qvel,variants[0][1])
        self.assertIsNone(variants[0][2]['mechanism']['bodies'])
        self.assertIsNone(variants[1][2]['mechanism']['bodies'][0]['geometricFlightSeconds'])
        self.assertIsNotNone(variants[2][2]['mechanism']['bodies'][0]['geometricFlightSeconds'])
        with self.assertRaisesRegex(ValueError,'study'):
            NativeBattle([top()],[launch()],arena(),diagnostics_level='contacts')

    def test_warm_support_search_matches_exhaustive_source_envelope_and_bowl_bounds(self):
        simulation=NativeBattle([top()],[launch(rpm=0)],arena(surface='bowl',bowlDepth=.025),precision={'preset':'study'})
        random=np.random.default_rng(92851)
        for _ in range(100):
            direction=random.normal(size=3)
            _,value=simulation._linear_support(0,direction)
            self.assertAlmostEqual(value,float(np.min(simulation.specs[0].support_vertices@direction)),places=12)
        body=simulation.body_ids[0];address=simulation.model.jnt_qposadr[simulation.model.body_jntadr[body]]
        for _ in range(40):
            rotation=rotation_xyz(random.uniform(-90,90,3))
            from .geometry import quaternion
            simulation.data.qpos[address:address+3]=[random.uniform(-.1,.1),random.uniform(-.1,.1),random.uniform(.015,.06)]
            simulation.data.qpos[address+3:address+7]=quaternion(rotation)
            lower,upper=simulation._ground_clearance_bounds_mm(0)
            exact=simulation._ground_clearance_mm(0)
            self.assertLessEqual(lower,exact+1e-9)
            self.assertGreaterEqual(upper,exact-1e-9)
            self.assertEqual(lower>.5,exact>.5)

    def test_no_contact_near_surface_is_not_counted_as_half_mm_flight(self):
        results=[]
        for height in [.1,2.]:
            simulation=NativeBattle([sphere()],[launch(rpm=0,heightMm=height)],arena(surface='flat'),precision={'preset':'study'},diagnostics_level='full')
            state=simulation.advance(.0005)
            results.append(state)
            self.assertGreater(state['mechanism']['bodies'][0]['noGroundContactSeconds'],0)
            self.assertEqual(state['bodies'][0]['contactState'],'airborne')
        near,flight=results
        self.assertFalse(near['bodies'][0]['geometricAirborne'])
        self.assertEqual(near['mechanism']['bodies'][0]['geometricFlightSeconds'],0)
        self.assertGreater(near['mechanism']['bodies'][0]['nearSurfaceUnloadedSeconds'],0)
        self.assertTrue(flight['bodies'][0]['geometricAirborne'])
        self.assertGreater(flight['mechanism']['bodies'][0]['geometricFlightSeconds'],0)

    def test_study_accumulates_support_impulse_and_contact_duration_per_true_step(self):
        mass=.02;simulation=NativeBattle([sphere(mass=mass)],[launch(rpm=0)],arena(surface='flat'),precision={'preset':'study'},diagnostics_level='full')
        state=simulation.advance(.2)
        row=state['mechanism']['bodies'][0]
        self.assertEqual(state['mechanism']['sampling'],'every-native-step')
        self.assertGreater(row['groundContactSeconds'],.1)
        self.assertAlmostEqual(row['groundContactSeconds']+row['noGroundContactSeconds'],state['time'],places=10)
        self.assertAlmostEqual(row['groundNormalImpulseNs'],mass*9.81*state['time'],delta=mass*9.81*.01)
        self.assertAlmostEqual(row['tipContactSeconds'],row['groundContactSeconds'],places=10)
        self.assertEqual(row['geometricFlightSeconds'],0)

    def test_study_captures_rotating_narrow_blade_that_coarse_sampling_misses(self):
        length,width,height=.068,.0004,.002;mass=.03
        tensor=np.diag([mass*(width**2+height**2)/12,mass*(length**2+height**2)/12,mass*(length**2+width**2)/12])
        corners=np.array([[x,y,z] for x in [-length/2,length/2] for y in [-width/2,width/2] for z in [-height/2,height/2]])
        blade=RigidSpec('narrow blade',mass,np.zeros(3),tensor,[{'type':'box','size':[length/2,width/2,height/2],'name':'ring'}],corners)
        phase=math.radians(1.2)
        results=[]
        for precision in [{'preset':'preview','maxAngleStepDegrees':6},{'preset':'study','maxAngleStepDegrees':1}]:
            simulation=NativeBattle([blade,sphere(.0002,.005)],[launch(rpm=4800),launch(rpm=0,x=.032*math.cos(phase),y=.032*math.sin(phase))],arena(radius=2,collisionFriction=0),gravity=[0,0,0],floor=False,walls=False,adjudicate=False,precision=precision)
            results.append(simulation.advance(2/12000))
        coarse,study=results
        self.assertEqual(coarse['collisions'],0)
        self.assertGreaterEqual(study['collisions'],1)
        self.assertGreater(np.linalg.norm(study['bodies'][1]['linearVelocity']),.01)
        self.assertLess(study['energy'],coarse['energy']*1.001)

    def test_translation_step_respects_half_the_smallest_contact_scale(self):
        simulation=NativeBattle([sphere()],[launch(rpm=0,speed=5)],arena(radius=2),gravity=[0,0,0],floor=False,walls=False,precision={'preset':'study','minContactScaleMm':.1})
        final=simulation.advance(.001)
        self.assertLessEqual(final['stats']['dt']*5,.00005*(1+1e-10))
        self.assertGreaterEqual(simulation.steps,99)

    def test_initial_phase_changes_body_yaw_without_changing_shaft_tilt(self):
        first=NativeBattle([top()],[launch(phase=0,tilt=15)],arena(),floor=False,walls=False)
        second=NativeBattle([top()],[launch(phase=90,tilt=15)],arena(),floor=False,walls=False)
        a=first.data.xmat[first.body_ids[0]].reshape(3,3)
        b=second.data.xmat[second.body_ids[0]].reshape(3,3)
        np.testing.assert_allclose(a[:,2],b[:,2],atol=1e-12)
        self.assertAlmostEqual(float(np.dot(a[:,0],b[:,0])),0,delta=1e-12)


if __name__=='__main__':unittest.main()
