"""CAD-to-rigid-body conversion. Catalog coordinates are mm, engine units SI."""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import hashlib
from pathlib import Path
from typing import Any

import mujoco
import numpy as np
from scipy.spatial import ConvexHull

from .collision import CollisionOptions, decompose, source_hash
from .radial_contact import radial_layers
from .partitions import partitioned_decompose
from .drag import AirDrag
from .loft_contact import cad_loft_decompose


def rotation_xyz(degrees: list[float]) -> np.ndarray:
    """Match Three.js Euler(..., 'XYZ'): Rx @ Ry @ Rz."""
    x, y, z = np.deg2rad(np.asarray(degrees, dtype=float))
    cx, cy, cz, sx, sy, sz = np.cos(x), np.cos(y), np.cos(z), np.sin(x), np.sin(y), np.sin(z)
    return np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]]) @ np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]]) @ np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])


def quaternion(matrix: np.ndarray) -> np.ndarray:
    result = np.empty(4)
    mujoco.mju_mat2Quat(result, np.asarray(matrix, dtype=float).reshape(9))
    return result


@dataclass
class RigidSpec:
    name: str
    mass: float
    com: np.ndarray
    inertia: np.ndarray
    geoms: list[dict[str, Any]]
    support_vertices: np.ndarray
    notes: list[str] = field(default_factory=list)
    collision_info: list[dict] = field(default_factory=list)
    component_info: list[dict] = field(default_factory=list)
    support_adjacency: tuple[np.ndarray,np.ndarray] | None = None
    air_drag_override: dict | None = None
    air_drag_metadata: dict = field(default_factory=dict)


def support_envelope(points):
    """Exact source-point convex support envelope and its edge adjacency."""
    points=np.asarray(points,dtype=float)
    hull=ConvexHull(points)
    mapping=np.full(len(points),-1,dtype=np.int32)
    mapping[hull.vertices]=np.arange(len(hull.vertices))
    triangles=mapping[hull.simplices]
    edges=np.concatenate([triangles[:,[0,1]],triangles[:,[1,2]],triangles[:,[2,0]]])
    edges=np.unique(np.sort(edges,axis=1),axis=0)
    directed=np.concatenate([edges,edges[:,::-1]])
    directed=directed[np.argsort(directed[:,0],kind='stable')]
    counts=np.bincount(directed[:,0],minlength=len(hull.vertices))
    offsets=np.concatenate([[0],np.cumsum(counts)])
    return points[hull.vertices],(offsets,directed[:,1])


def clip_mesh(vertices: np.ndarray, faces: np.ndarray, height: float, above: bool) -> tuple[np.ndarray, np.ndarray]:
    """Clip each triangle against source Z. MuJoCo closes the resulting convex hull."""
    output: list[np.ndarray] = []
    triangles: list[list[int]] = []
    sign = 1 if above else -1
    for face in faces:
        polygon = [vertices[int(index)] for index in face]
        clipped: list[np.ndarray] = []
        for index, p in enumerate(polygon):
            q = polygon[(index + 1) % len(polygon)]
            pin, qin = sign * (p[2] - height) >= -1e-9, sign * (q[2] - height) >= -1e-9
            if pin:
                clipped.append(p)
            if pin != qin:
                clipped.append(p + (q - p) * ((height - p[2]) / (q[2] - p[2])))
        if len(clipped) >= 3:
            start = len(output)
            output.extend(clipped)
            triangles.extend([[start, start + index, start + index + 1] for index in range(1, len(clipped) - 1)])
    return np.asarray(output, dtype=float).reshape(-1, 3), np.asarray(triangles, dtype=int).reshape(-1, 3)


