#!/usr/bin/env python3
"""Analytic reconstruction, in mm. Run with the workspace .cad-venv Python.

Parameters are stored in ../parameters.json. These are new CAD constructions,
not recovered original SolidWorks features. The exported STEP contains B-rep.
"""
from pathlib import Path
import argparse
import json
import math
import time

import cadquery as cq
import numpy as np

OUT = Path(__file__).resolve().parents[1]
ROOT = OUT.parent
V = cq.Vector


def rev(points):
    if points[-1] == points[0]:
        points = points[:-1]
    return cq.Workplane('XZ').polyline(points).close().revolve(360, (0, 0), (0, 1)).val()


def cylinder(r, z0, z1):
    return cq.Solid.makeCylinder(r, z1-z0, V(0, 0, z0))


def block(x0, x1, y0, y1, z0, z1):
    return cq.Solid.makeBox(x1-x0, y1-y0, z1-z0, V(x0, y0, z0))


def rotate(shape, angle):
    return shape.rotate((0, 0, 0), (0, 0, 1), angle)


def clean(shape):
    return shape.clean()


def fillet_vertical(shape, radius):
    edges = [e for e in shape.Edges() if e.geomType() == 'LINE' and
             e.BoundingBox().zlen > 1e-5 and
             e.BoundingBox().xlen < 1e-6 and e.BoundingBox().ylen < 1e-6]
    return shape.fillet(radius, edges).clean()


def lobe_prism(base_r, end_r, width, z0, z1, corner=0, angles=(0, 90)):
    s = cylinder(base_r, z0, z1)
    strip = cylinder(end_r, z0, z1).intersect(block(-end_r-1, end_r+1, -width/2, width/2, z0, z1)).clean()
    if corner:
        strip = fillet_vertical(strip, corner)
    for angle in angles:
        s = s.fuse(rotate(strip, angle))
    return s.clean()


def chamfer_horizontal(shape, z, size, max_radius=None):
    edges=[]
    for e in shape.Edges():
        bb=e.BoundingBox()
        if abs(bb.zmin-z) < 1e-6 and abs(bb.zmax-z) < 1e-6:
            if max_radius is None or max(abs(bb.xmin),abs(bb.xmax),abs(bb.ymin),abs(bb.ymax)) < max_radius:
                edges.append(e)
    if not edges:
        raise RuntimeError(f'No chamfer edges found at z={z}')
    return shape.chamfer(size, size, edges).clean()


def part2(p):
    # Revolved disk, upper dish and center bore. The lower socket is cut later.
    s=rev(p['body_profile_rz'])
    socket=lobe_prism(p['socket_base_radius'],p['socket_tip_radius'],p['socket_width'],-1,p['socket_depth'])
    socket=fillet_vertical(socket,p['socket_corner_radius'])
    s=s.cut(socket).clean()
    s=chamfer_horizontal(s,0,p['socket_entry_chamfer'],p['socket_tip_radius']+1)
    ears=cylinder(p['ear_outer_radius'],p['ear_bottom_z'],p['ear_top_z']).cut(
        cylinder(p['bore_radius'],p['ear_bottom_z'],p['ear_top_z']))
    ears=ears.intersect(block(0,15,-p['ear_width']/2,p['ear_width']/2,p['ear_bottom_z'],p['ear_top_z']))
    for a in [45,135,225,315]:s=s.fuse(rotate(ears,a))
    # Keep the valid Boolean result. UnifySameDomain can invalidate small
    # tangent edges where the four ears meet the already chamfered socket.
    return s


def part3(p):
    s=rev(p['body_profile_rz'])
    # Construct the ear with exact conical end faces and sloping side planes.
    z0,z1=p['ear_bottom_z'],p['ear_top_z'];c=p['ear_chamfer'];r=p['ear_outer_radius'];w=p['ear_width']/2
    radial=rev([[0,z0],[r-c,z0],[r,z0+c],[r,z1-c],[r-c,z1],[0,z1]])
    strip=cq.Workplane('YZ').polyline([[-w+c,z0],[w-c,z0],[w,z0+c],[w,z1-c],[w-c,z1],[-w+c,z1],[-w,z1-c],[-w,z0+c]]).close().extrude(2*r+2,both=True).val()
    s=s.fuse(radial.intersect(strip)).clean()
    inner,outer=p['pocket_inner_radius'],p['pocket_outer_radius'];hw=p['pocket_width']/2
    pocket=cylinder(outer,-1,p['pocket_depth']).cut(cylinder(inner,-1,p['pocket_depth'])).intersect(block(-hw,hw,0,outer+1,-1,p['pocket_depth'])).clean()
    pocket=fillet_vertical(pocket,p['pocket_corner_radius'])
    for a in [0,90,180,270]:s=s.cut(rotate(pocket,a))
    return s.clean()


