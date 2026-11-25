#!/usr/bin/env python3
"""One extra equal-scale underside view; no existing render/CAD is modified."""
from pathlib import Path
import hashlib,importlib.util,json
import cadquery as cq
from PIL import Image,ImageDraw
HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('smooth_collection',HERE/'render_collection.py')
collection=importlib.util.module_from_spec(spec);spec.loader.exec_module(collection)
OUT=collection.OUT;PROJECT=collection.PROJECT;DEST=collection.DEST
TARGET=DEST/'四款光顺主体_底侧曲面对比.png'

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def main():
 rows=json.loads((OUT/'validation/bodies.json').read_text())['parts'];assert len(rows)==4
 protected=[OUT/'validation/bodies.json',HERE/'render_collection.py']
 protected += [PROJECT/row['step'] for row in rows]
 protected += [p for p in DEST.glob('*.png') if p!=TARGET]
 before={str(p):sha(p) for p in protected}
 # Reuse exactly the verified cell-normal actor and original under camera.
 collection.render.core.actor=collection.actual_step_actor
 page=Image.new('RGB',(3600,1370),collection.render.BG);draw=ImageDraw.Draw(page)
 draw.text((55,28),'part1 · 四款光顺主体 · 底侧曲面对比',font=collection.render.core.font(52),fill='#1e3147')
 draw.text((57,105),'同尺度底侧斜视 · 观察新增下腹、收腰与三瓣曲面 · 总高均为17.10 mm',font=collection.render.core.font(31),fill='#61758a')
 for index,row in enumerate(rows):
  x=900*index;color=collection.COLORS[index]
  draw.text((x+45,190),row['code'],font=collection.render.core.font(32),fill=color)
  draw.text((x+45,240),row['name'].split(' · ')[-1],font=collection.render.core.font(39),fill='#29445c')
  shape=cq.importers.importStep(str(PROJECT/row['step'])).val()
  page.paste(collection.render.render(shape,color,'body','under',(900,850)),(x,300))
  draw=ImageDraw.Draw(page)
  draw.text((x+45,1165),f"主体重心 Z = {row['centerOfMassMm'][2]:.3f} mm",font=collection.render.core.font(31),fill='#29445c')
  draw.text((x+45,1215),f"体积 {row['volumeMm3']:.0f} mm³",font=collection.render.core.font(28),fill='#61758a')
 draw.text((55,1310),'保存后STEP直接渲染；单元法向，无点法线或几何平滑。四款体积不同；原安装接口全部保留。',font=collection.render.core.font(29),fill='#61758a')
 DEST.mkdir(exist_ok=True);page.save(TARGET)
 assert before=={str(p):sha(p) for p in protected},'Existing source or preview changed'
 print(TARGET,flush=True)
 print('Protected all existing images, source CAD, manifest and render_collection.py: hashes unchanged.',flush=True)
if __name__=='__main__':main()
