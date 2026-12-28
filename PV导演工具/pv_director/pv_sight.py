"""Local picture review. One-based source frames; the footage is authoritative."""
from pathlib import Path
import math, re
from .plan import read, require
from .plan import local

ROOT = Path(__file__).resolve().parents[1]
GUIDES = ROOT/'guides'
REPORT = 'pv-sight.json'
FORMAT = 'pv-sight/1'
IMAGES = {'.png','.jpg','.jpeg','.bmp','.tif','.tiff','.webp'}
MOVIES = {'.mp4','.mov','.mkv','.avi','.webm','.m4v'}
REGIONS = {'body','head','eye_l','eye_r','mouth','iris_l','iris_r','brow_l','brow_r'}


def register(sub):
    p=sub.add_parser('sight',help='复盘实际画面与表演配合，或查运镜指导',allow_abbrev=False)
    p.add_argument('media',type=Path,nargs='?',help='本机成片、单张图或连续编号图像目录')
    for k,desc in [('plan','对应时间线或计划 JSON'),
                   ('before','之前的复盘报告或目录'),('regions','手工归一化取样框 JSON'),('out','另存到新目录')]:
        p.add_argument('--'+k,type=Path,help=desc)
    for k,desc in [('source-start','媒体第一帧对应的源帧'),('start','分析起始源帧'),('end','分析结束源帧'),('step','取样间隔，默认逐帧')]:
        p.add_argument('--'+k,type=int,help=desc,default=1 if k=='step' else None)
    p.add_argument('--fps',type=float,help='序列原帧率')
    p.add_argument('--take',choices=('intimate','journey','world'),help='一镜到底的调度参考')
    p.add_argument('--guide',nargs='?',const='list',help='列出运镜卡，也能传卡名或 ID')
    p.add_argument('--intent',help='计划对应的表演意图')
    p.add_argument('--dialogue',action='store_true',help='保护对白口型')
    p.add_argument('--locked',action='store_true',help='锁定机位和剪点')


def run(a):
    if a.guide is not None:
        book=read(GUIDES/'运镜指导.json')
        picks=book['guides']
        if a.guide=='list':
            return dict(index={k:r['title'] for k,r in picks.items()},guide=str(GUIDES/'运镜指导.json'))
        match={k:r for k,r in picks.items() if a.guide==k or a.guide in r['title']}
        require(match,'没找到这张卡。用 film sight --guide 列出 ID')
        ids={i for card in match.values() for i in card['sources']}
        return dict(guides=match,sources=[s for s in book['sources'] if s['id'] in ids])
    require(a.media,'请指定现有成片、图片、序列目录或 --guide')
    return analyze(a.media,**{k:getattr(a,k) for k in
                 'plan before take regions out source_start start end step fps intent dialogue locked'.split()})


def _probe(path,cv):
    if path.is_dir():
        paths=[p for p in path.iterdir() if p.is_file() and p.suffix.lower() in IMAGES]
        require(paths,'目录内没有可读图像')
        first=None
        if len(paths)>1:
            split=[re.fullmatch(r'(.*?)(\d+)',p.stem) for p in paths]
            require(all(split) and len({m[1] for m in split})==1,'请单独选择同一前缀、连续数字结尾的图像序列')
            pairs=sorted((int(m[2]),p) for m,p in zip(split,paths))
            first=pairs[0][0]
            require(all(n==first+i for i,(n,_) in enumerate(pairs)),'序列有缺帧或重号，请按连续区段复盘')
            paths=[p for _,p in pairs]
        return paths,len(paths),None,first or 1
    if path.suffix.lower() in IMAGES:return [path],1,None,1
    require(path.suffix.lower() in MOVIES,'不支持此文件。请选择现有视频、单张图片或连续编号图片目录')
    cap=cv.VideoCapture(str(path),cv.CAP_FFMPEG)
    try:
        require(cap.isOpened(),'无法解码此视频，请导出等帧率视频或图像序列')
        fps=cap.get(cv.CAP_PROP_FPS);count=round(cap.get(cv.CAP_PROP_FRAME_COUNT))
        require(count>0 and 0<fps<=1000,'视频缺少有效时基或帧总数')
        return None,count,fps,1
    finally:cap.release()


def _decode(path,paths,frames,offset,cv,np):
    cap=cv.VideoCapture(str(path),cv.CAP_FFMPEG) if paths is None else None
    i=0
    try:
        for f in frames:
            idx=f-offset
            if cap is None:
                bgr=cv.imdecode(np.fromfile(str(local(paths[idx])),np.uint8),cv.IMREAD_COLOR)
                timestamp=None
            else:
                while i<=idx:
                    require(cap.grab(),f'解码中断，未能读取源帧 F{offset+i}')
                    i+=1
                ok,bgr=cap.retrieve()
                timestamp=cap.get(cv.CAP_PROP_POS_MSEC)/1000
                require(ok,f'视频解码失败 F{f}')
            require(bgr is not None,f'图片解码失败 F{f}')
            h,w=bgr.shape[:2]
            require(min(w,h)>=32,'画面太小')
            if max(w,h)>960:
                k=960/max(w,h)
                bgr=cv.resize(bgr,(round(w*k),round(h*k)),interpolation=cv.INTER_AREA)
            yield f,bgr,(w,h),timestamp
    finally:
        if cap is not None:cap.release()


