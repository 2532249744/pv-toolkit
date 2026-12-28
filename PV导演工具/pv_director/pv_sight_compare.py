"""Pair measurements from two edits, without treating visibility as artistic merit."""
import math
from statistics import median


def _num(n):
    return isinstance(n,(int,float)) and not isinstance(n,bool) and math.isfinite(n)


def _check(data):
    if not isinstance(data,dict) or data.get("format") != "pv-sight/1":
        return "需要同版本的画面复盘报告。"
    rows = data.get("rows")
    if data.get("step") != 1 or not isinstance(rows,list) or len(rows)<2:
        return "至少需要两张连续逐帧样本，间隔取样不能核对切点。"
    if not _num(data.get("fps")) or data["fps"] <= 0:
        return "帧率缺失或无效。"
    if any(not isinstance(data.get(k),int) for k in ("source_start","first","last","count")):
        return "缺少源片起点、帧范围或帧数。"
    if len(rows)!=data["count"] or len(rows)!=data["last"]-data["first"]+1:
        return "帧数或帧范围不匹配。"
    if any("时间戳" in str(w) or "未提供序列帧率" in str(w) for w in data.get("warnings",[])):
        return "报告记录了时间戳偏移或缺少原帧率，请先校准源片。"
    for f,r in enumerate(rows,data["first"]):
        if not isinstance(r,dict) or r.get("frame")!=f:
            return "逐帧数据存在断点或帧序错位。"
        sec = r.get("seconds")
        if not _num(sec) or abs(sec-(f-data["source_start"])/data["fps"]) > .00011:
            return f"第 {f} 帧时间戳和源片编号错位。"
    for k in ("size","analysis_size"):
        size = data.get(k)
        if not isinstance(size,(list,tuple)) or len(size)!=2 or not all(_num(x) and x>0 for x in size):
            return "画面尺寸缺失。"
    for k in ("marks","cuts"):
        if not isinstance(data.get(k),list) or any(not isinstance(i,int) for i in data[k]):
            return "缺少切点或镜头边界清单。"
    return ""


def _motion(r):
    return r.get("motion") or {}


def _alignment(a,b):
    for data in (a,b):
        error = _check(data)
        if error:
            return error
    if abs(a["fps"]-b["fps"]) > .0001:
        return "帧率不同，请使用相同交付帧率。"
    if any(a[k]!=b[k] for k in ("first","last","source_start","count")):
        return "源片起点或区间不同，请逐帧对齐后重测。"
    if any(a[k]!=b[k] for k in ("size","analysis_size")):
        return "原图或分析分辨率不同，请按同一画幅与尺寸复测。"
    for key,label in (("marks","镜头边界"),("cuts","候选切点")):
        changed = sorted(set(a[key])^set(b[key]))
        if changed:
            return f"{label}不一致，首处差异在第 {changed[0]} 帧。请按相同剪点重新导出，或只对比同镜连续区间。"
    for x,y in zip(a["rows"],b["rows"]):
        f = x["frame"]
        if abs(x["seconds"]-y["seconds"]) > .00011:
            return f"第 {f} 帧时间轴有偏移。"
        if bool(_motion(x).get("cut"))!=bool(_motion(y).get("cut")):
            return f"第 {f} 帧切点不一致，请检查变速、插帧和时间偏移。"
        p,q = x.get("camera") or {},y.get("camera") or {}
        if p and q and any(p.get(k)!=q.get(k) for k in ("name","type")):
            return f"第 {f} 帧机位标识或投影类型不同，请核对同名机位。"
    return ""


def _parts(row):
    return row.get("face") or {}


