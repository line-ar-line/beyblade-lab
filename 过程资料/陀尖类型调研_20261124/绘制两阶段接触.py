"""Exact 2-D support sketch of a spherical cap and raised circular support ring."""
from pathlib import Path
import math
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageChops

OUT = Path(__file__).resolve().parent
S = 2
W, H = 1920, 800
image = Image.new('RGB', (W*S,H*S), '#f1f4f7')
draw = ImageDraw.Draw(image)
FONT = '/System/Library/Fonts/STHeiti Medium.ttc'
LIGHT = '/System/Library/Fonts/STHeiti Light.ttc'


def text(x,y,value,size=26,color='#263e53'):
    font=ImageFont.truetype(FONT if size>=30 else LIGHT,size*S)
    draw.text((round(x*S),round(y*S)),value,font=font,fill=color)


R, rho, b = 2.4, .4, 3.
theta_star = math.radians(15)
h = b*math.tan(theta_star)-(R-rho)*(1/math.cos(theta_star)-1)
text(42,24,'中心主脚＋抬高的外围副脚',48)
text(44,91,'刚体在平地上的接触阶段示意；红点标示接地位置。此处以 15° 作为几何示例。',27,'#607486')
angles=[0,15,27]
titles=['① 直立：中心接地','② 到设计角度：两处接地','③ 继续倾斜：外围承托']
notes=['外围支撑环保持离地间隙','中心球冠与外圈共享支撑平面','中心可能离地，由外围接替支撑']
for index, angle in enumerate(angles):
    left=index*640
    draw.rounded_rectangle(tuple(round(v*S) for v in (left+17,155,left+623,708)),
                           radius=18*S,fill='#ffffff',outline='#dbe4ea',width=2*S)
    text(left+38,178,titles[index],32)
    text(left+40,225,f'倾角 {angle}°',26,'#698193')
    theta=math.radians(angle)
    c,s=math.cos(theta),math.sin(theta)
    m_c=R*c-R
    m_o=(h+rho)*c-b*s-rho
    shift=-min(m_c,m_o)
    ground=521
    cx=left+270
    scale=59
    def point(x,z):
        return ((cx+scale*(x*c+z*s))*S,(ground-scale*(z*c-x*s+shift))*S)
    mask=Image.new('L',image.size,0)
    d=ImageDraw.Draw(mask)
    def poly(points): d.polygon([tuple(round(v) for v in point(x,z)) for x,z in points],fill=255)
    for radial in [-b,b]:
        x,z=point(radial,h+rho)
        rad=rho*scale*S
        d.ellipse((round(x-rad),round(z-rad),round(x+rad),round(z+rad)),fill=255)
    poly([(-b,h+rho),(b,h+rho),(b,h+2*rho),(-b,h+2*rho)])
    cap_radius=1.25
    cap_z=R-math.sqrt(R*R-cap_radius*cap_radius)
    points=[(-cap_radius,3.3),(cap_radius,3.3),(cap_radius,cap_z)]
    for j in range(101):
        x=cap_radius*(1-2*j/100)
        points.append((x,R-math.sqrt(R*R-x*x)))
    poly(points)
    outline=ImageChops.subtract(mask.filter(ImageFilter.MaxFilter(7)),mask)
    image.paste('#3f657a',(0,0),outline)
    image.paste('#9fbfcf',(0,0),mask)
    for gx in range(left+45,left+601,24):
        draw.line(((gx*S,ground*S),((gx+13)*S,ground*S)),fill='#b77a68',width=2*S)
    contacts=[]
    if abs(m_c-min(m_c,m_o))<1e-8:
        contacts.append((cx+scale*R*s,ground))
    if abs(m_o-min(m_c,m_o))<1e-8:
        contacts.append((cx+scale*(b*c+(h+rho)*s),ground))
    for x,y in contacts:
        draw.ellipse(tuple(round(v*S) for v in (x-7,y-7,x+7,y+7)),fill='#c76550',outline='#ffffff',width=2*S)
    text(left+37,565,notes[index],25)
    text(left+37,610,f'此状态：{len(contacts)} 处接触',28,'#9e5b4b')
text(44,745,'控制参数：中心球冠曲率、外围半径、外围离地间隙、护圈圆角；球冠上的接触位置会随倾斜移动。',26,'#607486')
image.resize((W,H),Image.Resampling.LANCZOS).save(OUT/'中心主脚与外围副脚_接触阶段.png')
