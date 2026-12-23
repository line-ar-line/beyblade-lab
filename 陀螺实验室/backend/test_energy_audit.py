from __future__ import annotations

import asyncio
import copy
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import unittest
import tempfile
import threading
from unittest.mock import patch

import mujoco
import numpy as np
from aiohttp.test_utils import TestClient, TestServer

from .engine import NativeBattle
from .energy_audit import EnergyAuditHistory, contact_power, augmented_rk4_step, compare_levels, AuditCancelled, AuditControl, AuditBudgetExceeded, KEYS, Collector, PrecisionAccumulator, build_report, level_envelope, dominant_from_envelope
from .server import Session, create_app
from .test_physics import arena, launch, sphere, top, make_library_fixture
from .test_internal_ring_contact import synthetic_library, fixture_config
from .geometry import AssemblyLibrary


class ContactPowerTests(unittest.TestCase):
    def test_ground_normal_sliding_and_contact_torques_match_generalized_power(self):
        with NativeBattle([sphere()], [launch(rpm=0)], arena(surface='flat'), walls=False) as engine:
            engine.data.qpos[2] = .0049
            engine.data.qvel[:] = [.4, 0, -.1, 5, 0, 30]
            mujoco.mj_forward(engine.model, engine.data)
            powers, pairs, touching, mismatch = contact_power(engine)
            self.assertTrue(touching[0, 0])
            self.assertLess(powers[0, 1], 0)  # compression normal work
            self.assertLess(powers[0, 2], 0)  # sliding
            self.assertLess(powers[0, 3], 0)  # torsional couple
            self.assertLess(powers[0, 4], 0)  # rolling couple
            self.assertLess(mismatch, 1e-10)
            self.assertEqual(pairs, {})
            engine.data.qvel[2] = .1
            mujoco.mj_forward(engine.model, engine.data)
            release = contact_power(engine)[0]
            self.assertGreater(release[0, 1], 0)  # net normal power is not heat

    def test_pair_work_retains_transfer_and_relative_friction(self):
        with NativeBattle([sphere(), sphere()], [launch(x=-.0049, rpm=0), launch(x=.0049, rpm=0)],
                          arena(), floor=False, walls=False, gravity=[0, 0, 0], adjudicate=False) as engine:
            engine.data.qvel[:] = [.2, .1, 0, 0, 0, 20, -.1, -.1, 0, 0, 0, -20]
            mujoco.mj_forward(engine.model, engine.data)
            powers, pairs, touching, mismatch = contact_power(engine)
            self.assertIn((0, 1), pairs)
            self.assertTrue(touching[:, 2].all())
            self.assertLess(pairs[(0, 1)][:, 1:].sum(), 0)
            self.assertAlmostEqual(pairs[(0, 1)].sum(), powers[:, 9:].sum(), places=12)
            self.assertLess(mismatch, 1e-10)


