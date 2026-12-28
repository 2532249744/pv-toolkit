"""Frame-local performance guidance. No editor, renderer or scene access."""
from copy import deepcopy
from functools import lru_cache
from pathlib import Path

from . import pv_camera, pv_face_trace
from .plan import read, require

_CARD_FILE = Path(__file__).resolve().parents[1] / 'guides' / 'cards.json'
_FOCUS = {'eyes': '眼神', 'mouth': '口型', 'body': '动作', 'camera': '镜头'}
_CORNERS = ('01 嘴角', 'corner_L', 'corner_R')
_CLOSE = ('near', 'limit', 'clipped')


def _stamp(path):
    stat = path.stat()
    return stat.st_mtime_ns, stat.st_size


@lru_cache(maxsize=2)
def _catalog(path, stamp):
    data = read(path)
    ids = {s['id'] for s in data['sources']}
    require(all(set(c['sources']) <= ids for c in data['cards']), '指导卡的来源编号不完整')
    return data['cards']


def cards():
    """Return detached editorial cards, including the original source IDs."""
    return deepcopy(_catalog(_CARD_FILE, _stamp(_CARD_FILE)))


def _select(intent):
    if intent is None or intent in ('', '未指定'):
        return None
    require(isinstance(intent, str), '请用指导卡 ID 或中文意图')
    for row in _catalog(_CARD_FILE, _stamp(_CARD_FILE)):
        if intent.strip() in (row['id'], row['intent']):
            return row
    raise ValueError('未知表演意图，请先查看指导卡列表')


def _segments(doc, base, last, warnings):
    rows = doc.get('segments', [])
    if not rows:
        warnings.append('没有动作排程，无法定位支撑、减速或接点。')
    elif not any(s.get('end') == last for s in rows):
        warnings.append('已标记的动作未覆盖结尾，请核对排程。')
    return rows


def _shot(doc, frame):
    shots = doc.get('shots')
    require(isinstance(shots, list) and shots, '需要连续 PV 的 shots 分镜')
    previous = 0
    for i, shot in enumerate(shots):
        require(isinstance(shot, dict) and type(shot.get('start')) is int and
                type(shot.get('end')) is int and shot['start'] == previous + 1 and
                shot['end'] >= shot['start'], '镜头须从第 1 帧连续排列，并含结束帧')
        previous = shot['end']
        if shot['start'] <= frame <= previous:
            index = i
    require(1 <= frame <= previous, f'请选择 1 至 {previous} 之间的整数源帧')
    pv_camera.validate(doc)
    shot = shots[index]
    q = shot.get('camera', {})
    mode = q.get('mode', 'world') if 'camera' in shot else 'classic'
    view = q.get('view')
    if view is None:
        if mode == 'classic' or (mode == 'multicam' and set(q) <= {'mode', 'multicam'}):
            view = shot.get('view')
        elif mode == 'action':
            view = '按动作求解'
        else:
            view = 'half' if mode in ('zoom', 'rack', 'angle:half') else 'full'
    return dict(index=index+1, name=str(shot.get('name', '')), start=shot['start'],
                end=shot['end'], mode=mode, view=view,
                cut_in=index > 0 and frame == shot['start'],
                cut_out=index+1 < len(shots) and frame == shot['end'])


