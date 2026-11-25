#!/usr/bin/env python3
"""Real STEP previews with cell normals, no averaged vertex-normal smoothing."""
from pathlib import Path
import importlib.util,shutil,json
import numpy as np,cadquery as cq,vtk
from PIL import Image,ImageDraw
from vtk.util.numpy_support import numpy_to_vtk,numpy_to_vtkIdTypeArray
HERE=Path(__file__).resolve().parent
PROJECT=HERE.parents[1]
PROCESS=PROJECT/'过程资料/主体与陀尖设计V1'
spec=importlib.util.spec_from_file_location('existing_renderer',PROCESS/'scripts/render_variants.py')
r=importlib.util.module_from_spec(spec);spec.loader.exec_module(r)

def actor(shape,color):
 vs,fs=shape.tessellate(.012,.03)
 points=vtk.vtkPoints();points.SetData(numpy_to_vtk(np.array([v.toTuple() for v in vs]),deep=True))
 cells=vtk.vtkCellArray();cells.ImportLegacyFormat(numpy_to_vtkIdTypeArray(np.column_stack([np.full(len(fs),3),fs]).astype(np.int64).ravel(),deep=True))
 mesh=vtk.vtkPolyData();mesh.SetPoints(points);mesh.SetPolys(cells)
 normals=vtk.vtkPolyDataNormals();normals.SetInputData(mesh)
 normals.ComputePointNormalsOff();normals.ComputeCellNormalsOn();normals.ConsistencyOn()
 mapper=vtk.vtkPolyDataMapper();mapper.SetInputConnection(normals.GetOutputPort())
 a=vtk.vtkActor();a.SetMapper(mapper);p=a.GetProperty()
 p.SetColor(*(int(color[i:i+2],16)/255 for i in (1,3,5)))
 p.SetAmbient(.17);p.SetDiffuse(.72);p.SetSpecular(.25);p.SetSpecularPower(45)
 p.SetInterpolationToFlat()
 return a
r.core.actor=actor
E=HERE/'证据';E.mkdir(exist_ok=True)
paths={'基准P1':PROJECT/'STEP零件库/part1/打印适配基准/part1_参数化基准.step',
       '修复前P1-3L':HERE/'旧件归档/part1_三瓣弧肩外壳_修复前.step',
       '修复后P1-3L':PROJECT/'STEP零件库/part1/外形方案/part1_三瓣弧肩外壳.step'}
shapes={k:cq.importers.importStep(str(p)).val() for k,p in paths.items()}
new=shapes['修复后P1-3L'];DEST=PROCESS/'预览图'
for view in ['iso','side','top','bottom']:
 r.render(new,'#6ca4a5','body',view).save(DEST/f'p1-trilobe_{view}.png')
shutil.copy2(DEST/'p1-trilobe_iso.png',E/'p1-trilobe_iso.png')
page=Image.new('RGB',(2700,1470),r.BG);draw=ImageDraw.Draw(page)
draw.text((48,25),'P1-3L · 真实 STEP 曲面修复前后对比',font=r.core.font(48),fill='#1e3147')
draw.text((48,91),'同相机、同尺度、同灯光；三角片独立法向，无顶点法线平滑',font=r.core.font(28),fill='#61758a')
for i,(label,shape) in enumerate(shapes.items()):
 x=i*900
 draw.text((x+40,160),label,font=r.core.font(38),fill='#29445c')
 page.paste(r.render(shape,'#6ca4a5','body','iso',(900,660)),(x,210))
 page.paste(r.render(shape,'#6ca4a5','body','side',(900,430)),(x,870))
 draw=ImageDraw.Draw(page)
 caption=['原圆柱 / 圆锥基体','旧外鼓轮廓；底折角及顶封口','三瓣曲面与原柱、锥 G2 接合'][i]
 draw.text((x+35,1325),caption,font=r.core.font(29),fill='#61758a')
draw.text((45,1410),'总高均为17.10 mm；修复后接口双向差为0；曲面连续性依据STEP D2计算，详见验证JSON。',font=r.core.font(26),fill='#61758a')
page.save(E/'P1_CAD_前后对比.png')
# Reuse the unchanged HX/SP panels; update the P1 column only.
comparison=DEST/'主体外壳_三款对比.png'
archive=HERE/'旧件归档/主体外壳_三款对比_修复前.png'
if not archive.exists():shutil.copy2(comparison,archive)
page=Image.open(comparison).convert('RGB');draw=ImageDraw.Draw(page)
draw.rectangle((0,158,799,1145),fill=r.BG)
draw.text((40,173),'三瓣弧肩外壳 · G2修复',font=r.core.font(35),fill='#29445c')
page.paste(r.render(new,'#6ca4a5','body','iso',(780,590)),(10,228))
page.paste(r.render(new,'#6ca4a5','body','side',(780,300)),(10,797))
draw=ImageDraw.Draw(page)
draw.text((45,1102),'真实曲面相切；上下接口保留',font=r.core.font(26),fill='#61758a')
page.save(comparison)
(E/'CAD预览说明.json').write_text(json.dumps({'source':str(paths['修复后P1-3L']),
 'linearDeflectionMm':.012,'angularDeflectionRad':.03,'normals':'cell normals only, ComputePointNormalsOff',
 'interpolation':'flat','geometrySmoothing':False,'comparison':'identical orthographic camera, scale and lighting',
 'updatedProcessImages':[str(DEST/f'p1-trilobe_{v}.png') for v in ['iso','side','top','bottom']]+[str(comparison)]},ensure_ascii=False,indent=2)+'\n')
print('P1 thumbnails and comparison complete',flush=True)