class ReplayTests(unittest.TestCase):
    def create_engine(self):
        return NativeBattle([top('A'), top('B')],
            [launch(x=-.04, speed=.6), launch(x=.04, speed=.6, angle=180, direction=-1)], arena(spinDrag=.035), walls=False)

    def test_history_and_audit_preserve_live_state_and_original_preview_batching(self):
        with self.create_engine() as engine:
            history = EnergyAuditHistory()
            for _ in range(9):
                history.advance(engine, 1 / 30)
            qpos = engine.data.qpos.copy(); qvel = engine.data.qvel.copy()
            before = engine.snapshot(); budget = engine._budget
            report = history.analyze(engine, 0, before_ms=20, after_ms=80)
            np.testing.assert_array_equal(engine.data.qpos, qpos)
            np.testing.assert_array_equal(engine.data.qvel, qvel)
            self.assertEqual(engine._budget, budget)
            self.assertEqual(engine.snapshot(), before)
            self.assertIsNone(mujoco.get_mjcb_sensor())
            self.assertTrue(report['reliability']['trajectoryMatched'])
            self.assertEqual(report['sampling']['preset'], 'preview')
            self.assertTrue(report['sampling']['originalBatchingPreserved'])
            self.assertLess(report['reliability']['maximumConstraintPowerMismatchW'], 1e-8)
            self.assertEqual(len(report['bodies']), 2)
            selected = report['selected']
            self.assertAlmostEqual(selected['delta']['totalJ'], selected['totalWorkJ'] + selected['residualJ'], places=12)
            self.assertFalse(report['reliability']['physicalStepConvergence'])
            json.dumps(report, allow_nan=False)

    def test_external_sensor_owner_is_never_overwritten(self):
        with self.create_engine() as engine:
            history = EnergyAuditHistory(); history.advance(engine, .02)
            external = lambda *_: None
            mujoco.set_mjcb_sensor(external)
            try:
                with self.assertRaisesRegex(RuntimeError, '外部'):
                    history.analyze(engine, 0, event_time=.01)
                self.assertIs(mujoco.get_mjcb_sensor(), external)
            finally:
                mujoco.set_mjcb_sensor(None)

    def test_sensor_is_released_when_replay_raises(self):
        with self.create_engine() as engine:
            history = EnergyAuditHistory(); history.advance(engine, .02)
            with patch('backend.energy_audit.Collector.end_batch', side_effect=RuntimeError('audit-only failure')):
                with self.assertRaisesRegex(RuntimeError, 'audit-only failure'):
                    history.analyze(engine, 0, event_time=.01)
            self.assertIsNone(mujoco.get_mjcb_sensor())
            self.assertGreater(history.advance(engine, .01)['time'], .02)

    def test_history_is_bounded_and_stale_event_rejected(self):
        with self.create_engine() as engine:
            history = EnergyAuditHistory()
            for _ in range(185):
                history.advance(engine, .0005)
            self.assertEqual(len(history.records), 180)
            self.assertGreater(history.availability(engine)['retainedStartTime'], 0)
            with self.assertRaises(ValueError):
                history.analyze(engine, 0, event_time=0)

    def test_two_sessions_can_repeat_audits_without_callback_cross_contamination(self):
        with self.create_engine() as first, self.create_engine() as second:
            histories = [EnergyAuditHistory(), EnergyAuditHistory()]
            for history, engine in zip(histories, (first, second)):
                history.advance(engine, .05)
            with ThreadPoolExecutor(max_workers=2) as pool:
                for _ in range(2):
                    futures = [pool.submit(history.analyze, engine, 0, .02, 10, 20) for history, engine in zip(histories, (first, second))]
                    for future in futures:
                        self.assertTrue(future.result()['reliability']['trajectoryMatched'])
            self.assertIsNone(mujoco.get_mjcb_sensor())
            self.assertAlmostEqual(first.data.time, .05, places=9)
            self.assertAlmostEqual(second.data.time, .05, places=9)

    def test_audit_keeps_live_internal_ring_filter_callback_owned(self):
        with tempfile.TemporaryDirectory() as directory:
            root = synthetic_library(directory)
            library = AssemblyLibrary(root, collision_options={'method': 'cad-loft', 'quality': 'study', 'maxPieces': 128, 'roles': ['ring']})
            specs = [library.assemble(fixture_config(part)) for part in ('fixture-ring-a', 'fixture-ring-b')]
            with NativeBattle(specs, [launch(x=-.1, rpm=6000), launch(x=.1, rpm=6000)], arena(),
                floor=False, walls=False, gravity=[0, 0, 0], adjudicate=False,
                precision={'preset': 'study'}, internal_ring_contact_filter={'enabled': True}) as engine:
                history = EnergyAuditHistory(); history.advance(engine, .002)
                owner = mujoco.get_mjcb_control()
                report = history.analyze(engine, 0, .001, 0, 1)
                self.assertTrue(report['reliability']['trajectoryMatched'])
                self.assertIs(mujoco.get_mjcb_control(), owner)
                self.assertTrue(engine._internal_ring_filter.active())
                self.assertIsNone(mujoco.get_mjcb_sensor())


