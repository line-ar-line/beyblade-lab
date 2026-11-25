#!/usr/bin/env python3
from pathlib import Path
import hashlib,json,importlib.util
import numpy as np,trimesh
OUT=Path(__file__).resolve().parent;PROJECT=OUT.parents[1];APP=PROJECT/'陀螺实验室';PUBLIC=APP/'public'
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def write(p,o):p.write_text(json.dumps(o,ensure_ascii=False,indent=2,allow_nan=False)+'\n')

def main():
 registry=json.loads((OUT/'registration.json').read_text());before=json.loads((OUT/'assets-before.json').read_text());cat_before=json.loads((OUT/'catalog-before.json').read_text());catalog=json.loads((PUBLIC/'catalog.json').read_text());old={p['id']:p for p in cat_before['parts']};now={p['id']:p for p in catalog['parts']}
 bad=[p for p,h in before.items() if not (PUBLIC/p).exists() or digest(PUBLIC/p)!=h];assert not bad,bad
 changed=[]
 for ident,part in old.items():
  for key,value in part.items():
   if now[ident].get(key)!=value:changed.append((ident,key))
 assert not changed,changed
 approved=json.loads((OUT/'approved-parts.json').read_text())['ids'];assert set(now)-set(old)==set(approved)
 rows=[]
 for step,entry in registry['partsByStep'].items():
  d=now[entry['definition']['id']];ident=d['id'];model=PUBLIC/d['stepUrl'].lstrip('/');source=PROJECT/step;original=PROJECT/entry['originalResearchStep'];assert digest(model)==digest(source)==digest(original)==entry['originalStepSha256']
  meshpath=PUBLIC/d['meshUrl'].lstrip('/');data=json.loads(meshpath.read_text());m=trimesh.Trimesh(vertices=np.asarray(data['positions']).reshape(-1,3),faces=np.asarray(data['indices']).reshape(-1,3),process=True);m.update_faces(m.nondegenerate_faces());assert m.is_watertight and m.is_winding_consistent
  assert digest(meshpath)==d['meshSha256']
  for c in d.get('nativeContactMeshes',[]):assert digest(PUBLIC/c['meshPath'].lstrip('/'))==c['sha256']
  if d['role']=='tip':assert abs(d['dimensions'][2]-16)<1e-7
  assert d['researchOnly'] and d['performanceValidated'] is False and d['designHypothesis']
  rows.append({'id':ident,'step':step,'sourceSha256':digest(source),'publicModelSha256':digest(model),'meshSha256':digest(meshpath),'previewSha256':digest(PUBLIC/d['previewUrl'].lstrip('/')),'meshWatertight':bool(m.is_watertight),'meshWindingConsistent':bool(m.is_winding_consistent),'nativeContactComponents':len(d.get('nativeContactMeshes',[])),'radialProfilePreserved':d.get('nativeContactRadialProfile')==entry['definition'].get('nativeContactRadialProfile')})
 # A future full build can classify every source without regenerating assets.
 sp=importlib.util.spec_from_file_location('builder',APP/'scripts/build_library.py');builder=importlib.util.module_from_spec(sp);sp.loader.exec_module(builder);ids=[builder.definition(p)[0]['id'] for p in sorted((PROJECT/'STEP零件库').rglob('*.step'))];assert len(ids)==len(set(ids))==len(old)+len(approved)
 report={'publishedCount':len(rows),'catalogCount':len(now),'previousPartsCount':len(old),'allPreviousAssetBytesUnchanged':True,'previousAssetCount':len(before),'allPreviousCatalogFieldValuesUnchanged':True,'allSourceStepsRecognized':True,'sourceStepCount':len(ids),'researchOnly':True,'performanceValidated':False,'registeredParts':rows,'catalogSha256':digest(PUBLIC/'catalog.json')}
 write(OUT/'publication-report.json',report);(OUT/'catalog-after.json').write_bytes((PUBLIC/'catalog.json').read_bytes());(OUT/'assembly-validation-after.json').write_bytes((PUBLIC/'assembly-validation.json').read_bytes())
 support_before=OUT/'assets-before-print-support.json'
 if support_before.exists():
  prior=json.loads(support_before.read_text());assert all(digest(PUBLIC/path)==h for path,h in prior.items());report['allPreManufacturingReleaseAssetsUnchanged']=True;report['preManufacturingAssetCount']=len(prior)
  previous_catalog=OUT/'catalog-before-print-support.json'
  if previous_catalog.exists():
   previous_rows={p['id']:p for p in json.loads(previous_catalog.read_text())['parts']}
   changes=[(ident,key) for ident,part in previous_rows.items() for key,value in part.items() if now[ident].get(key)!=value]
   assert not changes,changes
   report['allPreManufacturingCatalogFieldValuesUnchanged']=True;report['preManufacturingCatalogCount']=len(previous_rows)
  write(OUT/'publication-report.json',report)
 followup_before=OUT/'assets-before-followup.json'
 if followup_before.exists():
  prior=json.loads(followup_before.read_text());assert all(digest(PUBLIC/path)==h for path,h in prior.items())
  previous_rows={p['id']:p for p in json.loads((OUT/'catalog-before-followup.json').read_text())['parts']}
  changes=[(ident,key) for ident,part in previous_rows.items() for key,value in part.items() if now[ident].get(key)!=value];assert not changes,changes
  report.update({'allPreFollowupAssetBytesUnchanged':True,'preFollowupAssetCount':len(prior),'allPreFollowupCatalogFieldValuesUnchanged':True,'preFollowupCatalogCount':len(previous_rows)})
  for ident in ['R01-low-recoil','R02-rim-inertia','R03-bidirectional']:
   d=now[ident]['nativeOuterLoftProfile']
   for path_key,hash_key in [('profilePath','sha256'),('validationPath','validationSha256'),('centerEquivalencePath','centerEquivalenceSha256')]:assert digest(PUBLIC/d[path_key].lstrip('/'))==d[hash_key],(ident,path_key)
   assert digest(PUBLIC/d['centerMesh']['meshPath'].lstrip('/'))==d['centerMesh']['sha256']
   for evidence in now[ident]['cadLoftSeamEvidence']:assert digest(PUBLIC/evidence['url'].lstrip('/'))==evidence['sha256']
  report['cadLoftEvidenceHashesPassed']=True;write(OUT/'publication-report.json',report)
 print('Published',len(rows),'Catalog',len(now),'Old asset hashes unchanged',len(before),flush=True)

if __name__=='__main__':main()
