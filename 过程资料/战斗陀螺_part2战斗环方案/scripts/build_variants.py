#!/usr/bin/env python3
"""Part 2 ring variants. The user's print-verified central geometry is reused.

All edits are outside radius 23.5 mm. No fitting or rescaling of mating features.
"""
from pathlib import Path
import math,json,hashlib
import cadquery as cq
import numpy as np
import trimesh
from OCP.BRepBndLib import BRepBndLib
from OCP.Bnd import Bnd_Box

OUT=Path(__file__).resolve().parents[1]
ROOT=OUT.parent
SOURCE=ROOT/'战斗陀螺_参数化重建/STEP/part_02_rebuilt.step'
V=cq.Vector

SPECS=[
 {'id':'A','name':'三翼突击','english':'TRI WING','count':3,'root_radius':25.0,
  'root_start':-60,'rise_angle':-17,'tips':[[-1,28.5],[15,30],[29,30]],'fall_angle':40,
  'corner_radius':0.8,'edge_chamfer':0.7,'color':'#d9564d',
  'description':'三组向同一方向延伸的宽翼，接触部位较集中，外形有明显旋转感。'},
 {'id':'B','name':'四锤破阵','english':'QUAD HAMMER','count':4,'root_radius':25.0,
  'root_start':-45,'rise_angle':-26,'tips':[[-13,30],[13,30]],'fall_angle':26,
  'corner_radius':1.0,'edge_chamfer':0.8,'color':'#367fc4',
  'description':'四个宽平撞击面，轮廓厚实，齿根宽；与原零件的四重中心结构视觉统一。'},
 {'id':'C','name':'六齿旋锋','english':'HEX RATCHET','count':6,'root_radius':25.0,
  'root_start':-30,'rise_angle':-13,'tips':[[7,30],[14,30]],'fall_angle':22,
  'corner_radius':0.8,'edge_chamfer':0.55,'color':'#d39727',
  'description':'六个同向斜齿，轮廓紧凑，单位转角出现的接触棱更多。'},
 {'id':'D','name':'双翼重击','english':'TWIN WING','count':2,'root_radius':25.0,
  'root_start':-90,'rise_angle':-48,'tips':[[-25,28.6],[-7,30],[13,30]],'fall_angle':30,
  'corner_radius':1.0,'edge_chamfer':0.8,'color':'#8561bd',
  'description':'两片宽翼相隔180度，方向性最明显，外轮廓最接近双叶形。'},
]


def polar(r,deg):
    a=math.radians(deg)
    return V(r*math.cos(a),r*math.sin(a),0)


def outline(spec):
    edges=[];pitch=360/spec['count'];r=spec['root_radius']
    for j in range(spec['count']):
        off=j*pitch;start=spec['root_start']+off;end=start+pitch
        a=spec['rise_angle']+off;b=spec['fall_angle']+off
        edges.append(cq.Edge.makeThreePointArc(polar(r,start),polar(r,(start+a)/2),polar(r,a)))
        prev=polar(r,a)
        for angle,radius in spec['tips']:
            nxt=polar(radius,angle+off);edges.append(cq.Edge.makeLine(prev,nxt));prev=nxt
        edges.append(cq.Edge.makeLine(prev,polar(r,b)))
        edges.append(cq.Edge.makeThreePointArc(polar(r,b),polar(r,(b+end)/2),polar(r,end)))
    return cq.Wire.assembleEdges(edges)


def volume(s):
    return sum(abs(x.Volume()) for x in s.Solids())


