"""J · 三翼抬升环. Millimetres, with the same part2 assembly datum as P2."""
from math import cos, sin, pi
from pathlib import Path
import sys

import cadquery as cq
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
from OCP.Geom import Geom_BSplineSurface
from OCP.TColStd import TColStd_Array1OfInteger, TColStd_Array1OfReal
from OCP.TColgp import TColgp_Array2OfPnt
from OCP.gp import gp_Pnt

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "初版圆环上嵌钢片"))
from build import RINGS, read_step, thumb

NAME = "J_三翼抬升环"
ORIGINAL = RINGS / "J_定向抬升" / f"{NAME}.step"
SLOTTED = RINGS / "AS3047双片槽" / f"{NAME}_AS3047双片槽.step"
P2 = RINGS / "打印适配基准/part2_参数化基准.step"

# One pitch of a periodic cubic surface, at 6 degree intervals. At a fixed
# world bearing a clockwise rotation brings increasing body angles into play.
# R of rounded lip, Z at its outer tangent, R and Z of swept shoulder.
WING = [
    (27.20,  0.35, 25.60, 6.20),
    (27.15,  0.20, 25.54, 6.10),
    (27.25,  0.01, 25.52, 5.95),
    (27.60, -0.06, 25.52, 5.75),
    (28.25, -0.12, 25.57, 5.60),
    (29.05, -0.15, 25.68, 5.45),
    (29.90, -0.18, 25.86, 5.40),
    (30.85, -0.18, 26.08, 5.45),
    (31.65, -0.16, 26.36, 5.65),
    (32.18, -0.09, 26.72, 6.00),
    (32.647,  .17, 27.16, 6.54),
    (32.23,  1.65, 27.72, 7.35),
    (32.05,  3.45, 28.35, 8.16),
    (31.90,  4.94, 29.06, 8.85),
    (31.48,  5.55, 29.35, 9.12),
    (30.75,  5.25, 28.65, 8.87),
    (29.40,  3.65, 27.10, 8.10),
    (28.25,  1.95, 26.30, 7.30),
    (27.64,  1.04, 25.92, 6.65),
    (27.35,  0.60, 25.71, 6.35),
]


def profile(radius, lip, shoulder, crest):
    """Bezier spans of one radial section, from its lower land to the top."""
    base_z = -1.6
    foot = radius - .74 - .64 * lip
    rise = lip - base_z
    run = radius - .40 - shoulder
    toe = (radius - .40, lip + .64)
    root = (shoulder, crest)
    return [
        [(24.15, 0), (25.55, base_z)],
        [(25.55, base_z), (foot, base_z)],
        [(foot, base_z), (foot + .44 * (radius - foot), base_z + .37 * rise),
         (radius, lip - .34 * rise), (radius, lip)],
        [(radius, lip), (radius, lip + .27), (radius - .15, lip + .48), toe],
        [toe, (toe[0] - .40 * run, toe[1] + .256 * run),
         (shoulder + .30 * run, crest - .52), root],
        [root, (shoulder - .12 * run, crest + .208),
         (25.18, 7.60), (24.92, 7.60)],
    ]


def array(kind, values):
    result = kind(1, len(values))
    for index, value in enumerate(values, 1):
        result.SetValue(index, value)
    return result


def band(sections):
    """Periodic C2 in azimuth and a single Bezier span radially."""
    count = len(sections)
    step = 2 * pi / count
    # Remove the shrinkage of a uniform cubic control polygon on a circle.
    scale = 3 / (2 + cos(step))
    width = len(sections[0])
    poles = TColgp_Array2OfPnt(1, count, 1, width)
    for i, section in enumerate(sections):
        angle = i * step
        for j, (radius, z) in enumerate(section):
            poles.SetValue(i + 1, j + 1,
                           gp_Pnt(radius * scale * cos(angle), radius * scale * sin(angle), z))
    surface = Geom_BSplineSurface(
        poles, array(TColStd_Array1OfReal, range(count + 1)),
        array(TColStd_Array1OfReal, [0., 1.]),
        array(TColStd_Array1OfInteger, [1] * (count + 1)),
        array(TColStd_Array1OfInteger, [width, width]), 3, width - 1, True, False)
    return cq.Face(BRepBuilderAPI_MakeFace(surface, 1.e-7).Face())


def cap(face, height):
    perimeter, = [edge for edge in face.Edges() if edge.IsClosed()
                  and abs(edge.startPoint().z - height) < 1.e-5]
    return cq.Face.makeFromWires(cq.Wire.assembleEdges([perimeter]))


def make_ring():
    sections = [profile(*station) for station in WING * 3]
    sides = [band(rows) for rows in zip(*sections)]
    shell = cq.Shell.makeShell([cap(sides[0], 0), *sides, cap(sides[-1], 7.6)])
    blank = cq.Solid.makeSolid(shell)
    assert blank.isValid() and blank.Volume() > 0
    # Replace the inside of the blank with the proven P2 STEP, including the
    # socket, center bore, and four locking lugs. The joint is in a flat land.
    trim = cq.Solid.makeCylinder(24., 20, (0, 0, -3))
    core = read_step(P2).intersect(trim)
    shape = core.fuse(blank.cut(trim))
    assert shape.isValid() and len(shape.Solids()) == 1
    return shape


if __name__ == "__main__":
    ring = make_ring()
    ORIGINAL.parent.mkdir(exist_ok=True)
    cq.exporters.export(ring, str(ORIGINAL))
    ring = read_step(ORIGINAL)
    thumb([(ring, (222, 133, 62))], HERE / "ring-j.webp", scale=17)
    print(ORIGINAL.name, "volume (mm³)", ring.Volume(1.e-8))
