"""Offline, streaming image-motion evidence. No render, model, or network calls.

Speeds are fractions of the image diagonal per second. Camera-like estimates
describe image motion, not actual 3-D camera transforms. The gates below are
editorial screening heuristics, not perceptual or audience-retention scores.
"""
import math
import cv2
import numpy as np


def _round(x):
    return round(float(x), 6) if x is not None and math.isfinite(x) else None


def _boxes(boxes):
    out = {}
    for name in ('head', 'body', 'eye_l', 'eye_r', 'mouth'):
        try:
            box = np.asarray((boxes or {}).get(name), dtype=float)
            if box.shape != (4,) or not np.isfinite(box).all():
                continue
            x, y, xx, yy = np.clip(box, 0., 1.)
            if (xx-x) * (yy-y) > 0 and xx > x and yy > y:
                out[name] = (x, y, xx, yy)
        except (AttributeError, TypeError, ValueError):
            continue
    return out


def _sharpness(g, box=None):
    """A relative edge-detail index. Do not compare different scales or cuts."""
    if box is not None:
        h, w = g.shape
        x, y, xx, yy = box
        g = g[int(h*y):int(h*yy), int(w*x):int(w*xx)]
    if min(g.shape) < 16 or cv2.meanStdDev(g)[1][0, 0] < 4.:
        return None
    smooth = cv2.GaussianBlur(g, (5, 5), .9)
    # Ratio normalizes for some exposure/contrast changes. It is not optical focus.
    high = cv2.Laplacian(g, cv2.CV_32F)
    mid = cv2.Laplacian(smooth, cv2.CV_32F)
    e, m = cv2.meanStdDev(high)[1][0, 0], cv2.meanStdDev(mid)[1][0, 0]
    return _round(e/(m+.5)) if m > .65 else None


def _tracks(p, g):
    # Bidirectional tracking rejects disappearing contours, occlusion and cuts.
    a = cv2.goodFeaturesToTrack(p, 360, .004, 5)
    if a is None or len(a) < 4:
        return np.empty((0,2)), np.empty((0,2)), None
    kw = dict(winSize=(17,17), maxLevel=3, criteria=(3,16,.02), minEigThreshold=.0002)
    b, ok1, err = cv2.calcOpticalFlowPyrLK(p, g, a, None, **kw)
    c, ok2, _ = cv2.calcOpticalFlowPyrLK(g, p, b, None, **kw)
    a, b, c = (v.reshape(-1,2) for v in (a,b,c))
    h, w = g.shape
    keep = ((ok1*ok2).ravel()==1) & (err.ravel()<20) & (np.linalg.norm(a-c, axis=1)<1.35)
    keep &= (b[:,0]>=0)&(b[:,0]<w)&(b[:,1]>=0)&(b[:,1]<h)
    return a[keep], b[keep], (_round(keep.mean()) if len(keep)>=12 else None)


def _inside(p, box, pad=0.):
    x, y, xx, yy = box
    return (p[:,0]>=x-pad)&(p[:,0]<xx+pad)&(p[:,1]>=y-pad)&(p[:,1]<yy+pad)


def _outside(p, boxes):
    # Do not claim background evidence from the central face, even without a box.
    mask = np.ones(len(p),dtype=bool)
    for box in boxes.values():
        mask &= ~_inside(p, box, .035)
    if 'body' not in boxes:
        mask &= ~_inside(p, (.18,.08,.82,.92))
    return mask


def _background(a, b, prev, cur, size, dt):
    x, y = a/size, b/size
    mask = _outside(x,prev) & _outside(y,cur)
    pa, pb = a[mask], b[mask]
    if len(pa)<12:
        return None, None
    # Scale + roll + translation. Insufficient spatial spread is common on anime
    # closeups with a flat backdrop. Reject instead of inventing a pan or zoom.
    M, inliers = cv2.estimateAffinePartial2D(pa, pb, method=cv2.RANSAC,
        ransacReprojThreshold=1.6, maxIters=600, confidence=.99, refineIters=8)
    if M is None or not np.isfinite(M).all():
        return None, None
    ok = inliers.ravel()>0
    points = (pa/size)[ok]
    if len(points)<10 or ok.mean()<.62:
        return None, None
    cover = cv2.contourArea(cv2.convexHull(points.astype('float32')))
    labeled = 'body' in prev and 'body' in cur
    cells = np.unique((points*4).astype(int),axis=0)
    if cover<(.09 if labeled else .27) or len(cells)<(4 if labeled else 6):
        return None, None
    scale = math.hypot(M[0,0], M[1,0])
    if not .6 < scale < 1.6:
        return None, None
    center = size*.5
    shift = M[:,:2] @ center + M[:,2] - center
    angle = math.degrees(math.atan2(M[1,0],M[0,0]))
    strong = labeled and cover>=.24 and len(points)>=22 and ok.mean()>=.78
    return dict(dx=_round(shift[0]/size[0]),dy=_round(shift[1]/size[1]),
                speed=_round(np.linalg.norm(shift)/np.linalg.norm(size)/dt),
                zoom=_round(scale-1),rotation=_round(angle),tracks=len(pa),inliers=len(points),
                coverage=_round(cover),confidence='high' if strong else 'medium',
                source='outside_subject' if labeled else 'periphery'), M


