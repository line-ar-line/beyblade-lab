"""Compare exact STEP intersections against the unchanged printed body."""
from pathlib import Path
import json
import cadquery as cq

OUT = Path(__file__).resolve().parents[1]
PROJECT = OUT.parents[1]
PUBLIC = PROJECT / '陀螺实验室/public'
IDS = ['p1-smooth-low', 'p1-smooth-mid', 'p1-smooth-high', 'p1-smooth-triwave']


def placed(shape, transform):
    # Three.js intrinsic XYZ uses Rx @ Ry @ Rz for a column-vector point.
    for axis, angle in reversed(list(zip([(1, 0, 0), (0, 1, 0), (0, 0, 1)], transform['rotation']))):
        if angle:
            shape = shape.rotate((0, 0, 0), axis, angle)
    return shape.translate(transform['position'])


def overlap(first, second):
    value = abs(float(first.intersect(second).Volume()))
    return 0. if value < 1e-6 else value


if __name__ == '__main__':
    parts = {part['id']: part for part in json.loads((PUBLIC / 'catalog.json').read_text())['parts']}
    load = lambda ident: cq.importers.importStep(str(PUBLIC / parts[ident]['stepUrl'].lstrip('/'))).val()
    baseline = load('p1-baseline')
    other_ids = ['p2-baseline', 'ring-gale-final', 'p3-baseline', 'p5-baseline', 'p6-baseline',
                 'p4-baseline', 'p4-tip-flat', 'p4-tip-small-ball', 'p4-tip-wide-ball']
    others = {ident: placed(load(ident), parts[ident]['defaultTransform']) for ident in other_ids}
    references = {ident: overlap(baseline, shape) for ident, shape in others.items()}
    checks = []
    for ident in IDS:
        body = load(ident)
        assert body.isValid() and len(body.Solids()) == 1
        for other, shape in others.items():
            actual = overlap(body, shape)
            difference = actual - references[other]
            assert abs(difference) < 1e-5, (ident, other, actual, references[other])
            checks.append({'bodyId': ident, 'otherId': other, 'intersectionMm3': actual,
                           'baselineIntersectionMm3': references[other], 'addedInterferenceMm3': max(0., difference)})
        print('Assembly interfaces verified', ident, flush=True)
    # Every retained nonhistorical attack ring starts at z=11.8, while the
    # independent audit verifies that all new material is below z=7.4.
    ring_minima = {part['id']: part['bounds'][0][2] + part['defaultTransform']['position'][2]
                   for part in parts.values() if part['role'] == 'ring' and not part['historical']}
    assert min(ring_minima.values()) > 7.4
    result = {'passed': True, 'coordinateConvention': 'Source mm; Three.js XYZ transforms',
              'baselineBodyTipInterferenceMm3': references['p4-baseline'],
              'checks': checks, 'ringLowerZBoundsMm': ring_minima,
              'additionalRingClearanceEvidence': 'All retained current rings start above z7.4; independent STEP audit confirms new bodies equal the printed baseline for z>=7.4.'}
    (OUT / 'validation/assembly.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
