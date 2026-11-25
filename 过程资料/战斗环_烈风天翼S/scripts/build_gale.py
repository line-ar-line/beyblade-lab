#!/usr/bin/env python3
"""Gale Wing S exterior study, adapted to the verified part2 interfaces (mm).

Not a factory-dimension replica. Three swept main wings, secondary feathers,
scalloped perimeter armor and raised angular trim are real B-rep geometry.
"""
from pathlib import Path
import math,json,hashlib,sys
import numpy as np
import cadquery as cq
import trimesh
from OCP.BRepBndLib import BRepBndLib
from OCP.Bnd import Bnd_Box

OUT=Path(__file__).resolve().parents[1]
ROOT=OUT.parent
SOURCE=ROOT/'战斗陀螺_参数化重建/STEP/part_02_rebuilt.step'
V=cq.Vector

# angle / outer radius / ridge Z / outer shoulder Z / underside Z
WING=[[-10,28.7,7.9,6.6,2.0],[0,31.1,9.2,7.6,2.1],
      [18,32.1,10.1,8.1,2.5],[36,32.4,10.2,8.0,2.8],
      [56,31.8,9.9,7.6,2.4],[76,30.2,9.3,7.0,2.0],
      [92,28.1,8.5,6.6,1.6],[106,25.2,7.7,6.4,1.4]]
FEATHER=[[79,27.0,6.8,5.6,1.7],[89,30.0,7.3,6.0,1.8],
         [99,31.3,7.8,6.4,2.0],[110,30.2,7.2,6.0,1.5],
         [119,27.0,6.5,5.3,1.2]]
# matched endpoints define a 120 degree perimeter segment
PERIMETER=[[-12,31.8],[0,33.1],[10,34.0],[22,33.8],[42,33.5],
           [60,33.1],[78,32.7],[90,32.9],[99,33.3],[108,31.8]]
# angle / center radius / width / top Z; ruled sections retain the lightning bends
TRIM=[[5,29.2,1.8,10.0],[18,30.4,1.9,11.0],[29,30.6,1.8,11.2],
      [37,28.9,1.8,11.0],[46,29.4,1.65,10.8],[57,28.0,1.6,10.5],
      [71,27.5,1.5,9.9],[83,26.35,1.2,9.3],[94,25.5,.65,8.5]]

def point(r,a,z=0):
    a=math.radians(a);return V(r*math.cos(a),r*math.sin(a),z)
def rotate(s,a):return s.rotate((0,0,0),(0,0,1),a)
def volume(s):return sum(abs(p.Volume()) for p in s.Solids())
def validate(s,label,one=True):
    if not s.isValid() or (one and len(s.Solids())!=1):
        raise RuntimeError(f'{label}: invalid or disconnected, {len(s.Solids())} solids')
def array(s):return cq.Compound.makeCompound([rotate(s,a) for a in [0,120,240]])
def revolve(pts):return cq.Workplane('XZ').polyline(pts).close().revolve(360,(0,0),(0,1)).val()

def wing(stations,root_top=7.45):
    wires=[];ri=23.75
    for angle,ro,peak,shoulder,under in stations:
        w=ro-ri
        pts=[(ri,1.6),(ro-.7,under),(ro,under+.85),(ro-.18,shoulder),
             (ri+.72*w,peak),(ri+.40*w,peak-.35),(ri,root_top)]
        wires.append(cq.Wire.makePolygon([point(r,angle,z) for r,z in pts],close=True))
    s=cq.Solid.makeLoft(wires,ruled=False)
    s=s.cut(cq.Solid.makeCylinder(23.7,24,V(0,0,-3)))
    validate(s,'wing')
    return s

def rim_segment():
    wires=[]
    for a,ro in PERIMETER:
        pts=[(23.72,.65),(ro-1.25,1.05),(ro,2.0),(ro,4.1),
             (ro-.75,5.4),(ro-2.0,5.7),(25.0,5.0),(23.72,4.5)]
        wires.append(cq.Wire.makePolygon([point(r,a,z) for r,z in pts],close=True))
    s=cq.Solid.makeLoft(wires,ruled=False)
    validate(s,'perimeter segment');return s

def trim():
    wires=[]
    for a,r,w,top in TRIM:
        ri=r-w/2;ro=r+w/2;b=min(.22,w*.2)
        pts=[(ri,4.4),(ro,4.4),(ro,top-.25),(ro-b,top),
             (ri+b,top),(ri,top-.25)]
        wires.append(cq.Wire.makePolygon([point(rr,a,z) for rr,z in pts],close=True))
    s=cq.Solid.makeLoft(wires,ruled=True);validate(s,'angular trim');return s

def arc_slot(ri,ro,a,b,z0,z1,fillet=.25):
    edges=[cq.Edge.makeThreePointArc(point(ro,a),point(ro,(a+b)/2),point(ro,b)),
           cq.Edge.makeLine(point(ro,b),point(ri,b)),
           cq.Edge.makeThreePointArc(point(ri,b),point(ri,(a+b)/2),point(ri,a)),
           cq.Edge.makeLine(point(ri,a),point(ro,a))]
    s=cq.Solid.extrudeLinear(cq.Wire.assembleEdges(edges),[],V(0,0,z1-z0)).translate((0,0,z0))
    if fillet:
        edges=[e for e in s.Edges() if e.geomType()=='LINE' and e.BoundingBox().zlen>1 and e.BoundingBox().xlen<1e-7 and e.BoundingBox().ylen<1e-7]
        s=s.fillet(fillet,edges)
    return s

