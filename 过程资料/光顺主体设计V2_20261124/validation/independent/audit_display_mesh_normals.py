"""Independently verify display normals while retaining every original triangle.

Default legacy reference is replayed from each manifest-verified CAD STL.
Use --before-dir for frozen old mesh JSON, or --candidate-dir to audit an old
candidate and reproduce the failing run without modifying public assets.
"""
from pathlib import Path
import argparse
import hashlib
import json
import numpy as np
import trimesh
import cadquery as cq

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[3]
PUBLIC = PROJECT / '陀螺实验室/public'
MANIFEST = HERE.parent / 'bodies.json'


def arrays(data):
    return (np.asarray(data['positions'], dtype=float).reshape(-1, 3),
            np.asarray(data['indices'], dtype=np.int64).reshape(-1, 3),
            np.asarray(data['normals'], dtype=float).reshape(-1, 3))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def angles(a, b):
    return np.rad2deg(np.arccos(np.clip(np.einsum('...i,...i->...', a, b), -1, 1)))


def legacy_data(mesh):
    v, f = np.asarray(mesh.vertices), np.asarray(mesh.faces)
    fn = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    n = np.zeros_like(v)
    for c in range(3):
        np.add.at(n, f[:, c], fn)
    n /= np.maximum(np.linalg.norm(n, axis=1)[:, None], 1e-15)
    return {'positions': np.round(v, 6).ravel().tolist(),
            'indices': f.ravel().tolist(), 'normals': np.round(n, 6).ravel().tolist()}


