"""Read-only, single-frame attribution for the Blender performance compiler.

The observer sees only one frame of intermediate arrays.  It does not attach
anything to a plan, patch globals, run Blender, or try to evaluate Blender drivers.
"""
from copy import deepcopy
from math import isfinite
from . import pv_acting as acting
from .plan import require


# The first five channels are signed offsets. Material controls use absolute
# zero as their off position. Without an expression curve an inherited rig
# property cannot be recovered from the score and must remain unknown.
_BASE = {
    '01 嘴角': ('嘴角', -.65, 1.35, 0.),
    '02 左眉': ('眉毛', -1., 1., 0.),
    '03 右眉': ('眉毛', -1., 1., 0.),
    '04 视线左右': ('视线', -1., 1., 0.),
    '05 上眼睑': ('眼睑', -.28, 1., 0.),
    '06 面颊红晕': ('面部色泽', 0., 1., .14),
    '07 鼻梁泛红': ('面部色泽', 0., 1., .055),
    '08 额前压暗': ('面部色泽', 0., 1., 0.),
    '09 眉眼透显': ('眼部光学', 0., 1., .2),
}
_LAYERS = {
    'base':'基础轨', 'style':'自动风格', 'emotion':'情绪联动', 'blink':'自动眨眼', 'scan':'扫视',
    'manual':'手调', 'cue':'提示', 'guard':'眨眼保护', 'lids':'眼睑跟随', 'optical':'光学联动',
    'optical_cue':'光学提示', 'optical_manual':'光学手调', 'baked':'已存时间线', 'neutral':'中性值',
}
_LABELS = dict(ok='正常', near='接近极限', limit='已到极限', clipped='已钳制',
               inactive='未启用', unknown='未给出')
_EPS = 1e-7


def _real(v):
    return type(v) in (float, int) and isfinite(v)


def _round(v):
    return round(float(v), 8) or 0.


def _prepare(doc, frame, frames):
    """Only the performance fields are compiled, without asset or audio probes."""
    require(isinstance(doc, dict), '请提供演出计划或时间线对象。')
    fps = doc.get('fps', 30)
    require(type(fps) is int and 1 <= fps <= 240, '帧率无效。')
    notes = []
    segments = doc.get('segments')
    perf = acting.settings(doc)['performance']
    require(not doc.get('actions') or segments is not None,'请先将动作排程写入 segments。')
    segments = segments or []
    shots = doc.get('shots') or []
    require(isinstance(shots, list) and isinstance(segments, list), '镜头或排程缺失。')
    n = frames if frames is not None else doc.get('frames')
    if n is None:
        n = (segments or shots or [{}])[-1].get('end')
    require(type(n) is int and 1 <= n <= 36000, '请提供实际演出长度，支持 1 至 36000 帧。')
    require(type(frame) is int and 1 <= frame <= n, f'请选择 1 至 {n} 之间的整数源帧。')
    require(doc.get('frames', n) == n, '指定帧数与已存时间线不一致。')
    if shots:
        require(shots[-1]['end'] == n, '镜头长度不匹配，请先重新核对源帧范围。')
    if not segments and perf['enabled'] and perf['style'] in ('auto', 'quiet'):
        notes.append('没有动作排程，未推断由动作触发的情绪。')
    if doc.get('soundtrack') and 'segments' not in doc:
        notes.append('按计划切点计算。自动卡点可能影响眨眼时机，请用已建工程的时间线复核。')
    live = {k: deepcopy(doc[k]) for k in ('performance','face','optics') if k in doc}
    live.update(frames=n, fps=fps, shots=shots, segments=segments)
    return live, notes


def _part(layer, value, **kwargs):
    return dict(layer=layer, label=_LAYERS[layer], value=float(value), **kwargs)


