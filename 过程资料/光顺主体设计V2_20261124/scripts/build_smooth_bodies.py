#!/usr/bin/env python3
"""Four real, fair B-rep bodies preserving every printed P1 interface.

Different volumes deliberately give visible form / measured axial COM choices.
No meshes generate CAD, no polyline revolutions, no smoothing-by-rendering.
Run from workspace: .cad-venv/bin/python <this file> [--only ID]
"""
from __future__ import annotations
import argparse,hashlib,json,math
from pathlib import Path
import cadquery as cq
import numpy as np
import trimesh
from numpy.polynomial import Polynomial as P
from numpy.polynomial.legendre import leggauss
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Surface,BRepAdaptor_Curve
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge,BRepBuilderAPI_MakeFace
from OCP.BRepGProp import BRepGProp
from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol
from OCP.Bnd import Bnd_Box
from OCP.Geom import Geom_BezierCurve,Geom_BSplineSurface
from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
from OCP.GProp import GProp_GProps
from OCP.TColgp import TColgp_Array1OfPnt,TColgp_Array2OfPnt
from OCP.TColStd import TColStd_Array1OfReal,TColStd_Array1OfInteger,TColStd_Array2OfReal
from OCP.gp import gp_Ax1,gp_Dir,gp_Pnt,gp_Vec

OUT=Path(__file__).resolve().parents[1]
PROJECT=OUT.parents[1]
LIB=PROJECT/'STEP零件库/part1/光顺曲面V2'
BASE=PROJECT/'STEP零件库/part1/打印适配基准/part1_参数化基准.step'
V=cq.Vector
Z0=.8;Z1=7.4;L=Z1-Z0
EPS_VOLUME=1e-6
INTEGRATION={'method':'angular-sector-adaptive','sectors':8,'relativeTolerance':1e-9}
RECIPES=[
 {'id':'p1-smooth-low','name':'part1 · 厚腹圆肩（低重心）','code':'P1-LC','color':'#6ca4a5',
  'filename':'part1_低腹圆肩.step','p':3,'q':3,'targetVolumeMm3':6200.,'lobeAmplitudeMm':0.,
  'designNote':'宽缓厚腹圆肩；本组最低的实际轴向重心。体积6200mm³，与其他方案质量不同。'},
 {'id':'p1-smooth-mid','name':'part1 · 中腹鼓形','code':'P1-MC','color':'#7199b6',
  'filename':'part1_中腹鼓形.step','p':3,'q':4,'targetVolumeMm3':6000.,'lobeAmplitudeMm':0.,
  'designNote':'鼓形腹部向较低位置展开，连续收回原圆锥；体积6000mm³。'},
 {'id':'p1-smooth-high','name':'part1 · 轻量高腹收腰','code':'P1-HC','color':'#b392b4',
  'filename':'part1_高腹收腰.step','p':6,'q':3,'targetVolumeMm3':5800.,'lobeAmplitudeMm':0.,
  'designNote':'较轻且配重靠上，腹部峰向上移动；本组最高轴向重心，仍低于原基准；体积5800mm³。'},
 {'id':'p1-smooth-triwave','name':'part1 · 三瓣流线','code':'P1-TW','color':'#8fa56c',
  'filename':'part1_三瓣流线.step','p':3,'q':3,'targetVolumeMm3':5900.,'lobeAmplitudeMm':1.,
  'designNote':'连续三向流线曲面，最大径向幅度1mm（峰谷差2mm），上下G2归零；体积5900mm³。'},
]

def dump(path,value):
 path.parent.mkdir(parents=True,exist_ok=True)
 path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def bounds(s):
 b=Bnd_Box();BRepBndLib.AddOptimal_s(s.wrapped,b,False,False)
 return np.array(b.Get()).reshape(2,3)
def cylinder(r,z0,z1):return cq.Solid.makeCylinder(r,z1-z0,V(0,0,z0))
def slab(z0,z1):return cq.Solid.makeBox(100,100,z1-z0,V(-50,-50,z0))
def adaptive_volume(s):
 if not s.Solids():return 0.
 p=GProp_GProps();BRepGProp.VolumeProperties_s(s.wrapped,p,1e-9,False,False)
 value=abs(float(p.Mass()));return 0. if value<EPS_VOLUME else value