def _subject(a,b,prev,cur,size,dt,M,g):
    # Use only shared per-frame boxes. The same pixels must be inside at both ends.
    for key in ('body','head'):
        if key not in prev or key not in cur:continue
        mask=_inside(a/size,prev[key]) & _inside(b/size,cur[key])
        pa,pb=a[mask],b[mask]
        if len(pa)<7:continue
        diff=pb-pa
        center=np.median(diff,axis=0)
        # A wide box can contain static scenery. 75th percentile describes
        # visible moving detail better than a centroid that ignores arm motion.
        norm=np.linalg.norm(size)*dt
        speed=lambda vectors:_round(np.percentile(np.linalg.norm(vectors,axis=1),75)/norm)
        residual=speed(pb-(pa@M[:,:2].T+M[:,2])) if M is not None else None
        return dict(dx=_round(center[0]/size[0]),dy=_round(center[1]/size[1]),
                    speed=speed(diff),residual_speed=residual,tracks=len(pa),source=key,
                    confidence='medium' if len(pa)>=14 else 'low',sharpness=_sharpness(g,cur[key]))
    return None


class Tracker:
    """At most one reduced greyscale frame is retained. Results contain no arrays."""
    def __init__(self, fps):
        if not isinstance(fps,(float,int)) or isinstance(fps,bool) or not math.isfinite(fps) or fps<=0:
            raise ValueError('需要有效的正数帧率')
        self.fps=float(fps)
        self.rows=[]
        self._last=None
        self._boxes={}
        self._shape=None

    def push(self,frame,rgb,boxes=None):
        if not isinstance(frame,(int,np.integer)) or isinstance(frame,bool) or frame<1 or (self.rows and frame<=self.rows[-1]['frame']):
            raise ValueError('画面帧号需要从 1 起按递增顺序提供')
        if not isinstance(rgb,np.ndarray) or rgb.ndim!=3 or rgb.shape[2]!=3 or rgb.dtype!=np.uint8 or min(rgb.shape[:2])<8:
            raise ValueError('需要至少 8×8 的 RGB uint8 画面')
        frame=int(frame)
        prev=self.rows[-1]['frame'] if self.rows else None
        gap=frame-prev if prev is not None else None
        dt=gap/self.fps if gap else None
        shape=rgb.shape[:2]
        h,w=shape
        if max(w,h)>448:
            scale=448/max(w,h)
            w,h=max(8,round(w*scale)),max(8,round(h*scale))
            rgb=cv2.resize(rgb,(w,h),interpolation=cv2.INTER_AREA)
        g=cv2.cvtColor(rgb,cv2.COLOR_RGB2GRAY)
        boxes=_boxes(boxes)
        row=dict(frame=frame,previous=prev,gap=gap,dt=_round(dt),confidence='low',
                 cut=False,cut_score=None,change=None,sharpness=_sharpness(g),
                 background=None,subject=None,still=None,retention=None,tracks=0,
                 sparse=bool(gap and gap>1),reason=None)
        if prev is None:row['reason']='首个样本'
        elif self._shape!=shape:row['reason']='尺寸变化，已重置跟踪'
        else:
            p=self._last
            diff=cv2.absdiff(g,p)
            change=float(cv2.mean(diff)[0]/255)
            row['change']=_round(change)
            if gap>1 and (dt>.18 or gap>6):
                row['reason']='采样过疏，不推断切点或速度'
            elif min(h,w)<32:
                row['reason']='尺寸过小，无法可靠跟踪'
            else:
                a,b,retention=_tracks(p,g)
                row.update(retention=retention,tracks=len(a))
                rich=min(cv2.meanStdDev(p)[1][0,0],cv2.meanStdDev(g)[1][0,0])>=6
                if rich and gap==1 and retention is not None:
                    # Reject a pure exposure ramp by comparing normalized structure.
                    corr=float(cv2.matchTemplate(g,p,cv2.TM_CCOEFF_NORMED)[0,0])
                    spread=float(np.mean(diff>20))
                    score=min(1.,change/.054,spread/.103,max(0.,(1.-corr)/.32),(1.-retention)/.9)
                    row['cut_score']=_round(score)
                    row['cut']=bool(score>=.91)
                if row['cut']:
                    row['confidence']='high' if change>=.1 and retention<.085 else 'medium'
                    row['reason']='相邻画面突变，候选切点'
                elif not rich:
                    row['reason']='纹理或对比不足'
                else:
                    size=np.array([w,h],np.float32)
                    bg,M=_background(a,b,self._boxes,boxes,size,dt)
                    subj=_subject(a,b,self._boxes,boxes,size,dt,M,g)
                    row.update(background=bg,subject=subj)
                    speed=float(np.median(np.linalg.norm(a-b,axis=1))/math.hypot(w,h)/dt) if len(a)>=8 else None
                    row['still']=bool(change<.004 and speed<.009) if speed is not None else None
                    if not bg:row['reason']='背景特征点不足或分布集中，不能可靠分离机位运动'
                    row['confidence']=bg['confidence'] if bg else (subj['confidence'] if subj else 'low')
                    if gap>1:
                        row['confidence']='low'
                        if bg:bg['confidence']='low'
                        if subj:subj['confidence']='low'
        self._last=g
        self._shape=shape
        self._boxes=boxes
        self.rows.append(row)
        return row.copy()

    def finish(self):
        return _summarize(self.rows,self.fps)


