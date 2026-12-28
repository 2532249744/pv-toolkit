"""Compare resolved controls at one source frame and plan a conditional hand-off.
All tolerances below are editorial display filters in native controller units.
No change to a user's tracks, no inferred emotion and no inferred foot contact.
"""
from functools import lru_cache
from math import isfinite
import json
from .pv_acting import CHANNELS

AREAS={'eyes':'眉眼与视线','mouth':'嘴唇与下颌','body':'身体与动作','camera':'运镜与切点'}
LABELS={'inner_up':'眉头上抬','inner_down':'眉头下压','brow_up':'眉毛抬高','brow_asym':'两眉不对称',
        'eyes_wide':'上睑抬高','narrow':'眼睑收窄','lower_raise':'下睑上提','look_down':'视线下移',
        'look_up':'视线上移','look_side':'横向移视','blink':'闭眼或眨眼','steady':'眉眼保持',
        'corner_up':'嘴角上提','corner_down':'嘴角下压','mouth_open':'张口','mouth_close':'收住唇缝'}
ORDER={'eyes':['mouth','body','camera'],'mouth':['eyes','body','camera'],
       'body':['eyes','mouth','camera'],'camera':['eyes','mouth','body']}
LIDS=('upper_lid_L','upper_lid_R','lower_lid_L','lower_lid_R','05 上眼睑')
MOUTH=('corner_L','corner_R','mouth_open','mouth_width','upper_center','lower_center')
BROWS=('brow_inner','brow_lift','brow_tilt','brow_outer')
def _axis(k):
    if k=='01 嘴角' or CHANNELS.get(k,{}).get('group')=='嘴部':return 'mouth'
    if k in CHANNELS or k in ('02 左眉','03 右眉','04 视线左右','05 上眼睑','06 面颊红晕','07 鼻梁泛红','08 额前压暗','09 眉眼透显'):return 'eyes'
    return None

def _label(k):return CHANNELS.get(k,{}).get('label',k)
def _num(x):return type(x) in (int,float) and isfinite(x)
def _fmt(v):return f'{v:+.4f}'.rstrip('0').rstrip('.') if v else '0'

@lru_cache(maxsize=2)
def _book(path,stamp):
    return json.loads(path.read_bytes())

def _compare(result,old,changed):
    if isinstance(changed,str):changed=[changed]
    keys=[x for x in (changed or []) if isinstance(x,str) and _axis(x)]
    usable=isinstance(old,dict) and all(old.get(k)==result[k] for k in
                     ('frame','frames','fps','source','actor')) and isinstance(old.get('values'),dict)
    delta=[]
    if usable:
        for k,now in result['values'].items():
            was=old['values'].get(k)
            if _axis(k) and _num(now) and _num(was) and abs(now-was)>.00009:
                delta.append(dict(key=k,label=_label(k),before=was,after=now,change=round(now-was,5)))
    delta.sort(key=lambda x:(x['key'] not in keys,_axis(x['key'])!=result['focus'],-abs(x['change'])))
    return keys,delta,usable