class PrecisionTests(unittest.TestCase):
    def test_stage_matched_rk4_equals_native_pose_velocity_and_final_stage_warmstart(self):
        for floor in (False, True):
            rigid = top(); rigid.com = np.array([.003, -.002, .018])
            rigid.inertia = np.array([[4.5e-6, .3e-6, .2e-6], [.3e-6, 5e-6, -.15e-6], [.2e-6, -.15e-6, 8e-6]])
            kwargs = dict(floor=floor, walls=False)
            with NativeBattle([rigid], [launch(tilt=13, nutation=3, speed=.4)], arena(spinDrag=.035), **kwargs) as native, NativeBattle([rigid], [launch(tilt=13, nutation=3, speed=.4)], arena(spinDrag=.035), **kwargs) as augmented:
                for _ in range(180):
                    dt = 1 / 12000
                    native.model.opt.timestep = augmented.model.opt.timestep = dt
                    mujoco.mj_step(native.model, native.data)
                    result = augmented_rk4_step(augmented, dt)
                    np.testing.assert_array_equal(native.data.qpos, augmented.data.qpos)
                    np.testing.assert_array_equal(native.data.qvel, augmented.data.qvel)
                    np.testing.assert_array_equal(native.data.qacc_warmstart, augmented.data.qacc_warmstart)
                    self.assertLess(result['maximumMismatch'], 1e-8)

    def test_three_independent_levels_share_initial_state_and_window_without_live_change(self):
        with NativeBattle([top()], [launch()], arena(spinDrag=.035), floor=False, walls=False, gravity=[0, 0, 0]) as engine:
            history = EnergyAuditHistory()
            for _ in range(3):
                history.advance(engine, .02)
            original = engine.snapshot(); qpos = engine.data.qpos.copy(); qvel = engine.data.qvel.copy()
            report = history.analyze_converged(engine, 0, .02, 10, 20, max_refinement=4)
            self.assertEqual(report['version'], 2)
            convergence = report['convergence']
            self.assertEqual(convergence['status'], 'passed')
            self.assertEqual([level['refinement'] for level in convergence['levels']], [1, 2, 4])
            self.assertTrue(report['reliability']['physicalStepConvergence'])
            self.assertIsNone(report['reliability']['quadratureSensitivityJ'])
            self.assertEqual(convergence['dominant']['key'], 'air')
            self.assertEqual(report['selected'], convergence['levels'][-1]['selected'])
            self.assertEqual(convergence['levels'][0]['maximumStateDifferenceFromOriginal'], 0)
            for level in convergence['levels']:
                self.assertEqual(level['selected']['initial'], convergence['levels'][0]['selected']['initial'])
            np.testing.assert_array_equal(engine.data.qpos, qpos); np.testing.assert_array_equal(engine.data.qvel, qvel)
            self.assertEqual(engine.snapshot(), original)
            # Equal-and-opposite changes to two work channels cannot hide in a
            # total-work/energy check: per-channel comparison must reject them.
            changed = copy.deepcopy(convergence['levels'][-1])
            changed['bodies'][0]['workJ']['groundSliding'] += .001
            changed['bodies'][0]['workJ']['opponentSliding'] -= .001
            comparison = compare_levels(convergence['levels'][-2], changed)
            self.assertFalse(comparison['passed'])
            self.assertTrue(any(not row['passed'] for row in comparison['channels']))

    def test_cancelled_precision_job_never_mutates_live_state(self):
        with NativeBattle([top()], [launch()], arena(), walls=False) as engine:
            history = EnergyAuditHistory(); history.advance(engine, .02)
            before = engine.snapshot(); cancel = threading.Event(); cancel.set()
            with self.assertRaises(AuditCancelled):
                history.analyze_converged(engine, 0, .01, 0, 10, cancel=cancel)
            self.assertEqual(engine.snapshot(), before)
            self.assertIsNone(mujoco.get_mjcb_sensor())

    def test_mid_refinement_cancel_cleans_up_and_progress_reports_real_levels(self):
        with NativeBattle([top()], [launch()], arena(spinDrag=.035), floor=False, walls=False) as engine:
            history = EnergyAuditHistory(); history.advance(engine, .04)
            before = engine.snapshot(); cancel = threading.Event(); updates = []
            def progress(value):
                updates.append(value)
                if value['phase'] == 'refinement' and value['refinement'] == 2:
                    cancel.set()
            with self.assertRaises(AuditCancelled):
                history.analyze_converged(engine, 0, .01, 0, 20, cancel=cancel, progress=progress)
            self.assertTrue(any(value['phase'] == 'baseline' for value in updates))
            self.assertTrue(any(value['refinement'] == 2 for value in updates))
            self.assertEqual(engine.snapshot(), before)
            self.assertIsNone(mujoco.get_mjcb_sensor())

    def test_budget_has_an_absolute_wall_clock_deadline(self):
        control = AuditControl(budget_seconds=10)
        with patch('backend.energy_audit.time.perf_counter', return_value=control.started + 10.01):
            with self.assertRaises(AuditBudgetExceeded):
                control.check()


