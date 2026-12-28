"""Non-destructive Blender performance layer in source time. Pure Python schema; NumPy only when compiling."""
from copy import deepcopy
from math import isfinite
import random
import re
from . import face as legacy, eye_emotion, eye_motion, face_tracks
from .plan import require

CHANNELS=deepcopy(legacy.CHANNELS)
def _entry(key,label,group,low=-1.,high=1.,pair=False):
    for side in ('L','R') if pair else ('',):
        k=key+'_'+side if side else key
        name=({'L':'左','R':'右'}.get(side,''))+label
        mirror=key+'_'+('R' if side=='L' else 'L') if side else key
        CHANNELS[k]=dict(label=name,group=group,min=low,max=high,mirror=mirror)
for key,label,group in [
    ('brow_inner','内眉','眉毛'),('brow_outer','眉尾','眉毛'),
    ('lid_inner','内眼角','眼睑'),('lid_outer','外眼角','眼睑'),('blink','闭眼','眼睑'),
    ('corner_wide','嘴角横移','嘴部'),('lip_upper','上唇','嘴部'),('lip_lower','下唇','嘴部'),('lip_curl','唇卷曲','嘴部'),
    ('eye_yaw','眼水平','视线'),('eye_pitch','眼垂直','视线')]:
    _entry(key,label,group,0. if key=='blink' else -1.,pair=True)
for key,label,group in [
    ('mouth_shift','嘴部横移','嘴部'),('upper_center','上唇中央','嘴部'),('lower_center','下唇中央','嘴部'),
    ('pout','噘嘴','嘴部'),('jaw_side','下颌横移','嘴部'),('tongue','舌位','嘴部'),
    ('yaw','双眼水平','视线'),('pitch','双眼垂直','视线'),('converge','双眼会聚','视线')]:
    _entry(key,label,group)

FACE_CHANNELS=tuple(CHANNELS)
_OPTICAL=('pupil','spark')
_entry('pupil','瞳孔直径','眼部光学',.75,1.25)
_entry('spark','眼神光强度','眼部光学',0.,1.5)
for key in _OPTICAL:CHANNELS[key]['default']=1.

def optics_defaults():
    """Pure Python counterpart to the Blender shader settings. Return a fresh copy."""
    return dict(enabled=True,pupil=.76,reflection=.76,sheen=.42,native_glint=.47,
                iris_depth=.53,lid_shadow=.48,caustics=.53,refraction=.42,
                glint_x=0.,glint_y=0.,glint_size=1.,glint_color='#FFF5E5',glint_shape='oval')

_OPT_RANGES={k:[0.,1.] for k,v in optics_defaults().items() if type(v)==float}
_OPT_RANGES.update(glint_size=[.4,1.8],glint_x=[-.4,.4],glint_y=[-.4,.4])
_SHAPES=('oval','round','diamond','star')

def validate_optics(options):
    cfg=optics_defaults()
    require(isinstance(options,dict) and set(options)<=set(cfg),'optics 字段无效，请检查 schema')
    cfg.update(options)
    require(type(cfg['enabled']) is bool,'optics.enabled 开关需要布尔值')
    for k,(lo,hi) in _OPT_RANGES.items():
        require(_within(cfg[k],lo,hi),f'optics.{k} 需要 {lo:g} 至 {hi:g} 的数值')
    require(cfg['glint_shape'] in _SHAPES,'optics.glint_shape 需要 oval、round、diamond 或 star')
    color=cfg['glint_color']
    require(isinstance(color,str) and re.fullmatch(r'#[0-9a-fA-F]{6}',color),'optics.glint_color 需要 #RRGGBB 色值')
    return cfg

def _both(**values):
    return {k+'_'+s:v for k,v in values.items() for s in 'LR'}