def _cue(values,keys,delta,focus):
    # Delta selects the edited feature. The final reading selects the pose.
    motion={d['key']:d['change'] for d in delta}
    pool=motion if motion else values
    explicit=set(keys)
    candidates=[]
    def add(k,label,weight=1.):
        v=pool.get(k)
        if not motion and focus in ('mouth','eyes') and _axis(k)!=focus and k not in explicit:return
        if not _num(v) or abs(v)<(.00009 if motion or k in explicit else .07):return
        pose=values[k]
        if k=='mouth_open' and motion and v<0 and pose<=.025:
            label='mouth_close'
        elif k.startswith('blink_') and motion and v<0:
            label='steady'
        elif motion and abs(pose)<=.025:
            label='steady'
        elif isinstance(label,tuple):
            label=label[int(pose<0)]
        if not label:return
        rating=(k in explicit,_axis(k)==focus,abs(v)*weight)
        candidates.append((rating,label,k))
    for side in ('L','R'):
        for b in ('brow_inner','brow_tilt'):
            add(b+'_'+side,('inner_up','inner_down'),1.1)
        add('brow_lift_'+side,('brow_up','inner_down'))
        add('brow_outer_'+side,('brow_up','brow_asym' if abs(values.get('brow_outer_L',0)-values.get('brow_outer_R',0))>.12 else None),.7)
        add('upper_lid_'+side,('eyes_wide','narrow'))
        add('lower_lid_'+side,('lower_raise',None))
        add('blink_'+side,('blink',None),1.6)
        add('corner_'+side,('corner_up','corner_down'))
        add('eye_pitch_'+side,('look_up','look_down'))
        add('eye_yaw_'+side,'look_side')
    for name in ('02 左眉','03 右眉'):add(name,('brow_up','inner_down'),.6)
    add('05 上眼睑',('narrow','eyes_wide'))
    add('01 嘴角',('corner_up','corner_down'))
    add('yaw','look_side');add('04 视线左右','look_side')
    add('pitch',('look_up','look_down'))
    add('mouth_open',('mouth_open','mouth_close'))
    if not candidates:return 'steady',None
    _,cue,k=max(candidates,key=lambda t:t[0])
    if k.startswith('brow_') and cue!='steady':
        a,b=k[:-1]+'L',k[:-1]+'R'
        # A unilateral adjustment that RESTORES symmetry isn't an asymmetry.
        if abs(values.get(a,0)-values.get(b,0))>.18 and abs(pool.get(a,0)-pool.get(b,0))>.12:
            cue='brow_asym'
    return cue,k

def _edit_label(cue,k,change,final):
    # Comparing versions of one frame says nothing about playback direction.
    if k=='mouth_open':
        return ('张口减小，仍有开度' if final>.025 else '张口接近零') if change<0 else '张口增大'
    if k.startswith('blink_') and change<0:return '闭眼量减小'
    if cue=='steady':return _label(k)+'已调整'
    if k in ('corner_L','corner_R','01 嘴角'):
        return ('嘴角下压减弱' if change>0 else '嘴角下压加深') if final<0 else ('嘴角上扬减弱' if change<0 else '嘴角上扬增加')
    if change*final<0:return _label(k)+'向中性收回'
    return LABELS[cue]

def _window(result,tracks,key):
    f=result['frame'];shot=result['shot'];radius=max(1,round(.14*result['fps']))
    first=max(shot['start'],f-radius);end=min(shot['end'],f+radius)
    # The local peak is the largest inter-frame change, not a pose maximum.
    def peak(keys):
        best=None
        for k in keys:
            a=tracks.get(k)
            if a is None or len(a)!=result['frames']:continue
            for j in range(first,end):
                if not (_num(a[j]) and _num(a[j-1])):continue
                d=abs(a[j]-a[j-1])
                if d>=.015 and (not best or (d,-abs(j+1-f))>(best[0],-abs(best[1]-f))):
                    best=(d,j+1,k)
        return None if not best else dict(frame=best[1],key=best[2],label=_label(best[2]),step=round(best[0],5))
    upper=peak([key] if key and _axis(key)=='eyes' and key in tracks else
               ['yaw','pitch','brow_inner_L','brow_inner_R','brow_lift_L','brow_lift_R',*LIDS])
    lips=peak(MOUTH)
    together=bool(upper and lips and upper['frame']==lips['frame'])
    cuts=[]
    if shot['index']>1 and f-shot['start']<=radius:cuts.append([shot['start']-1,shot['start']])
    if shot['end']<result['frames'] and shot['end']-f<=radius:cuts.append([shot['end'],shot['end']+1])
    frames=set(result['check_frames'])|{first,end}
    for event in (upper,lips):
        if event:frames.add(event['frame'])
    for cut in cuts:frames.update(cut)
    return dict(start=first,end=end,eyes=upper,mouth=lips,same_step=together,near_cuts=cuts),sorted(frames)

def _references(*groups):
    return list(dict.fromkeys(x for g in groups for x in g))

