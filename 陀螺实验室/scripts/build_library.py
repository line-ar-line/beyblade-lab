#!/usr/bin/env python3
"""Build the browser library from actual STEP solids (millimetres).

Run from the workspace with its .cad-venv/bin/python. Volume, COM and central
inertia are integrated on the original OCCT B-rep; the display mesh and reduced
XY collision hull are discrete approximations. Transform rotations use degrees.
This script writes only this application's public library assets.
"""
from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
import re
import shutil
from pathlib import Path

import cadquery as cq
import numpy as np
import trimesh
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepGProp import BRepGProp
from OCP.Bnd import Bnd_Box
from OCP.GProp import GProp_GProps
from PIL import Image
from scipy.spatial import ConvexHull


APP = Path(__file__).resolve().parents[1]
PROJECT = APP.parent
LIBRARY = PROJECT / "STEP零件库"
PROCESS = PROJECT / "过程资料"
PUBLIC = APP / "public"
LIBRARY_POLICY = json.loads((APP / "library-policy.json").read_text())
RETIRED_ID = re.compile(LIBRARY_POLICY["retiredIdPattern"])
RESEARCH_REGISTRY = PROCESS / "研究候选发布20261123/registration.json"
TESSELLATION_MM = 0.035
TESSELLATION_ANGLE_RAD = 0.12
# These bodies use welded CAD STL for display; installation planes and slots
# still require hard-edge normals, including the earlier P1-3L design.
CREASE_PRESERVING_BODY_IDS = frozenset({"p1-trilobe", "p1-smooth-low", "p1-smooth-mid",
                                        "p1-smooth-high", "p1-smooth-triwave"})

ROLES = {1: "body", 2: "ring", 3: "cap", 4: "tip", 5: "lock", 6: "lock"}
PART_NAMES = {1: "中心主体", 2: "初版圆形战斗环", 3: "锁轴 / 顶盖", 4: "底座 / 卡臂（无陀尖）",
              5: "上侧配合件", 6: "上侧配合件 · 镜像方向"}
COLORS = {"body": "#83aaa7", "ring": "#f2a85a", "cap": "#8fa9c9",
          "tip": "#8798bb", "lock": "#b7c6d6"}
TRANSFORMS = {
    "body": {"position": [0, 0, 0], "rotation": [0, 0, 0]},
    "ring": {"position": [0, 0, 11.8], "rotation": [0, 0, 0]},
    "lock": {"position": [0, 0, 17.4], "rotation": [0, 0, 0]},
    "cap": {"position": [0, 0, 23.9], "rotation": [180, 0, 90]},
    "tip": {"position": [0, 0, -6], "rotation": [0, 0, 0]},
}
ASSEMBLY_NOTE = (
    "同轴几何推导预览，毫米/角度制。part5、part6二选一；part3默认翻转180°并转90°，"
    "为插入对齐姿态，锁定角尚待确认。底锥卡臂与主体约0.902 mm³局部干涉，可调整姿态；"
    "初版仅有用户适配反馈，本装配变换和新环未作实物验证。"
)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":"),
                               allow_nan=False) + "\n", encoding="utf-8")


def research_registry() -> dict:
    return json.loads(RESEARCH_REGISTRY.read_text()) if RESEARCH_REGISTRY.exists() else {}


def registered_research(path: Path) -> dict | None:
    return research_registry().get("partsByStep", {}).get(str(path.relative_to(PROJECT)))


def copy_registered_assets(entries: list[dict]) -> None:
    for entry in entries:
        if any(RETIRED_ID.match(component) for component in Path(entry["target"]).parts):
            continue
        source = PROJECT / entry["source"]
        destination = PUBLIC / entry["target"]
        assert destination.resolve().is_relative_to(PUBLIC.resolve())
        assert digest(source) == entry["sha256"], entry["source"]
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        assert digest(destination) == entry["sha256"]


