"""Package only the four final CAD bodies, with a portable printing note."""
from pathlib import Path
import hashlib
import json
import zipfile

OUT = Path(__file__).resolve().parents[1]
PROJECT = OUT.parents[1]


if __name__ == '__main__':
    rows = json.loads((OUT / 'validation/bodies.json').read_text())['parts']
    properties = {r['id']: r for r in json.loads((OUT / 'validation/物性与重心对比.json').read_text())['parts']}
    audit = json.loads((OUT / 'validation/independent/four_final_steps_independent_audit.json').read_text())
    assert audit['allGatesPass']
    assert json.loads((OUT / 'validation/assembly.json').read_text())['passed']
    lines = ['# 四款光顺 part1 STEP 打印包', '',
             '单位：毫米。四款总高均17.10 mm，最大旋转包络直径约35.00 mm。',
             '保持已打印适配的上下安装接口、中心孔槽与原装配高度；只改变外腹部。',
             '新增曲面G2接合，最小主曲率半径均超过0.8 mm。四款为有效单实体。', '',
             '| 编号 | 设计 | 主体重心 Z mm | 均匀实心PLA估计质量 g |',
             '|---|---|---:|---:|']
    for row in rows:
        p = properties[row['id']]
        lines.append(f'| {row["code"]} | {row["name"].split(" · ")[-1]} | {p["bodyCOMZMm"]:.3f} | {p["massG_uniformPLA"]:.3f} |')
    lines.extend(['', '主体重心Z从原part1底面计量。估计质量采用1.24 g/cm³实心均匀材料；打印填充会改变质量与分布。',
                  '四款体积不同，重心、质量、惯量同时变化；没有据此得出胜率排名。HC的高重心是本组的相对描述。',
                  '建议对比LC和HC，使用相同材料、切片参数及其他配件，记录实测质量。', '',
                  'STEP可直接导入支持STEP的切片软件，或在SolidWorks打开后保存SLDPRT。',
                  'STEP包含真实曲面实体，不包含SolidWorks原生特征树。',
                  '包内两张图片为保存后STEP直接细分渲染的同尺度对比。', ''])
    destination = PROJECT / '打包归档/part1_四款光顺主体_STEP_2026-11-24.zip'
    destination.parent.mkdir(exist_ok=True)
    hashes = {}
    payload = {}
    for row in rows:
        name = f'STEP/{row["code"]}_{Path(row["step"]).name}'
        content = (PROJECT / row['step']).read_bytes()
        hashes[name] = hashlib.sha256(content).hexdigest()
        assert hashes[name] == row['stepSha256']
        payload[name] = content
    payload['README.md'] = ('\n'.join(lines)).encode('utf-8')
    payload['STEP_SHA256.json'] = (json.dumps(hashes, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    for name in ['四款光顺主体_实际CAD对比.png', '四款光顺主体_底侧曲面对比.png']:
        payload['预览图/' + name] = (OUT / '预览图' / name).read_bytes()
    with zipfile.ZipFile(destination, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in payload.items():
            archive.writestr(name, content)
    with zipfile.ZipFile(destination) as archive:
        assert archive.testzip() is None
        assert sum(name.endswith('.step') for name in archive.namelist()) == 4
        for name, expected in hashes.items():
            assert hashlib.sha256(archive.read(name)).hexdigest() == expected
    (OUT / '发布记录/打印包验收.json').write_text(json.dumps({
        'passed': True, 'path': str(destination.relative_to(PROJECT)),
        'zipSha256': hashlib.sha256(destination.read_bytes()).hexdigest(),
        'bytes': destination.stat().st_size, 'stepHashes': hashes,
        'crcAndAllFourSourceSTEPHashesMatch': True
    }, ensure_ascii=False, indent=2) + '\n')
    print(destination)
    print(f'{destination.stat().st_size / 1024 / 1024:.2f} MiB; four source STEP hashes and archive CRC verified')