def _readable(a,b):
    """Compare the same eye, selected by baseline width. Never choose by outcome."""
    eyes,lips = [],[]
    if a.get("mapping") != b.get("mapping") or a.get("mapping") not in ("project","manual"):
        return eyes,lips
    for x,y in zip(a["rows"],b["rows"]):
        fx,fy = _parts(x),_parts(y)
        if fx.get("transition") or fy.get("transition"):
            continue
        def valid(u,v):
            return all(isinstance(z,dict) and z.get("status") not in (None,"missing") and
                       isinstance(z.get("usable"),bool) for z in (u,v))
        m,n = fx.get("mouth"),fy.get("mouth")
        if valid(m,n):
            lips.append((x["frame"],m,n))
        choices = []
        for side in ("eye_l","eye_r"):
            u,v = (face.get("eyes",{}).get(side) for face in (fx,fy))
            if valid(u,v) and u.get("box_px") and _num(u["box_px"][0]):
                choices.append((u["box_px"][0],u,v))
        if choices:
            _,u,v = max(choices,key=lambda c:c[0])
            if not any(z.get("blink_protected") or z.get("status")=="blink" for z in (u,v)):
                eyes.append((x["frame"],u,v))
    return eyes,lips


def _visible(records,label,rule,test):
    if not records:
        return None
    left = sum(u["usable"] for _,u,v in records)
    right = sum(v["usable"] for _,u,v in records)
    first = next((f for f,u,v in records if u["usable"]!=v["usable"]),None)
    text = f"{rule}，共 {len(records)} 对，{left} → {right} 帧可辨。"
    if first is not None:
        text += f"首处可读状态变化在第 {first} 帧。"
    return dict(title=label,evidence=text,test=test)


def _motion_pair(x,y,key,metric):
    u,v = _motion(x).get(key),_motion(y).get(key)
    if not u or not v or u.get("source")!=v.get("source") or u.get("source")=="periphery":
        return None
    if not all(z.get("confidence") in ("medium","high") and _num(z.get(metric)) for z in (u,v)):
        return None
    return u[metric],v[metric]


def _motion_line(pairs,key,metric,label,test):
    aligned = [(x["frame"],p) for x,y in pairs if (p:=_motion_pair(x,y,key,metric)) is not None]
    if len(aligned)<3:
        return None
    left,right = zip(*(p for _,p in aligned))
    text = f"{len(aligned)} 对帧间位移，速度中位数 {median(left):.2%} → {median(right):.2%} 画幅对角线/秒。"
    f,(u,v) = max(aligned,key=lambda item:abs(item[1][1]-item[1][0]))
    if abs(u-v) >= .001:
        text += f"差值最大在第 {f} 帧。"
    return dict(title=label,evidence=text,test=test)


def _camera_line(within,pairs,fps):
    # Use true project directions when available. A stationary background may
    # otherwise provide no image tracks, e.g. on a plain dark stage.
    source = {x["frame"]:(x,y) for x,y in pairs}
    def rate(start,end):
        p,q = [(r.get("camera") or {}).get("forward") for r in (start,end)]
        if not p or not q or len(p)!=3 or len(q)!=3 or not all(_num(z) for v in (p,q) for z in v):
            return None
        norm = math.hypot(*p)*math.hypot(*q)
        if norm<1e-8:
            return None
        dot = sum(i*j for i,j in zip(p,q))/norm
        return math.degrees(math.acos(max(-1.,min(1.,dot))))*fps
    angular = []
    for x,y in within:
        f = x["frame"]
        prev = source[f-1]
        u,v = rate(prev[0],x),rate(prev[1],y)
        if _num(u) and _num(v):
            angular.append((u,v))
    if len(angular)<3:
        return None
    a,b = zip(*angular)
    return dict(title="工程机位转向",
                evidence=f"剔除切点后有 {len(angular)} 对，朝向角速度中位数 {median(a):.2f}°/秒 → {median(b):.2f}°/秒。",
                test="对照转头、瞳孔落点与镜头减速。角速度来自工程机位，不包含平移、滚转、变焦或后期裁切。")


