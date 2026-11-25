"""Parametric CadQuery reconstruction of the six Battle Spinner parts.

Units: mm. XY is the fitted geometric axis; Z=bottom of the original STL.
No STL/STEP is loaded by the model builders. Part 1 uses an explicitly modelled
angular cam loft; validation against the independent source meshes is separate.
"""
from pathlib import Path
import json,math
import cadquery as cq

HERE=Path(__file__).resolve().parent


def cylinder(radius,z0,z1):
    return cq.Solid.makeCylinder(radius,z1-z0,cq.Vector(0,0,z0))


def box(x0,x1,y0,y1,z0,z1):
    return cq.Solid.makeBox(x1-x0,y1-y0,z1-z0,cq.Vector(x0,y0,z0))


def revolve(points):
    pts=[tuple(p) for p in points]
    if pts[0]==pts[-1]:pts=pts[:-1]
    return cq.Workplane('XZ').polyline(pts).close().revolve(360,(0,0),(0,1)).val()


def polygon_prism(points,z0,z1):
    return cq.Workplane('XY').workplane(offset=z0).polyline(points).close().extrude(z1-z0).val()


def horizontal_edges(shape,z,predicate=lambda e:True):
    return [e for e in shape.Edges() if e.Vertices() and all(abs(v.Z-z)<1e-6 for v in e.Vertices()) and abs(e.BoundingBox().zlen)<1e-6 and predicate(e)]


def edge_rmax(edge):
    return max(math.hypot(p.x,p.y) for p in edge.sample(9)[0])


def arc_wire(elements,repeat=1,step=90):
    edges=[]
    for i in range(repeat):
        theta=math.radians(i*step);c,s=math.cos(theta),math.sin(theta)
        def p(v):return cq.Vector(c*v[0]-s*v[1],s*v[0]+c*v[1],0)
        for e in elements:
            if e['type']=='line':edges.append(cq.Edge.makeLine(p(e['start']),p(e['end'])))
            else:
                a,b=e['start_deg'],e['end_deg']
                if e.get('direction')=='cw':
                    while b>=a:b-=360
                else:
                    while b<=a:b+=360
                def at(t):
                    t=math.radians(t);return p([e['center'][0]+e['radius']*math.cos(t),e['center'][1]+e['radius']*math.sin(t)])
                edges.append(cq.Edge.makeThreePointArc(at(a),at((a+b)/2),at(b)))
    wire=cq.Wire.assembleEdges(edges)
    if not wire.IsClosed():raise ValueError('Analytic sketch is not closed')
    return wire


def extrude_wire(wire,z0,z1):
    return cq.Solid.extrudeLinear(wire,[],cq.Vector(0,0,z1-z0)).translate((0,0,z0))


def rounded_cross_cavity(p):
    """35 analytic edges; preserve the single unfilleted source corner."""
    ri,ro,w,f=p['inner_radius'],p['outer_radius'],p['width']/2,p['corner_radius']
    ai=math.sqrt((ri+f)**2-(w+f)**2)
    ao=math.sqrt((ro-f)**2-(w-f)**2)
    aoang=math.degrees(math.atan2(w-f,ao));aiang=math.degrees(math.atan2(w+f,ai))
    els=[{'type':'arc','center':[0,0],'radius':ro,'start_deg':0,'end_deg':aoang},
         {'type':'arc','center':[ao,w-f],'radius':f,'start_deg':aoang,'end_deg':90},
         {'type':'line','start':[ao,w],'end':[ai,w]},
         {'type':'arc','center':[ai,w+f],'radius':f,'start_deg':270,'end_deg':180+aiang,'direction':'cw'},
         {'type':'arc','center':[0,0],'radius':ri,'start_deg':aiang,'end_deg':90-aiang},
         {'type':'arc','center':[w+f,ai],'radius':f,'start_deg':270-aiang,'end_deg':180,'direction':'cw'},
         {'type':'line','start':[w,ai],'end':[w,ao]},
         {'type':'arc','center':[w-f,ao],'radius':f,'start_deg':0,'end_deg':90-aoang},
         {'type':'arc','center':[0,0],'radius':ro,'start_deg':90-aoang,'end_deg':90}]
    # Reuse the analytic 35-edge construction with dimensions regenerated above.
    all_edges=[]
    for quadrant in range(4):
        qels=json.loads(json.dumps(els))
        if quadrant==1 and p.get('preserve_missing_corner',True):
            # Local +Y inner fillet of this quadrant is absent in the source.
            qels[4]['end_deg']=90-math.degrees(math.asin(w/ri))
            qels[6]['start']=[w,math.sqrt(ri*ri-w*w)]
            del qels[5]
        angle=math.radians(quadrant*90);c,s=math.cos(angle),math.sin(angle)
        for e in qels:
            for key in ['center','start','end']:
                if key in e:
                    x,y=e[key];e[key]=[c*x-s*y,s*x+c*y]
            if e['type']=='arc':e['start_deg']+=quadrant*90;e['end_deg']+=quadrant*90
        all_edges.extend(qels)
    return arc_wire(all_edges)