def build(spec,source,protected,core):
    wire=outline(spec)
    blank=cq.Solid.extrudeLinear(wire,[],V(0,0,7.6)).clean()
    vertical=[e for e in blank.Edges() if e.geomType()=='LINE' and
              e.BoundingBox().zlen>7 and e.BoundingBox().xlen<1e-7 and e.BoundingBox().ylen<1e-7]
    blank=blank.fillet(spec['corner_radius'],vertical).clean()
    edges=[e for e in blank.Edges() if e.BoundingBox().zlen<1e-7 and
           (abs(e.Center().z)<1e-6 or abs(e.Center().z-7.6)<1e-6)]
    blank=blank.chamfer(spec['edge_chamfer'],spec['edge_chamfer'],edges)
    if not blank.isValid() or len(blank.Solids())!=1:
        raise ValueError(f'{spec["id"]}: invalid outer blank after chamfer')
    ring=blank.cut(cq.Solid.makeCylinder(23.7,10,V(0,0,-1)))
    if not ring.isValid() or volume(ring)<1500:
        raise ValueError(f'{spec["id"]}: invalid or missing outer ring')
    s=core.fuse(ring)
    if not s.isValid() or len(s.Solids())!=1:raise ValueError(f'{spec["id"]}: invalid construction')
    path=OUT/'STEP'/f'part2_{spec["id"]}_{spec["english"].lower().replace(" ","_")}.step'
    cq.exporters.export(s,str(path),exportType='STEP')
    s=cq.importers.importStep(str(path)).val()
    modified_protected=s.intersect(cq.Solid.makeCylinder(23.5,12,V(0,0,-2)))
    missing=volume(protected.cut(modified_protected));added=volume(modified_protected.cut(protected))
    # Reuse means exact intended mating geometry; validate both directions on
    # the exported file, rather than relying on the construction alone.
    if missing>1e-7 or added>1e-7:raise ValueError(f'Mating geometry changed: {missing=} {added=}')
    vs,fs=s.tessellate(.006,.045)
    mesh=trimesh.Trimesh(vertices=[v.toTuple() for v in vs],faces=fs,process=True)
    mesh.merge_vertices(digits_vertex=6)
    mesh.fix_normals()
    if not mesh.is_watertight or not mesh.is_winding_consistent:raise ValueError('STL is not closed')
    stl=OUT/'STL'/path.with_suffix('.stl').name
    mesh.export(stl)
    bounds=Bnd_Box();BRepBndLib.AddOptimal_s(s.wrapped,bounds,False,False)
    box=np.array(bounds.Get()).reshape(2,3);c=s.Center()
    if np.max(np.linalg.norm(mesh.vertices[:,:2],axis=1))<29:
        raise ValueError('Expected projecting teeth are missing')
    if abs(np.ptp(mesh.vertices[:,2])-7.6)>1e-5:
        raise ValueError('Total height was changed')
    info={**spec,'step':str(path.relative_to(OUT)),'stl':str(stl.relative_to(OUT)),
      'dimensions_xyz_mm':(box[1]-box[0]).tolist(),
      'nominal_swept_envelope_diameter_mm':60.0,
      'mesh_estimated_swept_diameter_mm':float(2*np.max(np.linalg.norm(mesh.vertices[:,:2],axis=1))),
      'volume_mm3':s.Volume(),'volume_change_percent':100*(s.Volume()/source.Volume()-1),
      'center_of_mass_mm':list(c.toTuple()),'face_count':len(s.Faces()),
      'step_valid':s.isValid(),'solid_count':len(s.Solids()),'stl_watertight':bool(mesh.is_watertight),
      'stl_consistent_winding':bool(mesh.is_winding_consistent),'stl_triangle_count':len(mesh.faces),
      'protected_radius_mm':23.5,'protected_missing_volume_mm3':missing,'protected_added_volume_mm3':added,
      'source_sha256':hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
      'note':'Central dish, through-hole, lower socket, upper four tabs and their heights copied from print-verified STEP. Rotational outline balance assumes uniform material; impact performance not physically tested.'}
    (OUT/'validation'/f'{spec["id"]}.json').write_text(json.dumps(info,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(info,ensure_ascii=False),flush=True)
    return info


if __name__=='__main__':
    source=cq.importers.importStep(str(SOURCE)).val()
    core=source.intersect(cq.Solid.makeCylinder(24,12,V(0,0,-2)))
    protected=source.intersect(cq.Solid.makeCylinder(23.5,12,V(0,0,-2)))
    results=[build(spec,source,protected,core) for spec in SPECS]
    (OUT/'designs.json').write_text(json.dumps(results,ensure_ascii=False,indent=2)+'\n')