def part4(p):
    s=rev(p['body_profile_rz'])
    xi=p['arm_inner_x'];xo=xi+p['arm_thickness'];xt=xo+p['hook_projection']
    hw=p['arm_width']/2;zb=p['arm_bottom_z'];zt=p['arm_top_z'];zh=p['hook_bottom_z']
    xp=xt-(zt-zh)/math.tan(math.radians(p['hook_slope_deg']))
    notch=block(xo,25,-hw,hw,p['notch_bottom_z'],p['notch_top_z'])
    s=s.cut(notch).cut(notch.mirror('YZ'))
    arm=cq.Workplane('XZ').polyline([[xi,zb],[xo,zb],[xo,zh],[xt,zh],[xp,zt],[xi,zt]]).close().extrude(hw,both=True).val()
    return s.fuse(arm).fuse(arm.mirror('YZ')).clean()


def part5(p):
    s=rev(p['body_profile_rz'])
    key=cylinder(p['key_tip_radius'],-1,p['key_top_z']).intersect(block(0,15,-p['key_width']/2,p['key_width']/2,-1,p['key_top_z']))
    for a in [45,135,225,315]:s=s.cut(rotate(key,a))
    s=s.clean()
    s=chamfer_horizontal(s,0,p['key_entry_chamfer'],p['key_tip_radius']+1)
    ri,ro=p['window_inner_radius'],p['window_outer_radius'];w=p['window_width']/2;zs=p['window_slope_start_z'];h=p['height']
    wedge=cq.Workplane('YZ').polyline([[-w,-1],[w,-1],[w,zs],[w+(h+1-zs),h+1],[-w,h+1]]).close().extrude(ro+1).val()
    window=cylinder(ro,-1,h+1).cut(cylinder(ri,-1,h+1)).intersect(wedge)
    for a in [0,90,180,270]:s=s.cut(rotate(window,a))
    return s.clean()


def write_part(i,s):
    if not s.isValid() or len(s.Solids()) != 1 or s.Volume() <= 0:
        raise RuntimeError(f'part {i}: invalid or disconnected reconstruction')
    path=OUT/'STEP'/f'part_{i:02d}_rebuilt.step'
    cq.exporters.export(s,str(path),exportType='STEP')
    reread=cq.importers.importStep(str(path)).val()
    if not reread.isValid() or len(reread.Solids()) != 1:
        raise RuntimeError(f'part {i}: invalid STEP roundtrip')
    bb=reread.BoundingBox()
    types={}
    for f in reread.Faces():types[f.geomType()]=types.get(f.geomType(),0)+1
    result={'part':i,'valid':True,'solids':1,'face_count':len(reread.Faces()),'surface_types':types,
            'dimensions_xyz_mm':[bb.xlen,bb.ylen,bb.zlen],'volume_mm3':reread.Volume(),
            'step_bytes':path.stat().st_size,'step_relative_path':str(path.relative_to(OUT))}
    (OUT/'validation'/f'part_{i:02d}_solid.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(result,ensure_ascii=False),flush=True)
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--parts',default='2,3,4,5,6');args=parser.parse_args()
    cfg=json.loads((OUT/'parameters.json').read_text())
    for i in [int(x) for x in args.parts.split(',')]:
        t=time.monotonic();p=cfg[f'part_{i:02d}' if i!=6 else 'part_05']
        if i==1:
            from part1 import build as build1
            s=build1(p)
        else:
            s={2:part2,3:part3,4:part4,5:part5,6:part5}[i](p)
            if i==6:s=s.mirror('XZ')
        write_part(i,s)
        print(f'part {i}: finished in {time.monotonic()-t:.2f}s',flush=True)
