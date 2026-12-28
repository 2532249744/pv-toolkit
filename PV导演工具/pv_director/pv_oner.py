"""One uninterrupted, editable camera pass over the existing source frames."""
from copy import deepcopy
import json
import os
from pathlib import Path
import re

from . import plan as film
from .plan import read, require, local, HOME

GUIDE = HOME / 'guides' / '长镜头.json'
STYLES = {'intimate': '凝视、回避、再对视', 'journey': '侧跟、收步、回身、近眼', 'world': '场景、人物、反应'}

# Phase, yaw, pitch, lens (mm), minimum width and height in character heights.
# Repeated values delimit held intervals for a smooth spline.
# The subject can still move. A hold stops the operator, not the performance.
_PATHS = {
    'intimate': [
        (0, 22, 0, 72, .48, .56), (12/56, 22, 0, 72, .48, .56),
        (18/56, 22, 0, 72, .28, .315), (1, 22, 0, 72, .28, .315)],
    'world': [
        (0,-34,5,42,1.85,1.55), (4/41,-13,0,42,1.38,1.16),
        (8/41,6,-4,42,1.04,1.00), (13/41,11,-3,42,.78,.76),
        (17/41,11,-3,42,.78,.76), (21/41,12,-3,42,.93,.94),
        (26/41,16,-2,42,1.15,1.10), (30/41,16,-2,42,1.15,1.10),
        (33/41,15,-2,42,.85,.895), (37/41,13,-1,42,.39,.41),
        (1,13,-1,42,.39,.41)],
}


def register(sub):
    p = sub.add_parser('oner', help='按原时长提出一镜到底路径，指定 --out 另存新演出计划', allow_abbrev=False)
    p.add_argument('plan', type=Path, help='已有演出计划 JSON，不接受烘焙后的时间线')
    p.add_argument('--style', choices=list(STYLES), default='intimate',
                   help='intimate 眼神交流，journey 侧跟回身，world 场景揭示')
    p.add_argument('--out', type=Path, help='全新演出计划 JSON。省略时只返回提案和分段预演表。')


def _frame(n, phase):
    # Beat zero is F1, not F0. Exact-second marks remain frame-exact at native fps.
    return 1 + min(n-1, round(phase*n))


def _journey_timing(live):
    """Time the side hold from complete source segments, never guessed foot contacts."""
    n, fps, segments = live['frames'], live['fps'], live['segments']
    guide = [0,4,8,14,27,31,34,36]
    default = [_frame(n,t/36) for t in guide]
    timing = dict(mode='template', guide_seconds=guide, template_frames=default,
                  actual_frames=default, anchor=None)

    def fallback(why):
        timing['reason'] = why+'，保留手册比例。请核对收近时机，不改动作。'
        return timing

    events = []
    for i, seg in enumerate(segments):
        kind = seg.get('kind')
        if kind not in ('stop','turn','turn_in_place'):
            continue
        if not seg.get('complete', False):
            return fallback('急停或转身素材不完整')
        events.append((i,kind))
    if not events:
        return fallback('未识别到完整急停或折返片段')
    index, kind = events[-1]
    event, tail = segments[index], segments[index+1:]
    anchor = dict(kind=kind, clip=event['clip'], start=event['start'], end=event['end'],
                  next_clip=tail[0]['clip'] if tail else None, next_start=tail[0]['start'] if tail else None)
    timing['candidate'] = anchor
    if any(s.get('kind')=='run' for s in tail):
        return fallback('关键动作后仍有高速跑动，不能确定停稳时刻')
    if any(s.get('kind') not in ('idle','stop') for s in tail):
        return fallback('关键动作后仍有位移或转向')
    onset = segments[events[0][0]]['start']
    # Finish the approach before deceleration. Allow the last event, including
    # its overlap into the following clip, to read before changing composition.
    side = min(default[3], onset-round(.22*fps))
    release = event['end']+round(.30*fps)
    if side-1 < round(1.15*fps) or n-release < round(1.75*fps):
        return fallback('关键动作前后没有足够时间完成侧跟、停顿和收近')
    arrival = n-round(min(2*fps,max(.45*fps,(n-release)*.22)))
    frames = [1,1+round((side-1)*4/14),1+round((side-1)*8/14),side,
              release,release+round((arrival-release)*4/7),arrival,n]
    if any(b-a<2 for a,b in zip(frames,frames[1:])):
        return fallback('镜头关键帧过密')
    timing.pop('candidate')
    timing.update(mode='segment', anchor=anchor, actual_frames=frames,
                  reason=f"按原片段 {event['clip']}（F{event['start']}–{event['end']}）留出反应时间。"
                         f"侧跟保持 F{side}–{release}，收近从手册比例的 F{default[4]} 调至 F{release}，"
                         f"F{arrival} 后停住。依据是动作区间，脚底接触仍需看片。")
    return timing