def properties(s):
 """Independent angular sector integration; never impose axial symmetry."""
 b=bounds(s);radius=float(np.max(np.linalg.norm(b[:,:2],axis=1)))+2
 whole=GProp_GProps()
 for i in range(8):
  mask=cq.Solid.makeCylinder(radius,float(b[1,2]-b[0,2]+2),V(0,0,float(b[0,2]-1)),V(0,0,1),45).rotate((0,0,0),(0,0,1),45*i)
  sector=s.intersect(mask);local=GProp_GProps()
  BRepGProp.VolumeProperties_s(sector.wrapped,local,1e-9,False,False);whole.Add(local)
 c=whole.CentreOfMass();m=whole.MatrixOfInertia()
 return {'volumeMm3':float(whole.Mass()),'centerOfMassMm':[c.X(),c.Y(),c.Z()],
         'inertiaTensorMm5':[[m.Value(i,j) for j in range(1,4)] for i in range(1,4)],
         'propertyIntegration':INTEGRATION}

def bernstein(poly,degree):
 coeff=list(poly.coef)+[0.]*(degree+1-len(poly.coef))
 return np.array([sum(coeff[i]*math.comb(k,i)/math.comb(degree,i) for i in range(k+1)) for k in range(degree+1)])
def evaluate(control,t,derivative=0):
 n=len(control)-1;ctrl=np.asarray(control,dtype=float)
 for _ in range(derivative):ctrl=n*np.diff(ctrl);n-=1
 x=np.asarray(t);return sum(ctrl[i]*math.comb(n,i)*x**i*(1-x)**(n-i) for i in range(n+1))
def arr(values,cls):
 a=cls(1,len(values))
 for i,value in enumerate(values,1):a.SetValue(i,value)
 return a

def baseline_outer_integral(power,zpower=0):
 """Exact piecewise polynomial outer envelope; slots start above this band."""
 t=P([0.,1.]);z=P([Z0,L]);tc=(4.5-Z0)/L
 a=((P([12.])**power)*z**zpower).integ()
 b=((P([8.3,L])**power)*z**zpower).integ()
 return float(a(tc)-a(0)+b(1)-b(tc))

def profile(recipe,baseline_properties):
 p,q=recipe['p'],recipe['q'];n=p+q
 peak=(p/n)**p*(q/n)**q
 bump=np.zeros(n+1);bump[p]=1/(math.comb(n,p)*peak)
 mean_base=bernstein(P([12.,0,0,2.6,2.7,-2.4]),n)
 nodes,weights=leggauss(96);t=(nodes+1)/2;w=weights/2
 m=evaluate(mean_base,t);b=evaluate(bump,t);amp=recipe['lobeAmplitudeMm']
 c2=math.pi*L*float(w@(b*b));c1=2*math.pi*L*float(w@(m*b))
 c0=math.pi*L*(float(w@(m*m+.5*(amp*b)**2))-baseline_outer_integral(2))
 desired=recipe['targetVolumeMm3']-baseline_properties['volumeMm3']
 A=(-c1+math.sqrt(c1*c1-4*c2*(c0-desired)))/(2*c2)
 assert A>=amp and A>0
 mean=mean_base+A*bump;amplitude=amp*bump
 return {'degree':n,'meanControlR':mean.tolist(),'amplitudeControlR':amplitude.tolist(),
         'meanBumpAmplitudeMm':A,'lobeAmplitudeMm':amp,'p':p,'q':q,'zBandMm':[Z0,Z1]}

def predicted_properties(prof,base_properties):
 nodes,w=leggauss(128);t=(nodes+1)/2;w=w/2
 z=Z0+L*t;m=evaluate(prof['meanControlR'],t);a=evaluate(prof['amplitudeControlR'],t)
 r2=m*m+a*a/2;r4=m**4+3*m*m*a*a+3*a**4/8
 vadd=math.pi*L*(float(w@r2)-baseline_outer_integral(2))
 mzadd=math.pi*L*(float(w@(z*r2))-baseline_outer_integral(2,1))
 z2add=math.pi*L*(float(w@(z*z*r2))-baseline_outer_integral(2,2))
 polaradd=math.pi*L/2*(float(w@r4)-baseline_outer_integral(4))
 v0=base_properties['volumeMm3'];c0=np.array(base_properties['centerOfMassMm']);i0=np.array(base_properties['inertiaTensorMm5'])
 orig=i0+v0*((c0@c0)*np.eye(3)-np.outer(c0,c0))
 orig+=np.diag([polaradd/2+z2add,polaradd/2+z2add,polaradd])
 v=v0+vadd;c=(v0*c0+np.array([0,0,mzadd]))/v
 inertia=orig-v*((c@c)*np.eye(3)-np.outer(c,c))
 return {'volumeMm3':v,'centerOfMassMm':c.tolist(),'inertiaTensorMm5':inertia.tolist(),
         'addedVolumeMm3':vadd,'addedMaterialCenterZMm':mzadd/vadd,
         'method':'Gauss-Legendre 128-point exact-polynomial radial integrals plus independently integrated original baseline; no symmetry correction to original body.'}

