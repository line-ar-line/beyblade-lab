#!/usr/bin/env python3
"""Register approved research STEP copies; asset generation remains incremental."""
from pathlib import Path
import json,hashlib,shutil,datetime
OUT=Path(__file__).resolve().parent;PROJECT=OUT.parents[1];APP=PROJECT/'陀螺实验室';PUBLIC=APP/'public';RESEARCH=PROJECT/'研究与优化/2026-11-23_四小时迭代/CAD候选'

def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def write(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2,allow_nan=False)+'\n')

def main():
 policy=APP/'library-policy.json'
 if policy.exists() and json.loads(policy.read_text()).get('retiredIds'):
  raise SystemExit('B/R/T研究系列已于2026-11-24撤下；此历史发布入口已停用。')
 before={str(p.relative_to(PUBLIC)):digest(p) for folder in ['models','meshes','thumbs'] for p in (PUBLIC/folder).rglob('*') if p.is_file()}
 if not (OUT/'assets-before.json').exists():write(OUT/'assets-before.json',before)
 if not (OUT/'catalog-before.json').exists():(OUT/'catalog-before.json').write_bytes((PUBLIC/'catalog.json').read_bytes())
 if not (OUT/'assembly-validation-before.json').exists():(OUT/'assembly-validation-before.json').write_bytes((PUBLIC/'assembly-validation.json').read_bytes())
 first=json.loads((RESEARCH/'manifest.json').read_text())['parts'];causal=[p for p in json.loads((RESEARCH/'manifest-causal.json').read_text())['parts'] if p['definition']['id'].startswith(('R07','R08'))];manufacturing=json.loads((RESEARCH/'manifest-print.json').read_text())['parts']
 followup=[]
 for name in ['manifest-followup.json','manifest-followup-body.json']:
  followup.extend(json.loads((RESEARCH/name).read_text())['parts'])
 entries=first+causal+manufacturing+followup
 registry={'version':1,'researchOnly':True,'createdAt':datetime.datetime.now(datetime.timezone.utc).isoformat(),'partsByStep':{},'partMetadataOverrides':{},'sharedAssetCopies':[]}
 for entry in entries:
  d=dict(entry['definition']);ident=d['id'];role=d['role'];r=json.loads((RESEARCH/'validation'/f'{ident}.json').read_text());original=(RESEARCH/entry['stepPath']).resolve();assert digest(original)==d['stepSha256']
  folder=PROJECT/'STEP零件库'/({'body':'part1','ring':'part2_战斗环','tip':'part4'}[role])/'研究候选20261123';folder.mkdir(parents=True,exist_ok=True);step=folder/f"{ident}_{d['name']}.step"
  if step.exists():assert digest(step)==digest(original),step
  else:shutil.copyfile(original,step)
  assert digest(step)==digest(original)
  d.update({'code':ident.split('-')[0],'historical':False,'researchOnly':True,'performanceValidated':False,
   'family':'研究候选 20261123 · '+{'body':'主体','ring':'攻击环','tip':'一体陀尖'}[role],
   'researchFamily':d['family'],'releaseStatus':'experimental','designHypothesis':d['hypothesis'],
   'designNote':'研究候选：接口与等高通过 CAD 核验，尚未完成打印及性能验证。'+d['hypothesis'],
   'researchSourceStep':str(original.relative_to(PROJECT)),'sourceStepSha256':digest(original),
   'researchEvidenceDirectory':str(RESEARCH.relative_to(PROJECT)),'defaultUseCadPartitions':False})
  if ident.startswith(('R05-print','R06-print')):
   d['printingAdvice']='打印前需先用相同材料/层高/冷却验证12.5 mm桥接试条；设计含18条全高支撑肋和每室Ø2通孔，尚无完整实物打印结果。'
  if ident.startswith('T06'):
   d['printingAdvice']='中心突出0.40mm；打印后量台阶尺寸再复测。原生几何支承通过，不代表动态性能或打印尺寸已验证。'
  if ident.startswith('B05'):
   d['printingAdvice']='低重心外壳保持原接口与总高；固定尖点静态净空已核验，圆球滚动及动态恢复仍需复测。'
  copies=[];publishedComponents=[]
  if ident.startswith('B05'):
   evidence=[]
   for name in ['B05-final-property-validation.json','B05-sector-property-convergence.json','B05-analytic-full-properties.json','B05-property-convergence.json']:
    source=RESEARCH/'validation'/name;target='meshes/research-20261123/properties/'+name;copies.append({'source':str(source.relative_to(PROJECT)),'target':target,'sha256':digest(source)});evidence.append({'url':'/'+target,'sha256':digest(source)})
   d['propertyIntegrationEvidence']=evidence
  for component in d.get('nativeContactMeshes',[]):
   component=dict(component);source=(RESEARCH/component['meshPath']).resolve();assert digest(source)==component['sha256']
   target='meshes/research-20261123/contacts/'+source.name;copies.append({'source':str(source.relative_to(PROJECT)),'target':target,'sha256':digest(source)});component['meshPath']='/'+target
   # Replace in a fresh list, preserving the exact radial-profile metadata.
   publishedComponents.append(component)
  if d.get('nativeContactMeshes'):
   d['nativeContactMeshes']=publishedComponents
  registry['partsByStep'][str(step.relative_to(PROJECT))]={'definition':d,'assetNamespace':'research-20261123',
   'thumbnailSource':str((RESEARCH/'预览图'/f'{ident}_iso.png').relative_to(PROJECT)),
   'verifiedStl':str((RESEARCH/'STL'/f'{ident}.stl').relative_to(PROJECT)),
   'meshToleranceMm':.018,'meshAngularToleranceRad':.07,'contactAssetCopies':copies,
   'originalResearchStep':str(original.relative_to(PROJECT)),'originalStepSha256':digest(original)}
 # Ring partitions are available as metadata; their use remains opt-in.
 partition=json.loads((RESEARCH/'collision-partitions/manifest.json').read_text())
 for part in partition['parts']:
  ident=part['id'];components=[]
  for component in part['nativeContactMeshes']:
   c=dict(component);source=RESEARCH/c['meshPath'];target=f'meshes/research-20261123/partitions/{ident}/'+source.name
   registry['sharedAssetCopies'].append({'source':str(source.relative_to(PROJECT)),'target':target,'sha256':digest(source)});c['meshPath']='/'+target;components.append(c)
  support=RESEARCH/part['supportProbesPath'];support_target=f'meshes/research-20261123/partitions/{ident}/source-support-probes.json';registry['sharedAssetCopies'].append({'source':str(support.relative_to(PROJECT)),'target':support_target,'sha256':digest(support)})
  registry['partMetadataOverrides'][ident]={'nativeContactMeshes':components,'useCadPartitions':False,'defaultUseCadPartitions':False,
   'cadPartitionEvidence':{'centerRadiusMm':23.5,'outerSectors':12,'sourceStepSha256':part['sourceStepSha256'],'relativePartitionVolumeDifference':part['relativePartitionVolumeDifference'],'supportProbesUrl':'/'+support_target,'massFromPartitions':False}}
 # Approved native strategy is opt-in; copy its canonical evidence byte-for-byte.
 canonical=APP/'experiments/libraries/cad-loft-v4-canonical/public'
 canonical_rows={p['id']:p for p in json.loads((canonical/'catalog.json').read_text())['parts']}
 for source in sorted((canonical/'meshes/cad-loft-v4').rglob('*')):
  if source.is_file():
   target=str(source.relative_to(canonical));registry['sharedAssetCopies'].append({'source':str(source.relative_to(PROJECT)),'target':target,'sha256':digest(source)})
 seam_evidence=[]
 for name,target_name in [('cad-loft-native-seam-intervals.json','native-seams.json'),('cad-loft-native-static-contact-probes.json','native-static-contact-probes.json')]:
  source=RESEARCH/'validation'/name;target='meshes/cad-loft-v4/audits/'+target_name
  registry['sharedAssetCopies'].append({'source':str(source.relative_to(PROJECT)),'target':target,'sha256':digest(source)});seam_evidence.append({'url':'/'+target,'sha256':digest(source)})
 for ident in ['R01-low-recoil','R02-rim-inertia','R03-bidirectional']:
  registry['partMetadataOverrides'].setdefault(ident,{}).update({'nativeOuterLoftProfile':canonical_rows[ident]['nativeOuterLoftProfile'],
   'cadLoftSeamEvidence':seam_evidence,'cadLoftOptIn':True,
   'cadLoftResearchNote':'细分外带实验策略；内部接缝采样最大7.275微米，角分片可产生近重复接触约束；不构成动态性能保证。'})
 write(OUT/'registration.json',registry)
 write(OUT/'approved-parts.json',{'ids':[p['definition']['id'] for p in entries],'stepCount':len(entries),'sourceManifest':str(RESEARCH.relative_to(PROJECT)),'sourceAssetsUnchanged':True})
 print('Registered approved parts:',len(entries),flush=True)
 print(','.join(p['definition']['id'] for p in entries),flush=True)

if __name__=='__main__':main()
