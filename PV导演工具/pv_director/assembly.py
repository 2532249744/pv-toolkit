"""Frame-exact, offline edit decisions and independent inspection of KCut MLT XML.

Source frame numbers are inclusive Blender coordinates. Clip in/at use zero-based
offsets in the untrimmed film and assembled sequence respectively. Never open media.
"""
from fractions import Fraction
import json
import math
from pathlib import Path
from xml.etree import ElementTree as ET


_EQ = {'contrast': [0, 3], 'brightness': [-1, 1], 'saturation': [0, 5], 'gamma': [.1, 3]}
SCHEMA = {
    'title': '可选，Kdenlive 序列名',
    'clips': [{
        'name': '必填，引用导演镜头名。按数组顺序拼接，可重复同名镜头。省略 clips 保留完整原片。',
        'trim': '可选 [从头去掉帧数, 从尾去掉帧数]，默认 [0, 0]，在导演微调切点后计算',
        'repeat': '可选，片段总播放次数，整数 1–100',
        'eq': _EQ,
        'zoom': '可选 [起倍率, 止倍率]，中心推拉，1–1.15，省略保留原构图',
    }],
}
_FILM = 'film.mp4'


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _label(s):
    if not isinstance(s, str) or not s.strip():
        return False
    return all(c >= ' ' and c not in '\ufffe\uffff' and not 0xd800 <= ord(c) <= 0xdfff for c in s)


def _num(x, a, b):
    return type(x) in (int, float) and a <= x <= b


def validate(options):
    _require(isinstance(options, dict) and set(options) <= set(SCHEMA), '剪辑选项只支持 title、clips')
    if 'title' in options:
        _require(_label(options['title']), 'title 需要非空序列名称')
    if 'clips' not in options:
        return
    clips = options['clips']
    _require(isinstance(clips, list) and clips, 'clips 需要非空数组')
    for i, c in enumerate(clips, 1):
        prefix = f'剪辑第 {i} 段 '
        _require(isinstance(c, dict) and set(c) <= set(SCHEMA['clips'][0]), prefix + '存在未知字段')
        _require(_label(c.get('name')), prefix + '需要有效的 name')
        repeat = c.get('repeat', 1)
        _require(type(repeat) is int and 1 <= repeat <= 100, prefix + 'repeat 应为 1–100 的整数')
        trim = c.get('trim', [0, 0])
        _require(isinstance(trim, list) and len(trim) == 2 and
                 all(type(x) is int and x >= 0 for x in trim), prefix + 'trim 应为两个非负整数')
        zoom = c.get('zoom', [1, 1])
        _require(isinstance(zoom, list) and len(zoom) == 2 and all(_num(x, 1, 1.15) for x in zoom),
                 prefix + 'zoom 应为两个 1–1.15 的倍率')
        eq = c.get('eq', {})
        _require(isinstance(eq, dict) and set(eq) <= set(_EQ), prefix + 'eq 仅接受 ' + '、'.join(_EQ))
        for k, v in eq.items():
            _require(_num(v, *_EQ[k]), prefix + k + ' 超出允许范围 ' + str(_EQ[k]))


def _rate(meta):
    fps = meta.get('fps')
    if isinstance(fps, str) and '/' in fps:
        try:
            fps = float(Fraction(fps))
        except (ValueError, ZeroDivisionError, OverflowError):
            raise ValueError('源帧率分数无效') from None
    _require(_num(fps, .001, 1000), '源帧率无效')
    if 'fps_num' in meta or 'fps_base' in meta:
        n, base = meta.get('fps_num'), meta.get('fps_base')
        _require(_num(n, .001, 1e9) and _num(base, .001, 1e9) and
                 math.isclose(n / base, fps, rel_tol=2e-6), 'fps_num / fps_base 与 fps 不符')
        fps = n / base
    # Match encode.py including Blender's 1.0010000467 single-precision timebase.
    for factor in (Fraction(1), Fraction(1000, 1001)):
        r = round(fps / float(factor)) * factor
        if r > 0 and math.isclose(float(r), fps, rel_tol=1e-7):
            return int(r) if r.denominator == 1 else str(r)
    raise ValueError('剪辑需与编码使用相同整数帧率或整数乘 1000/1001 的时间基')