def definition(path: Path) -> tuple[dict, Path, tuple | None]:
    registered = registered_research(path)
    if registered is not None:
        return registered["definition"].copy(), PROJECT / registered["thumbnailSource"], None
    name = path.stem
    if path.parent.name in ["一体陀尖", "外形方案", "光顺曲面V2"]:
        category = "tips" if path.parent.name == "一体陀尖" else "bodies"
        design = PROCESS / ("光顺主体设计V2_20261124" if path.parent.name == "光顺曲面V2" else "主体与陀尖设计V1")
        manifest = json.loads((design / f"validation/{category}.json").read_text())
        source = str(path.relative_to(PROJECT))
        item = next(row for row in manifest["parts"] if row["step"] == source)
        row = {key: item[key] for key in ["id", "name", "code", "role", "partNumber", "historical", "family"]}
        if "tipContact" in item:
            row["tipContact"] = item["tipContact"]
        if "propertyIntegration" in item:
            row["propertyIntegration"] = item["propertyIntegration"]
        row["designNote"] = item.get("designNote", item["protectedRegion"])
        return row, design / f'预览图/{item["id"]}_iso.png', None
    if "参数化基准" in name or "CadQuery独立重建" in name:
        number = int(name[4])
        historical = "CadQuery" in name
        ident = f"p{number}-{'cadquery' if historical else 'baseline'}"
        role = ROLES[number]
        label = f"part{number} · {PART_NAMES[number]}"
        if historical:
            label += " · CadQuery独立重建"
        row = {"id": ident, "name": label, "code": f"P{number}" + ("-CQ" if historical else ""),
               "role": role, "partNumber": number, "historical": historical,
               "family": "CadQuery 独立重建（历史）" if historical else "打印适配基准"}
        thumbnail = PROJECT / f"汇报/制作资料/assets/part_{number:02d}.webp"
        return row, thumbnail, None
    if name[0] in "ABCDEFGHI" and name[1] == "_":
        letter = name[0]
        folder = ("战斗陀螺_part2战斗环方案" if letter <= "D" else
                  "战斗环_立体设计V2" if letter <= "G" else "战斗环_概念设计V3")
        suffix = ".png" if letter <= "D" else "_单色实物形态.png"
        thumbnail = PROCESS / folder / "预览图" / (name + suffix)
        row = {"id": f"ring-{letter.lower()}", "name": name.replace("_", " · ", 1),
               "code": letter, "role": "ring", "partNumber": 2, "historical": False,
               "family": "基础轮廓 A–D" if letter <= "D" else
                         "立体翼面 E–G" if letter <= "G" else "整体结构 H–I"}
        return row, thumbnail, (685, 150, 1025, 490) if letter <= "D" else None
    if name.startswith("烈风天翼S"):
        if "最终版" in name:
            ident, label, code, historical = "ring-gale-final", "烈风天翼 S · V3最终版", "S-V3", False
            thumbnail = PROCESS / "战斗环_烈风天翼S_双轮评估V3/第二轮/预览图/第2轮_等轴.png"
        elif "第一轮" in name:
            ident, label, code, historical = "ring-gale-round1", "烈风天翼 S · V3第一轮", "S-R1", True
            thumbnail = PROCESS / "战斗环_烈风天翼S_双轮评估V3/第一轮/预览图/第1轮_等轴.png"
        elif "V2" in name:
            ident, label, code, historical = "ring-gale-v2", "烈风天翼 S · V2翘翼修订", "S-V2", True
            thumbnail = PROCESS / "战斗环_烈风天翼S_翘翼修订V2/预览图/V2_翘翼_等轴.png"
        else:
            ident, label, code, historical = "ring-gale-v1", "烈风天翼 S · V1", "S-V1", True
            thumbnail = PROCESS / "战斗环_烈风天翼S/预览图/烈风天翼S_蓝金银_等轴.png"
        return {"id": ident, "name": label, "code": code, "role": "ring", "partNumber": 2,
                "historical": historical, "family": "烈风天翼 S"}, thumbnail, None
    raise ValueError(f"Unclassified source STEP: {path}")


def central_properties(shape: cq.Shape, integration: dict | None = None) -> tuple[float, list, list]:
    properties = GProp_GProps()
    # The default non-adaptive quadrature can misintegrate a periodic spline
    # and introduce a fictitious off-axis COM. Integrate the exact B-rep with
    # adaptive per-face quadrature; never force a measured COM to the axis.
    if integration and integration.get("method") == "angular-sector-adaptive":
        # A full-period Bezier revolution can converge in volume while its
        # angular inertia quadrature has not converged. Exact solid sectors
        # shorten that angular domain without imposing a symmetry correction.
        sectors = int(integration["sectors"])
        epsilon = float(integration["relativeTolerance"])
        assert 4 <= sectors <= 64 and 1e-12 <= epsilon <= 1e-6
        bounds = shape.BoundingBox()
        radius = math.hypot(max(abs(bounds.xmin), abs(bounds.xmax)),
                            max(abs(bounds.ymin), abs(bounds.ymax))) + 1
        for index in range(sectors):
            mask = cq.Solid.makeCylinder(radius, bounds.zlen + 2,
                cq.Vector(0, 0, bounds.zmin - 1), cq.Vector(0, 0, 1),
                360 / sectors).rotate((0, 0, 0), (0, 0, 1), index * 360 / sectors)
            sector = shape.intersect(mask)
            local = GProp_GProps()
            BRepGProp.VolumeProperties_s(sector.wrapped, local, epsilon, False, False)
            properties.Add(local)
    else:
        BRepGProp.VolumeProperties_s(shape.wrapped, properties, 1e-8, False, False)
    centre = properties.CentreOfMass()
    matrix = properties.MatrixOfInertia()
    tensor = [[float(matrix.Value(i + 1, j + 1)) for j in range(3)] for i in range(3)]
    assert properties.Mass() > 0 and min(tensor[i][i] for i in range(3)) > 0
    return float(properties.Mass()), [centre.X(), centre.Y(), centre.Z()], tensor


