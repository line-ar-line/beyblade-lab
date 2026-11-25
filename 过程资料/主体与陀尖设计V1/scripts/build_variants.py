#!/usr/bin/env python3
"""Six real B-rep variants, preserving the printed part1/part4 interfaces.

Run from the workspace: .cad-venv/bin/python <this script> [--only tip|body|p1-trilobe|p4-tip-flat]
Source coordinates and analytic contact parameters are millimetres. The tip
points towards -Z; no existing interface is scaled, translated, or regenerated.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path

import cadquery as cq
import numpy as np
import trimesh
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.Bnd import Bnd_Box

OUT = Path(__file__).resolve().parents[1]
PROJECT = OUT.parents[1]
LIBRARY = PROJECT / "STEP零件库"
V = cq.Vector
EPS_VOLUME = 1e-6


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def exact_box(shape: cq.Shape) -> list[list[float]]:
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape.wrapped, box, False, False)
    return np.asarray(box.Get()).reshape(2, 3).tolist()


def cylinder(radius: float, z0: float, z1: float) -> cq.Shape:
    return cq.Solid.makeCylinder(radius, z1 - z0, V(0, 0, z0))


def slab(z0: float, z1: float) -> cq.Shape:
    return cq.Solid.makeBox(100, 100, z1 - z0, V(-50, -50, z0))


def rev(points: list[tuple[float, float]]) -> cq.Shape:
    return cq.Workplane("XZ").polyline(points).close().revolve(360, (0, 0), (0, 1)).val()


def spherical_foot(radius: float, center_z: float, cap_z: float) -> cq.Shape:
    """A true circular meridian gives an analytic SPHERE after revolution."""
    lowest = center_z - radius
    angle = math.acos((center_z - cap_z) / radius)
    mid = (radius * math.sin(angle / 2), center_z - radius * math.cos(angle / 2))
    end = (radius * math.sin(angle), cap_z)
    return (cq.Workplane("XZ").moveTo(0, lowest).threePointArc(mid, end)
            .lineTo(3.1, 0.65).lineTo(0, 0.65).close()
            .revolve(360, (0, 0), (0, 1)).val())


def positive_volume(shape: cq.Shape) -> float:
    value = abs(float(shape.Volume()))
    return 0.0 if value < EPS_VOLUME else value


def protected_difference(base: cq.Shape, new: cq.Shape, regions: list[tuple[str, cq.Shape]]) -> list[dict]:
    results = []
    for name, mask in regions:
        original, candidate = base.intersect(mask), new.intersect(mask)
        missing = positive_volume(original.cut(candidate))
        added = positive_volume(candidate.cut(original))
        assert missing == 0 and added == 0, (name, missing, added)
        results.append({"region": name, "missingVolumeMm3": missing, "addedVolumeMm3": added})
    return results


def mesh_checks(shape: cq.Shape, destination: Path) -> dict:
    # Validate a separately re-read STL, not only the in-memory CAD tessellation.
    cq.exporters.export(shape, str(destination), exportType="STL", tolerance=0.012, angularTolerance=0.06)
    mesh = trimesh.load_mesh(destination, process=True)
    # OCCT can emit a zero-area triangle at the spherical pole. Remove only
    # degenerate facets and weld at 0.1 micrometre before validating the file.
    mesh.merge_vertices(digits_vertex=7)
    mesh.update_faces(mesh.nondegenerate_faces())
    mesh.remove_unreferenced_vertices()
    mesh.export(destination)
    mesh = trimesh.load_mesh(destination, process=True)
    assert mesh.is_watertight and mesh.is_winding_consistent
    # A single solid can contain a closed internal void. The original axial
    # bore above the new foot is retained, so its inner shell winds inwards.
    shells = mesh.split(only_watertight=False)
    assert sum(part.volume > EPS_VOLUME for part in shells) == 1
    assert all(part.is_watertight for part in shells)
    return {"stlWatertight": bool(mesh.is_watertight),
            "stlWindingConsistent": bool(mesh.is_winding_consistent),
            "stlTriangles": len(mesh.faces), "stlClosedShells": len(shells)}


def save(shape: cq.Shape, base: cq.Shape, row: dict, filename: str,
         regions: list[tuple[str, cq.Shape]], height: float) -> tuple[dict, cq.Shape]:
    assert shape.isValid() and len(shape.Solids()) == 1 and shape.Volume() > 0, row["id"]
    folder = LIBRARY / ("part4/一体陀尖" if row["role"] == "tip" else "part1/外形方案")
    folder.mkdir(parents=True, exist_ok=True)
    step = folder / filename
    cq.exporters.export(shape, str(step), exportType="STEP")
    candidate = cq.importers.importStep(str(step)).val()
    assert candidate.isValid() and len(candidate.Solids()) == 1
    bounds = exact_box(candidate)
    assert abs(bounds[1][2] - bounds[0][2] - height) < 1e-7, (row["id"], bounds)
    protected = protected_difference(base, candidate, regions)
    assert positive_volume(base.cut(candidate)) == 0, "Original baseline material was removed"
    stl = OUT / "STL" / f'{row["id"]}.stl'
    stl.parent.mkdir(parents=True, exist_ok=True)
    checks = mesh_checks(candidate, stl)
    center = candidate.Center().toTuple()
    center_offset = math.hypot(center[0], center[1])
    assert center_offset < (0.025 if row["role"] == "body" else 0.001)
    result = {**row, "step": str(step.relative_to(PROJECT)),
              "stl": str(stl.relative_to(PROJECT)), "bounds": bounds,
              "dimensionsMm": np.subtract(bounds[1], bounds[0]).tolist(),
              "heightMm": height, "validStep": True, "solidCount": 1,
              "volumeMm3": candidate.Volume(), "centerOfMassMm": center, "centerOffsetMm": center_offset,
              "faceCount": len(candidate.Faces()), "surfaceTypes": sorted({f.geomType() for f in candidate.Faces()}),
              "interfaceChecks": protected, "baselineMissingVolumeMm3": 0,
              "stepSha256": digest(step), **checks}
    print(json.dumps({"id": row["id"], "height": height, "faces": len(candidate.Faces()),
                      "volume": candidate.Volume(), "interfaces": "identical"}), flush=True)
    return result, candidate


def tips(only_id: str | None = None) -> list[dict]:
    source = LIBRARY / "part4/打印适配基准/part4_参数化基准.step"
    base = cq.importers.importStep(str(source)).val()
    assert abs(exact_box(base)[1][2] - 13) < 1e-7
    profiles = [
        ({"id": "p4-tip-flat", "name": "part4 · 短平柱一体陀尖", "code": "P4-F",
          "tipContact": {"profile": "flat", "axis": [0, 0, -1], "lowestPoint": [0, 0, -3],
                         "radiusMm": 0.6, "lowestZMm": -3, "flatRadiusMm": 0.6,
                         "cylinderTopZMm": -2.3, "capMaxZMm": -2.3}},
         rev([(0, -3), (0.6, -3), (0.6, -2.3), (2.5, -0.65), (3.1, 0.65), (0, 0.65)]),
         "part4_短平柱一体陀尖.step"),
        ({"id": "p4-tip-small-ball", "name": "part4 · 小球冠一体陀尖", "code": "P4-SB",
          "tipContact": {"profile": "sphere", "axis": [0, 0, -1], "lowestPoint": [0, 0, -3],
                         "sphereCenterMm": [0, 0, -0.6], "radiusMm": 2.4, "lowestZMm": -3, "capMaxZMm": -1.1}},
         spherical_foot(2.4, -0.6, -1.1), "part4_小球冠一体陀尖.step"),
        ({"id": "p4-tip-wide-ball", "name": "part4 · 宽球冠一体陀尖", "code": "P4-WB",
          "tipContact": {"profile": "sphere", "axis": [0, 0, -1], "lowestPoint": [0, 0, -3],
                         "sphereCenterMm": [0, 0, 3], "radiusMm": 6.0, "lowestZMm": -3, "capMaxZMm": -1.55}},
         spherical_foot(6.0, 3.0, -1.55), "part4_宽球冠一体陀尖.step"),
    ]
    regions = [("entire upper/interface volume Z >= 1.0 mm", slab(1, 16))]
    results = []
    for row, foot, filename in profiles:
        if only_id is not None and row["id"] != only_id:
            continue
        contact = row["tipContact"]
        contact.update({"units": "mm", "coordinateFrame": "source part coordinates; default assembly translation [0,0,-6]",
                        "analytic": True})
        if contact["profile"] == "sphere":
            contact["capRadiusMm"] = math.sqrt(contact["radiusMm"] ** 2 -
                                               (contact["capMaxZMm"] - contact["sphereCenterMm"][2]) ** 2)
            contact["contactTiltLimitDegrees"] = math.degrees(math.acos(
                (contact["sphereCenterMm"][2] - contact["capMaxZMm"]) / contact["radiusMm"]))
        row.update({"role": "tip", "partNumber": 4, "historical": False, "family": "一体陀尖 · 等高16 mm",
                    "color": "#8498bc", "sourceStep": str(source.relative_to(PROJECT)),
                    "sourceSha256": digest(source), "protectedRegion": "All original geometry at Z>=1 mm. Foot joins only below Z=0.65 mm.",
                    "bottomRecess": "Original axial bore is radius 1 mm, Z0..8. Its opening is closed only below Z0.65; upper bore remains unchanged.",
                    "defaultTransform": {"position": [0, 0, -6], "rotation": [0, 0, 0]}})
        result, candidate = save(base.fuse(foot).clean(), base, row, filename, regions, 16.0)
        assert abs(result["bounds"][0][2] + 3) < 1e-7 and abs(result["bounds"][1][2] - 13) < 1e-7
        if contact["profile"] == "sphere":
            assert "SPHERE" in result["surfaceTypes"], "Contact must be a true analytic spherical face"
            faces = [face for face in candidate.Faces() if face.geomType() == "SPHERE"]
            assert len(faces) == 1
            sphere = BRepAdaptor_Surface(faces[0].wrapped).Sphere()
            location = sphere.Location()
            actual_center = np.array([location.X(), location.Y(), location.Z()])
            assert np.linalg.norm(actual_center - contact["sphereCenterMm"]) < 1e-8
            assert abs(sphere.Radius() - contact["radiusMm"]) < 1e-8
            result["analyticContactCheck"] = {"surfaceType": "SPHERE", "sphereCenterMm": actual_center.tolist(),
                                                "radiusMm": sphere.Radius(), "matchesMetadata": True}
            contact["description"] = (f'球面半径 {contact["radiusMm"]:g} mm，' +
                                      ("小球冠轮廓圆滑紧凑。" if contact["radiusMm"] < 3 else "大球冠轮廓宽缓。"))
        else:
            bottom = [face for face in candidate.Faces() if face.geomType() == "PLANE" and
                      abs(face.Center().z + 3) < 1e-8 and abs(face.normalAt().z) > .99999]
            assert len(bottom) == 1
            assert abs(bottom[0].Area() - math.pi * contact["flatRadiusMm"] ** 2) < 1e-8
            result["analyticContactCheck"] = {"surfaceType": "PLANE", "zMm": -3,
                                               "flatRadiusMm": contact["flatRadiusMm"], "matchesMetadata": True}
            contact["description"] = "接触平面半径 0.60 mm（直径 1.20 mm），短圆柱高 0.70 mm。"
        results.append(result)
    metadata = OUT / "validation/tips.json"
    if only_id is not None and metadata.exists():
        previous = json.loads(metadata.read_text())["parts"]
        replacements = {row["id"]: row for row in results}
        published = [replacements.pop(row["id"], row) for row in previous]
        published.extend(replacements.values())
    else:
        published = results
    write_json(metadata, {"units": "mm", "parts": published})
    write_json(OUT / "validation/tip-contact.json", {"units": "mm", "parts": [
        {"id": row["id"], "tipContact": row["tipContact"]} for row in published]})
    return results


def contour(z: float, mean: float, amplitude: float, lobes: int, phase: float = 0) -> cq.Wire:
    points = []
    for angle in np.linspace(0, 2 * math.pi, 96, endpoint=False):
        r = mean + amplitude * math.cos(lobes * angle)
        rotated = angle + math.radians(phase)
        points.append(V(r * math.cos(rotated), r * math.sin(rotated), z))
    return cq.Wire.assembleEdges([cq.Edge.makeSpline(points, periodic=True)])


def polygon(z: float, radius: float) -> cq.Wire:
    points = [V(radius * math.cos(math.radians(30 + 60 * i)),
                radius * math.sin(math.radians(30 + 60 * i)), z) for i in range(6)]
    return cq.Wire.makePolygon(points, close=True)


def spiral_skin() -> cq.Shape:
    """Six separate swept ridges on one continuous axisymmetric shoulder.

    Splitting the periodic swept surface into simple rib patches avoids the
    ambiguous wrap seam of a single multiwave periodic loft in OCCT booleans.
    """
    shoulder = rev([(10.5, .9), (12, .9), (13.1, 2), (14.5, 4), (15.5, 6.5),
                    (16.5, 8.5), (17.4, 9.7), (10.5, 9.7)])
    levels = [(.9, 11.7, 12.05), (2, 12.8, 13.9), (4, 14.2, 16.0),
              (6.5, 15.2, 17.65), (8.5, 16.2, 17.8), (9.7, 17.1, 17.65)]
    ribs = []
    for index in range(6):
        wires = []
        for z, inner, outer in levels:
            phase = 60 * index + 6 * z
            points = []
            for r, delta in [(inner, -7), (outer - .18, -3), (outer, 0),
                             (outer - .18, 3), (inner, 7)]:
                angle = math.radians(phase + delta)
                points.append(V(r * math.cos(angle), r * math.sin(angle), z))
            wires.append(cq.Wire.makePolygon(points, close=True))
        rib = cq.Solid.makeLoft(wires, ruled=False)
        assert rib.isValid() and len(rib.Solids()) == 1
        ribs.append(rib)
    result = shoulder.fuse(*ribs)
    assert result.isValid() and len(result.Solids()) == 1
    return result


def trilobe_skin() -> cq.Shape:
    """Exact, G2 joined three-lobe skin below the original four-arm slots.

    t=(z-0.8)/6.6, b=64*t^3*(1-t)^3, and r=m+a*cos(3*theta), where
    m=12+2.6*t^3+2.7*t^4-2.4*t^5+0.75*b and a=0.55*b.
    Radius, slope and curvature match the R12 cylinder at z=.8 and the
    original 45 degree cone at z=7.4. The minimum-radius meridian stays
    outside the complete baseline. Slots begin at z=7.5 and are untouched.

    Four rational Bezier patches encode the Fourier contour exactly, rather
    than interpolating sampled rings. Their common radial law gives matching
    position, tangent planes and geometric curvature at all quadrant seams.
    All patches are degree 8 in U and 6 in V, with no internal knots.
    """
    from numpy.polynomial import Polynomial as P
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.Geom import Geom_BSplineSurface
    from OCP.TColgp import TColgp_Array2OfPnt
    from OCP.TColStd import (TColStd_Array1OfInteger, TColStd_Array1OfReal,
                            TColStd_Array2OfReal)
    from OCP.gp import gp_Pnt

    def bernstein(poly: P, degree: int) -> np.ndarray:
        powers = list(poly.coef) + [0.] * (degree + 1 - len(poly.coef))
        return np.asarray([sum(powers[i] * math.comb(k, i) / math.comb(degree, i)
                               for i in range(k + 1)) for k in range(degree + 1)])

    def array(values: list, cls):
        result = cls(1, len(values))
        for i, value in enumerate(values, 1):
            result.SetValue(i, value)
        return result

    t = P([0., 1.])
    bump = 64 * t**3 * (1 - t)**3
    mean = P([12., 0., 0., 2.6, 2.7, -2.4]) + .75 * bump
    amplitude = .55 * bump
    mean_v, amplitude_v = bernstein(mean, 6), bernstein(amplitude, 6)
    z_v = bernstein(P([.8, 6.6]), 6)
    # Exact rational quarter-circle: C/D=cos(theta), S/D=sin(theta).
    denominator = (1 - t)**2 + math.sqrt(2) * t * (1 - t) + t**2
    cos_local = (1 - t)**2 + math.sqrt(2) * t * (1 - t)
    sin_local = math.sqrt(2) * t * (1 - t) + t**2
    weights_u = bernstein(denominator**4, 8)
    faces = []
    for quadrant in range(4):
        angle = quadrant * math.pi / 2
        c, s = math.cos(angle), math.sin(angle)
        cos_u = c * cos_local - s * sin_local
        sin_u = s * cos_local + c * sin_local
        mean_x = bernstein(cos_u * denominator**3, 8)
        mean_y = bernstein(sin_u * denominator**3, 8)
        amplitude_x = bernstein(4 * cos_u**4 - 3 * cos_u**2 * denominator**2, 8)
        amplitude_y = bernstein(4 * sin_u * cos_u**3 - 3 * sin_u * cos_u * denominator**2, 8)
        poles = TColgp_Array2OfPnt(1, 9, 1, 7)
        weights = TColStd_Array2OfReal(1, 9, 1, 7)
        for i in range(9):
            for j in range(7):
                poles.SetValue(i + 1, j + 1, gp_Pnt(
                    (mean_x[i] * mean_v[j] + amplitude_x[i] * amplitude_v[j]) / weights_u[i],
                    (mean_y[i] * mean_v[j] + amplitude_y[i] * amplitude_v[j]) / weights_u[i], z_v[j]))
                weights.SetValue(i + 1, j + 1, weights_u[i])
        surface = Geom_BSplineSurface(poles, weights,
            array([0., 1.], TColStd_Array1OfReal), array([0., 1.], TColStd_Array1OfReal),
            array([9, 9], TColStd_Array1OfInteger), array([7, 7], TColStd_Array1OfInteger),
            8, 6, False, False)
        faces.append(cq.Face(BRepBuilderAPI_MakeFace(surface, 1e-8).Face()))
    for radius, z in [(12., .8), (14.9, 7.4)]:
        faces.append(cq.Face.makeFromWires(cq.Wire.makeCircle(radius, V(0, 0, z), V(0, 0, 1))))
    closed = cq.Solid.makeSolid(cq.Shell.makeShell(faces))
    assert closed.isValid() and len(closed.Solids()) == 1
    return closed.cut(cylinder(10.5, 0., 8.))


def bodies(only_id: str | None = None) -> list[dict]:
    source = LIBRARY / "part1/打印适配基准/part1_参数化基准.step"
    base = cq.importers.importStep(str(source)).val()
    protected = [("all original bottom geometry Z <= 0.8 mm", slab(-1, 0.8)),
                 ("all original upper geometry Z >= 10.0 mm", slab(10, 19)),
                 ("entire internal volume R <= 10.4 mm", cylinder(10.4, -1, 19))]
    # Hollow skins preserve all original material and the complete protected
    # volume. P1-3L uses exact G2 joins at .8/7.4; HX/SP retain their earlier
    # .9/9.7 guard band. Actual COM is recorded, never forced to zero.
    recipes = [
        ({"id": "p1-trilobe", "name": "part1 · 三瓣弧肩外壳", "code": "P1-3L", "color": "#6ca4a5"},
         None, "part1_三瓣弧肩外壳.step"),
        ({"id": "p1-hex-shell", "name": "part1 · 六棱折面外壳", "code": "P1-HX", "color": "#7199b6"},
         [polygon(z, r) for z, r in [(0.9, 11.9), (2.2, 14), (4.2, 16.6), (6.9, 17.8), (8.7, 17.8), (9.7, 14.6)]],
         "part1_六棱折面外壳.step"),
        ({"id": "p1-spiral-shell", "name": "part1 · 螺旋六脊外壳", "code": "P1-SP", "color": "#9b8eb8"},
         None, "part1_螺旋六脊外壳.step"),
    ]
    results = []
    for row, wires, filename in recipes:
        if only_id is not None and row["id"] != only_id:
            continue
        row.update({"role": "body", "partNumber": 1, "historical": False, "family": "主体外形 · 高17.1 mm",
                    "sourceStep": str(source.relative_to(PROJECT)), "sourceSha256": digest(source),
                    "protectedRegion": "Z<=0.8 mm OR Z>=10 mm OR R<=10.4 mm; actual skin starts at Z0.9 and R10.5, ends at Z9.7.",
                    "defaultTransform": {"position": [0, 0, 0], "rotation": [0, 0, 0]}})
        if row["id"] == "p1-trilobe":
            row["protectedRegion"] = "Z<=0.8 mm OR Z>=10 mm OR R<=10.4 mm. G2 skin joins at Z0.8 and Z7.4; original slots from Z7.5 are unchanged."
            row["surfaceRecipe"] = "Exact rational Fourier/Bezier patches: r=m(z)+a(z)*cos(3theta), G2 cylinder/cone joins; 4 degree-8x6 patches, no interpolated ring loft."
        skin = (trilobe_skin() if row["id"] == "p1-trilobe" else
                spiral_skin() if row["id"] == "p1-spiral-shell" else
                cq.Solid.makeLoft(wires, ruled=row["id"] == "p1-hex-shell").cut(cylinder(10.5, 0, 11)))
        result, candidate = save(base.fuse(skin).clean(), base, row, filename, protected, 17.1)
        assert result["bounds"][0][2] == 0
        assert result["bounds"][1][2] <= 17.1000001
        result["addedExteriorVolumeMm3"] = positive_volume(candidate.cut(base))
        assert result["addedExteriorVolumeMm3"] > 100
        results.append(result)
    metadata = OUT / "validation/bodies.json"
    if only_id is not None and metadata.exists():
        previous = json.loads(metadata.read_text())["parts"]
        replacements = {row["id"]: row for row in results}
        merged = [replacements.pop(row["id"], row) for row in previous]
        merged.extend(replacements.values())
        write_json(metadata, {"units": "mm", "parts": merged})
    else:
        write_json(metadata, {"units": "mm", "parts": results})
    return results


def assembly_checks() -> None:
    source1 = LIBRARY / "part1/打印适配基准/part1_参数化基准.step"
    source2 = LIBRARY / "part2_战斗环/打印适配基准/part2_参数化基准.step"
    source4 = LIBRARY / "part4/打印适配基准/part4_参数化基准.step"
    base = cq.importers.importStep(str(source1)).val()
    ring = cq.importers.importStep(str(source2)).val().translate((0, 0, 11.8))
    tip = cq.importers.importStep(str(source4)).val().translate((0, 0, -6))
    reference = positive_volume(base.intersect(tip))
    rows = []
    for role in ["bodies", "tips"]:
        file = OUT / f"validation/{role}.json"
        if file.exists():
            rows.extend(json.loads(file.read_text())["parts"])
    loaded = {row["id"]: cq.importers.importStep(str(PROJECT / row["step"])).val() for row in rows}
    body_ids = [row["id"] for row in rows if row["role"] == "body"]
    tip_ids = [row["id"] for row in rows if row["role"] == "tip"]
    checks = []
    for ident in body_ids:
        body = loaded[ident]
        ring_overlap = positive_volume(body.intersect(ring))
        assert ring_overlap == 0
        candidates = [("p4-baseline", tip)] + [(key, loaded[key].translate((0, 0, -6))) for key in tip_ids]
        for tip_id, placed_tip in candidates:
            overlap = positive_volume(body.intersect(placed_tip))
            assert abs(overlap - reference) < 1e-5, (ident, tip_id, overlap, reference)
            checks.append({"bodyId": ident, "tipId": tip_id, "intersectionMm3": overlap,
                           "additionalInterferenceMm3": max(0, overlap - reference)})
        checks.append({"bodyId": ident, "ringId": "p2-baseline", "intersectionMm3": ring_overlap})
    for ident in tip_ids:
        overlap = positive_volume(base.intersect(loaded[ident].translate((0, 0, -6))))
        assert abs(overlap - reference) < 1e-5
        checks.append({"bodyId": "p1-baseline", "tipId": ident, "intersectionMm3": overlap,
                       "additionalInterferenceMm3": max(0, overlap - reference)})
    write_json(OUT / "validation/assembly.json", {"units": "mm", "baselineBodyTipInterferenceMm3": reference,
               "note": "The original nominal snap-arm interference is retained exactly; these designs add no interference. No physical printing has been performed.",
               "bodyTransform": [0, 0, 0], "tipTransform": [0, 0, -6], "ringTransform": [0, 0, 11.8], "checks": checks})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", choices=["tip", "body", "p1-trilobe", "p4-tip-flat"])
    args = parser.parse_args()
    (OUT / "validation").mkdir(parents=True, exist_ok=True)
    if args.only in [None, "tip"]:
        tips()
    if args.only in [None, "body"]:
        bodies()
    if args.only == "p1-trilobe":
        bodies("p1-trilobe")
    elif args.only == "p4-tip-flat":
        tips("p4-tip-flat")
    if args.only not in ["p1-trilobe", "p4-tip-flat"]:
        assembly_checks()
