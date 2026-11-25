#!/usr/bin/env python3
"""Actual STEP previews, with equal-scale comparisons of the six variants."""
from pathlib import Path
import importlib.util
import json

import cadquery as cq
import numpy as np
import vtk
from PIL import Image, ImageDraw
from vtk.util.numpy_support import vtk_to_numpy

OUT = Path(__file__).resolve().parents[1]
PROJECT = OUT.parents[1]
DEST = OUT / "预览图"
spec = importlib.util.spec_from_file_location("cad_render_core", OUT.parent / "战斗环_立体设计V2/scripts/render_designs.py")
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)
BG = (242, 245, 249)


def render(shape, color, role, view, size=(1000, 800)):
    renderer = vtk.vtkRenderer()
    renderer.SetBackground(*(v / 255 for v in BG))
    renderer.SetUseFXAA(True)
    renderer.AutomaticLightCreationOff()
    renderer.AddActor(core.actor(shape, color))
    focus = (0, 0, -0.8 if view == "contact" else 7.0 if role == "body" else 5.0)
    under = view in ["bottom", "under"]
    for xyz, intensity in [((-70, -90, 130), .9), ((100, -10, 90), .35), ((0, 90, 80), .6)]:
        light = vtk.vtkLight()
        light.SetLightTypeToSceneLight()
        light.SetPosition(xyz[0], xyz[1], -xyz[2] if under else xyz[2])
        light.SetFocalPoint(*focus)
        light.SetIntensity(intensity)
        renderer.AddLight(light)
    camera = renderer.GetActiveCamera()
    camera.SetFocalPoint(*focus)
    camera.ParallelProjectionOn()
    camera.SetViewUp(0, 0, 1)
    if view in ["side", "contact"]:
        camera.SetPosition(0, -160, focus[2])
    elif view == "top":
        camera.SetPosition(0, 0, 170)
        camera.SetViewUp(0, 1, 0)
    elif view == "bottom":
        camera.SetPosition(0, 0, -170)
        camera.SetViewUp(0, 1, 0)
    elif view == "under":
        camera.SetPosition(90, -140, -100)
    else:
        camera.SetPosition(90, -140, 115)
    span = 20.5 if role == "body" else (14.0 if view in ["iso", "under"] else 11.5)
    if view == "contact":
        span = 4.9
    camera.SetParallelScale(max(span * size[1] / size[0], span * .73))
    renderer.ResetCameraClippingRange()
    window = vtk.vtkRenderWindow()
    window.SetOffScreenRendering(1)
    window.SetMultiSamples(8)
    window.SetSize(*size)
    window.AddRenderer(renderer)
    window.Render()
    capture = vtk.vtkWindowToImageFilter()
    capture.SetInput(window)
    capture.SetInputBufferTypeToRGB()
    capture.ReadFrontBufferOff()
    capture.Update()
    arr = vtk_to_numpy(capture.GetOutput().GetPointData().GetScalars()).reshape(size[1], size[0], 3)
    result = Image.fromarray(np.flipud(arr).copy())
    window.Finalize()
    return result


def main():
    DEST.mkdir(parents=True, exist_ok=True)
    for category, title in [("bodies", "part1 · 三款主体外壳"), ("tips", "part4 · 三款等高一体陀尖")]:
        rows = json.loads((OUT / f"validation/{category}.json").read_text())["parts"]
        page = Image.new("RGB", (2400, 1410 if category == "tips" else 1250), BG)
        draw = ImageDraw.Draw(page)
        draw.text((45, 25), title, font=core.font(48), fill="#1e3147")
        subtitle = ("原高 17.10 mm · 下端、内侧卡槽及上部配合区保留" if category == "bodies" else
                    "三款总高均为 16.00 mm · 相对原底座向下延伸 3.00 mm · 卡臂与上部接口保留")
        draw.text((48, 92), subtitle, font=core.font(27), fill="#61758a")
        for j, row in enumerate(rows):
            shape = cq.importers.importStep(str(PROJECT / row["step"])).val()
            for view in ["iso", "side", "bottom"] + (["contact", "under"] if category == "tips" else ["top"]):
                render(shape, row["color"], row["role"], view).save(DEST / f'{row["id"]}_{view}.png')
            x = 800 * j
            draw.text((x + 40, 173), row["name"].split(" · ", 1)[1], font=core.font(35), fill="#29445c")
            page.paste(render(shape, row["color"], row["role"], "iso", (780, 590)), (x + 10, 228))
            page.paste(render(shape, row["color"], row["role"], "side", (780, 300)), (x + 10, 797))
            draw = ImageDraw.Draw(page)
            if category == "tips":
                # A separate actual-geometry zoom makes the contact profile
                # legible without changing the overall equal-scale comparison.
                page.paste(render(shape, row["color"], row["role"], "contact", (760, 230)), (x + 20, 1100))
                c = row["tipContact"]
                description = f'平面半径 {c["flatRadiusMm"]:.2f} mm' if c["profile"] == "flat" else f'球面半径 R{c["radiusMm"]:.2f} mm'
            else:
                description = ["三向曲肩 · 下宽上收", "六棱折面 · 分段斜肩", "六条旋拢曲脊 · 连续外壳"][j]
            draw = ImageDraw.Draw(page)
            draw.text((x + 45, 1046), description, font=core.font(26), fill="#61758a")
            print("Rendered", row["id"], flush=True)
        draw = ImageDraw.Draw(page)
        y = page.height - 52
        draw.text((48, y), "实际 STEP 几何渲染；新增模型尚未打印。接口通过实体差集核验，未改变原配合区域。", font=core.font(25), fill="#61758a")
        page.save(DEST / ("主体外壳_三款对比.png" if category == "bodies" else "一体陀尖_三款等高对比.png"))


if __name__ == "__main__":
    main()