def _opening(pairs,eyes,lips,fps,boundaries):
    n = min(len(pairs),max(1,math.ceil(fps)))
    sample = pairs[:n]
    start,end = sample[0][0]["frame"],sample[-1][0]["frame"]
    text = f"第 {start}–{end} 帧。"
    for label,region in (("近眼",eyes),("唇线",lips)):
        selected = [r for r in region if r[0]<=end]
        if not selected:
            continue
        def first(i):
            return next((f"第 {r[0]} 帧" for r in selected if r[i]["usable"]),"未检出")
        text += f"{label}首次可辨为{first(1)} → {first(2)}。"
    differences = [(x,y) for x,y in sample[1:] if x["frame"] not in boundaries and all(not _motion(r).get("cut") and
                   _num(_motion(r).get("change")) for r in (x,y))]
    if differences:
        vals = [median(_motion(pair[i])["change"] for pair in differences) for i in (0,1)]
        text += f"全幅帧间灰度差中位数 {vals[0]:.2%} → {vals[1]:.2%}，亮度变化也会影响该值。"
    return dict(title="所选段首秒" if n>=fps else "所选段开头不足一秒",evidence=text,
                test="按正常速度并排看第一眼落点。若以发束、背影或手势引入，核对揭眼时间是否服务转折，无需抢先露脸。")


def _compare(current,baseline):
    problem = _alignment(baseline,current)
    if problem:
        return dict(summary="两版无法逐帧比较。",rows=[],warnings=[problem])
    a,b = baseline,current
    pairs = list(zip(a["rows"],b["rows"]))
    boundaries = set(a["marks"]) | set(a["cuts"])
    within = [(x,y) for x,y in pairs[1:] if x["frame"] not in boundaries
              and not _motion(x).get("cut") and not _motion(y).get("cut")]
    eyes,lips = _readable(a,b)
    warnings = ["时间和切点一致仍需人工核对同源画面，尤其是片头偏移、变速和二次裁切。画面位移不能单独证明相机或骨骼运动。"]
    if a.get("mapping")=="manual" or b.get("mapping")=="manual":
        warnings.append("手选框须逐帧跟住同一角色和部位，避免把框内背景变化算作表演。")
    if not eyes or not lips:
        warnings.append("仅比较定位方式一致且双方都有对应区域的帧。缺框、保护性眨眼或转场会减少样本。")
    results = [
        _opening(pairs,eyes,lips,a["fps"],boundaries),
        _visible(eyes,"近眼色块可读","按旧版较宽眼框近似近眼，逐帧比较同一侧，排除已标注眨眼",
                 "并排看近眼与发束，再看眼内亮点是否保留。无法识别的灰色虹膜或压暗眼神需看原图。"),
        _visible(lips,"唇线可读","按相同源帧检查唇部暗线，保留出框样本",
                 "先核对近景与眼部插镜的意图。对白保留口型和重音，闭嘴也可有清楚唇线。"),
        _motion_line(within,"background","speed","背景位移与运镜",
                     "核对背景速度峰值是否与甩镜或回眸一致。背景无纹理、视差或动景都可干扰机位判断。"),
        _motion_line(within,"subject","speed","人物区域位移",
                     "跟看面部、手和轮廓是否读得清，比较角色停住时镜头是否仍在抢动。"),
        _motion_line(within,"subject","residual_speed","补偿背景运动后的人物位移",
                     "只在背景跟踪稳定时参考。核对动作重音是否仍落在原帧，别把视差当成身体加速。"),
        _camera_line(within,pairs,a["fps"])
    ]
    if results[3] is None or results[4] is None:
        warnings.append("部分运动缺少至少三对同来源、可追踪的连续样本，已省略对应比较。")
    return dict(summary=f"旧版 → 本版，源帧 {a['first']}–{a['last']}，{a['fps']:g} fps。"
                        "可辨帧数和运动量说明画面变化，不能预测观众偏好。",
                rows=[r for r in results if r],warnings=warnings)


def compare(current,baseline):
    """Accept JSON report dictionaries. Never compare sparse or mismatched clips."""
    try:
        return _compare(current,baseline)
    except (KeyError,ValueError,TypeError,IndexError,AttributeError,OverflowError):
        return dict(summary="两版无法逐帧比较。",rows=[],warnings=["报告字段缺失或类型异常，请用同版本重新复盘。"])
