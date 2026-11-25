#!/usr/bin/env python3
"""Read real saved STEP files, check interfaces/properties and render CAD meshes.
This script does not modify production CAD or any website/catalog resources.
"""
from __future__ import annotations
import hashlib,json,math,sys,importlib.util
from pathlib import Path
import cadquery as cq
import numpy as np
import trimesh
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Surface,BRepAdaptor_Curve
from OCP.BRepGProp import BRepGProp
from OCP.BRepBndLib import BRepBndLib
from OCP.Bnd import Bnd_Box
from OCP.GProp import GProp_GProps
from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
from OCP.gp import gp_Pnt,gp_Vec
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
LIB=ROOT/'STEP零件库'
EVIDENCE=HERE/'证据'
PATHS={'baseline':LIB/'part1/打印适配基准/part1_参数化基准.step',
       'before':HERE/'旧件归档/part1_三瓣弧肩外壳_修复前.step',
       'after':LIB/'part1/外形方案/part1_三瓣弧肩外壳.step'}

def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def dump(name,value):
 (EVIDENCE/name).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
def volume(s):
 if not s.Solids():return 0.
 p=GProp_GProps();BRepGProp.VolumeProperties_s(s.wrapped,p,1e-9,False,False)
 return abs(float(p.Mass()))
def props(s):
 p=GProp_GProps();BRepGProp.VolumeProperties_s(s.wrapped,p,1e-9,False,False)
 c=p.CentreOfMass();m=p.MatrixOfInertia()
 b=Bnd_Box();BRepBndLib.AddOptimal_s(s.wrapped,b,False,False)
 xyz=np.array(b.Get()).reshape((2,3))
 return {'valid':s.isValid(),'solids':len(s.Solids()),'shells':len(s.Shells()),
         'faces':len(s.Faces()),'edges':len(s.Edges()),'volumeMm3':p.Mass(),
         'centerOfMassMm':[c.X(),c.Y(),c.Z()],
         'centralInertiaMm5':[[m.Value(i,j) for j in range(1,4)] for i in range(1,4)],
         'boundsMm':xyz.tolist(),'dimensionsMm':np.diff(xyz,axis=0)[0].tolist(),
         'minFaceAreaMm2':min(f.Area() for f in s.Faces()),
         'minEdgeLengthMm':min(e.Length() for e in s.Edges()),
         'tinyFacesUnder1e4Mm2':sum(f.Area()<1e-4 for f in s.Faces())}

def protect(a,b):
 masks={'bottomZLe0.8':cq.Solid.makeBox(100,100,1.8,cq.Vector(-50,-50,-1)),
        'upperZGe10':cq.Solid.makeBox(100,100,9,cq.Vector(-50,-50,10)),
        'coreRLe10.4':cq.Solid.makeCylinder(10.4,20,cq.Vector(0,0,-1))}
 out=[]
 for label,mask in masks.items():
  x,y=a.intersect(mask),b.intersect(mask)
  missing,added=volume(x.cut(y)),volume(y.cut(x))
  assert missing<1e-6 and added<1e-6,(label,missing,added)
  out.append({'region':label,'missingMm3':missing,'addedMm3':added,'pass':True})
 return out

def d2(face,u,v):
 p=gp_Pnt();du,dv,duu,dvv,duv=[gp_Vec() for _ in range(5)]
 BRepAdaptor_Surface(face.wrapped).D2(u,v,p,du,dv,duu,dvv,duv)
 xyz=np.array([p.X(),p.Y(),p.Z()]);vectors=[np.array([q.X(),q.Y(),q.Z()]) for q in [du,dv,duu,dvv,duv]]
 a,b,aa,bb,ab=vectors;n=np.cross(a,b);n/=np.linalg.norm(n)
 if np.dot(n[:2],xyz[:2])<0:n=-n
 ff=np.array([[a@a,a@b],[a@b,b@b]])
 sf=np.array([[n@aa,n@ab],[n@ab,n@bb]])
 ks=np.sort(np.linalg.eigvals(np.linalg.solve(ff,sf)).real)
 r=np.linalg.norm(xyz[:2]);drdv=xyz[:2]@b[:2]/r
 if abs(b[2])>1e-12:
  drdz=drdv/b[2]
  d2rdz2=((b[:2]@b[:2]+xyz[:2]@bb[:2]-drdv**2)/r-drdz*bb[2])/b[2]**2
 else:
  drdz,d2rdz2=0.,0. # only normal/curvature are used for horizontal neighbors
 return xyz,n,ks,float(drdz),float(d2rdz2)

