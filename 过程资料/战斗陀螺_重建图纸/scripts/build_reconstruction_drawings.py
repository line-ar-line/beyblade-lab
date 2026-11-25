"""A3 reconstruction drawing books: dimensions, sections and CAD references."""
from pathlib import Path
import importlib.util,json,math,textwrap
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.patches import Rectangle,Polygon
from matplotlib.collections import LineCollection
from matplotlib import font_manager
import ezdxf

OUT=Path(__file__).resolve().parents[1];ROOT=OUT.parent
font_manager.fontManager.addfont('/System/Library/Fonts/Supplemental/Arial Unicode.ttf')
plt.rcParams.update({'font.family':'Arial Unicode MS','font.size':8,'pdf.fonttype':42,'axes.unicode_minus':False})
spec=importlib.util.spec_from_file_location('ex',OUT/'scripts/extract_sections.py');ex=importlib.util.module_from_spec(spec);spec.loader.exec_module(ex)
spec2=importlib.util.spec_from_file_location('views',ROOT/'战斗陀螺_三视图/scripts/generate_views.py');old=importlib.util.module_from_spec(spec2);spec2.loader.exec_module(old)
INK='#182b38';BLUE='#1b6988';GRAY='#687782';PALE='#eaf0f4'
INDEX=[]

def wrap(s,width):
    lines=[];line='';count=0
    for c in str(s):
        if c=='\n':lines.append(line);line='';count=0;continue
        n=2 if ord(c)>255 else 1
        if count+n>width:lines.append(line);line='';count=0
        line+=c;count+=n
    if line:lines.append(line)
    return '\n'.join(lines)

def text(ax,x,y,s,size=9,color=INK,**kw):
    kw.setdefault('linespacing',1.4)
    ax.text(x,y,s,fontsize=size,color=color,va='top',**kw)

def base(part,title,sub='尺寸单位 mm；角度以 +X 为0°，从 +Z 向下看逆时针。'):
    fig=plt.figure(figsize=(420/25.4,297/25.4),facecolor='white')
    ax=fig.add_axes([0,0,1,1]);ax.set(xlim=(0,420),ylim=(0,297));ax.set_aspect('equal');ax.axis('off')
    ax.add_patch(Rectangle((8,13),404,276,fill=False,ec='#9eabb4',lw=.55))
    text(ax,16,281,f'零件 {part:02d}  |  {title}',16)
    text(ax,16,268,sub,8,GRAY)
    ax.plot([8,412],[260,260],color='#9eabb4',lw=.5)
    return fig,ax

def geom_axes(fig,rect,title,paths,axes=('X','Y'),extra=.15):
    x,y,w,h=rect
    ax=fig.add_axes([x/420,y/297,w/420,h/297])
    for p in paths:
        p=np.asarray(p);ax.plot(p[:,0],p[:,1],color=INK,lw=.8)
    if paths:
        pts=np.vstack(paths);lo=pts.min(axis=0);hi=pts.max(axis=0);span=np.maximum(hi-lo,.1)
        ax.set_xlim(lo[0]-span[0]*extra,hi[0]+span[0]*extra)
        ax.set_ylim(lo[1]-span[1]*extra,hi[1]+span[1]*extra)
    ax.set_aspect('equal',adjustable='box');ax.grid(color='#dfe6eb',lw=.35)
    ax.tick_params(labelsize=7,length=2);ax.set_xlabel(f'{axes[0]} / mm',fontsize=8);ax.set_ylabel(f'{axes[1]} / mm',fontsize=8)
    ax.set_title(title,fontsize=10,color=BLUE,pad=10)
    for s in ax.spines.values():s.set_color('#b9c5ce');s.set_linewidth(.5)
    return ax

