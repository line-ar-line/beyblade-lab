#!/usr/bin/env python3
"""Measured orthographic reference drawings from the original STL files.

First-angle layout. Visible/hidden edges are resolved by clipping candidate
edges against projected triangles and comparing linear depth, without raster
depth sampling. Mesh seams below 12 degrees are suppressed except silhouettes.
"""
from pathlib import Path
import argparse
import hashlib
import json
import time

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.patches import Rectangle
from matplotlib import font_manager
import numpy as np
import shapely
from shapely.geometry import LineString
from shapely.strtree import STRtree
import trimesh

OUT = Path(__file__).resolve().parents[1]
ROOT = OUT.parent
FONT = '/System/Library/Fonts/Supplemental/Arial Unicode.ttf'
font_manager.fontManager.addfont(FONT)
plt.rcParams.update({'font.family': font_manager.FontProperties(fname=FONT).get_name(),
                     'font.size': 8, 'axes.unicode_minus': False,
                     'pdf.fonttype': 42, 'svg.fonttype': 'path'})
INK = '#142432'
GRAY = '#65717b'
BLUE = '#19617b'
SCALE = 2.0
VIEW = {
    'front': np.array([[1,0,0],[0,0,1],[0,-1,0]]),
    'right': np.array([[0,1,0],[0,0,1],[1,0,0]]),
    'top': np.eye(3),
}


def merged_paths(segments):
    if not segments:
        return []
    lines = []
    for a,b in segments:
        a,b=np.round(a,5),np.round(b,5)
        if np.linalg.norm(b-a) > 1e-5:
            lines.append(LineString([a,b]))
    if not lines:
        return []
    merged=shapely.line_merge(shapely.unary_union(lines))
    geoms=[merged] if merged.geom_type=='LineString' else list(merged.geoms)
    return [np.array(g.coords) for g in geoms if g.geom_type=='LineString']


def orthographic_lines(mesh, basis):
    vertices=mesh.vertices @ basis.T
    triangles=vertices[mesh.faces]
    e1=triangles[:,1,:2]-triangles[:,0,:2]
    e2=triangles[:,2,:2]-triangles[:,0,:2]
    det=e1[:,0]*e2[:,1]-e1[:,1]*e2[:,0]
    nondegenerate=np.abs(det)>1e-9
    triangles=triangles[nondegenerate]
    det=det[nondegenerate]
    uv=triangles[:,:,:2]
    delta=np.roll(uv,-1,axis=1)-uv
    orientation=np.sign(det)
    matrices=np.concatenate([uv,np.ones((*uv.shape[:2],1))],axis=2)
    # Per-triangle height plane w = a*u+b*v+c.
    planes=np.linalg.solve(matrices,triangles[:,:,2,None])[...,0]
    tree=STRtree(shapely.polygons(uv))

    adjacent=mesh.face_adjacency
    front=mesh.face_normals @ basis[2] > 1e-8
    silhouettes=front[adjacent[:,0]] != front[adjacent[:,1]]
    features=mesh.face_adjacency_angles > np.deg2rad(12)
    edges=mesh.face_adjacency_edges[silhouettes|features]
    visible=[]
    hidden=[]
    counts={'candidate_edges':len(edges)}
    for edge in edges:
        a,b=vertices[edge]
        p=a[:2]
        dp=b[:2]-p
        if np.linalg.norm(dp)<1e-6:
            continue
        ids=tree.query(LineString([p,p+dp]))
        ranges=[]
        if len(ids):
            side=orientation[ids,None]
            rel=p-uv[ids]
            d=delta[ids]
            c0=side*(d[:,:,0]*rel[:,:,1]-d[:,:,1]*rel[:,:,0])
            cd=side*(d[:,:,0]*dp[1]-d[:,:,1]*dp[0])
            lower=np.zeros(len(ids))
            upper=np.ones(len(ids))
            ok=np.ones(len(ids),dtype=bool)
            # Clip the edge to each projected triangle with minimal edge slack.
            for k in range(3):
                up=cd[:,k]>1e-12
                down=cd[:,k]<-1e-12
                parallel=~(up|down)
                crossing=(-1e-9-c0[:,k])/np.where(parallel,1,cd[:,k])
                lower=np.where(up,np.maximum(lower,crossing),lower)
                upper=np.where(down,np.minimum(upper,crossing),upper)
                ok &= ~(parallel & (c0[:,k]<-1e-9))
            co=planes[ids]
            depth0=co[:,0]*p[0]+co[:,1]*p[1]+co[:,2]-a[2]
            depth_delta=co[:,0]*dp[0]+co[:,1]*dp[1]-(b[2]-a[2])
            # Hide only when occluder is more than 0.001 mm nearer the camera.
            up=depth_delta>1e-10
            down=depth_delta<-1e-10
            flat=~(up|down)
            crossing=(0.001-depth0)/np.where(flat,1,depth_delta)
            lower=np.where(up,np.maximum(lower,crossing),lower)
            upper=np.where(down,np.minimum(upper,crossing),upper)
            ok &= ~(flat & (depth0<=0.001))
            ok &= (upper-lower)>1e-8
            intervals=sorted(zip(lower[ok],upper[ok]))
            for lo,hi in intervals:
                lo,hi=max(0,float(lo)),min(1,float(hi))
                if hi-lo<=1e-8:
                    continue
                if ranges and lo<=ranges[-1][1]+1e-7:
                    ranges[-1][1]=max(ranges[-1][1],hi)
                else:
                    ranges.append([lo,hi])
        t=0.0
        for lo,hi in ranges:
            if lo>t+1e-8: visible.append((p+dp*t,p+dp*lo))
            hidden.append((p+dp*lo,p+dp*hi))
            t=hi
        if t<1-1e-8: visible.append((p+dp*t,p+dp))
    counts.update({'visible_segments':len(visible),'hidden_segments':len(hidden),
                   'projected_bounds_mm':[vertices[:,:2].min(axis=0).tolist(),vertices[:,:2].max(axis=0).tolist()]})
    return merged_paths(visible),merged_paths(hidden),counts


