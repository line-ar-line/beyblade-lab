#!/usr/bin/env python3
from pathlib import Path
import json,hashlib,shutil,zipfile

OUT=Path(__file__).resolve().parents[1]
ROOT=OUT.parent
ARCHIVES=ROOT.parent/'打包归档';ARCHIVES.mkdir(parents=True,exist_ok=True)

if __name__=='__main__':
    d=json.loads((OUT/'validation/geometry.json').read_text())
    assert d['valid_step'] and d['solid_count']==1
    assert d['stl_watertight'] and d['stl_winding_consistent']
    assert d['protected_missing_volume_mm3']==0 and d['protected_added_volume_mm3']==0
    for kind in ['step','stl']:
        assert hashlib.sha256((OUT/d[kind]).read_bytes()).hexdigest()==d[kind+'_sha256']
    assert (OUT/'预览图/烈风天翼S_三视总览.png').exists()
    notes=f'''# 烈风天翼 S：外观参考攻击环 V1

日期：2026-11-16。单位：毫米（mm）。

这是一款根据网络实物照片和用户描述重建的外观适配版，使用已打印适配的 part2 中央接口。外环采用三组回卷机械羽翼，并通过真实的凸脊、凹槽和高低层次表现蓝金银配色。图片没有尺寸标定且部分被遮挡，模型不代表原厂精确尺寸或内部结构。

## 造型

- 三片主翼以 120° 阵列，宽翼沿圆周延展，末端向内收拢；顶面高度、外肩高度和底面均沿弧线变化。
- 三片低位副翼填入主翼之间，形成羽片相叠的视觉效果。
- 连续外边保持近圆形回转轮廓，通过三组凸肩和六处小凹口形成分段机械外缘。
- 三条折线凸脊为实体浮雕；翼面另有三个弧形浅凹槽。它们在单色模型中仍可见。
- 蓝色、金色、银色是预览的示意配色，不代表实际材料。STEP 和 STL 均为一个整体零件，可单色打印；未拆成三个颜色的装配零件。

## 尺寸与材料占用

| 项目 | 数值 |
|---|---:|
| 最大回转包络直径约 | {d['swept_envelope_diameter_mm']:.1f} mm |
| 整体总高 | {d['height_mm']:.1f} mm |
| 中央区域原有总高 | 7.6 mm |
| X / Y 包围盒约 | {d['dimensions_xyz_mm'][0]:.2f} / {d['dimensions_xyz_mm'][1]:.2f} mm |
| 实体材料体积 | {d['volume_mm3']:.2f} mm³ |
| 相对原 part2 体积变化 | {d['volume_change_percent']:+.1f}% |

回转包络来自精细网格采样，表示绕中心旋转占用的最大直径。三向对称的非圆形轮廓，其 X/Y 包围盒可以有小差异；不应据此判定偏心。均匀材料假设下，XY 质心偏移约 0.000003 mm。

本版优先表现宽厚的回卷外翼和连续外圈，材料体积因此增加。实体体积不等于切片后的耗材体积；实际打印重量取决于材料、壁数和填充设置。

## 配合区及验证

基准为用户已打印并确认适配的 `战斗陀螺_参数化重建/STEP/part_02_rebuilt.step`。

- 中心厚度、中心孔、下表面四瓣凹槽、上表面中心四个凸台及原有倒角均直接保留。
- 将导出的 STEP 重新读入，在半径 23.5 mm（Ø47 mm）、Z=-3～21 mm 范围内与基准作双向实体差集，新增体积、缺失体积均为 0 mm³（CAD 内核容差下）。
- STEP 通过有效性检查，并且只有一个实体。
- STL 由同一 STEP 生成；导出后重新读入，确认网格封闭且面朝向一致。
- 完整尺寸、体积、曲面类型、质心和 SHA256 校验值见 `validation/geometry.json`。

本版尚未实际打印、装配或碰撞测试。原接口的几何一致性已经检查，外围的新轮廓和打印后的表现仍需实物验证。切片时应检查外圈斜底面、局部悬垂以及支撑是否接触底部配合面。

## 文件

- `STEP/part2_gale_wing_s.step`：单实体边界模型，可在 SolidWorks 中导入并直接编辑；不含 SolidWorks 原生草图特征树。
- `STL/part2_gale_wing_s.stl`：按 mm、100% 比例导入切片器。
- `预览图/`：蓝金银三视总览、俯视、等轴、侧视、单色几何以及底面配合图。彩色预览只渲染最终实体的外表面。
- `参考资料/`：网络参考图片及来源记录。对比图中左侧为本次参考的烈风天翼 S，右侧是烈风圣翼 S。
- `validation/geometry.json`：验证记录。
- 工作区另有集中目录 `战斗环_STEP/烈风天翼S/烈风天翼S_适配part2.step`。
- 本地构建源码在 `scripts/build_gale.py`，其主翼截面、外缘截面和折线浮雕均有可调参数；依赖工作区基准 STEP 和 `.cad-venv`。本地渲染脚本复用 V2 渲染工具。ZIP 包含成品模型、预览、来源和验证记录。

## 外观参考来源

1. [终极之翼：烈风天翼 S 最强改装（Bilibili）](https://www.bilibili.com/video/BV1CK4y1n72y/)：通过检索详情观察拆下中心盖后的蓝金色外环。
2. [烈风天翼 S 对战烈风圣翼 S（实物对比图来源页）](https://xbeibeix.com/video/BV1Lu411a74A)：参考左侧陀螺的三组回卷翼片和分段外缘。

来源均于 2026-11-16 通过图片检索查看。未从图片推断原厂精确尺寸，金色折线层次也结合了用户的文字描述。
'''
    (OUT/'设计说明.md').write_text(notes)
    collection=ROOT/'战斗环_STEP/烈风天翼S';collection.mkdir(parents=True,exist_ok=True)
    dst=collection/'烈风天翼S_适配part2.step';src=OUT/d['step']
    if dst.exists() and dst.read_bytes()!=src.read_bytes():raise RuntimeError('Existing differing STEP would be overwritten')
    if src.resolve() != dst.resolve():
        shutil.copy2(src,dst)
    assert hashlib.sha256(dst.read_bytes()).hexdigest()==d['step_sha256']
    step_zip=ARCHIVES/'烈风天翼S_攻击环_STEP.zip'
    with zipfile.ZipFile(step_zip,'w',zipfile.ZIP_DEFLATED) as z:z.write(dst,dst.name)
    full_zip=ARCHIVES/'烈风天翼S_攻击环_模型与预览.zip'
    with zipfile.ZipFile(full_zip,'w',zipfile.ZIP_DEFLATED) as z:
        for folder in ['STEP','STL','预览图','参考资料','validation']:
            for f in sorted((OUT/folder).glob('*')):
                if f.is_file():z.write(f,Path('烈风天翼S攻击环')/f.relative_to(OUT))
        z.write(OUT/'设计说明.md',Path('烈风天翼S攻击环/设计说明.md'))
    for path in [step_zip,full_zip]:
        with zipfile.ZipFile(path) as z:
            assert z.testzip() is None
            print(json.dumps({'file':str(path),'entries':len(z.namelist()),'bytes':path.stat().st_size},ensure_ascii=False))
