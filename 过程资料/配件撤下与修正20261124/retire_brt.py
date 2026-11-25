"""Withdraw rejected research parts from the active library and public assets."""
import hashlib
import json
from pathlib import Path
import re
import shutil

PROJECT = Path(__file__).resolve().parents[2]
APP = PROJECT / '陀螺实验室'
PUBLIC = APP / 'public'
ARCHIVE = PROJECT / '弃用归档/2026-11-24_BRT研究系列'
RECORD = Path(__file__).resolve().parent
PATTERN = r'^[BRT]0[1-9](?:[-_]|$)'


def read(path):
    return json.loads(path.read_text())


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')


def snapshot(path):
    destination = RECORD / '修正前' / path.relative_to(PROJECT)
    if path.exists() and not destination.exists():
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)


def move(path):
    if not path.exists():
        return
    destination = ARCHIVE / path.relative_to(PROJECT)
    assert not destination.exists(), destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(path), destination)
    moved.append(str(path.relative_to(PROJECT)))


if __name__ == '__main__':
    catalog = read(PUBLIC / 'catalog.json')
    withdrawn = [row for row in catalog['parts'] if re.match(PATTERN, row['id'])]
    assert len(withdrawn) == 19, 'Run once against the reviewed 50-part release'
    retired_ids = {row['id'] for row in withdrawn}
    moved = []
    snapshot(PUBLIC / 'catalog.json')
    snapshot(PUBLIC / 'assembly-validation.json')
    for stem in ['p1-trilobe', 'p4-tip-flat']:
        for folder, extension in [('models', 'step'), ('meshes', 'json'), ('thumbs', 'webp')]:
            snapshot(PUBLIC / folder / f'{stem}.{extension}')
    design = PROJECT / '过程资料/主体与陀尖设计V1'
    for name in ['scripts/build_variants.py', 'validation/bodies.json', 'validation/tips.json',
                 'validation/tip-contact.json', 'validation/assembly.json']:
        snapshot(design / name)
    catalog['parts'] = [row for row in catalog['parts'] if row['id'] not in retired_ids]
    assert len(catalog['parts']) == 31
    write(PUBLIC / 'catalog.json', catalog)
    validation = read(PUBLIC / 'assembly-validation.json')
    validation['parts'] = [row for row in validation['parts'] if row['id'] not in retired_ids]
    validation['allRingVariantsChecks'] = [row for row in validation['allRingVariantsChecks']
                                         if row.get('partId') not in retired_ids]
    validation['geometryMethods']['mesh'].pop('registeredResearchSources', None)
    write(PUBLIC / 'assembly-validation.json', validation)
    registry_path = PROJECT / '过程资料/研究候选发布20261123/registration.json'
    registry = read(registry_path)
    snapshot(registry_path)
    registry['partsByStep'] = {}
    registry['partMetadataOverrides'] = {key: value for key, value in registry['partMetadataOverrides'].items()
                                         if key not in retired_ids}
    registry['sharedAssetCopies'] = [entry for entry in registry['sharedAssetCopies']
                                     if '/ring-gale-final/' in entry['target']]
    registry['retiredAt'] = '2026-11-24'
    registry['retirementReason'] = '用户撤下B/R/T系列；无可靠对战选型结果，几何质量未获采纳。'
    write(registry_path, registry)
    write(APP / 'library-policy.json', {'schemaVersion': 1, 'updatedOn': '2026-11-24',
          'retiredIdPattern': PATTERN, 'retiredIds': sorted(retired_ids),
          'reason': registry['retirementReason']})
    for part in ['part1', 'part2_战斗环', 'part4']:
        move(PROJECT / 'STEP零件库' / part / '研究候选20261123')
    for folder in ['models', 'thumbs']:
        move(PUBLIC / folder / 'research-20261123')
    # Keep the final Gale ring's existing collision assets; all others belong
    # to rejected research designs and must not remain publicly downloadable.
    research_meshes = PUBLIC / 'meshes/research-20261123'
    for path in list(research_meshes.iterdir()):
        if path.name == 'partitions':
            for partition in list(path.iterdir()):
                if partition.name != 'ring-gale-final':
                    move(partition)
        else:
            move(path)
    move(PUBLIC / 'meshes/cad-loft-v4')
    move(PUBLIC / 'data/research/batches')
    write(PUBLIC / 'data/research/batches/index.json', {'schemaVersion': 1, 'batches': []})
    metadata = PUBLIC / 'tip-contact-metadata.json'
    if metadata.exists():
        snapshot(metadata)
        data = read(metadata)
        if isinstance(data, dict):
            data = {key: value for key, value in data.items() if key not in retired_ids}
            if isinstance(data.get('parts'), list):
                data['parts'] = [row for row in data['parts'] if row['id'] not in retired_ids]
        write(metadata, data)
    for path in list((PROJECT / '打包归档').iterdir()):
        if path.name.startswith(('研究候选_STEP_20261123_19件', 'R01_C3_')):
            move(path)
    write(RECORD / '撤下记录.json', {'date': '2026-11-24', 'removedIds': sorted(retired_ids),
          'beforeCount': 50, 'afterCount': 31, 'movedPaths': moved,
          'remainingIds': [row['id'] for row in catalog['parts']],
          'catalogSha256': hashlib.sha256((PUBLIC / 'catalog.json').read_bytes()).hexdigest()})
    (ARCHIVE / '已弃用.md').write_text('# 已弃用：B / R / T 研究系列\n\n'
        '2026-11-24，按用户要求从当前 STEP 库、网站选项和下载入口撤下。'
        '这些研究件没有形成可靠的对战选型结论，且建模质量或接触面设计未获采纳。'
        '本目录仅留撤下前证据，不能作为当前打印推荐。原研究数据与冻结快照属于历史记录。\n')
    print(f'Withdrew {len(retired_ids)} parts; {len(catalog["parts"])} active parts; {len(moved)} paths archived.')