def _motion(doc, rows, frame, card_id, warnings):
    current = [r for r in rows if r['start'] <= frame <= r['end']]
    clips = [r['clip'] for r in current]
    root = doc.get('root_mode')
    motion = {'travel': '保留行进', 'in_place': '原地运动'}.get(root, '根运动未注明')
    names = ' + '.join(clips) or '当前动作待核对'
    detail = names + '，' + motion
    if root == 'travel':
        detail += '，' + ('已启用' if doc.get('inertia') else '未启用') + '接点惯性'
    if len(current) > 1:
        detail += '，处在动作混合段'
    elif current and current[0]['start'] == frame and frame > 1:
        detail += '，新动作段开始'
    running = any(r.get('kind')=='run' for r in current)
    brake = card_id == 'brake_hold_tears'
    # Test the selected sequence, not availability in the library. A cut or
    # the end of a run cycle does not by itself provide a braking action.
    missing = []
    no_stop = False
    if brake or running:
        runs = [i for i, r in enumerate(rows) if r.get('kind')=='run']
        if brake and not runs:
            missing.append('奔跑')
        at = [i for i in runs if rows[i]['start'] <= frame]
        start = at[-1] if at else (runs[0] if runs else 0)
        # A later run must not lend its stopping clip to an earlier run.
        j=start
        while j < len(rows) and rows[j].get('kind')=='run':
            j+=1
        no_stop=not (j<len(rows) and rows[j].get('kind')=='stop')
        if not no_stop and brake:
            detail+=f"，相邻制动候选 {rows[j]['clip']} F{rows[j]['start']}，需看承重"

        if no_stop and brake:
            missing.append('急停')
        if missing:
            warnings.append('所选意图需要' + '、'.join(missing) + '，排程未确认对应原片段。保留缺口，不用切镜、定格或待机代替。')
        elif no_stop:
            # A plain run is complete unless an actual stop has been requested.
            detail += '，后续未排跑步急停'
    return current, detail, running, missing, no_stop


def _fmt(values, name):
    v = values.get(name)
    return '未读到' if v is None else f'{v:.4f}'.rstrip('0').rstrip('.')


def _readouts(report):
    values = report['values']
    def pair(key):
        return ' / '.join(_fmt(values, key+'_'+s) for s in 'LR')
    return {
        'eyes': f"双眼水平 {_fmt(values, 'yaw')}、垂直 {_fmt(values, 'pitch')}，闭眼左 / 右 {pair('blink')}",
        'mouth': f"张口 {_fmt(values, 'mouth_open')}，自由嘴角左 / 右 {pair('corner')}",
    }


def _panel(report, shot, running, current):
    # Descriptions refer to controls, never to perceived emotions or gaze targets.
    values = report['values']
    if 'yaw' in values or 'pitch' in values:
        eyes = '对照前后帧的水平、垂直视线和眼睑。若落点漂移，先核对头朝向与目标，再看单眼偏移。'
    else:
        eyes = '自由视线未读到，先核对基础视线和角色当前眼位。'
    if 'mouth_open' in values:
        mouth = '连看唇缝、下颌与两侧嘴角，核对开合是否符合当前任务。'
    else:
        mouth = '未读到张口轨，保留原有嘴形，先看实际唇缝。'
    if not current:
        body = '先核对原片段和起止帧，缺项保持空位。'
    elif running:
        body = '核对前后步幅、支撑脚与重心行进方向。用全身画面复查，近景看不到落脚。'
    elif any('Stop' in r['clip'] for r in current):
        body = '有停步片段。先看承重脚，再看髋、胸、头是否依次收住，不能只凭片名判断落稳。'
    else:
        body = '按原动作核对重心、肩线和手势，保留已有支撑与接点。'
    if shot['view'] in ('eyes', 'front', 'half', 'side', 'three'):
        camera = '按当前景别核对眉眼、唇线和发顶留白。手脚若出画，另看全身参考。'
    else:
        camera = '看全身轮廓、前进方向和画边留白，先确认脸部在成片尺寸下能否辨认。'
    return dict(eyes=eyes, mouth=mouth, body=body, camera=camera,
                timing='按原速对照当前帧前后，先定位变化的起点和落点。')


