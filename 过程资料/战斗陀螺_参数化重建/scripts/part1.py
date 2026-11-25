"""Wheel hub with four outer lobes, cam ramps and two internal locking lips."""
import math
import cadquery as cq
import numpy as np
from build_parts import rev,cylinder,block,rotate,lobe_prism,OUT,V


def cam_quarter(p):
    # A smooth loft through radial rectangles gives a continuous helicoidal
    # roof. The inner edge overlaps the central bore for robust Boolean cuts.
    wires=[]
    ri=p['cam_inner_radius']-.05;ro=p['cam_outer_radius']
    last=90-p['cam_flat_half_angle_deg']
    z0=p['cam_low_z']-.1
    for deg in np.linspace(0,last,28):
        a=math.radians(deg)
        top=p['cam_high_z']-deg*p['cam_equivalent_lead_mm']/360
        points=[V(r*math.cos(a),r*math.sin(a),z) for r,z in [(ri,z0),(ro,z0),(ro,top),(ri,top)]]
        wires.append(cq.Wire.makePolygon(points,close=True))
    return cq.Solid.makeLoft(wires,ruled=False)


def build(p):
    outer=rev(p['outer_profile_rz'])
    lower=lobe_prism(p['valley_lower_radius'],p['outer_lobe_radius'],p['outer_lobe_width'],0,p['valley_step_z'],p['outer_lobe_corner_radius'])
    upper=lobe_prism(p['valley_upper_radius'],p['outer_lobe_radius'],p['outer_lobe_width'],p['valley_step_z'],p['rim_top_z'],p['outer_lobe_corner_radius'])
    s=outer.intersect(lower.fuse(upper)).clean()
    pocket=lobe_prism(p['pocket_base_radius'],p['pocket_lobe_radius'],p['pocket_lobe_width'],p['pocket_floor_z'],p['rim_top_z']+1)
    s=s.cut(pocket).fuse(cylinder(p['sleeve_radius'],p['pocket_floor_z'],p['height'])).clean()
    s=s.cut(rev(p['base_bore_profile_rz'])).clean()
    print('part1: outer body and base bore complete',flush=True)

    q=cam_quarter(p)
    cavity=q.fuse(q.mirror('XZ')).fuse(q.mirror('YZ')).fuse(rotate(q,180))
    # At the two bayonet openings the inclined slot roof limits the cam
    # cavity. Outside the radius-8.75 bore, the slot has its own z=5 floor.
    roof=p['slot_roof_intercept'];w=p['slot_width']/2;xe=p['slot_outer_x']
    cap=cq.Workplane('XZ').polyline([[0,roof],[xe+1,roof-xe-1],[xe+1,20],[0,20]]).close().extrude(w,both=True).val()
    cavity=cavity.cut(cap).cut(cap.mirror('YZ'))
    s=s.cut(cavity).clean()
    zf=p['slot_floor_z']
    slot=cq.Workplane('XZ').polyline([[0,zf],[xe,zf],[xe,roof-xe],[0,roof]]).close().extrude(w,both=True).val()
    slot=slot.cut(cylinder(p['cam_outer_radius'],-1,20))
    s=s.cut(slot).cut(slot.mirror('YZ')).clean()
    print('part1: lower cam ramps and bayonet slots complete',flush=True)

    ro=p['lip_outer_radius'];ri=p['lip_inner_radius'];zmax=p['lip_top_z'];hs=p['lip_slot_width']/2
    main=rev([[ro,p['lip_main_start_z']],[ri,p['lip_main_slope_end_z']],[ri,zmax],[ro,zmax]])
    main=main.cut(block(-hs,hs,-10,10,10,18))

    low=rev([[ro,p['stop_start_z']],[ri,p['stop_slope_end_z']],[ri,zmax],[ro,zmax]])
    # Canonical stop is in quadrant II. Its radial boundary is theta=135deg.
    ang=math.radians(p['stop_boundary_angle_deg']);m=math.tan(ang)
    # Half-plane y >= m*x, x <= -slot_width/2.
    wedge=cq.Workplane('XY').polyline([[-hs,m*(-hs)],[-hs,20],[-12,20],[-12,m*(-12)]]).close().extrude(18).val()
    plan=cylinder(ro,10,18).cut(cylinder(ri,10,18)).intersect(wedge).clean()
    candidates=[]
    for e in plan.Edges():
        bb=e.BoundingBox();c=e.Center()
        if e.geomType()=='LINE' and bb.zlen>1 and bb.xlen<1e-6 and bb.ylen<1e-6 and abs(math.hypot(c.x,c.y)-ri)<1e-5 and abs(c.y-m*c.x)<1e-5:
            candidates.append(e)
    if len(candidates)!=1:raise RuntimeError(f'Expected one stop fillet edge, got {len(candidates)}')
    plan=plan.fillet(p['stop_corner_radius'],candidates)
    low=low.intersect(plan)
    s=s.fuse(main).fuse(low).fuse(rotate(low,180))
    merged=s.clean()
    s=merged if merged.isValid() else s
    print('part1: upper locking lips complete',flush=True)
    return s
