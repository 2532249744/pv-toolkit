"""Rendered-frame measurements. Boxes select pixels, never supply appearance.

Box edges are normalized XYXY, top left origin. Eye sides are anatomical.
All metrics are display-code proxies; no gaze, emotional state, named occluder
or absolute focus distance can be recovered from these measurements alone.
"""
import math

import cv2
import numpy as np


def _box(value):
    try:
        l, t, r, b = map(float, value)
        if r > l and b > t and all(math.isfinite(x) and abs(x) < 1e6 for x in (l,t,r,b)):
            return l, t, r, b
    except (ValueError, TypeError, OverflowError):
        pass
    return None


def _blink(controls, side):
    try:
        return float(controls.get("blink_" + side.upper(), 0)) >= .65
    except (ValueError, TypeError):
        return False


def _iris(rgb, gray, projected):
    h,w = gray.shape
    y,x = np.ogrid[:h,:w]
    # A tight projected iris is preferred. Without one keep eyebrows and
    # corners outside the sample and require chromatic structure.
    l,t,r,b = projected or (.15*w, .30*h, .85*w, .94*h)
    if r-l < 6 or b-t < 4:
        return None,None
    mask = ((x-(r+l)/2)/(.5*(r-l)))**2 + ((y-(b+t)/2)/(.5*(b-t)))**2 < 1
    if mask.sum() < max(18, .4*(r-l)*(b-t)):
        return None,None
    rr,gg,bb = cv2.split(rgb.astype(np.int16))
    chroma = np.maximum(np.maximum(rr,gg),bb) - np.minimum(np.minimum(rr,gg),bb)
    # Pink/cyan and red irises are both allowed. Dark lash lines alone
    # cannot generate a positive detection. Gray irises remain uncertain.
    color = mask & (chroma > 48) & (gray > 40) & (gray < 229)
    frac = color.sum()/mask.sum()
    if frac < .10 or np.mean(chroma[mask] > 62) < .035 or np.std(gray[mask]) < 14:
        return False,None
    if min(r-l,b-t) < 9 or w < 27:
        return True,None
    sigma = max(1, min(8, .06*(b-t)))
    surround = cv2.GaussianBlur(gray, (0,0), sigma)
    # Highlight islands need a local peak with a colored surround.
    peaks = mask & (gray >= 194) & (chroma < 46) & (gray.astype(int)-surround >= 19)
    radius = max(0,round(.015*min(r-l,b-t)))
    group = cv2.dilate(peaks.astype(np.uint8),None,iterations=radius) if radius else peaks.astype(np.uint8)
    n,labels,stats,_ = cv2.connectedComponentsWithStats(group)
    areas = np.bincount(labels[peaks],minlength=n)
    near = cv2.dilate(color.astype(np.uint8), None, iterations=min(6, max(2, round(sigma))))
    neighbors = np.bincount(labels[near>0], minlength=n)
    count = sum(1 for i in range(1,n) if neighbors[i] and
                max(2,.0004*mask.sum()) <= areas[i] <= .045*mask.sum() and
                max(stats[i,2:4]) < .3*max(r-l,b-t))
    return True,count


def _lip(gray):
    """Width in native pixels; central dark-band thickness and signed
    endpoint height relative to width. Not a jaw aperture measurement."""
    h,w = gray.shape
    skin = np.median(gray)
    low = gray < skin - max(10, .9*np.std(gray))
    # Join a slight gap in a drawn lip line. Reject isolated dots and
    # long side contours of the face (especially in profile).
    kernel = np.ones((1,max(1, int(w*.025)*2+1)),np.uint8)
    joined = cv2.morphologyEx(low.astype(np.uint8),cv2.MORPH_CLOSE,kernel)
    n,labels,stats,_ = cv2.connectedComponentsWithStats(joined)
    candidates = []
    for i in range(1,n):
        x,y,a,b,s = stats[i]
        if (a >= .22*w and a >= 1.2*b and abs(x+.5*a-.5*w) <= .26*w and
                .10*h < y+.5*b < .92*h and s < .54*w*h):
            candidates.append((int(a),i))
    if not candidates:
        return None,None,None
    width,index = max(candidates)
    yy,xx = np.where((labels == index)&low)
    rel = (xx-xx.min())/max(width-1,1)
    mid = yy[abs(rel-.5)<.20]
    left,right = yy[rel<.2],yy[rel>.8]
    arc,ratio = None,None
    if len(mid):
        ratio = round(float((np.ptp(mid)+1)/width),4)
        if len(left) and len(right) and width >= 15:
            arc = round(float(((np.median(left)+np.median(right))*.5-np.median(mid))/width),4)
    return width,ratio,arc