def _clue(cue,focus,area):
    # An adjustment to the lead should visibly change the supporting note even
    # if the director's intention is fixed.
    if focus=='eyes':
        cluster={'inner_up':'lift','brow_up':'lift','inner_down':'press','brow_asym':'asym','eyes_wide':'open',
                 'lower_raise':'lid','narrow':'lid','look_side':'shift','look_down':'down','look_up':'up','blink':'blink'}.get(cue)
        cues={
          'lift':('让抬眉先被看清，再判断是否还需要开口。','检查肩是否也一起耸起。','保住眉上留白，别让抬眉撞上切点。'),
          'press':('眉头已经压下，先保持唇线，避免嘴角再次强调。','先看颈肩是否也在同一拍绷紧。','先保留眉弓和双眼的可见区。'),
          'asym':('不要把单侧眉差原样复制到同侧嘴角。','保留原头倾，先查是否把两眉差异抹平。','从当前角度确认两侧眉形都读得出。'),
          'open':('放大眼裂不必同时张大嘴。','查头部后仰是否把眼睛带出画面。','眼裂变化时先让双眼处于焦内。'),
          'lid':('先保住现有嘴角，确认下睑和唇线没有一起挤满。','查低头时上睑是否再被刘海压住。','按交付尺寸检查虹膜是否仍能读清。'),
          'shift':('移视时先让嘴部保持原节奏。','先对照视线转换和转头有没有被绑在同一拍。','沿视线方向留出目标空间。'),
          'down':('先看视线落定再决定唇缝是否变化。','检查是否又低了一次头，叠加后会遮眼。','看下视时眼睛是否被前发遮住。'),
          'up':('先保留下颌，别把抬眼做成仰头张口。','查下巴是否随视线抬得过早。','在抬眼落点看眼白和眉上空间。'),
          'blink':('等重新睁眼后再判断是否需要第二个嘴部重音。','眨眼期间用肩线和重心延续动作。','核对闭眼前和睁眼后的视线目标。')}
        if cluster and area in ('mouth','body','camera'):return cues[cluster][('mouth','body','camera').index(area)]
    if focus=='mouth' and area=='eyes':
        return {'corner_up':'先看下睑是否已有笑意，再决定要不要加眉动。','corner_down':'嘴角已下压，试一次眉头不跟着压的版本。',
                'mouth_open':'确认注视目标，避免张口时双眼也机械放大。','mouth_close':'唇线收住时先留住眼神落点。'}.get(cue,'')
    return ''



