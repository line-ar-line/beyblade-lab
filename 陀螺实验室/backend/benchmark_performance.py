"""Reproducible CPU benchmark of the shipped assemblies, not a physics ranking.

Run from the app directory: python -m backend.benchmark_performance --frames 60.
An optional --engine-file loads a saved engine.py for before/after comparisons.
"""
from __future__ import annotations

import argparse
import cProfile
import importlib.util
import io
import json
from pathlib import Path
import pstats
import statistics
import time

import numpy as np

from .engine import NativeBattle
from .geometry import AssemblyLibrary


ROOT = Path(__file__).resolve().parents[1]


def benchmark(engine_class=NativeBattle, frames=60, time_scale=1, surface='bowl', profile=False, scenario='ui-default'):
    plan = json.loads((ROOT / 'experiments/plans/user-baseline-pilot.json').read_text(encoding='utf-8'))
    library = AssemblyLibrary(ROOT / 'public')
    if scenario == 'ui-default':
        configurations = [{'name': ring, 'density': 1.24,
            'selections': {'body': 'p1-baseline', 'ring': ring, 'cap': 'p3-baseline', 'tip': 'p4-tip-small-ball', 'lock': 'p5-baseline'}}
            for ring in ('ring-gale-final', 'ring-e')]
        launches = [
            dict(rpm=4800, direction=1, speed=.24, angle=0, x=-.105, y=0, tilt=2.5, tiltAzimuth=0, nutation=.4),
            dict(rpm=4800, direction=-1, speed=.24, angle=180, x=.105, y=.012, tilt=4, tiltAzimuth=180, nutation=.6),
        ]
        arena = dict(radius=.33, bowlDepth=.025, wallHeight=.12, surface=surface, friction=.1,
                     collisionFriction=.18, torsionalFriction=.00003, rollingFriction=.00001, restitution=.6, spinDrag=.035)
    else:
        configurations = list(plan['assemblies'].values())
        launches = [dict(plan['launchDefaults'], x=-.105, angle=0), dict(plan['launchDefaults'], x=.105, angle=180)]
        arena = dict(plan['arena'], surface=surface)
    specs = [library.assemble(config) for config in configurations]
    compile_start = time.perf_counter()
    simulation = engine_class(specs, launches, arena)
    compile_seconds = time.perf_counter() - compile_start
    timings = []
    snapshots = []
    states = []
    profiler = cProfile.Profile() if profile else None
    try:
        if profiler:
            profiler.enable()
        for _ in range(frames):
            start = time.perf_counter()
            state = simulation.advance(time_scale / 30)
            timings.append((time.perf_counter() - start) * 1000)
            # Measure separately: the original WebSocket path repeats this work.
            start = time.perf_counter()
            simulation.snapshot()
            snapshots.append((time.perf_counter() - start) * 1000)
            states.append(np.r_[simulation.data.qpos, simulation.data.qvel].tolist())
            if state['result']:
                break
        if profiler:
            profiler.disable()
        report = {
            'scenario': scenario, 'surface': surface,
            'frames': len(timings), 'requestedTimeScale': time_scale,
            'nativeSteps': simulation.steps, 'simulationSeconds': state['time'],
            'compileSeconds': compile_seconds,
            'advanceMedianMs': statistics.median(timings),
            'advanceP95Ms': float(np.percentile(timings, 95)),
            'advanceTotalMs': sum(timings),
            'extraSnapshotMedianMs': statistics.median(snapshots),
            'effectiveComputeRealTimeFactor': state['time'] / (sum(timings) / 1000),
            'collisionGeoms': [len(spec.geoms) for spec in specs],
            'precision': state['stats']['simulationPrecision'],
            'contacts': state['stats']['contacts'], 'collisions': state['collisions'],
            'finalEnergyJ': state['energy'], 'states': states,
        }
        if profiler:
            stream = io.StringIO()
            pstats.Stats(profiler, stream=stream).sort_stats('cumulative').print_stats(30)
            report['profile'] = stream.getvalue()
        return report
    finally:
        simulation.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--frames', type=int, default=60)
    parser.add_argument('--time-scale', type=float, default=1)
    parser.add_argument('--surface', choices=['flat', 'bowl'], default='bowl')
    parser.add_argument('--scenario', choices=['ui-default', 'user-pilot'], default='ui-default')
    parser.add_argument('--engine-file', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--profile', action='store_true')
    args = parser.parse_args()
    engine_class = NativeBattle
    if args.engine_file:
        definition = importlib.util.spec_from_file_location('backend._benchmark_engine', args.engine_file)
        module = importlib.util.module_from_spec(definition)
        definition.loader.exec_module(module)
        engine_class = module.NativeBattle
    report = benchmark(engine_class, args.frames, args.time_scale, args.surface, args.profile, args.scenario)
    if args.output:
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({key: value for key, value in report.items() if key != 'states'}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
