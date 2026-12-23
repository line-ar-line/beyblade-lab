"""Flat-ground solo runs. Rebuild the reference data with python -m backend.spin_trials."""
from __future__ import annotations

import json
import math
from pathlib import Path

from .engine import NativeBattle
from .geometry import AssemblyLibrary


BODIES = ('p1-smooth-high', 'p1-smooth-mid', 'p1-smooth-low', 'p1-smooth-triwave')
TIPS = ('p4-tip-wide-ball', 'p4-tip-small-ball', 'p4-tip-flat')
FIXED = {'ring': 'p2-baseline', 'cap': 'p3-baseline', 'lock': 'p5-baseline'}
DEFAULT_RPM = 4800
LIMIT_SECONDS = 180
SAMPLE_SECONDS = .05
SLIDING_FRICTION = .1


def validate_trial(body: str, tip: str, rpm: int):
    if body not in BODIES or tip not in TIPS:
        raise ValueError('请选择自转测试表内的主体和陀尖。')
    if type(rpm) is not int or not 300 <= rpm <= 12000:
        raise ValueError('初速须为 300–12000 之间的整数，单位为转/分。')


def torsion_length(contact, mass_kg):
    # Common residual loss in metres. Plane-cylinder contact already exerts
    # friction at the rim of the flat tip. Only the point sphere needs a patch.
    residual = .00003
    if contact['profile'] == 'flat':
        return residual
    # Hertz patch under the static weight, assuming an effective modulus of
    # 2 GPa. Mean lever arm for fully sliding Hertz pressure is 3*pi*a/16.
    radius_m = contact['radiusMm'] * .001
    patch = (3 * mass_kg * 9.81 * radius_m / (4 * 2e9)) ** (1 / 3)
    return residual + SLIDING_FRICTION * 3 * math.pi * patch / 16


def sample(time, state):
    # XYZW matches the viewer. Preserve world angular velocity to interpolate
    # the multiple complete turns between adjacent samples.
    w, x, y, z = state['quaternion']
    return [time, round(abs(state['rpm']), 2), round(state['tilt'], 3),
            [round(value, 8) for value in state['position']],
            [round(value, 7) for value in (x, y, z, w)],
            [round(value, 5) for value in state['angularVelocity']]]


def simulate(public_root: Path, body: str, tip: str, rpm: int):
    """Yield short packets for progress, followed by one confirmed result."""
    validate_trial(body, tip, rpm)
    library = AssemblyLibrary(public_root)
    selections = {**FIXED, 'body': body, 'tip': tip}
    spec = library.assemble({'selections': selections, 'density': 1.24})
    torsion = torsion_length(library.parts[tip]['tipContact'], spec.mass)
    arena = dict(surface='flat', friction=SLIDING_FRICTION, spinDrag=.03,
                 rollingFriction=.00001, torsionalFriction=torsion)
    launch = dict(rpm=rpm, tilt=0, nutation=0, speed=0, x=0, y=0, heightMm=0)
    with NativeBattle([spec], [launch], arena, unbounded_plane=True,
                      walls=False, adjudicate=False) as engine:
        initial = engine.snapshot()
        frames = [sample(0, initial['bodies'][0])]
        first_tilt = None
        slow_since = None
        duration = None
        for index in range(1, int(LIMIT_SECONDS / SAMPLE_SECONDS) + 1):
            snapshot = engine.advance(SAMPLE_SECONDS)
            state = snapshot['bodies'][0]
            time = round(snapshot['time'], 4)
            if time < index * SAMPLE_SECONDS - .001 or not math.isfinite(state['totalRpm']):
                raise RuntimeError('物理求解中断，请重新运行本组。')
            if state['tilt'] >= 15 and first_tilt is None:
                first_tilt = time
            # A tipped top may still be rolling fast. Require the entire angular
            # speed to stay below 30 rpm for 1 s, then date the stop to onset.
            if state['totalRpm'] < 30:
                if slow_since is None:
                    slow_since = time
                elif time - slow_since >= .9999:
                    duration = slow_since
                    break
            else:
                slow_since = None
            if index % 2 == 0 or state['tilt'] > 2 or slow_since is not None:
                frames.append(sample(time, state))
            if index % 20 == 0:
                yield {'type': 'frames', 'frames': frames}
                frames = []
        if frames:
            yield {'type': 'frames', 'frames': frames}
        yield {'type': 'done', 'body': body, 'tip': tip, 'rpm': rpm,
               'duration': duration, 'limit': LIMIT_SECONDS,
               'firstTilt': first_tilt if duration is None or (first_tilt is not None and first_tilt <= duration) else None,
               'massG': round(spec.mass * 1000, 4),
               'centerMm': round(float(spec.com[2] - min(spec.support_vertices[:, 2])) * 1000, 4),
               'inertiaGmm2': round(float(spec.inertia[2, 2]) * 1e9, 3),
               'torsionMm': round(torsion * 1000, 6),
               'engine': initial['stats']['engine']}


def reference_run(pair):
    body, tip = pair
    root = Path(__file__).resolve().parents[1] / 'public'
    frames = []
    for packet in simulate(root, body, tip, DEFAULT_RPM):
        if packet['type'] == 'frames':
            frames.extend(packet['frames'])
        else:
            end = packet['duration'] or LIMIT_SECONDS
            print(body, tip, packet['firstTilt'], packet['duration'], flush=True)
            return {**packet, 'frames': [frame for frame in frames if frame[0] <= end]}


if __name__ == '__main__':
    from concurrent.futures import ProcessPoolExecutor
    from itertools import product

    public = Path(__file__).resolve().parents[1] / 'public'
    parts = json.loads((public / 'catalog.json').read_bytes())['parts']
    with ProcessPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(reference_run, product(BODIES, TIPS)))
    part_ids = {*BODIES, *TIPS, *FIXED.values()}
    data = {'parts': [part for part in parts if part['id'] in part_ids], 'results': results}
    output = public / 'data' / 'spin-4800.json'
    output.write_text(json.dumps(data, allow_nan=False, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
