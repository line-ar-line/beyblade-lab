"""Export independent reconstruction sketches and raw mesh section coordinates."""
from pathlib import Path
import csv,json,hashlib
import numpy as np
import trimesh
import ezdxf
from shapely.geometry import LineString

OUT=Path(__file__).resolve().parents[1]
ROOT=OUT.parent
HEIGHTS={
 1:[0.1,2,4.2,5.5,6.2,8,10.5,11.9,12.5,13.5,14.2,15.8,16.5],
 2:[0.2,1.2,2.3,3.5,5.8,6.5,7.3],
 3:[0.8,3.5,6.5,8.3,9,10.1],
 4:[1.5,4.8,6.5,8.5,10.7,11.5,12.5],
 5:[0.2,0.8,1.2,1.6,2.5,3.4,4.2,4.8],
 6:[0.2,0.8,1.2,1.6,2.5,3.4,4.2,4.8],
}

def get_mesh(part):
    p=next((ROOT/'战斗陀螺_stls').glob(f'obj_{part}_*'))
    m=trimesh.load_mesh(p,process=True)
    origin=(m.bounds[0]+m.bounds[1])/2;origin[2]=m.bounds[0,2]
    m.apply_translation(-origin)
    return m,origin,p

def section(mesh,normal,origin,basis):
    path=mesh.section(plane_normal=normal,plane_origin=origin)
    if path is None:return []
    return [np.array(a)@np.array(basis).T for a in path.discrete]

def save_dxf(path,loops,notes=None):
    doc=ezdxf.new('R2010');doc.units=4
    doc.header['$INSUNITS']=4;doc.header['$MEASUREMENT']=1
    doc.layers.new('PROFILE',dxfattribs={'color':7})
    ms=doc.modelspace()
    for p in loops:
        p=np.array(p)
        closed=np.linalg.norm(p[0]-p[-1])<1e-5
        if closed:p=p[:-1]
        ms.add_lwpolyline(p[:,:2].tolist(),close=closed,dxfattribs={'layer':'PROFILE'})
    if notes:
        doc.layers.new('INFO',dxfattribs={'color':8})
        max_y=max((max(np.array(p)[:,1]) for p in loops),default=0)
        ms.add_mtext(notes,dxfattribs={'insert':(0,max_y+5,0),'char_height':1.2,'layer':'INFO'})
    doc.saveas(path)

def save_csv(path,loops):
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(['loop_id','point_id','u_mm','v_mm'])
        for i,p in enumerate(loops,1):
            for j,q in enumerate(p,1):w.writerow([i,j,f'{q[0]:.8f}',f'{q[1]:.8f}'])

def profiles(data):
    pr=data.get('profile_rz',[])
    if not pr:return []
    if isinstance(pr[0],list):return [{'name':'revolve_base','points':pr,'scope':'回转基体；按建模说明添加或切除局部特征'}]
    return pr

