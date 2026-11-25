"""Independent mesh-to-rebuilt-CAD validation, in millimetres.

Surface distances are sampled estimates, not a certified Hausdorff bound.
No ICP or scaling is applied: only the previously fitted axis translation.
"""
from pathlib import Path
import argparse,hashlib,json,time
import numpy as np
import trimesh
from shapely.geometry import Polygon
from shapely.ops import unary_union

OUT=Path(__file__).resolve().parent
ROOT=OUT.parent
MANIFEST=json.loads((OUT/'reference'/'source_manifest.json').read_text())


def source_mesh(part):
    meta=MANIFEST[part-1]
    path=OUT/'reference'/meta['reference_file']
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    assert digest==meta['source_sha256'],'Reference STL has changed'
    mesh=trimesh.load_mesh(path)
    origin=np.array(meta['original_origin_mm'],dtype=float)
    mesh.apply_translation(-origin)
    original_path=ROOT/'战斗陀螺_stls'/meta['original_source']
    if original_path.exists():
        assert hashlib.sha256(original_path.read_bytes()).hexdigest()==digest,'Original STL has changed'
    return mesh,{'source':meta['original_source'],'source_sha256':digest,'original_origin_mm':origin.tolist()}


def closest(mesh,points):
    distances=[]
    for chunk in np.array_split(points,max(1,int(np.ceil(len(points)/750)))):
        distances.extend(trimesh.proximity.closest_point(mesh,chunk)[1])
    return np.array(distances)


def stats(distances,points):
    order=np.argsort(distances)[-12:][::-1]
    return dict(count=len(distances),mean_mm=float(np.mean(distances)),
                rms_mm=float(np.sqrt(np.mean(distances**2))),
                p95_mm=float(np.percentile(distances,95)),p99_mm=float(np.percentile(distances,99)),
                max_mm=float(np.max(distances)),worst_points_mm=points[order].tolist(),
                worst_distances_mm=distances[order].tolist())


def probe_points(mesh,count,seed):
    # Small faces can be missed by area-weighted random samples alone. Include
    # every triangle centroid and every unique edge midpoint as well.
    return np.vstack([mesh.vertices,mesh.triangles_center,
                      mesh.vertices[mesh.edges_unique].mean(axis=1),
                      trimesh.sample.sample_surface(mesh,count,seed=seed)[0]])


def section(mesh,axis,value):
    origin=np.zeros(3);origin[axis]=value
    normal=np.eye(3)[axis]
    path=mesh.section(plane_origin=origin,plane_normal=normal)
    shape=Polygon()
    if path is None:return shape
    keep=[a for a in range(3) if a!=axis]
    for curve in path.discrete:
        if np.linalg.norm(curve[0]-curve[-1])>1e-5:
            raise ValueError('Open validation section')
        poly=Polygon(curve[:,keep])
        if not poly.is_valid:poly=poly.buffer(0)
        shape=shape.symmetric_difference(poly)
    if shape.geom_type=='MultiPolygon':
        shape=unary_union([p for p in shape.geoms if p.area>1e-9])
    return shape


def section_levels(part,height):
    meta=MANIFEST[part-1]
    # Probe either side of every extracted transition as well as evenly spaced
    # sections. Avoid coincident faces exactly on a transition plane.
    levels=list(np.linspace(.013,height-.013,51))
    transitions=[row['nominal_z_mm'] if isinstance(row,dict) else row for row in meta.get('z_levels',[])]
    levels.extend(z+eps for z in transitions for eps in [-.013,.013])
    # Shift a regularly spaced probe if it lands directly on a design step.
    levels=[z+.0037 if any(abs(z-t)<.001 for t in transitions) else z for z in levels]
    return sorted(set(round(float(z),6) for z in levels if .005<z<height-.005))