def _regions(path,frames):
    doc=read(local(path))
    require(isinstance(doc,dict),'取样框必须为 JSON 对象')
    table=doc.get('frames',{})
    require(isinstance(table,dict),'frames 应以源帧号为键')
    def checked(row):
        require(isinstance(row,dict),'每个源帧的取样框必须为对象')
        for k,b in row.items():
            require(k in REGIONS and isinstance(b,list) and len(b)==4 and
                    all(type(x) in (float,int) and math.isfinite(x) for x in b) and
                    0<=b[0]<b[2]<=1 and 0<=b[1]<b[3]<=1,'取样框应为左上原点 0–1 [左,上,右,下]，请核对 '+k)
        return row
    base=checked(doc.get('boxes',{}))
    require(base or any(str(f) in table for f in frames),'该帧段未提供取样框')
    return {f:{**base,**checked(table.get(str(f),{}))} for f in frames}


def _matches(a,b):
    return a and b and abs(a/b-1)<.0005


def _output(path,out):
    if out:
        dst=local(out,False)
        require(not dst.exists(),'目标目录已存在，请用新名称，已有报告不会覆盖')
        dst.mkdir(parents=True)
        return dst
    parent=Path.cwd()/'outputs'/'review'
    for i in range(1,10000):
        dst=parent/(path.stem[:52]+('' if i==1 else f'-{i}'))
        try:dst.mkdir(parents=True);return dst
        except FileExistsError:pass
    raise ValueError('请另选新输出位置')


def _align(plan,frames,size,fps,warnings,timing):
    from . import pv_face_trace
    doc,tracks={},{}
    if plan:
        doc=read(plan)
        require(isinstance(doc,dict) and isinstance(doc.get('shots'),list) and doc['shots'],'请提供连续 PV 计划或时间线')
        if (timing and not _matches(fps,doc.get('fps'))) or frames[-1]>doc['shots'][-1]['end']:
            warnings.append('计划帧率或范围与媒体不一致，停用计划联动。')
            doc={}
        else:
            try:pv_face_trace.trace(doc,frames[0],_tracks=tracks)
            except (ValueError,TypeError,KeyError,IndexError,AttributeError,RuntimeError) as e:
                warnings.append('未能核对表演轨，已停用联动。'+str(e))
                tracks={};doc={}
    return doc,tracks