def val(d):
    v=d['value'];u=d.get('unit','mm');s=d.get('symbol','')
    if not s:
        key=d['id'].split('-')[-1]
        if (key.startswith('D') or d['id'].startswith('D_')) and any(w in d['label'] for w in ['直径','孔径','轴径','外径','端径']):s='Ø'
        elif key.startswith('R') and ('圆角' in d['label'] or '半径' in d['label']):s='R'
    if isinstance(v,(int,float)):
        out=f'{v:.3f}'
        if u in ['count','个']:out=str(int(v))
    else:out=str(v)
    return s+out+('°' if u=='deg' else ' 个' if u in ['count','个'] else ' '+u if u not in ['mm',''] else '')

def callouts(ax,dims,limit=12):
    x0,x1=ax.get_xlim();y0,y1=ax.get_ylim()
    ds=[d for d in dims if d.get('anchor') is not None and x0<=d['anchor'][0]<=x1 and y0<=d['anchor'][1]<=y1][:limit]
    ds.sort(key=lambda d:d['anchor'][1],reverse=True)
    for i,d in enumerate(ds):
        side=i%2;col=[q for j,q in enumerate(ds) if j%2==side];j=i//2
        yy=.96-j*.9/max(1,len(col)-1)
        ax.annotate(d['id']+'  '+val(d),xy=d['anchor'],xytext=(-.09 if side==0 else 1.09,yy),
                    textcoords='axes fraction',ha='right' if side==0 else 'left',va='center',
                    fontsize=7,color=BLUE,arrowprops={'arrowstyle':'-','lw':.45,'color':BLUE},
                    bbox={'fc':'white','ec':'none','pad':1.1},annotation_clip=False)

def overview(data,sections,mesh):
    p=data['part'];fig,ax=base(p,'三视图与重建基准','第一角法：右视在左、俯视在下。三视图统一 3:1（A3实际大小打印）；详图比例另见坐标轴。')
    m=mesh.copy();m.apply_translation([0,0,-mesh.extents[2]/2])
    c={'right':(105,222),'front':(310,222),'top':(310,108)}
    for key,label in [('right','右视图 (+X → −X)'),('front','主视图 (−Y → +Y)'),('top','俯视图 (+Z → −Z)')]:
        visible,hidden,_=old.orthographic_lines(m,old.VIEW[key]);center=np.array(c[key])
        for paths,color,width,ls in [(hidden,'#7a8b96',.4,(0,(3,2))),(visible,INK,.8,'solid')]:
            ax.add_collection(LineCollection([np.array(a)*3+center for a in paths],colors=color,linewidths=width,linestyles=ls))
        labely=251 if key!='top' else 108+mesh.extents[1]*1.5+9
        text(ax,c[key][0],labely,label,10,BLUE,ha='center')
    x,y,z=mesh.extents;lo=np.array(c['top'])-np.array([x,y])*1.5;hi=np.array(c['top'])+np.array([x,y])*1.5
    old.dim_h(ax,lo[0],hi[0],lo[1],lo[1]-8,f'{x:.3f}')
    old.dim_v(ax,lo[1],hi[1],hi[0],hi[0]+7,f'{y:.3f}')
    old.dim_v(ax,222-z*1.5,222+z*1.5,310+x*1.5,310+x*1.5+7,f'{z:.3f}')
    ax.add_patch(Rectangle((18,35),186,136,fill=False,ec='#a8b8c2',lw=.6))
    text(ax,25,163,'如何使用这套图',11)
    notes=[f'本件共提取 {len(data["dimensions"])} 项尺寸；完整参数表见后页。',
           '基准：Z=原STL底面；XY原点=原网格包围盒中心。',
           '方位：原STL的X/Y方向不变；所有视图使用同一基准。',
           '先读回转/轴剖轮廓，再按横剖与局部详图做孔槽、卡臂和阵列。',
           '节点表给出草图端点坐标；DXF按1:1毫米导入，不按打印比例缩放。',
           '圆弧与斜面尺寸为逆向拟合建议；不是原始设计标注或制造公差。']
    yy=151
    for n in notes:
        txt=wrap(n,86);text(ax,25,yy,txt,8.5);yy-=len(txt.splitlines())*4.8+4
    text(ax,25,yy,'本件重点：',9,BLUE);yy-=7
    if p==1:note='内部存在周向凸轮和低位锁止唇，必须结合多角度剖面及展开曲线。'
    elif p==2:note='底承口有一处不带R1的尖角，不能将一个圆角象限直接阵列四份。'
    elif p==3:note='底面四个盲弧槽必须切除；上轴实心，顶端没有通孔。'
    elif p==4:note='底孔Ø2、深8为盲孔；两侧卡臂与法兰缺口必须单独建模。'
    else:note='窗口只有一侧为45°斜壁；05与06是镜像件，不能旋转替代镜像。'
    text(ax,25,yy,wrap(note,86),8.5,BLUE)
    return fig

