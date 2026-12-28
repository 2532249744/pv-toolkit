"""One merged Kdenlive avfilter.eq per affected V1 clip. No media I/O."""
from copy import deepcopy
from decimal import Decimal


# Limits shared with assembly and KCut. Keep this module importable in Blender.
_LIMITS = dict(contrast=[0,3], brightness=[-1,1], saturation=[0,5], gamma=[.1,3])
_NAMES = dict(contrast='对比度', brightness='亮度', saturation='饱和度', gamma='伽马')
_BASE = dict(contrast=1, brightness=0, saturation=1, gamma=1)
SCHEMA = {
    'enabled':'可选布尔值，默认开启。关闭时保留原片段调色。',
    'grade':deepcopy(_LIMITS),
    'shots':{'镜头名':deepcopy(_LIMITS)},
}


def _check_grade(data, label):
    if not isinstance(data,dict) or set(data)-_LIMITS.keys():
        raise ValueError(f'{label} 只接受 contrast、brightness、saturation、gamma')
    for k,v in data.items():
        lo,hi = _LIMITS[k]
        if type(v) not in (int,float) or not lo<=v<=hi:
            raise ValueError(f'{label}的{_NAMES[k]}应为 {lo} 至 {hi} 的数值')


def validate(options):
    if not isinstance(options,dict) or set(options)-SCHEMA.keys():
        raise ValueError('post 只接受 enabled、grade、shots')
    if type(options.get('enabled',True)) is not bool:
        raise ValueError('post.enabled 应为布尔值')
    _check_grade(options.get('grade',{}),'全片')
    shots = options.get('shots',{})
    if not isinstance(shots,dict):
        raise ValueError('post.shots 应按镜头名称指定调色值')
    for name,data in shots.items():
        if not isinstance(name,str) or not name.strip() or not name.isprintable():
            raise ValueError('分镜调色需要非空的单行镜头名')
        _check_grade(data,f'镜头“{name}”')
    return options


def _neutral(values):
    return all(value==_BASE[k] for k,value in values.items())


def _mix(original, grade, shot):
    """Add offsets, multiply factors, then clip *once* at the final MLT boundary."""
    result = dict(original)
    limits = []
    for k,base in _BASE.items():
        if grade.get(k,base)==shot.get(k,base)==base:
            continue
        # Decimal avoids false differences when equal and opposite offsets cancel.
        initial = original.get(k,base)
        a,b,c = (Decimal(str(v)) for v in (initial,grade.get(k,base),shot.get(k,base)))
        value = float(a+b+c if k=='brightness' else a*b*c)
        lo,hi = _LIMITS[k]
        final = min(hi,max(lo,value))
        if value!=final:
            limits.append(f'{_NAMES[k]} {value:.6g} → {final:g}')
        if final!=initial:
            result[k] = final
    return result,limits


def apply(edit, options):
    """Mutate a fresh assembly once. Return warnings to the flow for reporting."""
    validate(options)
    warnings = []
    grade,shots = options.get('grade',{}),options.get('shots',{})
    if not options.get('enabled',True) or (_neutral(grade) and all(map(_neutral,shots.values()))):
        return dict(active=False,clips=0,warnings=[])
    changes = []
    seen = set()
    videos = (c for c in edit['plan']['clips'] if c.get('track')=='V1')
    for i,clip in enumerate(videos,1):
        name = clip['name']
        seen.add(name)
        original = clip.get('eq',{})
        eq,limits = _mix(original,grade,shots.get(name,{}))
        if limits:
            warnings.append(f'V1 第 {i} 段“{name}”已限制超出范围的参数，'+'、'.join(limits))
        if eq!=original:
            changes.append((clip,eq))
    for name,data in shots.items():
        if name not in seen and not _neutral(data):
            warnings.append(f'镜头“{name}”未进入精剪，保留其分镜设置，本次没有应用。')
    for clip,eq in changes:
        clip['eq'] = eq
    if changes:
        edit['identity'] = False
    return dict(active=bool(changes),clips=len(changes),warnings=warnings)
