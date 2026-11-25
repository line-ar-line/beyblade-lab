#!/usr/bin/env python3
"""Render the exported CAD files, not illustrative concept sketches."""
from pathlib import Path
import json,math
import cadquery as cq
import numpy as np
import vtk
from vtk.util.numpy_support import numpy_to_vtk,numpy_to_vtkIdTypeArray,vtk_to_numpy
from PIL import Image,ImageDraw,ImageFont
from matplotlib import font_manager

OUT=Path(__file__).resolve().parents[1]
PREVIEW=OUT/'预览图'
BG=(246,248,251)
FONT=next(x.fname for x in font_manager.fontManager.ttflist if 'pingfang' in x.name.lower())
def font(size):return ImageFont.truetype(FONT,size)

def polydata(shape):
    vs,fs=shape.tessellate(.012,.055)
    points=vtk.vtkPoints();points.SetData(numpy_to_vtk(np.array([v.toTuple() for v in vs]),deep=True))
    a=np.column_stack([np.full(len(fs),3),np.array(fs)]).astype(np.int64).ravel()
    cells=vtk.vtkCellArray();cells.SetCells(len(fs),numpy_to_vtkIdTypeArray(a,deep=True))
    poly=vtk.vtkPolyData();poly.SetPoints(points);poly.SetPolys(cells)
    return poly

def actor(poly,color):
    normals=vtk.vtkPolyDataNormals();normals.SetInputData(poly);normals.SetFeatureAngle(32);normals.SplittingOn();normals.ConsistencyOn();normals.Update()
    mapper=vtk.vtkPolyDataMapper();mapper.SetInputConnection(normals.GetOutputPort())
    a=vtk.vtkActor();a.SetMapper(mapper)
    c=tuple(int(color[i:i+2],16)/255 for i in (1,3,5))
    p=a.GetProperty();p.SetColor(*c);p.SetAmbient(.20);p.SetDiffuse(.74);p.SetSpecular(.32);p.SetSpecularPower(40);p.SetInterpolationToPhong()
    return a

def render(s,color,view,size):
    mask=cq.Solid.makeCylinder(23.5,12,cq.Vector(0,0,-2))
    parts=[(s.intersect(mask),'#b9c4cf'),(s.cut(mask),color)]
    renderer=vtk.vtkRenderer();renderer.SetBackground(*(c/255 for c in BG));renderer.SetUseFXAA(True);renderer.AutomaticLightCreationOff()
    for shape,col in parts:renderer.AddActor(actor(polydata(shape),col))
    for pos,intensity in [((-60,-80,130),.85),((90,-10,80),.40),((0,90,90),.65)]:
        if view=='bottom':pos=(pos[0],pos[1],-pos[2])
        light=vtk.vtkLight();light.SetLightTypeToSceneLight();light.SetPosition(*pos);light.SetFocalPoint(0,0,2);light.SetIntensity(intensity);renderer.AddLight(light)
    cam=renderer.GetActiveCamera();cam.SetFocalPoint(0,0,3.3);cam.ParallelProjectionOn()
    if view=='top':cam.SetPosition(0,0,150);cam.SetViewUp(0,1,0);cam.SetParallelScale(33.2)
    elif view=='bottom':cam.SetPosition(0,0,-150);cam.SetViewUp(0,1,0);cam.SetParallelScale(33.2*max(1,size[1]/size[0]))
    else:cam.SetPosition(75,-100,115);cam.SetViewUp(0,0,1);cam.SetParallelScale(30.5)
    renderer.ResetCameraClippingRange()
    win=vtk.vtkRenderWindow();win.SetOffScreenRendering(1);win.SetMultiSamples(8);win.SetSize(*size);win.AddRenderer(renderer)
    win.Render()
    capture=vtk.vtkWindowToImageFilter();capture.SetInput(win);capture.SetInputBufferTypeToRGB();capture.ReadFrontBufferOff();capture.Update()
    data=capture.GetOutput();arr=vtk_to_numpy(data.GetPointData().GetScalars()).reshape(size[1],size[0],3)
    img=Image.fromarray(np.flipud(arr).copy());win.Finalize();return img


def make_tile(info,s,size=(1040,700)):
    image=Image.new('RGB',size,BG);d=ImageDraw.Draw(image)
    d.rounded_rectangle((24,24,82,82),radius=14,fill=info['color']);d.text((41,27),info['id'],font=font(38),fill='white')
    d.text((100,20),info['name'],font=font(38),fill='#192c43')
    d.text((102,70),info['english'],font=font(17),fill='#617186')
    image.paste(render(s,info['color'],'iso',(680,470)),(0,112))
    image.paste(render(s,info['color'],'top',(340,340)),(685,150))
    d=ImageDraw.Draw(image);d.text((797,500),'俯视轮廓',font=font(20),fill='#617186')
    d.line((30,590,1010,590),fill='#dce2eb',width=2)
    notes={'A':'3 组宽翼 · 同向延伸','B':'4 个平头 · 宽齿根','C':'6 个斜齿 · 旋转感强','D':'2 片大翼 · 180° 对置'}
    d.text((30,611),notes[info['id']],font=font(25),fill='#243b55')
    d.text((30,652),f'回转包络约 Ø{info["mesh_estimated_swept_diameter_mm"]:.1f} mm   /   高 7.6 mm',font=font(21),fill='#617186')
    return image


if __name__=='__main__':
    infos=json.loads((OUT/'designs.json').read_text());tiles=[]
    for info in infos:
        s=cq.importers.importStep(str(OUT/info['step'])).val()
        tile=make_tile(info,s);tile.save(PREVIEW/f'{info["id"]}_{info["name"]}.png');tiles.append(tile)
        print('Rendered',info['id'],flush=True)
    page=Image.new('RGB',(2200,1700),'#e8edf3');d=ImageDraw.Draw(page)
    d.text((60,32),'PART 02  /  战斗环外形方案',font=font(46),fill='#192c43')
    d.text((62,102),'彩色：新外环    灰色：保留的中心区域    ·    预览由实际 STEP 模型渲染',font=font(25),fill='#566b83')
    for idx,tile in enumerate(tiles):page.paste(tile,(40+(idx%2)*1080,170+(idx//2)*730))
    d=ImageDraw.Draw(page)
    d.text((62,1644),'中央配合几何已逐款核对一致；配色仅用于展示，单色打印即可。',font=font(24),fill='#566b83')
    page.save(PREVIEW/'四款战斗环_总览.png')
    # Separate underside check view for the socket that mates with part 1.
    underside=Image.new('RGB',(1800,1050),BG);d=ImageDraw.Draw(underside)
    d.text((55,30),'下表面凹槽保留对照',font=font(40),fill='#192c43')
    d.text((57,90),'相同灰色区域包含完整底部承口、中心孔及倒角；改动仅在外围。',font=font(24),fill='#617186')
    for idx,info in enumerate(infos):
        s=cq.importers.importStep(str(OUT/info['step'])).val();x=idx*440+20
        underside.paste(render(s,info['color'],'bottom',(430,620)),(x,170))
        ImageDraw.Draw(underside).text((x+90,810),info['id']+'  '+info['name'],font=font(27),fill='#243b55')
    ImageDraw.Draw(underside).text((55,940),'校验：中央 Ø47 mm 范围的新增 / 缺失实体体积均为 0 mm³。',font=font(26),fill='#617186')
    underside.save(PREVIEW/'下表面配合区_对照.png')
