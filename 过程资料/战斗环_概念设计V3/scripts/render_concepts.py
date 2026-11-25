#!/usr/bin/env python3
"""Render the exported, validated STEP solids, never concept-only artwork."""
from pathlib import Path
import importlib.util,json,argparse
from PIL import Image,ImageDraw
import cadquery as cq

OUT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('cad_render_v2',OUT.parent/'战斗环_立体设计V2/scripts/render_designs.py')
renderer=importlib.util.module_from_spec(spec);spec.loader.exec_module(renderer)
render,font,BG=renderer.render,renderer.font,renderer.BG

NOTES={
 'H':('双带上下交织 / 四处斜肋连接 / 带间通透','两条连续曲面翼带，形成上下交错的环形结构。'),
 'I':('三组楔形装甲 / 多面脊线 / 顶部三角凹槽','大块斜面收束到脊线，形成明确的前缘与肩部。')
}

def detail(d,s):
    page=Image.new('RGB',(1800,1160),BG);draw=ImageDraw.Draw(page)
    draw.rounded_rectangle((40,34,110,104),14,fill=d['color']);draw.text((57,37),d['id'],font=font(48),fill='white')
    draw.text((136,24),d['name'],font=font(48),fill='#1e3147')
    draw.text((139,83),d['english'],font=font(23),fill='#687d93')
    page.paste(render(s,d['color'],'iso',(1120,740)),(0,150))
    page.paste(render(s,d['color'],'top',(550,550)),(1210,120))
    page.paste(render(s,d['color'],'side',(650,270)),(1110,735))
    draw=ImageDraw.Draw(page)
    draw.text((1395,674),'俯视：整体轮廓',font=font(24),fill='#687d93')
    draw.text((1260,1010),'侧视：外环的高度变化',font=font(24),fill='#687d93')
    draw.text((45,905),NOTES[d['id']][0],font=font(29),fill='#233d56')
    draw.text((47,962),f'回转包络约 Ø{d["swept_envelope_diameter_mm"]:.1f} mm  ·  总高 {d["height_mm"]:.1f} mm',font=font(25),fill='#61758a')
    draw.text((47,1007),'中央区域原高 7.6 mm；底部凹槽、中心孔、四个凸台保持不变。',font=font(23),fill='#61758a')
    draw.text((47,1096),'实际 STEP 模型渲染  /  灰色为保留区，彩色为外环；整体可单色打印。',font=font(22),fill='#687d93')
    return page

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--ids',default='H,I');args=parser.parse_args()
    rows=[json.loads((OUT/'validation'/f'{k}.json').read_text()) for k in args.ids.split(',')]
    heroes=[]
    for d in rows:
        s=cq.importers.importStep(str(OUT/d['step'])).val()
        detail(d,s).save(OUT/'预览图'/f'{d["id"]}_{d["name"]}_三视预览.png')
        render(s,d['color'],'iso',(1400,1000),True).save(OUT/'预览图'/f'{d["id"]}_{d["name"]}_单色实物形态.png')
        render(s,d['color'],'bottom',(1000,1000)).save(OUT/'预览图'/f'{d["id"]}_{d["name"]}_底面.png')
        heroes.append(render(s,d['color'],'iso',(980,650)))
        print('Rendered',d['id'],flush=True)
    if len(rows)==2:
        page=Image.new('RGB',(2000,1210),BG);draw=ImageDraw.Draw(page)
        draw.text((50,32),'战斗环 V3  /  交织曲面 × 折面装甲',font=font(48),fill='#1e3147')
        draw.text((53,108),'两种不同的整体构形 · 沿用已验证的 part2 中心配合区 · 实际 CAD 模型渲染',font=font(25),fill='#61758a')
        for j,(d,hero) in enumerate(zip(rows,heroes)):
            x=j*1000
            draw.text((x+45,208),d['id']+'  '+d['name'],font=font(39),fill=d['color'])
            page.paste(hero,(x+10,268));draw=ImageDraw.Draw(page)
            draw.text((x+45,928),NOTES[d['id']][0],font=font(27),fill='#233d56')
            draw.text((x+45,980),f'回转包络 Ø{d["swept_envelope_diameter_mm"]:.1f}  /  总高 {d["height_mm"]:.1f} mm',font=font(26),fill='#61758a')
            draw.text((x+45,1028),f'中央区域高度 7.6 mm  /  体积变化 {d["volume_change_percent"]:+.1f}%',font=font(25),fill='#61758a')
        draw.text((53,1136),'灰色：保留的中央配合区   /   彩色：新设计外环   /   单实体，可整体打印',font=font(25),fill='#61758a')
        page.save(OUT/'预览图'/'两款新战斗环_总览.png')