def investigate_unsplit_cad_endpoint(shape, vertices, faces, mesh, adjacency, degrees, pair, edge, endpoint, current_normal):
    cad_faces = shape.Faces()
    nearest = []
    for fi in pair:
        p = tuple(vertices[faces[fi]].mean(axis=0))
        distance, index, face = min((face.distance(cq.Vertex.makeVertex(*p)), i, face)
                                    for i, face in enumerate(cad_faces))
        nearest.append({'triangleIndex': int(fi), 'cadFaceIndex': index,
                        'cadSurfaceType': face.geomType(), 'distanceMm': distance,
                        'CADNormal': list(face.normalAt(p).toTuple()),
                        'triangleNormal': mesh.face_normals[fi].tolist(),
                        'triangleAreaMm2': float(mesh.area_faces[fi])})
    incident = np.flatnonzero((faces == endpoint).any(axis=1))
    nearby = np.isin(adjacency, incident).all(axis=1)
    cad_normal_angle = float(angles(np.array(nearest[0]['CADNormal']), np.array(nearest[1]['CADNormal'])))
    point_cad_normal = np.array(cad_faces[nearest[0]['cadFaceIndex']].normalAt(tuple(vertices[endpoint])).toTuple())
    return {'adjacentTriangles': pair.tolist(), 'endpointCoordinatesMm': vertices[endpoint].tolist(),
            'edgeCoordinatesMm': vertices[edge].tolist(),
            'meshFaceAngleDeg': float(angles(mesh.face_normals[pair[0]], mesh.face_normals[pair[1]])),
            'nearestCADFaces': nearest, 'CADNormalsAngleDeg': cad_normal_angle,
            'candidateEndpointNormal': current_normal.tolist(), 'CADNormalAtEndpoint': point_cad_normal.tolist(),
            'candidateEndpointNormalErrorFromCADDeg': float(angles(current_normal / np.linalg.norm(current_normal), point_cad_normal)),
            'incidentTriangleCount': len(incident),
            'incidentAdjacentFaceAnglesDeg': degrees[nearby].tolist(),
            'confirmedSameSmoothCADFace': bool(nearest[0]['cadFaceIndex'] == nearest[1]['cadFaceIndex'] and cad_normal_angle < .1),
            'explanation': 'A single threshold edge ending inside a locally connected smooth fan does not split that endpoint. Here both triangles approximate the same smooth saved-STEP face; their skinny tessellation exaggerates their face-normal angle.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--before-dir', type=Path)
    parser.add_argument('--candidate-dir', type=Path, default=PUBLIC / 'meshes')
    parser.add_argument('--output', type=Path, default=HERE / 'display_mesh_normals_independent_qa.json')
    args = parser.parse_args()
    manifest = json.loads(MANIFEST.read_text())
    rows = []
    for part in manifest['parts']:
        ident = part['id']
        stl = PROJECT / part['stl']
        source = trimesh.load_mesh(stl, process=True)
        replay = legacy_data(source)
        replay_sha = hashlib.sha256((json.dumps(replay, ensure_ascii=False, separators=(',', ':')) + '\n').encode()).hexdigest()
        old_path = args.before_dir / f'{ident}.json' if args.before_dir else None
        reference = json.loads(old_path.read_text()) if old_path else replay
        v0, f0, n0 = arrays(reference)
        candidate = args.candidate_dir / f'{ident}.json'
        v1, f1, n1 = arrays(json.loads(candidate.read_text()))
        m = trimesh.Trimesh(vertices=v0, faces=f0, process=False)
        adjacent, edges = m.face_adjacency, m.face_adjacency_edges
        degree = np.rad2deg(m.face_adjacency_angles)
        triangles = v0[f0]
        radii = np.linalg.norm(triangles[:, :, :2], axis=2)
        skin = (triangles[:, :, 2].min(axis=1) >= .79999) & (triangles[:, :, 2].max(axis=1) <= 7.40001) & (radii.min(axis=1) > 10.40001)
        skin_pair = skin[adjacent].all(axis=1)
        horizontal = np.abs(m.face_normals[:, 2]) > 1 - 1e-10
        before_flat = angles(n0[f0[horizontal]], m.face_normals[horizontal, None, :])
        after_flat = angles(n1[f1[horizontal]], m.face_normals[horizontal, None, :])

        def endpoint_indices(mask):
            aa, ev = adjacent[mask], edges[mask]
            ca = (f0[aa[:, 0], :, None] == ev[:, None, :]).argmax(axis=1)
            cb = (f0[aa[:, 1], :, None] == ev[:, None, :]).argmax(axis=1)
            return f1[aa[:, 0, None], ca], f1[aa[:, 1, None], cb]

        hard = degree >= 20
        hard_a, hard_b = endpoint_indices(hard)
        split_exceptions = []
        failures = np.argwhere(hard_a == hard_b)
        # Avoid spending time on thousands of known legacy failures in red mode.
        if len(failures) <= 10:
            shape = cq.importers.importStep(str(PROJECT / part['step'])).val()
            for i, j in failures:
                split_exceptions.append(investigate_unsplit_cad_endpoint(
                    shape, v0, f0, m, adjacent, degree, adjacent[hard][i], edges[hard][i], edges[hard][i, j], n1[hard_a[i, j]]))
        strong_a, strong_b = endpoint_indices(degree >= 30)
        right_a, right_b = endpoint_indices(abs(degree - 90) < .01)
        obtuse_a, obtuse_b = endpoint_indices(degree > 90.01)
        skin_a, skin_b = endpoint_indices(skin_pair & ~hard)
        welded = trimesh.Trimesh(vertices=v1, faces=f1, process=True)
        geometry_unchanged = bool(np.array_equal(v0[f0], v1[f1]))
        normals_finite = bool(np.isfinite(n1).all())
        max_length_error = float(abs(np.linalg.norm(n1, axis=1) - 1).max())
        exceptions_proven = len(split_exceptions) == len(failures) and all(q['confirmedSameSmoothCADFace'] for q in split_exceptions)
        row = {'id': ident, 'beforeSha256': digest(old_path) if old_path else replay_sha,
               'legacyReplayedSha256': replay_sha, 'legacyReplayMatchesFrozenBefore': reference == replay,
               'afterSha256': digest(candidate), 'stlSha256': digest(stl),
               'sourceSTLHashMatchesManifest': digest(stl) == part['stlSha256'],
               'sourceSTLWatertight': bool(source.is_watertight),
               'sourceSTLWindingConsistent': bool(source.is_winding_consistent),
               'displayGeometryWeldsToWatertightMesh': bool(welded.is_watertight),
               'displayGeometryWindingConsistent': bool(welded.is_winding_consistent),
               'beforeVertices': len(v0), 'afterVertices': len(v1), 'triangles': len(f0),
               'orderedOrientedTriangleCoordinatesUnchanged': geometry_unchanged,
               'horizontalFaceCount': int(horizontal.sum()), 'horizontalCornerCount': int(horizontal.sum() * 3),
               'beforeHorizontalCornerErrorsAbove1Deg': int((before_flat > 1).sum()),
               'beforeMaxHorizontalCornerErrorDeg': float(before_flat.max()),
               'afterHorizontalCornerErrorsAbove1Deg': int((after_flat > 1).sum()),
               'afterMaxHorizontalCornerErrorDeg': float(after_flat.max()),
               'hardEdgesAtLeast20Deg': int(hard.sum()),
               'hardEdgeUnsplitEndpointCount': int((hard_a == hard_b).sum()),
               'everyThresholdEdgeEndpointSplit': bool((hard_a != hard_b).all()),
               'unsplitThresholdEndpointsHaveIndependentSameSmoothCADEvidence': bool(exceptions_proven),
               'unsplitThresholdEndpointDetails': split_exceptions,
               'edgesAtLeast30Deg': int((degree >= 30).sum()),
               'atLeast30DegUnsplitEndpointCount': int((strong_a == strong_b).sum()),
               'rightAngleEdges': int((abs(degree - 90) < .01).sum()),
               'rightAngleUnsplitEndpointCount': int((right_a == right_b).sum()),
               'obtuseEdges': int((degree > 90.01).sum()),
               'obtuseUnsplitEndpointCount': int((obtuse_a == obtuse_b).sum()),
               'newSkinFaces': int(skin.sum()), 'newSkinAdjacentEdges': int(skin_pair.sum()),
               'newSkinMaxAdjacentFaceAngleDeg': float(degree[skin_pair].max()),
               'newSkinFalseSplitEndpointCount': int((skin_a != skin_b).sum()),
               'finiteNormalValues': normals_finite, 'maxNormalLengthError': max_length_error}
        row['passed'] = bool(geometry_unchanged and row['sourceSTLHashMatchesManifest'] and source.is_watertight
            and source.is_winding_consistent and welded.is_watertight and welded.is_winding_consistent
            and row['afterHorizontalCornerErrorsAbove1Deg'] == 0 and exceptions_proven
            and row['atLeast30DegUnsplitEndpointCount'] == 0 and row['rightAngleUnsplitEndpointCount'] == 0
            and row['obtuseUnsplitEndpointCount'] == 0 and row['newSkinFalseSplitEndpointCount'] == 0
            and normals_finite and max_length_error < 2e-6)
        rows.append(row)
    result = {'method': 'Independent read-only source-STL replay and before/after face-corner audit. Geometry remains unchanged; local fan smoothing is checked against hard edges and saved-STEP evidence for isolated threshold endpoints.',
              'hardAngleThresholdDeg': 20, 'parts': rows, 'allPassed': all(row['passed'] for row in rows)}
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result['allPassed'] else 1)


if __name__ == '__main__':
    main()
