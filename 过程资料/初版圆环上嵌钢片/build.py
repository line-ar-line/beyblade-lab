"""Shared STEP and preview helpers for the J and AS3047 ring families."""
from pathlib import Path
import cadquery as cq
import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
LIBRARY = HERE.parents[1] / "STEP零件库"
RINGS = LIBRARY / "part2_战斗环"
LAND_Z, CLEARANCE = 5.6, 0.15


def annulus(inner, outer, bottom, top):
    return (cq.Workplane("XY", origin=(0, 0, bottom)).circle(outer)
            .circle(inner).extrude(top - bottom).val())


def thumb(shapes, destination, scale=21):
    # Orthographic projection with a depth buffer for overlapping annular faces.
    eye = np.array([0.55, -0.87, 0.93])
    eye /= np.linalg.norm(eye)
    right = np.cross([0., 0., 1.], eye)
    right /= np.linalg.norm(right)
    up = np.cross(eye, right)
    light = np.array([-0.3, -.5, .82])
    pixels = np.full((950, 1280, 3), (238, 242, 245), dtype=np.uint8)
    depth = np.full((950, 1280), -np.inf)
    for shape, color in shapes:
        vertices, faces = shape.tessellate(.012, .065)
        vertices = np.array([v.toTuple() for v in vertices])
        triangles = vertices[faces]
        normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
        normals /= np.maximum(1.e-12, np.linalg.norm(normals, axis=1)[:, None])
        points = np.stack((640 + scale * (triangles @ right), 525 - scale * (triangles @ up)), axis=2)
        shades = .55 + .45 * np.maximum(0, normals @ light)
        for index in np.flatnonzero(normals @ eye > 0):
            xy = points[index]
            x0, y0 = np.maximum(0, np.floor(xy.min(axis=0)).astype(int))
            x1, y1 = np.minimum([1280, 950], np.ceil(xy.max(axis=0)).astype(int) + 1)
            y, x = np.ogrid[y0:y1, x0:x1]
            a, b, c = xy
            u, v = b - a, c - a
            det = u[0] * v[1] - u[1] * v[0]
            if abs(det) < 1.e-9:
                continue
            dx, dy = x + .5 - a[0], y + .5 - a[1]
            wb = (dx * v[1] - dy * v[0]) / det
            wc = (u[0] * dy - u[1] * dx) / det
            wa = 1 - wb - wc
            za, zb, zc = triangles[index] @ eye
            z = wa * za + wb * zb + wc * zc
            block = depth[y0:y1, x0:x1]
            front = (wa >= -1.e-8) & (wb >= -1.e-8) & (wc >= -1.e-8) & (z > block)
            block[front] = z[front]
            pixels[y0:y1, x0:x1][front] = np.array(color) * shades[index]
    Image.fromarray(pixels).resize((640, 475), Image.Resampling.LANCZOS).save(destination)


def read_step(path, count=1):
    shape = cq.importers.importStep(str(path)).val()
    assert shape.isValid() and len(shape.Solids()) == count, path
    return shape