def _change(old, new):
    # Normalize the crop then cancel residual camera translation and
    # global brightness. Do not compare across jumps, cuts or blinks.
    if old is None:
        return None
    (x,y,w,h),a = old
    (u,v,p,q),b = new
    if (abs(x-u) > w*.65 or abs(y-v) > h*.85 or
            not (.73 < p/w < 1.37 and .66 < q/h < 1.51)):
        return None
    core = a[3:-3,5:-5]
    cost = cv2.matchTemplate(b, core, cv2.TM_CCOEFF_NORMED)
    _,_,_,(i,j) = cv2.minMaxLoc(cost)
    residual = core-b[j:j+core.shape[0],i:i+core.shape[1]]
    return round(float(np.abs(residual-np.median(residual)).mean()/255),5)


def _sample(rgb, boxes, key, controls, visibility=None):
    eye = key != "mouth"
    protected = eye and _blink(controls,key[-1])
    data = dict(status="missing",usable=False,confidence="low",box_px=None,
                visible=None,mean_luma=None,contrast=None,sharpness=None,change=None)
    if eye:
        data.update(glint_candidates=None,iris_candidate=None,blink_protected=protected,occlusion=None)
    else:
        data.update(lip_span=None,open_ratio=None,arc_ratio=None)
    box = _box(boxes.get(key))
    if box is None:
        return data,None
    H,W = rgb.shape[:2]
    l,t,r,b = box
    visible = max(0.,min(1.,r)-max(0.,l))/(r-l)*max(0.,min(1.,b)-max(0.,t))/(b-t)
    x,y = max(0,math.floor(l*W)),max(0,math.floor(t*H))
    w,h = max(0,min(W,math.ceil(r*W))-x),max(0,min(H,math.ceil(b*H))-y)
    data.update(visible=round(visible,3),box_px=[w,h])
    if protected or visible < .82 or w < (16 if eye else 12) or h < (6 if eye else 4):
        data["status"] = "blink" if protected else ("clipped" if visible < .82 else "small")
        return data,None
    crop = rgb[y:y+h,x:x+w]
    gray = cv2.cvtColor(crop,cv2.COLOR_RGB2GRAY)
    mean = float(gray.mean())
    contrast = float(np.ptp(np.percentile(gray,(3,97))))
    sharp = float(cv2.Laplacian(gray,cv2.CV_32F).std())/max(contrast,12)
    data.update(mean_luma=round(mean,1),contrast=round(contrast,1),sharpness=round(sharp,4))
    if eye and visibility:
        info = visibility.get("iris_"+key[-1]) or {}
        if isinstance(info,dict):
            skin,hair,clear = [info.get(k) for k in ("skin_clear","hair_clear","clear")]
            def blocked(value):
                return isinstance(value,(int,float)) and 0 <= value < .3
            if blocked(skin):
                data["occlusion"] = "skin_or_lid"
            elif blocked(clear) or blocked(hair):
                data["occlusion"] = "hair" if blocked(hair) else "partial"
            if data["occlusion"]:
                data["status"] = "uncertain"
                return data,None
    status = "ok"
    if mean < 36:
        status = "dark"
    elif mean > 246 and contrast < 20:
        status = "bright"
    elif contrast < (27 if eye else 8):
        status = "flat"
    elif eye:
        projected = _box(boxes.get("iris_"+key[-1]))
        region = None
        if projected:
            a,c,d,e = projected
            region = (a*W-x,c*H-y,d*W-x,e*H-y)
        iris,glints = _iris(crop,gray,region)
        data.update(iris_candidate=iris,glint_candidates=glints)
        if not iris:
            status = "uncertain"
    else:
        span,ratio,arc = _lip(gray)
        data.update(lip_span=span,open_ratio=ratio,arc_ratio=arc)
        if not span:
            status = "uncertain"
    ok = status == "ok"
    data.update(status=status,usable=ok,confidence="medium" if ok else "low")
    if not ok:
        return data,None
    resized = cv2.resize(gray.astype(np.float32),(48,28),interpolation=cv2.INTER_AREA)
    return data,((x,y,w,h),resized)


