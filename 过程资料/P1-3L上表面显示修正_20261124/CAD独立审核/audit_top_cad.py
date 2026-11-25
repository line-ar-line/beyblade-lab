#!/usr/bin/env python3
"""Read-only audit of frozen real STEP and the original published display mesh."""
from pathlib import Path
from collections import Counter
import ast,hashlib,json,math
import numpy as np,cadquery as cq,trimesh
from OCP.BRepAdaptor import BRepAdaptor_Surface,BRepAdaptor_Curve
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
HERE=Path(__file__).resolve().parent
INPUT=HERE/'审核输入'
PROJECT=HERE.parents[2]

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def volume(s):
 if not s.Solids():return 0.
 p=GProp_GProps();BRepGProp.VolumeProperties_s(s.wrapped,p,1e-9,False,False)
 return abs(float(p.Mass()))
def fingerprint(f):
 return (round(f.Center().z,8),round(f.Area(),7),tuple(sorted((e.geomType(),round(e.Length(),7),round(BRepAdaptor_Curve(e.wrapped).Circle().Radius(),7) if e.geomType()=='CIRCLE' else 0.) for e in f.Edges())))
def top_planes(s):
 return [(i,f) for i,f in enumerate(s.Faces()) if f.geomType()=='PLANE' and f.normalAt().z>.99999 and f.Center().z>=11.8-1e-6]

def planes_and_circles(s):
 rows=[];arcs=[]
 for index,face in top_planes(s):
  plane=BRepAdaptor_Surface(face.wrapped).Plane();normal=plane.Axis().Direction();circles=[]
  for edge in face.Edges():
   ad=BRepAdaptor_Curve(edge.wrapped)
   if edge.geomType()!='CIRCLE':continue
   circle=ad.Circle();c=circle.Location();x=circle.Position().XDirection();y=circle.Position().YDirection()
   arc={'faceIndex':index,'planeZMm':face.Center().z,'radiusMm':circle.Radius(),
        'centerMm':[c.X(),c.Y(),c.Z()],'axisX':[x.X(),x.Y(),x.Z()],'axisY':[y.X(),y.Y(),y.Z()],
        'parameterRange':[ad.FirstParameter(),ad.LastParameter()],'lengthMm':edge.Length()}
   circles.append(arc);arcs.append(arc)
  rows.append({'faceIndex':index,'surfaceType':'PLANE','zMm':face.Center().z,'areaMm2':face.Area(),
               'normal':face.normalAt().toTuple(),'principalCurvaturesPerMm':[0.,0.],
               'edgeTypes':dict(Counter(e.geomType() for e in face.Edges())),
               'circleRadiiMm':sorted(set(round(a['radiusMm'],9) for a in circles))})
 return rows,arcs

def mesh_plane_normals(vertices,faces,normals):
 tri=vertices[faces];cross=np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]);area=np.linalg.norm(cross,axis=1)/2
 fn=cross/np.maximum(2*area[:,None],1e-12);rows=[]
 for z in [11.8,12.,13.,16.1,17.1]:
  selected=(np.max(abs(tri[:,:,2]-z),axis=1)<2e-6)&(fn[:,2]>.99999)
  ids=np.unique(faces[selected].ravel());n=normals[ids]
  angle=np.degrees(np.arccos(np.clip(n[:,2]/np.linalg.norm(n,axis=1),-1,1)))
  cn=normals[faces[selected]];ca=np.degrees(np.arccos(np.clip(cn[:,:,2]/np.linalg.norm(cn,axis=2),-1,1)))
  row={'planeZMm':z,'triangleCount':int(sum(selected)),'areaMm2':float(sum(area[selected])),
       'vertexCount':len(ids),'minDisplayNormalAngleDeg':float(min(angle)),'maxDisplayNormalAngleDeg':float(max(angle)),
       'meanDisplayNormalAngleDeg':float(np.mean(angle)),'verticesOver1deg':int(sum(angle>1)),
       'trianglesAnyCornerOver1deg':int(sum(np.any(ca>1,axis=1))),
       'geometryTriangleNormalMaxErrorDeg':float(max(np.degrees(np.arccos(np.clip(fn[selected,2],-1,1)))))}
  rows.append(row)
 return rows

