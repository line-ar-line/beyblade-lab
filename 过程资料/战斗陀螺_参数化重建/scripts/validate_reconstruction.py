#!/usr/bin/env python3
"""Independent STEP readback and bidirectional mesh sampling comparison."""
from pathlib import Path
import argparse,json,hashlib
import numpy as np
import cadquery as cq
import trimesh
from OCP.BRepBndLib import BRepBndLib
from OCP.Bnd import Bnd_Box

OUT=Path(__file__).resolve().parents[1]
ROOT=OUT.parent


def to_mesh(shape,tol=.001,angle=.04):
    verts,faces=shape.tessellate(tol,angle)
    return trimesh.Trimesh(vertices=[v.toTuple() for v in verts],faces=faces,process=True)


def describe_dist(points,target):
    distances=[]
    for i in range(0,len(points),500):
        _,dist,_=trimesh.proximity.closest_point(target,points[i:i+500])
        distances.extend(dist)
    a=np.array(distances)
    k=int(np.argmax(a))
    return {'samples':len(a),'max_mm':float(a.max()),'p99_mm':float(np.quantile(a,.99)),
            'p95_mm':float(np.quantile(a,.95)),'mean_mm':float(a.mean()),
            'max_at_xyz_mm':points[k].tolist(),'sample_count_above_0_05_mm':int((a>.05).sum())}


def validate(i):
    source=next((ROOT/'战斗陀螺_stls').glob(f'obj_{i}_*.stl'))
    f=json.loads((ROOT/f'战斗陀螺_重建图纸/analysis/part_{i:02d}_features.json').read_text())
    origin=np.array(f['origin'],dtype=float)
    if 'axis_center_offset_xy' in f:origin[:2]+=np.array(f['axis_center_offset_xy'])
    if 'fitted_axis_origin_original' in f:origin=np.array(f['fitted_axis_origin_original'])
    mesh=trimesh.load_mesh(source);mesh.apply_translation(-origin)
    path=OUT/f'STEP/part_{i:02d}_rebuilt.step'
    s=cq.importers.importStep(str(path)).val()
    bb=Bnd_Box();BRepBndLib.AddOptimal_s(s.wrapped,bb,False,False)
    bounds=np.array(bb.Get()).reshape(2,3)
    rebuilt=to_mesh(s)
    np.random.seed(100+i)
    points1,_=trimesh.sample.sample_surface(mesh,5000,seed=100+i)
    points1=np.vstack([mesh.vertices,points1])
    points2,_=trimesh.sample.sample_surface(rebuilt,10000,seed=200+i)
    results={'part':i,'units':'mm','source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
      'source_origin_translated_to_zero':origin.tolist(),'step_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
      'step_valid':s.isValid(),'step_solid_count':len(s.Solids()),'step_dimensions_xyz_mm':(bounds[1]-bounds[0]).tolist(),
      'source_volume_mm3':float(abs(mesh.volume)),'rebuilt_volume_mm3':s.Volume(),
      'volume_change_percent':100*(s.Volume()-abs(mesh.volume))/abs(mesh.volume),
      'source_to_rebuilt':describe_dist(points1,rebuilt),'rebuilt_to_source':describe_dist(points2,mesh),
      'comparison_method':'Source vertices + 5000 source surface samples, 10000 rebuilt surface samples; closest triangle distances. STEP meshed at linear tolerance 0.001 mm / angular tolerance 0.04 rad. Sampled maxima are not a certified global Hausdorff bound. Intended symmetry and fillet changes can exceed STL tessellation differences.',
      'solidworks_tested':False}
    (OUT/f'validation/part_{i:02d}_comparison.json').write_text(json.dumps(results,ensure_ascii=False,indent=2)+'\n')
    rebuilt.export(OUT/f'validation/part_{i:02d}_preview.stl')
    print(json.dumps(results,ensure_ascii=False),flush=True)
    return results

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--parts',default='1,2,3,4,5,6');a=parser.parse_args()
    for i in map(int,a.parts.split(',')):validate(i)
