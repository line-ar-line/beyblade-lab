#!/usr/bin/env python3
from pathlib import Path
import sys,json,importlib.util
import cadquery as cq
from PIL import Image,ImageDraw

OUT=Path(__file__).resolve().parents[1]; ROOT=OUT.parent
ROUND=int(sys.argv[1]) if len(sys.argv)>1 else 1
DEST=OUT/('第一轮' if ROUND==1 else '第二轮')
spec=importlib.util.spec_from_file_location('views',ROOT/'战斗环_烈风天翼S_翘翼修订V2/scripts/render_upturned.py')
views=importlib.util.module_from_spec(spec);spec.loader.exec_module(views)
d=json.loads((DEST/'validation/geometry.json').read_text())
s=cq.importers.importStep(str(DEST/d['step'])).val()
regions={k:cq.Shape.importBrep(str(DEST/'.render_data'/f'{k}.brep')) for k in views.COLORS}
parts=[views.surface_actor(s,regions)];dest=DEST/'预览图'
for view,label,size in [('iso','等轴',(1400,1000)),('top','俯视',(1400,1400)),
 ('side','水平侧视',(1600,450)),('under','底面斜视',(1400,1000))]:
    views.render(parts,view,size).save(dest/f'第{ROUND}轮_{label}.png')
views.render([(s,'#849bb5')],'iso',(1400,1000)).save(dest/f'第{ROUND}轮_单色等轴.png')
views.render([(s,'#849bb5')],'top',(1400,1400)).save(dest/f'第{ROUND}轮_单色俯视.png')
page=Image.new('RGB',(2100,1470),views.BG);draw=ImageDraw.Draw(page)
draw.text((46,26),f'烈风天翼 S  /  V3 · 第 {ROUND} 轮修改',font=views.font(46),fill='#1e3147')
draw.text((48,93),'六段银甲 · 宽肩与内钩 · 主副羽层叠 · 局部翘尾',font=views.font(28),fill='#61758a')
page.paste(Image.open(dest/f'第{ROUND}轮_等轴.png').resize((1300,929)),(0,145))
page.paste(Image.open(dest/f'第{ROUND}轮_俯视.png').resize((790,790)),(1300,155))
page.paste(Image.open(dest/f'第{ROUND}轮_水平侧视.png').resize((1200,338)),(30,1060))
page.paste(Image.open(dest/f'第{ROUND}轮_底面斜视.png').resize((800,571)),(1285,905))
draw=ImageDraw.Draw(page)
draw.text((50,990),f'回转包络 Ø{d["swept_envelope_diameter_mm"]:.1f} mm   总高 {d["height_mm"]:.1f} mm',font=views.font(30),fill='#233d56')
draw.text((50,1040),'中央 Ø47 mm 配合区与原件实体差集为零',font=views.font(26),fill='#61758a')
draw.text((50,1382),'实际 STEP 几何渲染，配色仅作结构示意；照片参考适配设计，非原厂尺寸复刻。',font=views.font(25),fill='#61758a')
page.save(dest/f'第{ROUND}轮_四视总览.png')
print('Rendered actual STEP, round',ROUND,flush=True)
