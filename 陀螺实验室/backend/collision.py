"""Deterministic, cached collision-only convex decomposition of source CAD meshes.

Mass properties are deliberately not computed from these approximate hulls.
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import asdict, dataclass
import hashlib
import importlib.metadata
import io
import json
import os
from pathlib import Path
import threading
import time

import numpy as np

CACHE_VERSION = 1
DEFAULT_CACHE = Path(__file__).resolve().parents[1] / 'experiments/cache/collision'
_RUN_LOCK = threading.Lock()
_MEMORY: OrderedDict = OrderedDict()


@dataclass(frozen=True)
class CollisionOptions:
    method: str = 'convex'
    quality: str = 'preview'
    concavity: float = .04
    max_pieces: int = 32
    max_vertices: int = 128
    resolution: int = 1500
    iterations: int = 50
    seed: int = 0
    roles: tuple[str,...] = ('ring',)

    @classmethod
    def parse(cls, value: dict | None):
        value=value or {}
        quality=value.get('quality','preview')
        if quality not in ('preview','study'):
            raise ValueError('collisionGeometry.quality 必须为 preview 或 study。')
        method=value.get('method','convex')
        if method not in ('convex','coacd','cad-loft'):
            raise ValueError('collisionGeometry.method 必须为 convex、coacd 或 cad-loft。')
        presets={'preview':(.04,32,1500,50),'study':(.02,64,3000,120)}
        threshold,pieces,resolution,iterations=presets[quality]
        threshold=float(value.get('concavity',threshold))
        pieces=int(value.get('maxPieces',128 if method=='cad-loft' else pieces))
        vertices=int(value.get('maxVertices',128))
        resolution=int(value.get('resolution',resolution))
        iterations=int(value.get('iterations',iterations))
        roles=tuple(sorted(set(value.get('roles',['ring']))))
        if not .005<=threshold<=.2 or not 2<=pieces<=128 or not 16<=vertices<=160 or not 300<=resolution<=10000 or not 10<=iterations<=300:
            raise ValueError('凸分解参数超出受控范围。')
        if not roles or any(role not in ('body','ring','cap','lock') for role in roles):
            raise ValueError('凸分解 roles 需为合法零件类别。')
        if method=='cad-loft' and roles!=('ring',):
            raise ValueError('cad-loft 目前只接受已验证的 ring 外带。')
        return cls(method,quality,threshold,pieces,vertices,resolution,iterations,int(value.get('seed',0)),roles)


def signed_volume(vertices,faces):
    center=(vertices.max(axis=0)+vertices.min(axis=0))/2
    triangle=vertices[faces]-center
    return float(np.einsum('ij,ij->i',triangle[:,0],np.cross(triangle[:,1],triangle[:,2])).sum()/6)


def weld_mesh(vertices,faces):
    vertices=np.asarray(vertices,dtype=np.float64)
    faces=np.asarray(faces,dtype=np.int32)
    tolerance=max(float(np.ptp(vertices,axis=0).max())*1e-9,1e-7)
    _,indices,inverse=np.unique(np.round(vertices/tolerance).astype(np.int64),axis=0,return_index=True,return_inverse=True)
    welded=vertices[indices]
    triangles=inverse[faces]
    triangles=triangles[(triangles[:,0]!=triangles[:,1])&(triangles[:,1]!=triangles[:,2])&(triangles[:,2]!=triangles[:,0])]
    edges=np.concatenate([triangles[:,[0,1]],triangles[:,[1,2]],triangles[:,[2,0]]])
    ordered=np.sort(edges,axis=1)
    _,inverse_edges,counts=np.unique(ordered,axis=0,return_inverse=True,return_counts=True)
    orientations=np.bincount(inverse_edges,weights=np.where(edges[:,0]<edges[:,1],1,-1))
    closed=bool(len(counts)>0 and np.all(counts==2) and np.all(orientations==0))
    volume=signed_volume(welded,triangles)
    if volume<0:
        triangles=triangles[:,[0,2,1]]
    return welded,np.asarray(triangles,dtype=np.int32),closed,abs(volume)


def mesh_contains(vertices,faces,points):
    """Solid-angle winding test for closed meshes, including cavities."""
    triangles=vertices[faces]
    result=[]
    for point in np.asarray(points).reshape(-1,3):
        a,b,c=np.moveaxis(triangles-point,1,0)
        la,lb,lc=np.linalg.norm(a,axis=1),np.linalg.norm(b,axis=1),np.linalg.norm(c,axis=1)
        numerator=np.einsum('ij,ij->i',a,np.cross(b,c))
        denominator=la*lb*lc+np.einsum('ij,ij->i',a,b)*lc+np.einsum('ij,ij->i',b,c)*la+np.einsum('ij,ij->i',c,a)*lb
        result.append(abs(float(np.arctan2(numerator,denominator).sum()))>np.pi)
    return np.asarray(result,dtype=bool)


def compound_contains(pieces,points):
    points=np.asarray(points).reshape(-1,3)
    result=np.zeros(len(points),dtype=bool)
    for vertices,faces in pieces:
        result|=mesh_contains(vertices,faces,points)
    return result


def source_hash(vertices,faces):
    digest=hashlib.sha256()
    digest.update(np.asarray(vertices,dtype='<f8').tobytes())
    digest.update(np.asarray(faces,dtype='<i4').tobytes())
    return digest.hexdigest()


def decompose(vertices,faces,options: CollisionOptions,cache_dir: Path | None=None):
    package_version=importlib.metadata.version('coacd')
    source=source_hash(vertices,faces)
    policy=asdict(options)
    key=hashlib.sha256(json.dumps({'version':CACHE_VERSION,'source':source,'policy':policy,'coacd':package_version},sort_keys=True).encode()).hexdigest()
    cache=Path(cache_dir or DEFAULT_CACHE)
    target=cache/f'{key}.npz'
    with _RUN_LOCK:
        if key in _MEMORY:
            pieces,report=_MEMORY[key]
            _MEMORY.move_to_end(key)
            return pieces,{**report,'cacheHit':'memory'}
        if target.exists():
            with np.load(target,allow_pickle=False) as saved:
                report=json.loads(str(saved['metadata']))
                pieces=[(saved[f'v{i}'],saved[f'f{i}']) for i in range(report['pieces'])]
            _remember(key,pieces,report)
            return pieces,{**report,'cacheHit':'disk'}
        vv,ff,closed,volume=weld_mesh(vertices,faces)
        if not closed or volume<=0:
            raise ValueError('CoACD 需要闭合的有向实体网格；此模型未通过边界检查，不能静默以单凸包替代。')
        import coacd
        coacd.set_log_level('warn')
        started=time.perf_counter()
        pieces=coacd.run_coacd(coacd.Mesh(vv,ff),threshold=options.concavity,max_convex_hull=options.max_pieces,preprocess_mode='off',resolution=options.resolution,mcts_nodes=12,mcts_iterations=options.iterations,mcts_max_depth=3,merge=True,decimate=True,max_ch_vertex=options.max_vertices,extrude=False,seed=options.seed)
        elapsed=time.perf_counter()-started
        if not pieces:
            raise RuntimeError('CoACD 未返回任何碰撞块。')
        pieces=[(np.asarray(v,dtype=np.float64),np.asarray(f,dtype=np.int32)) for v,f in pieces]
        hull_volume=sum(abs(signed_volume(v,f)) for v,f in pieces)
        zmin,zmax=vv[:,2].min(),vv[:,2].max()
        axis=np.array([[0.,0.,zmin+(zmax-zmin)*fraction] for fraction in [.13,.27,.41,.59,.73,.87]])
        source_axis=mesh_contains(vv,ff,axis)
        hull_axis=compound_contains(pieces,axis)
        false_axis=int(np.count_nonzero(~source_axis&hull_axis))
        geometry_digest=hashlib.sha256(''.join(source_hash(v,f) for v,f in pieces).encode()).hexdigest()
        report={'method':'coacd','packageVersion':package_version,'cacheKey':key,'sourceHash':source,'geometryHash':geometry_digest,'policy':policy,'pieces':len(pieces),'vertices':sum(len(v) for v,_ in pieces),'sourceVolumeMm3':volume,'compoundSummedVolumeMm3':hull_volume,'volumeExpansionRatio':hull_volume/volume-1,'budgetReached':len(pieces)>=options.max_pieces,'requestedConcavityGuaranteed':False,'axisVoidProbes':int(np.count_nonzero(~source_axis)),'axisVoidFilledProbes':false_axis,'decomposeSeconds':elapsed,'cacheHit':False}
        if false_axis:
            # Preserve evidence and reject this policy; a lower piece budget must
            # not turn an empty shaft into a solid collision advantage.
            raise ValueError(f'凸分解填充了 {false_axis} 个源轴孔探针，请提高 maxPieces 或降低 concavity；本次策略未被接受。')
        cache.mkdir(parents=True,exist_ok=True)
        temporary=cache/f'.{key}.{os.getpid()}.npz'
        data={'metadata':np.asarray(json.dumps(report,sort_keys=True))}
        for index,(v,f) in enumerate(pieces):
            data[f'v{index}']=v
            data[f'f{index}']=f
        np.savez_compressed(temporary,**data)
        temporary.replace(target)
        _remember(key,pieces,report)
        return pieces,report


def _remember(key,pieces,report):
    for v,f in pieces:
        v.setflags(write=False)
        f.setflags(write=False)
    _MEMORY[key]=(pieces,report)
    while len(_MEMORY)>64:
        _MEMORY.popitem(last=False)


def cache_artifact(key,expected_geometry_hash,cache_dir=None):
    """Snapshot the actual accepted convex geometry, not just its input policy."""
    target=Path(cache_dir or DEFAULT_CACHE)/f'{key}.npz'
    with _RUN_LOCK:
        raw=target.read_bytes() if target.exists() else None
        if raw is not None:
            with np.load(io.BytesIO(raw),allow_pickle=False) as saved:
                report=json.loads(str(saved['metadata']))
                pieces=[(saved[f'v{i}'],saved[f'f{i}']) for i in range(report['pieces'])]
            actual=hashlib.sha256(''.join(source_hash(v,f) for v,f in pieces).encode()).hexdigest()
            if actual==expected_geometry_hash and report['geometryHash']==actual:
                return raw
        if key not in _MEMORY:
            raise ValueError(f'实际凸几何 {key} 的缓存缺失或已改变；拒绝仅凭seed重建后混入旧实验。')
        pieces,report=_MEMORY[key]
        actual=hashlib.sha256(''.join(source_hash(v,f) for v,f in pieces).encode()).hexdigest()
        if actual!=expected_geometry_hash:
            raise ValueError('实际凸几何哈希与装配记录不一致，不能生成可复现快照。')
        data={'metadata':np.asarray(json.dumps(report,sort_keys=True))}
        for index,(vertices,faces) in enumerate(pieces):
            data[f'v{index}']=vertices;data[f'f{index}']=faces
        output=io.BytesIO();np.savez_compressed(output,**data)
        return output.getvalue()
