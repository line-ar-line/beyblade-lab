"""Fine angular convex slices of actual sampled CAD loft sections.

This strategy is explicit and requires a trusted CAD profile. It never guesses
the outside of a generic STL, nor treats the four construction wires as ruled
faces when the source BRep is a smoothly interpolated loft.
"""
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import time

import numpy as np
import scipy
from scipy.spatial import ConvexHull

from .collision import DEFAULT_CACHE, decompose, source_hash


def _convex(vertices):
    hull=ConvexHull(vertices)
    faces=hull.simplices.copy()
    triangle=vertices[faces]
    inward=np.einsum('ij,ij->i',np.cross(triangle[:,1]-triangle[:,0],triangle[:,2]-triangle[:,0]),hull.equations[:,:3])<0
    faces[inward]=faces[inward][:,[0,2,1]]
    mapping=np.full(len(vertices),-1,dtype=np.int32)
    mapping[hull.vertices]=np.arange(len(hull.vertices))
    return vertices[hull.vertices],mapping[faces]


def outer_loft_pieces(profile,cache_dir=None):
    if profile.get('units')!='mm':raise ValueError('CAD外带截面必须使用毫米。')
    angles=np.asarray(profile['anglesDegrees'],dtype=float)
    heights=np.asarray([row['zMm'] for row in profile['sections']],dtype=float)
    radii=np.asarray([row['outerRadiusMm'] for row in profile['sections']],dtype=float)
    inner=float(profile['innerRadiusMm'])
    if angles.ndim!=1 or not 13<=len(angles)<=113 or abs(angles[0])>1e-8 or abs(angles[-1]-360)>1e-8 or np.any(np.diff(angles)<=0):
        raise ValueError('外带角度需从0到360闭合并严格递增，12–112片。')
    if heights.ndim!=1 or not 2<=len(heights)<=64 or np.any(np.diff(heights)<=0) or np.ptp(heights)>50:
        raise ValueError('外带实际CAD截面需按Z严格递增，2–64层。')
    if radii.shape!=(len(heights),len(angles)) or not np.isfinite(radii).all() or not np.isfinite(heights).all() or not np.isfinite(angles).all() or not np.isfinite(inner) or not 1<=inner<=100 or radii.max()>150 or np.any(radii<=inner) or np.max(np.abs(radii[:,0]-radii[:,-1]))>1e-6:
        raise ValueError('外带截面半径/闭合数据无效。')
    profile_hash=hashlib.sha256(json.dumps(profile,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
    policy={'kind':'source-cad-loft-angular-slices','version':1,'profileHash':profile_hash,'scipy':scipy.__version__}
    key=hashlib.sha256(json.dumps(policy,sort_keys=True).encode()).hexdigest()
    cache=Path(cache_dir or DEFAULT_CACHE);target=cache/f'{key}.npz'
    if target.exists():
        with np.load(target,allow_pickle=False) as saved:
            report=json.loads(str(saved['metadata']))
            pieces=[(saved[f'v{i}'],saved[f'f{i}']) for i in range(report['pieces'])]
        actual=hashlib.sha256(''.join(source_hash(v,f) for v,f in pieces).encode()).hexdigest()
        if actual!=report['geometryHash']:raise ValueError('CAD外带缓存的实际几何哈希损坏。')
        return pieces,{**report,'cacheHit':'disk'}
    started=time.perf_counter();pieces=[]
    radians=np.deg2rad(angles)
    directions=np.column_stack([np.cos(radians),np.sin(radians)])
    for sector in range(len(angles)-1):
        points=[]
        for column in [sector,sector+1]:
            points.extend(np.column_stack([directions[column]*radii[:,column,None],heights]).tolist())
            for height in [heights[0],heights[-1]]:points.append([*(directions[column]*inner),height])
        pieces.append(_convex(np.asarray(points,dtype=float)))
    report={'method':'cad-loft-outer','cacheKey':key,'geometryHash':hashlib.sha256(''.join(source_hash(v,f) for v,f in pieces).encode()).hexdigest(),'profileHash':profile_hash,'pieces':len(pieces),'vertices':sum(len(v) for v,_ in pieces),'maximumPieceVertices':max(len(v) for v,_ in pieces),'sectionCount':len(heights),'innerRadiusMm':inner,'zRangeMm':[float(heights[0]),float(heights[-1])],'scipyVersion':scipy.__version__,'policy':policy,'buildSeconds':time.perf_counter()-started,'cacheHit':False,'sourceCadValidation':profile.get('validation'),'note':'Actual sampled smooth CAD sections; one small angular convex hull per slice. No mass properties from this proxy. Native 160-vertex cap does not simplify these pieces.'}
    if report['maximumPieceVertices']>160:raise ValueError('单片顶点数超过原生160上限，不能静默简化。')
    cache.mkdir(parents=True,exist_ok=True);temporary=cache/f'.{key}.{os.getpid()}.npz'
    data={'metadata':np.asarray(json.dumps(report,sort_keys=True))}
    for index,(v,f) in enumerate(pieces):data[f'v{index}']=v;data[f'f{index}']=f
    np.savez_compressed(temporary,**data);temporary.replace(target)
    return pieces,report


def cad_loft_decompose(profile,center_mesh,options):
    outer,outer_report=outer_loft_pieces(profile)
    center_budget=options.max_pieces-len(outer)
    if center_budget<16:raise ValueError('CAD外带分片需保留至少16个中心凸块预算；建议maxPieces=128。')
    center_budget=min(32,center_budget)
    center,center_report=decompose(*center_mesh,replace(options,method='coacd',max_pieces=center_budget))
    pieces=[*center,*outer]
    return pieces,{'method':'cad-loft','pieces':len(pieces),'vertices':sum(len(v) for v,_ in pieces),'geometryHash':hashlib.sha256(''.join(source_hash(v,f) for v,f in pieces).encode()).hexdigest(),'maxPieces':options.max_pieces,'partitions':[{'name':'center',**center_report},{'name':'outer-loft',**outer_report}],'axisVoidFilledProbes':center_report['axisVoidFilledProbes'],'massPropertiesFromContactPartitions':False,'note':'Fine angular slices of true sampled CAD loft outside the specified radius; separately controlled CoACD center. CAD source mass, COM and full inertia remain unchanged.'}