def run(part,samples=20000):
    start=time.monotonic()
    original,meta=source_mesh(part)
    rebuilt=trimesh.load_mesh(OUT/'STL'/f'part_{part:02}_rebuilt.stl')
    assert original.is_watertight and original.is_winding_consistent
    assert rebuilt.is_watertight and rebuilt.is_winding_consistent
    build=json.loads((OUT/'validation'/f'part_{part:02}_build.json').read_text())
    source_points=probe_points(original,samples,600+part)
    cad_points=probe_points(rebuilt,samples,700+part)
    local_probe_count=0
    if part==1:
        # The section comparison identified four tiny cam transition cusps.
        # Densely probe their incident source triangles; random sampling alone
        # undersamples these very small areas.
        radius=np.linalg.norm(original.vertices[:,:2],axis=1)
        cusp=(radius>7.35)&(radius<8.8)&(original.vertices[:,2]>3.97)&(original.vertices[:,2]<3.999)
        triangles=original.triangles[np.any(cusp[original.faces],axis=1)]
        weights=np.array([(i/50,j/50,1-(i+j)/50) for i in range(51) for j in range(51-i)])
        local=np.einsum('ij,kjl->kil',weights,triangles).reshape(-1,3)
        local_probe_count=len(local);source_points=np.vstack([source_points,local])
    dsource=closest(rebuilt,source_points);dcad=closest(original,cad_points)
    a=stats(dsource,source_points);b=stats(dcad,cad_points)
    rows=[]
    planes=[(2,z) for z in section_levels(part,original.extents[2])]
    planes.extend((axis,v) for axis in [0,1] for v in [-5.013,-2.513,-.013,.013,2.513,5.013])
    for axis,value in planes:
        s=section(original,axis,value);c=section(rebuilt,axis,value)
        if s.is_empty and c.is_empty:continue
        haus=float(s.boundary.hausdorff_distance(c.boundary))
        rows.append(dict(axis='XYZ'[axis],coordinate_mm=value,source_area_mm2=s.area,
                         cad_area_mm2=c.area,symmetric_difference_area_mm2=s.symmetric_difference(c).area,
                         boundary_hausdorff_mm=haus))
    report=dict(part=part,units='mm',**meta,source_hash_unchanged=True,
                cad=build,source_volume_mm3=float(original.volume),source_surface_area_mm2=float(original.area),
                source_extents_mm=original.extents.tolist(),
                dimensions_difference_cad_minus_mesh_mm=(np.array(build['dimensions_xyz_mm'])-original.extents).tolist(),
                volume_difference_percent=100*(build['volume_mm3']/original.volume-1),
                area_difference_percent=100*(build['surface_area_mm2']/original.area-1),
                source_to_cad=a,cad_to_source=b,sampled_symmetric_max_mm=max(a['max_mm'],b['max_mm']),
                sections=rows,section_count=len(rows),targeted_small_feature_probe_count=local_probe_count,
                max_section_boundary_distance_mm=max(row['boundary_hausdorff_mm'] for row in rows),
                max_section_symmetric_difference_area_mm2=max(row['symmetric_difference_area_mm2'] for row in rows),
                method=f'All mesh vertices, triangle centroids, unique edge midpoints, plus {samples} '
                       'area-weighted random points on each surface; '
                       'CAD exported with absolute linear deflection 0.0005 mm and angular deflection 0.03 rad. '
                       'Only the recorded fitted-axis translation is used, without scaling or ICP. '
                       'Dense horizontal and selected vertical mesh sections are compared independently. '
                       'Part 1 additionally uses a 50-division barycentric grid on source triangles incident to the four cam cusps.',
                limitation='Sampled distances to triangulated surfaces are estimates, not a certified continuous Hausdorff bound or a manufacturing tolerance.',
                elapsed_seconds=time.monotonic()-start)
    (OUT/'validation'/f'part_{part:02}_geometry.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    np.savez_compressed(OUT/'validation'/f'part_{part:02}_distances.npz',source_points=source_points,source_distances=dsource,cad_points=cad_points,cad_distances=dcad)
    print(json.dumps({k:report[k] for k in ['part','sampled_symmetric_max_mm','max_section_boundary_distance_mm','volume_difference_percent','elapsed_seconds']}),flush=True)
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('parts',nargs='*',type=int);parser.add_argument('--samples',type=int,default=20000)
    args=parser.parse_args()
    for n in args.parts or range(1,7):run(n,args.samples)
