"""Fair launch sampling and plan-validation checks, independent of contact solver."""
from copy import deepcopy
import json
import math
from pathlib import Path
from types import SimpleNamespace
import unittest
import tempfile
from unittest.mock import patch

import numpy as np

from .experiments.runner import Experiment,read_completed
from .experiments.analysis import summarize
from .geometry import AssemblyLibrary
from .test_physics import make_library_fixture


class SampleExperiment(Experiment):
    def spec(self,assembly_id,collision):
        tensors={
            'a':np.array([[2.,0.,.2],[0.,2.4,0.],[.2,0.,4.]])*1e-6,
            'b':np.array([[1.1,0.,-.1],[0.,1.4,0.],[-.1,0.,2.5]])*1e-6,
        }
        return SimpleNamespace(inertia=tensors[assembly_id])


def fixture():
    plan=json.loads((Path(__file__).resolve().parents[1]/'experiments/plans/user-baseline-pilot.json').read_text(encoding='utf-8'))
    items=list(plan['assemblies'].values())
    plan['assemblies']={'a':items[0],'b':items[1]}
    plan['pairings']=[{'a':'a','b':'b','pool':'pilot'}]
    plan['resourceReference']='a'
    plan['seeds']=[1103,2207]
    plan['launchJitter']={'rpm':[4000,7000],'speed':[.1,.8],'tilt':[1.,12.],
                          'tiltAzimuth':[-180.,180.],'nutation':[-2.,2.],'heightMm':[0.,10.]}
    return plan


