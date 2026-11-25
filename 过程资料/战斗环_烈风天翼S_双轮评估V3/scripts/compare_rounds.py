#!/usr/bin/env python3
from pathlib import Path
import importlib.util
import cadquery as cq
from PIL import Image,ImageDraw
OUT=Path(__file__).resolve().parents[1];ROOT=OUT.parent
spec=importlib.util.spec_from_file_location('views',ROOT/'战斗环_烈风天翼S_翘翼修订V2/scripts/render_upturned.py')
views=importlib.util.module_from_spec(spec);spec.loader.exec_module(views)
models=[('修改前 V2',ROOT/'战斗环_烈风天翼S_翘翼修订V2/STEP/part2_gale_wing_s_v2_upturned.step'),
        ('第一轮修改',OUT/'第一轮/STEP/part2_gale_wing_s_v3_round1.step'),
        ('第二轮修改 · 最终版',OUT/'第二轮/STEP/part2_gale_wing_s_v3_round2.step')]
page=Image.new('RGB',(2400,1120),views.BG);draw=ImageDraw.Draw(page)
draw.text((42,24),'两轮独立评估与修改  /  同比例单色几何对比',font=views.font(42),fill='#1e3147')
for i,(label,path) in enumerate(models):
    s=cq.importers.importStep(str(path)).val();x=i*800
    page.paste(views.render([(s,'#849bb5')],'iso',(800,600)),(x,190))
    page.paste(views.render([(s,'#849bb5')],'side',(800,250)),(x,800))
    draw=ImageDraw.Draw(page);draw.text((x+45,130),label,font=views.font(32),fill='#233d56')
draw.text((46,1064),'上排：等轴视图    下排：水平侧视    中央配合区均保留；最终版为右列第二轮模型。',font=views.font(26),fill='#61758a')
page.save(OUT/'两轮修改_单色对比.png')
print('Comparison saved')