def _camera(style, live, multicam, notes, timing=None):
    n, size = live['frames'], live['size']
    aspect = size[0]/size[1]
    if style == 'journey':
        # A rapid change in actor heading must not slingshot the camera around the actor.
        turns = sum(s.get('reverse', False) and s.get('complete', False) for s in live['segments'])
        end = (134,155) if turns%2 else (46,25)
        if not turns%2:
            notes.append('未确认完整折返，末段从同侧绕回原朝向。请按实际转向修正收尾方位。')
        # Preserve the guide's 48 mm/16:9 framing. Reduce wide travel for short clips.
        scale = max(.58, aspect/(16/9))
        timing = timing or _journey_timing(live)
        frames = timing['actual_frames']
        # A shorter approach needs a smaller arc and a shorter initial dolly.
        approach = (frames[3]-1)/14 if timing['anchor'] else n/36
        speed = min(1.,max(.2,approach/live['fps']))
        arc = min(1.,max(.3,(frames[3]-1)/live['fps']/3.6)) if timing['anchor'] else 1.
        guide = [
            (90-40*arc,3.6+7.4*speed),(90-24*arc,3.6+3.9*speed),(90,3.6+.8*speed),
            (90,3.6),(90,3.6),(end[0],2),(end[1],.92),(end[1],.92)]
        entry=live['shots'][0].get('camera',{})
        raw=entry.get('azimuth')
        if isinstance(raw,list) and raw:raw=raw[0][1]
        # Follow an explicit world-side established in the original staging.
        mirrored=(entry.get('space')=='world' and 'position' not in entry and
                  isinstance(raw,(int,float)) and 195<raw%360<345)
        if mirrored:
            notes.append('首镜已明确从世界负 X 侧拍摄，沿用原侧向，避免跑动方向反转。')
        rows = [((f-1)/n,-yaw if mirrored else yaw,0,48,scale*distance*36/48,0)
                for f,(yaw,distance) in zip(frames,guide)]
    else:
        rows = _PATHS[style]
    def phase(x):
        return round((_frame(n,x)-1)/(n-1), 9)
    keys = [phase(row[0]) for row in rows]
    require(len(set(keys)) == len(keys), '源时间太短，无法保留独立的缓停和再出发关键帧。')
    follow = 'head'
    if style == 'journey':
        follow = [[0, 'body'], [keys[4], 'body'], [keys[6], 'eyes'], [1, 'eyes']]
    if style == 'world':
        follow = [[0, 'body'], [phase(8/41), 'head'], [1, 'head']]
        notes.append('采用相对人物身高的 42 mm 路径和双眼跟焦。遮挡和背景移焦需按当前布景实测，未套用示例绝对坐标。')
    cam = dict(mode='path', space='world', view='front' if style=='intimate' else 'half',
               follow=follow, focus='eyes', lag=0 if style=='journey' else .065)
    if multicam:
        cam['multicam'] = True
    for i, name in enumerate(('azimuth','elevation','lens'), 1):
        cam[name] = [[t,row[i]] for t,row in zip(keys,rows)]
    cam['distance'] = [[t,round(max(width,height*aspect)*lens/36,6)]
                       for t,(_,_,_,lens,width,height) in zip(keys,rows)]
    holds = [[_frame(n,a[0]),_frame(n,b[0])] for a,b in zip(rows,rows[1:]) if a[1:]==b[1:]]
    return cam, holds


def _rehearsal(spec, n, fps, segments):
    rows = deepcopy(spec['beats'])
    length = spec['duration']
    require(rows and length > 0 and rows[0]['at'] == 0 and rows[-1]['at'] <= length
            and all(a['at'] < b['at'] for a,b in zip(rows,rows[1:])), '长镜头手册的节拍时间无效')
    for row in rows:
        row['start'] = _frame(n,row['at']/length)
    for i,row in enumerate(rows):
        start = row['start']
        end = rows[i+1]['start']-1 if i+1 < len(rows) else n
        require(start<=end, '原计划太短，手册中的多个节拍落到了同一帧。')
        clips = [s['clip'] for s in segments if s['start']<=end and s['end']>=start]
        row.update(end=end, seconds=round((start-1)/fps,4), clips=list(dict.fromkeys(clips)))
    return rows


def _protect(doc, live):
    shots = doc['shots']
    expected = 1
    for shot in shots:
        require(type(shot['start']) is int and type(shot['end']) is int and
                shot['start']==expected and shot['end']>=expected, '原分镜帧号不连续，请先检查源计划。')
        expected = shot['end'] + 1
    if len(shots)>1:
        require(not doc.get('post',{}).get('shots'), '原计划有分镜调色，合并会丢失对应关系。')
        require(not doc.get('assembly',{}).get('clips'), '原剪辑指定了镜头片段，合并会破坏剪辑引用。')
        require(not doc.get('soundtrack',{}).get('lock'), '配乐锁定了原镜头序号，不能移除切点。')