def part_02(p):
    R=p['outer_radius'];H=p['height'];C=p['outer_chamfer'];b=p['bore_radius'];bc=p['bore_chamfer'];floor=p['top_floor_z']
    shape=revolve([(b+bc,0),(R-C,0),(R,C),(R,H-C),(R-C,H),
                   (p['top_open_radius'],H),(p['top_floor_radius'],floor),(b,floor),
                   (b,p['pocket_depth']+bc),(b+bc,p['pocket_depth'])])
    pocket=extrude_wire(rounded_cross_cavity(p['pocket']),-.2,p['pocket_depth'])
    shape=shape.cut(pocket).clean()
    edges=horizontal_edges(shape,0,lambda e:edge_rmax(e)<p['pocket']['outer_radius']+1)
    shape=shape.chamfer(p['pocket_chamfer'],None,edges).clean()
    # Overlap the floor, then recut the bore after the union. Coincident inner
    # cylindrical faces otherwise leave an invalid trimmed face in OCCT.
    lug=cylinder(p['lug_outer_radius'],floor-.1,p['lug_top_z'])
    lug=lug.intersect(box(0,R,-p['lug_width']/2,p['lug_width']/2,floor-.1,p['lug_top_z']))
    for i in range(4):shape=shape.fuse(lug.rotate((0,0,0),(0,0,1),45+i*90))
    return shape.cut(cylinder(b,-.1,H+.1)).clean()


def part_03(p):
    # Chamfer the convex ear tool before joining the shaft. This also avoids
    # the unstable chamfer at the concave shaft/ear junction in OpenCascade.
    points=[list(q) for q in p['base_rz']]
    points[-2:]=[[p['shaft_radius'],p['ear_z'][1]-p['ear_chamfer']],
                  [p['shaft_radius']-p['ear_chamfer'],p['ear_z'][1]],points[-1]]
    shape=revolve(points)
    z0,z1=p['ear_z'];r=p['ear_radius'];half=p['ear_width']/2
    ears=cylinder(r,z0,z1).intersect(box(-r-1,r+1,-half,half,z0,z1))
    ears=ears.chamfer(p['ear_chamfer'],None,horizontal_edges(ears,z0)+horizontal_edges(ears,z1)).clean()
    shape=shape.fuse(ears).clean()
    q=p['bottom_slots'];r0,r1=q['inner_radius'],q['outer_radius'];w=q['width']/2
    tool=cylinder(r1,-.2,q['depth']).cut(cylinder(r0,-.3,q['depth']+.1))
    tool=tool.intersect(box(-w,w,0,r1+1,-.2,q['depth']))
    edges=[e for e in tool.Edges() if e.geomType()=='LINE' and e.BoundingBox().zlen>q['depth']+.1]
    tool=tool.fillet(q['corner_radius'],edges)
    for angle in [0,90,180,270]:shape=shape.cut(tool.rotate((0,0,0),(0,0,1),angle))
    return shape.clean()


