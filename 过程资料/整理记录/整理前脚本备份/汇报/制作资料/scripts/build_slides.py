from pathlib import Path
from io import BytesIO
from urllib.parse import quote
import base64,json,html,re
from PIL import Image

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'战斗陀螺_进展汇报资料'

def image(path,width=1600,crop=None):
    with Image.open(ROOT/path) as original:
        im=original.convert('RGB')
        if crop:im=im.crop(crop)
        # Normalize the existing flat CAD background, without changing geometry.
        bg=im.getpixel((0,0))
        if max(bg)-min(bg)<15 and min(bg)>235:
            rgba=im.convert('RGBA')
            rgba.putdata([(r,g,b,0) if (r,g,b)==bg else (r,g,b,255) for r,g,b in im.getdata()])
            paper=Image.new('RGBA',im.size,(246,248,251,255));paper.alpha_composite(rgba);im=paper.convert('RGB')
        if im.width>width:im.thumbnail((width,10000),Image.Resampling.LANCZOS)
        buffer=BytesIO();im.save(buffer,format='WEBP',quality=90,method=6)
    return 'data:image/webp;base64,'+base64.b64encode(buffer.getvalue()).decode()

def url(path):
    assert (ROOT/path).is_file(),path
    return quote(path,safe='/')

def img(src,alt,cls=''):
    return f'<img src="{src}" alt="{html.escape(alt,quote=True)}"'+(f' class="{cls}"' if cls else '')+'>'

parts={n:image(f'战斗陀螺_进展汇报资料/assets/part_{n:02d}.webp',1000) for n in range(1,7)}
ring='战斗环_烈风天翼S_双轮评估V3/第二轮/预览图/'
gale={key:image(ring+name,width) for key,name,width in [
 ('cover','第2轮_单色等轴.png',1400),('hero','第2轮_等轴.png',1400),
 ('under','第2轮_底面斜视.png',1400),('side','第2轮_水平侧视.png',1600)]}
basic=[]
for code,name,note in [('A','三翼突击','三组同向宽翼'),('B','四锤破阵','四个宽平肩部'),('C','六齿旋锋','六个同向斜齿'),('D','双翼重击','两片对置大翼')]:
    src=image(f'战斗陀螺_part2战斗环方案/预览图/{code}_{name}.png',500,(685,150,1025,490))
    basic.append((code,name,note,src))
sculpted=[]
for code,name,note in [('E','龙脊三翼','隆起主翼与后掠副爪'),('F','涡轮六翼','连续曲面与翼间通窗'),('G','双层四爪','高位装甲与低位副爪')]:
    src=image(f'战斗环_立体设计V2/预览图/{code}_{name}_单色实物形态.png',1400)
    sculpted.append((code,name,note,src))
concepts=[]
for code,name,note in [('H','双螺旋交织环','两条闭合翼带在径向与高度上交织'),('I','三向折面装甲环','宽前缘楔肩与低位支撑翼形成整体块面')]:
    src=image(f'战斗环_概念设计V3/预览图/{code}_{name}_单色实物形态.png',1500)
    concepts.append((code,name,note,src))
reference=image('战斗环_烈风天翼S_双轮评估V3/参考资料/一代烈风天翼S_产品结构图.jpg',800,(32,135,410,525))
comparison=image('战斗环_烈风天翼S_双轮评估V3/两轮修改_单色对比.png',2400,(0,190,2400,1040))
notes=[];slides=[]
def source_link(path,label):return f'<a href="{url(path)}" target="_blank" rel="noopener">{html.escape(label)}</a>'
def add(title,body,lead='',kicker='',cls='',note='',source='',foot='实际 CAD 几何预览'):
    n=len(slides)+1
    head=f'<div class="kicker">{html.escape(kicker)}</div>' if kicker else ''
    head+=f'<h2>{html.escape(title)}</h2>' if title else ''
    if lead:head+=f'<p class="lead">{html.escape(lead)}</p>'
    slides.append(f'<section class="slide {cls}" id="slide-{n}" role="group" aria-roledescription="幻灯片" aria-label="第{n}页：{html.escape(title or "战斗陀螺阶段进展汇报",quote=True)}">{head}<div class="content">{body}</div><footer class="slide-foot"><span>{foot}</span><span>{n:02d} / 11</span></footer></section>')
    notes.append({'title':title or '战斗陀螺阶段进展汇报','body':note,'source':source})