PROPERTY_METHOD = (
    "OCCT BRepGProp.VolumeProperties_s on original exact STEP B-rep, adaptive "
    "per-face relative volume tolerance Eps=1e-8, density=1; inertiaTensorMm5 "
    "is about each part COM in source XYZ axes; inertiaZMm5=tensor[2][2]. "
    "The calculated COM is retained without symmetry correction."
)


def refresh_properties(selected: set[str] | None, audit_dir: Path) -> None:
    """Refresh CAD integrals while keeping all serialized geometry unchanged."""
    catalog_path = PUBLIC / "catalog.json"
    validation_path = PUBLIC / "assembly-validation.json"
    catalog = json.loads(catalog_path.read_text())
    validation = json.loads(validation_path.read_text())
    sources = {row["id"]: PROJECT / row["source"] for row in validation["parts"]}
    ids = {row["id"] for row in catalog["parts"]}
    if selected is not None:
        assert selected <= ids, f"Unknown requested IDs: {selected - ids}"
    audit_dir.mkdir(parents=True, exist_ok=True)
    (audit_dir / "catalog-before-properties-only.json").write_bytes(catalog_path.read_bytes())
    (audit_dir / "assembly-validation-before-properties-only.json").write_bytes(validation_path.read_bytes())
    assets = [path for folder in ["models", "meshes", "thumbs"]
              for path in (PUBLIC / folder).rglob("*") if path.is_file()]
    before_hashes = {str(path.relative_to(PUBLIC)): digest(path) for path in assets}
    before_sources = {ident: digest(path) for ident, path in sources.items()}
    fields = ["volumeMm3", "centerOfMass", "inertiaZMm5", "inertiaTensorMm5"]
    changes = []
    for row in catalog["parts"]:
        if selected is not None and row["id"] not in selected:
            continue
        shape = cq.importers.importStep(str(sources[row["id"]])).val()
        assert shape.isValid() and len(shape.Solids()) == 1, row["id"]
        old = {field: row[field] for field in fields}
        volume, centre, tensor = central_properties(shape, row.get("propertyIntegration"))
        new = {"volumeMm3": volume, "centerOfMass": centre,
               "inertiaZMm5": tensor[2][2], "inertiaTensorMm5": tensor}
        old_tensor = np.asarray(old["inertiaTensorMm5"])
        difference = {
            "volumeRelativeDifference": volume / old["volumeMm3"] - 1,
            "comDifferenceMm": float(np.linalg.norm(np.asarray(centre) - old["centerOfMass"])),
            "inertiaRelativeFrobeniusDifference": float(
                np.linalg.norm(np.asarray(tensor) - old_tensor) / np.linalg.norm(old_tensor)),
        }
        changes.append({"id": row["id"], "old": old, "new": new, **difference,
                        "sourceSha256": before_sources[row["id"]]})
        row.update(new)
        print(f"Refreshed properties {row['id']}: volume={volume:.9f} mm3", flush=True)
    catalog["propertyIntegration"] = {"method": PROPERTY_METHOD, "relativeTolerance": 1e-8}
    validation["geometryMethods"]["volumeCOMInertia"] = PROPERTY_METHOD
    write_json(catalog_path, catalog)
    write_json(validation_path, validation)
    after_hashes = {str(path.relative_to(PUBLIC)): digest(path) for path in assets}
    assert before_hashes == after_hashes, "Properties-only export changed a geometry/thumbnail asset"
    assert before_sources == {ident: digest(path) for ident, path in sources.items()}, "Source STEP changed"
    report = {"method": PROPERTY_METHOD, "parts": changes,
              "assetsBefore": before_hashes, "assetsAfter": after_hashes,
              "allGeometryAssetsUnchanged": True, "allSourceStepsUnchanged": True,
              "catalogBeforeSha256": digest(audit_dir / "catalog-before-properties-only.json"),
              "catalogAfterSha256": digest(catalog_path)}
    write_json(audit_dir / "properties-only-report.json", report)
    (audit_dir / "catalog-after-properties-only.json").write_bytes(catalog_path.read_bytes())
    (audit_dir / "assembly-validation-after-properties-only.json").write_bytes(validation_path.read_bytes())
    print(f"Refreshed {len(changes)} property sets; all {len(assets)} geometry/thumbnail assets unchanged.", flush=True)