def make(meta, options):
    validate(options)
    _require(isinstance(meta, dict), '缺少源清单')
    first, last, total = (meta.get(k) for k in ('first', 'last', 'frames'))
    _require(all(type(x) is int for x in (first, last, total)) and
             0 < total <= 2147483647 and last - first + 1 == total, '源帧范围与帧数不一致或超出 MLT 范围')
    size = meta.get('size')
    _require(isinstance(size, (list, tuple)) and len(size) == 2 and
             all(type(x) is int and 16 <= x <= 16384 and x % 2 == 0 for x in size), '源画幅应为两个偶数像素值')
    profile = dict(width=size[0], height=size[1], fps=_rate(meta))
    source = meta.get('shots', [])
    _require(isinstance(source, list), 'shots 应为数组')
    shots, cursor = {}, first
    for s in source or [dict(name='原片', start=first, end=last)]:
        _require(isinstance(s, dict) and _label(s.get('name')), '源镜头名称缺失')
        name = s['name']
        _require(name not in shots, f'源镜头名称重复 {name}')
        a, b = s.get('start'), s.get('end')
        _require(type(a) is int and type(b) is int and a == cursor and a <= b <= last,
                 f'{name} 帧范围错误，应由第 {cursor} 帧开始')
        shots[name] = (a, b)
        cursor = b + 1
    _require(cursor == last + 1, '源镜头未覆盖完整原片')
    clips, timeline, warnings = [], [], []
    at, identity = 0, True
    for row in options.get('clips', [dict(name=k) for k in shots]):
        name = row['name']
        _require(name in shots, f'源清单没有镜头 {name}')
        a, b = shots[name]
        head, tail = row.get('trim', [0, 0])
        start, end = a + head, b - tail
        length, offset = end - start + 1, start - first
        _require(length > 0, f'{name} 共 {b-a+1} 帧，裁掉首尾后须至少保留 1 帧')
        _require(at + length * row.get('repeat', 1) <= 2147483647, '剪后总帧数超出 MLT 范围')
        z0, z1 = row.get('zoom', [1, 1])
        _require(length > 1 or z0 == z1, f'{name} 只有 1 帧，不能使用不同起止倍率')
        for _ in range(row.get('repeat', 1)):
            c = {'name': name, 'at': at, 'in': offset, 'frames': length}
            timeline.append(dict(c, source_start=start, source_end=end))
            c.update(track='V1', file=_FILM)
            if row.get('eq'):
                c['eq'] = dict(row['eq'])
            if z0 != 1 or z1 != 1:
                c['motion'] = [[0, z0, 0, 0, 1, 0]]
                if z1 != z0:
                    c['motion'].append([length-1, z1, 0, 0, 1, 0])
                    c['smooth'] = True
            clips.append(c)
            identity &= at == offset and 'motion' not in c and 'eq' not in c
            at += length
    if any('motion' in c for c in clips):
        warnings.append('中心推拉会裁切画面边缘，导演入画预检使用剪辑前的原构图。')
    plan = dict(profile=profile, media={_FILM: dict(profile, frames=total)},
                title=options.get('title', 'PV'), clips=clips)
    return dict(plan=plan, frames=at, timeline=timeline, identity=identity and at == total, warnings=warnings)


def _props(node):
    pairs = [(p.get('name'), p.text) for p in node.findall('property')]
    _require(len(dict(pairs)) == len(pairs), f"{node.get('id')} 重复的 XML 属性")
    return dict(pairs)