def enrich(r,doc,trace,tracks,current,high,path,*,previous,changed):
    book=_book(path,path.stat().st_mtime_ns)
    r['actor']=str(doc.get('source',''))
    keys,delta,usable=_compare(r,previous,changed)
    f=r['frame'];focus=r['focus'];values=r['values'];adv=r['advice']
    cue,key=_cue(values,keys,delta,focus)
    label=LABELS[cue]
    if cue=='steady' and delta:label='局部控制变化'
    if key and delta:
        source=next(d for d in delta if d['key']==key)
        label=_edit_label(cue,key,source['change'],source['after'])
    if r['blink_protected'] and max(values.get('blink_L',0),values.get('blink_R',0))>=.8:
        cue='blink';label='闭眼保护'
    if delta:
        d=delta[0]
        reason=f"{d['label']} {_fmt(d['before'])} → {_fmt(d['after'])}。"
        if len(delta)>1:reason+=f"同帧共 {len(delta)} 项终值变化。"
        basis='同帧对比'
    elif usable:
        basis='同帧复查'
        reason='当前帧的可比终值没有变化。'
        if keys:reason+='若刚改过参数，检查写入帧、通道开关与限幅。'
    else:
        basis='当前读数'
        reason=(f"{_label(key)} {_fmt(values[key])}。" if key else '尚无可比的同帧读数。')
        if previous is not None:reason+='帧、角色或数据来源变化，已重置对照。'
    if key and not delta:
        label=(_label(key)+' '+_fmt(values[key])) if cue!='blink' else label
    if not delta and not key and keys:label=_label(keys[0])+'待核对'
    timing,frames=_window(r,tracks,key)
    branch=book.get('links',{});state=branch.get('cues',{}).get(cue,{})
    intent=branch.get('intents',{}).get(r['intent_id'],{})
    lock=r['locked'];voice=r['dialogue'];guard=r['blink_protected'];missing=r['missing']
    active_steps=r['clips'];shot=r['shot']
    limit=bool(high);hold=[]
    unresolved=bool(missing or not current)
    if not current:hold.append('尚无可信动作排程。先核对动作和镜头总长。')
    if unresolved:
        adv['body']=('缺少'+'、'.join(missing)+'原动作。保留空位，不补演。' if missing else
                     '当前动作无法确认。先检查原片段、片长和混合区间。')
        adv['timing']='先确定已有动作的边界，缺失段的重音和落点留空。'
        if not guard:adv['eyes']='先保持当前视线，不能假定身体反应已发生。'
        if not voice and not limit:adv['mouth']='保持当前唇形，暂不按尚未确认的动作设计换气或收唇。'
        if not lock:adv['camera']='核对已有镜头的取景，不把待补动作当作运镜依据。'
        if not missing:r['check']='先核对原动作排程，再判断眉眼、口型和重心的关系。'
    if lock and not unresolved:
        r['check']='保持原有机位和切点，按原速核对视线落点与可见的身体反应。'
    elif voice and not unresolved:
        r['check']='保留原口型与下颌节奏。按台词逐句检查眉眼变化有没有抢走发音重音。'
    if voice and lock:r['check']+=' 同时保护对白节奏和现有机位。'
    turns=timing['near_cuts']
    if voice:hold.append('保留对白发音、唇形与下颌节拍。')
    if lock:hold.append('机位锁定，保留构图、焦距和切点。')
    if missing:hold.append('缺少'+'、'.join(missing)+'原动作，保留空位。')
    if guard:hold.append('眨眼保护期间不补偿眼动。')
    if high:hold.append('嘴角接近极限，先查同向叠加。')
    if turns:
        a,b=turns[0];cut_note=f'对照 F{a} 与 F{b} 的视线落点和动作方向。'
    else:cut_note=''
    if cut_note:
        r['check']=cut_note+r['check']
        if f'F{turns[0][0]}' not in adv['timing']:adv['timing']+=cut_note
    if timing['same_step']:
        beat=timing['eyes']['frame']
        mark=f"F{beat} 眉眼与嘴部的局部最大变化同帧。"
        r['observations'].append(mark)
        if not voice:reason+=mark+'若非同一重音，先让其中一处保持。'
    if not r['intent_id']:
        reason+='未指定情境，先核对目标和时序。'
    if key and key in keys and key in values and delta and cue=='brow_asym':
        reason+='先从主机位判断左右差异是否有意。'
    if r['intent_id'] and not missing:
        reason+='以「'+r['intent']+'」为目标，先做一处对照。'
    order=ORDER[focus]
    out=[]
    for area in order:
        common=state.get(area,{})
        choice=intent.get(area,{}) or common
        hint=choice.get('do',adv[area])
        when=choice.get('when',adv['timing'])
        avoid=choice.get('avoid','不要同时把眉眼、嘴型和身体推到极值。')
        check=choice.get('check',r['check'])
        refs=choice.get('sources',r['sources'])
        lead=_clue(cue,focus,area) if intent else ''
        fixed=False
        status='核对'
        if area=='mouth' and (limit or voice):
            hint=adv['mouth'];fixed=True
            status='保留' if voice else '先核对'
            when='只在无词气口比较。' if voice else '先看修改前、当前和离开峰值的三帧。'
            avoid='别改写发音或用动作覆盖口型。' if voice else '不要把合成后的终值填回手调轨。'
            check='按录音核对起音、闭唇音和收音。' if voice else '分开查基础嘴角、情绪贡献与左右手调。'
            refs=['S3'] if voice else []
        elif area=='camera' and lock:
            hint=adv['camera'];fixed=True;status='保留'
            when=cut_note or '在现有构图内检查表情最明显的一拍。'
            avoid='不要改变相机、焦距、切点或跟随关系。'
            check='看视线落点、唇线和肩部是否在原画幅里读得清。'
            refs=[]
        elif area=='eyes' and guard:
            hint=adv['eyes'];fixed=True;status='保留'
            when='先看闭合前，再看重新睁开时。'
            avoid='不要放大眼球偏移去抵消保护。'
            check='睁眼后的视线是否仍指向原目标。';refs=['S4','S5']
        elif area=='body' and (missing or not current):
            fixed=True;status='待补' if missing else '待核对'
            hint=adv['body'];when='先核对当前动作段和缺口边界。'
            avoid='不把待机、换镜或定格当成缺少的原动作。'
            check='确认真实素材和支撑脚后再接下一拍。';refs=[]
        elif unresolved and area in ('mouth','camera','eyes'):
            fixed=True;status='保留'
            hint=adv[area]
            when='在已有片段内检查，缺失的节拍留空。'
            avoid='不要假定动作已经完成。';check='反应是否对得上已存在的动作。';refs=[]
        if not fixed:
            if not intent and not common:hint=adv[area]
            if lead:
                # Give priority to the actual changed control. Intent fine-tunes
                # the response instead of replacing that evidence.
                if delta and area=='mouth' and not timing['same_step']:
                    hint=lead+hint
                else:when=lead+when
            if area=='body' and current and not missing:
                check='核对 '+ ' / '.join(x['clip'] for x in current)+' 的原动作。'+check
                if intent:avoid+='缺少对应片段就标为待补，不补演。'
            if area=='camera' and not lock:
                if shot['view']=='full':
                    check='当前全身景别，先按成片尺寸判断眉眼是否可辨。'+check
                elif shot['view']=='eyes':
                    check='眼部近景，先确认嘴和手是否在画内。'+check
            if area=='camera':
                if cut_note:when=cut_note+when
                if r['effects']:check+='对照特效进出，检查遮脸与眼神光。'
            elif area=='body':
                if len(current)>1 or any(x['start']==f and f>1 for x in current):
                    when='接点先看支撑脚和重心。'+when
                if any(s.get('kind')=='run' for s in current) and r['root_mode']=='in_place':
                    check='原地跑只确认步态，不据此判断世界位移。'+check
            elif area=='eyes':
                issues=[i for i in trace['issues'] if i['region'] in ('眼睑','视线')]
                if issues:check=issues[0]['advice']+check
            elif area=='mouth' and timing['same_step']:
                when=f'F{beat} 有共同重音。先试保留原嘴形。'+when
            if any(d for d in delta if _axis(d['key'])==area):
                status='已调整'
                check='这层也有同帧变化，先比较修改前后，再决定是否追加。'+check
            adv[area]=hint+' '+when
        if area=='camera' and cut_note and cut_note not in when:when=cut_note+when
        out.append(dict(area=area,title=AREAS[area],action=hint,when=when,avoid=avoid,
                        check=check,sources=list(refs),state=status))
    primary=next((x for x in out if x['state']=='待补'),None)
    if not primary:primary=next((x for x in out if x['state']=='先核对'),None)
    if not primary:primary=next((x for x in out if x['state']=='核对'),out[0])
    if primary['state']=='核对':primary['state']='先试'
    heading=label+' · '+primary['state']+primary['title']
    if unresolved:heading=adv['body']
    if not hold:hold.append('先只试一项，其他轨道保持原值，按原速前后对照。')
    r['sources']=sorted(_references(r['sources'],*[i['sources'] for i in out]),key=lambda k:int(k[1:]))
    r['coordination']=dict(cue=cue,label=label,basis=basis,headline=heading,delta=delta,next=out,
                           hold=hold,frames=frames,reason=reason,source_file=str(path),
                           window=timing,priority=primary['area'],compared=usable,
                           blocker=adv['body'] if unresolved else None)
    if guard and focus=='eyes' and not unresolved:
        r['coordination']['reason']+=' 眨眼保护期间只对照前后，避免额外眼动。'
    return r
