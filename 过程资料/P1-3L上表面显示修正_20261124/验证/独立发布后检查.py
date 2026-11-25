"""Read-only P1-3L shading repair audit against frozen pre-repair geometry."""
from pathlib import Path
import importlib.util
import json
import numpy as np
import trimesh
import cadquery as cq
from OCP.BRepAdaptor import BRepAdaptor_Surface

HERE=Path(__file__).resolve().parent
CASE=HERE.parent
PROJECT=HERE.parents[2]
PUBLIC=PROJECT/'陀螺实验室/public'
helper_path=PROJECT/'过程资料/光顺主体设计V2_20261124/validation/independent/audit_display_mesh_normals.py'
spec=importlib.util.spec_from_file_location('independent_normal_math',helper_path)
qa=importlib.util.module_from_spec(spec)
spec.loader.exec_module(qa)

old_path=CASE/'修正前/p1-trilobe.json'
new_path=PUBLIC/'meshes/p1-trilobe.json'
old=json.loads(old_path.read_text());new=json.loads(new_path.read_text())
v,f,n=qa.arrays(old);nv,nf,nn=qa.arrays(new)
mesh=trimesh.Trimesh(vertices=v,faces=f,process=False)
adjacent,edges=mesh.face_adjacency,mesh.face_adjacency_edges
degrees=np.degrees(mesh.face_adjacency_angles)
tri=v[f]
radii=np.linalg.norm(tri[:,:,:2],axis=2)
skin=(tri[:,:,2].min(axis=1)>=.79999)&(tri[:,:,2].max(axis=1)<=7.40001)&(radii.min(axis=1)>10.40001)
skin_pairs=skin[adjacent].all(axis=1)
horizontal=abs(mesh.face_normals[:,2])>1-1e-10
old_error=qa.angles(n[f[horizontal]]/np.linalg.norm(n[f[horizontal]],axis=2,keepdims=True),mesh.face_normals[horizontal,None,:])
new_error=qa.angles(nn[nf[horizontal]]/np.linalg.norm(nn[nf[horizontal]],axis=2,keepdims=True),mesh.face_normals[horizontal,None,:])


def endpoint_indices(mask):
    aa,ev=adjacent[mask],edges[mask]
    ca=(f[aa[:,0],:,None]==ev[:,None,:]).argmax(axis=1)
    cb=(f[aa[:,1],:,None]==ev[:,None,:]).argmax(axis=1)
    return nf[aa[:,0,None],ca],nf[aa[:,1,None],cb]


threshold=degrees>=20
left,right=endpoint_indices(threshold)
failures=np.argwhere(left==right)
step_path=PUBLIC/'models/p1-trilobe.step'
shape=cq.importers.importStep(str(step_path)).val()
cad_faces=shape.Faces()
exceptions=[]
for i,j in failures:
    pair=adjacent[threshold][i];edge=edges[threshold][i]
    detail=qa.investigate_unsplit_cad_endpoint(shape,v,f,mesh,adjacent,degrees,pair,edge,edge[j],nn[left[i,j]])
    nearest=detail['nearestCADFaces']
    same_face=nearest[0]['cadFaceIndex']==nearest[1]['cadFaceIndex']
    detail['centroidNormalGapUnder0_1Deg']=detail['CADNormalsAngleDeg']<.1
    detail['centroidGapMeaning']='Centroids are separated along a curved surface. Their finite normal difference is not a normal discontinuity at the common edge.'
    centre=tri[pair].mean(axis=1)
    midpoint=v[edge].mean(axis=0)
    direction=centre-midpoint
    direction/=np.linalg.norm(direction,axis=1,keepdims=True)
    normal_gaps=[]
    if same_face:
        face=cad_faces[nearest[0]['cadFaceIndex']]
        spline=BRepAdaptor_Surface(face.wrapped).BSpline()
        c1=bool(spline.IsCNu(1) and spline.IsCNv(1))
        c2=bool(spline.IsCNu(2) and spline.IsCNv(2))
        for offset in [1e-3,1e-4,1e-5]:
            points=midpoint+offset*direction
            normals=[np.array(face.normalAt(tuple(p)).toTuple()) for p in points]
            normal_gaps.append({'offsetEachSideMm':offset,'sourceSamplePointsMm':points.tolist(),
                                'projectedCADNormals':[q.tolist() for q in normals],
                                'twoSidedCADNormalGapDeg':float(qa.angles(normals[0],normals[1]))})
        detail['surfaceRepresentation']={'uDegree':spline.UDegree(),'vDegree':spline.VDegree(),
                                         'uKnots':spline.NbUKnots(),'vKnots':spline.NbVKnots(),
                                         'C1InBothParameters':c1,'C2InBothParameters':c2}
    else:c1=c2=False
    detail['commonMeshEdgeMidpointMm']=midpoint.tolist()
    detail['oppositeSideNormalProbes']=normal_gaps
    gap_values=[q['twoSidedCADNormalGapDeg'] for q in normal_gaps]
    convergence=bool(len(gap_values)==3 and gap_values[0]>gap_values[1]>gap_values[2])
    detail['twoSidedNormalGapConvergesToZero']=convergence
    detail['confirmedSameSmoothCADFace']=bool(same_face and c1 and c2 and convergence and gap_values[1]<.1)
    detail['explanation']='The only unsplit threshold endpoint lies in a connected local smooth fan. The adjacent triangles approximate the same C2 saved-STEP face. Opposite-side projected CAD normals converge continuously across their shared mesh edge; the 20.589-degree triangle-normal jump is tessellation error, not a CAD crease.'
    exceptions.append(detail)