class Tracker:
    """Keep small normalized patches for one frame, never cache raw frames."""

    def __init__(self, fps):
        self.fps = float(fps)
        if not math.isfinite(self.fps) or self.fps <= 0:
            raise ValueError("fps must be positive")
        self._previous = {}
        self._rows = []
        self._shot = 0

    def push(self, frame, rgb, boxes=None, *, controls=None, cut=False, visibility=None):
        if not isinstance(rgb,np.ndarray) or rgb.dtype != np.uint8 or rgb.ndim != 3 or rgb.shape[2] != 3:
            raise ValueError("expected uint8 RGB image")
        frame = int(frame)
        if frame < 1:
            raise ValueError("frame starts at 1")
        if cut or not self._rows or self._rows[-1][1]["frame"] != frame-1:
            self._previous.clear()
            self._shot += 1
        bits = {}
        for key in ("eye_l","eye_r","mouth"):
            data,patch = _sample(rgb,boxes or {},key,controls or {},visibility)
            if patch is not None:
                data["change"] = _change(self._previous.get(key),patch)
            self._previous[key] = patch
            bits[key] = data
        mouth = bits.pop("mouth")
        changes = [a["change"] for a in bits.values() if a["change"] is not None]
        warnings = []
        if all(a["status"] == "missing" for a in [mouth,*bits.values()]):
            warnings.append("没有可用眼唇框，跳过局部分析。")
        thumb = rgb[::max(1,rgb.shape[0]//32),::max(1,rgb.shape[1]//32)]
        row = dict(frame=frame,eyes=bits,mouth=mouth,mouth_change=mouth["change"],
                   transition=bool(thumb.mean()<13 or thumb.mean()>247),
                   eye_change=round(sum(changes)/len(changes),5) if changes else None,
                   warnings=warnings)
        self._rows.append((self._shot,row))
        return row

    def finish(self):
        n = len(self._rows)
        coverage = {}
        findings,warnings = [],[]
        peaks = {}
        for area,label,change in (("eyes","眼部","eye_change"),("mouth","唇部","mouth_change")):
            count = sum((any(d["usable"] for d in row["eyes"].values()) if area == "eyes"
                         else row["mouth"]["usable"]) for _,row in self._rows)
            coverage[area] = count
            if not count:
                warnings.append(f"{label}没有可辨样本，核对近景局部框、转头遮挡或闭眼时段，不据此判断表演。")
            valid = [(r[change],r["frame"]) for _,r in self._rows if r[change] is not None]
            if valid:
                score,frame = max(valid)
                if score > .001:
                    peaks[area] = dict(frame=frame,change=score)
        shots = {}
        for shot,row in self._rows:
            shots.setdefault(shot,[]).append(row)
        for rows in shots.values():
            findings.extend(self._shot_findings(rows))
        return dict(summary=f"实帧 {n} 张，至少一眼有虹膜色块候选 {coverage['eyes']} 张，"
                            f"可辨唇线 {coverage['mouth']} 张。局部变化已补偿小幅平移与整体亮度，仍可能受转头和遮挡影响。",
                    coverage=coverage,frames=n,peaks=peaks,findings=findings[:16],warnings=warnings)

    def _shot_findings(self, rows):
        # Short single-frame flashes and natural blinks should not trigger
        # sustained-loss alerts. Compare sharpness only within the same shot.
        minimum = max(3,math.ceil(.16*self.fps))
        reported = set()
        results = []
        def report(seq,area,title,evidence,suggestion,guide,confidence="medium"):
            if title in reported or len(seq)<minimum:
                return
            reported.add(title)
            results.append(dict(frame=seq[len(seq)//2],area=area,title=title,
                                evidence=f"第 {seq[0]}–{seq[-1]} 帧，"+evidence,
                                suggestion=suggestion,guide=guide,confidence=confidence))

        def runs(items):
            group = []
            for row,eligible in zip(rows,items):
                if eligible:
                    group.append(row["frame"])
                elif group:
                    yield group
                    group = []
            if group:
                yield group

        for side,side_name in (("eye_l","左眼"),("eye_r","右眼")):
            patches = [r["eyes"][side] for r in rows]
            for seq in runs(p["occlusion"] == "hair" and p["box_px"][0] >= 35 for p in patches):
                report(seq,"eyes","发束掠过虹膜投影",f"{side_name}投影中避开发束的采样点不足三成，暂不读眼神光。",
                       "若靠发束揭眼，保留前段遮挡。把视线锁定和运镜减速放在近眼露出后，再接嘴角变化。","hair_wipe","medium")
            good = [p for p in patches if p["usable"] and p["box_px"][0] >= 32]
            if len(good) < minimum:
                continue
            scale = float(np.median([p["box_px"][0] for p in good]))
            ref = float(np.median([p["sharpness"] for p in good]))
            similar = [p["usable"] and .78*scale <= p["box_px"][0] <= 1.28*scale for p in patches]
            for seq in runs(ok and p["sharpness"] < ref*.48 for ok,p in zip(similar,patches)):
                report(seq,"eyes","眼部边缘变软",f"{side_name}在相近景别下边缘清晰度不足镜内中值 {ref:.3f} 的一半。",
                       "先逐帧区分甩镜拖影和焦点漂移。若正值对视，让焦点在视线停住前落到近眼，比较前后各 3 帧。","eye_reveal")
            if sum(bool(p["glint_candidates"]) for p in good) >= minimum:
                for seq in runs(ok and p["glint_candidates"]==0 for ok,p in zip(similar,patches)):
                    report(seq,"eyes","眼内亮点候选减少",f"{side_name}仍有彩色纹理，未分出此前可辨的局部亮点。",
                           "检查原尺寸近眼。若要观众读到对视，再小幅偏转主反光，保留刻意失光和眼睑阴影。","tears","low")
            # A narrow projected side eye or a deliberate closure is not a blockage.
            if len(good) >= max(minimum,len(rows)*.25):
                for seq in runs(not p["occlusion"] and p["status"] in ("uncertain","flat") and p["box_px"][0] >= scale*.8
                                and p["box_px"][1] >= scale*.35 for p in patches):
                    if len(seq) >= math.ceil(.36*self.fps):
                        report(seq,"eyes","眼部细节暂时不可辨",f"{side_name}同镜有可辨参照，此处虹膜色块不足，闭眼、遮挡和投影偏差均有可能。",
                               "先排除眨眼和刻意侧脸，再检查刘海、手和眼框重叠。若是揭眼镜头，把停顿移到遮挡离开后。","hair_wipe","low")

        for area,label in (("eyes","双眼"),("mouth","唇部")):
            for status,description,trial in (
                ("dark","均值低于 36/255","检查脸部补光与遮挡，优先局部补光，保留背景暗部。"),
                ("bright","均值高于 246/255 且对比小于 20","先降低脸部高光或柔晕，再看线条是否回来。"),
                ("clipped","投影框超过 18% 落到画外","若要读清表演，先检查画幅和投影匹配，再调整机位留量。")):
                if status=="clipped" and area=="mouth" and all(r["mouth"]["status"]=="clipped" for r in rows):
                    # Sustained eye-only inserts need not show the lips.
                    continue
                def affected(r):
                    if r["transition"]:
                        return False
                    return all(p["status"]==status for p in r["eyes"].values()) if area=="eyes" else r["mouth"]["status"]==status
                for seq in runs(map(affected,rows)):
                    report(seq,area,label+"可读性受限",label+description+"。",trial,
                           "eye_reveal" if area=="eyes" else "confession")
        good_lip = [r["mouth"] for r in rows if r["mouth"]["usable"]]
        if len(good_lip) >= minimum:
            for seq in runs(r["mouth"]["status"]=="flat" and r["mouth"]["box_px"][0]>=30 for r in rows):
                report(seq,"mouth","唇部反差明显减弱","唇区亮度第 3 到 97 百分位之差小于 8/255。",
                       "先检查唇线是否被柔光、景深或手挡住。保留对白开合，比较减弱柔光前后的原尺寸局部。","confession","low")
        return results
