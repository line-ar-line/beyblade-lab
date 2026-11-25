"""Opt-in conservative rejection of confirmed interior CAD-loft ring contacts.

The oracle uses the actual native mesh_graph hull and matching RK solver pose.
Unknown contacts are retained. This deletes candidates; it does not generate
missing union-exterior contacts or establish calibrated contact compliance.
"""
from __future__ import annotations

from contextlib import contextmanager
import copy
import hashlib
import json
from pathlib import Path
import threading
import weakref

import mujoco
from dataclasses import dataclass
import math

import numpy as np
from scipy.spatial import ConvexHull


@dataclass(frozen=True)
class Policy:
    strict_inside_tolerance_mm: float = 1e-6
    own_plane_residual_tolerance_mm: float = .002
    own_normal_support_gap_tolerance_mm: float = .01
    maximum_face_normal_alignment_degrees: float = 1.


class NativeUnionContactOracle:
    def __init__(self, hulls, policy=None):
        self.hulls = hulls
        self.policy = policy or Policy()
        self.cosine = math.cos(math.radians(self.policy.maximum_face_normal_alignment_degrees))
        self.same_body = {g: [j for j, other in hulls.items() if j != g and other['body'] == row['body']]
                          for g, row in hulls.items()}

    def _side(self, geom, world_witness, world_outward, xpos, xmat, offset_m):
        if geom not in self.hulls or not self.same_body[geom]:
            return False, {'status': 'unknown-not-compound-ring', 'geom': int(geom)}
        row = self.hulls[geom]; body = row['body']
        R = np.asarray(xmat[body], float).reshape(3, 3)
        p = (np.asarray(world_witness)-xpos[body]) @ R*1000
        n = np.asarray(world_outward) @ R
        normal_length = float(np.linalg.norm(n))
        if not np.isfinite(p).all() or not np.isfinite(n).all() or abs(normal_length-1) > 1e-5:
            return False, {'status': 'unknown-invalid-witness-or-normal', 'geom': int(geom)}
        n = n/normal_length
        eq = row['equations']; signed = eq[:, :3] @ p+eq[:, 3]
        near = np.abs(signed) <= self.policy.own_plane_residual_tolerance_mm
        dots = eq[:, :3] @ n
        best = int(np.argmax(np.where(near, dots, -np.inf))) if near.any() else int(np.argmax(dots))
        alignment = math.degrees(math.acos(float(np.clip(dots[best], -1, 1))))
        residual = float(signed[best]); own_residual = float(signed.max())
        support_gap = float(np.max(row['vertices'] @ n)-p @ n)
        probe = p+n*(float(offset_m)*1000)
        own_probe = float(np.max(eq[:, :3] @ probe+eq[:, 3]))
        details = {'geom': int(geom), 'body': int(body), 'piece': row.get('piece'),
                   'localWitnessMm': p.tolist(), 'localOutwardNormal': n.tolist(),
                   'offsetMm': float(offset_m)*1000, 'ownPlaneResidualMm': residual,
                   'ownMaximumSignedPlaneMm': own_residual, 'ownNormalSupportGapMm': support_gap,
                   'facetNormalAlignmentDegrees': alignment, 'selectedFacetNormal': eq[best, :3].tolist(),
                   'ownProbeMaximumSignedPlaneMm': own_probe,
                   'strictInsideToleranceMm': self.policy.strict_inside_tolerance_mm}
        # An edge/vertex blend without an aligned, nearby actual supporting
        # plane is deliberately left unknown. This rejects no constraints.
        if (not near[best] or dots[best] < self.cosine
                or abs(own_residual) > self.policy.own_plane_residual_tolerance_mm
                or abs(support_gap) > self.policy.own_normal_support_gap_tolerance_mm):
            return False, {**details, 'status': 'unknown-witness-or-feature-alignment'}
        # Never declare burial while a short probe has not exited its own hull.
        if own_probe <= self.policy.strict_inside_tolerance_mm:
            return False, {**details, 'status': 'unknown-probe-did-not-exit-own-hull'}
        projected = p-residual*eq[best, :3]
        if np.max(eq[:, :3] @ projected+eq[:, 3]) > self.policy.own_plane_residual_tolerance_mm:
            return False, {**details, 'status': 'unknown-projection-outside-own-facet'}
        covering = []
        tol = self.policy.strict_inside_tolerance_mm
        for other in self.same_body[geom]:
            candidate = self.hulls[other]
            if np.any(probe <= candidate['minimum']+tol) or np.any(probe >= candidate['maximum']-tol):
                continue
            ceq = candidate['equations']
            maximum = float(np.max(ceq[:, :3] @ probe+ceq[:, 3]))
            if maximum < -tol:
                covering.append({'geom': int(other), 'maximumSignedPlaneMm': maximum,
                                 'piece': candidate.get('piece')})
        return bool(covering), {**details, 'status': 'confirmed-local-interior' if covering else 'no-interior-evidence',
                               'covering': covering}

    def classify(self, geom1, geom2, pos, normal, dist, xpos, xmat, offset_m=1e-6):
        """Return (geom1_internal, geom2_internal, details) for ONE probe offset.

        pos in world m; n is geom1->geom2; dist is the native signed gap in m.
        xpos/xmat must be the full data.xpos/xmat from the SAME solver stage.
        Unknown cases return False and retain their constraint.
        """
        pos = np.asarray(pos, float); n = np.asarray(normal, float)
        a, da = self._side(int(geom1), pos-.5*float(dist)*n, n, xpos, xmat, offset_m)
        b, db = self._side(int(geom2), pos+.5*float(dist)*n, -n, xpos, xmat, offset_m)
        return a, b, {'geom1': da, 'geom2': db, 'offsetM': float(offset_m)}