def _effects(entry, c, w, h, prefix):
    # KCut writes full-duration filters without a separate in/out range.
    # Require the complete properties so a disable flag cannot mask a match.
    filters = entry.findall('filter')
    for f in filters:
        _require(not f.attrib and all(n.tag == 'property' and set(n.attrib) == {'name'} and not len(n)
                                      for n in f), prefix + '滤镜范围或节点结构不符')
    fs = [_props(f) for f in filters]
    wanted = []
    if 'eq' in c:
        wanted.append('avfilter.eq')
    if 'motion' in c:
        wanted.append('qtblend')
    _require([f.get('mlt_service') for f in fs] == wanted, prefix + '滤镜数量或类型不符')
    if 'eq' in c:
        _require(isinstance(c['eq'], dict) and c['eq'] and
                 all(k in _EQ and _num(v, *_EQ[k]) for k, v in c['eq'].items()), prefix + '调色计划无效')
        expected = {'mlt_service':'avfilter.eq', 'kdenlive_id':'avfilter.eq'}
        expected.update({'av.' + k: str(v) for k, v in c['eq'].items()})
        _require(fs[0] == expected, prefix + '调色值或启用状态不符')
    if 'motion' in c:
        rect, rot = [], []
        for frame, z, x, y, alpha, angle in c['motion']:
            key = str(c['in'] + frame) + ('~=' if c.get('smooth') else '=')
            left, top = round(w * (1 - z) / 2 + x*w), round(h * (1 - z) / 2 + y*h)
            rect.append(key + f'{left} {top} {round(w*z)} {round(h*z)} {alpha}')
            rot.append(key + str(angle))
        expected = dict(mlt_service='qtblend', kdenlive_id='qtblend', rect=';'.join(rect),
                        rotation=';'.join(rot), rotate_anchor=f"{c['in']}=0.5 0.5 0 0",
                        rotate_center='1', distort='0', compositing='0', shutter_angle='0', samples='1')
        _require(fs[-1] == expected, prefix + '推拉关键帧、缩放或启用状态不符')


def _span(node, start, count, description):
    _require(node is not None and (node.get('in', '0'), node.get('out')) ==
             (str(start), str(start + count - 1)), description + ' 入点或出点不符')


