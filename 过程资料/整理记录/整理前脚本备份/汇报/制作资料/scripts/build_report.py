from pathlib import Path
from io import BytesIO
from urllib.parse import quote
import base64,json,re,zipfile
from PIL import Image

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'战斗陀螺_进展汇报资料'
FINAL=ROOT/'战斗陀螺_项目进展汇报_阅读版.html'

def embed(path,width=1600,quality=88):
    source=ROOT/path
    with Image.open(source) as original:
        image=original.convert('RGB')
        if image.width>width:image.thumbnail((width,10000),Image.Resampling.LANCZOS)
        buffer=BytesIO();image.save(buffer,format='WEBP',quality=quality,method=6)
    return 'data:image/webp;base64,'+base64.b64encode(buffer.getvalue()).decode()

def link(path):
    assert (ROOT/path).is_file(),path
    return quote(path,safe='/')

baseline=json.loads((OUT/'assets/baseline_data.json').read_text())
labels=['重建零件 1','初版战斗环','重建零件 3','重建零件 4','上侧配合件','重建零件 6']
for part,label in zip(baseline,labels):
    part['label']=label
    part['image']=embed(f'战斗陀螺_进展汇报资料/assets/part_{part["id"]:02d}.webp',1000)

ring_dir='战斗环_烈风天翼S_双轮评估V3/第二轮/预览图/'
views=[{'image':embed(ring_dir+name),'label':label} for name,label in [
    ('第2轮_等轴.png','等轴视图'),('第2轮_俯视.png','俯视图'),
    ('第2轮_水平侧视.png','水平侧视'),('第2轮_底面斜视.png','底面斜视')]]
families=[
 {'image':embed('战斗陀螺_part2战斗环方案/预览图/四款战斗环_总览.png',1800),
  'alt':'A三翼突击、B四锤破阵、C六齿旋锋、D双翼重击四款外环总览',
  'caption':'A–D · 四款基础轮廓方案',
  'title':'从圆环出发，比较不同的外缘布局',
  'copy':'通过三翼、四锤、六齿和双翼布局，探索方向感、宽肩与接触棱的组合。四款均保留原有中心配合区。',
  'count':'4 款方案 / A–D'},
 {'image':embed('战斗环_立体设计V2/预览图/三款立体战斗环_总览.png',2000),
  'alt':'E龙脊三翼、F涡轮六翼和G双层四爪三款立体战斗环总览',
  'caption':'E–G · 立体翼面方案总览',
  'title':'把外环从平面轮廓推进到立体翼面',
  'copy':'参考工作区 Dran Strike 的后掠翼、隆起肩部与高低错层，仅借鉴外环形态，内部接口仍使用自己的 part2 基准。',
  'count':'3 款方案 / E–G'},
 {'image':embed('战斗环_概念设计V3/预览图/两款新战斗环_总览.png',1800),
  'alt':'H双螺旋交织环和I三向折面装甲环两款整体结构方案预览',
  'caption':'H–I · 交织与折面方案总览',
  'title':'继续探索交织结构与整体折面装甲',
  'copy':'H 采用两条起伏交织的闭合翼带，I 采用三组宽前缘楔形装甲与低位支撑翼，分别强调通透结构和硬朗体块。',
  'count':'2 款方案 / H–I'}]

buttons=''.join(f'<button role="tab" aria-selected="{"true" if n==2 else "false"}" tabindex="{0 if n==2 else -1}" data-part="{n}" aria-controls="part-img">part{n}</button>' for n in range(1,7))
replacements={
 'HERO':views[0]['image'],'PART2':baseline[1]['image'],'PART_BUTTONS':buttons,
 'GALLERY':families[1]['image'],
 'COMPARISON':embed('战斗环_烈风天翼S_双轮评估V3/两轮修改_单色对比.png',2200),
 'REPORT_DATA':json.dumps({'parts':baseline,'views':views,'families':families},ensure_ascii=False).replace('</',r'<\/'),
 'STEPZIP_LINK':link('烈风天翼S_V3_双轮评估_STEP.zip'),
 'FULLZIP_LINK':link('烈风天翼S_V3_双轮评估_模型与预览.zip'),
 'INITIAL_LINK':link('战斗陀螺_设计重建_STEP.zip'),
 'REVIEW1_LINK':link('战斗环_烈风天翼S_双轮评估V3/评估记录/第一轮评估.md'),
 'REVIEW2_LINK':link('战斗环_烈风天翼S_双轮评估V3/评估记录/第二轮评估.md'),
 'VALIDATION_LINK':link('战斗环_烈风天翼S_双轮评估V3/第二轮/validation/geometry.json')}
template=(OUT/'report_template.html').read_text()
for key,value in replacements.items():template=template.replace('@@'+key+'@@',value)
assert not re.search(r'@@[A-Z0-9_]+@@',template)
with zipfile.ZipFile(ROOT/'战斗陀螺_设计重建_STEP.zip') as z:
    for n in range(1,7):
        name=f'part_{n:02d}_rebuilt.step'
        assert z.read(name)==(ROOT/'战斗陀螺_参数化重建/STEP'/name).read_bytes(),name
FINAL.write_text(template,encoding='utf-8')
print(FINAL)
print('Self-contained HTML:',round(FINAL.stat().st_size/1024/1024,2),'MB; embedded images; 6 baseline parts, 9 exploratory designs, 2 review cycles.')
