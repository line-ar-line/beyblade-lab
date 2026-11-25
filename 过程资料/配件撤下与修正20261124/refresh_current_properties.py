"""Refresh the evaluation snapshot from the currently published CAD integrals."""
import csv
import datetime
import hashlib
import json
import math
from pathlib import Path
import numpy as np

PROJECT = Path(__file__).resolve().parents[2]
PUBLIC = PROJECT / '陀螺实验室/public'


if __name__ == '__main__':
    source = PUBLIC / 'catalog.json'
    catalog = json.loads(source.read_text())
    rows = []
    density = 1.24
    for part in catalog['parts']:
        volume = part['volumeMm3']
        com = part['centerOfMass']
        tensor = np.asarray(part['inertiaTensorMm5'])
        _, axes = np.linalg.eigh(tensor)
        tilt = math.degrees(math.acos(float(np.clip(np.max(np.abs(axes[2, :])), 0, 1))))
        rows.append({'id': part['id'], 'name': part['name'], 'role': part['role'],
                     'massG_uniformPLA': volume * density / 1000,
                     'heightMm': part['dimensions'][2],
                     'diameterEnvelopeMm': 2 * part['radiusMm'],
                     'comZMm': com[2], 'radialCOMOffsetMm': math.hypot(com[0], com[1]),
                     'radiusOfGyrationZMm': math.sqrt(part['inertiaZMm5'] / volume),
                     'IzzKgM2_uniformPLA': part['inertiaZMm5'] * density * 1e-12,
                     'nearestPrincipalAxisTiltDegrees': tilt, 'volumeMm3': volume})
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    result = {'schemaVersion': 1, 'sourcePath': '陀螺实验室/public/catalog.json',
              'sourceSha256': hashlib.sha256(source.read_bytes()).hexdigest(),
              'sourceModifiedAt': datetime.datetime.fromtimestamp(source.stat().st_mtime, datetime.timezone.utc).isoformat(),
              'copiedAt': now, 'densityGcm3': density,
              'method': 'Current exact STEP adaptive B-rep volume/COM/inertia from catalog; uniform solid PLA at 1.24g/cm3, not measured printed mass.',
              'parts': rows}
    destination = PUBLIC / 'data/research'
    (destination / 'baseline-properties.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    with (destination / 'baseline-properties.csv').open('w', newline='', encoding='utf-8-sig') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f'Updated {len(rows)} current CAD property records.')