def part_04(p):
    shape=revolve(p['base_rz'])
    a=p['arm'];outside=a['outer_x'];w=a['width']/2
    shape=shape.cut(box(outside,20,-w,w,4,7)).cut(box(-20,-outside,-w,w,4,7))
    pts=[(a['inner_x'],4),(outside,4),(outside,a['hook_z']),(a['tip_x'],a['hook_z']),
         (a['top_outer_x'],a['top_z']),(a['inner_x'],a['top_z'])]
    arm=cq.Workplane('XZ').polyline(pts).close().extrude(w,both=True).val()
    shape=shape.fuse(arm).fuse(arm.mirror('YZ'))
    return shape.clean()


def part_05(p):
    R,H,C=p['outer_radius'],p['height'],p['bottom_chamfer']
    ir,iz=p['cavity_radius'],p['cavity_z'];key=p['key_radius'];kf=p['key_floor_z']
    shape=revolve([(key,0),(R-C,0),(R,C),(R,p['outer_slope_z']),(p['top_radius'],H),
                   (p['cavity_top_radius'],H),(ir,iz),(ir,kf),(key,kf)])
    key_lobe=cylinder(p['key_lobe_radius'],-.2,kf).intersect(box(0,R,-p['key_lobe_width']/2,p['key_lobe_width']/2,-.2,kf))
    for angle in [45,135,225,315]:shape=shape.cut(key_lobe.rotate((0,0,0),(0,0,1),angle))
    shape=shape.clean()
    shape=shape.chamfer(C,None,horizontal_edges(shape,0,lambda e:edge_rmax(e)<ir)).clean()
    w=p['window_width']/2;zstart=p['window_slope_z'];rout=p['window_outer_radius']
    yz=[(-w,-.1),(w,-.1),(w,zstart),(w+H-zstart,H),(-w,H)]
    wedge=cq.Workplane('YZ').polyline(yz).close().extrude(R).val()
    window=cylinder(rout,-.1,H).cut(cylinder(ir,-.2,H+.1)).intersect(wedge)
    for angle in [0,90,180,270]:shape=shape.cut(window.rotate((0,0,0),(0,0,1),angle))
    return shape.clean()


def cross_mask(radius,base_radius,width,z0,z1,corner_radius=0):
    disc=cylinder(radius,z0,z1);half=width/2
    lobes=disc.intersect(box(-radius-1,radius+1,-half,half,z0,z1)).fuse(disc.intersect(box(-half,half,-radius-1,radius+1,z0,z1)))
    mask=lobes.fuse(cylinder(base_radius,z0,z1)).clean()
    if corner_radius:
        edges=[e for e in mask.Edges() if e.geomType()=='LINE' and e.BoundingBox().zlen>z1-z0-1e-5 and edge_rmax(e)>radius-.01]
        mask=mask.fillet(corner_radius,edges).clean()
    return mask


