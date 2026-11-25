"""Compare actual published CAD integrals, without running a battle simulation."""
from pathlib import Path
import json
import math

import numpy as np

OUT = Path(__file__).resolve().parents[1]
PROJECT = OUT.parents[1]
PUBLIC = PROJECT / '陀螺实验室/public'
IDS = ['p1-smooth-low', 'p1-smooth-mid', 'p1-smooth-high', 'p1-smooth-triwave']


def rotation_xyz(angles):
    x, y, z = np.deg2rad(angles)
    cx, cy, cz = np.cos([x, y, z])
    sx, sy, sz = np.sin([x, y, z])
    return np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]]) @ np.array(
        [[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]]) @ np.array(
        [[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])


def reference_assembly(body_id, parts):
    selected = [body_id, 'ring-gale-final', 'p3-baseline', 'p4-tip-small-ball', 'p5-baseline']
    volume, moment = 0., np.zeros(3)
    for ident in selected:
        part = parts[ident]
        transform = part['defaultTransform']
        centre = rotation_xyz(transform['rotation']) @ part['centerOfMass'] + transform['position']
        volume += part['volumeMm3']
        moment += part['volumeMm3'] * centre
    return {'partIds': selected, 'massG_uniformPLA': volume * 1.24 / 1000,
            'centerOfMassSourceMm': (moment / volume).tolist(),
            'centerOfMassAboveUprightTipMm': float(moment[2] / volume + 9),
            'assembledHeightMm': 32.9}


if __name__ == '__main__':
    parts = {part['id']: part for part in json.loads((PUBLIC / 'catalog.json').read_text())['parts']}
    baseline = reference_assembly('p1-baseline', parts)
    rows = []
    for ident in ['p1-baseline', *IDS]:
        part = parts[ident]
        mesh = json.loads((PUBLIC / part['meshUrl'].lstrip('/')).read_text())
        vertices = np.asarray(mesh['positions']).reshape(-1, 3)
        radii = np.linalg.norm(vertices[:, :2], axis=1)
        mask = radii > .01
        fixed_pivot_angle = float(np.rad2deg(np.arctan2(vertices[mask, 2] + 9, radii[mask])).min())
        assembled = reference_assembly(ident, parts)
        rows.append({'id': ident, 'code': part['code'], 'name': part['name'],
                     'volumeMm3': part['volumeMm3'], 'heightMm': part['dimensions'][2],
                     'massG_uniformPLA': part['volumeMm3'] * 1.24 / 1000,
                     'bodyCOMZMm': part['centerOfMass'][2],
                     'bodyCOMShiftVsBaselineMm': part['centerOfMass'][2] - parts['p1-baseline']['centerOfMass'][2],
                     'radialCOMOffsetMm': math.hypot(*part['centerOfMass'][:2]),
                     'bodyIzzKgM2_uniformPLA': part['inertiaZMm5'] * 1.24e-12,
                     'bodyGyrationRadiusMm': math.sqrt(part['inertiaZMm5'] / part['volumeMm3']),
                     'sweptDiameterMm': 2 * part['radiusMm'],
                     'fixedPivotBodyFirstGroundAngleDegrees': fixed_pivot_angle,
                     'referenceAssembly': assembled,
                     'referenceAssemblyCOMShiftVsBaselineMm': assembled['centerOfMassAboveUprightTipMm'] - baseline['centerOfMassAboveUprightTipMm']})
    new = rows[1:]
    volumes = [row['volumeMm3'] for row in new]
    spread = (max(volumes) - min(volumes)) / np.mean(volumes)
    assert all(abs(row['heightMm'] - 17.1) < 1e-6 and row['radialCOMOffsetMm'] < .001 for row in new)
    result = {'units': 'mm unless specified', 'assumedUniformDensityGcm3': 1.24,
              'newVolumeSpreadFraction': float(spread), 'equalVolumeDesign': False,
              'newBodyCOMSpreadMm': max(row['bodyCOMZMm'] for row in new) - min(row['bodyCOMZMm'] for row in new),
              'parts': rows,
              'scope': 'Actual CAD integrals, uniform solid material. Printed mass depends on slicing and infill. No battle ranking is inferred.',
              'fixedPivotAngleMeaning': 'Sampled body-only first-ground-contact geometry when rotated about source [0,0,-9]. Not a predicted toppling angle or a real spherical-tip contact solution.'}
    (OUT / 'validation/物性与重心对比.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    lines = ['| 方案 | 总高 mm | 包络直径 mm | 主体重心 Z mm | 均匀 PLA 质量 g | Izz kg·m² |',
             '|---|---:|---:|---:|---:|---:|']
    lines.extend(f'| {row["code"]} {row["name"].split(" · ")[-1]} | {row["heightMm"]:.2f} | {row["sweptDiameterMm"]:.2f} | {row["bodyCOMZMm"]:.3f} | {row["massG_uniformPLA"]:.3f} | {row["bodyIzzKgM2_uniformPLA"]:.4e} |' for row in rows)
    (OUT / 'validation/物性对比表.md').write_text('\n'.join(lines) + '\n')
    print('\n'.join(lines))