def run(part):
    mesh,origin,source=get_mesh(part)
    dx=OUT/'DXF'/f'part_{part:02}';dx.mkdir(exist_ok=True,parents=True)
    cs=OUT/'截面坐标'/f'part_{part:02}';cs.mkdir(exist_ok=True,parents=True)
    specs=[('A_A_Y0','A-A：Y=0，XZ轴向剖面',[0,1,0],[0,0,0],[[1,0,0],[0,0,1]],'X','Z'),
           ('B_B_X0','B-B：X=0，YZ轴向剖面',[1,0,0],[0,0,0],[[0,1,0],[0,0,1]],'Y','Z'),
           ('K_K_45','K-K：过轴45°径向剖面',[-2**-.5,2**-.5,0],[0,0,0],[[2**-.5,2**-.5,0],[0,0,1]],'有符号径向坐标','Z')]
    specs += [(f'XY_Z{z:06.3f}'.replace('.','p'),f'横剖：Z={z:.3f} mm',[0,0,1],[0,0,z],[[1,0,0],[0,1,0]],'X','Y') for z in HEIGHTS[part]]
    if part==1:
        for angle in [22.5,67.5,117,120,130,135]:
            t=np.deg2rad(angle);c,s=float(np.cos(t)),float(np.sin(t))
            specs.append((f'RZ_A{angle:05.1f}'.replace('.','p'),f'过轴剖面：方位 {angle:g}°',[-s,c,0],[0,0,0],[[c,s,0],[0,0,1]],'有符号径向坐标','Z'))
    records=[]
    for stem,label,n,o,b,u,v in specs:
        raw=section(mesh,n,o,b)
        # DXF retains raw polygon segments. CSV and drawing share same axes.
        save_dxf(dx/(stem+'.dxf'),raw)
        save_csv(cs/(stem+'.csv'),raw)
        drawn=[np.array(LineString(p).simplify(.001,preserve_topology=True).coords).tolist() for p in raw]
        records.append({'id':stem,'label':label,'normal':n,'plane_origin':o,'basis':b,'axes':[u,v],
                        'dxf':str((dx/(stem+'.dxf')).relative_to(OUT)),
                        'csv':str((cs/(stem+'.csv')).relative_to(OUT)),
                        'polylines':drawn,'raw_point_count':sum(len(p) for p in raw),
                        'max_plot_simplification_mm':.001})
    # Dense series is a geometric reference for varying/nonplanar details.
    # Its spacing is NOT a claimed bound on reconstructed solid error.
    dense=ezdxf.new('R2010');dense.units=4;dense.header['$INSUNITS']=4
    dense_data=[]
    maxz=mesh.bounds[1,2]
    zvertex=np.unique(np.round(mesh.vertices[:,2],4))
    zuniform=np.arange(.001,maxz,.1)
    levels=sorted(set(round(float(z),5) for z in np.r_[zvertex,zuniform,maxz-.001] if .00001<z<maxz-.00001))
    for z in levels:
        paths=section(mesh,[0,0,1],[0,0,z],[[1,0,0],[0,1,0]])
        if not paths:continue
        name=f'Z_{z:08.5f}'.replace('.','p')
        dense.layers.new(name)
        for poly in paths:
            pts=np.array(LineString(poly).simplify(.001,preserve_topology=True).coords)
            dense.modelspace().add_polyline3d([(float(x),float(y),z) for x,y in pts],dxfattribs={'layer':name})
        dense_data.append({'z_mm':z,'polylines':[p.tolist() for p in paths]})
    dense.saveas(dx/'dense_XY_3D_layers.dxf')
    (cs/'dense_XY_raw.json').write_text(json.dumps(dense_data,separators=(',',':')))
    data=json.loads((OUT/'analysis'/f'part_{part:02}_features.json').read_text())
    analytic=[]
    for i,p in enumerate(profiles(data),1):
        pts=p.get('points',p.get('profile',[]))
        if not pts and p.get('closed_loops'):
            name=f'RZ_measured_angle_{p["theta_deg"]:g}.dxf'
            save_dxf(dx/name,p['closed_loops'])
            continue
        if not pts:continue
        if p.get('closed',True) and np.linalg.norm(np.array(pts[0])-np.array(pts[-1]))>1e-8:
            pts=[*pts,pts[0]]
        filename=f'RZ_profile_{i:02}.dxf';save_dxf(dx/filename,[pts])
        analytic.append({'file':filename,**p})
    if data.get('arm_profile_xz'):
        save_dxf(dx/'arm_right_XZ.dxf',[data['arm_profile_xz']])
    # True ARC/LINE sketches preserve analytic circles, unlike mesh polylines.
    for i,pr in enumerate(data.get('local_profiles_xy',[]),1):
        doc=ezdxf.new('R2010');doc.units=4;doc.header['$INSUNITS']=4
        ms=doc.modelspace();pattern=pr.get('pattern',{});count=pattern.get('count',1)
        for repeat in range(count):
            angle=repeat*pattern.get('step_deg',0);t=np.deg2rad(angle)
            rot=np.array([[np.cos(t),-np.sin(t)],[np.sin(t),np.cos(t)]])
            for e in pr.get('elements',[]):
                if e['type']=='line':
                    ms.add_line(tuple(rot@np.array(e['start'])),tuple(rot@np.array(e['end'])))
                elif e['type']=='arc':
                    start,end=e['start_deg']+angle,e['end_deg']+angle
                    if e.get('direction')=='cw':start,end=end,start
                    ms.add_arc(tuple(rot@np.array(e['center'])),e['radius'],start,end)
        doc.saveas(dx/f'analytic_XY_{i:02}.dxf')
    result={'part':part,'source':source.name,'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
            'origin_source_xyz':origin.tolist(),'units':'mm (user confirmed)',
            'sections':records,'analytic_profiles':analytic,'dense_z_count':len(dense_data),
            'dense_max_nominal_spacing_mm':.1,'dense_dxf_simplification_mm':.001}
    (OUT/'analysis'/f'part_{part:02}_sections.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print(f'part {part}: {len(records)} dimensioned section references; {len(dense_data)} dense layers',flush=True)

if __name__=='__main__':
    import sys
    parts=list(map(int,sys.argv[1:])) or list(range(1,7))
    for part in parts:run(part)
