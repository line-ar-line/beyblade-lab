#!/usr/bin/env python3
"""Two genuinely different outer ring constructions; mm.

H: two continuous over-under toroidal wave ribbons with four support ribs.
I: three polyhedral armor blocks with triangular recesses and low buttresses.
The source's center radius <=23.5 mm is geometrically preserved.
"""
from pathlib import Path
import json,math,hashlib,argparse
import cadquery as cq
import numpy as np
import trimesh
from scipy.spatial import ConvexHull
from OCP.BRepBndLib import BRepBndLib
from OCP.Bnd import Bnd_Box

OUT=Path(__file__).resolve().parents[1]
ROOT=OUT.parent
SOURCE=ROOT/'战斗陀螺_参数化重建/STEP/part_02_rebuilt.step'
V=cq.Vector

SPECS={
 'H':{'id':'H','name':'双螺旋交织环','english':'WOVEN HELIX','color':'#2b9a90',
      'theme':'两条闭合翼带上下交织，四个斜肋支撑，保留带间通透空间。',
      'ribbon_center_radius':28.7,'radial_amplitude':2.4,'center_height':7.4,
      'height_amplitude':2.4,'ribbon_width':3.0,'ribbon_thickness':2.8,'corner_bevel':.4},
 'I':{'id':'I','name':'三向折面装甲环','english':'TRI FACET ARMOR','color':'#c17842',
      'theme':'三组楔形装甲、菱形脊线、宽前缘、顶部三角凹槽与低位支撑翼。',
      'armor_repeat_count':3,'pocket_floor_z':7.9}
}


def polar(r,a,z=0):
    a=math.radians(a);return V(r*math.cos(a),r*math.sin(a),z)
def rot(s,a):return s.rotate((0,0,0),(0,0,1),a)
def vol(s):return sum(abs(x.Volume()) for x in s.Solids())
def revolve(points):return cq.Workplane('XZ').polyline(points).close().revolve(360,(0,0),(0,1)).val()


def base_and_carrier(base):
    core=base.intersect(cq.Solid.makeCylinder(24,22,V(0,0,-3)))
    collar=revolve([[23.7,0],[24.6,.5],[25.5,1.5],[25.6,3.4],[25.1,5.0],[24,6.3],[23.7,6.3]])
    return core.fuse(collar)


def ribbon_quarter(p,start):
    wires=[];w=p['ribbon_width']/2;h=p['ribbon_thickness']/2;b=p['corner_bevel']
    for angle in np.linspace(start,start+90,19):
        a=math.radians(angle)
        rc=p['ribbon_center_radius']+p['radial_amplitude']*math.sin(2*a)
        zc=p['center_height']+p['height_amplitude']*math.cos(2*a)
        cross=[(-w+b,-h),(w-b,-h),(w,-h+b),(w,h-b),(w-b,h),(-w+b,h),(-w,h-b),(-w,-h+b)]
        wires.append(cq.Wire.makePolygon([polar(rc+x,angle,zc+z) for x,z in cross],close=True))
    s=cq.Solid.makeLoft(wires,ruled=False)
    if not s.isValid():raise RuntimeError('Ribbon quarter is invalid')
    return s


def sector(a,b,r=40,z0=-2,height=20):
    points=[V(0,0,z0),polar(r,a,z0),polar(r,b,z0)]
    return cq.Solid.extrudeLinear(cq.Wire.makePolygon(points,close=True),[],V(0,0,height))


def make_h(base,p):
    s=base_and_carrier(base)
    q0=ribbon_quarter(p,0);q1=ribbon_quarter(p,90)
    loop=q0.fuse(q1).fuse(rot(q0,180)).fuse(rot(q1,180))
    if not loop.isValid() or len(loop.Solids())!=1:raise RuntimeError('Ribbon loop did not close')
    other=rot(loop,90)
    # These two ribbons must remain distinct between supports, otherwise the
    # intended over-under construction has collapsed into a solid band.
    overlap=vol(loop.intersect(other))
    if overlap>1e-6:raise RuntimeError(f'Ribbon interpenetration: {overlap}')
    rib_ring=revolve([[23.8,2.0],[25.7,3.4],[27.2,5.8],[27.2,8.1],[25.6,8.6],[23.8,7.45]])
    rib=rib_ring.intersect(sector(36,54))
    for angle in [0,90,180,270]:s=s.fuse(rot(rib,angle))
    s=s.fuse(loop).fuse(other)
    print('H: ribbons and four supports joined',flush=True)
    return s,{'ribbon_overlap_mm3':overlap,'ribbon_nominal_radial_gap_at_crossing_mm':1.8,
              'ribbon_nominal_vertical_gap_at_crossing_mm':2.0,'support_count':4,
              'construction_note':'Closed toroidal wave ribbons; the name describes appearance, not a screw-thread helix.'}


def polyhedron(points):
    xyz=np.asarray(points,dtype=float);h=ConvexHull(xyz)
    faces=[]
    for ids,eq in zip(h.simplices,h.equations):
        tri=xyz[ids].copy()
        if np.dot(np.cross(tri[1]-tri[0],tri[2]-tri[0]),eq[:3])<0:tri=tri[::-1]
        faces.append(cq.Face.makeFromWires(cq.Wire.makePolygon([V(*p) for p in tri],close=True)))
    s=cq.Solid.makeSolid(cq.Shell.makeShell(faces)).clean()
    if not s.isValid():raise RuntimeError('Invalid armor polyhedron')
    return s


