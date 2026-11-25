#!/usr/bin/env python3
"""Two review-led CAD revisions. Millimetres; original part2 protected at R23.5."""
from pathlib import Path
import sys, math, json, hashlib, importlib.util
import numpy as np
import cadquery as cq
import trimesh
from OCP.BRepBndLib import BRepBndLib
from OCP.Bnd import Bnd_Box

OUT=Path(__file__).resolve().parents[1]; ROOT=OUT.parent
ROUND=int(sys.argv[1]) if len(sys.argv)>1 else 1
DEST=OUT/('第一轮' if ROUND==1 else '第二轮')
for d in ['STEP','STL','预览图','validation','.render_data']: (DEST/d).mkdir(parents=True,exist_ok=True)
SOURCE=ROOT/'战斗陀螺_参数化重建/STEP/part_02_rebuilt.step'
spec=importlib.util.spec_from_file_location('gale_tools',ROOT/'战斗环_烈风天翼S/scripts/build_gale.py')
old=importlib.util.module_from_spec(spec);spec.loader.exec_module(old)
point,rotate,volume,validate,revolve,arc_slot=old.point,old.rotate,old.volume,old.validate,old.revolve,old.arc_slot
V=cq.Vector

# angle, inner/outer radii, inner/outer underside, inner top, ridge, outer top.
# A broad low shoulder, narrowing neck and a short twisted lifted feather tip.
PRIMARY=[
 [-9,23.75,29.4,1.6,2.0,6.45,7.55,6.4],
 [0,23.75,31.2,1.7,2.05,6.7,8.15,6.8],
 [15,23.75,32.15,1.8,2.2,6.9,8.65,7.1],
 [30,23.85,31.95,1.9,2.45,7.0,8.7,7.3],
 [44,24.25,30.8,2.05,2.6,7.1,8.5,7.2],
 [57,24.8,30.15,2.3,2.9,7.1,8.25,7.25],
 [69,25.15,31.25,2.9,3.8,7.2,8.6,7.8],
 [80,26.15,32.6,4.3,5.6,8.0,9.8,9.2],
 [90,27.4,32.75,6.2,7.6,9.2,11.0,10.55],
 [98,28.6,31.8,8.2,9.1,10.3,11.75,11.4],
 [103,29.5,30.5,9.6,9.9,11.05,12.0,11.7]
]
SECONDARY=[
 [60,23.75,25.5,1.5,1.8,5.8,6.25,5.6],
 [71,23.75,28.4,1.6,2.0,5.9,6.8,5.9],
 [82,23.85,30.2,1.7,2.1,6.0,7.1,6.15],
 [94,24.15,31.5,1.9,2.5,6.05,7.35,6.45],
 [105,25.15,31.7,2.6,3.2,6.4,7.7,7.0],
 [113,27.4,30.3,3.7,4.15,6.7,7.9,7.35],
 [117,28.5,29.3,4.8,5.0,7.0,7.9,7.5]
]
# Independent segmented metal armor. Six blocks, twelve major impact facets.
ARMOR_A=[
 [-14,24.0,31.75,1.0,1.4,4.8,6.0,5.3],
 [-9,25.3,33.4,1.1,1.5,5.0,6.9,5.85],
 [-1,27.0,34.0,1.25,1.65,5.2,7.25,6.3],
 [10,28.1,33.8,1.4,1.8,5.4,7.0,6.2],
 [25,29.0,33.65,1.55,2.0,5.6,6.95,6.25],
 [38,29.1,33.2,1.8,2.2,5.8,7.1,6.45],
 [45,29.9,32.3,2.0,2.45,6.0,7.0,6.5]
]
ARMOR_B=[
 [50,28.6,32.4,2.0,2.5,5.7,6.7,6.1],
 [57,28.6,33.3,2.15,2.65,5.8,7.3,6.5],
 [69,29.0,33.75,2.7,3.5,6.2,8.1,7.3],
 [80,29.1,33.8,4.2,5.3,7.6,9.5,8.8],
 [90,29.2,33.45,6.1,7.4,9.0,10.8,10.15],
 [99,29.65,32.3,8.1,9.0,10.0,11.55,11.05],
 [104,30.0,30.8,9.4,9.75,10.7,11.75,11.3]
]
TRIM_MAIN=[[0,27.6,1.5],[12,28.8,1.65],[24,28.9,1.6],[33,27.0,1.5],
 [44,27.25,1.35],[55,26.55,1.1],[63,26.7,.55]]
