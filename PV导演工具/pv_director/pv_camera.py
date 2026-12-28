"""Portable camera score. Export settings for an external camera rig."""
from copy import deepcopy
from math import isfinite

_MODES={'classic':'原有构图','action':'动作调度','track':'高速侧跟','low':'低机位仰拍',
        'inertia':'惯性追踪','world':'固定世界朝向','whip':'快速甩镜','zoom':'动态变焦',
        'path':'路径相机','impact':'动作震动','rack':'焦点切换','multicam':'同步九机位'}
_ANGLES=[
    ('front','正面',0,1,'full',57),('three_l','左前',-39,4,'full',58),('three_r','右前',39,4,'full',58),
    ('left','左侧',-90,0,'full',59),('right','右侧',90,0,'full',59),('low','低角度',22,-14,'full',39),
    ('high','俯拍',-25,32,'full',50),('rear','后方',180,2,'full',55),('half','半身',7,1,'half',72)]
_VIEWS=('full','half','front','three','eyes','side')
_TARGETS=('eyes','head','root','body','wrist_L','wrist_R','toe_L','toe_R')
_RANGES={'azimuth':(-1440.,1440.),'elevation':(-87.,87.),'roll':(-720.,720.),'lens':(20.,240.),
         'distance':(.12,100.),'aperture':(.7,256.)}
_VECTORS={'position':1.e4, 'offset':80., 'rotation':3600.}
_FIELDS={
    'multicam':'布尔值。在任一镜启用后，额外保存整段动作的九套原生相机曲线。主摄影机继续负责场景与光学。',
    'mode':'运镜模式。可单独为每一镜设置，未写时使用 world。',
    'view':'基础构图 full、half、three、front、side 或 eyes。省略时按模式选取。',
    'space':'world 用固定世界角度，body 随角色朝向，motion 按移动方向。只影响自动机位。',
    'follow':'跟随点。可用内置锚点、bone:骨名 或 object:物体名，不接受相机及相机子物体。',
    'aim':'独立瞄准点，与 follow 同样填法。默认为跟随点。rotation 优先于 aim。',
    'position':'世界 XYZ，单位 Blender 场景单位，直接指定位置，覆盖自动距离与跟随平移。',
    'rotation':'Blender 世界 XYZ 欧拉角，单位度。绕 X 轴 90 度、其余为 0 时沿 +Y 拍摄。',
    'azimuth':'水平角，0 位于 -Y，正值向 +X。单位度。',
    'elevation':'仰角位置，负值为低角度机位。单位度。',
    'roll':'围绕相机本地 Z 轴的附加旋转。单位度。',
    'distance':'自动机位至跟随点的距离，单位为角色身高。指定后允许主动裁切。',
    'offset':'自动机位的世界 XYZ 附加路径，单位为角色身高。与 position 二选一。',
    'lag':'平移与随动朝向的惯性时间，0～0.8 秒。',
    'lens':'水平 36 mm 传感器对应焦距，单位 mm。',
    'focus':'对焦目标、正距离，或在目标与目标、距离之间过渡的时间轨。默认双眼。',
    'aperture':'光圈 f 值。留空时双眼自动控制弥散圈。切焦时使用所选模式的光圈。',
    'shake':'事件数组。每个事件使用 on 自动识别，或用 at 指定镜头内时刻。strength 为强度，duration 为秒。'}
_EVENTS=('auto','attack','draw','hit','land','stop')
_ANGLE_KEYS={x[0] for x in _ANGLES}


def angles():
    return [dict(id=k,name=label,azimuth=az,elevation=el,view=view,lens=lens)
            for k,label,az,el,view,lens in _ANGLES]


def catalog():
    return dict(modes=dict(_MODES),angles=angles(),fields=dict(_FIELDS),ranges={k:list(v) for k,v in _RANGES.items()},
        targets=list(_TARGETS),events=list(_EVENTS),
        usage=['在 shots 每镜的 camera 中指定。导出轨道意图，由使用者在自己的摄影机绑定上实现。',
               '自动震动需要接收端绑定动作事件，精确命中时刻请手填 at。',
               '数值和 XYZ 可写常量或关键帧数组。每个关键帧首项是镜头内 0 到 1 的相对时间，按时间严格递增。位置轨使用连续切线，角度可展开越过 360 度。',
               'follow、aim 与 focus 支持锚点切换。focus 数值为沿光轴的场景距离。位置与朝向完全手调时请关注复检中的取景提醒。',
               'multicam 用于标记多机位需求，公开版只生成计划。'],
        examples=[
          {'mode':'track','follow':'body','lag':.09,'lens':[[0,45],[.7,58],[1,52]],
           'shake':[{'on':'auto','strength':.32,'duration':.24}]},
          {'mode':'path','follow':'root','aim':'head','offset':[[0,-.3,0,.1],[.55,.15,-.1,.2],[1,.35,0,.05]],
           'focus':[[0,'wrist_R'],[.35,'wrist_R'],[.68,'eyes'],[1,'eyes']],'aperture':3.2},
          {'mode':'world','position':[[0,-.55,-2.,1.45],[1,.16,-1.75,1.45]],'rotation':[[0,90,0,-15],[1,90,0,5]],
           'lens':54.,'focus':'eyes','shake':[{'at':.54,'strength':.4,'duration':.25}]}])