def exact_bounds(shape: cq.Shape) -> list[float]:
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape.wrapped, box, False, False)
    lower_upper = np.array(box.Get(), dtype=float).reshape(2, 3)
    return (lower_upper[1] - lower_upper[0]).tolist()


def collision_hull(vertices: np.ndarray) -> tuple[list, int]:
    xy = np.unique(vertices[:, :2], axis=0)
    points = xy[ConvexHull(xy).vertices]
    original_count = len(points)
    # Keep actual hull vertices, removing the least significant corner until <=48.
    # This preserves sharp shoulders; the reduced hull is an inscribed approximation.
    while len(points) > 48:
        previous = np.roll(points, 1, axis=0)
        following = np.roll(points, -1, axis=0)
        incoming, outgoing = points - previous, following - points
        areas = np.abs(incoming[:, 0] * outgoing[:, 1] - incoming[:, 1] * outgoing[:, 0])
        points = np.delete(points, int(np.argmin(areas)), axis=0)
    return np.round(points, 6).tolist(), original_count


def crease_preserving_normals(vertices: np.ndarray, faces: np.ndarray,
                              crease_angle_degrees: float = 20.) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict]:
    """Split only shading vertices across creases, preserving every triangle.

    Connections are between corners at the same vertex and across a smooth
    shared edge. A global connected face patch can go around a crease endpoint
    and incorrectly weld its two sides, so each local vertex fan is separate.
    Corner-angle weighting also avoids dependence on the long/slender planar
    triangles in OCCT's tessellation of the protected installation features.
    """
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    topology = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)
    adjacency = topology.face_adjacency
    angles = topology.face_adjacency_angles
    smooth = angles < math.radians(crease_angle_degrees)
    pairs = adjacency[smooth]
    shared = topology.face_adjacency_edges[smooth]
    connections = []
    for endpoint in range(2):
        a = (faces[pairs[:, 0]] == shared[:, endpoint, None]).argmax(axis=1)
        b = (faces[pairs[:, 1]] == shared[:, endpoint, None]).argmax(axis=1)
        connections.append(np.column_stack((3 * pairs[:, 0] + a, 3 * pairs[:, 1] + b)))
    links = np.vstack(connections)
    corner_count = 3 * len(faces)
    graph = coo_matrix((np.ones(len(links), dtype=np.int8), (links[:, 0], links[:, 1])),
                       shape=(corner_count, corner_count)).tocsr()
    component_count, labels = connected_components(graph, directed=False)
    _, first = np.unique(labels, return_index=True)
    original_corner_vertices = faces.ravel()
    split_vertices = vertices[original_corner_vertices[first]]
    split_faces = labels.reshape(-1, 3)
    assert np.array_equal(split_vertices[split_faces], vertices[faces])

    triangles = vertices[faces]
    corner_weights = []
    for column in range(3):
        first_edge = triangles[:, (column + 1) % 3] - triangles[:, column]
        second_edge = triangles[:, (column + 2) % 3] - triangles[:, column]
        corner_weights.append(np.arctan2(np.linalg.norm(np.cross(first_edge, second_edge), axis=1),
                                        np.einsum("ij,ij->i", first_edge, second_edge)))
    weights = np.column_stack(corner_weights)
    weighted = (topology.face_normals[:, None, :] * weights[:, :, None]).reshape(-1, 3)
    normals = np.zeros((component_count, 3), dtype=float)
    np.add.at(normals, labels, weighted)
    lengths = np.linalg.norm(normals, axis=1)
    assert np.all(lengths > 1e-12), "Every render vertex must have a valid local surface normal"
    normals /= lengths[:, None]
    return split_vertices, split_faces, normals, {
        "normalMethod": "local vertex fans, crease split, corner-angle weighted face normals",
        "creaseAngleDegrees": crease_angle_degrees,
        "geometryVerticesBeforeShadingSplit": len(vertices),
        "hardAdjacencyEdges": int((~smooth).sum()),
        "geometryTrianglesUnchanged": True,
    }


