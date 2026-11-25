#!/usr/bin/env python3
"""Sculpted outer rings with swept, variable-section wings.

Reference: visual study of Dran Strike metal.stl exterior only.
Interfaces: exact central solid from the user's print-verified part 2.
Units: mm. Closed B-rep solids are exported before meshing.
"""
from pathlib import Path
import json,math,hashlib,argparse
import cadquery as cq
import numpy as np
import trimesh
from OCP.BRepBndLib import BRepBndLib
from OCP.Bnd import Bnd_Box

OUT=Path(__file__).resolve().parents[1]
ROOT=OUT.parent
SOURCE=ROOT/'战斗陀螺_参数化重建/STEP/part_02_rebuilt.step'
V=cq.Vector

# Each section: angle, outer radius, ridge height, outer shoulder height,
# underside height. Inner-radius and root heights are independently fixed.
DESIGNS=[
 {'id':'E','name':'龙脊三翼','english':'DRAGON CREST','count':3,'color':'#367ea9',
  'description':'三片隆起主翼、脊线肩部、后掠副爪与三处弧形透空，接近参考件的层叠形态。',
  'primary':[[-38,25.8,7.7,5.7,.8],[-23,28.0,8.7,6.8,1.2],[-4,30.0,10.0,8.0,2.4],[14,32.0,11.0,8.9,3.0],[28,32.0,10.8,8.7,1.7],[36,31.0,9.9,7.9,.9]],
  'secondary':[[29,25.9,5.8,4.2,.5],[43,28.5,6.5,4.9,.6],[60,29.4,7.0,5.1,.8],[73,26.0,5.1,3.9,.6]],
  'vents':[[25.25,27.0,-18,6,-1,15]],'grooves':[],
  'feature_notes':'主翼截面沿圆周变宽、抬升再收薄；副翼位于较低层，弧形通窗留出内侧连接带。'},
 {'id':'F','name':'涡轮六翼','english':'TURBINE SIX','count':6,'color':'#cf8e26',
  'description':'六片连续扭转感的立体翼，外侧肩部和斜脊交替起伏，带六个轻量窗口。',
  'primary':[[-26,25.9,7.6,5.7,.6],[-15,27.3,8.7,6.7,.9],[0,30.7,10.2,8.0,2.1],[13,31.2,9.1,6.9,1.8],[22,28,7.8,5.5,.6],[26,25.9,7.2,5.1,.5]],
  'secondary':[],
  'vents':[[25.15,26.55,-3,12,-1,15]],'grooves':[],
  'feature_notes':'每片翼包含斜底、外肩、双脊和内侧过渡面；六组等角阵列，非同截面拉伸。'},
 {'id':'G','name':'双层四爪','english':'TWIN DECK CLAW','count':4,'color':'#b65b6d',
  'description':'四组高位装甲翼与低位副爪交错，主翼脊线有凹槽，形成上下双层轮廓。',
  'primary':[[-34,25.8,7.6,5.7,.7],[-19,27.8,8.7,6.7,1.1],[-2,30.2,10.3,8.1,2.9],[12,31.7,10.7,8.5,2.1],[24,31.1,9.8,7.7,.8]],
  'secondary':[[19,25.8,5.2,3.7,.5],[32,29.4,6.2,4.5,.5],[49,30.0,6.5,4.7,.8],[62,26.1,5.0,3.4,.5]],
  'vents':[],
  'grooves':[[27.0,28.1,-13,8,8.5,15]],
  'feature_notes':'主翼最高约10.7，副翼约6.5；上下外沿错开约35度，顶部凹槽为非贯穿结构。'}
]


def point(r,a,z=0):
    a=math.radians(a);return V(r*math.cos(a),r*math.sin(a),z)


def revolve(points):
    return cq.Workplane('XZ').polyline(points).close().revolve(360,(0,0),(0,1)).val()


def wing(stations,root_top=7.45,root_bottom=2.0):
    wires=[];ri=23.8
    for angle,ro,peak,shoulder,under in stations:
        width=ro-ri
        section=[(ri,root_bottom),(ro-.9,under),(ro,under+1.1),
                 (ro-.25,shoulder),(ri+.70*width,peak),
                 (ri+.40*width,peak-.45),(ri,root_top)]
        wires.append(cq.Wire.makePolygon([point(r,angle,z) for r,z in section],close=True))
    s=cq.Solid.makeLoft(wires,ruled=False)
    if not s.isValid():raise RuntimeError('Invalid lofted wing')
    # Curvature of a loft can protrude slightly inside the first station;
    # explicitly protect the mating region instead of relying on sampling.
    return s.cut(cq.Solid.makeCylinder(23.7,22,V(0,0,-3)))


def arc_slot(ri,ro,a,b,z0,z1,r=.35):
    edges=[cq.Edge.makeThreePointArc(point(ro,a),point(ro,(a+b)/2),point(ro,b)),
           cq.Edge.makeLine(point(ro,b),point(ri,b)),
           cq.Edge.makeThreePointArc(point(ri,b),point(ri,(a+b)/2),point(ri,a)),
           cq.Edge.makeLine(point(ri,a),point(ro,a))]
    wire=cq.Wire.assembleEdges(edges)
    s=cq.Solid.extrudeLinear(wire,[],V(0,0,z1-z0)).translate((0,0,z0))
    vert=[e for e in s.Edges() if e.geomType()=='LINE' and e.BoundingBox().zlen>.1 and e.BoundingBox().xlen<1e-6 and e.BoundingBox().ylen<1e-6]
    return s.fillet(r,vert)


