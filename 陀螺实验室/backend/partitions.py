"""CAD boolean partitions keep collision detail budgets on outer attack faces."""
from dataclasses import replace
import hashlib
import time

from .collision import CollisionOptions, decompose, source_hash


def partitioned_decompose(components,options:CollisionOptions):
    centers=[item for item in components if item[0]['name']=='center']
    sectors=sorted([item for item in components if item[0]['name'].startswith('sector-')],key=lambda item:item[0]['name'])
    if len(centers)!=1 or len(sectors)<3 or len(centers)+len(sectors)!=len(components):
        raise ValueError('CAD碰撞分区必须是一个center和至少三个已闭合外扇区。')
    budget=options.max_pieces
    center_budget=16 if budget<64 else 32
    if budget<center_budget+len(sectors):
        raise ValueError(f'CAD分区碰撞至少需要 {center_budget+len(sectors)} 块预算，当前 maxPieces={budget}。')
    base,extra=divmod(budget-center_budget,len(sectors))
    items=[(centers[0],center_budget)]+[(item,base+(index<extra)) for index,item in enumerate(sectors)]
    started=time.perf_counter();pieces=[];reports=[]
    for (metadata,vertices,faces),allocated in items:
        policy=replace(options,max_pieces=int(allocated))
        current,report=decompose(vertices,faces,policy)
        pieces.extend(current)
        reports.append({'name':metadata['name'],'allocatedPieces':int(allocated),'sourceMeshSha256':metadata['sha256'],**report})
    return pieces,{'method':'cad-partitioned-coacd','pieces':len(pieces),'vertices':sum(len(v) for v,_ in pieces),'geometryHash':hashlib.sha256(''.join(source_hash(v,f) for v,f in pieces).encode()).hexdigest(),'maxPieces':budget,'partitionCount':len(components),'partitions':reports,'decomposeOrCacheSeconds':time.perf_counter()-started,'requestedConcavityGuaranteed':False,'axisVoidFilledProbes':sum(item['axisVoidFilledProbes'] for item in reports),'compoundSummedVolumeMm3':sum(item['compoundSummedVolumeMm3'] for item in reports),'summedVolumesIncludeOverlaps':True,'massPropertiesFromContactPartitions':False,'note':'Source CAD boolean partitions allocate a separate center budget and distribute the remaining budget over closed outer sectors. Overlapping hull volumes are not a union error estimate.'}