def _prepare(doc, parent, dest, style, result):
    live = film.compile_plan(doc)
    n, fps = live['frames'], live['fps']
    require(n>1, '至少需要两帧。')
    spec = read(GUIDE)[style]
    shots = doc['shots']
    multi = any(s.get('camera',{}).get('multicam') or s.get('camera',{}).get('mode')=='multicam'
                for s in shots)
    result.update(frames=n, fps=fps, seconds=round(n/fps,4), template_seconds=spec['duration'],
                  original=[dict(name=s['name'],start=s['start'],end=s['end']) for s in live['shots']],
                  replaced_cuts=[s['start'] for s in live['shots'][1:]])
    result['beats'] = _rehearsal(spec,n,fps,live['segments'])
    notes = result['warnings']
    timing = _journey_timing(live) if style=='journey' else None
    if timing:
        result.update(anchor=timing['anchor'], timing=timing)
        result['rehearsal'] += '分段表按手册比例列出，实际运镜关键帧见 timing.actual_frames，模板帧见 timing.template_frames。'
        notes.append(timing['reason'])
    cam, result['holds'] = _camera(style,live,multi,notes,timing)
    result['camera'] = cam
    if style=='intimate':
        notes.append('采用定焦、一次缓推和双眼跟焦。未假设有捏袖动作，手部移焦留给看片确认。')
    if n/fps < spec['duration']*.6:
        notes.append('比示例短得多，已按原帧数压缩机位节奏。请检查推近速度，动作没有拉长。')
    if style=='journey':
        if live['root_mode']!='travel':
            notes.append('原计划保持原地模式，侧跟不会产生角色的场景位移。')
        for tag,label in [('run','奔跑'),('stop','收步'),('turn','回身')]:
            if not any((s.get('kind') or '').split('_')[0]==tag for s in live['segments']):
                result['pending'].append(label)
        if result['pending']:
            notes.append('动作排程中缺少这些标记，需看片核实，未添加动作。')
    if style=='world':
        notes.append('请核对远景背景边界、前景与主体遮挡。')
    if doc.get('soundtrack'):
        notes.append('原音频设置保留。去掉切点后，按镜头触发的自动卡点或音效可能改变。')
    _protect(doc,live)
    new = deepcopy(doc)
    name = shots[0]['name'] if len(shots)==1 else '01 · '+STYLES[style]
    new['shots'] = [dict(name=name,start=1,end=n,view=cam['view'],push=1.,orbit=0.,camera=cam)]
    # Keep relative audio paths bound to the original plan.
    if parent != dest and new.get('soundtrack'):
        opts = new['soundtrack']
        for item in [opts.get('music', {})] + opts.get('effects', []):
            if item.get('file') and not Path(item['file']).is_absolute():
                item['file'] = os.path.relpath(parent / item['file'], dest)
    checked = film.compile_plan(new)
    require(checked['segments']==live['segments'] and checked['frames']==n, '重排后动作时间有变，已停止写入。')
    before = live.get('performance_report',{}).get('blinks',[])
    after = checked.get('performance_report',{}).get('blinks',[])
    if before!=after:
        result['automatic_blinks'] = dict(before=before,after=after)
        notes.append('原手调表情不变。移除切点改变了自动眨眼避让时机，请复核回看和对白。')
    return new


def run(a):
    source = local(a.plan)
    require(source.is_file() and source.suffix.lower()=='.json', '请选择演出计划 JSON。')
    require(a.style in STYLES, '未知长镜头类型')
    out = local(a.out,False) if a.out else None
    if out:
        require(out.suffix.lower()=='.json' and out.parent.is_dir() and not os.path.lexists(out)
                and not os.path.lexists(a.out) and not out.is_relative_to(GUIDE.parent),
                '请指定已有文件夹内的全新 JSON 文件，原计划和已有文件不会覆盖。')
    result = dict(ok=False,style=a.style,title=STYLES[a.style],source=str(source),out=None,
                  rendered=False,beats=[],pending=[],warnings=[],guide=str(GUIDE),
                  scope='只替换整段 shots 及其机位、切点、震动和焦点。保留动作、手调表情、原时长与画幅。',
                  rehearsal='at、actor、camera 是手册示例，非动作识别结果。seconds 和 start/end 已映射到源计划。已有动作见 clips，实际机位见顶层 camera。',
                  check='缓停区间只停相对运镜，人物跟随和双眼对焦仍在工作。新计划需另建工程复核构图、遮挡和运动速度。')
    try:
        doc = read(source)
        require(isinstance(doc,dict) and doc.get('format')==film.FORMAT and not set(doc)-film.KEYS,
                '仅接受可编辑的 pv-film-1 演出计划，请用 schema 核对字段。')
        new = _prepare(doc,source.parent,out.parent if out else source.parent,a.style,result)
    except (OSError,KeyError,IndexError,AttributeError,ValueError,TypeError,RuntimeError,OverflowError) as exc:
        result.update(reason=str(exc) or type(exc).__name__,status='只读提案，未写入新计划')
        return result
    if out:
        payload = json.dumps(new,ensure_ascii=False,indent=2,allow_nan=False)
        with out.open('x',encoding='utf-8') as stream:
            stream.write(payload+'\n')
        result['out'] = str(out)
    result.update(ok=True,status='已另存新计划' if out else '只读提案，可用 --out 另存计划')
    return result
