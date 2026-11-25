"""Smoke-check the four newly published bodies through the native assembly path."""
from pathlib import Path
import json
import sys

import numpy as np

OUT = Path(__file__).resolve().parents[1]
APP = OUT.parents[1] / '陀螺实验室'
sys.path.insert(0, str(APP))
from backend.geometry import AssemblyLibrary
from backend.engine import NativeBattle


if __name__ == '__main__':
    properties = json.loads((OUT / 'validation/物性与重心对比.json').read_text())
    library = AssemblyLibrary(APP / 'public')
    checks = []
    for row in properties['parts'][1:]:
        config = {'name': row['code'], 'density': 1.24, 'selections': {
            'body': row['id'], 'ring': 'ring-gale-final', 'cap': 'p3-baseline',
            'tip': 'p4-tip-small-ball', 'lock': 'p5-baseline'}, 'transforms': {}}
        spec = library.assemble(config)
        reference = row['referenceAssembly']
        assert abs(spec.mass * 1000 - reference['massG_uniformPLA']) < 1e-8
        assert np.max(np.abs(spec.com * 1000 - reference['centerOfMassSourceMm'])) < 1e-8
        assert np.isfinite(spec.inertia).all() and np.linalg.eigvalsh(spec.inertia).min() > 0
        simulation = NativeBattle([spec], [{'rpm': 1800, 'tilt': 8, 'direction': 1}],
                                  {'surface': 'flat', 'spinDrag': 0}, gravity=[0, 0, 0],
                                  floor=False, walls=False, adjudicate=False)
        try:
            assert simulation.model.nv == 6 and simulation.model.njnt == 1
            assert np.count_nonzero(simulation.model.body_mass > 0) == 1
            state = simulation.advance(.01)
            assert np.isfinite(simulation.data.qpos).all()
            assert np.isfinite(simulation.data.qvel).all()
            assert np.isfinite(state['energy']) and state['energy'] > 0
            checks.append({'bodyId': row['id'], 'assembledMassG': spec.mass * 1000,
                           'assembledSourceCOMMm': (spec.com * 1000).tolist(),
                           'positiveDefiniteFullInertia': True, 'freeRigidBodies': 1,
                           'degreesOfFreedom': 6, 'allPartsShareOneRigidRotation': True,
                           'finiteStateAfterSeconds': .01})
            print('Native assembly passed', row['id'], flush=True)
        finally:
            simulation.close()
    (OUT / '发布记录/本机装配验收.json').write_text(json.dumps({
        'passed': True, 'checks': checks,
        'scope': 'New asset ingestion, CAD mass/COM/full inertia, one rigid assembly, short native integration. No battle ranking or collision accuracy claim.'
    }, ensure_ascii=False, indent=2) + '\n')