class AssemblyLibrary:
    def __init__(self, public_root: Path, custom_parts: list[dict] | None = None, collision_options: dict | CollisionOptions | None = None, research_manifests: list[Path] | None = None):
        self.root = public_root.resolve()
        self._input_assets: dict[Path,bytes]={}
        catalog = json.loads(self._asset_bytes(self.root/'catalog.json'))
        self.parts = {part['id']: part for part in catalog['parts']}
        self.custom: dict[str, dict] = {}
        if isinstance(collision_options,dict) and not isinstance(collision_options.get('useCadPartitions',False),bool):
            raise ValueError('collisionGeometry.useCadPartitions 必须为布尔值。')
        self.use_cad_partitions=bool(collision_options.get('useCadPartitions',False)) if isinstance(collision_options,dict) else False
        self.collision_options=collision_options if isinstance(collision_options,CollisionOptions) else CollisionOptions.parse(collision_options)
        self._mesh_cache: dict[str,tuple[np.ndarray,np.ndarray]]={}
        self._research_entries={}
        for manifest_path in research_manifests or []:
            manifest_path=Path(manifest_path).resolve()
            manifest=json.loads(self._asset_bytes(manifest_path))
            for entry in manifest['parts']:
                part=entry['definition']
                if part['id'] in self.parts:
                    raise ValueError(f"研究清单不能覆盖已有零件 {part['id']}。")
                self.parts[part['id']]=part
                self._research_entries[part['id']]=(manifest_path.parent,entry)
        metadata_file = self.root / 'tip-contact-metadata.json'
        if metadata_file.exists():
            metadata = json.loads(self._asset_bytes(metadata_file))
            if isinstance(metadata, dict):
                for part_id, tip in metadata.items():
                    if part_id in self.parts:
                        self.parts[part_id].setdefault('tipContact', tip)
        for entry in custom_parts or []:
            part = entry['definition']
            if not str(part.get('id', '')).startswith('custom-'):
                raise ValueError('自定义零件 ID 必须以 custom- 开头。')
            self.parts[part['id']] = part
            self.custom[part['id']] = entry['mesh']

    def mesh(self, part: dict) -> tuple[np.ndarray, np.ndarray]:
        if part['id'] in self._mesh_cache:
            return self._mesh_cache[part['id']]
        if part['id'] in self._research_entries:
            root,entry=self._research_entries[part['id']]
            mesh=self._research_mesh(root,entry['meshPath'],part.get('meshSha256'))
        elif part['id'] in self.custom:
            mesh = self.custom[part['id']]
        else:
            mesh = self._public_mesh(part['meshUrl'], part.get('meshSha256'))
        vertices = np.asarray(mesh['positions'], dtype=float).reshape(-1, 3)
        faces = np.asarray(mesh['indices'], dtype=int).reshape(-1, 3)
        if len(vertices) < 4 or len(faces) < 4 or not np.isfinite(vertices).all():
            raise ValueError(f"{part['name']} 没有可用于三维碰撞的有效网格。")
        if faces.min() < 0 or faces.max() >= len(vertices) or len(vertices) > 800_000:
            raise ValueError('网格三角索引无效或超过本地模拟上限。')
        vertices.setflags(write=False)
        faces.setflags(write=False)
        self._mesh_cache[part['id']]=(vertices,faces)
        return vertices, faces

    def _asset_bytes(self,path):
        path=Path(path).resolve()
        if path not in self._input_assets:
            self._input_assets[path]=path.read_bytes()
        return self._input_assets[path]

    def input_assets(self):
        """The exact bytes used by this immutable library, not later disk edits."""
        return dict(self._input_assets)

    def _research_mesh(self,root,path,expected_hash=None):
        target=(root/path).resolve()
        if not target.is_relative_to(root):
            raise ValueError('研究网格路径越出清单目录。')
        raw=self._asset_bytes(target)
        if expected_hash and hashlib.sha256(raw).hexdigest()!=expected_hash:
            raise ValueError(f'研究网格哈希与清单不一致：{path}')
        return json.loads(raw)

    def _public_mesh(self, url, expected_hash=None):
        url=str(url)
        if not url.startswith('/meshes/') or '..' in Path(url).parts:
            raise ValueError('内置接触网格必须来自本地 /meshes/ 目录。')
        path=(self.root/url.lstrip('/')).resolve()
        mesh_root=(self.root/'meshes').resolve()
        if not path.is_relative_to(mesh_root):
            raise ValueError('接触网格路径越出本地 meshes 目录。')
        raw=self._asset_bytes(path)
        if expected_hash and hashlib.sha256(raw).hexdigest()!=expected_hash:
            raise ValueError(f'接触网格哈希与目录不一致：{url}')
        return json.loads(raw)

    def _contact_mesh(self, part_id, component):
        if not component.get('sha256'):
            raise ValueError('复合接触网格必须提供 SHA-256，避免模型更新后仍使用旧碰撞数据。')
        if part_id in self._research_entries:
            root,_=self._research_entries[part_id]
            return self._research_mesh(root,component['meshPath'],component['sha256'])
        return self._public_mesh(component['meshPath'],component['sha256'])

    def assemble(self, config: dict) -> RigidSpec:
        density = float(config.get('density', 1.24))
        if not np.isfinite(density) or not .05 <= density <= 25:
            raise ValueError('材料密度必须在 0.05–25 g/cm³ 之间。')
        components, geoms, support, notes, collision_info, component_info = [], [], [], [], [], []
        overrides=config.get('massOverridesG') or {}
        selections = dict(config.get('selections', {}))
        if selections.get('ring') == 'p2-as3047':
            selections.update(ring='p2-as3047-grooved', weight='skf-as3047-pair')
        if selections.get('weight'):
            ring = self.parts.get(selections.get('ring'), {})
            if (selections['weight'] != 'skf-as3047-pair' or not ring.get('originalRingId')
                    or ring['id'] in self.custom):
                raise ValueError('SKF AS3047 两片钢片只能装在对应的双片槽战斗环内。')
        for role in ('body', 'ring', 'cap', 'tip', 'lock', 'weight'):
            part_id = selections.get(role)
            if not part_id:
                continue
            if part_id not in self.parts:
                raise ValueError(f'本机后端找不到零件 {part_id}，请附带自定义零件网格。')
            part = self.parts[part_id]
            if (role == 'weight') != (part.get('role') == 'weight'):
                raise ValueError('钢片只能通过配重装配槽安装。')
            placement_role = 'ring' if role == 'weight' else role
            transform = config.get('transforms', {}).get(placement_role, part['defaultTransform'])
            r = rotation_xyz(transform['rotation'])
            t = np.asarray(transform['position'], dtype=float)
            if not np.isfinite(r).all() or not np.isfinite(t).all() or np.linalg.norm(t) > 5000:
                raise ValueError('装配变换无效或超过 5 m。')
            volume=float(part['volumeMm3'])
            reference = part.get('nominalMaterials') if part_id not in self.custom else None
            material_density = part['densityGcm3'] if role == 'weight' else density
            uniform_mass = reference['massG'] * .001 if reference else volume * material_density * 1.e-6
            measured=overrides.get(part_id)
            mass=uniform_mass
            if measured is not None:
                measured=float(measured)
                if not np.isfinite(measured) or not .05<=measured<=1000:
                    raise ValueError('单件称重校准必须为 0.05–1000 g。')
                mass=measured*.001
                notes.append(f"{part['name']} 采用称重 {measured:g} g；惯量按 CAD 质量分布同比缩放，不代表打印填充的精确质量分布。")
            source_center = reference['centerOfMassMm'] if reference else part['centerOfMass']
            center = (r @ np.asarray(source_center, dtype=float) + t) * .001
            tensor = reference['inertiaGmm2'] if reference else part.get('inertiaTensorMm5')
            if tensor is None:
                size = np.asarray(part['dimensions'], dtype=float)
                tensor = np.diag([float(part['volumeMm3']) * (size[(axis + 1) % 3] ** 2 + size[(axis + 2) % 3] ** 2) / 12 for axis in range(3)])
                notes.append(f"{part['name']} 缺少完整惯量，采用均匀外包盒估算。")
            normalization = reference['massG'] if reference else volume
            inertia = r @ np.asarray(tensor, dtype=float) @ r.T * (mass / normalization) * 1.e-6
            components.append((mass, center, inertia))
            component_info.append({'partId':part_id,'role':role,'cadVolumeMm3':volume,'densityGPerCm3':uniform_mass * 1.e6 / volume,'uniformCadMassG':uniform_mass*1000,'massG':mass*1000,'massSource':'measured-override' if measured is not None else ('cad-multi-material' if reference else 'cad-uniform-density'),'sourceCenterOfMassMm':source_center,'assemblyCenterOfMass':center.tolist(),'assemblyCentralInertiaTensor':inertia.tolist(),'inertiaAssumption':'CAD central tensor scaled uniformly to the selected mass; printed infill distribution is not measured.'})
            if role == 'weight':
                # Both washers are inside the ring's contact envelope. Their
                # mass and full tensor join the rigid body once, with no extra hull.
                continue
            vertices, faces = self.mesh(part)
            assembled = (vertices @ r.T + t) * .001
            support.append(assembled)
            tip = part.get('tipContact')
            if role == 'tip' and tip:
                profile = tip.get('profile')
                if profile == 'sphere':
                    height = float(tip['capMaxZMm'])
                    for above in (True, False):
                        vv, ff = clip_mesh(vertices, faces, height, above)
                        if len(ff) >= 4:
                            geoms.append({'type': 'mesh', 'vertices': (vv @ r.T + t) * .001, 'faces': ff, 'name': f'{role}_{"upper" if above else "cap"}', 'analyticBackup': not above})
                    center_source = np.asarray(tip['sphereCenterMm'], dtype=float)
                    geoms.append({'type': 'sphere', 'pos': (r @ center_source + t) * .001, 'size': [float(tip['radiusMm']) * .001], 'name': 'analytic_tip', 'groundOnly': True,
                                  'clip': {'rotation': r, 'sourceCenter': center_source * .001, 'maxZ': height * .001}})
                elif profile == 'flat':
                    height = float(tip['capMaxZMm'])
                    bottom = float(tip['lowestZMm'])
                    vv, ff = clip_mesh(vertices, faces, height, True)
                    geoms.append({'type': 'mesh', 'vertices': (vv @ r.T + t) * .001, 'faces': ff, 'name': 'tip_upper'})
                    geoms.append({'type': 'cylinder', 'pos': (r @ np.array([0., 0., (height + bottom) / 2]) + t) * .001, 'quat': quaternion(r), 'size': [float(tip['flatRadiusMm']) * .001, (height - bottom) * .0005], 'name': 'flat_tip'})
                elif profile=='mesh':
                    components_metadata=part.get('nativeContactMeshes')
                    if not components_metadata or part_id in self.custom:
                        raise ValueError('复合陀尖需要本地目录中的闭合 upper/foot 接触网格；不能静默替换为单球或整个底座凸包。')
                    for contact_component in components_metadata:
                        data=self._contact_mesh(part_id,contact_component)
                        vv=np.asarray(data['positions'],dtype=float).reshape(-1,3)
                        ff=np.asarray(data['indices'],dtype=np.int32).reshape(-1,3)
                        if contact_component['name']=='upper':
                            geoms.append({'type':'mesh','vertices':(vv@r.T+t)*.001,'faces':ff,'name':'tip_upper'})
                        elif contact_component['name']=='foot':
                            if part.get('nativeContactRadialProfile'):
                                pieces,report=radial_layers(part['nativeContactRadialProfile'])
                            else:
                                foot_options=CollisionOptions(method='coacd',quality='study',concavity=.005,max_pieces=64,max_vertices=128,resolution=3000,iterations=120,seed=0)
                                pieces,report=decompose(vv,ff,foot_options)
                            for index,(pv,pf) in enumerate(pieces):
                                geoms.append({'type':'mesh','vertices':(pv@r.T+t)*.001,'faces':pf,'name':'compound_foot','sourcePartId':part_id,'convexPiece':index})
                            collision_info.append({'partId':part_id,'role':'tip','component':'foot','cadVolumeMm3':contact_component.get('volumeMm3'),'sourceHash':source_hash(vv,ff),**report})
                        else:
                            raise ValueError('复合陀尖接触组件只能为 upper 或 foot。')
                    notes.append(f"{part['name']} 使用独立分层的真实复合接触脚；中心球、外环/肩部均参与接地，水平跃变没有跨层凸填充，质量仍来自原 CAD。")
                else:
                    raise ValueError(f'不支持的陀尖接触类型：{profile}')
            else:
                if self.collision_options.method in ('coacd','cad-loft') and role in self.collision_options.roles:
                    partitions=part.get('nativeCollisionPartitions') or part.get('nativeContactMeshes')
                    if self.collision_options.method=='cad-loft':
                        descriptor=part.get('nativeOuterLoftProfile')
                        if not descriptor:
                            raise ValueError(f"{part['name']} 尚无经过CAD验证的外带Loft截面；cad-loft不能猜测STL或静默回退。")
                        if descriptor.get('profilePath'):
                            profile=self._contact_mesh(part_id,{'meshPath':descriptor['profilePath'],'sha256':descriptor['sha256']})
                        else:profile=descriptor
                        center_descriptor=descriptor.get('centerMesh') or profile.get('centerMesh')
                        if not center_descriptor:raise ValueError('CAD外带剖面必须附有同一源零件的闭合中心网格。')
                        data=self._contact_mesh(part_id,center_descriptor)
                        center=(np.asarray(data['positions'],dtype=float).reshape(-1,3),np.asarray(data['indices'],dtype=np.int32).reshape(-1,3))
                        pieces,report=cad_loft_decompose(profile,center,self.collision_options)
                        if descriptor.get('validationSha256'):
                            report['sourceCadValidation']=self._contact_mesh(part_id,{'meshPath':descriptor['validationPath'],'sha256':descriptor['validationSha256']})
                        if descriptor.get('centerEquivalenceSha256'):
                            report['sourceCenterCadEquivalence']=self._contact_mesh(part_id,{'meshPath':descriptor['centerEquivalencePath'],'sha256':descriptor['centerEquivalenceSha256']})
                            report['canonicalCenterPartId']=center_descriptor.get('canonicalSourcePartId')
                    elif self.use_cad_partitions and partitions:
                        loaded=[]
                        for component in partitions:
                            data=self._contact_mesh(part_id,component)
                            vv=np.asarray(data['positions'],dtype=float).reshape(-1,3)
                            ff=np.asarray(data['indices'],dtype=np.int32).reshape(-1,3)
                            loaded.append((component,vv,ff))
                        pieces,report=partitioned_decompose(loaded,self.collision_options)
                    else:
                        pieces,report=decompose(vertices,faces,self.collision_options)
                    for index,(vv,ff) in enumerate(pieces):
                        geoms.append({'type':'mesh','vertices':(vv@r.T+t)*.001,'faces':ff,'name':role,'sourcePartId':part_id,'convexPiece':index})
                    collision_info.append({'partId':part_id,'role':role,'cadVolumeMm3':volume,'sourceHash':source_hash(vertices,faces),**report})
                    notes.append(f"{part['name']} 使用 {report['method']} {len(pieces)} 块接触几何，质量与完整惯量保持 CAD/称重校准值。")
                else:
                    geoms.append({'type': 'mesh', 'vertices': assembled, 'faces': faces, 'name': role})
                    collision_info.append({'partId':part_id,'role':role,'method':'convex','pieces':1,'sourceHash':source_hash(vertices,faces),'maxHullVertices':160})
                if role == 'tip':
                    notes.append(f"{part['name']} 为原始底座几何，没有附加解析陀尖。")
            if part.get('geometryEstimated'):
                notes.append(f"{part['name']} 的质量和惯量为导入时的几何估算。")
        if not components:
            raise ValueError('装配没有任何可模拟的零件。')
        total_mass = sum(value[0] for value in components)
        if not .00001 <= total_mass <= 10:
            raise ValueError('装配质量必须在 0.01 g–10 kg 之间。')
        com = sum(mass * center for mass, center, _ in components) / total_mass
        total_inertia = np.zeros((3, 3))
        for mass, center, inertia in components:
            delta = center - com
            total_inertia += inertia + mass * (np.dot(delta, delta) * np.eye(3) - np.outer(delta, delta))
        values = np.linalg.eigvalsh(total_inertia)
        if not np.isfinite(values).all() or min(values) <= 0 or max(values) >= sum(values) - max(values) + 1e-14:
            raise ValueError('装配的完整惯量张量无效，请检查导入网格物性。')
        notes.append('碰撞近似策略和孔隙探针结果记录在 collisionGeometry；凸分解不改变 CAD 质量/惯量，陀尖另行按真实接触段分体。')
        all_support=np.concatenate(support)
        # Every launch/flat-plane/parabolic-floor extremum is attained at an
        # extreme vertex. Remove interior points without replacing the source
        # support envelope by an approximate contact hull.
        extreme,adjacency=support_envelope(all_support)
        air_override=config.get('airDragOverride')
        if air_override is not None:
            AirDrag.parse(air_override,0.)
            air_override=dict(air_override)
        air_metadata=dict(config.get('airDragMetadata') or {})
        return RigidSpec(str(config.get('name', '陀螺')), total_mass, com, total_inertia, geoms, extreme, notes, collision_info, component_info,adjacency,air_override,air_metadata)
