#!/usr/bin/env python3
"""Revise Gale Wing S around rising, free wing tails. All dimensions in mm."""
from pathlib import Path
import math,json,hashlib,importlib.util
import cadquery as cq
import numpy as np
import trimesh
from OCP.BRepBndLib import BRepBndLib
from OCP.Bnd import Bnd_Box

OUT=Path(__file__).resolve().parents[1];ROOT=OUT.parent
SOURCE=ROOT/'战斗陀螺_参数化重建/STEP/part_02_rebuilt.step'
PREVIOUS=ROOT/'战斗环_烈风天翼S/STEP/part2_gale_wing_s.step'
spec=importlib.util.spec_from_file_location('previous_gale',ROOT/'战斗环_烈风天翼S/scripts/build_gale.py')
previous=importlib.util.module_from_spec(spec);spec.loader.exec_module(previous)
point,rotate,volume,validate,revolve,arc_slot=previous.point,previous.rotate,previous.volume,previous.validate,previous.revolve,previous.arc_slot
V=cq.Vector

# Angle, inner/outer radius, inner/outer underside Z, inner top Z,
# ridge top Z, outer top Z. Both underside and top rise toward the tail.
STATIONS=[
 [-20,23.75,29.2,1.5,1.8,6.6,7.8,6.8],
 [-7,23.75,31.6,1.6,2.0,7.0,8.5,7.4],
 [12,23.75,32.6,1.8,2.4,7.45,8.9,7.9],
 [32,24.0,32.6,2.1,3.1,7.6,9.4,8.7],
 [50,24.5,32.2,2.9,4.3,8.0,10.1,9.6],
 [68,25.3,31.8,4.3,5.8,8.9,11.0,10.6],
 [82,26.2,32.1,5.8,7.4,10.0,12.0,11.6],
 [94,26.7,32.7,7.4,8.9,11.2,13.0,12.6],
 [102,27.4,32.4,9.2,10.0,12.2,13.8,13.3],
 [108,28.4,31.1,10.4,10.7,12.9,14.0,13.5],
 [112,29.1,30.0,11.4,11.5,13.5,14.4,14.1]
]
TRIM=[[-3,29.0,1.4],[12,30.0,1.6],[25,30.3,1.6],
      [34,28.5,1.65],[45,29.3,1.5],[57,28.2,1.5],
      [69,29.1,1.4],[81,28.4,1.3],[93,29.2,1.2],
      [101,29.5,.9],[105,29.7,.55]]

def section_at(a):
    arr=np.asarray(STATIONS)
    return [a]+[float(np.interp(a,arr[:,0],arr[:,i])) for i in range(1,8)]

def roof(a,r):
    _,ri,ro,bi,bo,ti,peak,to=section_at(a);w=ro-ri
    return float(np.interp(r,[ri,ri+.35*w,ri+.72*w,ro-.15],[ti,peak-.45,peak,to]))

def loft_sections(rows,armor=False):
    wires=[]
    for a,ri,ro,bi,bo,ti,peak,to in rows:
        w=ro-ri
        if armor:
            # A lower wing shell that follows the same upward sweep; it is
            # deliberately not a 360-degree low foundation ring.
            ro+=1.25
            pts=[(ri,bi-.5),(ro-.6,bo-.5),(ro,bo+.1),
                 (ro-.12,bo+1.8),(ro-.8,bo+2.25),
                 (ri+.6,bi+1.8),(ri,bi+1.5)]
        else:
            pts=[(ri,bi),(ro-.6,bo),(ro,bo+.6),(ro-.15,to),
                 (ri+.72*w,peak),(ri+.35*w,peak-.45),(ri,ti)]
        wires.append(cq.Wire.makePolygon([point(r,a,z) for r,z in pts],close=True))
    s=cq.Solid.makeLoft(wires,ruled=False)
    s=s.cut(cq.Solid.makeCylinder(23.7,28,V(0,0,-3)))
    validate(s,'rising armor' if armor else 'rising wing');return s

def trim():
    wires=[]
    for a,r,w in TRIM:
        height=roof(a,r);lo=height-1.0;hi=height+.5;b=min(.18,w*.18)
        pts=[(r-w/2,lo),(r+w/2,lo),(r+w/2,hi-.2),
             (r+w/2-b,hi),(r-w/2+b,hi),(r-w/2,hi-.2)]
        wires.append(cq.Wire.makePolygon([point(rr,a,z) for rr,z in pts],close=True))
    s=cq.Solid.makeLoft(wires,ruled=True);validate(s,'rising trim');return s

def feather_recess():
    wires=[]
    for a in np.linspace(15,77,12):
        _,ri,ro,*_=section_at(a);r=ri+.24*(ro-ri);z=roof(a,r)
        pts=[(r-.37,z-.65),(r+.37,z-.65),(r+.37,z+3),(r-.37,z+3)]
        wires.append(cq.Wire.makePolygon([point(rr,a,zz) for rr,zz in pts],close=True))
    return cq.Solid.makeLoft(wires,ruled=False)

def vertical_intervals(s,r,a):
    intersection=s.intersect(cq.Edge.makeLine(point(r,a,-2),point(r,a,22)))
    spans=sorted((e.BoundingBox().zmin,e.BoundingBox().zmax) for e in intersection.Edges())
    merged=[]
    for low,high in spans:
        if merged and low<=merged[-1][1]+1e-5:merged[-1][1]=max(high,merged[-1][1])
        else:merged.append([low,high])
    return merged

