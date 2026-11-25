"""Collect the current, accepted part1 and cap designs without changing CAD."""
from pathlib import Path
import csv
import hashlib
import json
import shutil
import zipfile

import cadquery as cq
import trimesh
from PIL import Image, ImageDraw, ImageFont

PROJECT = Path(__file__).resolve().parents[2]
OUT = PROJECT / "打包归档/今日打印_2026-11-25_part1与盖子"
CATALOG = json.loads((PROJECT / "陀螺实验室/public/catalog.json").read_text())
PARTS = {p["id"]: p for p in CATALOG["parts"]}
META = json.loads((PROJECT / "过程资料/光顺主体设计V2_20261124/validation/bodies.json").read_text())
SMOOTH = {p["id"]: p for p in META["parts"]}

ROWS = [
    ("p1-smooth-low", "P1-LC_part1_低腹圆肩", 1, "01_优先打印", "STEP零件库/part1/光顺曲面V2/part1_低腹圆肩.step"),
    ("p1-smooth-mid", "P1-MC_part1_中腹鼓形", 1, "01_优先打印", "STEP零件库/part1/光顺曲面V2/part1_中腹鼓形.step"),
    ("p1-smooth-high", "P1-HC_part1_高腹收腰", 1, "01_优先打印", "STEP零件库/part1/光顺曲面V2/part1_高腹收腰.step"),
    ("p1-smooth-triwave", "P1-TW_part1_三瓣流线", 1, "01_优先打印", "STEP零件库/part1/光顺曲面V2/part1_三瓣流线.step"),
    ("p3-baseline", "P3_part3_锁轴顶盖", 6, "01_优先打印", "STEP零件库/part3/打印适配基准/part3_参数化基准.step"),
    ("p5-baseline", "P5_part5_上侧配合环", 4, "01_优先打印", "STEP零件库/part5/打印适配基准/part5_参数化基准.step"),
    ("p1-trilobe", "P1-3L_part1_三瓣弧肩_当前修正版", 1, "02_按需补打", "STEP零件库/part1/外形方案/part1_三瓣弧肩外壳.step"),
    ("p6-baseline", "P6_part6_镜像上侧配合环", 2, "02_按需补打", "STEP零件库/part6/打印适配基准/part6_参数化基准.step"),
]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    assert len(PARTS) == 35
    records = []
    for ident, name, count, group, rel in ROWS:
        source = PROJECT / rel
        part = PARTS[ident]
        assert not part.get("historical")
        web_step = PROJECT / "陀螺实验室/public" / part["stepUrl"].lstrip("/")
        assert digest(source) == digest(web_step)
        if part.get("stepSha256"):
            assert digest(source) == part["stepSha256"]
        step = OUT / group / "STEP" / (name + ".step")
        stl = OUT / group / "STL" / (name + ".stl")
        step.parent.mkdir(parents=True, exist_ok=True)
        stl.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, step)
        shape = cq.importers.importStep(str(step)).val()
        assert shape.isValid() and len(shape.Solids()) == 1
        assert len(shape.Shells()) == 1 and shape.Shells()[0].Closed()
        bounds = shape.BoundingBox()
        dims = [bounds.xlen, bounds.ylen, bounds.zlen]
        if ident.startswith("p1-"):
            assert abs(dims[2] - 17.1) < 1e-6
        reused = ident in SMOOTH
        if reused:
            meta = SMOOTH[ident]
            assert digest(source) == meta["stepSha256"]
            verified_stl = PROJECT / meta["stl"]
            assert digest(verified_stl) == meta["stlSha256"]
            shutil.copy2(verified_stl, stl)
        else:
            cq.exporters.export(shape, str(stl), exportType="STL", tolerance=.012, angularTolerance=.04)
            mesh = trimesh.load_mesh(stl, process=True)
            mesh.merge_vertices(digits_vertex=7)
            mesh.update_faces(mesh.nondegenerate_faces())
            mesh.remove_unreferenced_vertices()
            mesh.export(stl)
        mesh = trimesh.load_mesh(stl, process=True)
        components = mesh.split(only_watertight=False)
        assert mesh.is_watertight and mesh.is_winding_consistent
        assert len(components) == 1 and mesh.volume > 0
        volume_error = abs(mesh.volume - shape.Volume()) / shape.Volume()
        assert volume_error < .001
        records.append({
            "id": ident, "code": part["code"], "name": part["name"],
            "group": group, "suggestedCopies": count, "units": "mm",
            "source": rel, "sourceSha256": digest(source),
            "step": str(step.relative_to(OUT)), "stepSha256": digest(step),
            "stl": str(stl.relative_to(OUT)), "stlSha256": digest(stl),
            "stepValid": True, "stepSolids": 1, "stepClosedShells": 1,
            "dimensionsMm": dims, "cadVolumeMm3": shape.Volume(),
            "stlWatertight": True, "stlWindingConsistent": True, "stlComponents": 1,
            "stlTriangles": len(mesh.faces), "stlVolumeErrorRelative": float(volume_error),
            "stlReusesValidatedSource": reused,
            "tessellationSettings": {"linearToleranceMm": .012, "angularToleranceRad": .04},
        })
        print(f"{part['code']}: valid STEP; closed STL, {len(mesh.faces)} triangles", flush=True)
    preview = OUT / "预览"
    preview.mkdir(exist_ok=True)
    for name in ["四款光顺主体_实际CAD对比.png", "四款光顺主体_底侧曲面对比.png"]:
        shutil.copy2(PROJECT / "过程资料/光顺主体设计V2_20261124/预览图" / name, preview / name)
    font = ImageFont.truetype("/System/Library/Fonts/STHeiti Medium.ttc", 27)
    small = ImageFont.truetype("/System/Library/Fonts/STHeiti Light.ttc", 20)
    image = Image.new("RGB", (1320, 550), "#f4f6f8")
    draw = ImageDraw.Draw(image)
    draw.text((28, 20), "盖类件识别：P3 顶盖 + P5 上侧配合环；P6 为镜像备选", font=font, fill="#172c3e")
    for i, (ident, title, subtitle) in enumerate([
        ("p3-baseline", "P3 · 锁轴／顶盖", "建议 6 件 | Ø21 × 10.20 mm"),
        ("p5-baseline", "P5 · 上侧配合环", "建议 4 件 | Ø40 × 5.00 mm"),
        ("p6-baseline", "P6 · 镜像配合环", "按需 2 件 | 与 P5 二选一"),
    ]):
        thumb = Image.open(PROJECT / "陀螺实验室/public/thumbs" / (ident + ".webp")).convert("RGB")
        thumb.thumbnail((420, 340))
        image.paste(thumb, (440*i+(440-thumb.width)//2, 78))
        draw.text((440*i+45, 430), title, font=font, fill="#172c3e")
        draw.text((440*i+45, 477), subtitle, font=small, fill="#425768")
    image.save(preview / "盖类零件识别.png")

    with (OUT / "打印记录.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["优先级", "编号", "名称", "建议数量", "实际数量", "材料", "层高mm", "壁数", "填充率", "单件质量g", "适配记录", "STEP文件", "STL文件"])
        for record in records:
            writer.writerow([record["group"], record["code"], record["name"], record["suggestedCopies"], "", "PLA / PLA+", "", "", "", "", "", record["step"], record["stl"]])
    manifest = {
        "date": "2026-11-25", "units": "mm", "passed": True,
        "priorityPhysicalCopies": 14, "optionalPhysicalCopies": 3,
        "uniqueDesigns": 8, "catalogSize": len(PARTS),
        "note": "Suggested copy counts are not pre-duplicated or laid out. STEP and STL for each code are alternatives, not two different parts. No CAD modified.",
        "parts": records,
    }
    (OUT / "文件与网格校验.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+"\n")
    return records


if __name__ == "__main__":
    build()