def dimension_pages(data):
    rows=data['dimensions'];figs=[]
    for start in range(0,len(rows),28):
        fig,ax=base(data['part'],f'完整重建尺寸表 {start//28+1}','数字按0.001 mm显示；圆弧拟合残差与原网格的弦误差是不同概念。表中ID可与详图、JSON对应。')
        xs=[16,73,190,231,404];yy=250
        for x,label in zip(xs,['尺寸ID','特征 / 位置','建议值','测量依据 / 定位说明']):
            if x<404:text(ax,x+2,yy,label,8.5,BLUE)
        ax.plot([16,404],[242,242],color=GRAY,lw=.6);yy=239
        for j,d in enumerate(rows[start:start+28]):
            if j%2==0:ax.add_patch(Rectangle((16,yy-7.2),388,8.0,fc='#f3f6f8',ec='none'))
            text(ax,18,yy,d['id'],7.2)
            text(ax,75,yy,wrap(d['label'],50),7.7)
            text(ax,192,yy,val(d),8.1,BLUE)
            basis=str(d.get('basis',''))
            if len(wrap(basis,109).splitlines())>2:basis=wrap(basis,109).splitlines()[0]+'\n'+wrap(basis,109).splitlines()[1]+'…'
            else:basis=wrap(basis,109)
            text(ax,233,yy,basis,6.9,GRAY)
            yy-=8.0
        text(ax,18,17,'完整精度、拟合残差和坐标变换另存于 analysis/part_XX_features.json；显示位数不是公差。',7.4,GRAY)
        figs.append(fig)
    return figs

def profile_pages(data):
    figs=[]
    if data['part']==1:return figs
    for n,p in enumerate(ex.profiles(data),1):
        pts=np.asarray(p.get('points',[]),float)
        if not len(pts):continue
        if np.linalg.norm(pts[0]-pts[-1])>1e-7:pts=np.vstack([pts,pts[0]])
        fig,ax=base(data['part'],f'轴剖轮廓 {n:02d} 与节点坐标',p.get('name','回转基体剖面')+'；u=r（半径），v=Z。节点按表顺序连线并闭合。')
        ga=geom_axes(fig,(28,75,216,163),'R–Z 草图轮廓',[pts],('r','Z'),.12)
        ga.fill(pts[:,0],pts[:,1],fc='#edf3f6',ec='none',zorder=0)
        for i,(x,z) in enumerate(pts[:-1]):
            ga.plot(x,z,'o',color=BLUE,ms=2.7)
            # Move adjacent chamfer labels apart with short leaders.
            off=(8 if i%2==0 else -12,13 if i%2==0 else -14)
            ga.annotate(f'P{i:02}',(x,z),xytext=off,textcoords='offset points',fontsize=7,ha='left' if i%2==0 else 'right',color=BLUE,arrowprops={'arrowstyle':'-','lw':.4,'color':BLUE})
        text(ax,264,248,'节点        r / mm          Z / mm',10,BLUE)
        yy=237
        for i,(r,z) in enumerate(pts[:-1]):
            text(ax,264,yy,f'P{i:02}       {r:9.4f}       {z:9.4f}',8.8);yy-=7.4
        text(ax,264,yy-3,'按P00→P01→…→P00闭合。',8.5)
        note=p.get('scope','该轮廓为回转基体；局部孔槽、凸耳和卡臂另建。')
        text(ax,22,58,wrap(note,180),9)
        text(ax,22,42,f'CAD草图：DXF/part_{data["part"]:02}/RZ_profile_{n:02}.dxf  （1:1，毫米）',9,BLUE)
        text(ax,22,29,'注意：指定方位截面不能直接代替整个非回转零件。按局部详图补充特征。',8.5,GRAY)
        figs.append(fig)
    return figs