POSES={r['name']:r['values'] for r in legacy.poses(CHANNELS,{})}
POSES.update({
 '温柔':dict(_both(corner=.31,lower_lid=.28,brow_inner=.12,upper_lid=-.09)),
 '悲伤':dict(_both(brow_inner=.83,brow_outer=-.46,corner=-.53,upper_lid=-.42,lower_lid=-.08),pitch=-.32),
 '坚定':dict(_both(brow_inner=-.79,brow_outer=.47,lower_lid=.36,upper_lid=-.12,corner=-.08),pitch=.13,mouth_width=-.14),
 '震惊':dict(_both(brow_lift=.72,upper_lid=.57,lower_lid=-.24),mouth_open=.72),
 '专注':dict(_both(brow_inner=-.35,upper_lid=-.14,lower_lid=.14),pitch=-.10),
 '迟疑':dict(brow_inner_L=.36,brow_lift_R=-.11,yaw=-.30,mouth_open=.21,corner_L=-.13),
 '眨眼':_both(blink=1.),'左眨眼':{'blink_L':1.},'右眨眼':{'blink_R':1.},
 '望向左侧':dict(yaw=.56), '望向右侧':dict(yaw=-.56),
 '开口 A':dict(mouth_open=.8,mouth_width=.12,upper_center=.15),
 '展唇 I':dict(mouth_open=.25,mouth_width=.76),
 '收唇 U':dict(mouth_open=.23,mouth_width=-.73,pout=.75),
 '半开 E':dict(mouth_open=.45,mouth_width=.45),
 '圆唇 O':dict(mouth_open=.62,mouth_width=-.6,pout=.55)})
STYLES={'auto':'按动作演出','quiet':'自然克制','warm':'温柔','sad':'悲伤','resolve':'坚定',
        'focus':'专注','fear':'惊惧','surprise':'惊讶','manual':'仅手调'}
_PARTS=('performance','face')

def defaults():
    return dict(
        performance=dict(enabled=True,style='auto',intensity=1.,blink=.74,saccades=.55,lids=.60,seed=17,cues=[]),
        face=dict(enabled=True,strength=1.,tracks={},poses=[]))

def catalog():
    from . import pv_camera
    return dict(ok=True,version='1.24',camera=pv_camera.catalog(),channels=CHANNELS,poses=POSES,styles=STYLES,
                defaults=dict(defaults(),optics=optics_defaults()),
                optics=dict(ranges=deepcopy(_OPT_RANGES),glint_shape=list(_SHAPES),glint_color='#RRGGBB',
                    tracks=list(_OPTICAL),enabled_if_missing=False,
                    note='43 个面部控制与 2 条光学轨分开写入。face.tracks.pupil 是直径倍率，spark 是眼神光倍率，均以 1 为中性值。optics.pupil 随计划传给目标绑定。仅手调时可通过关键帧和自定义组合直接控制。'),
                note='表演提示按源帧指定峰值，前后时间以秒计。自由轨是对基础表演的增量，手调优先。口型是可编排的姿势。')

def settings(doc):
    spec=defaults()
    for k in _PARTS:
        if k not in doc:
            spec[k]['enabled']=False
            continue
        src=doc[k]
        require(isinstance(src,dict) and set(src)<=set(spec[k]),k+' 字段无效，请检查 schema')
        spec[k].update(deepcopy(src))
    spec['optics']=validate_optics(doc.get('optics',{'enabled':False}))
    return spec

def _within(v,lo,hi):
    return type(v) in (int,float) and isfinite(v) and lo<=v<=hi

