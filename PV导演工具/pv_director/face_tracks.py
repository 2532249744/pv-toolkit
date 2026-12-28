"""Cubic control tracks in source frames."""
from bisect import bisect_right
import math

# The two endpoint slopes are in normalized segment coordinates.
_SLOPES = {'smooth':(0,0), 'ease_in':(0,2), 'ease_out':(2,0),
           'linear':(1,1), 'hold':(0,0)}


def _require(condition, message):
    if not condition:
        raise ValueError('表情轨道 · ' + message)


def _knots(points,first,last):
    _require(type(first) is int and type(last) is int and first <= last, '源帧范围无效')
    _require(isinstance(points,(list,tuple)), '轨道应为关键点数组')
    result = []
    for point in points:
        _require(isinstance(point,dict), '关键点应为对象')
        f,v,e = point.get('frame'),point.get('value'),point.get('ease','smooth')
        _require(type(f) is int and first <= f <= last and (not result or result[-1][0]<f),
                 '请在源帧范围内按时间递增填写整数帧')
        _require(type(v) in (int,float) and -1. <= v <= 1., '控制量无效')
        _require(isinstance(e,str) and e in _SLOPES, '未知插值方式')
        result.append((f,float(v),e))
    if result and result[0][0] != first:
        result.insert(0,(first,0.,'smooth'))
    if result and result[-1][0] != last:
        result.append((last,0.,'smooth'))
    return result


def evaluate(points,frame,first,last):
    """Evaluate a panel track, including implicit neutral ends and exact cuts."""
    rows=_knots(points,first,last)
    if not rows:
        return 0.
    _require(type(frame) in (int,float) and math.isfinite(frame),'采样帧无效')
    if frame <= rows[0][0]:
        return rows[0][1]
    if frame >= rows[-1][0]:
        return rows[-1][1]
    j=bisect_right(rows,(frame,math.inf))
    a,x,ease=rows[j-1]
    b,y,_=rows[j]
    u=(frame-a)/(b-a)
    if ease=='hold':
        return x
    if ease=='smooth':
        u=u*u*(3.-2.*u)
    elif ease=='ease_in':
        u=u*u
    elif ease=='ease_out':
        u=u*(2.-u)
    return x+(y-x)*u