def axial_pages(data,sections):
    ss=[s for s in sections['sections'] if s['id'].startswith(('A_','B_','K_','RZ_'))]
    figs=[]
    for start in range(0,len(ss),4):
        fig,ax=base(data['part'],f'轴向剖视与标高核对 {start//4+1}','所有轮廓直接剖切原STL；实线为剖面边界。以坐标轴读取定位，精确点序见同名DXF/CSV。')
        for j,s in enumerate(ss[start:start+4]):
            rect=[(30,155,160,85),(234,155,160,85),(30,42,160,85),(234,42,160,85)][j]
            if len(ss[start:start+4])==1:rect=(65,65,290,170)
            ga=geom_axes(fig,rect,s['label'],s['polylines'],tuple(s['axes']),.06)
            for poly in s['polylines']:
                pp=np.asarray(poly);ga.fill(pp[:,0],pp[:,1],fc='#e7eff3',ec='none',zorder=0)
            text(ax,rect[0],rect[1]-17,s['id']+'.dxf / .csv',7.5,GRAY)
        figs.append(fig)
    return figs

def plan_pages(data,sections):
    ss=[s for s in sections['sections'] if s['id'].startswith('XY_')]
    figs=[]
    for start in range(0,len(ss),4):
        fig,ax=base(data['part'],f'分层横剖详图 {start//4+1}','均从+Z向−Z观察，横轴X、纵轴Y；标高均相对底面Z=0。原始轮廓可按文件名直接导入草图。')
        for j,s in enumerate(ss[start:start+4]):
            rect=[(35,153,142,88),(245,153,142,88),(35,40,142,88),(245,40,142,88)][j]
            if len(ss[start:start+4])==1:rect=(115,53,190,184)
            ga=geom_axes(fig,rect,s['label'],s['polylines'],('X','Y'),.04)
            text(ax,rect[0]-12,rect[1]-17,s['id']+'.dxf / .csv',7.5,GRAY)
        figs.append(fig)
    return figs

def annotated_details(data,sections):
    p=data['part'];ss=[s for s in sections['sections'] if s['id'].startswith('XY_')]
    # Chosen levels expose the effective walls, clear of their chamfer starts.
    zlookup={1:(5.5,15.8),2:(1.2,6.5),3:(.8,9),4:(4.8,8.5),5:(.8,4.8),6:(.8,4.8)}
    chosen=[min(ss,key=lambda s:abs(s['plane_origin'][2]-z)) for z in zlookup[p]]
    fig,ax=base(p,'孔槽、凸耳与局部尺寸定位','引线以尺寸ID关联完整尺寸表；Ø为拟合圆直径，R为圆弧半径。构造圆不表示该圆在整周连续存在。')
    for j,s in enumerate(chosen):
        ga=geom_axes(fig,(56+j*210,98,100,132),s['label'],s['polylines'],('X','Y'),.12)
        ds=[d for d in data['dimensions'] if d.get('view')==('bottom' if j==0 else 'top')]
        if p==3 and j==1:ds=[d for d in ds if d['id'] in ['D05','D07','W01']]
        if p==4:
            ids=['D03','W01'] if j==0 else ['D06','W01']
            ds=[d for d in data['dimensions'] if d['id'] in ids]
            ds=[{**d,'anchor':[8.492588,2.6]} if d['id']=='W01' else d for d in ds]
        if p==1 and j==1:
            positions={'D_SLEEVE':[6.75,0],'D_NECK_LIP':[4.5,0],'D_UPPER_HOLE':[0,5.5],'W_UPPER_SLOT':[2.5,4.8]}
            ds=[{**d,'anchor':positions[d['id']]} for d in data['dimensions'] if d['id'] in positions]
        callouts(ga,ds,12)
    notes=data['feature_notes'][:4]
    yy=72
    for note in notes:
        st=wrap('• '+note,194);text(ax,22,yy,st,8.3);yy-=len(st.splitlines())*4.4+3.5
    return fig

