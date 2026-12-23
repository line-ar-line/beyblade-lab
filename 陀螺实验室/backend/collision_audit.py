"""Offline, seeded union-occupancy audit; not required by the live engine.

The summed volumes of overlapping convex pieces are not a union volume. This
module samples the *union*, compares it with the closed source mesh, and reports
both false fill and missing solid separately, including the outer attack band.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import time

import numpy as np

from .collision import CollisionOptions, decompose, weld_mesh


def wilson_interval(positive, total, z=1.959963984540054):
    if not total:
        return [None, None]
    proportion=positive/total
    denominator=1+z*z/total
    center=(proportion+z*z/(2*total))/denominator
    half=z*np.sqrt(proportion*(1-proportion)/total+z*z/(4*total*total))/denominator
    return [max(0.,float(center-half)),min(1.,float(center+half))]


def convex_union_contains(pieces, points, tolerance_mm=1e-7):
    """Halfspace membership, avoiding ray casts for each convex block."""
    from scipy.spatial import ConvexHull
    points=np.asarray(points,dtype=float).reshape(-1,3)
    occupied=np.zeros(len(points),dtype=bool)
    for vertices,_ in pieces:
        equations=ConvexHull(vertices).equations
        pending=np.flatnonzero(~occupied)
        for offset in range(0,len(pending),4096):
            indices=pending[offset:offset+4096]
            occupied[indices]=np.all(points[indices]@equations[:,:3].T+equations[:,3]<=tolerance_mm,axis=1)
    return occupied


def convex_union_ray_blocked(pieces,points,directions):
    """Whether an outward ray enters any convex block at a positive distance."""
    from scipy.spatial import ConvexHull
    blocked=np.zeros(len(points),dtype=bool)
    for vertices,_ in pieces:
        equations=ConvexHull(vertices).equations
        pending=np.flatnonzero(~blocked)
        for offset in range(0,len(pending),2048):
            indices=pending[offset:offset+2048]
            numerator=points[indices]@equations[:,:3].T+equations[:,3]
            denominator=directions[indices]@equations[:,:3].T
            parallel=np.abs(denominator)<1e-12
            miss=np.any(parallel&(numerator>1e-7),axis=1)
            crossings=np.divide(-numerator,denominator,out=np.zeros_like(numerator),where=~parallel)
            enter=np.max(np.where(denominator<-1e-12,crossings,-np.inf),axis=1)
            leave=np.min(np.where(denominator>1e-12,crossings,np.inf),axis=1)
            blocked[indices]=~miss&(leave>np.maximum(enter,0)+1e-7)
    return blocked


def occupancy_audit(vertices,faces,pieces,*,samples=50000,seed=71593,outer_radius_fraction=.7,minimum_outer_radius_mm=None):
    """Uniform Monte Carlo union comparison in the combined source/hull AABB.

    Volumetric confidence intervals describe sampling error only. They do not
    turn CoACD's requested concavity into a guaranteed contact-distance bound.
    """
    import trimesh
    started=time.perf_counter()
    vertices,faces,closed,volume=weld_mesh(vertices,faces)
    if not closed:
        raise ValueError('联合体误差审计要求闭合源网格。')
    cloud=np.concatenate([vertices]+[v for v,_ in pieces])
    lower=cloud.min(axis=0);upper=cloud.max(axis=0)
    box_volume=float(np.prod(upper-lower))
    random=np.random.default_rng(seed)
    points=random.uniform(lower,upper,(samples,3))
    source_mesh=trimesh.Trimesh(vertices=vertices,faces=faces,process=False)
    source=np.zeros(samples,dtype=bool)
    for offset in range(0,samples,4096):
        source[offset:offset+4096]=source_mesh.contains(points[offset:offset+4096])
    union=convex_union_contains(pieces,points)
    radius=float(np.linalg.norm(vertices[:,:2],axis=1).max())
    minimum_radius=radius*outer_radius_fraction if minimum_outer_radius_mm is None else float(minimum_outer_radius_mm)
    outer=np.linalg.norm(points[:,:2],axis=1)>=minimum_radius

    def region(mask):
        total=int(mask.sum())
        source_count=int(np.count_nonzero(source&mask))
        union_count=int(np.count_nonzero(union&mask))
        false_positive=int(np.count_nonzero(~source&union&mask))
        false_negative=int(np.count_nonzero(source&~union&mask))
        # Each category's indicator is sampled over the same complete box.
        scale=box_volume/samples
        def volume_stat(count):
            return {'count':count,'volumeEstimateMm3':count*scale,'volume95PercentIntervalMm3':[float(x*box_volume) for x in wilson_interval(count,samples)]}
        return {'sampleCount':total,'sourceSolid':volume_stat(source_count),'collisionUnion':volume_stat(union_count),'falseFill':volume_stat(false_positive),'missingSource':volume_stat(false_negative),'falseFillPerSourceVolumeEstimate':false_positive/source_count if source_count else None,'missingPerSourceVolumeEstimate':false_negative/source_count if source_count else None,'falseFillAmongSourceVoid':false_positive/(total-source_count) if total>source_count else None}

    return {'method':'seeded uniform points; closed-source ray containment; convex-union halfspaces','samples':samples,'seed':seed,'boundsMm':[lower.tolist(),upper.tolist()],'boundingBoxVolumeMm3':box_volume,'sourceMeshVolumeMm3':volume,'outerBand':{'minimumRadiusMm':minimum_radius,'sourceMaximumRadiusMm':radius,'radiusFraction':minimum_radius/radius},'global':region(np.ones(samples,dtype=bool)),'outerAttackBand':region(outer),'notes':['Union membership counts overlaps only once. Summed block volume is not used as a fill-error estimate.','Confidence intervals describe Monte Carlo sampling uncertainty, not source tessellation error or contact-distance error.','Outer attack band is radial, with the complete source/hull vertical range; it is not an assertion that all sampled surfaces collide in every match.'],'wallSeconds':time.perf_counter()-started}


def exposed_surface_audit(vertices,faces,pieces,*,samples=20000,seed=71594,outer_radius_fraction=.7,minimum_outer_radius_mm=None):
    """Sample exposed collision boundary, then measure distance to source surface.

    This is a sampled distance audit, not a Hausdorff bound. Internal block faces
    are rejected by an outward offset before any distance statistics are taken.
    """
    import trimesh
    from scipy.spatial import ConvexHull
    started=time.perf_counter()
    source_mesh=trimesh.Trimesh(vertices=vertices,faces=faces,process=False)
    triangles=[];normals=[]
    for block,_ in pieces:
        hull=ConvexHull(block)
        triangles.append(block[hull.simplices])
        normals.append(hull.equations[:,:3])
    triangles=np.concatenate(triangles);normals=np.concatenate(normals)
    areas=np.linalg.norm(np.cross(triangles[:,1]-triangles[:,0],triangles[:,2]-triangles[:,0]),axis=1)*.5
    random=np.random.default_rng(seed)
    selected=random.choice(len(triangles),samples,p=areas/areas.sum())
    uv=random.uniform(0,1,(samples,2));uv[:,0]=np.sqrt(uv[:,0])
    weights=np.column_stack([1-uv[:,0],uv[:,0]*(1-uv[:,1]),uv[:,0]*uv[:,1]])
    points=np.einsum('ni,nij->nj',weights,triangles[selected])
    # A 1 micrometre offset rejects buried partition faces but is much smaller
    # than the contact-scale and requested manufacturing distances.
    rays=normals[selected]
    origins=points+rays*.001
    exposed=~convex_union_contains(pieces,origins,tolerance_mm=1e-7)
    # Partition seams can have micrometre cracks. A tiny outward offset alone
    # would classify deep, unreachable internal faces as exterior. Require an
    # unobstructed normal ray all the way to infinity as an accessibility test.
    exposed&=~convex_union_ray_blocked(pieces,origins,rays)
    points=points[exposed]
    distances=np.empty(len(points))
    inside=np.empty(len(points),dtype=bool)
    for offset in range(0,len(points),2048):
        batch=points[offset:offset+2048]
        distances[offset:offset+2048]=trimesh.proximity.closest_point(source_mesh,batch)[1]
        inside[offset:offset+2048]=source_mesh.contains(batch)
    signed=np.where(inside,-distances,distances)
    minimum_radius=float(np.linalg.norm(vertices[:,:2],axis=1).max())*outer_radius_fraction if minimum_outer_radius_mm is None else float(minimum_outer_radius_mm)

    def stats(mask):
        values=distances[mask];offsets=signed[mask]
        if not len(values):return {'samples':0}
        return {'samples':len(values),'absoluteDistanceMm':{'median':float(np.median(values)),'p95':float(np.percentile(values,95)),'p99':float(np.percentile(values,99)),'sampleMaximum':float(values.max())},'outwardOffsetMm':{'p95':float(np.percentile(np.maximum(offsets,0),95)),'p99':float(np.percentile(np.maximum(offsets,0),99)),'sampleMaximum':float(np.maximum(offsets,0).max())},'inwardOffsetMm':{'p99':float(np.percentile(np.maximum(-offsets,0),99)),'sampleMaximum':float(np.maximum(-offsets,0).max())},'fractionOverPoint1Mm':float(np.mean(values>.1)),'fractionOverPoint25Mm':float(np.mean(values>.25))}

    return {'method':'piece-area-weighted surface samples; 0.001 mm offset and unobstructed outward normal ray; closest source triangles','seed':seed,'requestedSamples':samples,'exposedSamples':len(points),'global':stats(np.ones(len(points),dtype=bool)),'outerAttackBand':stats(np.linalg.norm(points[:,:2],axis=1)>=minimum_radius),'minimumOuterRadiusMm':minimum_radius,'notes':['Sample maxima and percentiles do not guarantee a Hausdorff error bound.','Normal-ray accessibility excludes buried partitions and internal cracks; it can omit a true concavity accessible only along an oblique direction.','This measures a geometric proxy offset, not a calibrated outcome or a guarantee that each sampled location is reachable by an opponent.','Coincident overlapping convex faces can be sampled more than once; the metrics are a diagnostic distribution, not exact union surface area.'],'wallSeconds':time.perf_counter()-started}


def main():
    parser=argparse.ArgumentParser(description='比较闭合源网格与凸块联合体的体积填充误差')
    parser.add_argument('mesh',type=Path)
    parser.add_argument('--quality',choices=['preview','study'],default='preview')
    parser.add_argument('--samples',type=int,default=50000)
    parser.add_argument('--seed',type=int,default=71593)
    parser.add_argument('--surface-samples',type=int,default=0)
    parser.add_argument('--minimum-outer-radius-mm',type=float)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    mesh=json.loads(args.mesh.read_text(encoding='utf-8'))
    vertices=np.asarray(mesh['positions'],dtype=float).reshape(-1,3)
    faces=np.asarray(mesh['indices'],dtype=np.int32).reshape(-1,3)
    pieces,report=decompose(vertices,faces,CollisionOptions.parse({'method':'coacd','quality':args.quality}))
    audit=occupancy_audit(vertices,faces,pieces,samples=args.samples,seed=args.seed,minimum_outer_radius_mm=args.minimum_outer_radius_mm)
    result={'decomposition':report,'occupancy':audit}
    if args.surface_samples:
        result['exposedSurface']=exposed_surface_audit(vertices,faces,pieces,samples=args.surface_samples,seed=args.seed+1,minimum_outer_radius_mm=args.minimum_outer_radius_mm)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