def revolve_skin(prof):
 """One genuine smooth polynomial meridian revolved exactly 360 degrees."""
 ctrl=prof['meanControlR'];n=len(ctrl)-1;poles=TColgp_Array1OfPnt(1,n+1)
 for i,r in enumerate(ctrl):poles.SetValue(i+1,gp_Pnt(r,0,Z0+L*i/n))
 edge=cq.Edge(BRepBuilderAPI_MakeEdge(Geom_BezierCurve(poles)).Edge())
 edges=[cq.Edge.makeLine(V(0,0,Z0),V(12,0,Z0)),edge,
        cq.Edge.makeLine(V(14.9,0,Z1),V(0,0,Z1)),cq.Edge.makeLine(V(0,0,Z1),V(0,0,Z0))]
 face=cq.Face.makeFromWires(cq.Wire.assembleEdges(edges))
 result=cq.Shape.cast(BRepPrimAPI_MakeRevol(face.wrapped,gp_Ax1(gp_Pnt(0,0,0),gp_Dir(0,0,1)),2*math.pi,True).Shape())
 assert result.isValid() and len(result.Solids())==1
 return result.cut(cylinder(10.5,0,8))

def trilobe_skin(prof):
 """Exact Fourier r=m+a cos3theta via four positive rational patches."""
 mean=prof['meanControlR'];amp=prof['amplitudeControlR'];n=prof['degree'];t=P([0.,1.])
 d=(1-t)**2+math.sqrt(2)*t*(1-t)+t*t
 c0=(1-t)**2+math.sqrt(2)*t*(1-t);s0=math.sqrt(2)*t*(1-t)+t*t
 wu=bernstein(d**4,8);faces=[]
 for quadrant in range(4):
  phi=quadrant*math.pi/2;c=math.cos(phi)*c0-math.sin(phi)*s0;s=math.sin(phi)*c0+math.cos(phi)*s0
  mx,my=bernstein(c*d**3,8),bernstein(s*d**3,8)
  ax,ay=bernstein(4*c**4-3*c*c*d*d,8),bernstein(4*s*c**3-3*s*c*d*d,8)
  poles=TColgp_Array2OfPnt(1,9,1,n+1);weights=TColStd_Array2OfReal(1,9,1,n+1)
  for i in range(9):
   for j in range(n+1):
    poles.SetValue(i+1,j+1,gp_Pnt((mx[i]*mean[j]+ax[i]*amp[j])/wu[i],(my[i]*mean[j]+ay[i]*amp[j])/wu[i],Z0+L*j/n))
    weights.SetValue(i+1,j+1,wu[i])
  surf=Geom_BSplineSurface(poles,weights,arr([0.,1.],TColStd_Array1OfReal),arr([0.,1.],TColStd_Array1OfReal),arr([9,9],TColStd_Array1OfInteger),arr([n+1,n+1],TColStd_Array1OfInteger),8,n,False,False)
  faces.append(cq.Face(BRepBuilderAPI_MakeFace(surf,1e-8).Face()))
 for radius,z in [(12,Z0),(14.9,Z1)]:faces.append(cq.Face.makeFromWires(cq.Wire.makeCircle(radius,V(0,0,z),V(0,0,1))))
 closed=cq.Solid.makeSolid(cq.Shell.makeShell(faces))
 assert closed.isValid() and len(closed.Solids())==1
 return closed.cut(cylinder(10.5,0,8))

def protected(base,new):
 regions=[('bottom Z<=0.8mm',slab(-1,.8)),('upper Z>=10mm',slab(10,19)),
          ('internal R<=10.4mm',cylinder(10.4,-1,19)),('stronger upper Z>=7.4mm',slab(7.4,19))]
 results=[]
 for label,mask in regions:
  a,b=base.intersect(mask),new.intersect(mask)
  missing,added=adaptive_volume(a.cut(b)),adaptive_volume(b.cut(a))
  assert missing==0 and added==0,(label,missing,added)
  results.append({'region':label,'missingVolumeMm3':missing,'addedVolumeMm3':added})
 assert adaptive_volume(base.cut(new))==0
 return results