def analyze(media,*,plan=None,before=None,take=None,regions=None,out=None,source_start=None,
            start=None,end=None,step=1,fps=None,intent=None,dialogue=False,locked=False):
    try:
        import cv2 as cv, numpy as np
        from . import pv_sight_motion as motion, pv_sight_face as face
    except ImportError as e:raise ValueError('画面复盘需要当前 Python 环境安装 numpy 与 opencv-python。'+str(e))
    from . import pv_sight_cross, pv_sight_report
    path=local(media)
    plan=local(plan) if plan else None
    if intent:
        from .pv_coach import _select
        _select(intent)
    paths,n,video_fps,base=_probe(path,cv)
    require(fps is None or (not video_fps and 0<fps<=1000),'视频按文件帧率分析，--fps 只用于图片序列')
    warn=[]
    if not fps and not video_fps and plan:fps=read(plan).get('fps')
    if not fps and not video_fps and n>1:warn.append('未提供序列帧率，暂以 30 fps 读秒。不同帧率请指定 --fps。')
    fps=video_fps or fps or 30
    offset=source_start if source_start is not None else base
    first=start if start is not None else offset
    last=end if end is not None else offset+n-1
    require(1<=offset<=first<=last<offset+n and step>=1,'请检查源首帧、起止源帧及步长')
    frames=range(first,last+1,step)
    require(len(frames)<=7200,'一次最多分析 7200 个样本，请分段设置 --start / --end 或提高 --step')
    if step!=1:warn.append('间隔采样仅用于筛选画面，不能判断准确切点、微表情先后或急停。请对重点段逐帧分析。')
    if len(frames)==1:warn.append('单帧只核对静态构图，无法判断运镜与表演节拍。')
    if out:require(not local(out,False).exists(),'目标目录已存在，请用新名称')
    manual=_regions(regions,frames) if regions else {}
    if manual:warn.append('采用手工取样框。人物移动时请逐帧核对，否则区域变化可能来自背景。')
    old=None
    if before:
        p=local(before)
        old=read(p/REPORT if p.is_dir() else p)
        require(isinstance(old,dict) and old.get('format')==FORMAT and old.get('rows'),'请提供完整 pv-sight.json 基线')
    with_stream=_decode(path,paths,frames,offset,cv,np)
    try:size=next(with_stream)[2]
    finally:with_stream.close()
    doc,tracks=_align(plan,frames,size,fps,warn,n>1)
    if doc:warn.append('请先核对叠框和切点。变速、二次裁切、片头偏移或后续手调都可能让计划与画面错位。')
    if not manual:warn.append('没有眼唇定位。保留原画与全幅变化，需看片或提供手工取样框。')
    boundaries={s['start'] for s in doc.get('shots',[])}
    mtr=motion.Tracker(fps);ftr=face.Tracker(fps)
    rows=[]
    drift=False
    for f,bgr,wh,ts in _decode(path,paths,frames,offset,cv,np):
        require(wh==size,'序列画幅发生变化，请分开分析')
        if ts is not None and abs(ts*fps-(f-offset))>.6:drift=True
        boxes=manual.get(f,{})
        controls={k:a[f-1] for k,a in tracks.items() if isinstance(a,list) and len(a)>=f}
        rgb=cv.cvtColor(bgr,cv.COLOR_BGR2RGB)
        mv=mtr.push(f,rgb,boxes)
        areas=ftr.push(f,rgb,boxes,controls=controls,cut=bool(mv['cut'] or f in boundaries),visibility=None)
        lum=cv.cvtColor(rgb,cv.COLOR_RGB2GRAY)
        rows.append(dict(frame=f,seconds=round((f-offset)/fps,4),boxes=boxes,camera=None,
                        visibility=None,motion=mv,face=areas,mean=round(float(lum.mean()),1),
                        contrast=round(float(lum.std()),1),plan_values=controls))
    if drift:
        require(not doc,'媒体时间戳与等帧率编号不符，请用原速等帧率素材或单独检查无绑定画面。')
        warn.append('时间戳不均匀，按名义帧率估算的节拍和速度仅供参考。')
    mr,fr=mtr.finish(),ftr.finish()
    warn.extend(mr.get('warnings',[])+fr.get('warnings',[]))
    data=dict(format=FORMAT,source=str(path),source_start=offset,project='',plan=str(plan or ''),
              actor=str(doc.get("source") or ""),mapping='manual' if manual else 'none',plan_aligned=bool(doc),
              regions=str(regions or ''),size=list(size),analysis_size=[rgb.shape[1],rgb.shape[0]],fps=fps,
              first=first,last=frames[-1],step=step,count=len(rows),intent=intent,locked=locked,dialogue=dialogue,take=take,before=str(before or ''),
              cuts=mr.get('cuts',[]) if step==1 else [],marks=sorted(f for f in boundaries if first<=f<=last),
              rendered=False,rows=rows,warnings=list(dict.fromkeys(warn)),motion=mr,face=fr)
    pv_sight_cross.evaluate(data,doc,plan)
    if old:
        from .pv_sight_compare import compare
        data['comparison']=compare(data,old)
    previews=pv_sight_report.choose(data)
    cache={}
    for f,bgr,wh,ts in _decode(path,paths,previews,offset,cv,np):
        ok,jpg=cv.imencode('.jpg',bgr,[cv.IMWRITE_JPEG_QUALITY,96])
        require(ok,'无法提取审片图')
        cache[f]=jpg
    folder=_output(path,out)
    return pv_sight_report.save(folder,data,cache)


def reference(path,doc,frame,*,locked=False,dialogue=False):
    """Ground a live edit against already-reviewed footage, never claim a live render."""
    p=local(path)
    report=p/REPORT if p.is_dir() else p
    d=read(report)
    require(isinstance(d,dict) and d.get('format')==FORMAT,'请指定画面复盘目录或 pv-sight.json')
    require(_matches(d['fps'],doc['fps']),'复盘与当前计划帧率不同，不可按同一帧对照')
    if d.get('actor') and doc.get('source'):
        require(Path(d['actor']).name==Path(doc['source']).name,'复盘绑定的模型与当前计划不一致')
    observed=next((r for r in d['rows'] if r['frame']==frame),None)
    require(observed is not None,'复盘未分析这个源帧。请用逐帧模式重新选段。')
    shots=[s for s in d['shots'] if s['start']<=frame<=s['end']]
    span=shots[0] if shots else {'start':frame,'end':frame}
    context=next((b for b in span.get('beats',[]) if b['start']<=frame<=b['end']),{})
    refs=sorted(sorted(d['images'],key=lambda x:abs(x-frame))[:4])
    paths=[]
    for f in refs:
        require(type(f) is int and f>0,'复盘选帧无效')
        pic=(report.parent/'frames'/f'F{f:06}.jpg').resolve()
        if pic.is_file() and pic.is_relative_to(report.parent):paths.append(dict(frame=f,path=str(pic)))
    hints=[dict(frame=t['frame'],title=t['title'],evidence=t['evidence'])
           for t in d['findings'] if frame in t['check'] or abs(t['frame']-frame)<=2]
    return dict(source=d['source'],frame=frame,images=paths,face=observed['face'],motion=observed['motion'],
                beat=context.get('title'),camera=observed['camera'],evidence=hints,
                dialogue=dialogue or d['dialogue'],locked=locked or d['locked'],
                note='这些读数来自已有成片。请按图上帧号核对邻帧和同源关系，当前试改的效果需另行复核。')