class _Observer:
    def __init__(self, live, frame):
        self.i = frame-1
        self.spec = acting.settings(live)
        self.prev = {k:v.get('default', 0.) for k,v in acting.CHANNELS.items()}
        self.parts = {k:([_part('neutral', v)] if v else []) for k,v in self.prev.items()}

    def __call__(self, layer, arrays, index=None, cue=None):
        face = self.spec['face']
        manual = layer in ('manual', 'optical_manual')
        for k, values in arrays.items():
            old = self.prev[k]
            v = float(values[self.i])
            self.prev[k] = v
            if manual:
                if not (face['enabled'] and face['strength'] and face['tracks'].get(k)):
                    continue
                # A manual track replaces part of the value *already present*.
                # Keep the suppressed contribution visible for debugging.
                gain = face['strength']
                for part in self.parts[k]:
                    part['before_manual'] = _round(part['value'])
                    part['value'] *= 1.-gain
                contribution = v - old*(1.-gain)
                self.parts[k].append(_part(layer, contribution, strength=gain,
                    input=_round(contribution/gain), before_manual_total=_round(old),
                    keyframe=any(pt['frame'] == self.i+1 for pt in face['tracks'][k])))
                continue
            if abs(v-old) < 1e-12:
                continue
            item = _part(layer, v-old)
            if cue is not None:
                item.update(label=cue['pose']+'提示', index=index, peak=cue['frame'],
                            pose=cue['pose'], amount=cue.get('amount',1.),
                            intensity=self.spec['performance']['intensity'])
            if layer == 'style':
                item.update(style=self.spec['performance']['style'])
            self.parts[k].append(item)


def _row(key, label, group, lo, hi, default, value, raw, parts, status=None):
    # Use the distance from neutral in the requested direction. A mouth corner
    # at -.62 out of -.65 has little room left even though max is +1.35.
    center = 0. if key in _BASE else default
    ratio = 0.
    room = None
    if value is not None and value != center:
        edge = hi if value > center else lo
        ratio = abs(value-center)/abs(edge-center)
        room = abs(edge-value)
    if status is None:
        if raw < lo-_EPS or raw > hi+_EPS:
            status = 'clipped'
        elif ratio >= 1.-_EPS:
            status = 'limit'
        elif ratio >= .85:
            status = 'near'
        else:
            status = 'ok'
    return dict(label=label, group=group, min=lo, max=hi, default=default, status=status,
                raw=_round(raw) if raw is not None else None,
                value=_round(value) if value is not None else None,
                travel=_round(ratio), remaining=_round(room) if room is not None else None,
                parts=[dict(p, value=_round(p['value'])) for p in parts])


def _base_rows(doc, frame, n):
    tracks = doc.get('expressions') or {}
    require(isinstance(tracks, dict) and set(tracks) <= set(_BASE), '基础表情使用未知控件。')
    rows = {}
    for k, (group, lo, hi, default) in _BASE.items():
        label = k[3:]
        if k not in tracks:
            rows[k] = _row(k, label, group, lo, hi, default, None, None, [], 'unknown')
            continue
        points = tracks[k]
        require(isinstance(points,list) and points, k+' 基础轨必须含关键帧。')
        last = 0
        for pt in points:
            require(isinstance(pt,(list,tuple)) and len(pt)==2 and type(pt[0]) is int and
                    last < pt[0] <= n and _real(pt[1]) and lo <= pt[1] <= hi, k+' 关键帧或数值越界。')
            last = pt[0]
        # pv_shots._curve(...,soft=True) has horizontal handles at 1/3 and
        # 2/3 of the interval. Blender extrapolates the first and last key.
        a, x = points[0]
        b, y = points[-1]
        if frame <= a:
            value, b = x, a
        elif frame >= b:
            value, a = y, b
        else:
            for (a,x), (b,y) in zip(points, points[1:]):
                if a <= frame <= b:
                    t = (frame-a)/(b-a)
                    value = x+(y-x)*t*t*(3.-2.*t)
                    break
        rows[k] = _row(k, label, group, lo, hi, default, value, value,
                       [_part('base', value, interval=[a,b])])
    return rows


def _channels(doc, live, frame, notes):
    observer = _Observer(live, frame)
    acting.compile_plan(live, _capture=observer)
    result = live.get('performance_tracks', {})
    baked = doc.get('performance_tracks')
    require(baked is None or isinstance(baked,dict), '已存表演轨应为字典。')
    stale = []
    channels = {}
    for k, meta in acting.CHANNELS.items():
        default = meta.get('default',0.)
        label, group, lo, hi = (meta[x] for x in ('label','group','min','max'))
        raw = observer.prev[k]
        parts = observer.parts[k]
        if baked is not None:
            if k in baked:
                seq = baked[k]
                require(isinstance(seq,list) and len(seq)==live['frames'] and
                        _real(seq[frame-1]) and lo <= seq[frame-1] <= hi,
                        k+' 已存表演轨的长度或范围异常。')
                value = seq[frame-1]
                if k not in result or abs(result[k][frame-1]-value) > 1e-6:
                    stale.append(k)
                    raw, parts = value, [_part('baked',value)]
            else:
                if k in result:stale.append(k)
                value = None
        else:
            value = result[k][frame-1] if k in result else None
        if value is None:
            channels[k] = _row(k,label,group,lo,hi,default,None,None,[],'inactive')
            continue
        channels[k] = _row(k,label,group,lo,hi,default,value,raw,parts)
    if stale:
        notes.append('已存表演轨和计划重算不一致。按时间线显示，差异通道未归因。'+'、'.join(stale))
    return channels

