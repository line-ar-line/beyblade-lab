"""Check the released CAD, public resources and withdrawal policy together."""
from pathlib import Path
import hashlib
import json
import math
import re

PROJECT = Path(__file__).resolve().parents[2]
RECORD = Path(__file__).resolve().parent
PUBLIC = PROJECT / '陀螺实验室/public'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


if __name__ == '__main__':
    retired = re.compile(r'^[BRT]0[1-9](?:[-_]|$)')
    current = json.loads((PUBLIC / 'catalog.json').read_text())
    before = json.loads((RECORD / '修正前/陀螺实验室/public/catalog.json').read_text())
    rows = {row['id']: row for row in current['parts']}
    old = {row['id']: row for row in before['parts']}
    original_assets = json.loads((PROJECT / '过程资料/研究候选发布20261123/assets-before.json').read_text())
    assert len(rows) == 31 and not any(retired.match(ident) for ident in rows)
    assert all(f'ring-{letter}' in rows for letter in 'abcdefghi')
    assert 'ring-gale-final' in rows
    checks = {row['id']: row for row in json.loads((PUBLIC / 'assembly-validation.json').read_text())['parts']}
    assert set(checks) == set(rows)
    for ident, row in rows.items():
        for field, hash_field in [('stepUrl', 'stepSha256'), ('meshUrl', 'meshSha256'), ('previewUrl', 'previewSha256')]:
            path = PUBLIC / row[field].lstrip('/')
            expected = row.get(hash_field)
            if expected is None:
                expected = checks[ident]['copySha256'] if field == 'stepUrl' else original_assets[str(path.relative_to(PUBLIC))]
            assert path.is_file() and digest(path) == expected, (ident, field)
        source = PROJECT / checks[ident]['source']
        assert source.is_file() and digest(source) == checks[ident]['copySha256'], (ident, 'source CAD')
        if ident not in ['p1-trilobe', 'p4-tip-flat']:
            assert row == old[ident], (ident, 'unexpected catalog field change')
    library_steps = list((PROJECT / 'STEP零件库').rglob('*.step'))
    assert len(library_steps) == 31
    for root in [PUBLIC, PROJECT / '陀螺实验室/dist', PROJECT / 'STEP零件库']:
        assert not any(retired.match(path.name) for path in root.rglob('*')), root
    baseline = json.loads((PUBLIC / 'data/research/baseline-properties.json').read_text())
    assert baseline['sourceSha256'] == digest(PUBLIC / 'catalog.json')
    assert {row['id'] for row in baseline['parts']} == set(rows)
    assert json.loads((PUBLIC / 'data/research/batches/index.json').read_text())['batches'] == []
    design = PROJECT / '过程资料/主体与陀尖设计V1/validation'
    bodies = json.loads((design / 'bodies.json').read_text())['parts']
    tips = json.loads((design / 'tips.json').read_text())['parts']
    p1 = next(row for row in bodies if row['id'] == 'p1-trilobe')
    p4 = next(row for row in tips if row['id'] == 'p4-tip-flat')
    assert p1['heightMm'] == 17.1 and p4['heightMm'] == 16
    for row in [p1, p4]:
        assert row['validStep'] and row['solidCount'] == 1 and row['stlWatertight']
        assert row['baselineMissingVolumeMm3'] == 0
        assert all(check['missingVolumeMm3'] == check['addedVolumeMm3'] == 0 for check in row['interfaceChecks'])
        assert row['stepSha256'] == rows[row['id']]['stepSha256']
    assert rows['p4-tip-flat']['tipContact']['flatRadiusMm'] == p4['tipContact']['flatRadiusMm'] == 0.6
    assembly = json.loads((design / 'assembly.json').read_text())
    assert all(check.get('additionalInterferenceMm3', 0) == 0 for check in assembly['checks'])
    result = {'passed': True, 'date': '2026-11-24', 'activeSTEPCount': 31,
              'removedCount': 19, 'remaining29CatalogRowsUnchanged': True,
              'allSourcesModelsMeshesAndThumbnailHashesMatch': True,
              'withdrawnAssetsAbsentFromPublicDistAndMainLibrary': True,
              'currentPropertySnapshotMatchesCatalog': True,
              'P1': {'heightMm': 17.1, 'interfacesIdentical': True, 'stepSha256': p1['stepSha256']},
              'P4': {'heightMm': 16, 'interfacesIdentical': True, 'contactDiameterMm': 1.2,
                     'contactAreaMm2': math.pi * 0.6 ** 2, 'stepSha256': p4['stepSha256']},
              'assemblyAddedInterferenceMm3': 0,
              'baselineNominalSnapInterferenceMm3': assembly['baselineBodyTipInterferenceMm3']}
    (RECORD / '发布一致性验收.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(result, ensure_ascii=False))
