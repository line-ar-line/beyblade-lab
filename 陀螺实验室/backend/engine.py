"""Native MuJoCo engine: free rigid bodies, 3D contact, gravity and full inertia."""
from __future__ import annotations

from collections import deque
import math
from pathlib import Path
import time
import threading
from typing import Any
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
from scipy.spatial import ConvexHull

from .geometry import AssemblyLibrary, RigidSpec, quaternion, rotation_xyz, support_envelope
from .precision import SimulationPrecision
from .drag import AirDrag
from .internal_ring_contact import InternalRingContactFilter, parse_request, disabled_snapshot, native_guard, compile_guard

BASE_TIMESTEP = 1 / 12000
MAX_ANGLE_STEP = math.radians(6)
WALL_THICKNESS = .008
RING_OUT_TOLERANCE = .002
RING_OUT_HEIGHT_TOLERANCE = .00001
CONTACT_NATURAL_FREQUENCY = 2000.  # rad/s; kept fixed as restitution varies.
FLIGHT_CLEARANCE_MM = .5


def numbers(values) -> str:
    return ' '.join(format(float(value), '.12g') for value in np.asarray(values).reshape(-1))


def finite_number(value: Any, default: float, minimum: float, maximum: float) -> float:
    value = float(default if value is None else value)
    if not math.isfinite(value) or not minimum <= value <= maximum:
        raise ValueError(f'参数 {value} 超出允许范围 {minimum}–{maximum}。')
    return value


def contact_solref(restitution: float) -> list[float]:
    """Nominal damped-oscillator e -> damping ratio; MuJoCo response is approximate.

    Direct (negative) solref keeps contact stiffness independent of e. Positive
    time-constant solref would make stiffness grow as damping ratio tends to zero.
    """
    logarithm = math.log(max(restitution, 1e-8))
    damping_ratio = 1. if restitution == 0 else max(.0001, -logarithm / math.sqrt(math.pi**2 + logarithm**2))
    return [-CONTACT_NATURAL_FREQUENCY**2, -2 * damping_ratio * CONTACT_NATURAL_FREQUENCY]