def _ok(v,msg):
    if not v:raise ValueError('运镜 · '+msg)


def _num(v,lo,hi):
    return type(v) in (int,float) and isfinite(v) and lo<=v<=hi


def _target(v):
    return isinstance(v,str) and (v in _TARGETS or (v.startswith(('bone:','object:')) and
        bool(v.split(':',1)[1].strip()) and len(v)<=128 and '\0' not in v))


def _track(key,v):
    def check(value):
        if key in _VECTORS:
            cap=_VECTORS[key]
            return isinstance(value,(tuple,list)) and len(value)==3 and all(_num(q,-cap,cap) for q in value)
        if key in ('aim','follow','focus'):
            return _target(value) or (key=='focus' and _num(value,.03,1.e5))
        return _num(value,*_RANGES[key])
    if isinstance(v,list) and v and isinstance(v[0],(list,tuple)):
        _ok(len(v)<=4096,key+' 关键帧过多')
        last=-1.
        for row in v:
            _ok(isinstance(row,(list,tuple)) and len(row)==(4 if key in _VECTORS else 2) and
                _num(row[0],0.,1.) and row[0]>last,key+' 关键帧须按 0 到 1 之间的相对时间严格递增')
            _ok(check(row[1:] if key in _VECTORS else row[1]),key+' 关键帧数值、长度或目标无效')
            last=row[0]
    else:_ok(check(v),key+' 数值或目标无效，请查看 schema')


def validate(doc):
    _ok(isinstance(doc,dict) and isinstance(doc.get('shots'),list) and doc['shots'],'需要带分镜的演出计划')
    for shot in doc['shots']:
        _ok(isinstance(shot,dict),'分镜条目应为对象')
        if 'camera' not in shot:continue
        q=shot['camera']
        _ok(isinstance(q,dict) and set(q)<=_FIELDS.keys(),'camera 需为对象，且仅含 schema 中列出的字段')
        mode=q.get('mode','world')
        _ok(isinstance(mode,str) and ((mode in _MODES and mode!='classic') or
            (mode.startswith('angle:') and mode[6:] in _ANGLE_KEYS)),'未知运镜模式 '+str(mode))
        _ok(type(q.get('multicam',False)) is bool,'multicam 开关只能填 true 或 false')
        _ok(q.get('view','full') in _VIEWS,'未知基础机位')
        _ok(q.get('space','world') in ('world','motion','body'),'空间需为 world、motion 或 body')
        _ok(_num(q.get('lag',0.),0.,.8),'惯性时间需在 0 到 0.8 秒之间')
        _ok(not ('position' in q and 'offset' in q),'绝对位置和附加路径不能同时设置')
        for k in q.keys()-{'mode','view','space','lag','shake','multicam'}:_track(k,q[k])
        ev=q.get('shake',[])
        _ok(isinstance(ev,list) and len(ev)<=128,'shake 为最多 128 组触发事件')
        for e in ev:
            _ok(isinstance(e,dict) and set(e)<={'at','on','strength','duration'} and
                (('at' in e)!=('on' in e)) and ('on' not in e or e['on'] in _EVENTS) and
                ('at' not in e or _num(e['at'],0.,1.)) and _num(e.get('strength',.5),0.,1.) and
                _num(e.get('duration',.22),.03,2.),'震动须用 on 选事件或 at 选时刻，强度 0～1，时长 0.03～2 秒')
    return True


def apply(doc,mode):
    """Return a new score. Preserve edits outside the camera subobject exactly."""
    _ok(isinstance(mode,str) and (mode in _MODES or (mode.startswith('angle:') and mode[6:] in _ANGLE_KEYS)),
        '未知模式 '+str(mode))
    result=deepcopy(doc)
    _ok(isinstance(result,dict) and result.get('shots'),'没有可用的分镜')
    for shot in result['shots']:
        if mode=='classic':shot.pop('camera',None)
        elif mode=='multicam' and shot.get('camera'):shot['camera']['multicam']=True
        else:shot['camera']={'mode':mode}
    validate(result)
    return result