TRIM_SECOND=[[79,26.2,.55],[87,27.45,.95],[96,28.7,1.1],[106,28.9,.8],[111,28.7,.45]]

def section(rows,a):
    arr=np.asarray(rows)
    return [a]+[float(np.interp(a,arr[:,0],arr[:,i])) for i in range(1,8)]

def roof(rows,a,r):
    _,ri,ro,bi,bo,ti,peak,to=section(rows,a);w=ro-ri
    return float(np.interp(r,[ri,ri+.35*w,ri+.7*w,ro-.14],[ti,peak-.35,peak,to]))

def loft(rows,ruled=False):
    wires=[]
    for a,ri,ro,bi,bo,ti,peak,to in rows:
        w=ro-ri;bevel=min(.48,w*.2)
        pts=[(ri,bi),(ro-bevel,bo),(ro,bo+.45),(ro-.14,to),
             (ri+.70*w,peak),(ri+.35*w,peak-.35),(ri,ti)]
        wires.append(cq.Wire.makePolygon([point(r,a,z) for r,z in pts],close=True))
    s=cq.Solid.makeLoft(wires,ruled=ruled)
    validate(s,'feather or armor loft')
    return s

def trim(rows,tracks):
    wires=[]
    for a,r,w in tracks:
        z=roof(rows,a,r)
        pts=[(r-w/2,z-1.0),(r+w/2,z-1.0),(r+w/2,z+.30),
             (r+w*.3,z+.55),(r-w*.3,z+.55),(r-w/2,z+.30)]
        wires.append(cq.Wire.makePolygon([point(rr,a,zz) for rr,zz in pts],close=True))
    s=cq.Solid.makeLoft(wires,ruled=True);validate(s,'short feather rib');return s

def recess(rows,start,end,fraction,width=.65,depth=.6):
    wires=[]
    for a in np.linspace(start,end,10):
        _,ri,ro,*_=section(rows,a);r=ri+fraction*(ro-ri);z=roof(rows,a,r)
        pts=[(r-width/2,z-depth),(r+width/2,z-depth),(r+width/2,z+3),(r-width/2,z+3)]
        wires.append(cq.Wire.makePolygon([point(rr,a,zz) for rr,zz in pts],close=True))
    return cq.Solid.makeLoft(wires,ruled=False)

def intervals(s,r,a):
    it=s.intersect(cq.Edge.makeLine(point(r,a,-2),point(r,a,22)))
    spans=sorted((e.BoundingBox().zmin,e.BoundingBox().zmax) for e in it.Edges());out=[]
    for lo,hi in spans:
        if out and lo<=out[-1][1]+1e-5:out[-1][1]=max(hi,out[-1][1])
        else:out.append([lo,hi])
    return out

def join(shapes,label):
    s=shapes[0]
    for add in shapes[1:]:
        before=volume(s);s=s.fuse(add,tol=1e-5)
        if volume(s)<max(before,volume(add))-1e-4:raise RuntimeError('Boolean material loss '+label)
    validate(s,label);return s