def prepare(s, policy=None):
    """Build a verified same-source ring union from actual native hulls."""
    m, d = s.model, s.data
    approved = {}
    for top, spec in enumerate(s.specs):
        rings = [row for row in spec.collision_info if row.get('role') == 'ring']
        if (len(rings) != 1 or rings[0].get('method') != 'cad-loft'
                or str(rings[0].get('partId', '')).startswith('custom-')
                or (rings[0].get('sourceCadValidation') or {}).get('allPassed') is not True
                or not rings[0].get('geometryHash') or not rings[0].get('sourceHash')):
            raise ValueError('internalRingContactFilter 仅支持具有已验证 CAD-loft 同源描述的外环；请使用 cad-loft，不能静默回退。')
        pieces = [geom for geom in spec.geoms if geom.get('name') == 'ring']
        if (len(pieces) < 2 or len(pieces) != rings[0].get('pieces')
                or any(geom.get('type') != 'mesh' or geom.get('sourcePartId') != rings[0]['partId']
                       or not isinstance(geom.get('convexPiece'), int) for geom in pieces)):
            raise ValueError('internalRingContactFilter 缺少完整的同源 ring 凸块映射。')
        approved[s.body_ids[top]] = rings[0]['partId']
    hulls = {}
    for geom, role in s._geom_roles.items():
        if role != 'ring':
            continue
        mesh = int(m.geom_dataid[geom]); body = int(m.geom_bodyid[geom])
        graph = int(m.mesh_graphadr[mesh])
        if graph < 0:
            raise ValueError('internalRingContactFilter 需要实际 native mesh_graph 凸壳描述。')
        count = int(m.mesh_graph[graph])
        ids = np.asarray(m.mesh_graph[graph+2+count:graph+2+2*count], int)
        first, raw_count = int(m.mesh_vertadr[mesh]), int(m.mesh_vertnum[mesh])
        raw = np.asarray(m.mesh_vert[first:first+raw_count], float)
        world = raw[ids] @ d.geom_xmat[geom].reshape(3, 3).T+d.geom_xpos[geom]
        vertices = (world-d.xpos[body]) @ d.xmat[body].reshape(3, 3)*1000
        equations = ConvexHull(vertices).equations
        hulls[geom] = {'body': body, 'partId': approved[body], 'vertices': vertices, 'equations': equations,
                       'minimum': vertices.min(axis=0), 'maximum': vertices.max(axis=0)}
    return NativeUnionContactOracle(hulls, policy)