def _region(key,row):
    if key.startswith('corner') or key=='01 嘴角':return '嘴角'
    return '唇形' if row['group']=='嘴部' else row['group']


def _inspect(rows, frame):
    """Directional cues, not an aesthetic score or a mesh measurement."""
    regions = {k:[] for k in ('嘴角','唇形','眼睑','视线','眉毛','眼部光学','面部色泽')}
    issues, trials = [], []
    def val(k):return rows[k]['value'] or 0.
    def issue(level, region, keys, message, advice):
        issues.append(dict(level=level,region=region,channels=keys,message=message,advice=advice))
    def trial(label, edits):
        # Values in a trial replace the final controller for this one frame.
        # They are deliberately not face.tracks values.
        clean = {k:_round(min(rows[k]['max'],max(rows[k]['min'],v))) for k,v in edits.items()}
        if clean:trials.append(dict(label=label,values=clean))

    for k,row in rows.items():
        if row['value'] is None:continue
        center = 0. if k in _BASE else row['default']
        if abs(val(k)-center)>_EPS or any(abs(p['value'])>_EPS and p['layer']!='neutral' for p in row['parts']):
            regions[_region(k,row)].append(k)

    corners = ['corner_L','corner_R']
    base = '01 嘴角'
    same = [k for k in corners if val(k)*val(base)>0 and abs(val(k))>=.32]
    if same and rows[base]['travel']>=.40:
        direction = '下压' if val(base)<0 else '上扬'
        strong = min(rows[base]['travel'], max(rows[k]['travel'] for k in same))>=.75
        msg = '基础嘴角与'+('双侧' if len(same)==2 else rows[same[0]]['label'])+'自由控制同时'+direction+'，作用于同一组嘴角骨骼。'
        if len(same)==2 and abs(val('corner_L')-val('corner_R'))<.04 and val('mouth_open')<.1:
            msg += ('接近闭口，两侧几乎对称，容易形成生硬的倒弧。' if val(base)<0 else
                    '接近闭口，两侧几乎对称，笑容可能显得僵硬。')
        issue('warning' if strong else 'info','嘴角',[base,*same],msg,
            '保持眉眼和机位不变，先看基础嘴角归零的样子。按下方建议逐项做对照，再微调左右差。')
        trial('仅基础嘴角归零',{base:0.})
        half, no_cue = {}, {}
        for k in same:
            for layer, change, fraction in (('manual',half,.5),('cue',no_cue,1.)):
                amount = sum(p['value'] for p in rows[k]['parts'] if p['layer']==layer)
                if abs(amount)>_EPS:change[k] = rows[k]['raw']-fraction*amount
        trial('仅手调嘴角减半',half)
        trial('仅去掉提示中的嘴角分量',no_cue)

    # These signed controls share expression axes.
    # Compare directions only. Controller units are not additive lengths.
    for side, label, brow in (('L','左','02 左眉'),('R','右','03 右眉')):
        bl = 'blink_'+side
        up,low='upper_lid_'+side,'lower_lid_'+side
        if val(bl) >= .8:
            issue('info','眼睑',[bl,up,low],label+'眼正闭合，额外视线受保护，眼睑骨骼偏移也会衰减。',
                  '用闭眼前后各一帧核对视线恢复，闭合时不要靠加大眼动抵消。')
        elif (val('05 上眼睑')>=.18 and val(up)<=-.2) or (val(up)<=-.35 and val(low)>=.3):
            issue('warning' if val(up)<-.6 else 'info','眼睑',['05 上眼睑',up,low],
                  label+'眼有多项控制在收窄眼裂，虹膜可能被遮住。',
                  '基础上眼睑正值向下，自由上睑正值向上。先减弱一层，再看虹膜露出量。')
        inner,tilt,lift,outer = (k+'_'+side for k in ('brow_inner','brow_tilt','brow_lift','brow_outer'))
        if val(tilt)*val(inner)>0 and abs(val(tilt))>.35 and abs(val(inner))>.45:
            msg = label+'侧倾斜和内眉都在'+('抬高' if val(inner)>0 else '压低')+'眉头。'
            issue('info','眉毛',[brow,lift,inner,tilt,outer],msg,
                  '先锁定眉梢，单独把倾斜减半再比较眉头折角。')
        if abs(val(brow))>.4 and abs(val(lift))>.4:
            issue('info','眉毛',[brow,lift],label+'眉基础高度和自由抬眉'+
                  ('同向叠加。' if val(brow)*val(lift)>0 else '相互抵消。'),
                  '整体高度先保留一层，眉头和眉尾分别做局部微调。')
    guard = [k for k in regions['视线'] if any(p['layer']=='guard' for p in rows[k]['parts'])]
    if guard:
        issue('info','视线',guard,'眨眼保护正在削弱额外视线。单眼闭合也会影响双眼附加扫视。',
              '检查邻近的闭眼轨，在眼睑睁开后再放视线峰值。')
    if abs(val('04 视线左右'))>.25 and abs(val('yaw'))>.25:
        issue('info','视线',['04 视线左右','yaw'],'基础视线与双眼水平'+
              ('同向偏转。' if val('04 视线左右')*val('yaw')>0 else '反向抵消。'),
              '先单独对准凝视目标，再用单眼轨做细小会聚调整。')
    if val('mouth_open') < .15 and val('lower_center')-val('upper_center') > .3:
        issue('warning','唇形',['mouth_open','upper_center','lower_center'],
              '近闭口时下唇中央明显高于上唇控制，需留意唇线相交。','比较下唇中央调低后的嘴形，复核唇线和牙齿。')

    for region,keys in regions.items():
        for status in ('clipped','limit','near'):
            subset = [k for k in keys if rows[k]['status']==status]
            if not subset:continue
            detail = '、'.join((k if k in _BASE else rows[k]['label'])+
                              f" {val(k):.4g}（{rows[k]['travel']:.1%}）" for k in subset)
            blink_only = all(k.startswith('blink_') for k in subset) and status!='clipped'
            tip = ('闭眼峰值到 1 可以是有意设计，请查看睁眼时机。' if blink_only else
                   '先降低同向贡献较大的那一层，保留其他控制作对照。')
            if status=='clipped':tip='减弱表演提示或拆出自定义姿势。继续加大超出的分量不会增加该控制器行程。'
            issue('info' if blink_only else 'warning',region,subset,detail+' '+_LABELS[status]+'。',tip)
    issues.sort(key=lambda e:e['level']!='warning')
    return regions, issues, trials