def mesh_data(shape: cq.Shape, verified_stl: Path | None = None,
              preserve_creases: bool = False) -> tuple[dict, np.ndarray, dict]:
    if verified_stl is None:
        vectors, triangles = shape.tessellate(TESSELLATION_MM, TESSELLATION_ANGLE_RAD)
        vertices = np.asarray([v.toTuple() for v in vectors], dtype=float)
        faces = np.asarray(triangles, dtype=np.int64)
    else:
        # Some tangent B-spline trims produce T-junctions at the coarse display
        # deflection. The design's finer, independently verified CAD STL is an
        # actual surface tessellation of the same STEP, not reconstructed CAD.
        source_mesh = trimesh.load_mesh(verified_stl, process=True)
        assert source_mesh.is_watertight and source_mesh.is_winding_consistent
        vertices = np.asarray(source_mesh.vertices, dtype=float)
        faces = np.asarray(source_mesh.faces, dtype=np.int64)
    assert len(vertices) > 3 and len(faces) > 3 and np.isfinite(vertices).all()
    assert faces.min() >= 0 and faces.max() < len(vertices)
    edges1 = vertices[faces[:, 1]] - vertices[faces[:, 0]]
    edges2 = vertices[faces[:, 2]] - vertices[faces[:, 0]]
    face_normals = np.cross(edges1, edges2)
    signed_volume = float(np.sum(vertices[faces[:, 0]] * face_normals) / 6)
    if signed_volume < 0:
        faces = faces[:, [0, 2, 1]]
        face_normals = -face_normals
        signed_volume = -signed_volume
    normal_check = {}
    if preserve_creases:
        vertices, faces, normals, normal_check = crease_preserving_normals(vertices, faces)
    else:
        normals = np.zeros_like(vertices)
        for column in range(3):
            np.add.at(normals, faces[:, column], face_normals)
        lengths = np.linalg.norm(normals, axis=1)
        normals /= np.maximum(lengths[:, None], 1e-15)
    data = {"positions": np.round(vertices, 6).ravel().tolist(),
            "indices": faces.ravel().tolist(), "normals": np.round(normals, 6).ravel().tolist()}
    return data, vertices, {"vertices": len(vertices), "triangles": len(faces),
                            "triangulationSource": "verified finer CAD STL" if verified_stl else "direct OCCT tessellation",
                            "tessellatedVolumeMm3": signed_volume, **normal_check}


def thumbnail(source: Path, destination: Path, crop: tuple | None) -> None:
    with Image.open(source) as source_image:
        image = source_image.convert("RGB")
        if crop:
            assert crop[2] <= image.width and crop[3] <= image.height
            image = image.crop(crop)
        image.thumbnail((960, 720), Image.Resampling.LANCZOS)
        image.save(destination, format="WEBP", quality=88, method=6)


def placed(shape: cq.Shape, transform: dict) -> cq.Shape:
    result = shape
    # CQ operations reproduce the assembly convention explicitly in XYZ order.
    for axis, angle in zip([(1, 0, 0), (0, 1, 0), (0, 0, 1)], transform["rotation"]):
        if angle:
            result = result.rotate((0, 0, 0), axis, angle)
    return result.translate(tuple(transform["position"]))


def intersection_volume(first: cq.Shape, second: cq.Shape) -> float:
    value = float(first.intersect(second).Volume())
    return 0.0 if abs(value) < 1e-8 else value


