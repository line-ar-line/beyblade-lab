#!/usr/bin/env python3
"""Actual CAD previews with ISO, overhead and low side views."""
from pathlib import Path
import sys,json
import numpy as np
import cadquery as cq
import vtk
from vtk.util.numpy_support import numpy_to_vtk,numpy_to_vtkIdTypeArray,vtk_to_numpy
from PIL import Image,ImageDraw,ImageFont
from matplotlib import font_manager

OUT=Path(__file__).resolve().parents[1]
BG=(242,245,249)
FONT=next(x.fname for x in font_manager.fontManager.ttflist if 'pingfang' in x.name.lower())
def font(n):return ImageFont.truetype(FONT,n)


def actor(shape,col):
    vs,fs=shape.tessellate(.012,.05)
    points=vtk.vtkPoints();points.SetData(numpy_to_vtk(np.array([v.toTuple() for v in vs]),deep=True))
    cells=vtk.vtkCellArray();cells.ImportLegacyFormat(numpy_to_vtkIdTypeArray(np.column_stack([np.full(len(fs),3),fs]).astype(np.int64).ravel(),deep=True))
    mesh=vtk.vtkPolyData();mesh.SetPoints(points);mesh.SetPolys(cells)
    normals=vtk.vtkPolyDataNormals();normals.SetInputData(mesh);normals.SetFeatureAngle(28);normals.SplittingOn();normals.ConsistencyOn()
    mapper=vtk.vtkPolyDataMapper();mapper.SetInputConnection(normals.GetOutputPort())
    a=vtk.vtkActor();a.SetMapper(mapper);p=a.GetProperty()
    p.SetColor(*(int(col[i:i+2],16)/255 for i in (1,3,5)))
    p.SetAmbient(.17);p.SetDiffuse(.72);p.SetSpecular(.43);p.SetSpecularPower(45);p.SetInterpolationToPhong()
    return a


def render(s,color,view,size,mono=False):
    mask=cq.Solid.makeCylinder(23.5,22,cq.Vector(0,0,-3))
    parts=[(s,color)] if mono else [(s.intersect(mask),'#b3c0ce'),(s.cut(mask),color)]
    r=vtk.vtkRenderer();r.SetBackground(*(x/255 for x in BG));r.SetUseFXAA(True);r.AutomaticLightCreationOff()
    for shape,col in parts:r.AddActor(actor(shape,col))
    for pos,intensity in [((-70,-80,135),.9),((95,-10,90),.30),((0,95,70),.58)]:
        if view=='bottom':pos=(pos[0],pos[1],-pos[2])
        light=vtk.vtkLight();light.SetLightTypeToSceneLight();light.SetPosition(*pos);light.SetFocalPoint(0,0,4);light.SetIntensity(intensity);r.AddLight(light)
    cam=r.GetActiveCamera();cam.SetFocalPoint(0,0,4.8);cam.ParallelProjectionOn();cam.SetViewUp(0,0,1)
    if view=='top':cam.SetPosition(0,0,160);cam.SetViewUp(0,1,0);scale=35
    elif view=='bottom':cam.SetPosition(0,0,-160);cam.SetViewUp(0,1,0);scale=35
    elif view=='side':cam.SetPosition(0,-170,16);scale=12
    elif view=='high':cam.SetPosition(95,-130,155);scale=32.5
    else:cam.SetPosition(95,-130,105);scale=27
    cam.SetParallelScale(max(scale,35*size[1]/size[0]))
    r.ResetCameraClippingRange()
    win=vtk.vtkRenderWindow();win.SetOffScreenRendering(1);win.SetMultiSamples(8);win.SetSize(*size);win.AddRenderer(r);win.Render()
    cap=vtk.vtkWindowToImageFilter();cap.SetInput(win);cap.SetInputBufferTypeToRGB();cap.ReadFrontBufferOff();cap.Update()
    arr=vtk_to_numpy(cap.GetOutput().GetPointData().GetScalars()).reshape(size[1],size[0],3)
    im=Image.fromarray(np.flipud(arr).copy());win.Finalize();return im


def make_detail(d,s):
    page=Image.new('RGB',(1800,1120),BG);draw=ImageDraw.Draw(page)
    draw.rounded_rectangle((40,34,110,104),14,fill=d['color']);draw.text((57,37),d['id'],font=font(48),fill='white')
    draw.text((136,24),d['name'],font=font(48),fill='#1e3147')
    draw.text((139,83),d['english'],font=font(23),fill='#687d93')
    page.paste(render(s,d['color'],'iso',(1120,740)),(0,150))
    page.paste(render(s,d['color'],'top',(550,550)),(1210,120))
    page.paste(render(s,d['color'],'side',(650,270)),(1110,735))
    draw=ImageDraw.Draw(page);draw.text((1420,675),'俯视：翼片与开口',font=font(24),fill='#687d93')
    draw.text((1300,1005),'侧视：厚度与上下层次',font=font(24),fill='#687d93')
    notes={'E':'隆起主翼 / 后掠副爪 / 弧形透空','F':'六组斜脊 / 曲面肩部 / 翼间窗口','G':'高位装甲 / 低位副翼 / 脊线凹槽'}
    draw.text((45,910),notes[d['id']],font=font(31),fill='#233d56')
    draw.text((47,971),f'回转包络约 Ø{d["swept_envelope_diameter_mm"]:.1f} mm   ·   外环最高 {d["height_mm"]:.1f} mm',font=font(25),fill='#61758a')
    draw.text((47,1020),'中央配合区域沿用已打印验证的 part2，几何核对一致。',font=font(24),fill='#61758a')
    return page


if __name__=='__main__':
    rows=json.loads((OUT/'designs.json').read_text());heroes=[]
    for d in rows:
        s=cq.importers.importStep(str(OUT/d['step'])).val()
        detail=make_detail(d,s);detail.save(OUT/'预览图'/f'{d["id"]}_{d["name"]}_三视预览.png')
        render(s,d['color'],'iso',(1600,1100),True).save(OUT/'预览图'/f'{d["id"]}_{d["name"]}_单色实物形态.png')
        heroes.append(render(s,d['color'],'iso',(780,600)))
        print('Rendered',d['id'],flush=True)
    page=Image.new('RGB',(2400,1120),BG);draw=ImageDraw.Draw(page)
    draw.text((50,30),'战斗环 V2  /  立体翼面与层叠结构',font=font(48),fill='#1e3147')
    draw.text((53,100),'参考 Dran Strike 的外环形态 · 保留原 part2 配合区 · 以下为实际 CAD 模型渲染',font=font(27),fill='#61758a')
    labels={'E':'三片主翼 + 三片低位副翼','F':'六组曲面斜翼 + 六处通窗','G':'四组上下错层 + 顶部脊槽'}
    for j,(d,hero) in enumerate(zip(rows,heroes)):
        x=j*800
        draw.text((x+45,203),d['id']+'  '+d['name'],font=font(40),fill=d['color'])
        page.paste(hero,(x+10,270))
        draw=ImageDraw.Draw(page)
        draw.text((x+45,865),labels[d['id']],font=font(28),fill='#233d56')
        draw.text((x+45,920),f'约 Ø{d["swept_envelope_diameter_mm"]:.1f} × {d["height_mm"]:.1f} mm',font=font(28),fill='#61758a')
    draw.text((53,1030),'灰色：保留的中心区域   /   彩色：新设计外环；配色仅用于展示，可单色打印。',font=font(27),fill='#61758a')
    page.save(OUT/'预览图'/'三款立体战斗环_总览.png')