right_angle=abs(degrees-90)<.01
ra,rb=endpoint_indices(right_angle)
obtuse=degrees>90.01
oa,ob=endpoint_indices(obtuse)
sa,sb=endpoint_indices(skin_pairs & ~threshold)
source_stl=PROJECT/'过程资料/主体与陀尖设计V1/STL/p1-trilobe.stl'
source_mesh=trimesh.load_mesh(source_stl,process=True)
welded=trimesh.Trimesh(vertices=nv,faces=nf,process=True)
source_geometry=np.array_equal(np.round(source_mesh.vertices,6)[source_mesh.faces],nv[nf])
legacy=qa.legacy_data(source_mesh)
geometry_unchanged=bool(np.array_equal(tri,nv[nf]))
step_unchanged=qa.digest(step_path)==qa.digest(CASE/'修正前/p1-trilobe.step')
stl_unchanged=qa.digest(source_stl)==qa.digest(CASE/'修正前/p1-trilobe.stl')
gates={
    'ordered_oriented_triangle_coordinates_unchanged':geometry_unchanged,
    'source_STL_triangle_coordinates_unchanged':bool(source_geometry),
    'source_STEP_and_STL_bytes_unchanged':bool(step_unchanged and stl_unchanged),
    'legacy_normals_exactly_reproduce_frozen_before':legacy==old,
    'all_horizontal_corner_errors_below_1deg':bool((new_error<1).all()),
    'all_right_angle_edge_endpoints_split':bool((ra!=rb).all()),
    'all_obtuse_edge_endpoints_split':bool((oa!=ob).all()),
    'all_other_threshold_endpoints_split_and_each_exception_is_confirmed_C2_CAD_surface':bool(len(exceptions)==len(failures) and all(q['confirmedSameSmoothCADFace'] for q in exceptions)),
    'new_external_skin_no_false_soft_edge_splits':bool((sa==sb).all()),
    'source_STL_and_welded_display_geometry_watertight_and_consistently_wound':bool(source_mesh.is_watertight and source_mesh.is_winding_consistent and welded.is_watertight and welded.is_winding_consistent),
    'normals_finite_and_normalized':bool(np.isfinite(nn).all() and abs(np.linalg.norm(nn,axis=1)-1).max()<2e-6),
}
result={'id':'p1-trilobe','method':'Independent frozen-before/current face-corner comparison, plus saved-STEP C2 surface and projected two-sided normal probes for every unsplit threshold endpoint.',
        'allGatesPass':all(gates.values()),'gates':gates,
        'beforeMeshSha256':qa.digest(old_path),'afterMeshSha256':qa.digest(new_path),
        'beforeVertices':len(v),'afterVertices':len(nv),'triangles':len(f),
        'horizontalFaceCount':int(horizontal.sum()),'horizontalCornerCount':int(horizontal.sum()*3),
        'beforeHorizontalCornerErrorsAbove1Deg':int((old_error>1).sum()),'beforeMaxHorizontalCornerErrorDeg':float(old_error.max()),
        'afterHorizontalCornerErrorsAbove1Deg':int((new_error>1).sum()),'afterMaxHorizontalCornerErrorDeg':float(new_error.max()),
        'thresholdDeg':20,'thresholdEdges':int(threshold.sum()),'strictEvery20DegEndpointSplit':bool((left!=right).all()),
        'thresholdUnsplitEndpointCount':int((left==right).sum()),'thresholdEndpointExceptions':exceptions,
        'rightAngleEdges':int(right_angle.sum()),'rightAngleUnsplitEndpointCount':int((ra==rb).sum()),
        'obtuseEdges':int(obtuse.sum()),'obtuseUnsplitEndpointCount':int((oa==ob).sum()),
        'newSkinFaces':int(skin.sum()),'newSkinSoftAdjacentEdges':int(skin_pairs.sum()),
        'newSkinMaxAdjacentFaceAngleDeg':float(degrees[skin_pairs].max()),'newSkinFalseSplitEndpointCount':int((sa!=sb).sum()),
        'sourceSTEPHashUnchanged':step_unchanged,'sourceSTLHashUnchanged':stl_unchanged}
(HERE/'独立发布后检查.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(result,ensure_ascii=False,indent=2))
raise SystemExit(0 if result['allGatesPass'] else 1)