def chord_errors(v,f,arcs):
 tri=v[f];cross=np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]);norm=np.linalg.norm(cross,axis=1);nz=cross[:,2]/np.maximum(norm,1e-12)
 results=[]
 for z in sorted(set(round(a['planeZMm'],6) for a in arcs)):
  mask=(np.max(abs(tri[:,:,2]-z),axis=1)<2e-6)&(nz>.99999)
  selected=f[mask];edges=np.sort(np.vstack([selected[:,[0,1]],selected[:,[1,2]],selected[:,[2,0]]]),axis=1)
  unique,counts=np.unique(edges,axis=0,return_counts=True);boundary=unique[counts==1]
  per_radius={}
  for a in [a for a in arcs if abs(a['planeZMm']-z)<1e-6]:
   center=np.array(a['centerMm']);x=np.array(a['axisX']);y=np.array(a['axisY']);r=a['radiusMm'];lo,hi=a['parameterRange']
   for edge in boundary:
    p,q=v[edge]-center
    if abs(np.linalg.norm(p)-r)>2e-5 or abs(np.linalg.norm(q)-r)>2e-5:continue
    # Both endpoint angles and their short-arc midpoint must lie on this exact
    # trimmed CAD arc; this excludes diagonals crossing gaps in the top outline.
    mid=p/np.linalg.norm(p)+q/np.linalg.norm(q)
    if np.linalg.norm(mid)<1e-12:continue
    values=[]
    for point in [p,q,mid]:
     angle=math.atan2(float(point@y),float(point@x))
     candidates=[angle+2*math.pi*k for k in range(-2,4)]
     valid=[u for u in candidates if lo-1e-5<=u<=hi+1e-5]
     values.append(valid)
    if not all(values):continue
    chord=float(np.linalg.norm(p-q));theta=2*math.asin(min(1,chord/(2*r)));sag=r*(1-math.cos(theta/2))
    key=round(r,7);bucket=per_radius.setdefault(key,{})
    bucket[tuple(edge.tolist())]={'chordMm':chord,'angleDeg':math.degrees(theta),'sagittaMm':sag}
  for radius,bucket in per_radius.items():
   values=list(bucket.values())
   results.append({'planeZMm':z,'radiusMm':radius,'boundaryChordCount':len(values),
                   'maxChordLengthMm':max(a['chordMm'] for a in values),
                   'maxArcAnglePerChordDeg':max(a['angleDeg'] for a in values),
                   'maxCircleChordSagittaMm':max(a['sagittaMm'] for a in values)})
 return results

def main():
 source=INPUT/'主库P1-3L.step';baseline=INPUT/'打印基准P1.step';published=INPUT/'网页P1-3L.step'
 shape=cq.importers.importStep(str(source)).val();base=cq.importers.importStep(str(baseline)).val()
 mask=cq.Solid.makeBox(100,100,20,V:=cq.Vector(-50,-50,7.4))
 x,y=base.intersect(mask),shape.intersect(mask)
 diff={'baselineMinusP1TrilobeMm3':volume(x.cut(y)),'P1TrilobeMinusBaselineMm3':volume(y.cut(x))}
 assert max(diff.values())<1e-6
 planes,arcs=planes_and_circles(shape)
 before_fingerprints=sorted(fingerprint(f) for _,f in top_planes(base));after_fingerprints=sorted(fingerprint(f) for _,f in top_planes(shape))
 assert before_fingerprints==after_fingerprints
 data=json.loads((INPUT/'p1-trilobe_mesh.json').read_text())
 vertices=np.array(data['positions']).reshape(-1,3);faces=np.array(data['indices']).reshape(-1,3);normals=np.array(data['normals']).reshape(-1,3)
 old_normals=mesh_plane_normals(vertices,faces,normals)
 # Evaluate the root's current pure normal-fan routine in memory only.
 # Import no exporter module and run no publication or CAD generation code.
 exporter=PROJECT/'陀螺实验室/scripts/build_library.py'
 tree=ast.parse(exporter.read_text());node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='crease_preserving_normals')
 env={'np':np,'trimesh':trimesh,'math':math}
 exec(compile(ast.Module(body=[node],type_ignores=[]),str(exporter),'exec'),env)
 split_v,split_f,split_n,normal_check=env['crease_preserving_normals'](vertices,faces)
 assert np.array_equal(split_v[split_f],vertices[faces])
 new_normals=mesh_plane_normals(split_v,split_f,split_n)
 assert max(r['maxDisplayNormalAngleDeg'] for r in new_normals)<1e-5
 result={'scope':'Read-only frozen current STEP/CAD and published display mesh; only audit files written.',
         'sourceStepSha256':sha(source),'publishedStepSha256':sha(published),'stepFilesIdentical':sha(source)==sha(published),
         'auditedDisplayMeshSha256':sha(INPUT/'p1-trilobe_mesh.json'),
         'validSingleSolid':shape.isValid() and len(shape.Solids())==1,
         'upperRegionFromZ7.4BidirectionalDifference':diff,'topPlaneFingerprintsMatchBaseline':True,
         'wholeFaceKinds':dict(Counter(f.geomType() for f in shape.Faces())),
         'topPlanes':planes,'topCircularArcCount':len(arcs),
         'topEdgesAreOnlyExactLinesAndCircles':all(set(r['edgeTypes'])<={'LINE','CIRCLE'} for r in planes),
         'BSplineFaceMaximumZMm':max(f.BoundingBox().zmax for f in shape.Faces() if f.geomType()=='BSPLINE'),
         'originalPublishedMesh':{'vertexCount':len(vertices),'triangleCount':len(faces),'planeNormals':old_normals},
         'circleBoundaryChordApproximation':chord_errors(vertices,faces,arcs),
         'inMemoryCreaseFixEvaluation':{'geometryTrianglePositionsUnchanged':True,'noFileExport':True,
                                      'routineSource':str(exporter),'routineSourceSha256':sha(exporter),
                                      'method':normal_check,'planeNormals':new_normals},
         'conclusion':'Upper CAD planes and circle arcs are exact and identical to printed baseline; visual planar roughness comes from display normals averaged across real creases. Circular silhouette has ordinary small tessellation chord error.'}
 (HERE/'P1-3L_上表面CAD与显示独立审核.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
 print(json.dumps({'planes':len(planes),'arcs':len(arcs),'upperDifference':diff,'worstCircleSagittaMm':max(r['maxCircleChordSagittaMm'] for r in result['circleBoundaryChordApproximation']),'topNormalsAfter':max(r['maxDisplayNormalAngleDeg'] for r in new_normals),'sourceHash':sha(source)},ensure_ascii=False,indent=2))
if __name__=='__main__':main()