def _protect(report, advice, warnings, sources, dialogue, locked):
    """Apply independent constraints together, including on an explicit card."""
    values = report['values']
    rows = {**report['base'], **report['channels']}
    closed = [side for side in 'LR' if values.get('blink_'+side, 0.) >= .8]
    guarded = any(part['layer'] == 'guard' for key in report['regions']['视线']
                  for part in rows[key]['parts'])
    if closed or guarded:
        eye = ('双眼' if len(closed) == 2 else ('左眼' if closed == ['L'] else '右眼'))
        warnings.append((eye+'闭眼量已达 0.8 或以上。' if closed else '当前帧处于眨眼保护区间，眼睛可能仍睁开。') +
                        '附加视线会衰减，不能由低读数推断注视方向。')
        advice['eyes'] = '闭眼保护期间暂停追加眼动。比较闭合前和重新睁开时的视线落点，不要放大扫视抵消保护。'
        sources.update(('S4', 'S5'))
    else:
        lids = [i for i in report['issues'] if i['region'] in ('眼睑', '视线')]
        if lids:
            warnings.extend(lid['message'] for lid in lids)
            advice['eyes'] = ''.join(dict.fromkeys(i['advice'] for i in lids)) + advice['eyes']
    high = [k for k in _CORNERS if rows[k]['status'] in _CLOSE]
    if high:
        marks = '、'.join(f'{k} {_fmt(values,k)}' for k in high)
        warnings.append(f'嘴角接近或达到行程极限（{marks}）。基础和自由嘴角分别计算，先查同向叠加。')
        manual = any(p['layer'] == 'manual' and p['value']*rows[k]['value'] > 0
                     for k in high for p in rows[k]['parts'])
        move = '若下压或上扬过重，只在副本减弱同向手调，再观察前后帧。' if manual else '先查基础轨和提示来源，勿继续推高同向分量。'
        trial = next((t['values'] for t in report['trials'] if t['label']=='仅手调嘴角减半'), {})
        if manual and trial:
            sample = ' / '.join(_fmt(trial, k) for k in ('corner_L', 'corner_R') if k in trial)
            move += ' 仅手调减半时，' + ' / '.join(k for k in ('corner_L','corner_R') if k in trial) + ' 试算终值 ' + sample + '。'
        advice['mouth'] = '先保留唇缝和开颌。' + move + '不要把合成终值回填手调。'
    if dialogue:
        sources.add('S3')
        advice['mouth'] = '对白优先，保留原有口型和起收音。按录音核对重音处的开颌、双唇接触与句尾，不强加抿嘴。'
        if high:
            advice['mouth'] += '嘴角接近极限，只在无词空隙比较手调。'
        advice['timing'] = '先按原声标出起音、重音与停顿，在不改变发音的空隙核对眼神和身体反应。'
    if locked:
        advice['camera'] = '机位已锁定，保持现有构图、焦距和切点。只在原画幅内核对眼位与可见的肩手动作。'
    return high, bool(closed or guarded)