def _influences(rows):
    """Actual shared driver inputs, by side. Z direction on the upper lid
    is reversed between the base rig and the free performance controller."""
    groups = {}
    for side,label,base in (('L','左','02 左眉'),('R','右','03 右眉')):
        suffix = '_'+side
        mapping = {
            '嘴角': ['01 嘴角','corner'+suffix,'corner_wide'+suffix,'mouth_width','mouth_shift','mouth_open','pout'],
            '眉头': [base,'brow_lift'+suffix,'brow_tilt'+suffix,'brow_inner'+suffix],
            '眉尾': [base,'brow_lift'+suffix,'brow_tilt'+suffix,'brow_outer'+suffix],
            '上眼睑': ['05 上眼睑','upper_lid'+suffix,'lid_inner'+suffix,'lid_outer'+suffix,'blink'+suffix],
            '下眼睑': ['lower_lid'+suffix,'lid_inner'+suffix,'lid_outer'+suffix,'blink'+suffix],
            '眼球': ['04 视线左右','yaw','pitch','converge','eye_yaw'+suffix,'eye_pitch'+suffix,'blink'+suffix],
        }
        for region,keys in mapping.items():
            groups[label+region]=[k for k in keys if abs(rows[k]['value'] or 0.)>_EPS]
    return groups


