from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import itertools
import json
import math
from pathlib import Path
import platform
import time
import traceback
import zipfile

import mujoco
import numpy as np
from jsonschema import Draft202012Validator

from ..engine import NativeBattle
from ..geometry import AssemblyLibrary
from ..collision import cache_artifact
from ..internal_ring_contact import parse_request
from .analysis import summarize

APP_ROOT=Path(__file__).resolve().parents[2]


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def code_hash():
    hasher=hashlib.sha256()
    for path in sorted((APP_ROOT/'backend').rglob('*.py')):
        if path.name.startswith('test_'):
            continue
        hasher.update(str(path.relative_to(APP_ROOT)).encode())
        hasher.update(path.read_bytes())
    hasher.update((APP_ROOT/'experiments/plan.schema.json').read_bytes())
    return hasher.hexdigest()


def validate_plan(plan):
    """Fail before native setup on misspelled fields, bad types and ranges."""
    canonical(plan)  # Reject NaN/Infinity accepted by Python's permissive decoder.
    schema=json.loads((APP_ROOT/'experiments/plan.schema.json').read_text(encoding='utf-8'))
    errors=sorted(Draft202012Validator(schema).iter_errors(plan),key=lambda error:str(list(error.absolute_path)))
    if errors:
        error=errors[0]
        location='.'.join(str(item) for item in error.absolute_path) or '<plan>'
        raise ValueError(f'实验计划字段 {location}: {error.message}')
    for key,bounds in plan.get('launchJitter',{}).items():
        if bounds[0]>bounds[1]:
            raise ValueError(f'launchJitter.{key} 区间下限不能大于上限。')
    if plan.get('diagnosticsLevel','none')!='none' and plan.get('simulationPrecision',{}).get('preset','preview')!='study':
        raise ValueError('机制采集 diagnosticsLevel 需要显式 study 精度；不会为了采集而改变积分。')
    if parse_request(plan.get('internalRingContactFilter')):
        if plan.get('simulationPrecision',{}).get('integrator','RK4') != 'RK4':
            raise ValueError('internalRingContactFilter 需要 RK4。')
        for model in plan.get('collisionModels',[{'method':'convex'}]):
            policies=model['collisionByAssembly'].values() if 'collisionByAssembly' in model else [model]
            if any(policy.get('method')!='cad-loft' or 'ring' not in policy.get('roles',['ring']) for policy in policies):
                raise ValueError('internalRingContactFilter 需要每个装配显式使用 cad-loft ring 碰撞策略。')
    identifiers=set(plan['assemblies'])
    for model in plan.get('collisionModels',[]):
        if 'collisionByAssembly' in model:
            configured=set(model['collisionByAssembly'])
            missing=sorted(identifiers-configured);unknown=sorted(configured-identifiers)
            if missing or unknown:
                raise ValueError(f'collisionByAssembly 必须完整且仅包含全部 assemblies ID；缺少 {missing}，未知 {unknown}。')
    referenced={name for pair in plan['pairings'] for name in [pair['a'],pair['b']]}
    if plan.get('resourceReference'):referenced.add(plan['resourceReference'])
    if referenced-identifiers:
        raise ValueError(f'实验引用未知装配 {sorted(referenced-identifiers)}。')


def collision_for(model,assembly_id):
    """Resolve an explicit policy; the exhaustive map is validated up front."""
    return model['collisionByAssembly'][assembly_id] if 'collisionByAssembly' in model else model


def contact_geometry_summary(spec):
    """Actual accepted proxy hashes, without copying the full CAD audit per match."""
    keys=('partId','role','component','name','method','pieces','geometryHash','sourceHash','cacheKey','maxHullVertices')
    def compact(report):
        result={key:report[key] for key in keys if key in report}
        if report.get('partitions'):result['partitions']=[compact(item) for item in report['partitions']]
        return result
    return [compact(info) for info in getattr(spec,'collision_info',[])]