class NativeBattle:
    def __init__(self, specs: list[RigidSpec], launches: list[dict], arena: dict, *, gravity: list[float] | None = None, floor: bool = True, walls: bool = True, adjudicate: bool = True, precision: dict | SimulationPrecision | None = None, diagnostics_level: str = 'none', internal_ring_contact_filter: dict | None = None, energy_audit: bool = False, unbounded_plane: bool = False):
        self._advance_lock = threading.RLock()
        self._closed = False
        self._internal_ring_filter = None
        self._energy_audit_collector = None
        self._energy_audit_schedule = None
        self._launches = [dict(launch) for launch in launches]
        filter_requested = parse_request(internal_ring_contact_filter)
        if not 1 <= len(specs) <= 4:
            raise ValueError('本机对战支持 1–4 枚陀螺。')
        self.specs = specs
        for spec in specs:
            if spec.support_adjacency is None:
                spec.support_vertices,spec.support_adjacency=support_envelope(spec.support_vertices)
        self._support_indices=[None]*len(specs)
        self._support_radii=[float(np.linalg.norm(spec.support_vertices,axis=1).max()) for spec in specs]
        self._com_radii=[float(np.linalg.norm(spec.com)) for spec in specs]
        self.precision=precision if isinstance(precision,SimulationPrecision) else SimulationPrecision.parse(precision)
        if diagnostics_level not in ('none','contacts','full'):
            raise ValueError('diagnosticsLevel 必须为 none、contacts 或 full。')
        if diagnostics_level!='none' and self.precision.preset!='study':
            raise ValueError('逐原生步机制采集需要 study 精度；采集开关不会静默改变积分步或批次数。')
        self.diagnostics_level=diagnostics_level
        surface = arena.get('surface', 'bowl')
        if surface not in ('bowl', 'flat'):
            raise ValueError('场地 surface 必须为 bowl 或 flat。')
        self.arena = {
            'surface': surface,
            'radius': finite_number(arena.get('radius'), .33, .06, 2),
            'wallHeight': finite_number(arena.get('wallHeight'), .12, 0, 1),
            'bowlDepth': finite_number(arena.get('bowlDepth'), .025, 0, .25),
            'friction': finite_number(arena.get('friction'), .2, 0, 2),
            'collisionFriction': finite_number(arena.get('collisionFriction'), .18, 0, 2),
            'torsionalFriction': finite_number(arena.get('torsionalFriction'), .00003, 0, .01),
            'rollingFriction': finite_number(arena.get('rollingFriction'), .00001, 0, .01),
            'restitution': finite_number(arena.get('restitution'), .6, 0, 1),
            'spinDrag': finite_number(arena.get('spinDrag'), .04, 0, 10),
        }
        self.air_drag=AirDrag.parse(arena.get('airDrag'),self.arena['spinDrag'])
        self.air_drags=[AirDrag.parse({**self.air_drag.to_dict(),**spec.air_drag_override},self.arena['spinDrag']) if spec.air_drag_override is not None else self.air_drag for spec in specs]
        self.arena['airDrag']=self.air_drag.to_dict()
        self._parameter_notes: list[str] = []
        # MuJoCo clamps active friction components to mjMINMU=1e-5. Expose
        # that effective value instead of advertising an unrealizable setting.
        for key in ('friction','collisionFriction','torsionalFriction','rollingFriction'):
            value = self.arena[key]
            if 0 < value < .00001:
                self.arena[key] = .00001
                self._parameter_notes.append(f'{key} 的正值低于 MuJoCo 接触参数下限，实际使用 0.00001。')
        if self.arena['rollingFriction'] > 0 and self.arena['torsionalFriction'] == 0:
            self.arena['torsionalFriction'] = .00001
            self._parameter_notes.append('滚动摩擦需要 6 维接触，其中扭转摩擦最小为 0.00001 m；实际 torsionalFriction 已设为该值。')
        if self.arena['friction'] == 0 and (self.arena['torsionalFriction'] > 0 or self.arena['rollingFriction'] > 0):
            self.arena['friction'] = .00001
            self._parameter_notes.append('启用扭转/滚动接触时，MuJoCo 的地面滑动摩擦下限为 0.00001；实际 friction 已设为该值。')
        self.floor = floor
        self.walls = walls
        self.adjudicate = adjudicate
        self.result: dict | None = None
        self._ring_out_over_wall = [False] * len(specs)
        self._ring_out_faces = [None] * len(specs)
        self.effective_depth = self.arena['bowlDepth'] if surface == 'bowl' else 0.
        self.steps = 0
        self.collisions = 0
        self._budget = 0.
        self._last_pairs: dict[tuple[int, int], float] = {}
        self._body_collisions = [0] * len(specs)
        self._fallen = set()
        self.events = deque(maxlen=12)
        self.last_compute = 0.
        self.last_advanced = 0.
        self._clips: list[tuple[int, int, dict, np.ndarray, float]] = []
        self._names: list[str] = []
        self._mechanism=[{key:0. for key in ('groundContactSeconds','tipContactSeconds','upperGroundContactSeconds','wallContactSeconds','topContactSeconds','noGroundContactSeconds','geometricFlightSeconds','nearSurfaceUnloadedSeconds','contactWhileCadClearanceHighSeconds','groundNormalImpulseNs','groundTangentialImpulseNs','wallNormalImpulseNs','wallTangentialImpulseNs','topNormalImpulseNs','topTangentialImpulseNs','airDissipatedEnergyJ','peakGroundClearanceLowerBoundMm','peakGroundClearanceUpperBoundMm','maxTiltDegrees')} for _ in specs]
        self._first_impact=None
        max_rpm = max(abs(finite_number(launch.get('rpm'), 3500, 0, 30000)) for launch in launches) if launches else 3500
        initial_step = min(self.precision.base_timestep, self.precision.max_angle / max(max_rpm * math.pi / 30, 1.))
        xml = ET.Element('mujoco', model='native_beyblade')
        ET.SubElement(xml, 'compiler', angle='radian', autolimits='true', inertiafromgeom='false')
        option = ET.SubElement(xml, 'option', timestep=str(initial_step), gravity=numbers(gravity if gravity is not None else [0, 0, -9.81]), integrator=self.precision.integrator, solver='Newton', iterations='35', tolerance='1e-10', cone='elliptic')
        ET.SubElement(option, 'flag', energy='enable', multiccd='enable' if self.precision.multi_ccd else 'disable',nativeccd='enable' if self.precision.native_ccd else 'disable')
        ET.SubElement(xml, 'size', memory='64M')
        default = ET.SubElement(xml, 'default')
        collision_solref = numbers(contact_solref(self.arena['restitution']))
        collision_dimension = '3' if self.arena['collisionFriction'] > 0 else '1'
        ET.SubElement(default, 'geom', friction=numbers([self.arena['collisionFriction'], 0, 0]), solref=collision_solref, solimp='.95 .99 .0002 .5 2', condim=collision_dimension, margin='0.00001')
        asset = ET.SubElement(xml, 'asset')
        world = ET.SubElement(xml, 'worldbody')
        ground_dimension = '6' if self.arena['rollingFriction'] > 0 else '4' if self.arena['torsionalFriction'] > 0 else '3' if self.arena['friction'] > 0 else '1'
        ground_contact = {'contype':'1', 'conaffinity':'4', 'priority':'2', 'condim':ground_dimension, 'friction':numbers([self.arena['friction'],self.arena['torsionalFriction'],self.arena['rollingFriction']]), 'solref':numbers(contact_solref(0))}
        if floor:
            if unbounded_plane:
                if surface != 'flat' or walls or adjudicate:
                    raise ValueError('自转测试须使用无围壁的水平面，并关闭出场判定。')
                # Plane–sphere and plane–cylinder use analytic contacts. The
                # finite arena disk below is needed for over-the-wall exits.
                ET.SubElement(world, 'geom', name='spin_floor', type='plane', size='0 0 .01', **ground_contact)
            elif surface == 'bowl' and self.effective_depth > 0:
                ET.SubElement(asset, 'hfield', name='bowl', nrow='129', ncol='129', size=numbers([self.arena['radius'], self.arena['radius'], self.effective_depth, .02]))
                ET.SubElement(world, 'geom', name='bowl_floor', type='hfield', hfield='bowl', **ground_contact)
            else:
                # A finite disk: its top is Z=0 and no support extends past R.
                ET.SubElement(world, 'geom', name='flat_floor', type='cylinder', pos='0 0 -.01', size=numbers([self.arena['radius'], .01]), **ground_contact)
        if walls and self.arena['wallHeight'] > 0:
            radius = self.arena['radius']
            count = 64
            for index in range(count):
                angle = math.tau * index / count
                half_height = (self.arena['wallHeight'] + .02) / 2
                center_z = self.effective_depth + (self.arena['wallHeight'] - .02) / 2
                ET.SubElement(world, 'geom', name=f'wall_{index}', type='box', pos=numbers([(radius + WALL_THICKNESS / 2) * math.cos(angle), (radius + WALL_THICKNESS / 2) * math.sin(angle), center_z]), quat=numbers([math.cos(angle / 2), 0, 0, math.sin(angle / 2)]), size=numbers([WALL_THICKNESS / 2, radius * math.tan(math.pi / count) + .0003, half_height]), contype='8', conaffinity='2', priority='1')
        for index, spec in enumerate(specs):
            body = ET.SubElement(world, 'body', name=f'top_{index}')
            ET.SubElement(body, 'freejoint', name=f'free_{index}')
            tensor = spec.inertia
            ET.SubElement(body, 'inertial', pos=numbers(spec.com), mass=str(spec.mass), fullinertia=numbers([tensor[0, 0], tensor[1, 1], tensor[2, 2], tensor[0, 1], tensor[0, 2], tensor[1, 2]]))
            for geom_index, geom in enumerate(spec.geoms):
                name = f'top_{index}_geom_{geom_index}'
                attributes = {'name': name, 'type': geom['type'], 'contype': '4' if geom.get('groundOnly') else '2', 'conaffinity': '1' if geom.get('groundOnly') else '11'}
                if geom['type'] == 'mesh':
                    mesh_name = f'mesh_{index}_{geom_index}'
                    ET.SubElement(asset, 'mesh', name=mesh_name, vertex=numbers(geom['vertices']), face=' '.join(str(int(value)) for value in geom['faces'].reshape(-1)), maxhullvert='160')
                    attributes['mesh'] = mesh_name
                else:
                    attributes['size'] = numbers(geom['size'])
                    attributes['pos'] = numbers(geom.get('pos', [0, 0, 0]))
                    attributes['quat'] = numbers(geom.get('quat', [1, 0, 0, 0]))
                ET.SubElement(body, 'geom', **attributes)
                if geom.get('clip'):
                    self._clips.append((index, geom_index, geom['clip'], np.asarray(geom['pos']), float(geom['size'][0])))
        if energy_audit:
            sensor = ET.SubElement(xml, 'sensor')
            ET.SubElement(sensor, 'user', name='energy_audit_power', dim='1', needstage='acc')
        with compile_guard():
            self.model = mujoco.MjModel.from_xml_string(ET.tostring(xml, encoding='unicode'))
        self.data = mujoco.MjData(self.model)
        self._ring_out_walls = []
        for geom in range(self.model.ngeom):
            if int(self.model.geom_bodyid[geom]) != 0 or int(self.model.geom_contype[geom]) != 8:
                continue
            rotation = np.empty(9)
            mujoco.mju_quat2Mat(rotation, self.model.geom_quat[geom])
            axes = rotation.reshape(3, 3)[:2, :2]
            center = self.model.geom_pos[geom, :2].copy()
            half = self.model.geom_size[geom, :2].copy()
            extent = np.abs(axes) @ half
            self._ring_out_walls.append((center, axes, half, center - extent, center + extent))
        if floor and surface == 'bowl' and self.effective_depth > 0:
            axis = np.linspace(-1, 1, 129)
            xx, yy = np.meshgrid(axis, axis)
            self.model.hfield_data[:] = np.minimum(xx * xx + yy * yy, 1).reshape(-1)
        self.body_ids = [mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_BODY, f'top_{i}') for i in range(len(specs))]
        self._dof_addresses = [int(self.model.jnt_dofadr[self.model.body_jntadr[body]]) for body in self.body_ids]
        self._qpos_addresses = [int(self.model.jnt_qposadr[self.model.body_jntadr[body]]) for body in self.body_ids]
        # Three-dimensional native algebra avoids NumPy's general axis/broadcast
        # dispatch in the per-batch loop without changing its arithmetic.
        self._cross_scratch = np.empty(3)
        self._body_to_top = {body: index for index, body in enumerate(self.body_ids)}
        self._clip_ids = [(self.body_ids[index], mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_GEOM, f'top_{index}_geom_{geom_index}'), clip, center, radius) for index, geom_index, clip, center, radius in self._clips]
        self._backup_ids = {self.body_ids[index]: [mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_GEOM, f'top_{index}_geom_{geom_index}') for geom_index, geom in enumerate(spec.geoms) if geom.get('analyticBackup')] for index, spec in enumerate(specs)}
        self._upper_geoms = {mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_GEOM, f'top_{index}_geom_{geom_index}'): index for index, spec in enumerate(specs) for geom_index, geom in enumerate(spec.geoms) if geom.get('name') in ('body', 'ring', 'cap', 'lock', 'tip_upper')}
        self._geom_roles={mujoco.mj_name2id(self.model,mujoco.mjtObj.mjOBJ_GEOM,f'top_{index}_geom_{geom_index}'):geom.get('name') for index,spec in enumerate(specs) for geom_index,geom in enumerate(spec.geoms)}
        for index, spec in enumerate(specs):
            launch = launches[index] if index < len(launches) else {}
            tilt = math.radians(finite_number(launch.get('tilt'), 8, 0, 88))
            azimuth = math.radians(finite_number(launch.get('tiltAzimuth'), 0, -360, 360))
            axis = np.array([math.sin(tilt) * math.cos(azimuth), math.sin(tilt) * math.sin(azimuth), math.cos(tilt)])
            # Ry(tilt) then Rz(azimuth), matching the requested world shaft axis.
            r = rotation_xyz([0, 0, math.degrees(azimuth)]) @ rotation_xyz([0, math.degrees(tilt), 0])
            phase=finite_number(launch.get('phase'),0,-3600,3600)
            r=r@rotation_xyz([0,0,phase])
            q = quaternion(r)
            body = self.body_ids[index]
            joint = int(self.model.body_jntadr[body])
            qpos = int(self.model.jnt_qposadr[joint])
            dof = int(self.model.jnt_dofadr[joint])
            x = finite_number(launch.get('x'), -.1 if index == 0 else .1, -1, 1)
            y = finite_number(launch.get('y'), 0, -1, 1)
            rotated = spec.support_vertices @ r.T
            if walls:
                envelope = float(np.max(np.linalg.norm(rotated[:, :2], axis=1)))
                available = self.arena['radius'] - envelope - .0002
                if available <= 0:
                    raise ValueError(f'{spec.name} 的倾斜包络大于场地，请增大场地或减小倾角。')
                distance = math.hypot(x, y)
                if distance > available:
                    x *= available / distance
                    y *= available / distance
            if floor:
                terrain = self.surface_height(x + rotated[:, 0], y + rotated[:, 1])
                z = float(np.max(terrain - rotated[:, 2])) + .00004
            else:
                z = float(launch.get('z', .2))
            if launch.get('heightMm') is not None:
                z += finite_number(launch['heightMm'], 0, 0, 500) * .001
            self.data.qpos[qpos:qpos + 3] = [x, y, z]
            self.data.qpos[qpos + 3:qpos + 7] = q
            rpm = finite_number(launch.get('rpm'), 3500, 0, 30000)
            direction = -1 if launch.get('direction') == -1 else 1
            nutation = finite_number(launch.get('nutation'), .5, -100, 100)
            local_omega = np.array([nutation, 0., rpm * math.pi / 30 * direction])
            speed = finite_number(launch.get('speed'), .45, 0, 5)
            angle = math.radians(finite_number(launch.get('angle'), 0 if index == 0 else 180, -720, 720))
            velocity = np.array([speed * math.cos(angle), speed * math.sin(angle), 0.])
            self.data.qvel[dof:dof + 3] = velocity - np.cross(r @ local_omega, r @ spec.com)
            self.data.qvel[dof + 3:dof + 6] = local_omega
            self.model.dof_damping[dof + 3:dof + 6] = self.air_drags[index].damping(local_omega,spec.inertia)
            self._names.append(spec.name)
        with native_guard():
            mujoco.mj_forward(self.model, self.data)
            self._update_analytic_tips()
        if filter_requested:
            self._internal_ring_filter = InternalRingContactFilter(self)

    @classmethod
    def from_payload(cls, payload: dict, public_root: Path) -> 'NativeBattle':
        library = AssemblyLibrary(public_root, payload.get('customParts'),payload.get('collisionGeometry'))
        assemblies = payload.get('assemblies')
        if not isinstance(assemblies, list):
            raise ValueError('reset 必须包含 assemblies 装配数组。')
        return cls([library.assemble(config) for config in assemblies], payload.get('launches', []), payload.get('arena', {}),precision=payload.get('simulationPrecision'),diagnostics_level=payload.get('diagnosticsLevel','none'),internal_ring_contact_filter=payload.get('internalRingContactFilter'))

    def close(self):
        """Wait for an in-flight advance, then release this data's callback route."""
        with self._advance_lock, native_guard():
            if not self._closed:
                self._closed = True
                if self._internal_ring_filter is not None:
                    self._internal_ring_filter.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def surface_height(self, x, y):
        return self.effective_depth * np.minimum((np.asarray(x) ** 2 + np.asarray(y) ** 2) / self.arena['radius'] ** 2, 1.)

    def _update_analytic_tips(self):
        for body, geom, clip, center, radius in self._clip_ids:
            rotation = self.data.xmat[body].reshape(3, 3)
            world_center = self.data.xpos[body] + rotation @ center
            coefficient = 2 * self.effective_depth / self.arena['radius'] ** 2
            normal = np.array([-coefficient * world_center[0], -coefficient * world_center[1], 1.])
            normal /= np.linalg.norm(normal)
            source_normal = np.asarray(clip['rotation']).T @ rotation.T @ normal
            contact_z = float(np.asarray(clip['sourceCenter'])[2] - radius * source_normal[2])
            enabled = self.floor and contact_z <= clip['maxZ'] + .00002
            self.model.geom_contype[geom] = 4 if enabled else 0
            self.model.geom_conaffinity[geom] = 1 if enabled else 0
            # Exactly one spherical-cap ground representation is enabled.
            # The real cap mesh keeps top/top and wall contact at all tilts.
            for backup in self._backup_ids[body]:
                self.model.geom_conaffinity[backup] = 10 if enabled else 11

    def _update_air_damping(self):
        for index,dof in enumerate(self._dof_addresses):
            self.model.dof_damping[dof+3:dof+6]=self.air_drags[index].damping(self.data.qvel[dof+3:dof+6],self.specs[index].inertia)

    def advance(self, seconds: float) -> dict:
        with self._advance_lock, native_guard():
            if self._closed:
                raise RuntimeError('此 NativeBattle 已关闭，请重新加载装配。')
            try:
                if self._internal_ring_filter is not None:
                    self._internal_ring_filter.ensure_owned()
                return self._advance(seconds)
            except BaseException:
                self.close()
                raise

    def _advance(self, seconds: float) -> dict:
        seconds = finite_number(seconds, 0, 0, 10)
        if self.result is not None:
            return self.snapshot()
        start = time.perf_counter()
        before = float(self.data.time)
        self._budget += seconds
        while self._budget > 1e-12:
            fastest=0.
            translation=0.
            for index,dof in enumerate(self._dof_addresses):
                local_omega=self.data.qvel[dof+3:dof+6]
                fastest=max(fastest,float(np.linalg.norm(local_omega)))
                # Conservative bound for COM speed from origin velocity and
                # offset rotation; no stale rendered transforms are involved.
                mujoco.mju_cross(self._cross_scratch,local_omega,self.specs[index].com)
                translation=max(translation,float(np.linalg.norm(self.data.qvel[dof:dof+3])+np.linalg.norm(self._cross_scratch)))
            dt=min(self.precision.base_timestep,self.precision.max_angle/max(fastest,1.),self.precision.contact_scale_mm*.0005/max(translation,1e-9))
            count = min(8, int((self._budget + 1e-12) / dt))
            if self.precision.preset=='study':
                count=min(count,1)
            if self.adjudicate and self._near_rim():
                count = min(count, 1)
            if count == 0:
                break
            # The C solver applies -D*omega using current omega at every step.
            # Updating a nonnegative diagonal D per batch stays dissipative even
            # if gyroscopic coupling changes omega's direction within the batch.
            self.model.opt.timestep = dt
            self._update_air_damping()
            self._update_analytic_tips()
            kinetic_before=self._kinetic_components() if self.diagnostics_level!='none' and self._first_impact is None and len(self.specs)>1 else None
            if self._internal_ring_filter is not None:
                self._internal_ring_filter.ensure_owned()
            if self._energy_audit_collector is not None:
                self._energy_audit_collector.begin_batch(dt, count)
            if self._energy_audit_schedule is not None:
                self._energy_audit_schedule.run_batch(self, dt, count)
            else:
                mujoco.mj_step(self.model, self.data, nstep=count)
            if self._energy_audit_collector is not None:
                self._energy_audit_collector.end_batch(self)
            if self._internal_ring_filter is not None:
                # An unrelated library can replace a process-global callback
                # without our lock. Never publish that native batch as valid.
                self._internal_ring_filter.ensure_owned()
            self._budget -= count * dt
            self.steps += count
            self._record_contacts()
            if self.diagnostics_level!='none':
                self._accumulate_mechanisms(dt,kinetic_before)
            if not np.isfinite(self.data.qpos).all() or not np.isfinite(self.data.qvel).all():
                raise RuntimeError('三维求解器出现非有限状态，模拟已停止，请检查装配重叠和发射参数。')
            if any(int(warning.number) > 0 for warning in self.data.warning):
                raise RuntimeError('三维求解器报告状态或接触约束警告，模拟已停止；请减小转速或检查几何。')
            if self._check_ring_out():
                self._budget = 0.
                break
        self.last_compute = time.perf_counter() - start
        self.last_advanced = float(self.data.time) - before
        return self.snapshot()

    def _near_rim(self) -> bool:
        limit = self.arena['radius'] - .02
        for index,address in enumerate(self._qpos_addresses):
            origin = self.data.qpos[address:address+3]
            # The rotated COM offset cannot exceed its rotation-invariant
            # length. Central bodies need no quaternion transform here.
            if math.hypot(origin[0],origin[1])+self._com_radii[index] <= limit:
                continue
            if np.linalg.norm(self._world_com(index)[:2]) > limit:
                return True
        return False

    def _world_com(self, index: int) -> np.ndarray:
        body = self.body_ids[index]
        joint = self.model.body_jntadr[body]
        address = self.model.jnt_qposadr[joint]
        rotated = np.empty(3)
        mujoco.mju_rotVecQuat(rotated, self.specs[index].com, self.data.qpos[address+3:address+7])
        return self.data.qpos[address:address+3] + rotated

    def _check_ring_out(self) -> bool:
        if not self.adjudicate:
            return False
        limit = self.arena['radius'] + WALL_THICKNESS + RING_OUT_TOLERANCE
        losers = []
        for index, spec in enumerate(self.specs):
            if not self._ring_out_walls:
                distance = float(np.linalg.norm(self._world_com(index)[:2]))
                if distance > limit:
                    losers.append(index)
                continue
            body = self.body_ids[index]
            address = self.model.jnt_qposadr[self.model.body_jntadr[body]]
            origin = self.data.qpos[address:address + 3]
            if np.linalg.norm(origin[:2]) + self._support_radii[index] < self.arena['radius']:
                self._ring_out_over_wall[index] = False
                continue
            distance = float(np.linalg.norm(self._world_com(index)[:2]))
            rotation = np.empty(9)
            mujoco.mju_quat2Mat(rotation, self.data.qpos[address + 3:address + 7])
            world = spec.support_vertices @ rotation.reshape(3, 3).T + origin
            clearance = self._wall_slice_is_clear(index, world)
            if clearance is not None:
                # Low contact with any wall segment invalidates earlier flight
                # evidence. A clear slice records passage over the actual rim.
                self._ring_out_over_wall[index] = clearance
            elif self._ring_out_over_wall[index]:
                # Clear evidence only on a complete return inside. Once outside,
                # descending below the rim must not erase a genuine passage.
                inside = all(np.max((world[:, :2] - center) @ axes[:, 0]) < -half[0]
                             for center, axes, half, _, _ in self._ring_out_walls)
                if inside:
                    self._ring_out_over_wall[index] = False
            if distance > limit and self._ring_out_over_wall[index]:
                losers.append(index)
        if not losers:
            return False
        names = '、'.join(f'陀螺 {"ABCD"[index]}' for index in losers)
        departure = '越过围壁上沿并飞到外侧' if self._ring_out_walls else '的质心越过场地外边界'
        self.result = {'reason':'ring-out','time':float(self.data.time),'loserIndices':losers,'message':f'{names} {departure}，对战结束。'}
        self.events.appendleft({'time':float(self.data.time),'text':self.result['message']})
        return True

    @staticmethod
    def _clip_wall_footprint(triangle, half):
        """Clip a hull face against the four vertical planes of a wall box."""
        polygon = list(triangle)
        for axis, sign, bound in ((0, 1, half[0]), (0, -1, half[0]), (1, 1, half[1]), (1, -1, half[1])):
            if not polygon:
                break
            output = []
            previous = polygon[-1]
            previous_gap = sign * previous[axis] - bound
            for current in polygon:
                gap = sign * current[axis] - bound
                if (gap <= 0) != (previous_gap <= 0):
                    output.append(previous + (current - previous) * (previous_gap / (previous_gap - gap)))
                if gap <= 0:
                    output.append(current)
                previous, previous_gap = current, gap
            polygon = output
        return polygon

    def _wall_slice_is_clear(self, index, world):
        """None off the wall; otherwise the convex support slice clears its top.

        Clipping faces also includes intersections inside a face at wall corners,
        which checking source vertices or hull edges alone would miss.
        """
        low = np.min(world[:, :2], axis=0)
        high = np.max(world[:, :2], axis=0)
        candidates = [wall for wall in self._ring_out_walls if np.all(high >= wall[3]) and np.all(low <= wall[4])]
        if not candidates:
            return None
        if self._ring_out_faces[index] is None:
            self._ring_out_faces[index] = ConvexHull(self.specs[index].support_vertices).simplices
        faces = self._ring_out_faces[index]
        cutoff = self.effective_depth + self.arena['wallHeight'] + RING_OUT_HEIGHT_TOLERANCE
        overlaps = False
        for center, axes, half, _, _ in candidates:
            local = world.copy()
            local[:, :2] = (world[:, :2] - center) @ axes
            triangles = local[faces]
            possible = np.all(np.max(triangles[:, :, :2], axis=1) >= -half, axis=1) & np.all(np.min(triangles[:, :, :2], axis=1) <= half, axis=1)
            triangles = triangles[possible]
            may_be_low = np.min(triangles[:, :, 2], axis=1) <= cutoff
            for triangle in triangles[may_be_low]:
                polygon = self._clip_wall_footprint(triangle, half)
                if polygon:
                    overlaps = True
                    if min(point[2] for point in polygon) <= cutoff:
                        return False
            if not overlaps:
                for triangle in triangles[~may_be_low]:
                    if self._clip_wall_footprint(triangle, half):
                        overlaps = True
                        break
        return True if overlaps else None

    def _ground_clearance_mm(self,index):
        if not self.floor:
            return None
        body=self.body_ids[index]
        address=self.model.jnt_qposadr[self.model.body_jntadr[body]]
        rotation=np.empty(9)
        mujoco.mju_quat2Mat(rotation,self.data.qpos[address+3:address+7])
        world=self.specs[index].support_vertices@rotation.reshape(3,3).T+self.data.qpos[address:address+3]
        if self.effective_depth>0:
            eligible=(np.abs(world[:,0])<=self.arena['radius'])&(np.abs(world[:,1])<=self.arena['radius'])
        else:
            eligible=np.einsum('ij,ij->i',world[:,:2],world[:,:2])<=self.arena['radius']**2
        if not np.any(eligible):
            return None
        points=world[eligible]
        return float(np.min(points[:,2]-self.surface_height(points[:,0],points[:,1]))*1000)

    def _linear_support(self,index,direction):
        """Exact linear support by convex-edge hill climbing, warm started."""
        points=self.specs[index].support_vertices
        current=self._support_indices[index]
        if current is None:
            current=int(np.argmin(points@direction))
        offsets,neighbors=self.specs[index].support_adjacency
        value=float(points[current]@direction)
        while True:
            adjacent=neighbors[offsets[current]:offsets[current+1]]
            values=points[adjacent]@direction
            choice=int(np.argmin(values))
            if values[choice]>=value-1e-13:break
            current=int(adjacent[choice]);value=float(values[choice])
        self._support_indices[index]=current
        return points[current],value

    def _ground_clearance_bounds_mm(self,index):
        """Fast exact flat gap or rigorous bounds for the parabolic bowl.

        A conservative curvature bound settles the .5mm flight classification
        near the floor; evaluate all source hull vertices only if it straddles
        the threshold or the body overlaps the finite arena edge.
        """
        if not self.floor:return None,None
        body=self.body_ids[index];address=self.model.jnt_qposadr[self.model.body_jntadr[body]]
        origin=self.data.qpos[address:address+3]
        radius=self._support_radii[index]
        inside=(max(abs(origin[0]),abs(origin[1]))+radius<self.arena['radius'] if self.effective_depth>0 else np.hypot(origin[0],origin[1])+radius<self.arena['radius'])
        if not inside:
            exact=self._ground_clearance_mm(index)
            return exact,exact
        rotation=np.empty(9);mujoco.mju_quat2Mat(rotation,self.data.qpos[address+3:address+7]);rotation=rotation.reshape(3,3)
        curvature=self.effective_depth/self.arena['radius']**2
        direction=rotation[2]-2*curvature*(origin[0]*rotation[0]+origin[1]*rotation[1])
        point,linear=self._linear_support(index,direction)
        base=origin[2]-curvature*float(origin[:2]@origin[:2])
        lower=(base+linear-curvature*radius**2)*1000
        projected=rotation[:2]@point
        upper=(base+linear-curvature*float(projected@projected))*1000
        if lower<=FLIGHT_CLEARANCE_MM<upper:
            exact=self._ground_clearance_mm(index)
            return exact,exact
        return float(lower),float(upper)

    def _kinetic_components(self):
        result=[]
        for index,body in enumerate(self.body_ids):
            joint=self.model.body_jntadr[body]
            address=self.model.jnt_qposadr[joint];dof=self.model.jnt_dofadr[joint]
            omega=self.data.qvel[dof+3:dof+6]
            world_omega=np.empty(3);offset=np.empty(3)
            mujoco.mju_rotVecQuat(world_omega,omega,self.data.qpos[address+3:address+7])
            mujoco.mju_rotVecQuat(offset,self.specs[index].com,self.data.qpos[address+3:address+7])
            cross=np.empty(3)
            mujoco.mju_cross(cross,world_omega,offset)
            velocity=self.data.qvel[dof:dof+3]+cross
            result.append({'rotationEnergyJ':float(.5*omega@self.specs[index].inertia@omega),'translationEnergyJ':float(.5*self.specs[index].mass*np.dot(velocity,velocity))})
        return result

    def _accumulate_mechanisms(self,dt,kinetic_before):
        touching={kind:set() for kind in ('ground','tip','upper','wall','top')}
        for contact_index in range(self.data.ncon):
            contact=self.data.contact[contact_index]
            geoms=(int(contact.geom1),int(contact.geom2))
            bodies=[int(self.model.geom_bodyid[geom]) for geom in geoms]
            tops=[self._body_to_top.get(body) for body in bodies]
            if tops==[None,None] or bodies[0]==bodies[1]:continue
            force=np.zeros(6)
            mujoco.mj_contactForce(self.model,self.data,contact_index,force)
            if force[0]<=1e-6:continue
            normal=float(force[0])*dt;tangent=float(np.linalg.norm(force[1:3]))*dt
            if tops[0] is not None and tops[1] is not None:
                for top_index in tops:
                    touching['top'].add(top_index)
                    self._mechanism[top_index]['topNormalImpulseNs']+=normal
                    self._mechanism[top_index]['topTangentialImpulseNs']+=tangent
                if self._first_impact is None:
                    self._first_impact={'time':float(self.data.time),'stepStartTime':float(self.data.time-dt),'nativeDt':dt,'topIndices':tops,'roles':[self._geom_roles.get(geom) for geom in geoms],'normalImpulseNs':normal,'tangentialImpulseNs':tangent,'before':kinetic_before,'after':self._kinetic_components(),'note':'Energy changes span one native step and also include gravity/air/ground during that interval; they are not a pure isolated-impact causal decomposition.'}
                continue
            slot=0 if tops[0] is not None else 1
            top_index=tops[slot];static=geoms[1-slot]
            kind='ground' if int(self.model.geom_contype[static])==1 else 'wall' if int(self.model.geom_contype[static])==8 else None
            if kind is None:continue
            touching[kind].add(top_index)
            self._mechanism[top_index][kind+'NormalImpulseNs']+=normal
            self._mechanism[top_index][kind+'TangentialImpulseNs']+=tangent
            if kind=='ground':touching['upper' if geoms[slot] in self._upper_geoms else 'tip'].add(top_index)
        for index,body in enumerate(self.body_ids):
            row=self._mechanism[index]
            for kind,key in [('ground','groundContactSeconds'),('tip','tipContactSeconds'),('upper','upperGroundContactSeconds'),('wall','wallContactSeconds'),('top','topContactSeconds')]:
                if index in touching[kind]:row[key]+=dt
            if index not in touching['ground']:row['noGroundContactSeconds']+=dt
            if self.diagnostics_level=='full':
                lower_gap,upper_gap=self._ground_clearance_bounds_mm(index)
                flight=lower_gap is None or lower_gap>FLIGHT_CLEARANCE_MM
                if flight:
                    row['geometricFlightSeconds']+=dt
                    if index in touching['ground']:row['contactWhileCadClearanceHighSeconds']+=dt
                elif index not in touching['ground']:
                    row['nearSurfaceUnloadedSeconds']+=dt
                if lower_gap is not None:
                    row['peakGroundClearanceLowerBoundMm']=max(row['peakGroundClearanceLowerBoundMm'],lower_gap)
                    row['peakGroundClearanceUpperBoundMm']=max(row['peakGroundClearanceUpperBoundMm'],upper_gap)
            joint=self.model.body_jntadr[body];address=self.model.jnt_qposadr[joint];dof=self.model.jnt_dofadr[joint]
            rotation=np.empty(9);mujoco.mju_quat2Mat(rotation,self.data.qpos[address+3:address+7])
            row['maxTiltDegrees']=max(row['maxTiltDegrees'],math.degrees(math.acos(np.clip(rotation[8],-1,1))))
            omega=self.data.qvel[dof+3:dof+6]
            row['airDissipatedEnergyJ']+=float(np.dot(self.model.dof_damping[dof+3:dof+6],omega*omega))*dt

    def _record_contacts(self):
        for index in range(self.data.ncon):
            contact = self.data.contact[index]
            body1 = int(self.model.geom_bodyid[contact.geom1])
            body2 = int(self.model.geom_bodyid[contact.geom2])
            if body1 not in self._body_to_top or body2 not in self._body_to_top or body1 == body2:
                continue
            pair = tuple(sorted((self._body_to_top[body1], self._body_to_top[body2])))
            if self.data.time - self._last_pairs.get(pair, -100) > .08:
                force = np.zeros(6)
                mujoco.mj_contactForce(self.model, self.data, index, force)
                if force[0] <= 1e-5:
                    continue
                self._last_pairs[pair] = float(self.data.time)
                self.collisions += 1
                for top_index in pair:
                    self._body_collisions[top_index] += 1
                self.events.appendleft({'time': float(self.data.time), 'text': f'陀螺 {"ABCD"[pair[0]]} 与 {"ABCD"[pair[1]]} 三维接触'})

    def snapshot(self) -> dict:
        with self._advance_lock, native_guard():
            return self._snapshot()

    def _snapshot(self) -> dict:
        # mj_step leaves derived poses/velocities at the preceding evaluation.
        # Synchronize them to current qpos/qvel before emitting render frames.
        mujoco.mj_kinematics(self.model,self.data)
        mujoco.mj_comPos(self.model,self.data)
        mujoco.mj_comVel(self.model,self.data)
        bodies = []
        upper_ground_contacts = set()
        ground_contacts = set()
        for contact in self.data.contact[:self.data.ncon]:
            if self.model.geom_bodyid[contact.geom1] == 0 and int(self.model.geom_contype[contact.geom1]) == 1:
                top_index = self._body_to_top.get(int(self.model.geom_bodyid[contact.geom2]))
                if top_index is not None:
                    ground_contacts.add(top_index)
            if self.model.geom_bodyid[contact.geom2] == 0 and int(self.model.geom_contype[contact.geom2]) == 1:
                top_index = self._body_to_top.get(int(self.model.geom_bodyid[contact.geom1]))
                if top_index is not None:
                    ground_contacts.add(top_index)
            if self.model.geom_bodyid[contact.geom1] == 0 and int(contact.geom2) in self._upper_geoms:
                if int(self.model.geom_contype[contact.geom1]) == 1:
                    upper_ground_contacts.add(self._upper_geoms[int(contact.geom2)])
            if self.model.geom_bodyid[contact.geom2] == 0 and int(contact.geom1) in self._upper_geoms:
                if int(self.model.geom_contype[contact.geom2]) == 1:
                    upper_ground_contacts.add(self._upper_geoms[int(contact.geom1)])
        for index, body in enumerate(self.body_ids):
            velocity = np.zeros(6)
            mujoco.mj_objectVelocity(self.model, self.data, mujoco.mjtObj.mjOBJ_BODY, body, velocity, 0)
            rotation = self.data.xmat[body].reshape(3, 3)
            omega = float(np.dot(velocity[:3], rotation[:, 2]))
            rpm = omega * 30 / math.pi
            tilt = math.degrees(math.acos(np.clip(rotation[2, 2], -1, 1)))
            toppled = tilt > 60 or (tilt > 15 and index in upper_ground_contacts)
            if toppled and index not in self._fallen:
                self._fallen.add(index)
                self.events.appendleft({'time': float(self.data.time), 'text': f'陀螺 {"ABCD"[index]} 倾倒，主体/战斗环触地或轴线倾角超过 60°'})
            contact_state = 'upper-body' if index in upper_ground_contacts else 'tip' if index in ground_contacts else 'airborne'
            dof=self.model.jnt_dofadr[self.model.body_jntadr[body]]
            local_omega=self.data.qvel[dof+3:dof+6]
            air_power=-float(np.dot(self.model.dof_damping[dof+3:dof+6],local_omega*local_omega))
            total_rpm=float(np.linalg.norm(velocity[:3])*30/math.pi)
            gap=self._ground_clearance_mm(index) if self.diagnostics_level=='full' else None
            bodies.append({'position': self.data.xpos[body].tolist(), 'quaternion': self.data.xquat[body].tolist(), 'linearVelocity': velocity[3:].tolist(), 'angularVelocity': velocity[:3].tolist(), 'omega': omega, 'rpm': rpm,'totalRpm':total_rpm,'airPowerW':air_power, 'tilt': tilt, 'toppled': toppled, 'contactState': contact_state,'groundClearanceMm':gap,'geometricAirborne':(gap is None or gap>FLIGHT_CLEARANCE_MM) if self.diagnostics_level=='full' else None, 'outOfBounds':bool(self.result and index in self.result['loserIndices']), 'stopped': total_rpm < 30, 'active': bool(total_rpm >= 30 or np.linalg.norm(velocity[3:]) > .02), 'collisions': self._body_collisions[index]})
        mujoco.mj_energyPos(self.model, self.data)
        # mj_step's mass matrix belongs to its preceding position evaluation.
        # Evaluate the free rigid bodies directly at current qpos/qvel instead
        # of changing dynamics caches during an observational snapshot.
        kinetic_energy=sum(sum(row.values()) for row in self._kinetic_components())
        diagnostics = list(dict.fromkeys([*self._parameter_notes, *(note for spec in self.specs for note in spec.notes)]))
        mechanisms=None
        if self.diagnostics_level!='none':
            mechanisms=[dict(row) for row in self._mechanism]
            if self.diagnostics_level!='full':
                for row in mechanisms:
                    for key in ('geometricFlightSeconds','nearSurfaceUnloadedSeconds','contactWhileCadClearanceHighSeconds','peakGroundClearanceLowerBoundMm','peakGroundClearanceUpperBoundMm'):row[key]=None
        effective_precision=self.precision.to_dict()
        effective_precision['integrator']={int(mujoco.mjtIntegrator.mjINT_EULER):'Euler',int(mujoco.mjtIntegrator.mjINT_RK4):'RK4',int(mujoco.mjtIntegrator.mjINT_IMPLICIT):'implicit',int(mujoco.mjtIntegrator.mjINT_IMPLICITFAST):'implicitfast'}[int(self.model.opt.integrator)]
        effective_precision['multiCCD']=not bool(int(self.model.opt.disableflags)&int(mujoco.mjtDisableBit.mjDSBL_MULTICCD))
        effective_precision['nativeCCD']=not bool(int(self.model.opt.disableflags)&int(mujoco.mjtDisableBit.mjDSBL_NATIVECCD))
        return {'time': float(self.data.time), 'bodies': bodies, 'collisions': self.collisions, 'energy': float(self.data.energy[0]+kinetic_energy), 'events': list(self.events), 'result':None if self.result is None else {**self.result,'loserIndices':self.result['loserIndices'].copy()}, 'arena':self.arena.copy(),
                'stats': {'engine': f'MuJoCo {mujoco.__version__}', 'native': True, 'ringOutRule': 'wall-hull-slice-over-rim-v1' if self._ring_out_walls else 'open-arena-com-radius-v1', 'steps': self.steps, 'dt': float(self.model.opt.timestep), 'computeMs': self.last_compute * 1000, 'realTimeFactor': self.last_advanced / self.last_compute if self.last_compute else 0, 'contacts': int(self.data.ncon), 'dofs': int(self.model.nv),'simulationPrecision':effective_precision,'internalRingContactFilter':self._internal_ring_filter.snapshot() if self._internal_ring_filter is not None else disabled_snapshot(self._closed)},
                'assemblies': [{'name': spec.name, 'massKg': spec.mass, 'centerOfMass': spec.com.tolist(), 'inertiaTensor': spec.inertia.tolist(), 'collisionGeoms': len(spec.geoms),'collisionGeometry':spec.collision_info,'components':spec.component_info,'airDrag':self.air_drags[index].to_dict(),'airDragMetadata':{'coefficientBasis':'manual' if spec.air_drag_override is not None else 'uniform-normalized','source':'assembly override' if spec.air_drag_override is not None else 'arena.airDrag / spinDrag',**spec.air_drag_metadata}} for index,spec in enumerate(self.specs)], 'diagnostics': diagnostics,
                'mechanism':{'diagnosticsLevel':self.diagnostics_level,'sampling':'every-native-step' if self.diagnostics_level!='none' else 'disabled','geometryFlightSampled':self.diagnostics_level=='full','flightClearanceThresholdMm':FLIGHT_CLEARANCE_MM,'clearanceMethod':'Original source mesh extreme vertices. Exact flat support, bounded parabolic curvature with exact fallback at the .5mm threshold/arena edge; tessellation/contact margin errors remain. Missing disk overlap counts as flight.','bodies':mechanisms,'firstImpact':self._first_impact}}