def advise(doc, frame, *, intent=None, focus='eyes', dialogue=False, locked=False, base=None, previous=None, changed=None):
    """Describe one 1-based source frame using the supplied plan or timeline.

    base is the plan directory for resolving relative motion libraries. No
    automatic emotion classification, edits, writes, frame changes or Blender calls.
    """
    require(isinstance(doc, dict), '请提供连续 PV 演出计划或时间线')
    require(type(frame) is int, '源帧须为整数')
    require(isinstance(focus, str) and focus in _FOCUS, '关注点须为 eyes、mouth、body 或 camera')
    require(type(dialogue) is bool and type(locked) is bool, '对白和机位锁定开关须为布尔值')
    require(type(doc.get('fps')) is int and 1 <= doc['fps'] <= 240, '请检查计划帧率')
    require(doc.get('root_mode') in (None, 'travel', 'in_place'), '请检查根运动选项')
    card = _select(intent)
    card_id = card['id'] if card else None
    shot = _shot(doc, frame)
    total = doc['shots'][-1]['end']
    warnings = []
    rows = _segments(doc, base, total, warnings)
    require(isinstance(rows, list), '动作排程应为数组')
    # A shallow view is enough: trace compiles its own detached working copy.
    # A supplied baked track remains authoritative if it differs from the plan.
    live = dict(doc, segments=rows)
    if not rows:
        live.pop('actions', None)
    elif any(not isinstance(r,dict) or not isinstance(r.get('clip'),str) or
             type(r.get('start')) is not int or type(r.get('end')) is not int or
             not 1 <= r['start'] <= r['end'] <= total for r in rows):
        raise ValueError('动作排程的片段名或源帧范围不正确')
    tracks={}
    report = pv_face_trace.trace(live, frame, _tracks=tracks)
    warnings.extend(report['notes'])
    if 'segments' not in doc and doc.get('soundtrack'):
        warnings.append('按计划切点计算。自动卡点后的镜头和眨眼时机请查已建时间线。')
    current, motion, running, missing, no_stop = _motion(doc, rows, frame, card_id, warnings)
    fx = [e for e in doc.get('accents', []) if e['start'] <= frame <= e['end']]
    reads = _readouts(report)
    reads['body'] = motion
    cut = shot['cut_in'] or shot['cut_out']
    cut_at = frame if shot['cut_in'] else frame+1 if shot['cut_out'] else None
    reads['camera'] = (f"第 {shot['index']} 镜 F{shot['start']}–{shot['end']}，"
                       f"{shot['mode']} / {shot['view'] or '景别待核'}")
    if cut:
        reads['camera'] += f'，切点 F{cut_at-1}→F{cut_at}'
    observations = [reads[focus]] + [v for k, v in reads.items() if k != focus]
    values = report['values']
    light = [label+' '+_fmt(values, k) for k, label in
             [('04 视线左右','基础水平'), ('05 上眼睑','基础上睑'),
              ('pupil','瞳孔倍率'), ('spark','眼神光倍率'), ('01 嘴角','基础嘴角')] if k in values]
    if light:
        observations.append('，'.join(light))
    for title, keys in [('眉头', ('brow_inner_L','brow_inner_R')),
                        ('上睑', ('upper_lid_L','upper_lid_R')),
                        ('下睑', ('lower_lid_L','lower_lid_R'))]:
        if any(k in values for k in keys):
            observations.append(title+'左 / 右 '+' / '.join(_fmt(values,k) for k in keys))
    if current:
        observations.append('动作区间 ' + '、'.join(
            f"{r['clip']} F{r['start']}–{r['end']}" for r in current))
    origin = doc['shots'][shot['index']-1].get('camera', {})
    terms = []
    for key, name in [('follow','跟随'), ('aim','瞄准'), ('focus','对焦'), ('lens','焦距')]:
        if key not in origin or (key == 'aim' and 'rotation' in origin):
            continue
        item = origin[key]
        if isinstance(item, list):
            # Avoid inventing in-between optical values or treating a blend
            # between two anchors as a snapped target.
            if frame == shot['start'] and item[0][0] == 0:
                item = item[0][1]
            elif frame == shot['end'] and item[-1][0] == 1:
                item = item[-1][1]
            else:
                terms.append(name+'按轨道变化')
                continue
        terms.append(name+' '+str(item)+(' mm' if key == 'lens' else ''))
    if terms:
        observations.append('镜头设置 ' + '，'.join(terms))
    if fx:
        observations.append('特效区间命中 ' + '、'.join(
            f"{e['id']}（{e['type']} / {e['anchor']}）" for e in fx))
        dim = [e['id'] for e in fx if not e.get('strength',1) or
               (frame==e['start'] and e.get('fade_in')) or (frame==e['end'] and e.get('fade_out'))]
        if dim:
            observations.append('零强度或淡化边界 ' + '、'.join(dim))
        warnings.append('特效与表演处在同一时段。请查看实际画面，核对眼神和手势的可见性。')

    sources = set(card['sources']) if card else set()
    advice = _panel(report, shot, running, current)
    if card:
        advice = {key: card[key] for key in advice}
        if not current:
            advice['body'] = '无可确认的动作片段。保留缺口，在原动作齐备前只核对镜头和表情。'
        else:
            advice['body'] = '仅在已有片段中核对。' + advice['body']
    if running:
        sources.add('S2')
        if no_stop and not missing:
            advice['body'] += ' 如需急停，原片段缺口先留空，不能用定格补齐。'
    if cut:
        sources.add('S9')
        advice['camera'] = f'先比 F{cut_at-1} 和 F{cut_at} 的眼位、动作方向与留白。' + advice['camera']
    if len(current) > 1 or any(r['start'] == frame and frame > 1 for r in current):
        advice['body'] = '先对照接点前后支撑脚与重心，动作段切换不等于换镜头。' + advice['body']
    if missing and card_id == 'brake_hold_tears':
        advice['body'] = '保留' + '、'.join(missing) + '的素材缺口，不补演。先核对已有动作的末步与重心，不能假设角色已经站稳。'
        advice['timing'] = '先标出实际存在的动作段，制动和站稳时刻留空。取得对应原动作后再排反应。'
        advice['camera'] = '按现有动作核对前方留白。不用切近景掩盖缺失的制动。'
    if doc.get('root_mode') == 'in_place' and running:
        warnings.append('当前使用原地根运动。不能凭跑姿断定角色有世界位移或已经减速。')
    high, guarded = _protect(report, advice, warnings, sources, dialogue, locked)
    if cut:
        advice['timing'] += f'对比 F{cut_at-1}→F{cut_at}，避免动作或反应重复起势。'
    if fx:
        advice['camera'] += ' 比较特效出现前后，检查主体轮廓与眼神光。'
    # Keep the check grounded in existing footage when an intended action is absent.
    if missing and card_id == 'brake_hold_tears':
        check = '先确认原片段是否包含连续制动和承重。缺少的段落保持待补，暂不判断急停后的表演。'
    elif card:
        check = card['check']
    else:
        check = {
            'eyes': '看实际机位中目标是否明确，闭眼前后落点是否接得上。',
            'mouth': '按正常画幅和局部各看一次，确认唇缝、嘴角弧度与开颌。',
            'body': '看原速全身动作和接点两侧，核对落脚、重心和运动方向。',
            'camera': '连看镜头首尾及切点两侧，核对眼位、动作方向和遮挡。',
        }[focus]
    if dialogue:
        check += ' 开声确认原对白的起收音完整。'
    warning_keys = {k for issue in report['issues'] if issue['level']=='warning'
                    for k in issue['channels']}
    for issue in report['issues']:
        if issue['level']=='warning' and not set(issue['channels']).intersection(high):
            warnings.append(issue['message'])
    fields = {k: row for k, row in {**report['base'], **report['channels']}.items()
              if k in warning_keys or k in high}
    # The panel shows one priority line above the fold.
    if not missing:
        priority = {'eyes': ('闭眼', '眨眼', '眼睑', '视线'), 'mouth': ('嘴角', '唇形'),
                    'body': ('动作', '根运动'), 'camera': ('切点', '可见性')}[focus]
        warnings.sort(key=lambda msg: not any(word in msg for word in priority))
    review = {max(1,frame-1),frame,min(total,frame+1)}
    for r in current:
        if abs(frame-r['start']) <= 2:
            review.update((max(1,r['start']-1), r['start']))
    result=dict(frame=frame, frames=total, fps=doc['fps'], source=report['source'],
                focus=focus, intent=card['intent'] if card else '未指定', intent_id=card_id,
                summary=f"第 {frame} 帧 · {_FOCUS[focus]} · {reads[focus]}。",
                observations=observations, advice=advice, warnings=list(dict.fromkeys(warnings)),
                check=check, sources=sorted(sources, key=lambda k: int(k[1:])),
                shot=shot, check_frames=sorted(review), clips=[r['clip'] for r in current], root_mode=doc.get('root_mode'),
                effects=[e['id'] for e in fx], missing=missing, values=dict(values),
                diagnostics=fields, blink_protected=guarded, dialogue=dialogue, locked=locked,
                condition=card['trigger'] if card else None,
                rendered=False, read_only=True)
    from . import pv_coordination
    return pv_coordination.enrich(result,doc,report,tracks,current,high,_CARD_FILE,
                                  previous=previous,changed=changed)
