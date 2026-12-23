"""Matched launches at study precision and half-step/half-angle refinements."""
from __future__ import annotations

import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import time
import zipfile

import mujoco
import numpy as np

from .runner import APP_ROOT, Experiment, canonical, code_hash, digest, read_completed
from ..precision import SimulationPrecision


def compare_levels(records,level_count):
    grouped={}
    for row in records:
        grouped.setdefault(row['baseMatchId'],{})[row['convergenceLevel']]=row
    comparisons=[]
    for lower in range(level_count-1):
        pairs=[]
        for match_id,levels in grouped.items():
            a=levels.get(lower);b=levels.get(lower+1)
            if not a or not b or a['status']!='complete' or b['status']!='complete':continue
            same_time=abs(a['final']['time']-b['final']['time'])<.002
            winner_agreement=(sorted(a['outcome']['winnerIds'])==sorted(b['outcome']['winnerIds']) and a['outcome']['draw']==b['outcome']['draw'])
            row={'baseMatchId':match_id,'seed':a['scenario']['seed'],'winnerAgreement':winner_agreement,'reasonAgreement':a['outcome']['reason']==b['outcome']['reason'],'outcomeTimeDifferenceSeconds':abs(a['outcome']['time']-b['outcome']['time']),'sameFinalTime':same_time,'wallTimeRatioFineOverCoarse':b['wallSeconds']/a['wallSeconds'] if a['wallSeconds'] else None,'peakEnergyRatios':[a['peakEnergyRatio'],b['peakEnergyRatio']]}
            if same_time:
                row['finalBodyDifferences']=[{'assemblyId':identifier,'positionDistanceMm':float(np.linalg.norm(np.asarray(first['position'])-second['position'])*1000),'totalRpmAbsoluteDifference':abs(first['totalRpm']-second['totalRpm']),'tiltAbsoluteDifferenceDegrees':abs(first['tilt']-second['tilt'])} for identifier,first,second in zip(a['scenario']['assemblyIds'],a['final']['bodies'],b['final']['bodies'])]
            pairs.append(row)
        comparisons.append({'levels':[lower,lower+1],'validMatchedPairs':len(pairs),'winnerAgreementRate':sum(row['winnerAgreement'] for row in pairs)/len(pairs) if pairs else None,'reasonAgreementRate':sum(row['reasonAgreement'] for row in pairs)/len(pairs) if pairs else None,'independentSeeds':len({row['seed'] for row in pairs}),'pairs':pairs})
    return {'method':'Identical seeded phase, launch jitter, side, spin, opponent and collision proxy; native study single steps; jointly halve base timestep, angle and contact-travel limits','records':sum(len(item) for item in grouped.values()),'errors':sum(row['status']!='complete' for levels in grouped.values() for row in levels.values()),'comparisons':comparisons,'interpretation':['Agreement is a paired sensitivity result on the tested launches, not proof that every chaotic battle trajectory or winner has converged.','Winner and finish reason are compared separately. Continuous final states are compared only when both states have the same simulated time.','Three levels allow checking whether changes shrink; two levels alone can only detect sensitivity. Collision-proxy and contact-law errors require separate audits.']}


def main():
    parser=argparse.ArgumentParser(description='相同发射条件下的步长/转角减半收敛敏感性试验')
    parser.add_argument('plan',type=Path)
    parser.add_argument('--public-root',type=Path,default=APP_ROOT/'public')
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--levels',type=int,choices=[2,3],default=2)
    parser.add_argument('--limit',type=int,default=0,help='Base launch scenarios, before multiplying by precision levels')
    parser.add_argument('--retry-errors',action='store_true')
    args=parser.parse_args()
    plan=json.loads(args.plan.read_text(encoding='utf-8'))
    experiment=Experiment(plan,args.public_root,args.plan.resolve().parent)
    scenarios=list(experiment.scenarios())
    if args.limit:scenarios=scenarios[:args.limit]
    base=SimulationPrecision.parse({**plan.get('simulationPrecision',{}),'preset':'study'})
    precisions=[]
    for level in range(args.levels):
        settings=base.to_dict()
        for field in ('baseTimestep','maxAngleStepDegrees','minContactScaleMm'):settings[field]/=2**level
        SimulationPrecision.parse(settings)
        precisions.append(settings)
    assets,asset_files=experiment.asset_snapshot()
    physics_hash=code_hash()
    manifest={'kind':'matched-precision-sensitivity-v1','plan':plan,'engineCodeHash':physics_hash,'engineVersion':mujoco.__version__,'assets':assets,'precisions':precisions,'baseMatchIds':[item['matchId'] for item in scenarios]}
    manifest['runHash']=digest(manifest)
    output=args.output;output.mkdir(parents=True,exist_ok=True)
    target=output/'run.json'
    if target.exists():
        if json.loads(target.read_text(encoding='utf-8')).get('runHash')!=manifest['runHash']:
            raise ValueError('收敛目录的源代码、CAD资产、计划或精度不同；请使用新目录。')
    else:
        target.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
        with zipfile.ZipFile(output/'source_snapshot.zip','w',zipfile.ZIP_DEFLATED) as archive:
            for path in sorted((APP_ROOT/'backend').rglob('*.py')):archive.write(path,str(path.relative_to(APP_ROOT)))
            for path in [APP_ROOT/'requirements-native.txt',APP_ROOT/'experiments/plan.schema.json']:archive.write(path,str(path.relative_to(APP_ROOT)))
        with zipfile.ZipFile(output/'asset_snapshot.zip','w',zipfile.ZIP_DEFLATED) as archive:
            for logical,raw in sorted(asset_files.items()):archive.writestr(logical,raw)
    records=read_completed(output/'results.jsonl')
    started=time.perf_counter()
    with (output/'results.jsonl').open('a',encoding='utf-8') as stream:
        for scenario in scenarios:
            for level,precision in enumerate(precisions):
                current=deepcopy(scenario)
                current.update(baseMatchId=scenario['matchId'],convergenceLevel=level,simulationPrecision=precision)
                current['matchId']=digest(current)[:24]
                previous=records.get(current['matchId'])
                if previous and not (args.retry_errors and previous['status']=='error'):continue
                row=experiment.run_match(current)
                row.update(baseMatchId=scenario['matchId'],convergenceLevel=level,runHash=manifest['runHash'],engineCodeHash=physics_hash,assetHash=assets['assetHash'])
                records[row['matchId']]=row
                stream.write(canonical(row)+'\n');stream.flush();os.fsync(stream.fileno())
                report=compare_levels(records.values(),args.levels)
                (output/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
                print(json.dumps({'baseMatchId':scenario['matchId'],'level':level,'status':row['status'],'outcome':row['outcome'],'wallSeconds':row['wallSeconds'],'elapsedWallSeconds':time.perf_counter()-started},ensure_ascii=False),flush=True)
    report=compare_levels(records.values(),args.levels)
    (output/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