def make_i(base,p):
    s=base_and_carrier(base)
    # Lower support polygon, sloping shoulder polygon, then three ridge points.
    points=[[23,-7,1],[27,-10,1],[31.8,-5,1.7],[32,4,2.1],[28.2,10,.8],[23.2,7,.5],
            [23.2,-6.5,6.9],[27.2,-9,7],[32.4,-4.6,6],[32.4,3.4,7.7],[28.2,9.2,7.5],[23,6.5,7.3],
            [27.5,-2.5,11],[29.7,2,10.5],[26.6,5.1,9.8]]
    armor=polyhedron(points)
    armor=armor.cut(cq.Solid.makeCylinder(23.7,22,V(0,0,-3)))
    # Leave a continuous shoulder around the recess and preserve the large
    # planar facets directly, avoiding narrow sliver faces at facet junctions.
    pocket_points=[(25.8,-3.4),(29.2,-1.6),(27.8,3.6)]
    pocket=cq.Workplane('XY',origin=(0,0,p['pocket_floor_z'])).polyline(pocket_points).close().extrude(7).val()
    armor=armor.cut(pocket)
    if not armor.isValid():raise RuntimeError('Armor recess is invalid')
    buttress=polyhedron([[23.5,-5,.6],[28.3,-3,1.0],[29.1,2.0,1.3],[24,6,.7],
                        [23.5,-4.5,5.9],[27.3,-2.3,6.8],[28.1,1.6,5.1],[24,5.5,4.6]])
    buttress=buttress.cut(cq.Solid.makeCylinder(23.7,22,V(0,0,-3)))
    for a in [0,120,240]:
        s=s.fuse(rot(armor,a)).fuse(rot(buttress,a+61))
    print('I: three armor blocks and three buttresses joined',flush=True)
    return s,{'armor_count':3,'buttress_count':3,'armor_vertices_xyz_mm':points,
              'triangular_recess_vertices_xy_mm':pocket_points,
              'triangular_recess_floor_z_mm':p['pocket_floor_z'],
              'construction_note':'Main armor consists of deliberate planar facets and sloping shoulders, not a vertical profile extrusion.'}


def export(p,s,extra,base):
    if not s.isValid() or len(s.Solids())!=1:raise RuntimeError(f'{p["id"]} invalid or disconnected')
    target=OUT/'STEP'/f'part2_{p["id"]}_{p["english"].lower().replace(" ","_")}.step'
    cq.exporters.export(s,str(target),exportType='STEP')
    s=cq.importers.importStep(str(target)).val()
    if not s.isValid() or len(s.Solids())!=1:raise RuntimeError('STEP readback invalid')
    mask=cq.Solid.makeCylinder(23.5,24,V(0,0,-3))
    actual=s.intersect(mask);source=base.intersect(mask)
    missing=vol(source.cut(actual));added=vol(actual.cut(source))
    if missing>1e-7 or added>1e-7:raise RuntimeError('Protected mating geometry changed')
    vs,fs=s.tessellate(.008,.045)
    mesh=trimesh.Trimesh(vertices=[v.toTuple() for v in vs],faces=fs,process=True)
    mesh.merge_vertices(digits_vertex=6);mesh.fix_normals()
    if not mesh.is_watertight or not mesh.is_winding_consistent:raise RuntimeError('STL not closed')
    stl=OUT/'STL'/target.with_suffix('.stl').name;mesh.export(stl)
    reread=trimesh.load_mesh(stl,process=True)
    if not reread.is_watertight or not reread.is_winding_consistent:raise RuntimeError('STL readback failed')
    com=s.Center();types={}
    for face in s.Faces():types[face.geomType()]=types.get(face.geomType(),0)+1
    bb=Bnd_Box();BRepBndLib.AddOptimal_s(s.wrapped,bb,False,False);bounds=np.array(bb.Get()).reshape(2,3)
    if math.hypot(com.x,com.y)>1e-3:raise RuntimeError('XY mass center is off axis')
    d={**p,**extra,'step':str(target.relative_to(OUT)),'stl':str(stl.relative_to(OUT)),
       'valid_step':True,'solid_count':1,'stl_watertight':True,'stl_winding_consistent':True,
       'dimensions_xyz_mm':(bounds[1]-bounds[0]).tolist(),
       'swept_envelope_diameter_mm':float(2*np.linalg.norm(mesh.vertices[:,:2],axis=1).max()),
       'height_mm':float(mesh.bounds[1,2]),'center_region_height_mm':7.6,
       'volume_mm3':s.Volume(),'volume_change_percent':100*(s.Volume()/base.Volume()-1),
       'center_of_mass_xyz_mm':list(com.toTuple()),'surface_types':types,'face_count':len(s.Faces()),
       'protected_radius_mm':23.5,'protected_missing_volume_mm3':missing,'protected_added_volume_mm3':added,
       'source_sha256':hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
       'step_sha256':hashlib.sha256(target.read_bytes()).hexdigest(),
       'stl_sha256':hashlib.sha256(stl.read_bytes()).hexdigest(),
       'physical_print_or_collision_tested':False}
    (OUT/'validation'/f'{p["id"]}.json').write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(d,ensure_ascii=False),flush=True)
    return d


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--ids',default='H,I');args=parser.parse_args()
    base=cq.importers.importStep(str(SOURCE)).val()
    for key in args.ids.split(','):
        p=SPECS[key];s,extra={'H':make_h,'I':make_i}[key](base,p);export(p,s,extra,base)
    data=[json.loads(p.read_text()) for p in sorted((OUT/'validation').glob('[HI].json'))]
    (OUT/'designs.json').write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