def build():
    base=cq.importers.importStep(str(SOURCE)).val()
    core=base.intersect(cq.Solid.makeCylinder(24,28,V(0,0,-3)))
    collar=revolve([[23.7,0],[24.6,.5],[25.5,1.5],[25.6,3.4],[25.1,5],[24,6.3],[23.7,6.3]])
    s=core.fuse(collar)
    blue=loft_sections(STATIONS);silver=loft_sections(STATIONS,armor=True);gold=trim()
    # The two lofts share a near-coincident inner wall. A 0.0001 mm Boolean
    # tolerance resolves that seam without moving the protected center.
    blade=blue.fuse(silver,tol=1e-4).fuse(gold,tol=1e-4)
    validate(blade,'one rising blade')
    if blade.Volume()<max(blue.Volume(),silver.Volume(),gold.Volume()):
        raise RuntimeError('Blade fusion lost material')
    recess=feather_recess();blade=blade.cut(recess)
    for cutter in [arc_slot(33.0,37,12,16,-2,20,.28),arc_slot(32.8,37,78,82,-2,20,.25)]:blade=blade.cut(cutter)
    validate(blade,'finished single blade')
    overlap=volume(blade.intersect(rotate(blade,120)))
    if overlap>1e-6:raise RuntimeError(f'Blade tails intersect adjacent roots: {overlap}')
    print('Three-dimensional wing and underside built; adjacent blades do not intersect',flush=True)
    for a in [0,120,240]:s=s.fuse(rotate(blade,a))
    validate(s,'complete ring')
    path=OUT/'STEP/part2_gale_wing_s_v2_upturned.step';cq.exporters.export(s,str(path))
    s=cq.importers.importStep(str(path)).val();validate(s,'STEP readback')
    mask=cq.Solid.makeCylinder(23.5,28,V(0,0,-3))
    old=base.intersect(mask);new=s.intersect(mask)
    missing=volume(old.cut(new));added=volume(new.cut(old))
    if max(missing,added)>1e-7:raise RuntimeError('Protected interface geometry changed')
    probes=[]
    for a in [103,105,107]:
        intervals=vertical_intervals(s,29.8,a)
        gaps=[intervals[i+1][0]-intervals[i][1] for i in range(len(intervals)-1)]
        if len(intervals)<2 or max(gaps)<1:raise RuntimeError(f'Tail clearance absent at {a}: {intervals}')
        probes.append({'radius_mm':29.8,'angle_deg':a,'material_z_intervals_mm':intervals,'air_gap_mm':max(gaps)})
    print('STEP valid, center unchanged; actual air gaps under raised tails verified',flush=True)
    vertices,faces=s.tessellate(.008,.05)
    mesh=trimesh.Trimesh(vertices=[v.toTuple() for v in vertices],faces=faces,process=True)
    mesh.merge_vertices(digits_vertex=6);mesh.fix_normals()
    if not mesh.is_watertight or not mesh.is_winding_consistent:raise RuntimeError('STL is not watertight')
    stl=OUT/'STL/part2_gale_wing_s_v2_upturned.stl';mesh.export(stl)
    readback=trimesh.load_mesh(stl,process=True)
    if not readback.is_watertight or not readback.is_winding_consistent:raise RuntimeError('STL readback failed')
    c=s.Center()
    if math.hypot(c.x,c.y)>1e-3:raise RuntimeError('Off-axis mass center')
    bb=Bnd_Box();BRepBndLib.AddOptimal_s(s.wrapped,bb,False,False);bounds=np.asarray(bb.Get()).reshape(2,3)
    prev=cq.importers.importStep(str(PREVIOUS)).val()
    types={}
    for f in s.Faces():types[f.geomType()]=types.get(f.geomType(),0)+1
    data={'name':'烈风天翼 S 翘翼修订 V2','units':'mm','step':str(path.relative_to(OUT)),'stl':str(stl.relative_to(OUT)),
      'wing_stations':STATIONS,'trim_stations':TRIM,'main_wing_count':3,'array_angle_deg':120,
      'continuous_outer_foundation_ring':False,'neighbor_blade_overlap_mm3':overlap,
      'tail_clearance_probes':probes,'dimensions_xyz_mm':(bounds[1]-bounds[0]).tolist(),
      'swept_envelope_diameter_mm':float(2*np.linalg.norm(mesh.vertices[:,:2],axis=1).max()),
      'height_mm':float(mesh.bounds[1,2]-mesh.bounds[0,2]),'center_region_height_mm':7.6,
      'volume_mm3':s.Volume(),'volume_change_from_original_percent':100*(s.Volume()/base.Volume()-1),
      'volume_change_from_v1_percent':100*(s.Volume()/prev.Volume()-1),
      'center_of_mass_xyz_mm':list(c.toTuple()),'face_count':len(s.Faces()),'surface_types':types,
      'valid_step':True,'solid_count':1,'stl_watertight':True,'stl_winding_consistent':True,'stl_triangle_count':len(readback.faces),
      'protected_radius_mm':23.5,'protected_missing_volume_mm3':missing,'protected_added_volume_mm3':added,
      'source_sha256':hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
      'step_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'stl_sha256':hashlib.sha256(stl.read_bytes()).hexdigest(),
      'reference_note':'Visual adaptation informed by side-view imagery and user correction. Upturn dimensions are design choices, not measured factory values.',
      'physical_print_or_collision_tested':False}
    (OUT/'validation/geometry.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:v for k,v in data.items() if not k.endswith('stations')},ensure_ascii=False),flush=True)
    # Cache uncut construction regions for face classification in the renderer;
    # only the final STEP exterior faces are rendered, so no internal seams show.
    for label,shape in [('blue',blue),('gold',gold),('silver',silver)]:
        cq.Compound.makeCompound([rotate(shape,a) for a in [0,120,240]]).exportBrep(str(OUT/'.render_data'/f'{label}.brep'))
    new.exportBrep(str(OUT/'.render_data/center.brep'))
    return data

if __name__=='__main__':build()