def assembly_checks(shapes: dict, rows: list) -> dict:
    baseline_ids = ["p1-baseline", "p2-baseline", "p3-baseline", "p4-baseline", "p5-baseline"]
    by_id = {row["id"]: row for row in rows}
    arranged = {key: placed(shapes[key], by_id[key]["defaultTransform"]) for key in baseline_ids}
    pairwise = []
    for a, b in itertools.combinations(baseline_ids, 2):
        volume = intersection_volume(arranged[a], arranged[b])
        pairwise.append({"partIds": [a, b], "intersectionVolumeMm3": volume,
                         "status": "local interference; adjust/verify" if volume > 1e-5 else "no solid intersection"})
    alternate = placed(shapes["p6-baseline"], TRANSFORMS["lock"])
    alternate_checks = [{"partIds": ["p6-baseline", other],
                         "intersectionVolumeMm3": intersection_volume(alternate, arranged[other])}
                        for other in baseline_ids if other != "p5-baseline"]
    cap_trials = []
    for angle in [0, 45, 90]:
        trial = {"position": [0, 0, 23.9], "rotation": [180, 0, angle]}
        cap_trials.append({"rotationZDegrees": angle,
                           "capBodyIntersectionMm3": intersection_volume(placed(shapes["p3-baseline"], trial), arranged["p1-baseline"])})
    ring_checks = []
    for row in rows:
        if row["role"] != "ring":
            continue
        ring = placed(shapes[row["id"]], row["defaultTransform"])
        ring_checks.append({"partId": row["id"],
                            "bodyIntersectionMm3": intersection_volume(ring, arranged["p1-baseline"]),
                            "lock5IntersectionMm3": intersection_volume(ring, arranged["p5-baseline"])})
    return {
        "schemaVersion": 1, "date": "2026-11-22", "units": "mm", "rotationUnits": "degrees",
        "coordinateSystem": "Right-handed; source Z is the rotation axis, +Z above the tip. body origin is unchanged.",
        "assemblyNote": ASSEMBLY_NOTE,
        "defaultTransformsByRole": TRANSFORMS,
        "stackBottomToTop": ["p4-baseline", "p1-baseline", "p2-baseline", "p5-baseline OR p6-baseline", "p3-baseline"],
        "transformEvidence": [
            {"role": "body", "basis": "Reference coordinate frame; source bottom at Z=0 and sleeve top at 17.1."},
            {"role": "ring", "basis": "Source part1 valley shoulder at Z11.8. Ring at Z11 overlaps body by 26.142367 mm3; Z11.8 has no solid intersection. Four-lobed interfaces aligned at 0 degrees."},
            {"role": "lock", "basis": "Ring upper ears occupy Z17.4..18.8; lock key plate occupies source Z0..1.4. part5 and part6 are mirrored alternatives, not stacked together."},
            {"role": "cap", "basis": "Flip source cap so its shaft points down. Source Z5.1 shaft shoulder becomes assembly Z18.8, level with lock plate top. Cap at Z23.9 and yaw90 aligns its two ears with the body upper slots; locked yaw is unconfirmed."},
            {"role": "tip", "basis": "Source flange top Z6 placed at body bottom Z0; source hook starts Z11 and becomes assembly Z5. The 5.2 mm-wide arms slightly intersect the body's 5.0 mm-wide slots as rigid nominal solids."},
        ],
        "baselinePairChecks": pairwise, "alternateLock6Checks": alternate_checks,
        "capOrientationTrials": cap_trials, "allRingVariantsChecks": ring_checks,
        "adjustableParameters": {
            "body": "reference position/orientation if calibrating the whole assembly",
            "ring": "axial position around 11.8 mm; yaw multiples of 90 degrees for four-lobe alignment",
            "lock": "select part5 OR part6; axial position follows ring Z +5.6 mm; yaw follows ring",
            "cap": "flip180, axial position around23.9 mm, yaw0..90; current yaw90 is insertion alignment, not a verified locking sequence",
            "tip": "axial position around -6 mm and yaw around0; small snap-arm interference requires actual fit/elasticity verification",
        },
        "physicalValidation": {
            "userReported": "Earlier rebuilt parts fit after printing; specifically part2 bottom socket/hole with part1, and upper four ears with part5.",
            "notConfirmed": ["These numerical assembly transforms", "part3 locking angle and insertion sequence", "part4 snap deformation", "Whether part5/6 correspond to named spin directions", "Any new ring printing or collision performance"],
            "capAssemblyStatus": "geometrically consistent insertion preview; do not claim fully locked",
        },
        "geometryMethods": {
            "volumeCOMInertia": PROPERTY_METHOD,
            "dimensions": "OCCT BRepBndLib.AddOptimal, without triangulation or shape-tolerance enlargement.",
            "bounds": "Actual minimum/maximum source XYZ coordinates of the serialized display mesh; used for transformed envelope estimates without assuming Z=0 or XY symmetry.",
            "mesh": {"linearDeflectionMm": TESSELLATION_MM, "angularDeflectionRad": TESSELLATION_ANGLE_RAD, "serializationDecimals": 6},
            "hull": "XY convex hull of actual tessellation vertices, reduced to <=48 vertices by removing least-area corners; an inscribed discrete approximation, not an exact concave outline.",
            "radius": "Maximum XY radius of STEP tessellation vertices about the source Z axis; sampled surface approximation.",
            "thumbnails": "Existing actual CAD renders; historical CadQuery parts reuse the corresponding baseline thumbnail for identification only.",
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", help="Comma-separated IDs to rebuild incrementally; preserve all other assets and exact CAD properties.")
    parser.add_argument("--properties-only", action="store_true", help="Update only exact CAD volume, COM and inertia; preserve STEP, display mesh and thumbnail bytes.")
    parser.add_argument("--properties-audit-dir", type=Path, default=PROCESS / "物性积分校核", help="Before/after JSON and hashes for --properties-only.")
    args = parser.parse_args()
    selected = {value.strip() for value in args.only.split(",") if value.strip()} if args.only else None
    if args.only is not None and not selected:
        parser.error("--only requires at least one part ID")
    if selected and any(RETIRED_ID.match(ident) for ident in selected):
        parser.error("B/R/T research series were retired on 2026-11-24 and cannot be published.")
    if args.properties_only:
        refresh_properties(selected, args.properties_audit_dir)
        return
    for folder in ["models", "meshes", "thumbs"]:
        (PUBLIC / folder).mkdir(parents=True, exist_ok=True)
    sources = sorted(LIBRARY.rglob("*.step"))
    assert len(sources) >= 25, f"Expected the complete original 25-part library, got {len(sources)}"
    rows, checks, shapes = [], [], {}
    previous_validation = None
    if selected:
        assert (PUBLIC / "catalog.json").exists(), "Incremental export requires an existing catalog"
        rows = [row for row in json.loads((PUBLIC / "catalog.json").read_text())["parts"]
                if row["id"] not in selected and not RETIRED_ID.match(row["id"])]
        previous_validation = json.loads((PUBLIC / "assembly-validation.json").read_text())
        retained_ids = {row["id"] for row in rows}
        checks = [row for row in previous_validation["parts"]
                  if row["id"] in retained_ids]
    seen = set()
    for source in sources:
        if RETIRED_ID.match(source.stem):
            continue
        row, image, crop = definition(source)
        ident = row["id"]
        if RETIRED_ID.match(ident):
            continue
        assert ident not in seen
        seen.add(ident)
        if selected is not None and ident not in selected:
            continue
        shape = cq.importers.importStep(str(source)).val()
        assert shape.isValid() and len(shape.Solids()) == 1, source
        volume, centre, tensor = central_properties(shape, row.get("propertyIntegration"))
        registered = registered_research(source)
        if registered is not None:
            data, vertices, mesh_check = mesh_data(shape, PROJECT / registered["verifiedStl"])
            mesh_check.update({"triangulationSource": "registered research CAD STL",
                               "linearDeflectionMm": registered["meshToleranceMm"],
                               "angularDeflectionRad": registered["meshAngularToleranceRad"]})
            copy_registered_assets(registered.get("contactAssetCopies", []))
        else:
            data, vertices, mesh_check = mesh_data(shape, preserve_creases=ident in CREASE_PRESERVING_BODY_IDS)
        variant_stl = PROCESS / f"主体与陀尖设计V1/STL/{ident}.stl"
        if source.parent.name == "光顺曲面V2":
            variant = next(item for item in json.loads((PROCESS / "光顺主体设计V2_20261124/validation/bodies.json").read_text())["parts"]
                           if item["id"] == ident)
            variant_stl = PROJECT / variant["stl"]
        if variant_stl.exists():
            display_mesh = trimesh.Trimesh(vertices=np.asarray(data["positions"]).reshape(-1, 3),
                                           faces=np.asarray(data["indices"]).reshape(-1, 3), process=True)
            display_mesh.update_faces(display_mesh.nondegenerate_faces())
            # The G2 three-lobe surface needs finer sampling than an analytic
            # cylinder for its changing curvature to display faithfully.
            if ident == "p1-trilobe" or ident.startswith("p1-smooth-") or not (display_mesh.is_watertight and display_mesh.is_winding_consistent):
                data, vertices, mesh_check = mesh_data(shape, variant_stl,
                                                     preserve_creases=ident in CREASE_PRESERVING_BODY_IDS)
        hull, original_hull_count = collision_hull(vertices)
        namespace = registered.get("assetNamespace", "") if registered else ""
        model = PUBLIC / "models" / namespace / f"{ident}.step"
        mesh = PUBLIC / "meshes" / namespace / f"{ident}.json"
        thumb = PUBLIC / "thumbs" / namespace / f"{ident}.webp"
        for destination in [model, mesh, thumb]:
            destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, model)
        assert digest(model) == digest(source)
        write_json(mesh, data)
        thumbnail(image, thumb, crop)
        row.update({"meshUrl": "/" + str(mesh.relative_to(PUBLIC)), "stepUrl": "/" + str(model.relative_to(PUBLIC)),
                    "previewUrl": "/" + str(thumb.relative_to(PUBLIC)), "dimensions": exact_bounds(shape),
                    "meshSha256": digest(mesh), "stepSha256": digest(model), "previewSha256": digest(thumb),
                    "bounds": [np.round(vertices.min(axis=0), 6).tolist(), np.round(vertices.max(axis=0), 6).tolist()],
                    "volumeMm3": volume, "centerOfMass": centre, "inertiaZMm5": tensor[2][2],
                    "inertiaTensorMm5": tensor, "radiusMm": float(np.linalg.norm(vertices[:, :2], axis=1).max()),
                    "hull": hull, "color": COLORS[row["role"]],
                    "defaultTransform": TRANSFORMS[row["role"]]})
        assert 3 <= len(hull) <= 48
        assert abs(mesh_check["tessellatedVolumeMm3"] - volume) / volume < .02
        checks.append({"id": ident, "source": str(source.relative_to(PROJECT)),
                       "sourceSha256": digest(source), "copySha256": digest(model),
                       "validSingleSolid": True, "hullVerticesBeforeReduction": original_hull_count,
                       "hullVertices": len(hull), **mesh_check})
        rows.append(row)
        shapes[ident] = shape
        print(f"Exported {ident}: {mesh_check['triangles']} triangles, volume={volume:.6f} mm3", flush=True)
    if selected:
        assert selected.issubset(shapes.keys()), f"Unknown requested IDs: {selected - shapes.keys()}"
    # Existing definitions can receive clearer names without regenerating their
    # expensive meshes, CAD integrals, or historical source data.
    for row in rows:
        if row["id"] in ["p4-baseline", "p4-cadquery"]:
            row["name"] = "part4 · " + PART_NAMES[4] + (" · CadQuery独立重建" if row["historical"] else "")
        row.update(research_registry().get("partMetadataOverrides", {}).get(row["id"], {}))
    copy_registered_assets(research_registry().get("sharedAssetCopies", []))
    preferred = [f"p{i}-baseline" for i in range(1, 7)] + ["p1-trilobe", "p1-hex-shell", "p1-spiral-shell", "p1-smooth-low", "p1-smooth-mid", "p1-smooth-high", "p1-smooth-triwave", "p4-tip-flat", "p4-tip-small-ball", "p4-tip-wide-ball"] + [f"ring-{c}" for c in "abcdefghi"] + ["ring-gale-final"]
    rows.sort(key=lambda row: (preferred.index(row["id"]) if row["id"] in preferred else 99, row["id"]))
    if selected:
        validation = previous_validation
        print(f"Preserving {len(rows) - len(selected)} existing library parts; exporting only {len(selected)} selected parts.", flush=True)
    else:
        print("Checking default assembly pair intersections and all ring replacements…", flush=True)
        validation = assembly_checks(shapes, rows)
    variants = PROCESS / "主体与陀尖设计V1/validation/assembly.json"
    if variants.exists():
        validation["bodyTipVariantChecks"] = json.loads(variants.read_text())
        validation["bodyTipVariantChecks"]["validationSource"] = str(variants.relative_to(PROJECT))
    fallback_ids = [row["id"] for row in checks if row.get("triangulationSource") == "verified finer CAD STL"]
    if fallback_ids:
        validation["geometryMethods"]["mesh"]["finerValidatedVariantFallback"] = {
            "partIds": fallback_ids, "linearDeflectionMm": 0.012, "angularDeflectionRad": 0.06,
            "reason": "Finer tessellation for changing smooth-surface curvature or coarse-mesh tangent trim T-junctions; independently verified CAD STL of the same STEP."}
    research_meshes = [row for row in checks if row.get("triangulationSource") == "registered research CAD STL"]
    if research_meshes:
        validation["geometryMethods"]["mesh"]["registeredResearchSources"] = {
            "partIds": [row["id"] for row in research_meshes],
            "linearDeflectionMm": 0.018, "angularDeflectionRad": 0.07,
            "registry": str(RESEARCH_REGISTRY.relative_to(PROJECT)),
            "method": "Independently re-read watertight CAD STL from research candidate STEP, with original exact B-rep adaptive mass properties."}
    validation["parts"] = checks
    write_json(PUBLIC / "assembly-validation.json", validation)
    write_json(PUBLIC / "catalog.json", {"units": "mm", "assemblyNote": ASSEMBLY_NOTE,
               "propertyIntegration": {"method": PROPERTY_METHOD, "relativeTolerance": 1e-8}, "parts": rows})
    print(f"Completed {len(rows)} actual STEP models, meshes and CAD thumbnails.", flush=True)


if __name__ == "__main__":
    main()
