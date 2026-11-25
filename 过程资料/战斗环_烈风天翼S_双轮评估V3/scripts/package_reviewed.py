#!/usr/bin/env python3
"""Package completed two-round work without replacing older ring revisions."""
from pathlib import Path
import json,shutil,zipfile,hashlib

OUT=Path(__file__).resolve().parents[1];ROOT=OUT.parent
ARCHIVES=ROOT.parent/'打包归档';ARCHIVES.mkdir(parents=True,exist_ok=True)
FINAL=OUT/'第二轮'
data=json.loads((FINAL/'validation/geometry.json').read_text())
assert data['valid_step'] and data['solid_count']==1 and data['stl_watertight']
assert data['protected_missing_volume_mm3']==0 and data['protected_added_volume_mm3']==0
for record in ['第一轮评估.md','第二轮评估.md','第一轮修改回应.md','第二轮修改回应.md']:
    assert (OUT/'评估记录'/record).is_file(),record
step=FINAL/data['step']
assert hashlib.sha256(step.read_bytes()).hexdigest()==data['step_sha256']
central=ROOT/'战斗环_STEP/烈风天翼S';central.mkdir(parents=True,exist_ok=True)
central_step=central/'烈风天翼S_V3_双轮评估修订.step'
if step.resolve() != central_step.resolve():
    shutil.copy2(step,central_step)
with zipfile.ZipFile(ARCHIVES/'烈风天翼S_V3_双轮评估_STEP.zip','w',zipfile.ZIP_DEFLATED) as z:
    z.write(central_step,central_step.name)
    z.write(OUT/'使用说明.md','使用说明.md')
    z.write(FINAL/'validation/geometry.json','geometry.json')
with zipfile.ZipFile(ARCHIVES/'烈风天翼S_V3_双轮评估_模型与预览.zip','w',zipfile.ZIP_DEFLATED) as z:
    for p in sorted(OUT.rglob('*')):
        if not p.is_file() or '.render_data' in p.parts or '__pycache__' in p.parts:continue
        z.write(p,p.relative_to(ROOT))
print('Final STEP copied and two ZIP packages created.')
