"""Generate reproducible visual comparisons and a Chinese validation report."""
from pathlib import Path
import json,platform,sys
import numpy as np
import trimesh
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.colors import LightSource
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
from shapely.geometry import Point
from validate import source_mesh,section

OUT=Path(__file__).resolve().parent


def draw_boundary(ax,shape,color,label=None,linestyle='-',linewidth=1.3):
    boundary=shape.boundary
    if boundary.is_empty:return
    lines=[boundary] if boundary.geom_type=='LineString' else boundary.geoms
    for i,line in enumerate(lines):
        xy=np.array(line.coords)
        ax.plot(xy[:,0],xy[:,1],color=color,ls=linestyle,lw=linewidth,label=label if i==0 else None)


def overview():
    fig=plt.figure(figsize=(15,9),facecolor='#f7f9fc')
    colors=['#448cc0','#c4924c','#699e8b','#9c81bb','#5b9bc2','#bc7590']
    for n,color in enumerate(colors,1):
        mesh=trimesh.load_mesh(OUT/'STL'/f'part_{n:02}_rebuilt.stl')
        ax=fig.add_subplot(2,3,n,projection='3d',computed_zorder=False)
        rgb=np.array(matplotlib.colors.to_rgb(color));light=np.array([-.4,-.4,1]);light/=np.linalg.norm(light)
        shade=.42+.58*np.maximum(0,mesh.face_normals@light)
        faces=Poly3DCollection(mesh.triangles,facecolors=np.clip(shade[:,None]*rgb,0,1),
                               linewidth=0,edgecolors='none',antialiaseds=False,rasterized=True,zsort='average')
        ax.add_collection3d(faces)
        a,b=mesh.bounds;center=(a+b)/2;span=max(mesh.extents)*.54
        ax.set(xlim=(center[0]-span,center[0]+span),ylim=(center[1]-span,center[1]+span),
               zlim=(center[2]-span,center[2]+span))
        ax.set_box_aspect((1,1,1),zoom=1.22);ax.view_init(elev=31,azim=-58)
        ax.set_proj_type('ortho')
        ax.set_axis_off();ax.set_facecolor('#f7f9fc')
        d=json.loads((OUT/'validation'/f'part_{n:02}_build.json').read_text())
        dims=' x '.join(f'{x:.3f}'.rstrip('0').rstrip('.') for x in d['dimensions_xyz_mm'])
        ax.text2D(.04,.96,f'PART {n:02}   |   {dims} mm\n{d["faces"]} CAD faces; one valid solid',
                  transform=ax.transAxes,fontsize=11,va='top',color='#263445')
    fig.suptitle('CadQuery rebuilt geometry',fontsize=23,x=.05,y=.98,ha='left',color='#1e2c3d')
    fig.text(.05,.925,'Analytic revolutions, extrusions, fillets and cuts; Part 01 also uses smooth cam lofts. Views have individual scales.',fontsize=11,color='#53647a')
    fig.subplots_adjust(left=.01,right=.99,bottom=.02,top=.88,wspace=.01,hspace=.03)
    fig.savefig(OUT/'preview'/'rebuilt_overview.png',dpi=180,facecolor=fig.get_facecolor());plt.close(fig)


def cusp_detail():
    original,_=source_mesh(1);cad=trimesh.load_mesh(OUT/'STL'/'part_01_rebuilt.stl')
    fig,axes=plt.subplots(1,2,figsize=(13.5,5.3),facecolor='white')
    source_color='#263445';cad_color='#1d9bb9'
    for ax,axis,value,limits,xlabel,ylabel in [
        (axes[0],2,3.987,(-1.60,-1.05,-8.80,-8.15),'X (mm)','Y (mm)'),
        (axes[1],0,1.32,(-8.80,-8.15,3.97,4.035),'Y (mm)','Z (mm)')]:
        a,b=section(original,axis,value),section(cad,axis,value)
        draw_boundary(ax,a,source_color,'Source STL',linewidth=1.8)
        draw_boundary(ax,b,cad_color,'Rebuilt CAD','--',1.8)
        ax.set_xlim(limits[:2]);ax.set_ylim(limits[2:]);ax.set_xlabel(xlabel);ax.set_ylabel(ylabel)
        ax.grid(color='#e3e8ef',lw=.6);ax.spines[['top','right']].set_visible(False)
        ax.legend(loc='lower left',fontsize=9)
        ax.set_title(f'Part 01: {"XYZ"[axis]} = {value:.3f} mm',loc='left',fontsize=13)
    axes[0].set_aspect('equal')
    fig.suptitle('Part 01: small local difference at the lower cam transition',x=.055,ha='left',fontsize=17)
    fig.text(.055,.025,'The source has four local cusps down to Z = 3.978953 mm; the nominal reconstruction retains the Z = 4.000 mm platform.\n'
             'The XY boundary separation near this step is about 0.140 mm; it is a different quantity from the nearest 3D surface distance.',fontsize=10,color='#485c72')
    fig.subplots_adjust(left=.07,right=.98,top=.82,bottom=.24,wspace=.25)
    fig.savefig(OUT/'preview'/'part_01_cam_difference.png',dpi=180);plt.close(fig)


