"""Reproduce the actual UI-default first-collision precision analysis."""
from pathlib import Path
import argparse
import json

from .engine import NativeBattle
from .geometry import AssemblyLibrary
from .energy_audit import EnergyAuditHistory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('experiments/energy-audit/stability-2026-11-26'))
    parser.add_argument('--max-refinement', type=int, default=64)
    parser.add_argument('--body', type=int, choices=(0, 1), nargs='+', default=[0, 1])
    parser.add_argument('--window-ms', type=int, nargs='+', default=[100, 200])
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    library = AssemblyLibrary(root / 'public')
    configs = [{'name': ring, 'density': 1.24, 'selections': {'body': 'p1-baseline', 'ring': ring,
        'cap': 'p3-baseline', 'tip': 'p4-tip-small-ball', 'lock': 'p5-baseline'}} for ring in ('ring-gale-final', 'ring-e')]
    launches = [dict(rpm=4800, direction=1, speed=.24, angle=0, x=-.105, y=0, tilt=2.5, tiltAzimuth=0, nutation=.4),
        dict(rpm=4800, direction=-1, speed=.24, angle=180, x=.105, y=.012, tilt=4, tiltAzimuth=180, nutation=.6)]
    arena = dict(radius=.33, bowlDepth=.025, wallHeight=.12, surface='bowl', friction=.1, collisionFriction=.18,
        torsionalFriction=.00003, rollingFriction=.00001, restitution=.6, spinDrag=.035)
    history = EnergyAuditHistory(); args.output.mkdir(parents=True, exist_ok=True)
    with NativeBattle([library.assemble(config) for config in configs], launches, arena) as engine:
        for _ in range(300):
            history.advance(engine, 1 / 30)
            if history.events and engine.data.time >= history.events[0]['time'] + .2:
                break
        if not history.events:
            raise RuntimeError('Bounded default run did not record a collision.')
        event = history.events[0]['time']
        summary = []
        for body in args.body:
            for window in args.window_ms:
                before = window / 5
                report = history.analyze_converged(engine, body, event, before, window - before, args.max_refinement)
                name = f'default-bowl-first-contact-{chr(65 + body)}-{window}ms-v2.json'
                (args.output / name).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
                row = {'file': name, 'bodyIndex': body, 'windowMs': window,
                    'beforeMs': before, 'afterMs': window - before,
                    'status': report['convergence']['status'], 'levels': [level['refinement'] for level in report['convergence']['levels']],
                    'baselineResidualJ': report['convergence']['baseline']['selected']['residualJ'],
                    'finestResidualJ': report['selected']['residualJ'], 'dominant': report['convergence']['dominant'],
                    'computeSeconds': report['computeSeconds']}
                summary.append(row); print(json.dumps(row, ensure_ascii=True), flush=True)
        (args.output / 'case-summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
