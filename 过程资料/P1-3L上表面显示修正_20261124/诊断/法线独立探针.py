"""Read-only P1-3L top-surface normal diagnosis; compare repaired P1-LC."""
from pathlib import Path
import hashlib,json
import numpy as np
import trimesh
import cadquery as cq

HERE=Path(__file__).resolve().parent
PROJECT=HERE.parents[2]
PUBLIC=PROJECT/'陀螺实验室/public'


def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def angle(a,b):
    a=a/np.maximum(np.linalg.norm(a,axis=-1,keepdims=True),1e-15)
    b=b/np.maximum(np.linalg.norm(b,axis=-1,keepdims=True),1e-15)
    return np.degrees(np.arccos(np.clip(np.einsum('...i,...i->...',a,b),-1,1)))

catalog={p['id']:p for p in json.loads((PUBLIC/'catalog.json').read_text())['parts']}
rows=[]
for ident in ['p1-trilobe','p1-smooth-low']:
    part=catalog[ident];mesh_path=PUBLIC/part['meshUrl'].lstrip('/');step_path=PUBLIC/part['stepUrl'].lstrip('/')
    before_hashes={str(p.relative_to(PROJECT)):digest(p) for p in [mesh_path,step_path]}
    data=json.loads(mesh_path.read_text());v=np.array(data['positions'],dtype=float).reshape(-1,3);f=np.array(data['indices']).reshape(-1,3);n=np.array(data['normals']).reshape(-1,3)
    mesh=trimesh.Trimesh(vertices=v,faces=f,process=False);mesh.merge_vertices()
    welded_v,welded_f=np.asarray(mesh.vertices),np.asarray(mesh.faces)
    assert np.array_equal(v[f],welded_v[welded_f])
    tri=welded_v[welded_f];fn=mesh.face_normals;hp=abs(fn[:,2])>1-1e-10;z=tri[:,:,2].mean(axis=1)
    error=angle(n[f],fn[:,None,:]);adj=mesh.face_adjacency;edges=mesh.face_adjacency_edges;degree=np.degrees(mesh.face_adjacency_angles)
    def edge_result(mask):
        aa=adj[mask];ev=edges[mask]
        ca=(welded_f[aa[:,0],:,None]==ev[:,None,:]).argmax(axis=1)
        cb=(welded_f[aa[:,1],:,None]==ev[:,None,:]).argmax(axis=1)
        left=f[aa[:,0,None],ca];right=f[aa[:,1,None],cb]
        return {'edges':int(mask.sum()),'endpoints':int(mask.sum()*2),'unsplitEndpoints':int((left==right).sum())}
    per_level=[]
    for level in sorted(set(np.round(z[hp],6))):
        mask=hp&(abs(z-level)<1e-6)
        per_level.append({'zMm':float(level),'faces':int(mask.sum()),'corners':int(mask.sum()*3),
                          'cornerNormalErrorsAbove1Deg':int((error[mask]>1).sum()),'maxNormalErrorDeg':float(error[mask].max())})
    edge_lengths=np.linalg.norm(tri-np.roll(tri,1,axis=1),axis=2)
    aspect=edge_lengths.max(axis=1)**2/np.maximum(2*mesh.area_faces,1e-30)
    upper=hp&(z>7.4)&(fn[:,2]>0)
    maximum_face=int(np.flatnonzero(upper)[np.argmax(error[upper].max(axis=1))])
    skinny_face=int(np.flatnonzero(upper)[np.argmax(aspect[upper])])
    shape=cq.importers.importStep(str(step_path)).val();cad_faces=shape.Faces()
    samples=[]
    for face_index in dict.fromkeys([maximum_face,skinny_face]):
        centre=tuple(tri[face_index].mean(axis=0));distance,cad_index,cad_face=min((q.distance(cq.Vertex.makeVertex(*centre)),i,q) for i,q in enumerate(cad_faces))
        corner=int(np.argmax(error[face_index]));vertex_index=f[face_index,corner]
        incident=np.flatnonzero((f==vertex_index).any(axis=1))
        samples.append({'triangleIndex':face_index,'reason':'max upper-plane normal error' if face_index==maximum_face else 'max upper-plane triangle aspect',
                        'planeZMm':float(z[face_index]),'triangleCoordinatesMm':tri[face_index].tolist(),
                        'triangleAreaMm2':float(mesh.area_faces[face_index]),'longestEdgeMm':float(edge_lengths[face_index].max()),
                        'aspectLongestEdgeOverMinAltitude':float(aspect[face_index]),
                        'nearestCADFaceIndex':cad_index,'nearestCADFaceType':cad_face.geomType(),'distanceToCADMm':distance,
                        'triangleNormal':fn[face_index].tolist(),'CADNormalAtCentroid':list(cad_face.normalAt(centre).toTuple()),
                        'triangleNormalErrorFromCADDeg':float(angle(fn[face_index],np.array(cad_face.normalAt(centre).toTuple()))),
                        'worstCornerIndex':corner,'displayCornerNormal':n[vertex_index].tolist(),
                        'displayCornerNormalErrorFromFaceDeg':float(error[face_index,corner]),
                        'incidentTriangleCountAtCorner':len(incident),'incidentFaceNormalZRange':[float(fn[incident,2].min()),float(fn[incident,2].max())]})
    stl_path=PROJECT/('过程资料/主体与陀尖设计V1/STL/p1-trilobe.stl' if ident=='p1-trilobe' else '过程资料/光顺主体设计V2_20261124/STL/p1-smooth-low.stl')
    source=trimesh.load_mesh(stl_path,process=True);sv=np.asarray(source.vertices);sf=np.asarray(source.faces)
    face_cross=np.cross(sv[sf[:,1]]-sv[sf[:,0]],sv[sf[:,2]]-sv[sf[:,0]])
    legacy=np.zeros_like(sv)
    for col in range(3):np.add.at(legacy,sf[:,col],face_cross)
    legacy/=np.maximum(np.linalg.norm(legacy,axis=1,keepdims=True),1e-15)
    replay_positions=np.round(sv,6)
    same_source_geometry=bool(np.array_equal(replay_positions[sf],v[f]))
    same_legacy_normals=bool(len(n)==len(legacy) and np.array_equal(n,np.round(legacy,6)))
    after_hashes={str(p.relative_to(PROJECT)):digest(p) for p in [mesh_path,step_path]}
    rows.append({'id':ident,'code':part['code'],'meshSha256':before_hashes[str(mesh_path.relative_to(PROJECT))],
                 'catalogMeshHashMatchesFile':digest(mesh_path)==part['meshSha256'],
                 'STEPHashMatchesCatalog':digest(step_path)==part['stepSha256'],
                 'meshVertices':len(v),'geometricWeldedVertices':len(welded_v),'triangles':len(f),
                 'horizontalFaces':int(hp.sum()),'horizontalCorners':int(hp.sum()*3),
                 'horizontalCornerErrorsAbove1Deg':int((error[hp]>1).sum()),'maxHorizontalCornerErrorDeg':float(error[hp].max()),
                 'upperHorizontalFaces':int(upper.sum()),'upperHorizontalCornerErrorsAbove1Deg':int((error[upper]>1).sum()),
                 'perHorizontalLevel':per_level,'edgesAtLeast20Deg':edge_result(degree>=20),
                 'rightAngleEdges':edge_result(abs(degree-90)<.01),'obtuseEdges':edge_result(degree>90.01),
                 'upperHorizontalTriangleAspectPercentiles':{str(p):float(np.percentile(aspect[upper],p)) for p in [50,90,99,100]},
                 'upperHorizontalTrianglesAspectAbove100':int((aspect[upper]>100).sum()),
                 'upperHorizontalTrianglesAspectAbove1000':int((aspect[upper]>1000).sum()),
                 'CADGeometrySamples':samples,'sourceSTLPath':str(stl_path.relative_to(PROJECT)),
                 'sourceSTLWatertight':bool(source.is_watertight),'sourceSTLWindingConsistent':bool(source.is_winding_consistent),
                 'orderedOrientedTrianglesEqualOriginalSTL':same_source_geometry,
                 'legacyAreaWeightedNormalsExactlyReproduceCurrentNormals':same_legacy_normals,
                 'sourceAssetsUnchangedByProbe':before_hashes==after_hashes})
result={'stage':'read-only diagnosis; no fix authorized or implemented by this probe',
        'rootCauseEvidence':'build_library.py SMOOTH_BODY_IDS includes only four p1-smooth-* IDs. p1-trilobe therefore retains unconditional area-weighted normals at welded vertices across CAD hard edges. Plane geometry remains flat while shading normals tilt toward adjacent walls.',
        'sourceTrace':{'path':'陀螺实验室/scripts/build_library.py','smoothBodyIdsLine':41,'gatedCallsLines':[509,523]},
        'parts':rows}
(HERE/'法线独立探针.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(result,ensure_ascii=False,indent=2))