def _median(values):
    vals=[v for v in values if v is not None]
    return _round(np.median(vals)) if vals else None


def _summarize(rows,fps):
    warnings=[]
    cuts=[r['frame'] for r in rows if r['cut']]
    spans=[]
    for row in rows:
        if not spans or row['cut'] or row['sparse'] or row['change'] is None:
            spans.append([])
        spans[-1].append(row)
    findings={}
    def add(key,frame,area,title,evidence,suggestion,guide,confidence='medium'):
        if key not in findings:
            findings[key]=dict(frame=frame,area=area,title=title,evidence=evidence,
                               suggestion=suggestion,confidence=confidence,guide=guide)

    windows=[]
    bg_count=subject_count=periphery_count=0
    for span in spans:
        start,end=span[0]['frame'],span[-1]['frame']
        # First sample of each segment is never evidence for its in-shot motion.
        pairs=span[1:]
        if not pairs and len(spans)>1 and span[0]['sparse']:
            continue
        bg=[r for r in pairs if r['background']]
        sub=[r for r in pairs if r['subject'] and r['subject']['confidence']!='low']
        bg_count+=len(bg)
        subject_count+=len(sub)
        periphery=sum(r['background']['source']=='periphery' for r in bg)
        periphery_count+=periphery
        region='画面外围' if periphery else '背景'
        bg_med=_median(r['background']['speed'] for r in bg)
        sub_med=_median(r['subject']['speed'] for r in sub)
        res_med=_median(r['subject']['residual_speed'] for r in sub)
        still=sum(r['still'] is True for r in pairs)
        win=dict(start=start,end=end,frames=len(span),duration=_round(len(span)/fps),
                 background_pairs=len(bg),periphery_pairs=periphery,subject_pairs=len(sub),still_pairs=still,
                 median_bg_speed=bg_med,median_subject_speed=sub_med,
                 median_residual_speed=res_med,median_change=_median(r['change'] for r in pairs))
        windows.append(win)
        if len(pairs)>=max(6,.45*fps) and still>=.9*len(pairs):
            add('hold',start,'camera','开场近静止' if start==1 else '长时间画面变化很小',
                f'F{start}–{end} 有 {still}/{len(pairs)} 对相邻帧近静止，细小眼动可能未计入。',
                '有意留白就保留。另试把首个可见眼神或手势提前到停留前半段，嘴角延后响应，比较两版第一眼看向哪里。',
                'first_beat' if start==1 else 'quiet')
        if len(bg)>=5 and len(bg)>=.5*len(pairs):
            repeated_flip=False
            for a,b,c in zip(bg,bg[1:],bg[2:]):
                if c['frame']-a['frame']!=2:continue
                v=[r['background'] for r in (a,b,c)]
                def flip(x,y):
                    return x['dx']*y['dx']+x['dy']*y['dy'] < -.65*math.hypot(x['dx'],x['dy'])*math.hypot(y['dx'],y['dy'])
                if min(t['speed'] for t in v)>.075 and flip(v[0],v[1]) and flip(v[1],v[2]):
                    repeated_flip=True
                    axis=max(('dx','dy'),key=lambda name:sum(abs(t[name]) for t in v))
                    direction='横向' if axis=='dx' else '纵向'
                    values='、'.join(f"{t[axis]:+.2%}" for t in v)
                    add('jitter',b['frame'],'camera',region+'运动连续反向',
                        f"F{a['previous']}–{c['frame']} 连续两次反向，{direction}位移依次为 {values}。",
                        '检查是否为刻意震动或前景遮挡。若抢走眼神，试将跟随目标改为胸口平滑轨迹，仅在撞击点保留一次衰减震动。','brake')
                elif v[1]['speed']>max(.27,3.5*bg_med,2.8*max(v[0]['speed'],v[2]['speed'])):
                    add('jump',b['frame'],'camera',region+'位移短促突增',
                        f"F{b['frame']} {region}速度 {v[1]['speed']:.2f}，同段中位数 {bg_med:.2f} 倍画面对角线/秒。",
                        '先确认是不是故意甩镜。若在眼神落点突然跳动，试摊到前后 3–5 帧，在表情收束前稳住。','whip')
            if bg_med>.4 and not repeated_flip:
                add('fast',bg[0]['frame'],'camera',region+'连续快速掠过',
                    f'F{start}–{end} 可跟踪{region}速度中位数为 {bg_med:.2f} 倍画面对角线/秒。',
                    '检查人物能否在背景流动时保持可读。试让眼睛稳定在同一侧三分线附近，冲刺方向留空，待刹停再推近。',
                    'side_run')
        for source in ('head','body'):
            valid=[r for r in sub if r['subject']['source']==source]
            if len(valid)<5:continue
            fast=max(valid,key=lambda r:r['subject']['speed'])
            residual=fast['subject']['residual_speed']
            if fast['subject']['speed']>.46 and (residual is None or residual>.12):
                add('body_fast',fast['frame'],'body','人物区域细节位移较大',
                    f"F{fast['frame']} 框内 {fast['subject']['tracks']} 个跟踪点的速度第 75 分位为 {fast['subject']['speed']:.2f} 倍画面对角线/秒。",
                    '逐帧看动作轮廓有没有被边框截断。可试先放宽景别接住重心，动作停稳后再给眼睛和嘴角反应。','lead_run')
            samples=[r for r in valid if r['subject']['sharpness'] is not None]
            if len(samples)<5:continue
            sharp=_median(r['subject']['sharpness'] for r in samples)
            low=min(samples,key=lambda r:r['subject']['sharpness'])
            value=low['subject']['sharpness']
            if value<sharp*.67:
                add('detail',low['frame'],'body','人物区域细节短暂减弱',
                    f"F{low['frame']} 框内边缘细节指数 {value:.2f}，同段中位数 {sharp:.2f}。遮挡、景别变化和编码也会影响该值。",
                    '回看前后几帧确认眼睫或嘴线是否仍可读。若甩镜模糊盖住表情，把眼神落点移到画面稳定后，再让嘴角响应。','quiet')
    if cuts:
        r=next(r for r in rows if r['cut'])
        add('cut',r['frame'],'camera','检查切点两侧的视线落位',
            f"F{r['previous']}→{r['frame']} 平均灰度差 {r['change']:.1%}，跟踪点保留 {r['retention']:.1%}，全段有 {len(cuts)} 个候选切点。",
            '先排除闪白和遮挡，再对照切点两侧的眼睛位置与动作方向。若想顺接，让同一动作跨切点延续，切入后先看清眼睛再变嘴形。','match_cut',r['confidence'])
        warnings.append('候选切点为新画面首帧。快速甩镜、闪光、遮挡可能误报，渐变和相似画面切换可能漏报。')
    if any(r['sparse'] for r in rows):
        warnings.append('非逐帧区间不判硬切、反转或停留，短间隔速度仅供参考。')
    if any(r['reason'] and '尺寸' in r['reason'] for r in rows):
        warnings.append('尺寸变化或过小的帧对未估计运动。')
    if len(rows)<2:
        warnings.append('至少需要两个连续画面才能判断运动。')
    else:
        if bg_count-periphery_count<max(1,(len(rows)-1)*.45):
            warnings.append('背景跟踪覆盖不足，无法稳定分离人物与背景运动。未测得的速度不代表静止。')
        if not subject_count:
            warnings.append('未取得足够的连续人物框内跟踪点，不判动作强弱。')
        if any(r['background'] and r['background']['source']=='periphery' for r in rows):
            warnings.append('缺少完整人物框的画面仅估计外围运动，可能包含前景或人物。')
    return dict(summary=f'采样 {len(rows)} 帧，候选切点 {len(cuts)} 个。背景可测 {bg_count-periphery_count} 对，另有 {periphery_count} 对仅测外围，人物区域可测 {subject_count} 对。光流只反映画面位移。',
                cuts=cuts,windows=windows,findings=list(findings.values()),warnings=warnings,
                background_pairs=bg_count,periphery_pairs=periphery_count,subject_pairs=subject_count)