def validate(doc,total):
    spec=settings(doc)
    perf,face=[spec[k] for k in _PARTS]
    for key in _PARTS:
        obj=spec[key]
        require(type(obj['enabled']) is bool,key+' 开关需要布尔值')
        for k,v in obj.items():
            if k in ('enabled','style','seed','cues','tracks','poses'):continue
            require(_within(v,0.,1.5 if k=='intensity' else 1.),key+'.'+k+' 数值越界')
    require(isinstance(perf['style'],str) and perf['style'] in STYLES,'未知表演风格')
    require(type(perf['seed']) is int and 0<=perf['seed']<=999999,'随机种子为 0 至 999999 的整数')
    require(type(total) is int and total>0,'缺少演出长度')
    def check(k,v):
        require(isinstance(k,str) and k in CHANNELS and _within(v,CHANNELS[k]['min'],CHANNELS[k]['max']),'表演通道或数值无效 '+str(k))
    names=set(POSES)
    require(isinstance(face['poses'],list) and len(face['poses'])<=64,'最多保存 64 个自定义姿势')
    for pose in face['poses']:
        require(isinstance(pose,dict) and set(pose)=={'name','values'},'姿势需 name 和 values')
        name=pose['name']
        require(isinstance(name,str) and 0<len(name.strip())<=32 and name not in names and name==name.strip(),'姿势名称为空、重复或过长')
        names.add(name)
        require(isinstance(pose['values'],dict) and pose['values'],'自定义姿势需要通道')
        for k,v in pose['values'].items():check(k,v)
    require(isinstance(face['tracks'],dict),'自由表情轨须为字典')
    for k,track in face['tracks'].items():
        require(k in CHANNELS and isinstance(track,list),'未知表演轨 '+str(k))
        last=0
        for pt in track:
            require(isinstance(pt,dict) and {'frame','value'}<=set(pt)<={'frame','value','ease'},'自由轨需要 frame 和 value')
            last2=pt['frame']
            require(type(last2) is int and last<last2<=total and pt.get('ease','smooth') in legacy.EASING,k+' 关键帧未递增、越界或缓动非法')
            last=last2
            check(k,pt['value'])
    cues=perf['cues']
    require(isinstance(cues,list) and len(cues)<=4096,'表演提示应为列表，最多4096项')
    for cue in cues:
        require(isinstance(cue,dict) and {'frame','pose'}<=set(cue)<={'frame','pose','amount','attack','hold','release'},'每条表演提示应有 frame 和 pose')
        require(isinstance(cue['pose'],str) and cue['pose'] in names,'找不到表演姿势 '+str(cue['pose']))
        require(type(cue['frame']) is int and 1<=cue['frame']<=total,'表演峰值帧超出时间线')
        for k,cap in [('amount',1.5),('attack',5),('hold',30),('release',5)]:
            require(_within(cue.get(k,0),0,cap),'提示参数越界 '+k)