add('',f'''<div class="cover-layout"><div><div class="kicker">工学创新实践 · 2026.11.17</div><h1>战斗陀螺<br><span>阶段进展汇报</span></h1><p class="cover-sub">初版打印适配与新战斗环设计</p><div class="status-line"><span>初版已获打印适配确认</span><span>新环设计完成，待试打</span></div></div><figure class="cover-art">{img(gale['cover'],'烈风天翼S最终版单色等轴模型')}</figure></div>''',cls='cover',note='<p>本阶段工作分为两部分：先重建初版零件并获取打印适配反馈，再沿用已经确认的中心接口设计新的战斗环。</p><p>本次展示的是模型与设计进展。初版已经获得实际打印适配确认，新战斗环仍待试打，不能将渲染效果理解为实测性能。</p>',source='材料依据：项目对话中的实际打印反馈，以及工作区模型与说明文件。',foot='初版打印适配与新外环设计')

six=''.join(f'<figure>{img(parts[n],f"初版 part{n} STEP 模型")}<figcaption>part{n}'+(' · 初版战斗环' if n==2 else '')+'</figcaption></figure>' for n in range(1,7))
add('初版零件重建与打印反馈',f'<div class="evidence-layout"><div><p class="quote">“我打印了重建后的零件，确实可以适配。”</p><p class="quote-source">实际打印反馈</p><div class="big-number">06</div><p class="big-caption">六个零件完成 STEP 重建<br>初版配合已获确认</p></div><div class="six-parts">{six}</div></div>',kicker='01 / 初版打印',note='<p>依据原始 STL，以毫米为单位重建 part1–part6。对对称件按设计意图修正规整轮廓，而不是把所有网格误差机械保留。</p><p>用户反馈“我打印了重建后的零件，确实可以适配”。这支持初版打印适配获得确认，不扩写为六个零件均已逐项验收，也不补造打印材料、填充或测试参数。</p>',source=source_link('战斗陀螺_参数化重建/parameters.json','重建参数')+'；实物适配结论来自项目对话。',foot='图示为独立零件 CAD 模型；打印适配结论来自实际反馈')

add('part2 的上下配合关系',f'''<div class="part-relations"><figure>{img(parts[1],'part1 独立模型')}<figcaption><h3>part1 · 下侧配合</h3><p>part2 的底部凹槽与中心孔<br>配合 part1 上表面</p></figcaption></figure><figure class="main-part">{img(parts[2],'part2 初版战斗环独立模型')}<figcaption><h3>part2 · 战斗环基准</h3><p>上下接口作为新外环的设计边界</p></figcaption></figure><figure>{img(parts[5],'part5 独立模型')}<figcaption><h3>part5 · 上侧配合</h3><p>part2 上表面中心四个突起<br>配合 part5</p></figcaption></figure></div>''',kicker='02 / 装配关系',note='<p>part2 下表面的凹槽和中心孔与 part1 上表面配合。part2 上表面中心的四个突起与 part5 配合。</p><p>本页展示的是独立零件，位置仅用于说明关联，不表示真实装配距离或比例。后续外环造型必须保留这套中心接口。</p>',source='配合关系依据用户在项目中的明确打印反馈。',foot='独立零件模型示意，位置与大小不表示装配定位')

add('保留中心接口，重塑外侧战斗环',f'''<div class="constraint-layout"><figure class="constraint-art">{img(gale['under'],'最终方案底面，灰色中央保留区域与外侧起伏翼面')}</figure><div class="constraint-data"><div class="datum"><b>Ø47<small>mm</small></b><span>中央几何保护范围</span></div><div class="datum"><b>7.60<small>mm</small></b><span>中央原有高度保留</span></div><p>中心孔、下部凹槽和四个突起沿用原件。<br>造型变化集中在外侧翼面与肩部。</p></div></div>''',kicker='03 / 设计边界',note='<p>中央半径不超过23.5 mm的范围作为保护区。中心厚度、底部四瓣凹槽、中心孔、上部四个凸耳及对应倒角均直接沿用基准几何。</p><p>外围的宽度、高低、凹口和底面可以变化。中央原有高度7.60 mm不代表新外环整体仍然只有7.60 mm高。</p>',source=source_link('战斗环_烈风天翼S_双轮评估V3/使用说明.md','当前版本说明'),foot='灰色为保留的中心区域；外侧底面随翼片起伏')

def design_figures(rows):
    return ''.join(f'<figure class="design-figure">{img(src,code+" "+name+" CAD 模型")}<figcaption><div><span class="letter">{code}</span><h3>{name}</h3></div><p>{note}</p></figcaption></figure>' for code,name,note,src in rows)