def arc_points(e):
    if e['type']=='line':return np.array([e['start'],e['end']])
    a,b=e['start_deg'],e['end_deg']
    if e.get('direction')=='cw':
        while b>=a:b-=360
    else:
        while b<=a:b+=360
    t=np.linspace(np.deg2rad(a),np.deg2rad(b),max(8,int(abs(b-a)*2)))
    return np.array(e['center'])+e['radius']*np.c_[np.cos(t),np.sin(t)]

def local_profile_pages(data):
    out=[];p=data['part']
    for idx,pr in enumerate(data.get('local_profiles_xy',[]),1):
        if p in [5,6] and idx not in [1,2,6]:continue
        els=pr.get('elements',[]);paths=[arc_points(e) for e in els]
        # Complete 35-edge pocket gets two coordinate tables, same figure.
        for start in range(0,len(els),18):
            fig,ax=base(p,f'解析草图 {idx:02d} · 元素表 {start//18+1}',pr['name'])
            ga=geom_axes(fig,(28,80,170,160),'圆弧 / 直线分段定义',paths,('X','Y'),.12)
            ga.set_ylabel('')
            ga.text(.01,.98,'Y / mm',transform=ga.transAxes,ha='left',va='top',fontsize=7,color=GRAY)
            centers=[]
            for j,e in enumerate(els[start:start+18],start):
                q=arc_points(e);centers.append((j,q[len(q)//2]))
            split=(ga.get_xlim()[0]+ga.get_xlim()[1])/2
            for side in [0,1]:
                subset=sorted([(j,q) for j,q in centers if (q[0]>=split)==bool(side)],key=lambda v:-v[1][1])
                for order,(j,q) in enumerate(subset):
                    yy=.96-order*.9/max(1,len(subset)-1)
                    ga.annotate(f'E{j:02}',q,xytext=(-.035 if side==0 else 1.035,yy),textcoords='axes fraction',ha='right' if side==0 else 'left',va='center',fontsize=7,color=BLUE,arrowprops={'arrowstyle':'-','lw':.4,'color':BLUE},annotation_clip=False)
            text(ax,220,248,'元素      类型 / 几何定义（mm；角度°）',9.5,BLUE)
            yy=236
            for j,e in enumerate(els[start:start+18],start):
                if e['type']=='line':
                    s=e['start'];t=e['end'];body=f'直线 ({s[0]:.4f}, {s[1]:.4f}) → ({t[0]:.4f}, {t[1]:.4f})'
                else:
                    c=e['center'];body=f'圆弧 C({c[0]:.4f},{c[1]:.4f}) R{e["radius"]:.4f}\n角 {e["start_deg"]:.4f} → {e["end_deg"]:.4f}  {e.get("direction","ccw")}'
                text(ax,220,yy,f'E{j:02}  '+body,7.8);yy-=11.6
            pattern=pr.get('pattern',{})
            text(ax,22,66,wrap(f'阵列：{pattern.get("count",1)} 份；角距 {pattern.get("step_deg",0)}°。cw=顺时针，ccw=逆时针。',86),8.3)
            note=pr.get('notes','局部坐标原点为拟合几何轴；相对包围盒坐标偏差见JSON。')
            text(ax,22,50,wrap(note,86),7.8)
            text(ax,22,25,f'解析CAD曲线：DXF/part_{p:02}/analytic_XY_{idx:02}.dxf（LINE/ARC，毫米；已按阵列展开）',8.5,BLUE)
            out.append(fig)
    return out

def special_pages(data,sections):
    p=data['part'];out=[]
    if p==4:
        pts=np.array(data['arm_profile_xz']);fig,ax=base(p,'卡臂与倒钩放大详图','右卡臂在XZ平面绘制，再沿Y方向对称拉伸5.200；左卡臂关于X=0镜像。')
        ga=geom_axes(fig,(28,65,145,175),'右臂真实坐标轮廓',[pts],('X','Z'),.15)
        for j,q in enumerate(pts[:-1]):ga.annotate(f'P{j}',q,xytext=(5,4),textcoords='offset points',fontsize=8,color=BLUE)
        text(ax,210,244,'节点        X / mm              Z / mm',10,BLUE)
        for j,q in enumerate(pts[:-1]):text(ax,210,230-j*9,f'P{j}       {q[0]:10.6f}       {q[1]:10.6f}',9)
        notes=['Y范围：−2.600 至 +2.600。','杆厚1.200；钩外伸0.800；斜面相对XY平面60°。','钩底Z11，钩顶Z13；中央凸台顶Z11。','回转毛坯在|Y|≤2.600内切除|X|>8.492588的外侧体积，作用Z4–7。','先切侧缺口，再合并卡臂拉伸体；不可将侧缺口省略。']
        yy=150
        for s in notes:
            st=wrap(s,90);text(ax,210,yy,st,9);yy-=len(st.splitlines())*5+6
        text(ax,22,35,'CAD：arm_right_XZ.dxf。钩边未检测到可靠圆角，不要自行补圆角。',9,BLUE);out.append(fig)
    if p==3:
        s=min([s for s in sections['sections'] if s['id'].startswith('XY_')],key=lambda s:abs(s['plane_origin'][2]-.8))
        # Pick the +Y pocket as the canonical local drawing.
        pocket=min(s['polylines'],key=lambda q:np.linalg.norm(np.mean(q,axis=0)-[0,8.35]))
        fig,ax=base(p,'底面盲弧槽与顶部双耳详图','四槽：0°/90°/180°/270°；双耳：0°/180°。轮廓尺寸以几何轴为原点。')
        ga=geom_axes(fig,(38,120,135,110),'+Y方向单个盲槽',[pocket],('X','Y'),.18)
        pp=data['pocket_planar_definition'];text(ax,215,244,'盲槽草图定义',11,BLUE)
        notes=['内圆弧：R7.500；外圆弧：R9.250。','切向总宽4.500（X=±2.250）；深1.600。','四个平面转角R0.400。',f'内角中心：(±1.850, {data["pocket_parameters"]["inner_fillet_centers"][0][1]:.6f})。',f'外角中心：(±1.850, {data["pocket_parameters"]["outer_fillet_centers"][0][1]:.6f})。','内弧切点：(±1.756329, 7.291454)。','外弧切点：(±1.933616, 9.045641)。','直边X=±2.250，Y从7.680332到8.654479。']
        yy=230
        for s0 in notes:text(ax,215,yy,s0,8.8);yy-=10
        text(ax,24,92,'顶部双耳',11,BLUE)
        notes2=['平面形状：R5.250圆与|Y|≤2.000条带相交，再与R4.100轴体合并。',
                'Z范围8.200–10.200；直壁范围8.400–10.000。',
                '耳底外露边C0.200×45°；整个顶轮廓C0.200×45°。',
                '底/顶耳端外R5.050，|Y|≤1.800；顶轴R3.900。',
                '轴耳内交界不倒角。主体无中心通孔。']
        for j,s0 in enumerate(notes2):text(ax,24,80-j*10,s0,9)
        out.append(fig)
    if p in [5,6]:
        fig,ax=base(p,'窗口单侧斜壁与镜像定义','在+X方向先建立一个窗口切除体，再绕Z轴以90°阵列4份。全部坐标以拟合几何轴为原点。')
        sign=1 if p==5 else -1
        poly=np.array([[-2.25,0],[2.25,0],[2.25,1],[6.25,5],[-2.25,5],[-2.25,0]])
        if sign<0:poly[:,0]*=-1
        ga=geom_axes(fig,(35,104,150,135),'+X窗口的 Y–Z 边界',[poly],('Y','Z'),.15)
        for j,q in enumerate(poly[:-1]):ga.annotate(f'P{j}',q,xytext=(5,5),textcoords='offset points',fontsize=8,color=BLUE)
        text(ax,225,244,'切除体同时满足',11,BLUE)
        equation='−2.250 ≤ Y ≤ 2.250 + max(0,Z−1.000)' if p==5 else '−2.250−max(0,Z−1.000) ≤ Y ≤ 2.250'
        lines=['10.600 ≤ r ≤ 13.250', '0.000 ≤ Z ≤ 5.000', equation,
               'r = sqrt(X²+Y²)，选取X>0的窗口。',
               'Z≤1：底部切向宽4.500。','Z=5：顶部切向宽8.500。',
               '单侧45°斜壁；另一侧保持竖直。','Z≥1.400时，窗口与中央内腔相通。',
               'Z≥3.400时，需与内腔45°扩口合并。']
        for j,s0 in enumerate(lines):text(ax,225,229-j*12,wrap(s0,84),9)
        text(ax,24,76,'镜像关系',11,BLUE)
        text(ax,24,63,'05 → 06：先按各自拟合轴居中，再令 (X,Y,Z) → (X,−Y,Z)。',10)
        text(ax,24,49,'只旋转零件不能得到另一件。底部钥匙孔、四个窗口及顶腔的高度必须分别建立。',9)
        text(ax,24,35,'五个窗口截面的解析DXF已附；分层原STL截面用于核对最终布尔合并结果。',9,GRAY)
        out.append(fig)
    if p==1:
        fig,ax=base(p,'内部凸轮展开曲线与卡口定位','展开曲线按每1°采样；局部过渡以采样/DXF为准，不能把整个内腔简化为一个标准螺旋面。')
        ga=fig.add_axes([.09,.43,.82,.38]);rows=data['cam_unwrapped']['rows']
        for radius in [7.41,8,8.74,9,9.99]:
            rr=[r for r in rows if r['radius_mm']==radius]
            ga.plot([r['theta_deg'] for r in rr],[np.nan if r['cam_or_slot_ceiling_z_mm'] is None else r['cam_or_slot_ceiling_z_mm'] for r in rr],label=f'R{radius:g}',lw=.9)
        ga.set(xlabel='方位角 θ / °',ylabel='Z / mm',xlim=(0,360));ga.set_xticks(np.arange(0,361,30));ga.grid(color='#d8e3ea');ga.legend(ncol=5,fontsize=8)
        lines=['规则斜面拟合：Z = max(4.000, 8.500 − β/18)，β为距最近±X方向的角度（0–90°）。',
               '等效导程20 mm，仅在避开卡口的斜面范围使用；已核对R8、β=20–80°的244点。',
               '该范围最大采样偏差0.002077 mm。卡口交界和圆角需用完整采样，不以此误差作为全表面界限。',
               '下卡口：±X方向，|Y|≤2.500，端壁|X|=10.000，槽底Z5.000，斜顶Z=16.200−|X|。',
               '低位锁止唇：第二象限X=−2.500与135°径向挡面之间，另一个按180°阵列。',
               '其斜面R5.500/Z12.950→R4.500/Z13.950，内角R0.400；主唇斜面在Z14.500–15.500。',
               '展开CSV保留所有表面交点；空值不是0。R7.41、R8.74避开名义圆柱边界。']
        for j,s0 in enumerate(lines):text(ax,24,110-j*11,wrap(s0,190),8.8)
        out.append(fig)
    return out

def notes_pages(data,sections):
    fig,ax=base(data['part'],'重建次序、坐标与文件索引','原STL保持不变；图纸给出可复核的逆向尺寸，不声称恢复了设计者原始特征树。')
    yy=246
    for n,note in enumerate(data['feature_notes'],1):
        st=wrap(f'{n}. '+note,198);text(ax,22,yy,st,9);yy-=len(st.splitlines())*5+5
    yy=min(yy-4,100)
    text(ax,22,yy,'附属资料',11,BLUE);yy-=10
    lines=[f'同件PDF：PDF/part_{data["part"]:02}_重建图册.pdf；逐页PNG可直接用于标注讨论。',
           f'DXF/part_{data["part"]:02}/：命名剖面、解析RZ/XY草图和密集水平截面（3D分层）。',
           f'截面坐标/part_{data["part"]:02}/：每条闭合轮廓的点序；u/v轴定义与图上相同。',
           f'水平密集截面共{sections["dense_z_count"]}层，均含实测轮廓。名义采样间隔≤0.1 mm不等于模型误差。',
           '解析DXF的局部原点可能为拟合轴；实测剖面DXF原点为包围盒中心。转换见features.json。',
           '所有DXF按1:1毫米导入；导入草图后再建立尺寸约束、拉伸/旋转/切除。']
    for s in lines:
        st=wrap(s,198);text(ax,22,yy,st,8.6);yy-=len(st.splitlines())*4.8+4
    return fig

def run(parts):
    allpages=[]
    is_all=parts==list(range(1,7))
    with PdfPages(OUT/('战斗陀螺_尺寸与重建详图.pdf' if is_all else 'qa/partial_book.pdf')) as combined:
        for part in parts:
            data=json.loads((OUT/'analysis'/f'part_{part:02}_features.json').read_text())
            ss=json.loads((OUT/'analysis'/f'part_{part:02}_sections.json').read_text())
            mesh,origin,source=ex.get_mesh(part)
            figs=[overview(data,ss,mesh)]
            figs+=dimension_pages(data)+profile_pages(data)+axial_pages(data,ss)
            figs.append(annotated_details(data,ss))
            figs+=plan_pages(data,ss)+local_profile_pages(data)+special_pages(data,ss)
            figs.append(notes_pages(data,ss))
            dest=OUT/'PDF'/f'part_{part:02}_重建图册.pdf'
            pngdir=OUT/'PNG'/f'part_{part:02}';pngdir.mkdir(exist_ok=True)
            with PdfPages(dest) as pdf:
                for i,fig in enumerate(figs,1):
                    ax=fig.axes[0]
                    text(ax,10,8,f'{source.name}  |  网格逆向重建  |  2026-11-11',6.8,GRAY)
                    text(ax,410,8,f'PART {part:02} · {i:02}/{len(figs):02}',7.5,GRAY,ha='right')
                    pdf.savefig(fig);combined.savefig(fig)
                    fig.savefig(pngdir/f'{i:02}.png',dpi=130)
                    plt.close(fig)
            INDEX.append({'part':part,'pages':len(figs),'dimensions':len(data['dimensions']),'pdf':str(dest.relative_to(OUT)),'dense_sections':ss['dense_z_count']})
            print(f'part {part}: {len(figs)} pages, {len(data["dimensions"])} dimensions',flush=True)
    (OUT/('drawing_index.json' if is_all else 'qa/partial_index.json')).write_text(json.dumps(INDEX,ensure_ascii=False,indent=2))

if __name__=='__main__':
    import sys
    run(list(map(int,sys.argv[1:])) or list(range(1,7)))