def _moods(plan):
    states=[]
    for seg in plan['segments']:
        mood=seg.get('mood','neutral')
        require(mood in eye_emotion._PRESETS,'未知情绪标签 '+str(mood))
        states.append(dict(frame=(seg['start']+seg['end'])//2,mood=mood,amount=.54))
    return states

def _envelope(frames,peak,fps,attack,hold,release):
    import numpy as np
    up=max(0,round(fps*attack))
    down=max(0,round(fps*release))
    tail=peak+round(fps*hold)
    start=max(1,peak-up)
    end=min(frames,tail+down)
    x=np.arange(start,end+1)
    u=np.minimum(1.,np.minimum(1+(x-peak)/max(1,up),1+(tail-x)/max(1,down)))
    return slice(start-1,end),u*u*(3-2*u)

def _apply(cues,bank,arrays,fps,n,gain,*,_capture=None):
    for index,cue in enumerate(cues):
        a=cue.get('attack',.18)
        h=cue.get('hold',.16)
        r=cue.get('release',.28)
        amount=gain*cue.get('amount',1.)
        for k,v in bank[cue['pose']].items():
            if k in _OPTICAL:continue
            region,t=_envelope(n,cue['frame'],fps,a,h,r)
            arrays[k][region]+=v*amount*t
        if _capture:_capture('cue',arrays,index,cue)

def _automatic_blinks(arrays,n,fps,amount,seed,cuts):
    if not amount:return []
    rng=random.Random(seed+512)
    at=round(fps*rng.uniform(1.15,2.10))
    times=[]
    while at<=n-round(fps*.24):
        if any(abs(at-cut)<fps*.17 for cut in cuts):at+=round(.27*fps)
        if at>n-round(fps*.23):break
        count=1+int(rng.random()<.15 and amount>.6)
        for j in range(count):
            t=at+round(j*.34*fps)
            if t>n-round(fps*.23):break
            area,x=_envelope(n,t,fps,.077,.032,.12)
            for side in ('L','R'):arrays['blink_'+side][area]+=x
            times.append(t)
        at+=round(fps*(rng.uniform(2.25,4.7)*.74/max(.08,amount)))
    return times

def _manual(dest,face,n):
    import numpy as np
    if not face['enabled'] or not face['strength']:return
    # Use the 1.7 editor's endpoint and easing rules. Compile a track once.
    for key,points in face['tracks'].items():
        if not points or key not in dest:continue
        # Sample optical multipliers around 1 with the same neutral endpoints
        # as the geometry curves, leaving source keys and their ease untouched.
        neutral=CHANNELS[key].get('default',0.)
        if neutral:points=[dict(pt,value=pt['value']-neutral) for pt in points]
        knots=face_tracks._knots(points,1,n)
        vals=np.zeros(n)
        for (a,x,e),(b,y,_) in zip(knots,knots[1:]):
            u=np.linspace(0.,1.,b-a+1)
            if e=='hold':u[:-1]=0.
            if e=='smooth':u=u*u*(3-2*u)
            if e=='ease_in':u*=u
            if e=='ease_out':u=u*(2-u)
            vals[a-1:b]=x+(y-x)*u
        if len(knots)==1:vals[0]=knots[0][1]
        # Full manual strength replaces procedural offsets on that channel only.
        dest[key]=dest[key]*(1-face['strength'])+(vals+neutral)*face['strength']

_EYE_POSES={'温柔':'warm','左侧浅笑':'warm','藏住笑意':'warm','悲伤':'sad','疲惫':'sad',
            '坚定':'resolve','克制的怒意':'resolve','震惊':'fear','忽然一愣':'surprise',
            '专注':'focus','疑惑':'focus','迟疑':'focus'}

def _eye_curves(result,perf,face,bank,feelings,fps,n,scale,*,_capture=None):
    """Shared iris performance in source seconds. Visibility remains per eye in the target rig."""
    import numpy as np
    curves={k:np.ones(n) for k in _OPTICAL}
    pupil,spark=curves.values()
    if feelings:
        pupil+=scale*np.array([v['diameter'] for v in feelings])
        spark+=scale*np.array([v['spark']-1. for v in feelings])
        # Old eye response: smooth, seeded, non-synchronous drift. Never
        # read shot exposure or mistake a closed lid for a dark room.
        t=np.arange(n)/fps
        phase=(perf['seed']*2.39996323)%(2.*np.pi)
        drift=.013*np.sin(2.097*t+phase+.23*np.sin(.677*t))+.005*np.sin(3.43*t-.63*phase)
        fade=np.minimum(1.,np.minimum(t,t[-1]-t)/.25)
        speed=np.hypot(np.diff(result['yaw'],prepend=result['yaw'][0]),
                       np.diff(result['pitch'],prepend=result['pitch'][0]))*fps
        scan=np.minimum(1.,speed/2.)
        closed=np.clip(np.minimum(result['blink_L'],result['blink_R']),0.,1.)
        aperture=np.clip((result['upper_lid_L']+result['upper_lid_R']
                         -result['lower_lid_L']-result['lower_lid_R'])*.5,-1.,1.)
        pupil+=fade*(scale*drift-.019*scan-.014*aperture)
        spark+=fade*(.12*aperture-.075*scan)
        # Focus tightens faster than it recovers. Hold the slow component
        # during a shared closure. Keep its state continuous across shot cuts.
        for i in range(1,n):
            tau=.105 if pupil[i]<pupil[i-1] else .32
            pupil[i]=pupil[i-1]+(pupil[i]-pupil[i-1])*(1.-closed[i])*(-np.expm1(-1./(fps*tau)))
    if _capture:_capture('optical',curves)
    if perf['enabled']:
        for index,cue in enumerate(perf['cues']):
            pose=cue['pose']
            mood=_EYE_POSES.get(pose)
            targets=bank[pose]
            if not mood and not any(k in targets for k in _OPTICAL):continue
            region,t=_envelope(n,cue['frame'],fps,cue.get('attack',.18),cue.get('hold',.16),cue.get('release',.28))
            mix=np.minimum(1.,t*perf['intensity']*cue.get('amount',1.))
            if mood:
                state=eye_emotion._PRESETS[mood]
                targets={'pupil':1.+state['diameter'],'spark':1.+state['spark']}
            for k in _OPTICAL:
                if k in targets:curves[k][region]+=(targets[k]-curves[k][region])*mix
            if _capture:_capture('optical_cue',curves,index,cue)
    # Manual optical keys have the final say, including a zero reflection.
    _manual(curves,face,n)
    if _capture:_capture('optical_manual',curves)
    return curves

def compile_plan(plan,*,_capture=None):
    """Populate a resolved timeline; never add baked tracks to the editable source."""
    import numpy as np
    if 'optics' in plan:plan['optics']=validate_optics(plan['optics'])
    if not set(plan).intersection(_PARTS):return
    n,fps=plan['frames'],plan['fps']
    validate(plan,n)
    spec=settings(plan)
    plan.update({k:spec[k] for k in _PARTS})
    if not any(plan[k]['enabled'] for k in _PARTS):return
    perf,face=plan['performance'],plan['face']
    auto=perf['enabled'] and perf['style']!='manual'
    scale=perf['intensity'] if perf['enabled'] else 0.
    bank=dict(POSES)
    bank.update((r['name'],r['values']) for r in face['poses'])
    result={k:np.zeros(n) for k in FACE_CHANNELS}
    feelings=None
    times=[];cues=[];states=[]
    mood=perf['style']
    if auto and scale:
        states=_moods(plan)
        if mood!='auto':
            if mood=='quiet':scale*=.42
            else:
                states=[dict(frame=f,mood=mood,amount=.84) for f in sorted(set([min(n,1+round(.46*fps)),max(1,n-round(.45*fps))]))]
                if mood in ('sad','resolve','warm','focus'):
                    labels={'sad':'悲伤','resolve':'坚定','warm':'温柔','focus':'专注'}
                    cues=[dict(frame=min(n,1+round(.46*fps)),pose=labels[mood],amount=.64,attack=.46,
                          hold=max(0.,n/fps-.94),release=.44)]
        _apply(cues,bank,result,fps,n,scale)
        # Optional local observers sample the actual intermediate curves. Nothing is
        # attached to the plan or shared by concurrent compilations.
        if _capture:_capture('style',result)
        feelings=eye_emotion.sample(1,n,fps,states,min(1.5,scale))
        def v(name):return np.array([r[name] for r in feelings])
        for side in 'LR':
            result['upper_lid_'+side]-=v('upper')*1.15
            result['lower_lid_'+side]+=v('lower')*1.35
            result['brow_inner_'+side]+=v('brow_worry')-v('brow_focus')+.33*v('brow_soft')
            result['brow_outer_'+side]+=v('brow_focus')*.6-v('brow_worry')*.85
            result['brow_lift_'+side]+=v('brow_up')
        if _capture:_capture('emotion',result)
        times=_automatic_blinks(result,n,fps,perf['blink'],perf['seed'],[s['start'] for s in plan['shots']])
        if _capture:_capture('blink',result)
    if auto and scale:
        angles=np.asarray(list(eye_motion._angles(1,n,fps,dict(seed=perf['seed'],saccades=perf['saccades']*scale))))
        result['yaw']+=angles[:,0]/10
        result['pitch']+=angles[:,1]/9
        if _capture:_capture('scan',result)
    _manual(result,face,n)
    if _capture:_capture('manual',result)
    if perf['enabled']:_apply(perf['cues'],bank,result,fps,n,perf['intensity'],_capture=_capture)
    # Explicit single-eye blinks and automatic closures both suppress extra gaze.
    shut=np.maximum(result['blink_L'],result['blink_R'])
    guard=np.asarray(eye_motion._blink_guard([(v,0) for v in shut],fps))
    for k in ('yaw','pitch','eye_yaw_L','eye_yaw_R','eye_pitch_L','eye_pitch_R','converge'):result[k]*=guard
    if _capture:_capture('guard',result)
    if auto and scale:
        for side in 'LR':
            track=result['pitch']+result['eye_pitch_'+side]
            follow=.77*track+.23*np.r_[track[0],track[:-1]]
            for k,amp in [('upper_lid_',.54),('lower_lid_',.32)]:
                if not (face['enabled'] and face['strength'] and face['tracks'].get(k+side)):
                    result[k+side]+=perf['lids']*amp*follow*guard
    if _capture:_capture('lids',result)
    if spec['optics']['enabled']:
        result.update(_eye_curves(result,perf,face,bank,feelings,fps,n,scale,_capture=_capture))
    for k,vv in result.items():
        bounds=CHANNELS[k]
        result[k]=np.clip(vv,bounds['min'],bounds['max'])
    plan['performance_tracks']={k:np.round(v,7).tolist() for k,v in result.items()}
    plan['performance_report']=dict(channels=len(result),active=[k for k,v in result.items() if np.ptp(v)>1.e-6 or abs(v[0]-CHANNELS[k].get('default',0.))>1.e-6],
        style=mood,ensemble=cues,blinks=times,custom_count=len(perf['cues']),manual=sorted(face['tracks']))