def surface_report(s):
 # Select the actual exterior skin, excluding preserved internal spring-arm
 # B-splines. Include *all* neighboring face types at each selected edge.
 faces=[f for f in s.Faces() if f.geomType()=='BSPLINE' and f.Area()>100
        and f.BoundingBox().zmin>.75 and f.BoundingBox().zmax<10.01]
 rows=[]
 for i,f in enumerate(faces):
  ad=BRepAdaptor_Surface(f.wrapped);u0,u1,v0,v1=ad.FirstUParameter(),ad.LastUParameter(),ad.FirstVParameter(),ad.LastVParameter()
  samples=[d2(f,u,v) for u in np.linspace(u0,u1,33) for v in np.linspace(v0,v1,81)]
  radial_slopes=[x[3] for x in samples];radial_d2=[x[4] for x in samples]
  surf=ad.BSpline()
  rows.append({'face':i,'areaMm2':f.Area(),'uDegree':surf.UDegree(),'vDegree':surf.VDegree(),
               'uPoleCount':surf.NbUPoles(),'vPoleCount':surf.NbVPoles(),
               'uKnotCount':surf.NbUKnots(),'vKnotCount':surf.NbVKnots(),
               'uRational':surf.IsURational(),'vRational':surf.IsVRational(),
               'minDrDz':min(radial_slopes),'maxDrDz':max(radial_slopes),
               'minD2rDz2':min(radial_d2),'maxD2rDz2':max(radial_d2),
               'minPrincipalCurvaturePerMm':min(min(x[2]) for x in samples),
               'maxPrincipalCurvaturePerMm':max(max(x[2]) for x in samples)})
 # Compare every shared edge incident to a skin, including planar/cylindrical neighbors.
 adjacency={}
 for f in s.Faces():
  for e in f.Edges():
   bucket=adjacency.setdefault(e.hashCode(),{'edge':e,'faces':[]})
   if not any(f.isSame(other) for other in bucket['faces']):bucket['faces'].append(f)
 seams=[]
 for item in adjacency.values():
  fs=item['faces'];e=item['edge']
  if len(fs)!=2 or not any(any(f.isSame(skin) for skin in faces) for f in fs):continue
  curve=BRepAdaptor_Curve(e.wrapped);angles=[];curvatures=[];distances=[]
  for t in np.linspace(curve.FirstParameter(),curve.LastParameter(),25):
   p=curve.Value(t);vals=[]
   for f in fs:
    pr=GeomAPI_ProjectPointOnSurf(p,BRep_Tool.Surface_s(f.wrapped))
    u,v=pr.LowerDistanceParameters();val=d2(f,u,v);vals.append(val);distances.append(pr.LowerDistance())
   angles.append(math.degrees(math.acos(float(np.clip(vals[0][1]@vals[1][1],-1,1)))))
   curvatures.append(float(np.max(np.abs(vals[0][2]-vals[1][2]))))
  seams.append({'faceTypes':[f.geomType() for f in fs],'lengthMm':e.Length(),
                'maxNormalAngleDeg':max(angles),'maxPrincipalCurvatureGapPerMm':max(curvatures),
                'maxProjectionDistanceMm':max(distances)})
 return {'selection':'Actual exterior B-spline patches, area>100 mm2, wholly in Z=.75..10.01. Every incident neighbor is included, including PLANE/CYLINDER/CONE.',
         'bsplineFaces':rows,'allSkinSharedEdges':seams,
         'maxSkinSeamNormalAngleDeg':max(x['maxNormalAngleDeg'] for x in seams),
         'maxSkinSeamPrincipalCurvatureGapPerMm':max(x['maxPrincipalCurvatureGapPerMm'] for x in seams)}

def analytical_envelope():
 from numpy.polynomial import Polynomial as P
 t=P([0,1]);b=64*t**3*(1-t)**3
 m=P([12,0,0,2.6,2.7,-2.4])+.75*b;a=.55*b
 x=np.linspace(0,1,20001);z=.8+6.6*x;low=(m-a)(x)
 base=np.maximum(12,z+7.5)
 return {'samples':len(x),'minimumClearanceAboveBaselineMm':float(np.min(low-base)),
         'minimumMeridianDrDz':float(min(np.min((m-a).deriv()(x)/6.6),np.min((m+a).deriv()(x)/6.6))),
         'lowerEndpoint':[float((m-a)(0)),float((m-a).deriv()(0)/6.6),float((m-a).deriv(2)(0)/6.6**2)],
         'upperEndpoint':[float((m+a)(1)),float((m+a).deriv()(1)/6.6),float((m+a).deriv(2)(1)/6.6**2)],
         'note':'Endpoint arrays are [radius mm, dr/dz, d2r/dz2 per mm]. No ring interpolation. Maximum/minimum meridians enclose every angular direction.'}