def profile_quality(prof):
 t=np.linspace(0,1,20001);m=evaluate(prof['meanControlR'],t);a=evaluate(prof['amplitudeControlR'],t)
 z=Z0+L*t;low=m-a;high=m+a
 slopes=[];radii=[]
 for c in [-1,1]:
  cc=np.array(prof['meanControlR'])+c*np.array(prof['amplitudeControlR'])
  d1=evaluate(cc,t,1)/L;d2=evaluate(cc,t,2)/L**2
  slopes.extend([float(min(d1)),float(max(d1))]);radii.append(1/float(max(abs(d2)/(1+d1*d1)**1.5)))
 clearance=float(min(low-np.maximum(12,z+7.5)))
 assert clearance>-1e-7
 # Angle of body-only floor contact about a fixed point at assembled Z=-9.
 # This is an envelope calculation, not a rolling/contact or battle simulation.
 base_touch=math.degrees(math.atan(9/11.6));new_touch=min(base_touch,float(min(np.degrees(np.arctan((z+9)/high)))))
 idx=int(np.argmax(high))
 return {'analyticMinimumClearanceMm':clearance,'skinMaxRadiusMm':float(high[idx]),'skinMaxRadiusZMm':float(z[idx]),
         'wholeMaxRadiusMm':max(17.5,float(high[idx])),'radialSlopeRange':[min(slopes),max(slopes)],
         'minMeridianCurvatureRadiusMm':min(radii),'fixedGroundPivotZMm':-9.,
         'bodyOnlyGeometricGroundTouchAngleDeg':new_touch,'baselineGroundTouchAngleDeg':base_touch,
         'groundTouchAngleChangeDeg':new_touch-base_touch,
         'groundTouchModel':'Minimum atan((z+9)/r) of actual outer-envelope formula, plus unchanged baseline. Fixed point at (0,0,-9); excludes tip rolling and other assembled parts.'}

def d2(face,u,v):
 p=gp_Pnt();du,dv,duu,dvv,duv=[gp_Vec() for _ in range(5)]
 BRepAdaptor_Surface(face.wrapped).D2(u,v,p,du,dv,duu,dvv,duv)
 xyz=np.array([p.X(),p.Y(),p.Z()]);vectors=[np.array([w.X(),w.Y(),w.Z()]) for w in [du,dv,duu,dvv,duv]]
 a,b,aa,bb,ab=vectors;n=np.cross(a,b);n/=np.linalg.norm(n)
 if n[:2]@xyz[:2]<0:n=-n
 I=np.array([[a@a,a@b],[a@b,b@b]]);II=np.array([[n@aa,n@ab],[n@ab,n@bb]])
 curv=np.sort(np.linalg.eigvals(np.linalg.solve(I,II)).real)
 return xyz,n,curv

