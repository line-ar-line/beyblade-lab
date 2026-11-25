"""Behavioral regressions for preserved CAD hard edges in the STEP publisher.

Run with the CAD Python runtime. PUBLISHER_UNDER_TEST may name a frozen older
build_library.py to replay the same tests without reverting the workspace.
The real incremental publish path runs against an isolated temporary public
directory; source STEP/STL files and the live public library are read-only.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import types
import unittest
from unittest import mock

import numpy as np
import trimesh


APP = Path(__file__).resolve().parents[1]
PROJECT = APP.parent
PUBLIC = APP / "public"
PUBLISHER = APP / "scripts/build_library.py"
SMOOTH_IDS = ("p1-smooth-low", "p1-smooth-mid", "p1-smooth-high", "p1-smooth-triwave")


def arrays(path: Path):
    data = json.loads(path.read_text())
    return tuple(np.asarray(data[key], dtype=dtype).reshape(-1, 3)
                 for key, dtype in (("positions", float), ("indices", np.int64), ("normals", float)))


def source_arrays(path: Path):
    mesh = trimesh.load_mesh(path, process=True)
    vertices = np.asarray(mesh.vertices, dtype=float)
    faces = np.asarray(mesh.faces, dtype=np.int64)
    if mesh.volume < 0:
        faces = faces[:, [0, 2, 1]]
    return np.round(vertices, 6), faces


def horizontal_corner_error_degrees(vertices, faces, normals):
    geometry = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)
    triangles = vertices[faces]
    upper = (triangles[:, :, 2].min(axis=1) >= 11.8 - 1e-6)
    horizontal = upper & (geometry.face_normals[:, 2] > 1 - 1e-10)
    assert horizontal.sum() > 500, "Exercise the actual annular upper CAD planes"
    expected = geometry.face_normals[horizontal, None, :]
    cosine = np.einsum("fci,fci->fc", normals[faces[horizontal]], np.broadcast_to(expected, normals[faces[horizontal]].shape))
    return np.rad2deg(np.arccos(np.clip(cosine, -1, 1)))


def unsplit_right_angle_endpoints(source_vertices, source_faces, render_faces):
    geometry = trimesh.Trimesh(vertices=source_vertices, faces=source_faces, process=False)
    selected = np.abs(np.rad2deg(geometry.face_adjacency_angles) - 90) < .01
    pairs = geometry.face_adjacency[selected]
    endpoints = geometry.face_adjacency_edges[selected]
    assert len(pairs) > 1000, "Exercise real installation-slot hard edges"
    a = (source_faces[pairs[:, 0], :, None] == endpoints[:, None, :]).argmax(axis=1)
    b = (source_faces[pairs[:, 1], :, None] == endpoints[:, None, :]).argmax(axis=1)
    return int((render_faces[pairs[:, 0, None], a] == render_faces[pairs[:, 1, None], b]).sum())


class PublisherNormalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = Path(os.environ.get("PUBLISHER_UNDER_TEST", str(PUBLISHER)))
        cls.publisher = types.ModuleType("publisher_under_test")
        # Keep the real application's relative-resource convention while
        # executing the requested code version, including frozen snapshots.
        cls.publisher.__file__ = str(PUBLISHER)
        exec(compile(source.read_text(), str(source), "exec"), cls.publisher.__dict__)
        cls.temporary = tempfile.TemporaryDirectory(prefix="publisher-normal-regression-")
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.generated = Path(cls.temporary.name)
        for name in ("catalog.json", "assembly-validation.json"):
            (cls.generated / name).write_bytes((PUBLIC / name).read_bytes())
        baseline = next(part for part in json.loads((PUBLIC / "catalog.json").read_text())["parts"]
                        if part["id"] == "p1-trilobe")
        # Mass integration is independent of this display-normal regression.
        # The real main(), STEP load, STL choice, mesh generation and writing
        # run; only repeated exact mass integration uses the published values.
        properties = (baseline["volumeMm3"], baseline["centerOfMass"], baseline["inertiaTensorMm5"])
        with mock.patch.object(cls.publisher, "PUBLIC", cls.generated), \
             mock.patch.object(cls.publisher, "central_properties", return_value=properties), \
             mock.patch.object(cls.publisher, "mesh_data", wraps=cls.publisher.mesh_data) as recorder, \
             mock.patch("sys.argv", ["build_library.py", "--only", "p1-trilobe"]), \
             contextlib.redirect_stdout(io.StringIO()):
            cls.publisher.main()
            cls.calls = list(recorder.call_args_list)
        cls.vertices, cls.faces, cls.normals = arrays(cls.generated / "meshes/p1-trilobe.json")
        cls.source_vertices, cls.source_faces = source_arrays(
            PROJECT / "过程资料/主体与陀尖设计V1/STL/p1-trilobe.stl")

    def test_actual_incremental_publish_uses_preserved_creases(self):
        fine_stl_calls = [call for call in self.calls if len(call.args) >= 2
                          and Path(call.args[1]).name == "p1-trilobe.stl"]
        self.assertEqual(len(fine_stl_calls), 1)
        self.assertTrue(fine_stl_calls[0].kwargs.get("preserve_creases", False))

    def test_actual_published_upper_planes_have_plane_normals(self):
        error = horizontal_corner_error_degrees(self.vertices, self.faces, self.normals)
        self.assertLess(float(error.max()), .001)

    def test_oriented_triangle_coordinates_and_order_are_unchanged(self):
        np.testing.assert_array_equal(self.vertices[self.faces], self.source_vertices[self.source_faces])

    def test_actual_installation_right_angle_edges_are_split(self):
        self.assertEqual(unsplit_right_angle_endpoints(
            self.source_vertices, self.source_faces, self.faces), 0)

    def test_existing_four_smooth_bodies_keep_geometry_and_correct_normals(self):
        for ident in SMOOTH_IDS:
            with self.subTest(part=ident):
                vertices, faces, normals = arrays(PUBLIC / "meshes" / f"{ident}.json")
                source_vertices, source_faces = source_arrays(
                    PROJECT / "过程资料/光顺主体设计V2_20261124/STL" / f"{ident}.stl")
                np.testing.assert_array_equal(vertices[faces], source_vertices[source_faces])
                self.assertLess(float(horizontal_corner_error_degrees(vertices, faces, normals).max()), .001)
                self.assertEqual(unsplit_right_angle_endpoints(source_vertices, source_faces, faces), 0)


if __name__ == "__main__":
    unittest.main()