def part_01(p):
    # Exact analytic outer shell with four rounded lobes and the top pocket.
    blank=revolve([(0,0),(p['bottom_radius'],0),(p['base_radius'],.4),(p['base_radius'],4.5),
                   (p['lobe_radius'],10),(p['lobe_radius'],13),(0,13)])
    lower=cross_mask(p['lobe_radius'],p['valley_lower_radius'],p['lobe_width'],-.1,11.8,p['outer_corner_radius'])
    upper=cross_mask(p['lobe_radius'],p['valley_upper_radius'],p['lobe_width'],11.8,13.1,p['outer_corner_radius'])
    shape=blank.intersect(lower.fuse(upper))
    pocket=cross_mask(p['pocket_lobe_radius'],p['pocket_radius'],p['pocket_lobe_width'],12,13.1)
    shape=shape.cut(pocket).fuse(cylinder(p['sleeve_radius'],12,p['height'])).clean()
    # The central bore and its bottom entry chamfer are analytic revolutions.
    core=revolve([(0,-.1),(p['bottom_bore_radius'], -.1),(p['bottom_bore_radius'],0),
                  (p['lower_bore_radius'],.4),(p['lower_bore_radius'],4),
                  (p['middle_bore_radius'],4),(p['middle_bore_radius'],9.35),
                  (p['upper_bore_radius'],11.25),(p['upper_bore_radius'],p['height']+.1),(0,p['height']+.1)])
    shape=shape.cut(core).clean()
    # Smooth lofts describe the height-varying annular cam void. Six patches
    # respect the four slopes and two low platforms. Radial slot roofs trim
    # these voids before the outer slot extensions are subtracted.
    def roof_tool(sign):
        pts=[(0,16.2),(12,4.2),(12,20),(0,20)]
        if sign<0:pts=[(-x,z) for x,z in pts]
        return cq.Workplane('XZ').polyline(pts).close().extrude(p['lower_slot_width']/2,both=True).val()
    roof=roof_tool(1).fuse(roof_tool(-1))
    for a,b in [(0,81),(81,99),(99,180),(180,261),(261,279),(279,360)]:
        wires=[]
        for theta in __import__('numpy').linspace(a,b,max(3,round((b-a)/p['cam_angular_step_deg'])+1)):
            beta=min(theta%180,180-theta%180)
            z=max(p['cam_min_z'],p['cam_max_z']-beta/18)
            t=math.radians(theta);co,si=math.cos(t),math.sin(t)
            pts=[cq.Vector(r*co,r*si,h) for r,h in [(p['middle_bore_radius']-.05,3.9),(p['lower_bore_radius'],3.9),(p['lower_bore_radius'],z),(p['middle_bore_radius']-.05,z)]]
            wires.append(cq.Wire.makePolygon(pts,close=True))
        cam_void=cq.Solid.makeLoft(wires,ruled=False).cut(roof)
        shape=shape.cut(cam_void)
    shape=shape.clean()
    # Slot extensions outside the lower cylindrical cavity. Inside that cavity
    # the preceding roof trim controls the cam ceiling instead of adding void.
    pts=[(0,5),(p['lower_slot_end_x'],5),(p['lower_slot_end_x'],16.2-p['lower_slot_end_x']),(0,16.2)]
    tool=cq.Workplane('XZ').polyline(pts).close().extrude(p['lower_slot_width']/2,both=True).val()
    tool=tool.cut(cylinder(p['lower_bore_radius'],3.8,17))
    shape=shape.cut(tool).cut(tool.mirror('YZ')).clean()
    # Main inward lip, with the two open slots parallel to Y.
    lip=revolve([(5.5,14.5),(5.5,16.1),(4.5,16.1),(4.5,15.5)])
    lip=lip.cut(box(-p['upper_slot_width']/2,p['upper_slot_width']/2,-10,10,12,17))
    # Low stop lip: quadrant II wedge, then 180-degree repeat.
    low=revolve([(5.5,12.95),(5.5,16.1),(4.5,16.1),(4.5,13.95)])
    sector=polygon_prism([(0,0),(-20,20),(0,20)],12.8,16.2).intersect(box(-20,-2.5,0,20,12.8,16.2))
    low=low.intersect(sector)
    # A rolling fillet at the inner stop/radial wall junction; acceptance is
    # checked against the independent STL rather than assumed from the drawing.
    if p['stop_corner_radius']:
        edges=[e for e in low.Edges() if e.geomType()=='LINE' and e.BoundingBox().zlen>2
               and 4.49<math.hypot(e.Center().x,e.Center().y)<4.51
               and abs(e.Center().x+e.Center().y)<1e-5]
        if edges:low=low.fillet(p['stop_corner_radius'],edges)
    shape=shape.fuse(lip).fuse(low).fuse(low.rotate((0,0,0),(0,0,1),180))
    return shape.clean()


def build(part,parameters=None):
    params=parameters or json.loads((HERE/'parameters.json').read_text())
    if part==6:
        mirrored=dict(params['part_05'])
        mirrored.update(params['part_06'].get('overrides',{}))
        shape=part_05(mirrored).mirror(params['part_06']['mirror_plane'])
    else:shape=globals()[f'part_{part:02}'](params[f'part_{part:02}'])
    if not shape.isValid() or len(shape.Solids())!=1 or shape.Volume()<=0:
        raise RuntimeError(f'Part {part}: expected one valid positive-volume solid')
    return shape