def surface_quality(s):
 skin=[f for f in s.Faces() if f.geomType() in ['REVOLUTION','BSPLINE'] and f.Area()>100 and f.BoundingBox().zmin>.75 and f.BoundingBox().zmax<7.41]
 assert len(skin) in [1,4],[(f.geomType(),f.Area()) for f in skin]
 rows=[];periodic=[]
 for face in skin:
  ad=BRepAdaptor_Surface(face.wrapped);u0,u1,v0,v1=ad.FirstUParameter(),ad.LastUParameter(),ad.FirstVParameter(),ad.LastVParameter()
  samples=[d2(face,u,v) for u in np.linspace(u0,u1,49) for v in np.linspace(v0,v1,401)]
  k=float(max(max(abs(k)) for _,_,k in samples));assert k<1/.8+1e-5,('new surface too tight',k)
  rows.append({'type':face.geomType(),'areaMm2':face.Area(),'maxAbsPrincipalCurvaturePerMm':k,'minPrincipalCurvatureRadiusMm':1/k,'samplingUV':[49,401]})
  if face.geomType()=='REVOLUTION':
   pmax,nmax,kmax=0.,0.,0.
   for v in np.linspace(v0,v1,97):
    a,b=d2(face,u0,v),d2(face,u1,v)
    pmax=max(pmax,float(np.linalg.norm(a[0]-b[0])));nmax=max(nmax,math.degrees(math.acos(float(np.clip(a[1]@b[1],-1,1)))));kmax=max(kmax,float(max(abs(a[2]-b[2]))))
   periodic.append({'positionGapMm':pmax,'normalGapDeg':nmax,'principalCurvatureGapPerMm':kmax})
 adjacency={}
 for face in s.Faces():
  for edge in face.Edges():
   bucket=adjacency.setdefault(edge.hashCode(),{'edge':edge,'faces':[]})
   if not any(face.isSame(other) for other in bucket['faces']):bucket['faces'].append(face)
 seams=[]
 for item in adjacency.values():
  fs=item['faces'];edge=item['edge']
  if len(fs)!=2 or not any(any(f.isSame(chosen) for chosen in skin) for f in fs):continue
  curve=BRepAdaptor_Curve(edge.wrapped);normal_gap,curvature_gap,distance=0.,0.,0.
  for t in np.linspace(curve.FirstParameter(),curve.LastParameter(),33):
   p=curve.Value(t);vals=[]
   for face in fs:
    pr=GeomAPI_ProjectPointOnSurf(p,BRep_Tool.Surface_s(face.wrapped));u,v=pr.LowerDistanceParameters()
    vals.append(d2(face,u,v));distance=max(distance,pr.LowerDistance())
   normal_gap=max(normal_gap,math.degrees(math.acos(float(np.clip(vals[0][1]@vals[1][1],-1,1)))))
   curvature_gap=max(curvature_gap,float(max(abs(vals[0][2]-vals[1][2]))))
  seams.append({'faceTypes':[f.geomType() for f in fs],'lengthMm':edge.Length(),'normalGapDeg':normal_gap,'principalCurvatureGapPerMm':curvature_gap,'projectionDistanceMm':distance})
 assert max(x['normalGapDeg'] for x in seams)<.05
 assert max(x['principalCurvatureGapPerMm'] for x in seams)<1e-5
 assert min(f.Area() for f in s.Faces())>1e-4
 caps=[f for f in s.Faces() if f.geomType()=='PLANE' and abs(f.normalAt().z)>.99999
       and .8001<f.Center().z<7.3999
       and max(abs(f.BoundingBox().xmin),abs(f.BoundingBox().xmax),abs(f.BoundingBox().ymin),abs(f.BoundingBox().ymax))>10.5]
 assert not caps
 return {'outerSkinFaces':rows,'allOuterSkinSharedEdges':seams,'periodicSeams':periodic,
         'minNewSkinCurvatureRadiusMm':min(x['minPrincipalCurvatureRadiusMm'] for x in rows),
         'noHorizontalOuterCaps':True,'minWholeBodyFaceAreaMm2':min(f.Area() for f in s.Faces()),
         'minWholeBodyEdgeLengthMm':min(e.Length() for e in s.Edges()),
         'continuity':'True smooth meridian revolution or positive rational Bezier patches. All new joins geometric G2; no global parameter-C2 claim across separate patches.'}

def mesh_export(shape,path):
 cq.exporters.export(shape,str(path),exportType='STL',tolerance=.012,angularTolerance=.04)
 mesh=trimesh.load_mesh(path,process=True);mesh.merge_vertices(digits_vertex=7)
 mesh.update_faces(mesh.nondegenerate_faces());mesh.remove_unreferenced_vertices();mesh.export(path)
 mesh=trimesh.load_mesh(path,process=True)
 assert mesh.is_watertight and mesh.is_winding_consistent
 shells=mesh.split(only_watertight=False);assert sum(part.volume>EPS_VOLUME for part in shells)==1
 return {'stlWatertight':bool(mesh.is_watertight),'stlWindingConsistent':bool(mesh.is_winding_consistent),
         'stlTriangles':len(mesh.faces),'stlClosedShells':len(shells),'stlVolumeMm3':float(mesh.volume),
         'meshToleranceMm':.012,'meshAngularToleranceRad':.04,'stlSha256':digest(path)}

