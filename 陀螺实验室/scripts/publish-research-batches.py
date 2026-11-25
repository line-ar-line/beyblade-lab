"""Publish read-only experiment snapshots for the local evaluation UI."""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import re
from pathlib import Path

APP = Path(__file__).resolve().parents[1]


def publish(run_dirs: list[Path], destination: Path) -> dict:
    destination.mkdir(parents=True, exist_ok=True)
    index = {"schemaVersion": 1, "batches": []}
    for directory in sorted(run_dirs):
        manifest_path = directory / "run.json"
        records_path = directory / "results.jsonl"
        if not manifest_path.is_file() or not records_path.is_file():
            continue
        manifest_bytes = manifest_path.read_bytes()
        records_bytes = records_path.read_bytes()
        manifest = json.loads(manifest_bytes)
        lines = records_bytes.splitlines()
        records = []
        incomplete = False
        for position, line in enumerate(lines):
            if not line.strip():
                continue
            try:
                records.append(json.loads(line))
            except (ValueError, UnicodeDecodeError):
                if position != len(lines) - 1:
                    raise ValueError(f"{records_path} 中间存在损坏记录，拒绝发布。")
                incomplete = True
        identifier = directory.name
        kind = "smoke" if "smoke" in identifier else "pilot" if "pilot" in identifier else "research"
        archived_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
        try:
            source_path = str(directory.relative_to(APP))
        except ValueError:
            source_path = str(directory)
        bundle = {
            "schemaVersion": 1, "id": identifier,
            "label": manifest.get("plan", {}).get("name", identifier),
            "kind": kind, "sourcePath": source_path,
            "sourceHashes": {"run.json": hashlib.sha256(manifest_bytes).hexdigest(), "results.jsonl": hashlib.sha256(records_bytes).hexdigest()},
            "archivedAt": archived_at, "incompleteTrailingLine": incomplete,
            "manifest": manifest, "records": records,
        }
        if destination.resolve().is_relative_to((APP / 'public').resolve()) and re.search(
            r'"[BRT]0[1-9](?:[-_]|\")', json.dumps(bundle, ensure_ascii=False)
        ):
            raise ValueError('B/R/T研究系列已撤下；旧实验只能归档到public之外。')
        (destination / f"{identifier}.json").write_text(json.dumps(bundle, ensure_ascii=False, separators=(",", ":")) + "\n")
        unique = {record["matchId"]: record for record in records}
        plan = manifest.get("plan", {})
        planned = 1
        for key, fallback in [("pairings", []), ("seeds", [1]), ("swapSides", [False, True]), ("spinDirections", [[1, 1], [1, -1]]), ("resourceModes", ["same-rpm"]), ("collisionModels", [{"method": "convex"}])]:
            planned *= len(plan.get(key, fallback))
        index["batches"].append({"id": identifier, "label": bundle["label"], "kind": kind, "url": f"/data/research/batches/{identifier}.json", "matches": len(unique), "plannedMatches": planned, "archivedAt": archived_at})
    (destination / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n")
    return index


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="把现有原生实验结果归档为本机网页可读快照；不运行或改写实验。")
    parser.add_argument("runs", nargs="*", type=Path)
    parser.add_argument("--destination", type=Path, default=APP / "public/data/research/batches")
    args = parser.parse_args()
    runs = args.runs or list((APP / "experiments/runs").iterdir())
    print(json.dumps(publish(runs, args.destination), ensure_ascii=False, indent=2))
