"""Verify the P1-3L display repair and preservation of the current CAD library."""
from pathlib import Path
import hashlib
import json
import sys

import numpy as np

OUT = Path(__file__).resolve().parent
PROJECT = OUT.parents[1]
APP = PROJECT / '陀螺实验室'
PUBLIC = APP / 'public'
sys.path.insert(0, str(APP))
from backend.geometry import AssemblyLibrary
from backend.collision import weld_mesh
from backend.engine import NativeBattle


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


if __name__ == '__main__':
    before = json.loads((OUT / '修正前/catalog.json').read_text())
    catalog = json.loads((PUBLIC / 'catalog.json').read_text())
    old = {row['id']: row for row in before['parts']}
    now = {row['id']: row for row in catalog['parts']}
    assert len(now) == 35 and old.keys() == now.keys()
    ident = 'p1-trilobe'
    row = now[ident]
    for other in old.keys() - {ident}:
        assert old[other] == now[other], other
    hashes = json.loads((OUT / '修正前/其余34件资源哈希.json').read_text())
    for rel, expected in hashes.items():
        assert digest(PUBLIC / rel) == expected, rel
    assert {key for key in row if row[key] != old[ident][key]} == {'meshSha256'}
    step_hash = digest(OUT / '修正前/p1-trilobe.step')
    source = PROJECT / 'STEP零件库/part1/外形方案/part1_三瓣弧肩外壳.step'
    assert digest(source) == digest(PUBLIC / row['stepUrl'].lstrip('/')) == step_hash == row['stepSha256']
    assert digest(PUBLIC / row['previewUrl'].lstrip('/')) == digest(OUT / '修正前/p1-trilobe.webp')
    old_mesh = json.loads((OUT / '修正前/p1-trilobe.json').read_text())
    mesh = json.loads((PUBLIC / row['meshUrl'].lstrip('/')).read_text())
    vertices = np.array(mesh['positions']).reshape(-1, 3)
    faces = np.array(mesh['indices']).reshape(-1, 3)
    old_vertices = np.array(old_mesh['positions']).reshape(-1, 3)
    old_faces = np.array(old_mesh['indices']).reshape(-1, 3)
    assert np.array_equal(vertices[faces], old_vertices[old_faces])
    normals = np.array(mesh['normals']).reshape(-1, 3)
    assert np.isfinite(normals).all()
    triangles = vertices[faces]
    face_normal = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    areas2 = np.linalg.norm(face_normal, axis=1)
    face_normal /= np.maximum(areas2[:, None], 1e-20)
    upper = (np.min(triangles[:, :, 2], axis=1) > 11) & (face_normal[:, 2] > .999999)
    assert upper.sum() > 1000
    assert np.max(np.linalg.norm(normals[faces[upper]] - [0, 0, 1], axis=2)) < 2e-6
    old_weld = weld_mesh(old_vertices, old_faces)
    new_weld = weld_mesh(vertices, faces)
    assert old_weld[2] and new_weld[2]
    assert np.array_equal(old_weld[0], new_weld[0]) and np.array_equal(old_weld[1], new_weld[1])
    mesh_hash = digest(PUBLIC / row['meshUrl'].lstrip('/'))
    assert mesh_hash == row['meshSha256']
    for field, expected in [('meshUrl', mesh_hash), ('stepUrl', step_hash), ('previewUrl', row['previewSha256'])]:
        assert digest(APP / 'dist' / row[field].lstrip('/')) == expected
    properties = json.loads((PUBLIC / 'data/research/baseline-properties.json').read_text())
    assert properties['sourceSha256'] == digest(PUBLIC / 'catalog.json')
    assert len(properties['parts']) == 35
    browser = json.loads((OUT / '浏览器验收.json').read_text())
    assert browser['passed'] and browser['meshSha256'] == mesh_hash
    independent = json.loads((OUT / '验证/独立发布后检查.json').read_text())
    assert independent['allGatesPass'] and independent['afterMeshSha256'] == mesh_hash
    config = {'name': 'P1-3L 显示修正验证', 'density': 1.24,
              'selections': {'body': ident, 'ring': 'ring-gale-final', 'cap': 'p3-baseline',
                             'tip': 'p4-tip-small-ball', 'lock': 'p5-baseline'}, 'transforms': {}}
    spec = AssemblyLibrary(PUBLIC).assemble(config)
    simulation = NativeBattle([spec], [{'rpm': 1800, 'tilt': 8}], {'spinDrag': 0},
                              gravity=[0, 0, 0], floor=False, walls=False, adjudicate=False)
    try:
        assert simulation.model.nv == 6 and simulation.model.njnt == 1
        state = simulation.advance(.01)
        assert np.isfinite(simulation.data.qpos).all() and np.isfinite(simulation.data.qvel).all()
        assert np.isfinite(state['energy'])
    finally:
        simulation.close()
    result = {'passed': True, 'partId': ident, 'catalogCount': 35,
              'allOther34DefinitionsAnd102AssetsUnchanged': True,
              'sourceSTEPInterfaceHeightAndCADPropertiesUnchanged': True,
              'allOrderedOrientedTriangleCoordinatesUnchanged': True,
              'upperHorizontalTriangleCount': int(upper.sum()),
              'upperHorizontalNormalsCorrect': True, 'weldedPhysicsGeometryUnchanged': True,
              'nativeRigidAssemblyLoads': True, 'publicAndDistHashesMatch': True,
              'propertySnapshotCurrent': True, 'browserPassed': True,
              'independentSavedMeshQAPassed': True,
              'stepSha256': step_hash, 'meshSha256': mesh_hash}
    (OUT / '发布验收.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(result, ensure_ascii=False))