def line(ax,points,color=INK,lw=0.45,ls='-',zorder=2):
    p=np.array(points)
    ax.plot(p[:,0],p[:,1],color=color,lw=lw,ls=ls,zorder=zorder)


def dim_h(ax,x0,x1,y_edge,y,text):
    for x in [x0,x1]:line(ax,[(x,y_edge),(x,y-1.5)],GRAY,0.35)
    ax.annotate('',(x0,y),(x1,y),arrowprops={'arrowstyle':'<->','lw':0.5,'color':INK,'shrinkA':0,'shrinkB':0,'mutation_scale':6})
    ax.text((x0+x1)/2,y+1.5,text,ha='center',va='bottom',fontsize=8,color=INK,
            bbox={'facecolor':'white','edgecolor':'none','pad':0.5},zorder=5)


def dim_v(ax,y0,y1,x_edge,x,text):
    for y in [y0,y1]:line(ax,[(x_edge,y),(x+1.5,y)],GRAY,0.35)
    # Short height dimensions use external arrows to keep the number readable.
    ax.annotate('',(x,y0),(x,y1),arrowprops={'arrowstyle':'<->','lw':0.5,'color':INK,'shrinkA':0,'shrinkB':0,'mutation_scale':6})
    ax.text(x+1.4,(y0+y1)/2,text,rotation=90,ha='left',va='center',fontsize=8,color=INK,
            bbox={'facecolor':'white','edgecolor':'none','pad':0.4},zorder=5)


def add_view(ax,mesh,key,origin):
    basis=VIEW[key]
    visible,hidden,stats=orthographic_lines(mesh,basis)
    origin=np.array(origin)
    pv=mesh.vertices@basis.T
    for paths,color,lw,ls,order in [(hidden,'#78838a',0.4,(0,(3.2,2.1)),2),
                                  (visible,INK,0.8,'solid',3)]:
        if paths:
            ax.add_collection(LineCollection([p*SCALE+origin for p in paths],colors=color,
                                             linewidths=lw,linestyles=ls,zorder=order))
    lo=pv[:,:2].min(axis=0)*SCALE+origin
    hi=pv[:,:2].max(axis=0)*SCALE+origin
    # Center/reference axes are drawn through the bbox center, not asserted to
    # be exact analytic symmetry axes for asymmetrical details.
    line(ax,[(origin[0],lo[1]-3),(origin[0],hi[1]+3)],'#a5b3bc',0.35,(0,(7,2,1,2)),1)
    if key=='top':
        line(ax,[(lo[0]-3,origin[1]),(hi[0]+3,origin[1])],'#a5b3bc',0.35,(0,(7,2,1,2)),1)
    return lo,hi,stats