def trace(doc, frame, *, frames=None, _tracks=None):
    """Diagnose one source frame of an editable plan or a resolved timeline."""
    live,notes = _prepare(doc,frame,frames)
    base = _base_rows(doc,frame,live['frames'])
    channels = _channels(doc,live,frame,notes)
    if _tracks is not None:
        # The coach samples adjacent beats from this very compilation, never mixing
        # missing baked channels with a fresh simulation.
        saved=doc.get('performance_tracks')
        _tracks.update(saved if saved is not None else live.get('performance_tracks',{}))
    rows = {**base,**channels}
    values = {k:r['value'] for k,r in rows.items() if r['value'] is not None}
    regions, issues, trials = _inspect(rows,frame)
    if any(r['status']=='unknown' for r in base.values()):
        notes.append('未写基础轨的控件继承角色当前设置，无法仅凭计划判定。')
    spec = acting.settings(live)
    if not spec['optics']['enabled'] and any(spec['face']['tracks'].get(k) for k in ('pupil','spark')):
        notes.append('已写光学轨，但眼部光学未启用。')
    if not spec['performance']['enabled'] and spec['performance']['cues']:
        notes.append('表演层关闭，提示未参与编译。')
    if spec['face']['tracks'] and (not spec['face']['enabled'] or not spec['face']['strength']):
        notes.append('自由表情已关闭或强度为零，手调轨未生效。')
    if 'pupil' in values and spec['optics']['enabled']:
        channels['pupil']['shader_value'] = _round(1+(values['pupil']-1)*spec['optics']['pupil'])
    warnings = notes+[i['message'] for i in issues if i['level']=='warning']
    return dict(ok=True,frame=frame,frames=live['frames'],fps=live['fps'],
                source='timeline' if 'performance_tracks' in doc else 'plan',
                base=base,channels=channels,values=values,regions=regions,issues=issues,
                influences=_influences(rows),
                notes=notes,warnings=warnings,trials=trials,rendered=False,
                guidance=['同一通道的有效贡献先相加再限制范围。基础控件与自由控制器各自有独立量程。',
                          '行程按中性值向当前方向的可用范围计算，85% 起提示接近极限。材质从关闭值起算。',
                          'trials.values 只表示当前帧的最终控制器替换值。直接写入手调轨会再次叠加提示。',
                          '按计划或已存时间线分析，未读取 Blender 内手调。画面效果需通过同机位预览确认。'])


def _line(k,r):
    name = k if k in _BASE else f"{r['label']} [{k}]"
    terms = [p['label']+f" {p['value']:+.4f}" for p in r['parts'] if abs(p['value'])>_EPS]
    rhs = f"{r['value']:.4f}"
    if r['status']=='clipped':rhs = f"{r['raw']:.4f} → "+rhs
    text = name+'    '+('  '.join(terms)+'  =  ' if terms and k not in _BASE else '')+rhs
    if r['status']!='ok':
        text += f"    {_LABELS[r['status']]}  {r['travel']:.1%}    余量 {r['remaining']:.4f}"
    for p in r['parts']:
        if p['layer'] in ('manual','optical_manual') and abs(p['before_manual_total'])>_EPS:
            text += f"    手调前 {p['before_manual_total']:.4f}，手调覆盖 {p['strength']:.0%}"
    if 'shader_value' in r:text += f"    着色器倍率 {r['shader_value']:.4f}"
    return text


def summary(result):
    """Concise text in visual-region order, useful in the UI or at a terminal."""
    rows = {**result['base'],**result['channels']}
    lines = [f"源帧 {result['frame']} / {result['frames']}    {result['fps']} FPS    表情叠加诊断",
             '基础与自由控件分开读。只在同一通道内相加。行程达到 85% 时提示复核。']
    lines.extend(result['notes'])
    for region,keys in result['regions'].items():
        issues = [i for i in result['issues'] if i['region']==region]
        if not keys and not issues:continue
        lines.append('\n'+region)
        lines.extend(_line(k,rows[k]) for k in keys)
        if region=='嘴角':
            extra = {'mouth_open':'张口会轻微下拉和内收嘴角','mouth_width':'嘴宽改变嘴角间距',
                     'pout':'噘嘴会内收并前移嘴角','mouth_shift':'嘴部横移同时移动两侧嘴角'}
            notes = [text for key,text in extra.items() if key in result['influences']['左嘴角']]
            if notes:lines.append('  '+'。'.join(notes)+'。')
        seen = set()
        for item in issues:
            comment = '' if item['advice'] in seen else ' '+item['advice']
            lines.append('  '+item['message']+comment)
            seen.add(item['advice'])
    if result['trials']:
        lines.append('\n单帧对照建议    只改最终控制器，避免把结果再次叠加到手调轨。')
        for trial in result['trials']:
            lines.append(trial['label']+'    '+'    '.join(f'{k} {v:.4f}' for k,v in trial['values'].items()))
    if not any(result['regions'].values()):lines.append('当前帧没有活跃的控制分量。')
    lines.append('\n'+result['guidance'][-1])
    return '\n'.join(lines)
