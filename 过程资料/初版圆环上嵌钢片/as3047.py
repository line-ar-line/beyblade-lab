"""Produce the printable AS3047 shells and the separate two-washer accessory."""
import json
from pathlib import Path

import cadquery as cq

from build import CLEARANCE, HERE, LAND_Z, LIBRARY, RINGS, annulus, read_step, thumb


TARGET = RINGS / "AS3047双片槽"
IMAGES = HERE / "AS3047"
FLOOR = LAND_Z - 2
SLOT = annulus(15 - CLEARANCE, 23.5 + CLEARANCE, FLOOR, 20)


def originals():
    yield "p2-baseline", RINGS / "打印适配基准/part2_参数化基准.step"
    for folder in ("A-D_基础轮廓", "E-G_立体翼面", "H-I_整体结构", "J_定向抬升"):
        for path in sorted((RINGS / folder).glob("*.step")):
            yield "ring-" + path.stem[0].lower(), path
    yield "ring-gale-final", RINGS / "烈风天翼S/烈风天翼S_V3_最终版.step"


def make_pair():
    source = annulus(15, 23.5, 0, 1)
    assembly = cq.Assembly(name="SKF_AS3047_pair")
    for i in range(2):
        plate = source.translate((0, 0, FLOOR + i))
        assembly.add(plate, name=f"AS3047_{i + 1}", color=cq.Color(.72, .77, .84))
    path = TARGET / "SKF_AS3047_30x47x1_两片.step"
    assembly.export(str(path))
    pair = read_step(path, 2)
    expected = annulus(15, 23.5, FLOOR, LAND_Z)
    assert expected.cut(pair).Volume() < 1e-6 and pair.cut(expected).Volume() < 1e-6
    for number in (1, 5, 6):
        mate = read_step(LIBRARY / f"part{number}/打印适配基准/part{number}_参数化基准.step")
        mate = mate.translate((0, 0, -11.8 if number == 1 else LAND_Z))
        assert pair.intersect(mate).Volume() < 1e-6
        if number in (5, 6):
            assert pair.distance(mate) < 1e-6
    # Offset the upper washer only in the accessory's identification picture.
    lower, upper = sorted(pair.Solids(), key=lambda solid: solid.Center().z)
    thumb([(lower, (171, 187, 206)), (upper.translate((0, 0, 5)), (194, 207, 220))],
          IMAGES / "skf-as3047-pair.webp", scale=20)
    return pair, path


def make_shell(original_id: str, source: Path, pair):
    original = read_step(source)
    circular = original_id == "p2-baseline"
    ident = "p2-as3047-grooved" if circular else original_id + "-as3047"
    label = "P2_初版圆环" if circular else source.stem
    path = TARGET / f"{label}_AS3047双片槽.step"
    cq.exporters.export(original.cut(SLOT), str(path))
    shell = read_step(path)
    # Check the entire insertion path and supporting web, including on winged rings.
    assert shell.intersect(annulus(15, 23.5, FLOOR, 20)).Volume() < 1e-6, ident
    support = annulus(15, 23.5, 2, FLOOR)
    assert support.cut(shell).Volume() < 1e-6, ident
    assert shell.distance(pair) < 1e-6, ident
    assert abs(original.BoundingBox().zlen - shell.BoundingBox().zlen) < 1e-5, ident
    # Re-reading a STEP can reparameterize splines. Compare volume removed with
    # the exact original/cutter common volume, independent of tessellation.
    # The full-period cam surface of J needs adaptive integration.
    removed = original.intersect(SLOT).Volume(1.e-8)
    assert abs(original.Volume(1.e-8) - shell.Volume(1.e-8) - removed) < .01, ident
    thumb([(shell, (222, 133, 62))], IMAGES / f"{ident}.webp", scale=17)
    print(f"{ident}: valid shell, full 1.6 mm support, removed {removed:.3f} mm³", flush=True)
    return path, {"id": ident, "originalId": original_id,
                  "originalPath": source.relative_to(LIBRARY).as_posix()}


def main():
    TARGET.mkdir(exist_ok=True)
    IMAGES.mkdir(exist_ok=True)
    pair, accessory = make_pair()
    files = {accessory.name: {"id": "skf-as3047-pair"}}
    sources = list(originals())
    for original_id, source in sources:
        path, entry = make_shell(original_id, source, pair)
        files[path.name] = entry
    assert len(files) == len(sources) + 1
    (IMAGES / "parts.json").write_text(json.dumps(files, ensure_ascii=False, indent=2) + "\n",
                                       encoding="utf-8")


if __name__ == "__main__":
    main()