def draw_part(row):
    path=ROOT/'战斗陀螺_stls'/row['source']
    assert hashlib.sha256(path.read_bytes()).hexdigest()==row['source_sha256']
    mesh=trimesh.load_mesh(path,process=True)
    bounds=mesh.bounds.copy()
    mesh.apply_translation(-(bounds[0]+bounds[1])/2)
    assert np.allclose(mesh.extents,row['dimensions_xyz_mm'],atol=1e-8)
    part=int(row['part_id'].split('_')[1])
    fig=plt.figure(figsize=(297/25.4,210/25.4),facecolor='white')
    ax=fig.add_axes([0,0,1,1]);ax.set_xlim(0,297);ax.set_ylim(0,210);ax.set_aspect('equal');ax.axis('off')
    ax.add_patch(Rectangle((8,11),281,191,fill=False,edgecolor='#a8b1b8',linewidth=0.55))
    ax.text(15,195,f'战斗陀螺 · 零件 {part:02d} 三视图',ha='left',va='center',fontsize=15,color=INK)
    ax.text(282,195,'STL 正投影参考图',ha='right',va='center',fontsize=9,color=GRAY)
    line(ax,[(8,188),(289,188)],'#a8b1b8',0.5)

    # First-angle: right view on left, top view below front. All 2:1.
    centers={'right':(75,155),'front':(210,155),'top':(210,81)}
    captions={'right':'右视图  (+X → −X)','front':'主视图  (−Y → +Y)','top':'俯视图  (+Z → −Z)'}
    stats={}
    limits={}
    for key in ['right','front','top']:
        lo,hi,s=add_view(ax,mesh,key,centers[key])
        limits[key]=(lo,hi);stats[key]=s
        label_y=181 if key!='top' else hi[1]+5
        ax.text(centers[key][0],label_y,captions[key],ha='center',va='center',fontsize=9,color=BLUE)
    x,y,z=mesh.extents
    lo,hi=limits['top']
    dim_h(ax,lo[0],hi[0],lo[1],lo[1]-8,f'{x:.3f}')
    dim_v(ax,lo[1],hi[1],hi[0],hi[0]+7,f'{y:.3f}')
    lo,hi=limits['front']
    dim_v(ax,lo[1],hi[1],hi[0],hi[0]+7,f'{z:.3f}')

    # A separate information panel occupies unused lower-left view space.
    ax.add_patch(Rectangle((16,30),116,89,fill=False,edgecolor='#b6c0c6',linewidth=0.55))
    ax.text(22,111,'图纸说明',fontsize=10,color=INK,va='center')
    line(ax,[(16,104),(132,104)],'#b6c0c6',0.4)
    notes=[('单位 / 比例','mm  /  2:1（A4，实际大小打印）'),
           ('投影方式','第一角法：右视在左，俯视在下'),
           ('外形 X × Y × Z',f'{x:.3f} × {y:.3f} × {z:.3f} mm'),
           ('尺寸性质','STL 包围盒实测值，未注公差未指定')]
    yy=96
    for title,body in notes:
        ax.text(22,yy,title,fontsize=7.4,color=GRAY,va='center')
        ax.text(22,yy-5,body,fontsize=8,color=INK,va='center')
        yy-=14
    line(ax,[(22,38),(34,38)],INK,0.8)
    ax.text(37,38,'可见线',fontsize=7.4,va='center',color=GRAY)
    line(ax,[(62,38),(74,38)],'#78838a',0.4,(0,(3.2,2.1)))
    ax.text(77,38,'隐藏线',fontsize=7.4,va='center',color=GRAY)
    ax.text(16,23,'参考图：孔径、槽宽及配合公差未在本图定义。',fontsize=7.2,color=GRAY)
    if part in [5,6]:ax.text(16,17,'零件 05 / 06 为镜像对应件，请分别使用。',fontsize=7.2,color=BLUE)
    ax.text(9,6,f'源文件：{row["source"]}',fontsize=6.8,color=GRAY,va='center')
    ax.text(288,6,f'2026-11-11  |  PART {part:02d}  |  1 / 1',fontsize=6.8,color=GRAY,ha='right',va='center')
    return fig,{'part_id':row['part_id'],'source':row['source'],'source_sha256':row['source_sha256'],
                'dimensions_xyz_mm':mesh.extents.tolist(),'views':stats,'sheet_mm':[297,210],
                'scale':2,'projection':'first_angle','occlusion_depth_tolerance_mm':0.001,
                'feature_angle_threshold_deg':12}


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--part',type=int);args=parser.parse_args()
    rows=json.loads((ROOT/'战斗陀螺_CAD输出/dimensions_and_validation.json').read_text())
    if args.part:rows=[r for r in rows if int(r['part_id'].split('_')[1])==args.part]
    result=[]
    combined=OUT/('战斗陀螺_六零件三视图.pdf' if not args.part else 'qa/test.pdf')
    with PdfPages(combined) as all_pdf:
        all_pdf.infodict().update({'Title':'战斗陀螺 · 六零件三视图','Author':'STL geometry reconstruction','Subject':'First-angle orthographic reference drawings, mm, 2:1 at A4'})
        for row in rows:
            t=time.monotonic();fig,audit=draw_part(row)
            stem=row['part_id']+'_三视图'
            fig.savefig(OUT/'PNG'/f'{stem}.png',dpi=220)
            fig.savefig(OUT/'SVG'/f'{stem}.svg')
            fig.savefig(OUT/'PDF'/f'{stem}.pdf')
            all_pdf.savefig(fig)
            plt.close(fig)
            result.append(audit)
            print(f'{stem}: complete in {time.monotonic()-t:.1f}s',flush=True)
    name='drawing_validation.json' if not args.part else f'qa/part_{args.part:02d}_validation.json'
    (OUT/name).write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')


if __name__=='__main__':main()
