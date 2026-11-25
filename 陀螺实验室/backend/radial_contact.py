"""Bounded-cost contact layers for a trusted solid surface of revolution.

Each pair of successive heights is a *separate* convex frustum. A horizontal
ledge at repeated Z starts the next layer at the larger radius; no hull bridges
from a lower sphere pole to a raised outer ring. CAD mass properties are unused.
"""
from __future__ import annotations

import hashlib
import json

import numpy as np

from .collision import signed_volume, source_hash


def radial_layers(metadata):
    if metadata.get('units')!='mm' or metadata.get('revolvedSolid') is not True:
        raise ValueError('分层接触只接受以毫米描述的实心轴对称原 CAD 剖面。')
    profile=np.asarray(metadata.get('profile'),dtype=float)
    sides=int(metadata.get('ringSides',64))
    if profile.ndim!=2 or profile.shape[1]!=2 or not 3<=len(profile)<=160 or not np.isfinite(profile).all():
        raise ValueError('接触径向剖面必须为有限的 [radiusMm,zMm] 列表。')
    if not 24<=sides<=78 or np.any(profile[:,0]<0) or np.any(np.diff(profile[:,1])<-1e-9) or profile[:,0].max()>30 or np.ptp(profile[:,1])>50:
        raise ValueError('接触剖面半径、层高或圆周细分超出受控范围。')
    if abs(profile[0,0])>1e-7:
        raise ValueError('实心接触剖面必须从底部轴线开始，不能填掉内孔。')
    angles=np.arange(sides)*2*np.pi/sides
    directions=np.column_stack([np.cos(angles),np.sin(angles)])
    pieces=[]
    for (radius0,z0),(radius1,z1) in zip(profile,profile[1:]):
        if z1-z0<=1e-9:
            continue
        circles=[];rings=[]
        for radius,z in [(radius0,z0),(radius1,z1)]:
            if radius<1e-9:
                rings.append([len(circles)])
                circles.append([0.,0.,z])
            else:
                rings.append(list(range(len(circles),len(circles)+sides)))
                circles.extend(np.column_stack([directions*radius,np.full(sides,z)]).tolist())
        vertices=np.asarray(circles,dtype=float)
        lower,upper=rings
        triangles=[]
        for index in range(sides):
            after=(index+1)%sides
            a=lower[index] if len(lower)>1 else lower[0]
            b=lower[after] if len(lower)>1 else lower[0]
            c=upper[after] if len(upper)>1 else upper[0]
            d=upper[index] if len(upper)>1 else upper[0]
            if a!=b:triangles.append([a,b,c])
            if c!=d:triangles.append([a,c,d])
        for ring,reverse in [(lower,True),(upper,False)]:
            if len(ring)>1:
                for index in range(1,len(ring)-1):
                    face=[ring[0],ring[index],ring[index+1]]
                    triangles.append(face[::-1] if reverse else face)
        faces=np.asarray(triangles,dtype=np.int32)
        if signed_volume(vertices,faces)<0:faces=faces[:,[0,2,1]]
        pieces.append((vertices,faces))
    if not pieces:
        raise ValueError('接触剖面没有非零高度的实体层。')
    policy={'method':'radial-layers','ringSides':sides,'profileMm':profile.tolist()}
    return pieces,{'method':'radial-layers','pieces':len(pieces),'vertices':sum(len(v) for v,_ in pieces),'geometryHash':hashlib.sha256(''.join(source_hash(v,f) for v,f in pieces).encode()).hexdigest(),'profileHash':hashlib.sha256(json.dumps(policy,sort_keys=True,separators=(',',':')).encode()).hexdigest(),'ringSides':sides,'sourceZRangeMm':[float(profile[0,1]),float(profile[-1,1])],'sourceProfileChordErrorMm':metadata.get('maximumCurveChordErrorMm'),'maximumInscribedPolygonRadialErrorMm':metadata.get('maximumInscribedPolygonRadialErrorMm'),'cadSupportValidation':metadata.get('supportValidation'),'massPropertiesFromContactLayers':False,'note':'Separate horizontal convex frusta preserve repeated-height ledges. Original CAD properties supply mass, COM and full inertia.'}