def build():
    base=cq.importers.importStep(str(SOURCE)).val()
    core=base.intersect(cq.Solid.makeCylinder(24,24,V(0,0,-3)))
    collar=revolve([[23.7,0],[24.6,.5],[25.5,1.5],[25.6,3.4],[25.1,5],[24,6.3],[23.7,6.3]])
    s=core.fuse(collar)
    primary=wing(WING);secondary=wing(FEATHER,6.45)
    blue=primary.fuse(secondary);validate(blue,'main and secondary wing')
    rim=rim_segment();gold=trim()
    for a in [0,120,240]:s=s.fuse(rotate(rim,a))
    validate(s,'chassis');print('Perimeter and original center joined',flush=True)
    for a in [0,120,240]:s=s.fuse(rotate(blue,a)).fuse(rotate(gold,a))
    validate(s,'wing assembly');print('Three swept wings and raised angular trim joined',flush=True)
    # Two perimeter setbacks per repeating group and a shallow inner feather recess.
    cutters=[arc_slot(31.5,37,-13,-9,-1,16,.32),
             arc_slot(32.0,37,77,81,-1,16,.28),
             arc_slot(25.2,26.35,23,59,7.7,16,.32)]
    for cutter in cutters:
        for a in [0,120,240]:s=s.cut(rotate(cutter,a))
    validate(s,'finished ring');print('Perimeter notches and wing recesses finished',flush=True)
    path=OUT/'STEP/part2_gale_wing_s.step';cq.exporters.export(s,str(path))
    s=cq.importers.importStep(str(path)).val();validate(s,'STEP readback')
    mask=cq.Solid.makeCylinder(23.5,24,V(0,0,-3))
    old=base.intersect(mask);new=s.intersect(mask)
    missing=volume(old.cut(new));added=volume(new.cut(old))
    if max(missing,added)>1e-7:raise RuntimeError(f'Protected region changed: {missing}, {added}')
    print('STEP readback and exact protected-region comparison passed',flush=True)
    vertices,faces=s.tessellate(.008,.05)
    mesh=trimesh.Trimesh(vertices=[v.toTuple() for v in vertices],faces=faces,process=True)
    mesh.merge_vertices(digits_vertex=6);mesh.fix_normals()
    if not mesh.is_watertight or not mesh.is_winding_consistent:raise RuntimeError('STL is not watertight')
    stl=OUT/'STL/part2_gale_wing_s.stl';mesh.export(stl)
    check=trimesh.load_mesh(stl,process=True)
    if not check.is_watertight or not check.is_winding_consistent:raise RuntimeError('STL readback is not watertight')
    c=s.Center()
    if math.hypot(c.x,c.y)>1e-3:raise RuntimeError('Mass center is not on axis')
    bb=Bnd_Box();BRepBndLib.AddOptimal_s(s.wrapped,bb,False,False)
    bounds=np.array(bb.Get()).reshape(2,3)
    types={}
    for f in s.Faces():types[f.geomType()]=types.get(f.geomType(),0)+1
    data={'name':'烈风天翼 S 外观参考攻击环','units':'mm','reference_kind':'Visual adaptation, not a dimensionally exact factory replica',
          'step':str(path.relative_to(OUT)),'stl':str(stl.relative_to(OUT)),
          'main_wing_count':3,'secondary_feather_count':3,'raised_trim_count':3,'outer_notch_count':6,
          'main_wing_stations':WING,'secondary_wing_stations':FEATHER,'perimeter_stations':PERIMETER,'trim_stations':TRIM,
          'dimensions_xyz_mm':(bounds[1]-bounds[0]).tolist(),
          'swept_envelope_diameter_mm':float(2*np.linalg.norm(mesh.vertices[:,:2],axis=1).max()),
          'height_mm':float(mesh.bounds[1,2]-mesh.bounds[0,2]),'center_region_height_mm':7.6,
          'volume_mm3':s.Volume(),'volume_change_percent':100*(s.Volume()/base.Volume()-1),
          'center_of_mass_xyz_mm':list(c.toTuple()),'face_count':len(s.Faces()),'surface_types':types,
          'valid_step':True,'solid_count':1,'stl_watertight':True,'stl_winding_consistent':True,
          'stl_triangle_count':len(check.faces),'protected_radius_mm':23.5,
          'protected_missing_volume_mm3':missing,'protected_added_volume_mm3':added,
          'source_sha256':hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
          'step_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'stl_sha256':hashlib.sha256(stl.read_bytes()).hexdigest(),
          'physical_print_or_collision_tested':False}
    (OUT/'validation/geometry.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in data.items() if not k.endswith('stations')},ensure_ascii=False),flush=True)
    # Keep material display regions disjoint; all are intersections of the actual
    # exported STEP. They are not separate parts supplied for printing.
    gold_all=array(gold);blue_all=array(blue)
    protected=s.intersect(mask)
    outer=s.cut(mask)
    gold_part=outer.intersect(gold_all)
    blue_part=outer.intersect(blue_all).cut(gold_all)
    silver_part=outer.cut(blue_all).cut(gold_all)
    for label,shape in [('center',protected),('gold',gold_part),('blue',blue_part),('silver',silver_part)]:
        if not shape.isValid():raise RuntimeError(f'Invalid display partition {label}')
        shape.exportBrep(str(OUT/'.render_data'/f'{label}.brep'))
    print('Exact geometry partitions cached for color rendering',flush=True)
    return data

if __name__=='__main__':build()