add('A–D：不同翼数与外缘布局',f'<div class="four-designs">{design_figures(basic)}</div>',lead='先比较方向感、接触肩与重复棱角的组合。',kicker='04 / 基础轮廓探索',note='<p>A三翼突击、B四锤破阵、C六齿旋锋、D双翼重击，共四款基础轮廓方案。它们使用相同的中心接口，展示不同外缘布局。</p><p>本页采用相同视角的俯视模型。方案名称描述造型意图，尚不能据此宣称攻击强度、胜率或碰撞性能提升。</p>',source=source_link('战斗陀螺_part2战斗环方案/方案说明.md','A–D方案说明'),foot='实际 CAD 俯视图，配色用于区分外环与保留区域')

add('E–G：隆起翼面与上下错层',f'<div class="three-designs">{design_figures(sculpted)}</div>',lead='外环由平面轮廓推进到有高低变化的整体体块。',kicker='05 / 立体翼面探索',note='<p>E龙脊三翼强调隆起主翼与后掠副爪，F涡轮六翼强调连续曲面和通窗，G双层四爪强调高位装甲与低位副爪。</p><p>参考了工作区Dran Strike模型的外环造型，包括后掠翼、肩部和错层。参考件的内部接口没有用于这些方案。均已导出STEP和STL，尚未进行实物碰撞测试。</p>',source=source_link('战斗环_立体设计V2/设计说明.md','E–G设计说明'),foot='单色实际模型预览，用于观察翼面与层叠体块')

add('H–I：交织翼带与折面装甲',f'<div class="two-designs">{design_figures(concepts)}</div>',lead='继续探索连续结构和大块斜面的整体造型。',kicker='06 / 整体结构探索',note='<p>H双螺旋交织环由两条闭合的波浪翼带构成，通过径向与高度变化形成交织外观。I三向折面装甲环采用楔形装甲、脊线和低位支撑翼。</p><p>两款都保留已获打印适配确认的part2中心。几何方案已完成，但打印悬垂、尾部成形及旋转表现仍需要实物验证。</p>',source=source_link('战斗环_概念设计V3/设计说明.md','H–I设计说明'),foot='单色实际模型预览；A–I 共九款探索方案')

add('烈风天翼 S 的形态修正',f'''<div class="reference-layout"><div><figure class="reference-photo">{img(reference,'一代烈风天翼S产品结构图的实物外观局部')}</figure><p class="reference-caption">实物参考局部<br>图源：一代烈风天翼 S 产品结构说明图</p></div><div class="wing-study">{img(gale['side'],'烈风天翼S最终模型水平侧视，翼尾局部上翘')}<div class="feature-rows"><div><b>三组同向旋拢</b><span>维持紧凑近圆轮廓</span></div><div><b>局部肩部与主副羽</b><span>形成宽窄和高低变化</span></div><div><b>尾部向上翘起</b><span>上下表面一同抬升</span></div><div><b>外侧底面起伏</b><span>尾下保留实际空间</span></div></div></div></div>''',kicker='07 / 实物参考适配',note='<p>用户指出早期版本的翼结构不够接近实物，而且攻击环外侧底部并非平面，尾部需要向上翘起。</p><p>参考图将银色外圈标为攻击环，蓝金上层属于其他组件的视觉结构。本次将整体视觉适配到保留part2接口的一个打印实体中。照片没有标尺和完整底视，起翘高度等属于适配设计值，不是原厂尺寸复刻。</p>',source=source_link('战斗环_烈风天翼S_双轮评估V3/参考资料/来源与使用范围.md','参考图来源与使用范围'),foot='左为实物参考局部，右为实际 CAD 水平侧视；新版尚未实物试打')

