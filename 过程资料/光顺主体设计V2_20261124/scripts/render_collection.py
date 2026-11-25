"""Equal-scale previews of the saved STEP bodies, without geometry smoothing."""
from pathlib import Path
import importlib.util
import json
import math

import cadquery as cq
import numpy as np
import vtk
from PIL import Image, ImageDraw
from vtk.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray

OUT = Path(__file__).resolve().parents[1]
PROJECT = OUT.parents[1]
DEST = OUT / '预览图'
spec = importlib.util.spec_from_file_location('body_render', PROJECT / '过程资料/主体与陀尖设计V1/scripts/render_variants.py')
render = importlib.util.module_from_spec(spec)
spec.loader.exec_module(render)
COLORS = ['#5f9f95', '#729bb4', '#b89369', '#9786af']


def actual_step_actor(shape, color):
    vertices, faces = shape.tessellate(.006, .025)
    points = vtk.vtkPoints()
    points.SetData(numpy_to_vtk(np.asarray([v.toTuple() for v in vertices]), deep=True))
    cells = vtk.vtkCellArray()
    cells.ImportLegacyFormat(numpy_to_vtkIdTypeArray(
        np.column_stack([np.full(len(faces), 3), faces]).astype(np.int64).ravel(), deep=True))
    mesh = vtk.vtkPolyData()
    mesh.SetPoints(points)
    mesh.SetPolys(cells)
    normals = vtk.vtkPolyDataNormals()
    normals.SetInputData(mesh)
    normals.ComputePointNormalsOff()
    normals.ComputeCellNormalsOn()
    normals.ConsistencyOn()
    mapper = vtk.vtkPolyDataMapper()
    mapper.SetInputConnection(normals.GetOutputPort())
    actor = vtk.vtkActor()
    actor.SetMapper(mapper)
    material = actor.GetProperty()
    material.SetColor(*(int(color[i:i + 2], 16) / 255 for i in [1, 3, 5]))
    material.SetAmbient(.2)
    material.SetDiffuse(.72)
    material.SetSpecular(.22)
    material.SetSpecularPower(40)
    material.SetInterpolationToFlat()
    return actor


def com_marker(image, z):
    image = image.copy()
    width, height = image.size
    scale = max(20.5 * height / width, 20.5 * .73)
    y = round(height / 2 - (z - 7) * height / (2 * scale))
    draw = ImageDraw.Draw(image)
    for x in range(120, width - 120, 20):
        draw.line((x, y, x + 10, y), fill='#bd675b', width=2)
    draw.ellipse((width / 2 - 7, y - 7, width / 2 + 7, y + 7), fill='#bd675b', outline='white', width=2)
    return image


if __name__ == '__main__':
    render.core.actor = actual_step_actor
    rows = json.loads((OUT / 'validation/bodies.json').read_text())['parts']
    assert len(rows) == 4
    DEST.mkdir(parents=True, exist_ok=True)
    page = Image.new('RGB', (3600, 1430), render.BG)
    draw = ImageDraw.Draw(page)
    draw.text((55, 28), 'part1 · 四款光顺主体', font=render.core.font(52), fill='#1e3147')
    draw.text((57, 105), '总高均为 17.10 mm · 光顺曲面与不同质量分布 · 保留安装接口', font=render.core.font(31), fill='#61758a')
    for index, row in enumerate(rows):
        color = COLORS[index]
        shape = cq.importers.importStep(str(PROJECT / row['step'])).val()
        for view in ['iso', 'side', 'top', 'bottom']:
            render.render(shape, color, 'body', view, (1200, 900)).save(DEST / f'{row["id"]}_{view}.png')
        x = index * 900
        draw.text((x + 45, 185), row['code'], font=render.core.font(30), fill=color)
        draw.text((x + 45, 230), row['name'].split(' · ')[-1], font=render.core.font(39), fill='#29445c')
        page.paste(render.render(shape, color, 'body', 'iso', (900, 650)), (x, 285))
        center = row.get('centerOfMassMm', row.get('centerOfMass'))
        z = center[2]
        side = render.render(shape, color, 'body', 'side', (900, 330))
        page.paste(com_marker(side, z), (x, 905))
        draw = ImageDraw.Draw(page)
        draw.text((x + 45, 1245), f'主体重心 Z = {z:.3f} mm', font=render.core.font(31), fill='#29445c')
        draw.text((x + 45, 1295), f'体积 {row["volumeMm3"]:.1f} mm³', font=render.core.font(28), fill='#61758a')
        print('Rendered', row['id'], flush=True)
    draw.text((55, 1370), '真实 STEP、同尺度渲染；虚线标示均匀材料主体重心。曲面以实际导数核验；新件尚未打印。', font=render.core.font(29), fill='#61758a')
    page.save(DEST / '四款光顺主体_实际CAD对比.png')
    (OUT / 'validation/preview-method.json').write_text(json.dumps({
        'source': 'Saved STEP, directly tessellated; no geometry smoothing or mesh reconstruction.',
        'linearDeflectionMm': .006, 'angularDeflectionRad': .025,
        'normals': 'cell normals only; point-normal smoothing disabled',
        'projection': 'Identical orthographic camera, scale and lighting for all bodies',
        'marker': 'Source-coordinate COM for uniform density; not full assembled COM.'
    }, indent=2) + '\n')