PROBE_DISTANCE_M = 1e-6
POLICY = {
    'version': 'conservative-native-ring-union-interior-v1',
    'witnesses': 'geom1=pos-dist*n/2,outward=n;geom2=pos+dist*n/2,outward=-n',
    'decision': 'ring-ring top-top only: reject if either verified side is confirmed locally interior; retain unknown',
    'normalAndGap': 'same current RK solver xpos/xmat, native pos/frame/dist',
    'probeDistanceM': PROBE_DISTANCE_M,
}
POLICY.update(vars(Policy()))
POLICY_HASH = hashlib.sha256(json.dumps(POLICY, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
IMPLEMENTATION_HASH = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def parse_request(value):
    if value is None:
        return False
    if not isinstance(value, dict) or set(value) - {'enabled', 'probeDistanceM'}:
        raise ValueError('internalRingContactFilter 必须包含 enabled 布尔值和固定的 probeDistanceM。')
    enabled = value.get('enabled', False)
    probe = value.get('probeDistanceM', PROBE_DISTANCE_M)
    if not isinstance(enabled, bool) or isinstance(probe, bool) or not isinstance(probe, (int, float)) or probe != PROBE_DISTANCE_M:
        raise ValueError('internalRingContactFilter.enabled 必须为布尔值，probeDistanceM 固定为 0.000001。')
    return enabled


_registry_lock = threading.RLock()
_native_gate = threading.RLock()
_registry = {}


@contextmanager
def native_guard():
    """Serialize native calls while a process-global callback can be changed."""
    with _native_gate:
        yield


@contextmanager
def compile_guard():
    """Python callbacks cannot wrap a model while MuJoCo is compiling it.

    Remove only our dispatcher, while all NativeBattle native work is gated.
    External callbacks are never removed or overwritten.
    """
    with _native_gate:
        with _registry_lock:
            current = mujoco.get_mjcb_control()
            if current is not None and current is not _dispatch:
                raise RuntimeError('NativeBattle 无法编译：已有外部 mjcb_control；不会覆盖外部回调。')
            removed = current is _dispatch
            if removed:
                mujoco.set_mjcb_control(None)
        try:
            yield
        finally:
            with _registry_lock:
                current = mujoco.get_mjcb_control()
                if removed and current is None and _registry:
                    mujoco.set_mjcb_control(_dispatch)
                elif removed and current is not None and current is not _dispatch:
                    for reference in _registry.values():
                        controller = reference()
                        if controller is not None:
                            controller.failure = 'Compilation guard lost process-global callback ownership.'


def _identity(model, data):
    # Callback wrappers need not have the same Python identity as their owner.
    return int(model.body_mass.ctypes.data), int(data.qpos.ctypes.data)


def _dispatch(model, data):
    controller = None
    try:
        with _registry_lock:
            reference = _registry.get(_identity(model, data))
            controller = reference() if reference is not None else None
        # Never hold the registry while rebuilding model-local constraints.
        if controller is not None and controller.failure is None:
            controller.apply(model, data)
    except BaseException as error:
        # A Python exception crossing MuJoCo's C callback can abort the process.
        # Mark the batch invalid and raise only after the native call returns.
        if controller is not None:
            controller.failure = f'{type(error).__name__}: {error}'


def _unregister(key, reference):
    with _native_gate, _registry_lock:
        if _registry.get(key) is reference:
            del _registry[key]
        if not _registry and mujoco.get_mjcb_control() is _dispatch:
            mujoco.set_mjcb_control(None)


class InternalRingContactFilter:
    """One model/data controller; process dispatcher holds only a weak reference."""
    def __init__(self, battle):
        if int(battle.model.opt.integrator) != int(mujoco.mjtIntegrator.mjINT_RK4):
            raise ValueError('internalRingContactFilter 当前仅支持 RK4。')
        self.model, self.data = battle.model, battle.data
        self.oracle = prepare(battle)
        self.body_to_top = battle._body_to_top.copy()
        self.closed = False
        self.failure = None
        self.callback_calls = self.culled = self.rebuilds = self.classified = 0
        self.key = _identity(self.model, self.data)
        descriptors = [{'geom': int(g), 'body': row['body'], 'partId': row['partId'],
                        'verticesSha256': hashlib.sha256(np.asarray(row['vertices'], '<f8').tobytes()).hexdigest()}
                       for g, row in sorted(self.oracle.hulls.items())]
        self.descriptor_hash = hashlib.sha256(json.dumps(descriptors, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        with _native_gate, _registry_lock:
            current = mujoco.get_mjcb_control()
            if current is not None and current is not _dispatch:
                raise RuntimeError('internalRingContactFilter 无法启用：已有其他 mjcb_control；不会覆盖外部回调。')
            previous = _registry.get(self.key)
            if previous is not None and previous() is not None:
                raise RuntimeError('此 model/data 已有 internalRingContactFilter 路由。')
            reference = weakref.ref(self, lambda ref, key=self.key: _unregister(key, ref))
            try:
                if current is None:
                    mujoco.set_mjcb_control(_dispatch)
                _registry[self.key] = reference
                self.reference = reference
            except BaseException:
                _unregister(self.key, reference)
                raise

    def active(self):
        with _native_gate, _registry_lock:
            reference = _registry.get(self.key)
            return (not self.closed and self.failure is None and mujoco.get_mjcb_control() is _dispatch
                    and reference is getattr(self, 'reference', None) and reference is not None and reference() is self)

    def ensure_owned(self):
        if self.failure is not None:
            raise RuntimeError(f'internalRingContactFilter 回调失败，本批次结果作废：{self.failure}')
        if not self.active():
            raise RuntimeError('internalRingContactFilter 的全局回调或 model/data 路由已改变；本批次结果作废，请重置。')

    def close(self):
        if not self.closed:
            self.closed = True
            _unregister(self.key, self.reference)

    def apply(self, model, data):
        if self.closed:
            raise RuntimeError('已关闭的 internalRingContactFilter 收到了 native 回调。')
        self.callback_calls += 1
        keep = []
        count = int(data.ncon)
        for index in range(count):
            contact = data.contact[index]
            g1, g2 = int(contact.geom1), int(contact.geom2)
            # Floor, wall, non-ring and unknown model contacts are untouched.
            if (g1 not in self.oracle.hulls or g2 not in self.oracle.hulls
                    or self.oracle.hulls[g1]['body'] == self.oracle.hulls[g2]['body']):
                keep.append(index)
                continue
            a, b, _ = self.oracle.classify(g1, g2, contact.pos, contact.frame[:3], contact.dist,
                                            data.xpos, data.xmat, PROBE_DISTANCE_M)
            self.classified += 1
            if not (a or b):
                keep.append(index)
        removed = count - len(keep)
        if not removed:
            return
        # Arena views are copied before ncon/efc storage is reclaimed.
        contacts = [copy.copy(data.contact[index]) for index in keep]
        data.ncon = 0
        for contact in contacts:
            if mujoco.mj_addContact(model, data, contact):
                raise RuntimeError('internalRingContactFilter 重建接触时 native arena 空间不足。')
        mujoco.mj_makeConstraint(model, data)
        mujoco.mj_island(model, data)
        mujoco.mj_projectConstraint(model, data)
        mujoco.mj_referenceConstraint(model, data)
        self.culled += removed
        self.rebuilds += 1

    def snapshot(self):
        return {'requested': True, 'enabled': not self.closed, 'active': self.active(),
                'policyHash': POLICY_HASH, 'implementationHash': IMPLEMENTATION_HASH,
                'unionDescriptorHash': self.descriptor_hash, 'probeDistanceM': PROBE_DISTANCE_M,
                'callbackCalls': self.callback_calls, 'classified': self.classified,
                'culled': self.culled, 'rebuilds': self.rebuilds, 'closed': self.closed,
                'invalid': self.failure is not None, 'error': self.failure,
                'nativeCallsSerialized': True}


def disabled_snapshot(closed=False):
    return {'requested': False, 'enabled': False, 'active': False, 'policyHash': POLICY_HASH,
            'implementationHash': IMPLEMENTATION_HASH, 'probeDistanceM': PROBE_DISTANCE_M,
            'callbackCalls': 0, 'classified': 0, 'culled': 0, 'rebuilds': 0, 'closed': closed,
            'invalid': False, 'error': None, 'nativeCallsSerialized': True}
