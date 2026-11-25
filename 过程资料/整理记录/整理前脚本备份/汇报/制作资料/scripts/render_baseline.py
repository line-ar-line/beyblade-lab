from pathlib import Path
import importlib.util,json
import numpy as np
import cadquery as cq
import vtk
from vtk.util.numpy_support import vtk_to_numpy
from PIL import Image

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'战斗陀螺_进展汇报资料/assets';OUT.mkdir(parents=True,exist_ok=True)
spec=importlib.util.spec_from_file_location('render_core',ROOT/'战斗环_立体设计V2/scripts/render_designs.py')
core=importlib.util.module_from_spec(spec);spec.loader.exec_module(core)
rows=[]
for number in range(1,7):
    shape=cq.importers.importStep(str(ROOT/f'战斗陀螺_参数化重建/STEP/part_{number:02d}_rebuilt.step')).val()
    ren=vtk.vtkRenderer();ren.SetBackground(242/255,245/255,249/255);ren.SetUseFXAA(True)
    ren.AutomaticLightCreationOff();ren.AddActor(core.actor(shape,'#3967bb' if number==2 else '#9bafc6'))
    bb=shape.BoundingBox();cx=(bb.xmin+bb.xmax)/2;cy=(bb.ymin+bb.ymax)/2;cz=(bb.zmin+bb.zmax)/2
    for pos,intensity in [((-80,-100,130),.95),((100,-10,100),.35),((0,100,100),.55)]:
        light=vtk.vtkLight();light.SetLightTypeToSceneLight();light.SetPosition(*pos);light.SetFocalPoint(cx,cy,cz);light.SetIntensity(intensity);ren.AddLight(light)
    cam=ren.GetActiveCamera();cam.ParallelProjectionOn();cam.SetViewUp(0,0,1)
    cam.SetFocalPoint(cx,cy,cz);cam.SetPosition(cx+95,cy-130,cz+115)
    ren.ResetCamera();cam.Zoom(1.12);ren.ResetCameraClippingRange()
    win=vtk.vtkRenderWindow();win.SetOffScreenRendering(1);win.SetMultiSamples(8);win.SetSize(1000,720);win.AddRenderer(ren);win.Render()
    cap=vtk.vtkWindowToImageFilter();cap.SetInput(win);cap.SetInputBufferTypeToRGB();cap.ReadFrontBufferOff();cap.Update()
    arr=vtk_to_numpy(cap.GetOutput().GetPointData().GetScalars()).reshape(720,1000,3)
    Image.fromarray(np.flipud(arr).copy()).save(OUT/f'part_{number:02d}.webp',quality=90)
    win.Finalize()
    d=json.loads((ROOT/f'战斗陀螺_参数化重建/validation/part_{number:02d}_solid.json').read_text())
    rows.append({'id':number,'dimensions':d['dimensions_xyz_mm'],'valid':d['valid'],'solids':d['solids']})
    print('Rendered baseline part',number,flush=True)
(OUT/'baseline_data.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2))
