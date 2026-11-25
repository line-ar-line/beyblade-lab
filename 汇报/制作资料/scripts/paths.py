"""Resolve report inputs and links after the project-folder reorganization."""
from pathlib import Path
from urllib.parse import quote
import os

OUT = Path(__file__).resolve().parents[1]
REPORTS = OUT.parent
PROJECT = REPORTS.parent
ROOT = PROJECT / '过程资料'
ARCHIVES = PROJECT / '打包归档'


def resolve_path(path):
    path = Path(path)
    if path.parts[0] == '战斗陀螺_进展汇报资料':
        return OUT.joinpath(*path.parts[1:])
    if len(path.parts) == 1 and path.suffix == '.zip':
        return ARCHIVES / path
    if len(path.parts) == 1 and path.suffix == '.html':
        return REPORTS / path
    return ROOT / path


def link_url(path):
    target = resolve_path(path)
    assert target.is_file(), target
    return quote(os.path.relpath(target, REPORTS), safe='/')
