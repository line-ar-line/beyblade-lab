"""Prepare an isolated native library with independently accepted CAD lofts."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil


def sha(raw):return hashlib.sha256(raw).hexdigest()


def prepare(public_root,profiles_root,output_root,identifiers,canonical_center=None):
    public_root=Path(public_root).resolve();profiles_root=Path(profiles_root).resolve();output_root=Path(output_root).resolve()
    if output_root.exists():raise ValueError('实验库已存在；请使用新目录，避免改变已运行实验的资产。')
    catalog=json.loads((public_root/'catalog.json').read_bytes())
    parts={part['id']:part for part in catalog['parts']}
    accepted=[]
    for identifier in identifiers:
        if identifier not in parts:raise ValueError(f'源目录没有 {identifier}')
        folder=profiles_root/identifier
        descriptor=json.loads((folder/'definition-descriptor.json').read_bytes())['nativeOuterLoftProfile']
        validation_raw=(folder/'validation.json').read_bytes();validation=json.loads(validation_raw)
        if not validation.get('allPassed') or not validation.get('sourceStepUnchanged') or validation['sourceStepSha256']!=parts[identifier].get('stepSha256'):
            raise ValueError(f'{identifier} 未通过相同源STEP的独立CAD检查。')
        error=validation['exactCadAccessibleNormalLineDistanceMm']
        if error['p95']>.05 or error['p99']>.05 or error['sampleMaximum']>.1:
            raise ValueError(f'{identifier} 外可达CAD误差未通过 .05/.1mm 门槛。')
        profile_raw=(folder/'profile.json').read_bytes()
        center_raw=(folder/Path(descriptor['centerMesh']['meshPath']).name).read_bytes()
        if sha(profile_raw)!=descriptor['sha256'] or sha(center_raw)!=descriptor['centerMesh']['sha256']:
            raise ValueError('CAD截面或中心网格SHA与源描述不一致。')
        accepted.append((identifier,descriptor,profile_raw,center_raw,validation_raw))
    equivalence_raw=None;canonical=None
    if canonical_center:
        canonical=next((item for item in accepted if item[0]==canonical_center),None)
        if canonical is None:raise ValueError('公共中心来源必须是本次已接受的环之一。')
        equivalence_raw=(profiles_root/'center-cad-equivalence.json').read_bytes();equivalence=json.loads(equivalence_raw)
        if equivalence.get('radiusMm')!=24:raise ValueError('公共中心缺少R24精确CAD等价证据。')
        rows={row['id']:row for row in equivalence['rows']}
        for identifier in identifiers:
            row=rows.get(identifier,{})
            if row.get('sourceStepSha256')!=parts[identifier].get('stepSha256') or row.get('baselineMissingMm3',1)>1e-8 or row.get('baselineAddedMm3',1)>1e-8:
                raise ValueError(f'{identifier} 缺少同版本STEP的双向中心零差集证明。')
    output_root.mkdir(parents=True)
    shutil.copytree(public_root/'meshes',output_root/'meshes')
    if (public_root/'tip-contact-metadata.json').exists():shutil.copy2(public_root/'tip-contact-metadata.json',output_root/'tip-contact-metadata.json')
    for identifier,source,profile_raw,center_raw,validation_raw in accepted:
        relative=f'/meshes/cad-loft-v4/{identifier}'
        folder=output_root/relative.lstrip('/');folder.mkdir(parents=True)
        (folder/'profile.json').write_bytes(profile_raw);(folder/'center.json').write_bytes(center_raw);(folder/'validation.json').write_bytes(validation_raw)
        descriptor=deepcopy(source)
        descriptor.update(profilePath=relative+'/profile.json',validationPath=relative+'/validation.json',validationSha256=sha(validation_raw))
        descriptor['centerMesh']['meshPath']=relative+'/center.json'
        if canonical:
            shared='/meshes/cad-loft-v4/shared'
            descriptor['centerMesh']={**deepcopy(canonical[1]['centerMesh']),'meshPath':shared+'/center-r24.json','canonicalSourcePartId':canonical_center}
            descriptor.update(centerEquivalencePath=shared+'/center-cad-equivalence.json',centerEquivalenceSha256=sha(equivalence_raw))
        parts[identifier]['nativeOuterLoftProfile']=descriptor
    if canonical:
        shared=output_root/'meshes/cad-loft-v4/shared';shared.mkdir(parents=True)
        (shared/'center-r24.json').write_bytes(canonical[3]);(shared/'center-cad-equivalence.json').write_bytes(equivalence_raw)
    (output_root/'catalog.json').write_text(json.dumps(catalog,ensure_ascii=False,separators=(',',':')),encoding='utf-8')
    result={'publicRoot':str(output_root),'rings':identifiers,'catalogParts':len(parts),'canonicalCenterPartId':canonical_center,'sourceCatalogSha256':sha((public_root/'catalog.json').read_bytes()),'catalogSha256':sha((output_root/'catalog.json').read_bytes()),'note':'Isolated copy; original public catalog and original STEP/meshes are untouched. Only descriptors with independently accepted same-STEP exterior error are registered. An optional common collision center requires exact same-version CAD equivalence; all masses and inertias still use each own source CAD.'}
    (output_root/'loft-library.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    return result


def main():
    parser=argparse.ArgumentParser(description='创建独立的已验收CAD外带仿真库')
    parser.add_argument('--public-root',type=Path,required=True)
    parser.add_argument('--profiles-root',type=Path,required=True)
    parser.add_argument('--output-public-root',type=Path,required=True)
    parser.add_argument('--rings',nargs='+',required=True)
    parser.add_argument('--canonical-center')
    args=parser.parse_args()
    print(json.dumps(prepare(args.public_root,args.profiles_root,args.output_public_root,args.rings,args.canonical_center),ensure_ascii=False,indent=2))


if __name__=='__main__':main()
