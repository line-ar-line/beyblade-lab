"""Conceptual contact profiles; these are not dimensioned product sections."""
from pathlib import Path
import math
from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent
S = 2
image = Image.new('RGB', (2000 * S, 1110 * S), '#f1f4f7')
draw = ImageDraw.Draw(image)
FONT = '/System/Library/Fonts/STHeiti Medium.ttc'
LIGHT = '/System/Library/Fonts/STHeiti Light.ttc'


def text(x, y, value, size=26, color='#263e53'):
    font = ImageFont.truetype(FONT if size >= 30 else LIGHT, size * S)
    draw.text((int(x*S), int(y*S)), value, font=font, fill=color)


def polygon(points, fill='#9fbfcf', outline='#3f657a', width=3):
    scaled = [(int(x*S), int(y*S)) for x,y in points]
    draw.polygon(scaled, fill=fill)
    draw.line(scaled+[scaled[0]], fill=outline, width=width*S, joint='curve')


def line(points, color='#3f657a', width=3):
    draw.line([(int(x*S), int(y*S)) for x,y in points], fill=color, width=width*S, joint='curve')


def circle(cx, cy, radius, fill='#9fbfcf', outline='#3f657a'):
    draw.ellipse(tuple(int(v*S) for v in (cx-radius,cy-radius,cx+radius,cy+radius)),
                 fill=fill, outline=outline, width=3*S)


text(45, 25, '战斗陀螺：常见接触形状', 48)
text(47, 92, '按几何归纳；材料、轴承与活动结构可另行组合。下图为结构示意，非产品精确剖面。', 27, '#607486')
rows = [
    ('针尖 / 尖锥', 'Needle · Sharp', '小半径尖端'),
    ('球面 / 球冠', 'Ball · Orb', '连续圆滑的球面'),
    ('平头', 'Flat', '平面直径可大可小'),
    ('收拢锥形 / 半平', 'Taper · Semi-Flat', '小平面与斜面或圆角过渡'),
    ('中心凸点＋外围平面', 'Point 型复合接触', '姿态改变时参与接触的区域变化'),
    ('空心平头 / 环形', 'Hole Flat', '中心凹入，外围环面接触'),
    ('多面 / 分段外缘', 'Hexa 等', '倾斜时不同棱面参与接触'),
    ('多凸点', 'Dot 等', '球面或锥面上布置小凸点'),
]
for index, (name, english, note) in enumerate(rows):
    x = (index % 4) * 500
    y = 155 + (index // 4) * 440
    draw.rounded_rectangle(tuple(int(v*S) for v in (x+17,y,x+483,y+417)), radius=18*S,
                           fill='#ffffff', outline='#dbe4ea', width=2*S)
    text(x+37,y+20,name,30)
    text(x+38,y+63,english,24,'#698193')
    cx, ground = x+250, y+330
    for a in range(x+64,x+442,22):
        line([(a,ground+2),(a+12,ground+2)], '#b77a68', 2)
    top = y+115
    if index == 0:
        polygon([(cx-43,top),(cx+43,top),(cx+43,ground-105),(cx+5,ground),(cx-5,ground),(cx-43,ground-105)])
    elif index == 1:
        r=68
        pts=[(cx-44,top),(cx+44,top),(cx+44,ground-r),(cx+r,ground-r)]
        pts += [(cx+r*math.cos(t),ground-r+r*math.sin(t)) for t in [i*math.pi/80 for i in range(81)]]
        pts += [(cx-44,ground-r)]
        polygon(pts)
    elif index == 2:
        polygon([(cx-43,top),(cx+43,top),(cx+43,ground-93),(cx+73,ground-93),
                 (cx+73,ground),(cx-73,ground),(cx-73,ground-93),(cx-43,ground-93)])
    elif index == 3:
        polygon([(cx-43,top),(cx+43,top),(cx+43,ground-100),(cx+84,ground-100),
                 (cx+26,ground),(cx-26,ground),(cx-84,ground-100),(cx-43,ground-100)])
    elif index == 4:
        pts=[(cx-43,top),(cx+43,top),(cx+43,ground-100),(cx+81,ground-100),
             (cx+81,ground-20),(cx+20,ground-20)]
        pts += [(cx+20*math.cos(t),ground-20+20*math.sin(t)) for t in [i*math.pi/50 for i in range(51)]]
        pts += [(cx-81,ground-20),(cx-81,ground-100),(cx-43,ground-100)]
        polygon(pts)
    elif index == 5:
        polygon([(cx-43,top),(cx+43,top),(cx+43,ground-100),(cx+80,ground-100),
                 (cx+80,ground),(cx+31,ground),(cx+31,ground-43),(cx-31,ground-43),
                 (cx-31,ground),(cx-80,ground),(cx-80,ground-100),(cx-43,ground-100)])
    elif index == 6:
        polygon([(cx-43,top),(cx+43,top),(cx+43,ground-100),(cx+82,ground-100),
                 (cx+34,ground),(cx-34,ground),(cx-82,ground-100),(cx-43,ground-100)])
        line([(cx-40,ground-100),(cx-15,ground)])
        line([(cx+40,ground-100),(cx+15,ground)])
        hexagon=[(x+409+27*math.cos(t),y+163+27*math.sin(t)) for t in [i*math.pi/3 for i in range(6)]]
        polygon(hexagon, fill='#e8f0f4', width=2)
        text(x+375,y+199,'俯视',20,'#698193')
    else:
        r=61
        pts=[(cx-43,top),(cx+43,top),(cx+43,ground-r-10),(cx+r,ground-r-10)]
        pts += [(cx+r*math.cos(t),ground-r-10+r*math.sin(t)) for t in [i*math.pi/60 for i in range(61)]]
        pts += [(cx-43,ground-r-10)]
        polygon(pts)
        for angle in [30,60,90,120,150]:
            t=math.radians(angle)
            circle(cx+r*math.cos(t),ground-r-10+r*math.sin(t),10,fill='#c2d9e3')
    text(x+37,y+365,note,22,'#607486')

text(47,1054,'活动球、自由转动环、轴承尖与弹性切换尖属于机构差异，不能仅靠固定外形实现。',26,'#607486')
image.resize((2000,1110),Image.Resampling.LANCZOS).save(OUT/'陀尖接触形状示意.png')