def _inspect(root, assembly):
    plan, length = assembly['plan'], assembly['frames']
    p, clips = plan['profile'], plan['clips']
    w, h, rate = p['width'], p['height'], Fraction(p['fps'])
    source = plan['media'][_FILM]['frames']
    rows = assembly['timeline']
    _require(rows and len(rows) == len(clips), '剪辑记录与计划的片段数量不符')
    first = rows[0]['source_start'] - rows[0]['in']
    _require(plan['media'][_FILM] == dict(p, frames=source), '媒体与工程画幅或帧率不一致')
    _require(root.tag == 'mlt' and root.get('producer') == 'main_bin' and
             root.get('root', '') in ('', '.', './'), '不是同目录 KCut 工程')
    _require(len(root.findall('profile')) == 1, '缺少唯一的项目画幅信息')
    profile = root.find('profile').attrib
    _require((int(profile['width']), int(profile['height'])) == (w, h), '工程宽高不符')
    _require(Fraction(int(profile['frame_rate_num']), int(profile['frame_rate_den'])) == rate,
             '工程帧率不符')
    _require(profile['progressive'] == '1' and profile['colorspace'] == '709' and
             profile['sample_aspect_num'] == profile['sample_aspect_den'] == '1' and
             Fraction(int(profile['display_aspect_num']), int(profile['display_aspect_den'])) == Fraction(w,h),
             '逐行、色彩空间或像素宽高比不符')
    by_id = {n.get('id'): n for n in root if n.get('id')}
    _require(len(by_id) == sum(bool(n.get('id')) for n in root), 'XML 节点 ID 重复')
    _require(all(by_id[k].tag == 'tractor' for k in ('project', 'sequence', 'tr2')), '缺少主序列或 V1')
    seq, project, tr = (by_id[k] for k in ('sequence', 'project', 'tr2'))
    _require(by_id['main_bin'].tag == 'playlist' and
             _props(by_id['main_bin']).get('kdenlive:docproperties.activetimeline') == _props(seq).get('kdenlive:uuid'),
             '活动序列引用不符')
    for item in (seq, project, tr):
        _span(item, 0, length, item.get('id'))
    sp = _props(seq)
    _require(sp.get('kdenlive:clipname') == plan['title'] and
             all(sp.get('kdenlive:' + k) == str(length) for k in ('duration', 'maxduration')),
             '序列名称或长度不符')
    _require([t.get('producer') for t in project.findall('track')] == ['sequence'], '工程未引用主序列')
    _span(project.find('track'), 0, length, '项目主轨')
    _require([t.get('producer') for t in seq.findall('track')] == ['black','tr0','tr1','tr2','tr3'],
             '序列轨道引用不符')
    _require(_props(tr).get('kdenlive:track_name') == 'V1' and
             [t.get('producer') for t in tr.findall('track')] == ['p2', 'p2b'] and
             tr.find('track').get('hide') == 'audio', 'V1 轨道引用或可见性不符')
    for pl in root.findall('playlist'):
        _require(pl.get('id') in ('p2', 'main_bin') or pl.find('entry') is None, '出现额外时间线片段')
    pl = by_id['p2']
    _require(pl.tag == 'playlist' and pl.find('blank') is None and len(pl.findall('entry')) == len(clips),
             'V1 片段数量不符或轨道含空隙')
    # Audio filters were already checked and removed by audio_xml.inspect.
    _require(set(root.iter('filter')) == set(pl.findall('entry/filter')),
             '自动工程在 V1 片段以外含额外滤镜')
    entries = by_id['main_bin'].findall('entry')
    _require(len(entries) == 2 and entries[0].get('producer') == 'sequence', '媒体箱清单不符')
    _span(entries[0], 0, length, '媒体箱序列')
    _span(entries[1], 0, source, '媒体箱源素材')
    bin_id = entries[1].get('producer')
    asset = _props(by_id[bin_id]).get('kdenlive:id')
    used = {bin_id}
    _require(asset, '缺少媒体箱素材 ID')
    for chain in root.findall('chain'):
        props = _props(chain)
        _span(chain, 0, source, str(chain.get('id')))
        _require(json.loads(props['kcut:media']) == plan['media'][_FILM], 'XML 中的素材规格与清单不符')
        _require(props.get('resource') == _FILM and props.get('mlt_service') == 'avformat'
                 and props.get('length') == str(source) and props.get('kdenlive:id') == asset
                 and props.get('video_index') == '0' and props.get('audio_index') == '-1',
                 f"{chain.get('id')} 素材路径、流索引或源帧数不符")
    cursor = 0
    for i, (entry, c) in enumerate(zip(pl.findall('entry'), clips), 1):
        prefix = f"第 {i} 段 {c['name']} "
        row = rows[i - 1]
        _require(c['track'] == 'V1' and c['file'] == _FILM and
                 all(row[k] == c[k] for k in ('at', 'in', 'name', 'frames')) and
                 row['source_start'] == first + c['in'] and
                 row['source_end'] == row['source_start'] + c['frames'] - 1,
                 prefix + '剪辑记录与计划不一致')
        ref = entry.get('producer')
        _require(ref not in used and _props(by_id[ref]).get('kdenlive:clipname') == c['name'],
                 prefix + '片段素材引用不符')
        used.add(ref)
        ep = _props(entry)
        _require(ep.get('kdenlive:id') == asset and ep.get('kdenlive:clipname') == c['name'],
                 prefix + '素材编号或剪辑名称不符')
        _require(cursor == c['at'] and 0 <= c['in'] < c['in'] + c['frames'] <= source,
                 prefix + '剪辑位置或取段范围错误')
        _span(entry, c['in'], c['frames'], prefix)
        _effects(entry, c, w, h, prefix)
        cursor += int(entry.get('out')) - int(entry.get('in')) + 1
    _require(used == {n.get('id') for n in root.findall('chain')}, '工程素材引用不符')
    _require(length == cursor, 'V1 总时长不符')
    return dict(frames=cursor, source_frames=source, clips=len(clips), resource=_FILM,
                size=[w, h], fps=p['fps'])


def verify(path, assembly):
    """Check the KCut-generated project. Do not probe, decode or require its MP4."""
    try:
        path = Path(path)
        _require(path.suffix.lower() == '.kdenlive', '请选择 .kdenlive 工程')
        root=ET.parse(path).getroot()
        plan=assembly['plan']
        audio=[c for c in plan['clips'] if c['track'].startswith('A')]
        if audio:
            from . import audio_xml
            root=audio_xml.inspect(root,assembly,path.parent)
            videos=[c for c in plan['clips'] if not c['track'].startswith('A')]
            assembly=dict(assembly,plan=dict(plan,clips=videos))
        result=dict(ok=True,errors=[],**_inspect(root,assembly))
        if audio:result['audio_clips']=len(audio)
        return result
    except (OSError, ET.ParseError, ValueError, TypeError, LookupError,
            ZeroDivisionError, OverflowError) as e:
        return dict(ok=False, errors=[f'KCut 工程核验失败 {e}'])
