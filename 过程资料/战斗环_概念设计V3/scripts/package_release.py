#!/usr/bin/env python3
"""Collect the validated H/I solids, previews and checks for delivery."""
from pathlib import Path
import json,hashlib,shutil,zipfile

OUT=Path(__file__).resolve().parents[1]
ROOT=OUT.parent
ARCHIVES=ROOT.parent/'打包归档';ARCHIVES.mkdir(parents=True,exist_ok=True)
COLLECTION=ROOT/'战斗环_STEP/概念设计V3'

if __name__=='__main__':
    data=json.loads((OUT/'designs.json').read_text())
    assert [d['id'] for d in data]==['H','I']
    for d in data:
        assert d['valid_step'] and d['solid_count']==1 and d['stl_watertight'] and d['stl_winding_consistent']
        assert d['protected_added_volume_mm3']==0 and d['protected_missing_volume_mm3']==0
        for ext in ['step','stl']:
            assert hashlib.sha256((OUT/d[ext]).read_bytes()).hexdigest()==d[ext+'_sha256']
        assert (OUT/'预览图'/f'{d["id"]}_{d["name"]}_三视预览.png').exists()
    assert (OUT/'预览图/两款新战斗环_总览.png').exists()
    rows='\n'.join(f'| {d["id"]} · {d["name"]} | {d["swept_envelope_diameter_mm"]:.1f} | {d["height_mm"]:.1f} | {d["volume_change_percent"]:+.1f}% |' for d in data)
    notes=f'''# 战斗环 V3：交织曲面与折面装甲

日期：2026-11-16。所有尺寸按毫米（mm）。

两款是同一个 part2 的可替换外环方案，直接保留用户已打印验证适配的原件中心。预览图均由实际导出的 STEP 实体渲染。

## 两款设计

**H · 双螺旋交织环**：两条连续闭合翼带在径向和高度方向起伏，形成上下交织的结构；四处斜肋将翼带连接到主体。翼带截面宽 3.0 mm、厚 2.8 mm，边角为 0.4 mm 斜面。控制截面上的径向带间间隙为 1.8 mm、轴向间隙为 2.0 mm。两条翼带彼此没有体积重叠，整体通过支撑肋连接为一个实体。“双螺旋”描述外观，实际为两条闭合的环形波浪翼带。

**I · 三向折面装甲环**：三组宽前缘楔形装甲，表面由明确的斜面组成，向顶部脊线收拢；三个三角凹槽嵌入高位肩部，三片低位支撑翼位于主装甲之间。主体采用三维多面体构造，每个位置的顶面和底面高度不同。顶部凹槽底面在 Z=7.9 mm，大块斜面直接相交形成明确的折线。

H 更突出通透与交织；I 更突出宽接触前缘、硬朗块面和主次层次。这些是几何设计取向，尚未通过对战验证性能。

## 尺寸

| 方案 | 最大回转包络直径约 / mm | 整体总高约 / mm | 相对原 part2 实体体积 |
|---|---:|---:|---:|
{rows}

中心区域仍是原来的 7.6 mm 总高，原有局部厚度没有修改。外环局部高度和外径增加。回转包络由精细三角网格采样，表中展示到 0.1 mm。三向非圆形轮廓的 X/Y 包围盒会随摆放角度不同，不能用其差值判断是否偏心；完整包围盒和质心记录在 validation 中。

实体体积变化用于比较材料占用，实际打印重量还受材料、填充率和壁数影响。

## 配合区与文件验证

- 基准为 `战斗陀螺_参数化重建/STEP/part_02_rebuilt.step`，即此前已打印适配的重建零件。
- 中心孔、下表面四瓣凹槽、上表面中心四个凸台、对应倒角及中心厚度均保留。
- 两款 STEP 导出后重新读入，在半径 23.5 mm（Ø47 mm）、Z=-3～21 mm 的圆柱范围内与基准进行双向实体差集，两款的新增体积与缺失体积都为 0 mm³（CAD 内核容差下）。
- 两款 STEP 均为有效的单一实体；对应 STL 重新读入后均封闭、面朝向一致。
- 均匀材料假设下的 XY 质心偏移小于 0.001 mm；这不等同于实物打印后的动平衡测试。
- 文件校验值、CAD 表面类型、体积和完整尺寸见 `validation/H.json`、`validation/I.json`。

## 使用与文件位置

- `STEP/`：供 SolidWorks 等 CAD 软件导入。导入后是可直接编辑的边界实体，不包含 SolidWorks 原生草图特征树。
- `STL/`：用于切片，按 mm、100% 比例导入。
- `预览图/`：总览、两款各自的等轴/俯视/侧视组合图、单色形态图、底面图。
- 灰色表示保留的中心配合区，彩色表示新外环；配色仅用于展示，零件是一个整体实体，可以单色打印。
- 工作区的 STEP 集中目录为 `战斗环_STEP/概念设计V3/`，分别命名为 `H_双螺旋交织环.step`、`I_三向折面装甲环.step`。
- 本地复建脚本位于 `scripts/`；构建脚本依赖原基准 STEP 和 `.cad-venv`，渲染脚本复用 V2 渲染模块。交付 ZIP 包含模型、预览、说明和验证记录。

本次没有进行实物打印或碰撞测试。H 的翼带下方有较长悬垂，切片时建议检查并设置局部支撑；I 的斜底面也需要检查悬垂区域。底部配合面附近的支撑接触方式会影响打印后的装配精度。
'''
    (OUT/'设计说明.md').write_text(notes)
    COLLECTION.mkdir(parents=True,exist_ok=True)
    for d in data:
        src=OUT/d['step'];dst=COLLECTION/f'{d["id"]}_{d["name"]}.step'
        if dst.exists() and dst.read_bytes()!=src.read_bytes():
            raise RuntimeError(f'Existing differing STEP: {dst}')
        if src.resolve() != dst.resolve():
            shutil.copy2(src,dst)
        assert hashlib.sha256(dst.read_bytes()).hexdigest()==d['step_sha256']
    # This is an intermediate file created during this task, never a deliverable.
    (OUT/'validation/I_debug.step').unlink(missing_ok=True)
    step_zip=ARCHIVES/'战斗环_V3_HI_STEP.zip'
    with zipfile.ZipFile(step_zip,'w',zipfile.ZIP_DEFLATED) as z:
        for f in sorted(COLLECTION.glob('*.step')):z.write(f,f.relative_to(COLLECTION))
    full_zip=ARCHIVES/'战斗环_V3_HI_模型与预览.zip'
    with zipfile.ZipFile(full_zip,'w',zipfile.ZIP_DEFLATED) as z:
        for folder in ['STEP','STL','预览图','validation']:
            for f in sorted((OUT/folder).glob('*')):
                if f.is_file():z.write(f,Path('战斗环V3')/f.relative_to(OUT))
        for file in ['设计说明.md','designs.json']:z.write(OUT/file,Path('战斗环V3')/file)
    for f in [step_zip,full_zip]:
        with zipfile.ZipFile(f) as z:
            assert z.testzip() is None
            print(json.dumps({'zip':str(f),'files':len(z.namelist()),'bytes':f.stat().st_size,'sha256':hashlib.sha256(f.read_bytes()).hexdigest()},ensure_ascii=False),flush=True)