def render(shapes):
 import matplotlib
 matplotlib.use('Agg')
 import matplotlib.pyplot as plt
 from mpl_toolkits.mplot3d.art3d import Poly3DCollection
 # Each triangle uses its own actual facet normal. No averaged vertex normals,
 # subdivision, surface fitting or image post-smoothing is used.
 meshes={}
 for name,s in shapes.items():
  vs,fs=s.tessellate(.025,.05)
  mesh=trimesh.Trimesh(vertices=np.array([v.toTuple() for v in vs]),faces=np.array(fs),process=False)
  meshes[name]=mesh
 fig=plt.figure(figsize=(18,11),dpi=150,facecolor='#edf1f5')
 titles={'baseline':'P1 PRINTED BASELINE','before':'P1-3L BEFORE','after':'P1-3L G2 REBUILD'}
 light=np.array([-.3,-.65,.7]);light/=np.linalg.norm(light)
 for row,(elev,azim) in enumerate([(17,-118),(0,-90)]):
  for col,name in enumerate(['baseline','before','after']):
   ax=fig.add_subplot(2,3,row*3+col+1,projection='3d');mesh=meshes[name]
   lambert=np.maximum(0,mesh.face_normals@light)
   rgb=np.array([.34,.61,.63]);colors=np.clip(rgb[None,:]*(.32+.68*lambert[:,None]),0,1)
   ax.add_collection3d(Poly3DCollection(mesh.triangles,facecolors=colors,edgecolors='none',rasterized=True))
   ax.set_proj_type('ortho');ax.view_init(elev=elev,azim=azim)
   ax.set_xlim(-19,19);ax.set_ylim(-19,19);ax.set_zlim(-2,19)
   ax.set_box_aspect((38,38,21));ax.set_axis_off();ax.set_facecolor('#edf1f5')
   if row==0:ax.set_title(titles[name],fontsize=15,pad=0)
 fig.text(.5,.035,'Saved STEP tessellation | identical orthographic camera / lighting / scale | 0.025 mm deflection | no vertex-normal smoothing',ha='center',fontsize=13,color='#384858')
 fig.subplots_adjust(left=0,right=1,top=.95,bottom=.06,wspace=0,hspace=-.1)
 fig.savefig(EVIDENCE/'P1_CAD_三角面诊断.png',facecolor=fig.get_facecolor());plt.close(fig)
 # Actual meridian data evaluated from saved STEP surface D2 at fixed angular U.
 fig,axes=plt.subplots(1,2,figsize=(13,5),dpi=150)
 for label,shape,color in [('before',shapes['before'],'#a95042'),('after',shapes['after'],'#247b7c')]:
  fs=[f for f in shape.Faces() if f.geomType()=='BSPLINE'];face=fs[0];ad=BRepAdaptor_Surface(face.wrapped)
  for fraction,style in [(0.,'-'),(.5,'--')]:
   u=ad.FirstUParameter()+fraction*(ad.LastUParameter()-ad.FirstUParameter())
   vals=[d2(face,u,v) for v in np.linspace(ad.FirstVParameter(),ad.LastVParameter(),301)]
   z=np.array([q[0][2] for q in vals]);r=np.array([np.linalg.norm(q[0][:2]) for q in vals])
   axes[0].plot(z,r,style,color=color,label=f'{label}, U fraction {fraction:g}')
   axes[1].plot(z,[q[3] for q in vals],style,color=color,label=f'{label}, U fraction {fraction:g}')
 for ax in axes:ax.grid(alpha=.2);ax.set_xlabel('Z (mm)');ax.legend(fontsize=8)
 axes[0].set_ylabel('Actual STEP meridian radius (mm)');axes[1].set_ylabel('Actual STEP dr/dz')
 fig.tight_layout();fig.savefig(EVIDENCE/'P1_STEP_实际母线.png');plt.close(fig)
 return {k:{'triangles':len(v.faces),'linearDeflectionMm':.025,'angularDeflectionRad':.05,'smoothing':'none, facet normals only'} for k,v in meshes.items()}

def main():
 EVIDENCE.mkdir(exist_ok=True)
 shapes={name:cq.importers.importStep(str(path)).val() for name,path in PATHS.items()}
 result={'kind':'P1-3L exact CAD rebuild, 2026-11-24','units':'mm',
         'files':{k:{'path':str(v),'sha256':digest(v),'bytes':v.stat().st_size} for k,v in PATHS.items()},
         'properties':{k:props(s) for k,s in shapes.items()},
         'protectedAgainstBaseline':protect(shapes['baseline'],shapes['after']),
         'protectedAgainstPriorP1Trilobe':protect(shapes['before'],shapes['after']),
         'baselineMaterialRemovedMm3':volume(shapes['baseline'].cut(shapes['after'])),
         'surfaceQuality':{k:surface_report(shapes[k]) for k in ['before','after']},
         'envelope':analytical_envelope()}
 assert result['properties']['after']['valid'] and result['properties']['after']['solids']==1
 assert abs(result['properties']['after']['dimensionsMm'][2]-17.1)<1e-7
 assert result['baselineMaterialRemovedMm3']<1e-6
 assert result['surfaceQuality']['after']['maxSkinSeamNormalAngleDeg']<.05
 assert result['surfaceQuality']['after']['maxSkinSeamPrincipalCurvatureGapPerMm']<1e-5
 assert result['properties']['after']['tinyFacesUnder1e4Mm2']==0
 assert result['envelope']['minimumClearanceAboveBaselineMm']>-1e-8
 assert result['envelope']['minimumMeridianDrDz']>-1e-8
 result['previewMeshes']=render(shapes)
 dump('P1_真实STEP验证.json',result)
 print(json.dumps(result['properties']['after'],ensure_ascii=False,indent=2),flush=True)
 print('G2 seam max',result['surfaceQuality']['after']['maxSkinSeamNormalAngleDeg'],result['surfaceQuality']['after']['maxSkinSeamPrincipalCurvatureGapPerMm'],flush=True)
if __name__=='__main__':main()
