#!/usr/bin/env python3
"""便携 CAD 入口：检查源码输入，按家族在独立工作副本中重新建模。

示例（使用安装了 CAD 依赖的 Python）：
  python 建模工具.py --list
  python 建模工具.py --check-inputs
  python 建模工具.py --family smooth-v2 --check-inputs
  python 建模工具.py --family smooth-v2

输出位于“建模输出/<家族>_<时间>_<随机后缀>/”。入口不会运行 publisher，
不会自动替换当前 STEP 库、网页网格或发布清单。生成后请先检查几何和装配，
人工确认后再决定是否发布。无参数时仅显示帮助，不开始建模。
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid


PROCESS = "过程资料"
BASE_FAMILY = f"{PROCESS}/战斗陀螺_参数化重建"
CQ_FAMILY = f"{PROCESS}/战斗陀螺_CadQuery重建"
V1_FAMILY = f"{PROCESS}/主体与陀尖设计V1"
V2_FAMILY = f"{PROCESS}/光顺主体设计V2_20261124"
AD_FAMILY = f"{PROCESS}/战斗陀螺_part2战斗环方案"
EG_FAMILY = f"{PROCESS}/战斗环_立体设计V2"
HI_FAMILY = f"{PROCESS}/战斗环_概念设计V3"
J_FAMILY = f"{PROCESS}/战斗环_J三翼抬升"
WASHER_FAMILY = f"{PROCESS}/初版圆环上嵌钢片"
GALE1_FAMILY = f"{PROCESS}/战斗环_烈风天翼S"
GALE2_FAMILY = f"{PROCESS}/战斗环_烈风天翼S_翘翼修订V2"
GALE3_FAMILY = f"{PROCESS}/战斗环_烈风天翼S_双轮评估V3"

BASE_P1 = "STEP零件库/part1/打印适配基准/part1_参数化基准.step"
BASE_P2 = "STEP零件库/part2_战斗环/打印适配基准/part2_参数化基准.step"
BASE_P4 = "STEP零件库/part4/打印适配基准/part4_参数化基准.step"
RING_LIBRARY = "STEP零件库/part2_战斗环"
WASHER_INPUTS = (
    f"{WASHER_FAMILY}/build.py", BASE_P1, BASE_P2,
    "STEP零件库/part5/打印适配基准/part5_参数化基准.step",
    "STEP零件库/part6/打印适配基准/part6_参数化基准.step",
    f"{RING_LIBRARY}/A-D_基础轮廓/A_三翼突击.step",
    f"{RING_LIBRARY}/A-D_基础轮廓/B_四锤破阵.step",
    f"{RING_LIBRARY}/A-D_基础轮廓/C_六齿旋锋.step",
    f"{RING_LIBRARY}/A-D_基础轮廓/D_双翼重击.step",
    f"{RING_LIBRARY}/E-G_立体翼面/E_龙脊三翼.step",
    f"{RING_LIBRARY}/E-G_立体翼面/F_涡轮六翼.step",
    f"{RING_LIBRARY}/E-G_立体翼面/G_双层四爪.step",
    f"{RING_LIBRARY}/H-I_整体结构/H_双螺旋交织环.step",
    f"{RING_LIBRARY}/H-I_整体结构/I_三向折面装甲环.step",
    f"{RING_LIBRARY}/J_定向抬升/J_三翼抬升环.step",
    f"{RING_LIBRARY}/烈风天翼S/烈风天翼S_V3_最终版.step",
)
RING_SEED = f"{BASE_FAMILY}/STEP/part_02_rebuilt.step"
GALE1_SCRIPT = f"{GALE1_FAMILY}/scripts/build_gale.py"
GALE1_STEP = f"{GALE1_FAMILY}/STEP/part2_gale_wing_s.step"


@dataclass(frozen=True)
class Family:
    label: str
    script: str
    inputs: tuple[str, ...] = ()
    arguments: tuple[str, ...] = ()
    output_folders: tuple[str, ...] = ()
    modules: tuple[str, ...] = ("cadquery", "numpy", "trimesh")

    @property
    def files(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((self.script, *self.inputs)))


# Arguments are taken from the shipped generators' actual command-line parsers.
# All their original relative paths are retained inside each isolated workspace.
FAMILIES = {
    "baseline": Family(
        "part1–6 打印适配基准（6 件）",
        f"{BASE_FAMILY}/scripts/build_parts.py",
        (f"{BASE_FAMILY}/scripts/part1.py", f"{BASE_FAMILY}/parameters.json"),
        ("--parts", "1,2,3,4,5,6"), (BASE_FAMILY,), ("cadquery", "numpy"),
    ),
    "cadquery-history": Family(
        "part1–6 CadQuery 历史版（6 件）",
        f"{CQ_FAMILY}/build.py",
        (f"{CQ_FAMILY}/models.py", f"{CQ_FAMILY}/parameters.json"),
        ("1", "2", "3", "4", "5", "6"), (CQ_FAMILY,), ("cadquery",),
    ),
    "body-tip-v1": Family(
        "V1 三主体＋三款一体陀尖（6 件）",
        f"{V1_FAMILY}/scripts/build_variants.py",
        (BASE_P1, BASE_P2, BASE_P4), output_folders=(V1_FAMILY,),
    ),
    "smooth-v2": Family(
        "V2 四款光顺主体（4 件）",
        f"{V2_FAMILY}/scripts/build_smooth_bodies.py",
        (BASE_P1,), output_folders=(V2_FAMILY,),
    ),
    "ring-ad": Family(
        "A–D 基础轮廓战斗环（4 件）",
        f"{AD_FAMILY}/scripts/build_variants.py",
        (RING_SEED,), output_folders=(AD_FAMILY,),
    ),
    "ring-eg": Family(
        "E–G 立体翼面战斗环（3 件）",
        f"{EG_FAMILY}/scripts/build_sculpted.py",
        (RING_SEED,), ("--ids", "E,F,G"), (EG_FAMILY,),
    ),
    "ring-hi": Family(
        "H–I 整体结构战斗环（2 件）",
        f"{HI_FAMILY}/scripts/build_concepts.py",
        (RING_SEED,), ("--ids", "H,I"), (HI_FAMILY,),
        ("cadquery", "numpy", "trimesh", "scipy"),
    ),
    "ring-j": Family(
        "J 三翼抬升环原版", f"{J_FAMILY}/design.py",
        (BASE_P2, f"{WASHER_FAMILY}/build.py"), modules=("cadquery", "numpy", "PIL"),
    ),
    "as3047": Family(
        "12 款双片槽战斗环与一组 SKF AS3047 双片配重",
        f"{WASHER_FAMILY}/as3047.py", WASHER_INPUTS, modules=("cadquery", "numpy", "PIL"),
    ),
    "gale-v1": Family(
        "烈风天翼 S · V1（1 件）", GALE1_SCRIPT,
        (RING_SEED,), output_folders=(GALE1_FAMILY,),
    ),
    "gale-v2": Family(
        "烈风天翼 S · V2 翘翼（1 件）",
        f"{GALE2_FAMILY}/scripts/build_upturned.py",
        (RING_SEED, GALE1_SCRIPT, GALE1_STEP),
        output_folders=(GALE2_FAMILY, GALE1_FAMILY),
    ),
    "gale-round1": Family(
        "烈风天翼 S · V3 第一轮冻结源码（1 件）",
        f"{GALE3_FAMILY}/第一轮/build_round1_snapshot.py",
        (RING_SEED, GALE1_SCRIPT), ("1",),
        (f"{GALE3_FAMILY}/第一轮", GALE1_FAMILY),
    ),
    "gale-final": Family(
        "烈风天翼 S · V3 最终版（1 件）",
        f"{GALE3_FAMILY}/scripts/build_reviewed.py",
        (RING_SEED, GALE1_SCRIPT), ("2",),
        (f"{GALE3_FAMILY}/第二轮", GALE1_FAMILY),
    ),
}


def list_families() -> None:
    print("可重新建模的家族（每次运行一个家族）")
    for name, family in FAMILIES.items():
        print(f"  {name:<19} {family.label}")
    print("\n运行示例：python 建模工具.py --family smooth-v2")
    print("检查示例：python 建模工具.py --family gale-final --check-inputs")


def inspect_file(root: Path, relative: str) -> str | None:
    """Read and parse inputs only; never import a generator or create outputs."""
    path = root / relative
    try:
        if not path.resolve().is_relative_to(root):
            return "链接指向发行目录之外"
        if not path.is_file() or path.stat().st_size == 0:
            return "文件缺失或为空"
        if path.suffix == ".py":
            compile(path.read_bytes(), str(path), "exec")
        elif path.suffix == ".json":
            json.loads(path.read_text(encoding="utf-8"))
        elif path.suffix.lower() in (".step", ".stp"):
            with path.open("rb") as stream:
                header = stream.read(1024).upper()
                stream.seek(max(0, path.stat().st_size - 1024))
                trailer = stream.read().upper()
            if b"ISO-10303-21;" not in header or b"END-ISO-10303-21;" not in trailer:
                return "STEP 文件封装不完整"
    except (OSError, ValueError, SyntaxError, UnicodeError) as error:
        return str(error)
    return None


def check_inputs(root: Path, names: list[str]) -> bool:
    cache: dict[str, str | None] = {}
    passed = True
    for name in names:
        family = FAMILIES[name]
        errors = []
        for relative in family.files:
            if relative not in cache:
                cache[relative] = inspect_file(root, relative)
            if cache[relative] is not None:
                errors.append((relative, cache[relative]))
        print(f"[{'通过' if not errors else '失败'}] {name}: {len(family.files)} 个源码／输入文件")
        for relative, error in errors:
            print(f"  {relative}: {error}")
        passed = passed and not errors
    print(f"共检查 {len(cache)} 个独立文件；未导入生成器、未生成 CAD 或写入文件。")
    return passed


def run_family(root: Path, name: str) -> int:
    family = FAMILIES[name]
    if not check_inputs(root, [name]):
        return 2
    missing = [module for module in family.modules if importlib.util.find_spec(module) is None]
    if missing:
        print("当前 Python 缺少 CAD 依赖：" + ", ".join(missing), file=sys.stderr)
        print("请使用安装了 CAD 依赖的 Python 重新运行；尚未创建建模输出。", file=sys.stderr)
        return 2

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    workspace = root / "建模输出" / f"{name}_{stamp}_{uuid.uuid4().hex[:6]}"
    workspace.mkdir(parents=True, exist_ok=False)
    source_manifest = []
    for relative in family.files:
        source, destination = root / relative, workspace / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        source_manifest.append({"path": relative, "sha256": hashlib.sha256(source.read_bytes()).hexdigest()})
    for relative in family.output_folders:
        for folder in ("STEP", "STL", "validation", "预览图", ".render_data"):
            (workspace / relative / folder).mkdir(parents=True, exist_ok=True)

    command = [sys.executable, str(workspace / family.script), *family.arguments]
    (workspace / "输入清单.json").write_text(json.dumps({
        "family": name, "label": family.label, "createdAt": datetime.now().astimezone().isoformat(),
        "generator": family.script, "arguments": list(family.arguments), "inputs": source_manifest,
        "publication": "仅在此独立工作副本中生成；未修改发行主库或执行发布器。",
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\n独立工作副本：{workspace}")
    print(f"生成器：{family.script} {' '.join(family.arguments)}")
    print("几何输出位于该副本的 STEP零件库／过程资料内；现有主库和发布清单不会被覆盖。", flush=True)
    environment = os.environ.copy()
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        completed = subprocess.run(command, cwd=workspace, env=environment, check=False)
    except KeyboardInterrupt:
        print(f"\n建模已中断；工作副本保留在：{workspace}", file=sys.stderr)
        return 130
    if completed.returncode:
        print(f"\n生成器未通过（退出码 {completed.returncode}）；输出仅供排查，位置：{workspace}", file=sys.stderr)
        return completed.returncode if completed.returncode > 0 else 1
    print(f"\n建模完成：{workspace}")
    print("请检查生成 STEP、装配接口及 validation 结果，人工确认后再决定是否发布。")
    print("本入口未自动替换网站零件或运行 build_library.py。")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", action="store_true", help="列出家族，不执行建模")
    parser.add_argument("--family", choices=tuple(FAMILIES), help="只重新生成指定家族")
    parser.add_argument("--check-inputs", action="store_true", help="只读检查指定家族或全部家族的源码及输入闭包")
    parser.add_argument("--project-root", type=Path, default=Path(__file__).resolve().parent,
                        help="发行目录根路径；默认是本入口所在目录")
    args = parser.parse_args(argv)
    root = args.project_root.expanduser().resolve()
    if args.list:
        list_families()
    if args.check_inputs:
        return 0 if check_inputs(root, [args.family] if args.family else list(FAMILIES)) else 2
    if args.list:
        return 0
    if not args.family:
        parser.print_help()
        print()
        list_families()
        return 0
    try:
        return run_family(root, args.family)
    except OSError as error:
        print(f"文件或子进程操作失败：{error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