def build(recipe,base,bprop):
 ident=recipe['id'];prof=profile(recipe,bprop);predicted=predicted_properties(prof,bprop)
 skin=trilobe_skin(prof) if recipe['lobeAmplitudeMm'] else revolve_skin(prof)
 shape=base.fuse(skin).clean();assert shape.isValid() and len(shape.Solids())==1
 step=LIB/recipe['filename'];cq.exporters.export(shape,str(step),exportType='STEP')
 # Every following check is on the independent STEP readback.
 new=cq.importers.importStep(str(step)).val();assert new.isValid() and len(new.Solids())==1 and len(new.Shells())==1
 box=bounds(new);assert abs(box[1,2]-box[0,2]-17.1)<1e-7
 checks=protected(base,new);print(ident,'STEP valid; interfaces identical',flush=True)
 actual=properties(new);assert abs(actual['volumeMm3']-recipe['targetVolumeMm3'])<.02
 com_error=float(np.linalg.norm(np.array(actual['centerOfMassMm'])-predicted['centerOfMassMm']))
 inertia_error=float(np.linalg.norm(np.array(actual['inertiaTensorMm5'])-predicted['inertiaTensorMm5'])/np.linalg.norm(predicted['inertiaTensorMm5']))
 assert com_error<1e-4 and inertia_error<1e-5,(ident,com_error,inertia_error)
 quality=surface_quality(new);envelope=profile_quality(prof)
 stl=OUT/'STL'/f'{ident}.stl';mesh=mesh_export(new,stl)
 row={key:recipe[key] for key in ['id','name','code','color','targetVolumeMm3','designNote']}
 row.update({'role':'body','partNumber':1,'historical':False,'family':'光顺主体 V2 · 高17.1mm',
  'step':str(step.relative_to(PROJECT)),'stl':str(stl.relative_to(PROJECT)),
  'sourceStep':str(BASE.relative_to(PROJECT)),'sourceSha256':digest(BASE),'stepSha256':digest(step),
  'protectedRegion':'Z<=0.8mm OR Z>=10mm OR R<=10.4mm; additionally all baseline geometry Z>=7.4mm identical. All original baseline material retained.',
  'bounds':box.tolist(),'dimensionsMm':(box[1]-box[0]).tolist(),'heightMm':17.1,'validStep':True,'solidCount':1,
  'shellCount':1,'faceCount':len(new.Faces()),'surfaceTypes':sorted({f.geomType() for f in new.Faces()}),
  'defaultTransform':{'position':[0,0,0],'rotation':[0,0,0]},
  'interfaceChecks':checks,'baselineMissingVolumeMm3':0.,'profile':prof,'envelope':envelope,
  'surfaceQuality':quality,'analyticalProperties':predicted,
  'propertyCrossCheck':{'volumeDifferenceMm3':actual['volumeMm3']-predicted['volumeMm3'],'comDifferenceMm':com_error,'inertiaRelativeFrobeniusDifference':inertia_error},
  **actual,**mesh})
 row['centerOffsetMm']=math.hypot(*actual['centerOfMassMm'][:2]);assert row['centerOffsetMm']<1e-4
 dump(OUT/'validation'/f'{ident}.json',row)
 print(json.dumps({'id':ident,'volume':actual['volumeMm3'],'COM':actual['centerOfMassMm'],'minNewSkinCurvatureRadiusMm':quality['minNewSkinCurvatureRadiusMm'],'STLtriangles':mesh['stlTriangles']},ensure_ascii=False),flush=True)
 return row

def main():
 parser=argparse.ArgumentParser();parser.add_argument('--only',choices=[r['id'] for r in RECIPES]);args=parser.parse_args()
 LIB.mkdir(parents=True,exist_ok=True);(OUT/'STL').mkdir(parents=True,exist_ok=True);(OUT/'validation').mkdir(parents=True,exist_ok=True)
 base=cq.importers.importStep(str(BASE)).val();bprop=properties(base)
 dump(OUT/'validation/baseline-properties.json',{'source':str(BASE),'sha256':digest(BASE),**bprop})
 print('Original baseline properties',json.dumps(bprop),flush=True)
 rows=[]
 for recipe in RECIPES:
  if args.only is None or args.only==recipe['id']:rows.append(build(recipe,base,bprop))
 manifest=OUT/'validation/bodies.json'
 if args.only and manifest.exists():
  old=json.loads(manifest.read_text())['parts'];replacements={r['id']:r for r in rows}
  rows=[replacements.pop(r['id'],r) for r in old]+list(replacements.values())
 dump(manifest,{'units':'mm','designPolicy':'Real curvature fairness first; different volumes deliberately retained. No equal-mass performance claim.',
   'sourceGenerator':str(Path(__file__).relative_to(PROJECT)),'sourceGeneratorSha256':digest(Path(__file__)),
   'baseline':str(BASE.relative_to(PROJECT)),'baselineSha256':digest(BASE),'parts':rows})
 print('Manifest saved',manifest,flush=True)
if __name__=='__main__':main()
