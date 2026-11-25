#!/usr/bin/env python3
"""Preview the validated STEP and its exact material display partitions."""
from pathlib import Path
import json,importlib.util,math
import cadquery as cq
import vtk,numpy as np
from vtk.util.numpy_support import vtk_to_numpy,numpy_to_vtk,numpy_to_vtkIdTypeArray
from PIL import Image,ImageDraw

OUT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('render_core',OUT.parent/'战斗环_立体设计V2/scripts/render_designs.py')
core=importlib.util.module_from_spec(spec);spec.loader.exec_module(core)
font=core.font;BG=(242,245,249)
COLORS={'center':'#b5c2d0','silver':'#b9c5d2','blue':'#2852b5','gold':'#d6a039'}

def surface_actor(s,regions):
    # Render only faces of the final solid. Rendering separate touching color
    # volumes also displays coincident internal faces and creates z-fighting.
    vertices=[];faces=[];colors=[];counts={}
    solid_regions={k:v.Solids() for k,v in regions.items()}
    for face in s.Faces():
        vs,ts=face.tessellate(.012,.05)
        if not ts:continue
        xyz=np.array([v.toTuple() for v in vs]);tri=xyz[np.asarray(ts)]
        vectors=np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0])
        j=int(np.linalg.norm(vectors,axis=1).argmax())
        point=tri[j].mean(axis=0)
        uv=face.paramAt(tuple(point));on_face=face.positionAt(*uv)
        inside=on_face-face.normalAt(on_face).multiply(.002)
        if math.hypot(on_face.x,on_face.y)<23.501:label='center'
        elif any(t.isInside(inside,.004) for t in solid_regions['gold']):label='gold'
        elif any(t.isInside(inside,.004) for t in solid_regions['blue']):label='blue'
        else:label='silver'
        counts[label]=counts.get(label,0)+1
        rgb=[int(COLORS[label][i:i+2],16) for i in (1,3,5)]
        offset=len(vertices);vertices.extend(xyz);faces.extend(np.asarray(ts)+offset);colors.extend([rgb]*len(ts))
    points=vtk.vtkPoints();points.SetData(numpy_to_vtk(np.asarray(vertices),deep=True))
    cells=vtk.vtkCellArray();cells.ImportLegacyFormat(numpy_to_vtkIdTypeArray(np.column_stack([np.full(len(faces),3),faces]).astype(np.int64).ravel(),deep=True))
    mesh=vtk.vtkPolyData();mesh.SetPoints(points);mesh.SetPolys(cells)
    mesh.GetCellData().SetScalars(numpy_to_vtk(np.asarray(colors,dtype=np.uint8),deep=True))
    normals=vtk.vtkPolyDataNormals();normals.SetInputData(mesh);normals.SetFeatureAngle(28);normals.SplittingOn();normals.ConsistencyOn()
    mapper=vtk.vtkPolyDataMapper();mapper.SetInputConnection(normals.GetOutputPort());mapper.SetScalarModeToUseCellData();mapper.SetColorModeToDirectScalars()
    actor=vtk.vtkActor();actor.SetMapper(mapper)
    actor.GetProperty().SetDiffuse(.72);actor.GetProperty().SetSpecularPower(45)
    print('Exterior faces colored',counts,flush=True)
    return actor

def render(parts,view,size):
    renderer=vtk.vtkRenderer();renderer.SetBackground(*(x/255 for x in BG))
    renderer.SetUseFXAA(True);renderer.AutomaticLightCreationOff()
    for item in parts:
        actor=core.actor(*item) if isinstance(item,tuple) else item
        actor.GetProperty().SetAmbient(.20)
        actor.GetProperty().SetSpecular(.42)
        renderer.AddActor(actor)
    for xyz,intensity in [((-80,-100,130),.95),((100,-10,100),.38),((0,100,100),.58)]:
        if view in ['bottom','under']:xyz=(xyz[0],xyz[1],-xyz[2])
        light=vtk.vtkLight();light.SetLightTypeToSceneLight();light.SetPosition(*xyz)
        light.SetFocalPoint(0,0,4.5);light.SetIntensity(intensity);renderer.AddLight(light)
    camera=renderer.GetActiveCamera();camera.SetFocalPoint(0,0,6.0)
    camera.ParallelProjectionOn();camera.SetViewUp(0,0,1)
    if view=='top':camera.SetPosition(0,0,180);camera.SetViewUp(0,1,0);scale=36.8
    elif view=='bottom':camera.SetPosition(0,0,-180);camera.SetViewUp(0,1,0);scale=36.8
    elif view=='side':camera.SetPosition(0,-170,6);scale=12
    elif view=='under':camera.SetPosition(90,-140,-105);scale=28
    else:camera.SetPosition(90,-140,115);scale=28
    camera.SetParallelScale(max(scale,36.8*size[1]/size[0]))
    renderer.ResetCameraClippingRange()
    win=vtk.vtkRenderWindow();win.SetOffScreenRendering(1);win.SetMultiSamples(8)
    win.SetSize(*size);win.AddRenderer(renderer);win.Render()
    capture=vtk.vtkWindowToImageFilter();capture.SetInput(win);capture.SetInputBufferTypeToRGB();capture.ReadFrontBufferOff();capture.Update()
    arr=vtk_to_numpy(capture.GetOutput().GetPointData().GetScalars()).reshape(size[1],size[0],3)
    result=Image.fromarray(np.flipud(arr).copy());win.Finalize();return result

