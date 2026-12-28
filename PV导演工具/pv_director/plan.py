"""Portable plan validation. No asset discovery, network access or scene loading."""
from copy import deepcopy
import json
from pathlib import Path

HOME = Path(__file__).resolve().parents[1]
FORMAT = 'pv-film-1'
KEYS = set('format fps frames size source shots root_mode inertia segments expressions '
           'face performance optics accents assembly soundtrack post'.split())
KINDS = 'idle walk run stop turn turn_in_place other'.split()


def require(test, message):
    if not test:
        raise ValueError(message)


def local(path, must_exist=True):
    p = Path(path).expanduser()
    require(not str(p).startswith(('//', '\\\\')), '请使用本机文件。')
    return p.resolve(strict=must_exist)


def read(path):
    return json.loads(local(path).read_text(encoding='utf-8-sig'))


def save(path, data):
    path = Path(path)
    payload = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8', newline='\n') as f:
        f.write(payload + '\n')


def label(value):
    return isinstance(value, str) and bool(value.strip()) and value.isprintable()


def _span(row, end):
    require(isinstance(row, dict) and type(row.get('start')) is int and
            type(row.get('end')) is int and 1 <= row['start'] <= row['end'] <= end,
            '段落需要计划范围内的整数首尾帧。')


def validate(doc):
    from . import pv_camera, pv_acting, pv_face_trace, eye_emotion
    require(isinstance(doc, dict) and doc.get('format') == FORMAT, '请使用 pv-film-1 演出计划。')
    require(not set(doc)-KEYS, '计划中有不支持的字段 ' + ', '.join(sorted(set(doc)-KEYS)))
    require(type(doc.get('fps')) is int and 1 <= doc['fps'] <= 240, 'fps 应为 1–240 的整数。')
    size = doc.get('size')
    require(isinstance(size, list) and len(size) == 2 and
            all(type(x) is int and 16 <= x <= 16384 and x % 2 == 0 for x in size),
            'size 需要 16–16384 范围的偶数宽高。')
    require(doc.get('root_mode','in_place') in ('travel','in_place'), '根运动模式无效。')
    require(type(doc.get('inertia', False)) is bool, 'inertia 应为布尔值。')
    if 'source' in doc:
        require(label(doc['source']), 'source 是自定义标识。')
    pv_camera.validate(doc)
    end = 0
    names = set()
    for shot in doc['shots']:
        _span(shot, 36000)
        require(shot['start'] == end + 1, '分镜应从第 1 帧起连续排列。')
        require(label(shot.get('name')) and shot['name'] not in names, '每个分镜需要唯一名称。')
        names.add(shot['name'])
        end = shot['end']
    require(type(doc.get('frames', end)) is int and doc.get('frames', end) == end, '总帧数和分镜不符。')
    require(isinstance(doc.get('segments', []), list), 'segments 应为列表。')
    prev = 0
    for seg in doc.get('segments', []):
        _span(seg, end)
        require(label(seg.get('clip')) and seg['start'] >= prev, '动作须有名称且按开始帧排序。')
        require(seg.get('kind', 'other') in KINDS, '未知动作类型。')
        require(seg.get('mood','neutral') in eye_emotion._PRESETS, '未知动作情绪。')
        require(all(type(seg.get(k,False)) is bool for k in ('complete','reverse')), '动作标记应为布尔值。')
        require(set(seg) <= {'clip','kind','mood','start','end','complete','reverse'}, '动作段字段无效。')
        prev = seg['start']
    require(isinstance(doc.get('accents', []), list), 'accents 应为列表。')
    for e in doc.get('accents', []):
        _span(e, end)
        require(all(label(e.get(k)) for k in ('id','type','anchor')), '请填写视觉强调的名称、类型和位置。')
    pv_acting.validate(doc, end)
    pv_face_trace._base_rows(doc, 1, end)
    return end


def metadata(doc):
    n = validate(doc)
    return dict(first=1, last=n, frames=n, fps=doc['fps'], fps_num=doc['fps'],
                fps_base=1, shots=doc['shots'], size=doc['size'])


def compile_plan(doc):
    from . import pv_acting
    live = deepcopy(doc)
    live['frames'] = validate(doc)
    live.setdefault('root_mode', 'in_place')
    live.setdefault('segments', [])
    pv_acting.compile_plan(live)
    live['format'] = 'pv-timeline-1'
    return live