def read_completed(path):
    """Recover a crash-truncated final JSONL row; reject corruption in the middle."""
    if not path.exists():
        return {}
    completed={}
    with path.open('rb+') as stream:
        lines=stream.readlines()
        offset=0
        for index,line in enumerate(lines):
            try:
                row=json.loads(line)
            except (ValueError,UnicodeDecodeError):
                if index!=len(lines)-1:
                    raise ValueError('JSONL 中间存在损坏记录，拒绝静默跳过。')
                stream.truncate(offset)
                break
            completed[row['matchId']]=row
            offset+=len(line)
        if lines and offset and offset==sum(len(line) for line in lines) and not lines[-1].endswith(b'\n'):
            # A completely written final JSON object may still lack its line
            # terminator. Repair it before appending the next valid record.
            stream.seek(0,2)
            stream.write(b'\n')
    return completed


class Experiment:
    def __init__(self,plan,public_root,plan_root=None):
        validate_plan(plan)
        if plan.get('version')!=1:
            raise ValueError('实验计划 version 必须为 1。')
        self.plan=plan
        self.public_root=Path(public_root)
        self.plan_root=Path(plan_root or APP_ROOT)
        self.libraries={}
        self.specs={}
        self.collision_policies={}
        self.rules={'timeoutSeconds':20.,'sampleIntervalSeconds':1/120,'spinStopRpm':30.,'spinStopHoldSeconds':1.,'spinMetric':'total','toppleEnabled':False,'toppleHoldSeconds':.5,'energyGrowthFraction':.01,'energyGrowthAbsoluteJ':1e-8,**plan.get('rules',{})}
        if self.rules['spinMetric'] not in ('total','axial'):
            raise ValueError('spinMetric 只能为 total 或 axial。')
        if not .1<=self.rules['timeoutSeconds']<=300 or not 1/1000<=self.rules['sampleIntervalSeconds']<=.1:
            raise ValueError('对局时长或判定采样间隔越界。')
        if not plan.get('assemblies') or not plan.get('pairings'):
            raise ValueError('实验需要 assemblies 与 pairings。')

    def spec(self,assembly_id,collision):
        if assembly_id not in self.plan['assemblies']:
            raise ValueError(f'未知装配 {assembly_id}')
        model_key=digest(collision)
        self.collision_policies[model_key]=collision
        if model_key not in self.libraries:
            manifests=[(self.plan_root/path).resolve() for path in self.plan.get('researchManifests',[])]
            self.libraries[model_key]=AssemblyLibrary(self.public_root,self.plan.get('customParts'),collision,manifests)
        key=(assembly_id,model_key)
        if key not in self.specs:
            library=self.libraries[model_key]
            config=self.plan['assemblies'][assembly_id]
            spec=library.assemble(config)
            fairness=self.plan.get('fairness',{})
            required_height=float(fairness.get('assemblyHeightMm',32.9))
            height=float(np.ptp(spec.support_vertices[:,2])*1000)
            tolerance=float(fairness.get('heightToleranceMm',.1))
            if abs(height-required_height)>tolerance:
                raise ValueError(f'{assembly_id} 装配总高 {height:.4f} mm 不符合 {required_height:g}±{tolerance:g} mm。')
            tip=library.parts[config['selections']['tip']]
            if abs(float(tip['dimensions'][2])-float(fairness.get('tipHeightMm',16)))>tolerance or not tip.get('tipContact'):
                raise ValueError(f'{assembly_id} 必须使用统一高度的一体陀尖，原13mm底座不能参与正式比较。')
            self.specs[key]=spec
        return self.specs[key]

    def asset_snapshot(self):
        """Hash and freeze the exact catalog, CAD properties and loaded meshes."""
        manifests=[(self.plan_root/path).resolve() for path in self.plan.get('researchManifests',[])]
        inputs={}
        for library in self.libraries.values():
            for path,raw in library.input_assets().items():
                if path in inputs and inputs[path]!=raw:
                    raise ValueError(f'实验预载期间资产发生变化：{path}，请重新开始以避免混合物性。')
                inputs[path]=raw
        files={}
        for path,raw in inputs.items():
            if path.is_relative_to(self.public_root.resolve()):
                logical='public/'+path.relative_to(self.public_root.resolve()).as_posix()
            else:
                parents=[(index,m.parent) for index,m in enumerate(manifests) if path.is_relative_to(m.parent)]
                if not parents:
                    raise ValueError(f'无法定位研究资产快照路径：{path}')
                index,parent=max(parents,key=lambda pair:len(pair[1].parts))
                logical=f'research/{index}/'+path.relative_to(parent).as_posix()
            files[logical]=raw
        proxies={}
        for spec in self.specs.values():
            for info in spec.collision_info:
                for report in info.get('partitions',[info]):
                    if report.get('method') in ('coacd','cad-loft-outer'):
                        key=report['cacheKey'];expected=report['geometryHash']
                        if key in proxies and proxies[key]!=expected:
                            raise ValueError('同一碰撞策略产生不同实际凸几何，拒绝混合实验。')
                        proxies[key]=expected
        for key,expected in sorted(proxies.items()):
            files[f'experiments/cache/collision/{key}.npz']=cache_artifact(key,expected)
        entries=[{'path':path,'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)} for path,raw in sorted(files.items())]
        policies=[{'assemblyId':identifier,'policy':self.collision_policies[model_key],'policyHash':model_key,'actualContactGeometry':contact_geometry_summary(spec)} for (identifier,model_key),spec in sorted(self.specs.items())]
        return {'assetHash':digest({'files':entries,'assemblyCollisionPolicies':policies}),'files':entries,'convexGeometries':[{'cacheKey':key,'geometryHash':value} for key,value in sorted(proxies.items())],'assemblyCollisionPolicies':policies,'note':'Hashes cover exact loaded catalog/property/contact-profile/mesh bytes, per-assembly explicit policies AND the actual accepted convex-cache arrays. Collision proxies never supply mass properties.'},files

    def scenarios(self):
        plan=self.plan
        for pairing,seed,swapped,directions,resource,collision in itertools.product(plan['pairings'],plan.get('seeds',[1]),plan.get('swapSides',[False,True]),plan.get('spinDirections',[[1,1],[1,-1]]),plan.get('resourceModes',['same-rpm']),plan.get('collisionModels',[{'method':'convex'}])):
            if resource not in ('same-rpm','same-spin-energy','same-angular-momentum'):
                raise ValueError(f'不支持发射资源规则 {resource}')
            rng=np.random.default_rng(int(seed))
            phases=rng.uniform(0,360,2).tolist()
            ids=[pairing['a'],pairing['b']]
            launches=[]
            specs=[self.spec(assembly_id,collision_for(collision,assembly_id)) for assembly_id in ids]
            defaults={'rpm':6000,'speed':.45,'tilt':8.,'tiltAzimuth':0.,'nutation':.5,**plan.get('launchDefaults',{})}
            # Fixed order + fresh per-seed generator gives common random numbers
            # across candidates, resources, directions and left/right exchanges.
            # RPM is a shared resource draw; the other draws follow identity.
            jitter=plan.get('launchJitter',{})
            target_rpm=float(rng.uniform(*jitter['rpm'])) if 'rpm' in jitter else float(defaults['rpm'])
            role_defaults=[dict(defaults),dict(defaults)]
            for field in ('speed','tilt','tiltAzimuth','nutation','heightMm'):
                if field in jitter:
                    for launch in role_defaults:
                        launch[field]=float(rng.uniform(*jitter[field]))
            reference_id=plan.get('resourceReference')
            if resource!='same-rpm' and not reference_id:
                raise ValueError('同能量/角动量实验必须指定固定 resourceReference。')
            reference=self.spec(reference_id,collision_for(collision,reference_id)) if reference_id else None
            for role_index,spec in enumerate(specs):
                launch=dict(role_defaults[role_index])
                direction=1 if directions[role_index]>=0 else -1
                omega=target_rpm*math.pi/30
                signed_omega=direction*omega
                nutation=float(launch['nutation'])
                if resource=='same-spin-energy':
                    target=.5*reference.inertia[2,2]*omega**2
                    a=spec.inertia[2,2]
                    b=spec.inertia[0,2]*nutation
                    c=spec.inertia[0,0]*nutation**2-2*target
                    discriminant=b*b-a*c
                    if discriminant<=0:
                        raise ValueError('目标旋转能量不足以容纳初始章动扰动。')
                    signed_omega=(-b+direction*math.sqrt(discriminant))/a
                    omega=abs(signed_omega)
                elif resource=='same-angular-momentum':
                    target=reference.inertia[2,2]*omega
                    signed_omega=(direction*target-spec.inertia[0,2]*nutation)/spec.inertia[2,2]
                    omega=abs(signed_omega)
                if direction*signed_omega<0:
                    raise ValueError('指定方向的发射资源不足以容纳章动耦合，拒绝反转后静默套用原方向。')
                launch.update(rpm=omega*30/math.pi,direction=direction,phase=phases[role_index])
                if launch['rpm']>30000:
                    raise ValueError('公平资源条件超过30,000RPM上限，拒绝静默截断。')
                launches.append(launch)
            if swapped:
                ids.reverse();launches.reverse()
            distance=float(plan.get('launchDistanceM',.105))
            for slot,launch in enumerate(launches):
                launch.update(x=-distance if slot==0 else distance,y=0.,angle=0. if slot==0 else 180.)
            item={'assemblyIds':ids,'pairing':pairing,'seed':int(seed),'swapped':bool(swapped),'directions':directions,'resourceMode':resource,'collisionGeometry':collision,'launches':launches,'launchJitter':jitter,'resourceReferenceRpm':target_rpm,'arena':plan['arena'],'simulationPrecision':plan.get('simulationPrecision',{'preset':'preview'}),'diagnosticsLevel':plan.get('diagnosticsLevel','none')}
            if 'internalRingContactFilter' in plan:
                item['internalRingContactFilter']=dict(plan['internalRingContactFilter'])
            if 'collisionByAssembly' in collision:
                item['collisionByAssembly']=collision['collisionByAssembly']
                item['actualContactGeometryByAssembly']={identifier:contact_geometry_summary(self.spec(identifier,policy)) for identifier,policy in collision['collisionByAssembly'].items()}
            item['effectiveRules']=dict(self.rules)
            item['matchId']=digest(item)[:24]
            yield item

    def run_match(self,scenario):
        started=time.perf_counter()
        record={'matchId':scenario['matchId'],'scenario':scenario,'status':'complete','engineVersion':mujoco.__version__,'platform':platform.platform()}
        simulation=None
        try:
            specs=[self.spec(identifier,collision_for(scenario['collisionGeometry'],identifier)) for identifier in scenario['assemblyIds']]
            compile_start=time.perf_counter()
            simulation=NativeBattle(specs,scenario['launches'],scenario['arena'],precision=scenario['simulationPrecision'],diagnostics_level=scenario.get('diagnosticsLevel','none'),internal_ring_contact_filter=scenario.get('internalRingContactFilter'))
            compile_seconds=time.perf_counter()-compile_start
            state=simulation.snapshot()
            initial=state
            max_energy=state['energy']
            initial_kinetic=sum(sum(row.values()) for row in simulation._kinetic_components())
            energy_limit=self.rules['energyGrowthAbsoluteJ']+self.rules['energyGrowthFraction']*initial_kinetic
            energy_failure=None
            maximum_sample_gap=0.
            stop_since=[None]*len(specs)
            topple_since=[None]*len(specs)
            outcome=None
            while state['time']<self.rules['timeoutSeconds']-1e-9:
                amount=min(self.rules['sampleIntervalSeconds'],self.rules['timeoutSeconds']-state['time'])
                if amount<1e-5:
                    break
                previous_time=state['time']
                state=simulation.advance(amount)
                maximum_sample_gap=max(maximum_sample_gap,state['time']-previous_time)
                max_energy=max(max_energy,state['energy'])
                if max_energy-initial['energy']>energy_limit:
                    energy_failure=state['time']
                    outcome={'reason':'numerical-energy-growth','time':state['time'],'loserIndices':[]}
                    break
                if state.get('result'):
                    outcome=dict(state['result'])
                    break
                losers=[]
                reasons=[]
                for index,body in enumerate(state['bodies']):
                    spin_rpm=(np.linalg.norm(body['angularVelocity'])*30/math.pi if self.rules['spinMetric']=='total' else abs(body['rpm']))
                    if spin_rpm<self.rules['spinStopRpm']:
                        if stop_since[index] is None:stop_since[index]=state['time']
                        if state['time']-stop_since[index]>=self.rules['spinStopHoldSeconds']:
                            losers.append(index);reasons.append('spin-stop')
                    else:stop_since[index]=None
                    if self.rules['toppleEnabled'] and body['toppled']:
                        if topple_since[index] is None:topple_since[index]=state['time']
                        if state['time']-topple_since[index]>=self.rules['toppleHoldSeconds']:
                            losers.append(index);reasons.append('topple')
                    else:topple_since[index]=None
                if losers:
                    outcome={'reason':'+'.join(sorted(set(reasons))),'time':state['time'],'loserIndices':sorted(set(losers))}
                    break
            if outcome is None:
                outcome={'reason':'timeout','time':state['time'],'loserIndices':[]}
            losers=outcome['loserIndices']
            winner_indices=[] if not losers or len(losers)==len(specs) else [index for index in range(len(specs)) if index not in losers]
            outcome.update(winnerIds=[scenario['assemblyIds'][index] for index in winner_indices],loserIds=[scenario['assemblyIds'][index] for index in losers],draw=not winner_indices)
            validation={'rule':'sampled-total-energy-growth-v1','valid':energy_failure is None,'initialTotalEnergyJ':initial['energy'],'initialKineticEnergyJ':initial_kinetic,'absoluteToleranceJ':self.rules['energyGrowthAbsoluteJ'],'fractionalTolerance':self.rules['energyGrowthFraction'],'allowedGrowthJ':energy_limit,'peakSampledTotalEnergyJ':max_energy,'peakSampledGrowthJ':max_energy-initial['energy'],'requestedSampleIntervalSeconds':self.rules['sampleIntervalSeconds'],'actualMaximumSampleGapSeconds':maximum_sample_gap,'firstExceededTimeSeconds':energy_failure,'scope':'Snapshot samples only; not a bound over every native integration step. Applies to battle runs without external added work.'}
            if energy_failure is not None:
                outcome.update(winnerIds=[],loserIds=[],draw=False)
                record.update(status='error',error={'type':'EnergyGrowthLimit','message':'Sampled total-energy growth exceeded the absolute plus initial-kinetic-energy-relative tolerance; no winner is assigned.'})
            record.update(outcome=outcome,initial=initial,final=state,energyValidation=validation,peakEnergyRatio=max_energy/initial['energy'] if initial['energy']>0 else None,compileSeconds=compile_seconds,simulationSeconds=state['time'],nativeSteps=simulation.steps)
        except Exception as error:
            record.update(status='error',outcome={'reason':'solver-or-setup-error','winnerIds':[],'loserIds':[],'draw':False},error={'type':type(error).__name__,'message':str(error),'traceback':traceback.format_exc(limit=5)})
        finally:
            if simulation is not None:
                simulation.close()
        record['wallSeconds']=time.perf_counter()-started
        return record


def summary(records):
    return summarize(records)


def main():
    parser=argparse.ArgumentParser(description='陀螺原生物理可恢复批量对战')
    parser.add_argument('command',choices=['plan','run'])
    parser.add_argument('plan',type=Path)
    parser.add_argument('--public-root',type=Path,default=APP_ROOT/'public')
    parser.add_argument('--output',type=Path)
    parser.add_argument('--limit',type=int,default=0)
    parser.add_argument('--retry-errors',action='store_true')
    args=parser.parse_args()
    plan=json.loads(args.plan.read_text(encoding='utf-8'))
    experiment=Experiment(plan,args.public_root,args.plan.resolve().parent)
    scenarios=list(experiment.scenarios())
    if len({item['matchId'] for item in scenarios})!=len(scenarios):
        raise ValueError('计划包含重复比赛配置/seed。')
    if args.limit:
        scenarios=scenarios[:args.limit]
    plan_hash=digest(plan)
    physics_hash=code_hash()
    assets,asset_files=experiment.asset_snapshot()
    if args.command=='plan':
        print(json.dumps({'name':plan.get('name'),'planHash':plan_hash,'engineCodeHash':physics_hash,'assets':assets,'matches':len(scenarios),'assemblyIds':list(plan['assemblies']),'rules':experiment.rules,'firstScenario':scenarios[0] if scenarios else None},ensure_ascii=False,indent=2))
        return
    output=args.output or APP_ROOT/'experiments/runs'/plan.get('name','headless-v1')
    output.mkdir(parents=True,exist_ok=True)
    manifest_path=output/'run.json'
    run={'planHash':plan_hash,'engineCodeHash':physics_hash,'engineVersion':mujoco.__version__,'assets':assets,'plan':plan,'effectiveRules':experiment.rules,'energyValidationRule':'sampled-total-energy-growth-v1'}
    if manifest_path.exists():
        previous=json.loads(manifest_path.read_text(encoding='utf-8'))
        if previous['planHash']!=plan_hash or previous['engineCodeHash']!=physics_hash or previous.get('assets',{}).get('assetHash')!=assets['assetHash']:
            raise ValueError('输出目录的计划/引擎代码/CAD资产不同，请使用新目录，避免混合不可复现记录。')
    else:
        manifest_path.write_text(json.dumps(run,ensure_ascii=False,indent=2),encoding='utf-8')
        with zipfile.ZipFile(output/'source_snapshot.zip','w',zipfile.ZIP_DEFLATED) as archive:
            for path in sorted((APP_ROOT/'backend').rglob('*.py')):archive.write(path,str(path.relative_to(APP_ROOT)))
            archive.write(APP_ROOT/'requirements-native.txt','requirements-native.txt')
            archive.write(APP_ROOT/'experiments/plan.schema.json','experiments/plan.schema.json')
        frozen_plan=json.loads(canonical(plan))
        if frozen_plan.get('researchManifests'):
            frozen_plan['researchManifests']=[f'../research/{index}/{Path(path).name}' for index,path in enumerate(plan['researchManifests'])]
        with zipfile.ZipFile(output/'asset_snapshot.zip','w',zipfile.ZIP_DEFLATED) as archive:
            for logical,raw in sorted(asset_files.items()):archive.writestr(logical,raw)
            archive.writestr('plans/frozen-plan.json',json.dumps(frozen_plan,ensure_ascii=False,indent=2))
            archive.writestr('asset-manifest.json',json.dumps(assets,ensure_ascii=False,indent=2))
    log=output/'results.jsonl'
    records=read_completed(log)
    with log.open('a',encoding='utf-8') as stream:
        for position,scenario in enumerate(scenarios,1):
            existing=records.get(scenario['matchId'])
            if existing and not (args.retry_errors and existing['status']=='error'):
                continue
            row=experiment.run_match(scenario)
            row.update(planHash=plan_hash,engineCodeHash=physics_hash,assetHash=assets['assetHash'])
            stream.write(canonical(row)+'\n');stream.flush()
            import os
            os.fsync(stream.fileno())
            records[row['matchId']]=row
            print(json.dumps({'progress':position,'total':len(scenarios),'matchId':row['matchId'],'status':row['status'],'outcome':row['outcome'],'wallSeconds':row['wallSeconds']},ensure_ascii=False),flush=True)
            (output/'summary.json').write_text(json.dumps(summary(records.values()),ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(summary(records.values()),ensure_ascii=False,indent=2))