def section_overlays(reports):
    fig,axes=plt.subplots(2,3,figsize=(14,9))
    for n,ax in enumerate(axes.flat,1):
        r=reports[n-1];original,_=source_mesh(n)
        cad=trimesh.load_mesh(OUT/'STL'/f'part_{n:02}_rebuilt.stl')
        row=max([row for row in r['sections'] if row['axis']=='Z'],key=lambda row:row['boundary_hausdorff_mm'])
        z=row['coordinate_mm'];a=section(original,2,z);b=section(cad,2,z)
        draw_boundary(ax,a,'#263445','Source STL',linewidth=1.4)
        draw_boundary(ax,b,'#1d9bb9','Rebuilt CAD','--',.9)
        ax.set_aspect('equal');ax.grid(color='#e3e8ef',lw=.5)
        ax.spines[['top','right']].set_visible(False)
        ax.set_title(f'Part {n:02} | Z = {z:.3f} mm\nsection boundary max = {row["boundary_hausdorff_mm"]:.5f} mm',loc='left',fontsize=11)
        ax.set_xlabel('X (mm)');ax.set_ylabel('Y (mm)')
        if n==1:ax.legend(fontsize=8,loc='upper right')
    fig.suptitle('Worst horizontal section for each part',x=.055,ha='left',fontsize=18)
    fig.text(.055,.025,'Source and CAD are aligned only by the fitted geometric axis. Curves largely overlap at this scale; see the separate Part 01 detail.',fontsize=10,color='#485c72')
    fig.tight_layout(rect=(.02,.05,.99,.94));fig.savefig(OUT/'preview'/'section_comparisons.png',dpi=180);plt.close(fig)