class LaunchExperimentTests(unittest.TestCase):
    def test_internal_filter_plan_is_optional_validated_and_preserved_in_scenario(self):
        plan=fixture()
        self.assertNotIn('internalRingContactFilter',next(SampleExperiment(plan,Path('.')).scenarios()))
        plan['collisionModels']=[{'method':'cad-loft','quality':'study','maxPieces':128,'roles':['ring']}]
        plan['simulationPrecision']={'preset':'study','integrator':'RK4'}
        request={'enabled':True,'probeDistanceM':1e-6};plan['internalRingContactFilter']=request
        scenario=next(SampleExperiment(plan,Path('.')).scenarios())
        self.assertEqual(scenario['internalRingContactFilter'],request)
        for bad in [{'enabled':'true'},{'enabled':True,'probeDistanceM':1e-5},{'enabled':True,'unknown':1}]:
            invalid=deepcopy(plan);invalid['internalRingContactFilter']=bad
            with self.assertRaises(ValueError):SampleExperiment(invalid,Path('.'))
        invalid=deepcopy(plan);invalid['collisionModels']=[{'method':'convex'}]
        with self.assertRaisesRegex(ValueError,'cad-loft'):SampleExperiment(invalid,Path('.'))

    def test_run_match_passes_filter_and_closes_success_energy_invalid_and_solver_error(self):
        created=[]
        class OwnedFixture:
            def __init__(self,*args,**kwargs):
                self.kwargs=kwargs;self.time=0.;self.steps=0;self.close_count=0;created.append(self)
            def _kinetic_components(self):return [{'translation':0.,'rotation':.1}]
            def snapshot(self):return {'time':self.time,'energy':.1+(.01 if self.time and mode=='energy' else 0.),'bodies':[{'angularVelocity':[0,0,100],'rpm':1000,'toppled':False}]*2,'result':None}
            def advance(self,seconds):
                if mode=='solver':raise RuntimeError('solver failure fixture')
                self.time+=seconds;self.steps+=1;return self.snapshot()
            def close(self):self.close_count+=1
        plan=fixture();plan['rules']={'timeoutSeconds':.1,'sampleIntervalSeconds':.01}
        plan['collisionModels']=[{'method':'cad-loft','roles':['ring']}]
        plan['internalRingContactFilter']={'enabled':True,'probeDistanceM':1e-6}
        experiment=SampleExperiment(plan,Path('.'));scenario=next(experiment.scenarios())
        for mode in ['success','energy','solver']:
            with self.subTest(mode=mode),patch('backend.experiments.runner.NativeBattle',OwnedFixture):
                row=experiment.run_match(scenario)
                self.assertEqual(created[-1].kwargs['internal_ring_contact_filter'],plan['internalRingContactFilter'])
                self.assertEqual(created[-1].close_count,1)
                self.assertEqual(row['status'],'complete' if mode=='success' else 'error')

    def test_sampled_energy_growth_invalidates_battle_even_with_negative_initial_total_energy(self):
        class EnergyFixture:
            def __init__(self,*args,**kwargs):self.time=0.;self.steps=0
            def close(self):pass
            def _kinetic_components(self):return [{'translation':.04,'rotation':.06}]
            def snapshot(self):
                return {'time':self.time,'energy':-.5+(growth if self.time else 0.),'bodies':[
                    {'angularVelocity':[0.,0.,100.],'rpm':1000.,'toppled':False}]*2,'result':None}
            def advance(self,seconds):self.time+=seconds;self.steps+=1;return self.snapshot()
        plan=fixture();plan['rules']={'timeoutSeconds':.1,'sampleIntervalSeconds':.01}
        experiment=SampleExperiment(plan,Path('.'));scenario=next(experiment.scenarios())
        for growth,expected in [(.002,'error'),(.0005,'complete')]:
            with self.subTest(growth=growth),patch('backend.experiments.runner.NativeBattle',EnergyFixture):
                row=experiment.run_match(scenario)
                self.assertEqual(row['status'],expected)
                if expected=='error':
                    self.assertEqual(row['outcome']['reason'],'numerical-energy-growth')
                    self.assertEqual(row['outcome']['winnerIds'],[])
                    self.assertFalse(row['outcome']['draw'])
                    self.assertFalse(row['energyValidation']['valid'])
                    self.assertAlmostEqual(row['energyValidation']['initialKineticEnergyJ'],.1)
                else:
                    self.assertEqual(row['outcome']['reason'],'timeout')
                    self.assertTrue(row['energyValidation']['valid'])

    def test_timeout_errors_and_correlated_side_swaps_do_not_inflate_win_evidence(self):
        rows=[]
        for seed in [1,2,3,4]:
            for swap in [False,True]:
                rows.append({'status':'complete','scenario':{'assemblyIds':['a','b'],'seed':seed,'swapped':swap,'pairing':{'pool':'holdout'},'resourceMode':'same-rpm'},'outcome':{'reason':'timeout','winnerIds':[],'loserIds':[],'draw':True}})
        rows.append({'status':'error','scenario':rows[0]['scenario'],'outcome':{'reason':'solver-or-setup-error','winnerIds':[],'loserIds':[],'draw':False}})
        result=summarize(rows);assembly=result['assemblies']['a']
        self.assertEqual((assembly['wins'],assembly['losses'],assembly['draws'],assembly['validMatches']),(0,0,8,8))
        self.assertEqual(result['errors'],1)
        self.assertEqual(assembly['halfDrawScore'],.5)
        self.assertEqual(assembly['seedClusterUncertainty']['independentSeedCount'],4)
        self.assertEqual(assembly['seedClusterUncertainty']['halfDrawScore95'],[0.,1.])
        self.assertEqual(result['byPool']['holdout']['valid'],8)

    def test_jsonl_recovery_repairs_unterminated_valid_row_and_truncates_partial_tail(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'results.jsonl'
            row={'matchId':'one','status':'complete'}
            path.write_text(json.dumps(row))
            self.assertEqual(read_completed(path),{'one':row})
            self.assertTrue(path.read_bytes().endswith(b'\n'))
            with path.open('a') as stream:stream.write('{"matchId":')
            self.assertEqual(read_completed(path),{'one':row})
            self.assertEqual(path.read_text(),json.dumps(row)+'\n')
            path.write_text('{bad}\n'+json.dumps(row)+'\n')
            with self.assertRaisesRegex(ValueError,'中间'):read_completed(path)

    def test_library_asset_snapshot_retains_loaded_catalog_when_disk_properties_change(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);config=make_library_fixture(root)
            library=AssemblyLibrary(root);library.assemble(config)
            frozen=library.input_assets()
            catalog=(root/'catalog.json').resolve();new=json.loads(catalog.read_text());new['parts'][0]['volumeMm3']*=1.01;catalog.write_text(json.dumps(new))
            self.assertEqual(library.input_assets(),frozen)
            changed=AssemblyLibrary(root)
            self.assertNotEqual(changed.input_assets()[catalog],frozen[catalog])

    def test_determinism_common_resources_and_identity_preserving_swaps(self):
        plan=fixture()
        first=list(SampleExperiment(plan,Path('.')).scenarios())
        second=list(SampleExperiment(deepcopy(plan),Path('.')).scenarios())
        self.assertEqual(first,second)
        self.assertEqual(len(first),4)
        self.assertNotEqual(first[0]['launches'],first[2]['launches'])
        for left,right in zip(first[::2],first[1::2]):
            self.assertEqual(left['resourceReferenceRpm'],right['resourceReferenceRpm'])
            self.assertEqual(left['launches'][0]['rpm'],left['launches'][1]['rpm'])
            self.assertEqual(left['assemblyIds'],list(reversed(right['assemblyIds'])))
            for identifier,launch in zip(left['assemblyIds'],left['launches']):
                moved=right['launches'][right['assemblyIds'].index(identifier)]
                for field in ('rpm','speed','tilt','tiltAzimuth','nutation','heightMm','phase'):
                    self.assertEqual(launch[field],moved[field])
                self.assertEqual(launch['x'],-moved['x'])

    def test_full_tensor_energy_is_equal_even_with_distinct_nutation_and_spin_signs(self):
        plan=fixture();plan['resourceModes']=['same-spin-energy']
        plan['spinDirections']=[[1,1],[1,-1],[-1,-1],[-1,1]]
        experiment=SampleExperiment(plan,Path('.'))
        for scenario in experiment.scenarios():
            reference=experiment.spec('a',{})
            target=.5*reference.inertia[2,2]*(scenario['resourceReferenceRpm']*math.pi/30)**2
            for identifier,launch in zip(scenario['assemblyIds'],scenario['launches']):
                omega=np.array([launch['nutation'],0.,launch['rpm']*launch['direction']*math.pi/30])
                actual=.5*omega@experiment.spec(identifier,{}).inertia@omega
                self.assertAlmostEqual(actual,target,places=12)

    def test_angular_momentum_resource_uses_cross_term(self):
        plan=fixture();plan['resourceModes']=['same-angular-momentum'];plan['spinDirections']=[[1,-1]]
        experiment=SampleExperiment(plan,Path('.'))
        for scenario in experiment.scenarios():
            target=experiment.spec('a',{}).inertia[2,2]*scenario['resourceReferenceRpm']*math.pi/30
            for identifier,launch in zip(scenario['assemblyIds'],scenario['launches']):
                omega=np.array([launch['nutation'],0.,launch['rpm']*launch['direction']*math.pi/30])
                actual=(experiment.spec(identifier,{}).inertia@omega)[2]
                self.assertAlmostEqual(actual,launch['direction']*target,places=12)

    def test_invalid_fields_bounds_types_and_nan_fail_before_geometry(self):
        changes=[{'launhJitter':{}},{'launchJitter':{'rpm':[7000,4000]}},
                 {'launchJitter':{'rpm':[True,6000]}},{'launchJitter':{'tilt':[0,99]}},
                 {'launchDefaults':{'tiltAzimth':5}}, {'launchDefaults':{'rpm':float('nan')}},
                 {'arena':{'airDrag':{'axialLinera':.03}}}]
        for change in changes:
            with self.subTest(change=change),self.assertRaises(ValueError):
                SampleExperiment({**fixture(),**change},Path('.'))

    def test_old_no_jitter_plan_retains_shared_fixed_rpm(self):
        plan=fixture();plan.pop('launchJitter')
        for scenario in SampleExperiment(plan,Path('.')).scenarios():
            self.assertEqual(scenario['resourceReferenceRpm'],6000)
            self.assertEqual([x['rpm'] for x in scenario['launches']],[6000,6000])

    def test_explicit_collision_map_preserves_identity_on_swaps_and_records_actual_hashes(self):
        class TrackedExperiment(SampleExperiment):
            def spec(self,identifier,collision):
                spec=super().spec(identifier,collision)
                spec.collision_info=[{'role':'ring','partId':identifier+'-ring','method':collision['method'],'geometryHash':'actual-'+identifier+'-'+collision['method'],'pieces':64}]
                return spec
        plan=fixture()
        policies={'a':{'method':'cad-loft','quality':'study','maxPieces':128,'roles':['ring']},'b':{'method':'coacd','quality':'study','maxPieces':64,'roles':['ring']}}
        plan['collisionModels']=[{'collisionByAssembly':policies}]
        first=list(TrackedExperiment(plan,Path('.')).scenarios())
        self.assertEqual(first,list(TrackedExperiment(deepcopy(plan),Path('.')).scenarios()))
        for scenario in first:
            self.assertEqual(scenario['collisionByAssembly'],policies)
            self.assertEqual(scenario['actualContactGeometryByAssembly']['a'][0]['geometryHash'],'actual-a-cad-loft')
            self.assertEqual(scenario['actualContactGeometryByAssembly']['b'][0]['geometryHash'],'actual-b-coacd')
        self.assertEqual(first[0]['assemblyIds'],list(reversed(first[1]['assemblyIds'])))

    def test_explicit_collision_map_rejects_missing_unknown_implicit_or_ambiguous_policies(self):
        models=[{'collisionByAssembly':{'a':{'method':'coacd'}}},
                {'collisionByAssembly':{'a':{'method':'coacd'},'b':{'method':'coacd'},'unknown':{'method':'convex'}}},
                {'collisionByAssembly':{'a':{},'b':{'method':'coacd'}}},
                {'method':'coacd','collisionByAssembly':{'a':{'method':'convex'},'b':{'method':'coacd'}}}]
        for model in models:
            with self.subTest(model=model),self.assertRaises(ValueError):
                SampleExperiment({**fixture(),'collisionModels':[model]},Path('.'))


if __name__=='__main__':unittest.main()