if __name__=='__main__':
    d=json.loads((OUT/'validation/geometry.json').read_text())
    s=cq.importers.importStep(str(OUT/d['step'])).val()
    regions={k:cq.Shape.importBrep(str(OUT/'.render_data'/f'{k}.brep')) for k in COLORS}
    parts=[surface_actor(s,regions)];dest=OUT/'预览图'
    hero=render(parts,'iso',(1240,800));hero.save(dest/'V2_翘翼_等轴.png')
    top=render(parts,'top',(1400,1400));top.save(dest/'V2_翘翼_俯视.png')
    side=render(parts,'side',(1300,350));side.save(dest/'V2_翘翼_水平侧视.png')
    under=render(parts,'under',(1300,900));under.save(dest/'V2_翘翼_底面斜视.png')
    render([(s,'#849bb5')],'iso',(1500,1050)).save(dest/'V2_翘翼_单色几何.png')
    render([(s,'#b5c2d0')],'bottom',(1400,1400)).save(dest/'V2_翘翼_底面配合.png')
    print('Rendered V2 exterior, side and underside',flush=True)
    page=Image.new('RGB',(2000,1280),BG);draw=ImageDraw.Draw(page)
    draw.text((48,28),'烈风天翼 S  /  V2 翘翼修订',font=font(46),fill='#1e3147')
    draw.text((50,97),'翼尾向上抬升 · 下表面随翼片起伏 · 翼尾下方留空 · 中央配合区保留',font=font(27),fill='#61758a')
    page.paste(hero,(0,155));page.paste(top.resize((740,740),Image.Resampling.LANCZOS),(1245,150))
    page.paste(side.resize((900,242),Image.Resampling.LANCZOS),(1090,935));draw=ImageDraw.Draw(page)
    draw.text((1430,891),'俯视：三片同向回卷的翼',font=font(25),fill='#61758a')
    draw.text((46,954),'上翘翼尾 / 起伏底面 / 三处根部连接',font=font(30),fill='#233d56')
    draw.text((48,1012),f'回转包络约 Ø{d["swept_envelope_diameter_mm"]:.1f} mm   ·   总高 {d["height_mm"]:.1f} mm',font=font(27),fill='#61758a')
    draw.text((48,1063),'中心厚度、下部凹槽、中心孔、四个凸台保持原样。',font=font(25),fill='#61758a')
    draw.text((48,1113),'中央 Ø47 mm 区域与原件的实体差集为零。',font=font(25),fill='#61758a')
    draw.text((1280,1176),'水平侧视：翼尾上翘及下方的空隙',font=font(24),fill='#61758a')
    draw.text((50,1225),'实际 STEP 几何渲染；配色为示意。翘起高度为适配设计值，尚未实物打印测试。',font=font(23),fill='#687d93')
    page.save(dest/'V2_翘翼_三视总览.png')
    old=cq.importers.importStep(str(OUT.parent/'战斗环_烈风天翼S/STEP/part2_gale_wing_s.step')).val()
    page=Image.new('RGB',(2000,1170),BG);draw=ImageDraw.Draw(page)
    draw.text((48,28),'修正前后  /  同比例、同视角',font=font(43),fill='#1e3147')
    draw.text((400,104),'水平侧视',font=font(28),fill='#61758a')
    draw.text((1450,104),'底面斜视',font=font(28),fill='#61758a')
    for y,shape,label,color in [(160,old,'V1  连续底环','#a4b0be'),(650,s,'V2  翼尾上翘','#5479a3')]:
        page.paste(render([(shape,color)],'side',(1240,340)),(0,y+40))
        page.paste(render([(shape,color)],'under',(720,465)),(1270,y-20))
        draw=ImageDraw.Draw(page);draw.text((48,y),label,font=font(32),fill='#233d56')
    draw.text((50,1116),'V2 的上下表面一同抬升，外侧整圈底座已移除；中心原有配合底面保持不变。',font=font(26),fill='#61758a')
    page.save(dest/'V1_V2_侧面与底面比较.png')
    print('Comparison sheet saved',flush=True)