def main():
    reports=[json.loads((OUT/'validation'/f'part_{n:02}_geometry.json').read_text()) for n in range(1,7)]
    overview();section_overlays(reports);cusp_detail()
    summary=[]
    for r in reports:
        summary.append(dict(part=r['part'],dimensions_xyz_mm=r['cad']['dimensions_xyz_mm'],cad_faces=r['cad']['faces'],
                     one_valid_solid=r['cad']['valid'] and r['cad']['solids']==1,
                     step_readback_valid=r['cad']['step_readback_valid'],
                     sampled_surface_max_mm=r['sampled_symmetric_max_mm'],
                     sampled_p99_max_mm=max(r['source_to_cad']['p99_mm'],r['cad_to_source']['p99_mm']),
                     section_boundary_max_mm=r['max_section_boundary_distance_mm'],
                     volume_difference_percent=r['volume_difference_percent'],
                     section_count=r['section_count'],
                     surface_probe_count=r['source_to_cad']['count']+r['cad_to_source']['count'],
                     source_hash_unchanged=r['source_hash_unchanged'],
                     status='valid solid; local cam-platform difference disclosed' if r['part']==1 else 'valid solid; close agreement with source mesh'))
    result=dict(units='mm',parts=summary,total_sections=sum(r['section_count'] for r in reports),
                total_surface_probes=sum(r['surface_probe_count'] for r in summary),
                environment=dict(python=sys.version.split()[0],platform=platform.platform(),cadquery='2.8.0',occt='7.9.3'),
                part_01_local_difference=dict(source_cusp_min_z_mm=3.97895336,nominal_platform_z_mm=4,
                                             vertical_difference_mm=.02104664,
                                             maximum_sampled_section_boundary_mm=reports[0]['max_section_boundary_distance_mm']),
                limitations=['Sampled distances are not a certified continuous Hausdorff bound.',
                             'Nominal inferred dimensions do not establish original manufacturing tolerances.',
                             'STEP contains geometric BRep entities, not native SolidWorks feature history.'])
    (OUT/'validation'/'summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    rows=[]
    for r in summary:
        dims=' × '.join(f'{d:.3f}' for d in r['dimensions_xyz_mm'])
        rows.append(f'| {r["part"]} | {dims} | {r["cad_faces"]} | {r["sampled_surface_max_mm"]:.5f} | {r["sampled_p99_max_mm"]:.5f} | {r["section_boundary_max_mm"]:.5f} | {r["volume_difference_percent"]:+.5f}% | {r["section_count"]} |')
    text='''# CadQuery 重建与几何校验报告

本次从已有 STL 的尺寸和截面数据重新建立 6 个实体。建模脚本不导入 STL 或旧 STEP，主体由圆柱、圆锥、旋转轮廓、解析圆弧、拉伸、布尔切除、倒角和圆角构造；1 号的周向凸轮使用光滑放样。单位全部为 mm。

6 个重建结果均为一个有效、正体积的封闭实体；全部 STEP 导出后重新读取成功，读取后仍为一个有效实体。原始 STL 的 SHA-256 校验一致。2–6 号与原网格的吻合程度较高；1 号保留名义凸轮平台，存在下文明确列出的局部差异。

## 数值结果

外形尺寸由 CAD 的精确曲面计算，不使用显示三角网格包围盒。尺寸方向为本项目记录的局部 XYZ。表面偏差取两方向采样距离的较大值；P99 为两方向采样集合的 99 百分位较大值。由于包含边、顶点和局部加密点，P99 不代表表面积占比。截面偏差为指定剖切平面中的二维边界 Hausdorff 距离，与三维最近距离含义不同。

| 零件 | CAD 外形 XYZ / mm | CAD 面数 | 双向采样最大偏差 / mm | 双向 P99 / mm | 最大截面边界偏差 / mm | CAD 相对 STL 体积差 | 截面数 |
|---|---|---:|---:|---:|---:|---:|---:|
'''+ '\n'.join(rows)+f'''

共检查 **{result['total_sections']} 个截面**、**{result['total_surface_probes']:,} 个表面探测点**。模型中 2–6 号全部为平面、圆柱面和圆锥面；1 号还包含 8 个 B 样条面，用于凸轮及其边界。

## 1 号的局部差异

原 STL 在下部凸轮与最低平台的四处交界存在局部下凹，最低顶点为 Z=3.97895336 mm，比名义 Z=4 mm 平台低约 **0.02105 mm**。重建使用名义 Z=4 mm 平台，没有复刻这处下凹。STL 无法说明它是设计细节还是离散过程造成的局部变化，因此不能认定两者完全等同。

在 Z=3.987 mm 剖面，这个很小的高度差使平台附近的二维轮廓边界相差约 **0.13958 mm**。这不是整个零件的三维表面误差；表中分别记录了三维采样距离和二维截面距离。已对下凹顶点相邻三角面使用 50 等分的重心坐标网格补充采样，以覆盖面积很小、容易被随机采样漏掉的区域。

![1 号凸轮差异](preview/part_01_cam_difference.png)

该差异是本次重建的已知限制。若此处直接影响锁止手感或配合，需要结合实体测量和装配目的决定是否保留原网格中的下凹。报告不将其视为制造公差合格判定。

## 校验方法

1. 在 CadQuery/OCCT 中检查有效性、实体数、正体积；将实际导出的 STEP 重新读取，并检查实体有效性及体积变化。
2. 将原 STL 平移到已拟合的轴心，Z=底面。不作缩放、ICP 或额外旋转。坐标变换与源哈希记录于 `reference/source_manifest.json`。
3. 用绝对线性离散设置 0.0005 mm、角度设置 0.03 rad 将新 CAD 导出 STL。对双方的全部顶点、三角面重心、唯一边中点及各 20,000 个固定随机种子的面积加权表面点，分别计算到另一网格的最近距离。1 号增加上述局部密集采样。
4. 每件检查至少 51 个均匀水平截面，并在已知特征高度的上下两侧增加剖切，同时检查 12 个垂直截面。避开与台阶面完全重合或圆柱相切的退化平面。对截面比较面积、对称差面积及边界 Hausdorff 距离。
5. 独立修改参数验证：2 号孔半径 7.25→7.45 mm，指定测试点从实体内移到孔内；6 号窗宽通过自身 overrides 从 4.5→5.0 mm。两种修改均重新生成一个有效实体，体积按预期减小。交付模型仍为名义参数。

这些距离来自有限采样及三角网格比较，不是连续曲面的严格最大误差证明。STL 本身的弦差、单精度坐标误差以及反推名义尺寸都会影响结果。尺寸的小数位不代表加工精度，也不能反推出原设计公差、材料或全部草图约束。

## 文件与复现

- `STEP/part_XX_rebuilt.step`：重新构造的 CAD 实体，和之前网格直接转成的 STEP 不同。
- `models.py`、`parameters.json`：可修改的 CadQuery 建模程序与参数。
- `build.py`：构建、导出及 STEP 重新读取检查。
- `validate.py`：独立几何比较；`make_report.py`：生成本报告和预览。
- `validation/part_XX_geometry.json`：逐件完整数值及最差点坐标；`part_XX_distances.npz`：表面采样点与距离。
- `reference/STL/`：原 STL 的只读用途副本；哈希与原始名称见 manifest。
- `preview/`：模型总览、截面对比与 1 号局部差异图。

```bash
python build.py
python validate.py
python make_report.py
```

脚本安装与编辑说明见 `README.md`。本次环境为 Python {sys.version.split()[0]}、CadQuery 2.8.0、OCCT 7.9.3。没有 SolidWorks 运行环境，未做 SolidWorks 内部导入测试，也没有生成含原生草图和特征树的 SLDPRT；可编辑历史由 CadQuery 源码提供。

![模型总览](preview/rebuilt_overview.png)

![截面对比](preview/section_comparisons.png)
'''
    (OUT/'几何校验报告.md').write_text(text,encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
