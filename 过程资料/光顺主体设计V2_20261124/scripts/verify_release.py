"""Check this four-body release while preserving the previous 31-part library."""
from pathlib import Path
import hashlib
import json
import re

OUT = Path(__file__).resolve().parents[1]
PROJECT = OUT.parents[1]
APP = PROJECT / '陀螺实验室'
PUBLIC = APP / 'public'
IDS = {'p1-smooth-low', 'p1-smooth-mid', 'p1-smooth-high', 'p1-smooth-triwave'}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


if __name__ == '__main__':
    before = json.loads((OUT / '发布记录/发布前/catalog.json').read_text())
    old = {row['id']: row for row in before['parts']}
    catalog = json.loads((PUBLIC / 'catalog.json').read_text())
    now = {row['id']: row for row in catalog['parts']}
    assert len(old) == 31 and len(now) == 35 and set(now) - set(old) == IDS
    for ident, row in old.items():
        assert now[ident] == row, (ident, 'existing part definition changed')
    assets_before = json.loads((OUT / '发布记录/发布前/资源哈希.json').read_text())
    for relative, expected in assets_before.items():
        assert digest(PUBLIC / relative) == expected, ('existing asset changed', relative)
    validation = json.loads((PUBLIC / 'assembly-validation.json').read_text())
    checks = {row['id']: row for row in validation['parts']}
    assert set(checks) == set(now)
    manifest = json.loads((OUT / 'validation/bodies.json').read_text())
    source_rows = {row['id']: row for row in manifest['parts']}
    assert set(source_rows) == IDS
    audit = json.loads((OUT / 'validation/independent/four_final_steps_independent_audit.json').read_text())
    assert audit['allGatesPass']
    audited = {row['id']: row for row in audit['parts']}
    normal_audit = json.loads((OUT / 'validation/independent/display_mesh_normals_independent_qa.json').read_text())
    assert normal_audit['allPassed']
    normal_rows = {row['id']: row for row in normal_audit['parts']}
    exported = []
    for ident in sorted(IDS):
        row = now[ident]
        source = source_rows[ident]
        assert row['role'] == 'body' and row['partNumber'] == 1 and not row['historical']
        assert abs(row['dimensions'][2] - 17.1) < 1e-6
        assert row['defaultTransform'] == {'position': [0, 0, 0], 'rotation': [0, 0, 0]}
        for field, hash_field in [('stepUrl', 'stepSha256'), ('meshUrl', 'meshSha256'), ('previewUrl', 'previewSha256')]:
            resource = PUBLIC / row[field].lstrip('/')
            assert digest(resource) == row[hash_field]
            assert digest(APP / 'dist' / row[field].lstrip('/')) == row[hash_field]
        assert digest(PROJECT / source['step']) == row['stepSha256'] == source['stepSha256']
        assert audited[ident]['sha256'] == row['stepSha256']
        assert audited[ident]['allGatesPass'] and audited[ident]['newSkinPreferredRadius0_8Mm']
        assert normal_rows[ident]['passed'] and normal_rows[ident]['afterSha256'] == row['meshSha256']
        assert normal_rows[ident]['orderedOrientedTriangleCoordinatesUnchanged']
        assert checks[ident]['validSingleSolid']
        mesh = json.loads((PUBLIC / row['meshUrl'].lstrip('/')).read_text())
        assert len(mesh['positions']) > 0 and len(mesh['indices']) > 0
        assert checks[ident]['triangulationSource'] == 'verified finer CAD STL'
        exported.append({'id': ident, 'sourceStep': source['step'],
                         'stepSha256': row['stepSha256'], 'triangles': len(mesh['indices']) // 3,
                         'volumeMm3': row['volumeMm3'], 'centerOfMassMm': row['centerOfMass']})
    assert len(list((PROJECT / 'STEP零件库').rglob('*.step'))) == 35
    for root in [PUBLIC, APP / 'dist', PROJECT / 'STEP零件库']:
        assert not any(re.match(r'^[BRT]0[1-9](?:[-_]|$)', path.name) for path in root.rglob('*'))
    properties = json.loads((PUBLIC / 'data/research/baseline-properties.json').read_text())
    assert properties['sourceSha256'] == digest(PUBLIC / 'catalog.json')
    assert {row['id'] for row in properties['parts']} == set(now)
    assert json.loads((OUT / 'validation/assembly.json').read_text())['passed']
    assert json.loads((OUT / '发布记录/本机装配验收.json').read_text())['passed']
    assert json.loads((OUT / '发布记录/浏览器验收.json').read_text())['passed']
    package = json.loads((OUT / '发布记录/打印包验收.json').read_text())
    assert package['passed'] and digest(PROJECT / package['path']) == package['zipSha256']
    result = {'passed': True, 'activeParts': 35, 'newBodyCount': 4,
              'allPrevious31DefinitionsAndAssetsUnchanged': True,
              'allNewSourceSTEPWebMeshThumbnailAndDistHashesMatch': True,
              'retiredBRTStillAbsent': True, 'propertySnapshotCurrent': True,
              'independentSavedSTEPAndCurvatureAuditPassed': True,
              'independentDisplayNormalsAndTriangleIdentityPassed': True,
              'nativeAssemblyAndBrowserChecksPassed': True,
              'fourSTEPPrintingPackageVerified': True,
              'newParts': exported}
    (OUT / '发布记录/发布验收.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(result, ensure_ascii=False))