add('两轮评估，对应两轮实际修改',f'''<div class="comparison-labels"><span>修改前 V2</span><span>第一轮修改</span><b>第二轮最终版</b></div><figure class="comparison-art">{img(comparison,'旧V2、第一轮和第二轮模型的同尺度单色等轴及侧视对比')}</figure><div class="round-notes"><p><strong>第一轮：</strong>重组主副羽与六段银甲，<br>将明显上翘集中到尾部。</p><p><strong>第二轮：</strong>改成内收斜盾，收窄蓝翼前中段，<br>将尾尖做成渐薄楔形。</p></div>''',kicker='08 / 评估与修订',note='<p>由同一个独立 agent 实际查看实物参考和 CAD 俯视、水平侧视、底面斜视及单色图，并完成了两次外形评估。每次评估后均修改真实模型，先前V1到V2的工作没有算入本次两轮。</p><p>第一轮纠正等宽长弧带的体块，建立主副羽和六段银甲。第二轮纠正护栏式银甲、偏宽主翼体块及厚重端帽，形成斜盾、局部钩肩和渐薄翘尾。</p>',source=source_link('战斗环_烈风天翼S_双轮评估V3/评估记录/第一轮评估.md','第一轮评估')+' / '+source_link('战斗环_烈风天翼S_双轮评估V3/评估记录/第二轮评估.md','第二轮评估'),foot='同尺度、同视角单色对比；上排等轴，下排水平侧视')

add('最终 V3：造型变化，中心接口保留',f'''<div class="final-layout"><figure class="final-art">{img(gale['hero'],'烈风天翼S V3最终版彩色实际CAD模型')}</figure><div class="final-specs"><div class="datum"><b>Ø68.00<small>mm</small></b><span>最大回转包络</span></div><div class="datum"><b>12.02<small>mm</small></b><span>整体总高约</span></div><div class="datum"><b>0<small>mm³</small></b><span>中央保护区新增 / 缺失体积</span></div><p class="final-check">STEP 为有效单实体，STL 封闭<br><span class="pending">新战斗环待实物打印验证</span></p></div></div>''',kicker='09 / 当前成果',note='<p>最终回转包络直径68.00 mm，总高约12.02 mm，中央原有高度7.60 mm保持。导出STEP后重新读入，在R≤23.5 mm范围内对原件作双向差集，新增与缺失体积均为0 mm³。</p><p>STEP为有效单实体，STL回读封闭且法向一致。这些是数字几何检查结果。名义几何重心在轴上不等于实物打印后已完成动平衡测试，渲染图也不代表蓝金银多材料制造已经完成。</p>',source=source_link('战斗环_烈风天翼S_双轮评估V3/第二轮/validation/geometry.json','最终数字几何记录'),foot='实际 STEP 几何渲染，配色为结构示意')

add('下一步：新战斗环试打',f'''<p class="lead">初版配合已获打印反馈确认，新设计进入制造与运动表现验证。</p><div class="next-steps"><article><span>01 / 制造</span><h3>检查切片与试打</h3><p>检查悬垂和支撑<br>记录材料与打印设置</p></article><article><span>02 / 装配</span><h3>复核中心与尾尖</h3><p>确认上下接口配合<br>检查渐薄翼尾的成形</p></article><article><span>03 / 观察</span><h3>比较旋转与碰撞</h3><p>观察稳定性和持续时间<br>检查碰撞后的结构情况</p></article></div><div class="deliveries">{source_link('烈风天翼S_V3_双轮评估_STEP.zip','最终 STEP ↗')}{source_link('烈风天翼S_V3_双轮评估_模型与预览.zip','完整成果包 ↗')}{source_link('战斗陀螺_项目进展汇报_阅读版.html','详细阅读版 ↗')}</div>''',kicker='10 / 后续计划',cls='dark closing',note='<p>下一步先选定一款新环进行切片与打印，记录材料、壁数、填充和支撑设置。装配后复核part1、part2、part5的配合，以及翘尾、羽尖和悬垂底面的制造质量。</p><p>在一致条件下比较初版与新环的旋转稳定性、持续时间和碰撞后的结构情况，再决定后续修改。现阶段不能宣称攻击力提升或碰撞性能已验证。</p>',source='模型与设计记录均保留在工作区；试验计划尚待执行。',foot='工学创新实践 · 2026.11.17')

assert len(slides)==11 and len(notes)==11
template=(OUT/'slides_template.html').read_text()
template=template.replace('@@SLIDES@@','\n'.join(slides)).replace('@@NOTES@@',json.dumps(notes,ensure_ascii=False).replace('</',r'<\/')).replace('@@READING_LINK@@',url('战斗陀螺_项目进展汇报_阅读版.html'))
assert not re.search(r'@@[A-Z_]+@@',template)
for filename in ['战斗陀螺_演说版.html','战斗陀螺_项目进展汇报.html']:(ROOT/filename).write_text(template)
print('11 slides generated; embedded CAD images; speaker notes; offline navigation.')
print('战斗陀螺_演说版.html',round(len(template.encode())/1024/1024,2),'MB')