def rot(s,a):return s.rotate((0,0,0),(0,0,1),a)
def vol(s):return sum(abs(x.Volume()) for x in s.Solids())


def build(spec,base):
    core=base.intersect(cq.Solid.makeCylinder(24,18,V(0,0,-2)))
    carrier=revolve([[23.7,0],[24.6,.5],[25.5,1.5],[25.6,3.4],[25.1,5.0],[24,6.3],[23.7,6.3]])
    s=core.fuse(carrier)
    primary=wing(spec['primary'])
    secondary=wing(spec['secondary'],4.65,1.5) if spec['secondary'] else None
    for j in range(spec['count']):
        a=j*360/spec['count'];s=s.fuse(rot(primary,a))
        if secondary is not None:s=s.fuse(rot(secondary,a))
    print(spec['id'],'wing solids joined',flush=True)
    for slot in spec['vents']+spec['grooves']:
        cutter=arc_slot(*slot)
        for j in range(spec['count']):s=s.cut(rot(cutter,j*360/spec['count']))
    if not s.isValid() or len(s.Solids())!=1:raise RuntimeError(f'{spec["id"]}: invalid assembly')
    target=OUT/'STEP'/f'part2_{spec["id"]}_{spec["english"].lower().replace(" ","_")}.step'
    cq.exporters.export(s,str(target),exportType='STEP')
    s=cq.importers.importStep(str(target)).val()
    if not s.isValid() or len(s.Solids())!=1:raise RuntimeError('Invalid STEP readback')
    mask=cq.Solid.makeCylinder(23.5,22,V(0,0,-3))
    actual=s.intersect(mask);original=base.intersect(mask)
    missing=vol(original.cut(actual));added=vol(actual.cut(original))
    if missing>1e-7 or added>1e-7:raise RuntimeError(f'Mating surfaces changed: {missing}, {added}')
    print(spec['id'],'STEP and protected region passed',flush=True)
    vs,fs=s.tessellate(.008,.05)
    mesh=trimesh.Trimesh(vertices=[v.toTuple() for v in vs],faces=fs,process=True)
    mesh.merge_vertices(digits_vertex=6);mesh.fix_normals()
    if not mesh.is_watertight or not mesh.is_winding_consistent:raise RuntimeError('STL is not manifold')
    mesh.export(OUT/'STL'/target.with_suffix('.stl').name)
    types={}
    for face in s.Faces():types[face.geomType()]=types.get(face.geomType(),0)+1
    bb=Bnd_Box();BRepBndLib.AddOptimal_s(s.wrapped,bb,False,False);bounds=np.array(bb.Get()).reshape(2,3)
    c=s.Center();rmax=float(np.linalg.norm(mesh.vertices[:,:2],axis=1).max())
    # Basic non-triviality checks: raised surfaces, real outer wings and
    # centered mass are required for these designs.
    if mesh.bounds[1,2]<9 or rmax<30:raise RuntimeError('Expected sculpted features absent')
    if math.hypot(c.x,c.y)>1e-3:raise RuntimeError('XY center of mass moved')
    result={**spec,'step':str(target.relative_to(OUT)),
        'stl':str((OUT/'STL'/target.with_suffix('.stl').name).relative_to(OUT)),
        'dimensions_xyz_mm':(bounds[1]-bounds[0]).tolist(),
        'mesh_extents_mm':mesh.extents.tolist(),'swept_envelope_diameter_mm':2*rmax,
        'height_mm':float(mesh.bounds[1,2]),'center_region_height_mm':7.6,
        'volume_mm3':s.Volume(),'volume_change_percent':100*(s.Volume()/base.Volume()-1),
        'center_of_mass_xyz_mm':list(c.toTuple()),'surface_types':types,'face_count':len(s.Faces()),
        'valid_step':True,'solid_count':1,'stl_watertight':True,'stl_winding_consistent':True,
        'stl_triangle_count':len(mesh.faces),'protected_radius_mm':23.5,
        'protected_missing_volume_mm3':missing,'protected_added_volume_mm3':added,
        'source_sha256':hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
        'reference_scope':'Exterior design language only; no reference STL internal features used.',
        'testing_scope':'Geometric validity, protected-zone Boolean equality and STL manifold checks. Not physically printed or impact-tested.'}
    (OUT/'validation'/f'{spec["id"]}.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(result,ensure_ascii=False),flush=True)
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--ids',default='E,F,G');args=parser.parse_args()
    base=cq.importers.importStep(str(SOURCE)).val()
    for spec in DESIGNS:
        if spec['id'] in args.ids.split(','):build(spec,base)
    results=[json.loads(p.read_text()) for p in sorted((OUT/'validation').glob('[EFG].json'))]
    (OUT/'designs.json').write_text(json.dumps(results,ensure_ascii=False,indent=2)+'\n')