class EnvelopeTests(unittest.TestCase):
    def levels(self, air=(-.01, -.01, -.01), normal_a=(-.02, -.02, -.02), normal_b=(.019, .019, .019)):
        """Two bodies exchange signed normal work and each dissipates air work."""
        levels = []
        for index, refinement in enumerate((8, 16, 32)):
            bodies = []
            for body_index in (0, 1):
                work = dict.fromkeys(KEYS, 0.)
                work['air'] = air[index] if body_index == 0 else -.005
                work['opponentNormal'] = normal_a[index] if body_index == 0 else normal_b[index]
                delta = sum(work.values())
                bodies.append({'bodyIndex': body_index, 'name': str(body_index), 'workJ': work,
                    'delta': {'rotationJ': delta, 'translationJ': 0., 'potentialJ': 0., 'totalJ': delta},
                    'totalWorkJ': delta, 'residualJ': 0.})
            pair = normal_a[index] + normal_b[index]
            levels.append({'refinement': refinement, 'selected': bodies[0], 'bodies': bodies,
                'pairContacts': [{'bodyIndices': [0, 1], 'workOnBodiesJ': [normal_a[index], normal_b[index]],
                    'normalNetWorkJ': pair, 'frictionNetWorkJ': 0., 'totalNetWorkJ': pair}],
                'maximumConstraintPowerMismatchW': 0.})
        return levels

    def test_nonmonotonic_bounded_three_level_sequence_can_pass(self):
        levels = self.levels(air=(-.010001, -.009999, -.0100005))
        evidence = level_envelope(levels)
        self.assertTrue(evidence['passed'])
        self.assertEqual(evidence['refinements'], [8, 16, 32])
        self.assertEqual(len(evidence['channels']) + len(evidence['energyComponents']) + len(evidence['pairs']), 39)

    def test_last_pair_accidentally_close_does_not_hide_three_level_span(self):
        levels = self.levels(air=(-.01, -.009, -.00900001))
        self.assertTrue(compare_levels(levels[-2], levels[-1])['passed'])
        self.assertFalse(level_envelope(levels)['passed'])

    def test_tolerance_boundary_is_not_silently_relaxed(self):
        tolerance = 1e-6 + .02 * .01
        inside = self.levels(air=(-.01, -.01 + tolerance * .9999, -.01))
        outside = self.levels(air=(-.01, -.01 + tolerance * 1.0001, -.01))
        self.assertTrue(level_envelope(inside)['passed'])
        self.assertFalse(level_envelope(outside)['passed'])

    def test_sign_peer_and_pair_cancellation_are_checked(self):
        sign = level_envelope(self.levels(air=(-2e-6, 2e-6, -2e-6)))
        self.assertFalse(sign['passed'])
        self.assertFalse(next(row for row in sign['channels'] if row['bodyIndex'] == 0 and row['key'] == 'air')['signStable'])
        peer = self.levels(normal_b=(.019, .021, .019))
        self.assertFalse(level_envelope(peer)['passed'])
        # Each large one-body work remains within its 2% tolerance, but the
        # small pair-net work must meet its own tolerance after cancellation.
        pair = level_envelope(self.levels(normal_b=(.019, .01903, .019)))
        self.assertTrue(all(row['passed'] for row in pair['channels']))
        self.assertFalse(all(row['passed'] for row in pair['pairs']))
        self.assertFalse(pair['passed'])

    def test_any_of_three_levels_with_bad_residual_or_power_blocks_pass(self):
        levels = self.levels(); levels[0]['bodies'][1]['residualJ'] = .001
        self.assertFalse(level_envelope(levels)['residualsPassed'])
        levels = self.levels(); levels[1]['maximumConstraintPowerMismatchW'] = 2e-6
        self.assertFalse(level_envelope(levels)['constraintPowerPassed'])

    def test_three_level_leader_changes_or_overlapping_ranges_are_undetermined(self):
        levels = self.levels(air=(-.02001, -.01999, -.020005))
        stability = level_envelope(levels)
        self.assertTrue(stability['passed'])
        self.assertEqual(dominant_from_envelope(levels, stability, 0)['status'], 'undetermined')
        levels = self.levels(air=(-.02010, -.02011, -.02013),
            normal_a=(-.02009, -.02010, -.02012), normal_b=(.01909, .01910, .01912))
        stability = level_envelope(levels)
        self.assertTrue(stability['passed'])
        dominant = dominant_from_envelope(levels, stability, 0)
        self.assertEqual(dominant['status'], 'undetermined')
        self.assertLess(dominant['marginJ'], 0)

    def test_streaming_matches_full_interval_work_energy_pairs_and_stays_bounded(self):
        with NativeBattle([sphere(), sphere()], [launch(x=-.0049, rpm=0), launch(x=.0049, rpm=0)],
            arena(), floor=False, walls=False, gravity=[0, 0, 0], adjudicate=False) as engine:
            engine.data.qvel[:] = [.2, .1, 0, 0, 0, 20, -.1, -.1, 0, 0, 0, -20]
            full = Collector(engine, 0, 1); streaming = PrecisionAccumulator()
            for _ in range(24):
                interval = augmented_rk4_step(engine, 1 / 12000)
                full.intervals.append(interval); full.native_samples += 4
                full.maximum_mismatch = max(full.maximum_mismatch, interval['maximumMismatch'])
                streaming.add(interval)
            expected = build_report(engine, full, 0, 0, 0, 1)
            actual = build_report(engine, streaming, 0, 0, 0, 1)
            self.assertEqual(actual['selected'], expected['selected'])
            self.assertEqual(actual['bodies'], expected['bodies'])
            self.assertEqual(actual['pairContacts'], expected['pairContacts'])
            self.assertEqual(actual['window'], expected['window'])
            self.assertEqual(len(streaming.intervals), 1)
            self.assertEqual(streaming.native_intervals, 24)
            # A long stationary interval stream has constant storage too.
            zero = copy.deepcopy(full.intervals[-1])
            zero['work'][:] = 0; zero['left'][:] = 0; zero['right'][:] = 0; zero['pairs'] = {}
            for index in range(5000):
                zero['start'] = index; zero['end'] = index + 1
                streaming.add(zero)
            self.assertEqual(len(streaming.intervals), 1)
            self.assertEqual(streaming.native_intervals, 5024)


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    class Socket:
        closed = False

        def __init__(self):
            self.messages = []

        async def send_str(self, value):
            self.messages.append(json.loads(value))

    async def test_audit_error_is_independent_from_live_error(self):
        socket = self.Socket(); session = Session(socket, Path('.'))
        session.running = True
        await session.command({'command': 'energy-audit', 'auditId': 'a', 'bodyIndex': 0})
        self.assertEqual(socket.messages[-1]['type'], 'energy-audit-error')
        self.assertEqual(socket.messages[-1]['auditId'], 'a')
        self.assertTrue(session.running)
        self.assertFalse(session.failed)

    async def test_audit_success_keeps_request_identity_and_does_not_resume(self):
        socket = self.Socket(); session = Session(socket, Path('.'))
        session.request_id = 27; session.engine = object()
        with patch.object(session.audit_history, 'analyze', return_value={'version': 1}):
            await session.command({'command': 'energy-audit', 'auditId': 'audit-1', 'bodyIndex': 0, 'accuracy': 'quick'})
            await session.audit_task
        self.assertEqual(socket.messages[-1], {'type': 'energy-audit', 'requestId': 27, 'auditId': 'audit-1', 'report': {'version': 1}})
        self.assertFalse(session.running)

    async def test_background_audit_accepts_cancel_and_waits_for_native_cleanup(self):
        socket = self.Socket(); session = Session(socket, Path('.'))
        with NativeBattle([top()], [launch()], arena(), walls=False) as engine:
            session.engine = engine
            session.audit_history.advance(engine, .02)
            entered = threading.Event(); exited = threading.Event()
            def cancellable(*args):
                cancel, progress = args[-2:]
                entered.set()
                progress({'phase': 'baseline', 'refinement': 1, 'completedLevels': 0, 'totalLevels': 5, 'elapsedSeconds': 0., 'message': 'test'})
                cancel.wait(2)
                exited.set()
                raise AuditCancelled('cancelled')
            with patch.object(session.audit_history, 'analyze_converged', side_effect=cancellable):
                await session.command({'command': 'energy-audit', 'auditId': 'cancel-me', 'bodyIndex': 0})
                self.assertIsNotNone(session.audit_task)
                await asyncio.to_thread(entered.wait, 1)
                await session.command({'command': 'energy-audit-cancel', 'auditId': 'cancel-me'})
            self.assertTrue(exited.is_set())
            self.assertIsNone(session.audit_task)
            self.assertEqual(socket.messages[-1]['type'], 'energy-audit-error')
            self.assertTrue(socket.messages[-1]['cancelled'])
            self.assertFalse(session.failed)
            self.assertFalse(session.running)

    async def test_real_websocket_history_analysis_and_continue_afterwards(self):
        with tempfile.TemporaryDirectory() as directory:
            config = make_library_fixture(Path(directory))
            async with TestClient(TestServer(create_app(Path(directory)))) as client:
                ws = await client.ws_connect('/ws')
                await ws.send_json({'command': 'reset', 'requestId': 31, 'assemblies': [config], 'launches': [launch()], 'arena': arena()})
                ready = await ws.receive_json(timeout=10)
                self.assertFalse(ready['energyAudit']['available'])
                for _ in range(2):
                    await ws.send_json({'command': 'step', 'seconds': .05})
                    frame = await ws.receive_json(timeout=10)
                self.assertTrue(frame['energyAudit']['available'])
                await ws.send_json({'command': 'energy-audit', 'auditId': 'real-wire', 'bodyIndex': 0, 'eventTimeSec': .04, 'beforeMs': 10, 'afterMs': 20})
                while True:
                    reply = await ws.receive_json(timeout=10)
                    if reply['type'] != 'energy-audit-progress':
                        break
                self.assertEqual(reply['type'], 'energy-audit', reply)
                self.assertEqual(reply['requestId'], 31)
                self.assertTrue(reply['report']['reliability']['trajectoryMatched'])
                await ws.send_json({'command': 'step', 'seconds': .01})
                continued = await ws.receive_json(timeout=10)
                self.assertEqual(continued['type'], 'frame')
                self.assertGreater(continued['time'], frame['time'])
                await ws.close()


if __name__ == '__main__':
    unittest.main()