def build():
    base=cq.importers.importStep(str(SOURCE)).val()
    core=base.intersect(cq.Solid.makeCylinder(24,28,V(0,0,-3)))
    collar=revolve([[23.7,0],[24.6,.5],[25.5,1.5],[25.6,3.4],[25.1,5],[24,6.3],[23.7,6.3]])
    main=loft(PRIMARY);minor=loft(SECONDARY)
    a=loft(ARMOR_A,True);b=loft(ARMOR_B,True)
    golds=[trim(PRIMARY,TRIM_MAIN),trim(SECONDARY,TRIM_SECOND)]
    blade=join([main,minor,a,b]+golds,'one shoulder and feather group')
    blade=blade.cut(recess(PRIMARY,4,62,.14,.65,.65))
    # Real bevelled interruptions in each exposed armor block.
    for cutter in [arc_slot(32.4,37,13.4,16.0,-1,18,.18),
                   arc_slot(32.2,37,60.5,63.0,-1,18,.18)]:
        blade=blade.cut(cutter)
    validate(blade,'sculpted group')
    s=join([core,collar]+[rotate(blade,deg) for deg in [0,120,240]],'complete ring')
    step=DEST/'STEP'/f'part2_gale_wing_s_v3_round{ROUND}.step'
    cq.exporters.export(s,str(step));s=cq.importers.importStep(str(step)).val();validate(s,'STEP readback')
    mask=cq.Solid.makeCylinder(23.5,28,V(0,0,-3));before=base.intersect(mask);after=s.intersect(mask)
    missing=volume(before.cut(after));added=volume(after.cut(before))
    if max(missing,added)>1e-7:raise RuntimeError(f'Protected center changed: {missing}, {added}')
    print('STEP valid, one solid; protected centre equal after readback',flush=True)
    vs,fs=s.tessellate(.012,.06)
    mesh=trimesh.Trimesh(vertices=[v.toTuple() for v in vs],faces=fs,process=True)
    mesh.merge_vertices(digits_vertex=6);mesh.fix_normals()
    if not mesh.is_watertight or not mesh.is_winding_consistent:raise RuntimeError('Mesh not closed/oriented')
    stl=DEST/'STL'/f'part2_gale_wing_s_v3_round{ROUND}.stl';mesh.export(stl)
    check=trimesh.load_mesh(stl,process=True)
    if not check.is_watertight:raise RuntimeError('STL readback not closed')
    c=s.Center()
    if math.hypot(c.x,c.y)>1e-3:raise RuntimeError('Off-axis mass center')
    bb=Bnd_Box();BRepBndLib.AddOptimal_s(s.wrapped,bb,False,False);bounds=np.array(bb.Get()).reshape(2,3)
    probes=[]
    for angle in [94,97,100]:
        spans=intervals(s,30.1,angle)
        probes.append({'r_mm':30.1,'angle_deg':angle,'material_z_intervals_mm':spans,
                       'air_gaps_mm':[spans[i+1][0]-spans[i][1] for i in range(len(spans)-1)]})
    blue=cq.Compound.makeCompound([main,minor]);silver=cq.Compound.makeCompound([a,b]);gold=cq.Compound.makeCompound(golds)
    for label,obj in [('blue',blue),('silver',silver),('gold',gold)]:
        cq.Compound.makeCompound([rotate(obj,deg) for deg in [0,120,240]]).exportBrep(str(DEST/'.render_data'/f'{label}.brep'))
    after.exportBrep(str(DEST/'.render_data/center.brep'))
    data={'name':f'烈风天翼 S V3 第{ROUND}轮修改','units':'mm','round':ROUND,
          'step':str(step.relative_to(DEST)),'stl':str(stl.relative_to(DEST)),
          'dimensions_xyz_mm':(bounds[1]-bounds[0]).tolist(),
          'swept_envelope_diameter_mm':float(np.linalg.norm(mesh.vertices[:,:2],axis=1).max()*2),
          'height_mm':float(bounds[1,2]-bounds[0,2]),'volume_mm3':s.Volume(),
          'center_region_height_mm':7.6,'protected_radius_mm':23.5,
          'protected_missing_volume_mm3':missing,'protected_added_volume_mm3':added,
          'valid_step':True,'solid_count':len(s.Solids()),'stl_watertight':bool(check.is_watertight),
          'stl_winding_consistent':bool(check.is_winding_consistent),'triangle_count':len(check.faces),
          'center_of_mass_xyz_mm':list(c.toTuple()),'tail_probes':probes,'face_count':len(s.Faces()),
          'primary_stations':PRIMARY,'secondary_stations':SECONDARY,'armor_a_stations':ARMOR_A,'armor_b_stations':ARMOR_B,
          'source_sha256':hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
          'step_sha256':hashlib.sha256(step.read_bytes()).hexdigest(),
          'reference_limit':'Photo-informed adaptation. Armor segmentation supported by product photo. Dimensions are design choices; not factory measurements.',
          'physical_print_or_collision_tested':False}
    (DEST/'validation/geometry.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in data.items() if not k.endswith('stations')},ensure_ascii=False),flush=True)

if __name__=='__main__':build()
