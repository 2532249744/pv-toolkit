"""Cross-read visible events and optional camera / performance tracks.
All thresholds select inspection points. They are not beauty or engagement scores.
"""
from math import acos, degrees, dist, hypot
from statistics import median
from .pv_sight import GUIDES, read


def _eye(r):
    return any(x['usable'] for x in r['face']['eyes'].values())


def _lip(r):
    return r['face']['mouth']['usable']


def _head(r):
    b=r['boxes'].get('head')
    return b[3]-b[1] if b else None


def _angle(a,b):
    d=sum(x*y for x,y in zip(a,b))
    return degrees(acos(max(-1,min(1,d/(hypot(*a)*hypot(*b) or 1)))))


def _movement(a,b):
    c=a['camera'];d=b['camera']
    if c and d and c.get('forward') and d.get('forward'):
        return (_angle(c['forward'],d['forward']),dist(c['location'],d['location']),abs(c['lens']-d['lens']))
    return None


def _peak(seq,key,threshold):
    choices=[(r['face'][key],-r['frame']) for r in seq if r['face'][key] is not None]
    if choices:
        value,f=max(choices)
        if value>=threshold:return -f


def _duration(seq,fps):
    return (seq[-1]['frame']-seq[0]['frame']+1)/fps


def _beat(seq,fps,exact):
    start,end=seq[0],seq[-1]
    def extent(key):return [key(start),key(end)]
    def first(test):return next((r['frame'] for r in seq if test(r)),None)
    def peak_speed(r):
        return (r['motion']['subject'] or {}).get('speed') or 0
    pairs=seq[1:] if exact else []
    speeds=[r for r in pairs if peak_speed(r)]
    speed=max(speeds,key=peak_speed) if speeds else None
    heads=extent(_head)
    lenses=extent(lambda r:(r['camera'] or {}).get('lens'))
    travel=[v for a,b in zip(seq,pairs) if (v:=_movement(a,b)) is not None]
    cams=[r['motion']['background'] for r in pairs if r['motion']['background'] and r['motion']['background']['source']!='periphery']
    notes=[]
    if all(heads):
        notes.append('头部投影高占画高 %.0f%% → %.0f%%'%(heads[0]*100,heads[1]*100))
    if all(lenses):notes.append('工程焦距 %.1f → %.1f mm'%tuple(lenses))
    if travel and len(travel)==len(pairs):
        notes.append('视轴累计转动 %.1f°，机位走过 %.2f 场景单位'%(sum(t[0] for t in travel),sum(t[1] for t in travel)))
    elif cams:notes.append('可测背景位移中值 %.1f%% 画面对角线/秒'%(100*median(r['speed'] for r in cams)))
    if speed:notes.append('人物区域运动峰 F%d（%.1f%% 对角线/秒）'%(speed['frame'],100*peak_speed(speed)))
    eyes=_peak(pairs,'eye_change',.015);mouth=_peak(pairs,'mouth_change',.008)
    return dict(start=start['frame'],end=end['frame'],samples=len(seq),seconds=round(_duration(seq,fps),3),
                eyes=sum(map(_eye,seq)),lips=sum(map(_lip,seq)),first_eye=first(_eye),first_lip=first(_lip),
                eye_peak=eyes,lip_peak=mouth,speed_peak=speed['frame'] if speed else None,
                head= heads,lens=lenses,measure='。'.join(notes) or '缺少可靠定位，请以原画为准。')


def _runs(seq,fn):
    run=[]
    for r in seq:
        if fn(r):run.append(r)
        elif run:yield run;run=[]
    if run:yield run


def _sections(seq,fps,exact,style):
    # The subdivision is a viewing aid. Never declare a cut at a beat boundary.
    if not exact or len(seq)<fps*3:return []
    a,b=seq[0]['frame'],seq[-1]['frame']
    if style:
        points=[(a+min(b-a,round((b-a+1)*s['at']/style['duration'])),s) for s in style['beats']]
    else:
        points=[(a,None)]
        # Prefer local changes of scale, action or activity over an arbitrary even grid.
        w=max(4,round(fps*.5))
        bins=[seq[i:i+w] for i in range(0,len(seq),w)]
        prev=None
        for batch in bins:
            h=_head(batch[len(batch)//2]) or 0
            activity=median((r['motion'].get('change') or 0) for r in batch)
            state=(int(h>.20)+int(h>.46)+int(h>1),sum(map(_eye,batch))>len(batch)*.55,
                   int(activity>.012)+int(activity>.05))
            f=batch[0]['frame']
            if f-points[-1][0]>=fps*1.5 and b-f>=fps and (state!=prev or f-points[-1][0]>=fps*5):
                points.append((f,None))
            prev=state
    steps=[]
    for (f,ref),(g,_) in zip(points,points[1:]+[(b+1,None)]):
        part=seq[f-a:g-a]
        if not part:continue
        r=_beat(part,fps,True)
        r['cue']=ref if ref else None
        speeds=[t['motion'].get('change') for t in part[1:] if t['motion'].get('change') is not None]
        heads=r['head']
        if all(heads) and abs(heads[1]/heads[0]-1)>.18:
            title='景别收近' if heads[1]>heads[0] else '景别放开'
            advice='推近的最后一段先收速度，让近眼落定后嘴唇再回应。' if heads[1]>heads[0] else '先让手、肩或步伐启动，再放出环境。保留前进方向的余量。'
        elif r['eye_peak'] and r['eyes']>=len(part)*.5:
            title='查眼神交接'
            advice='先看近眼，暂稳背景。等视线确实落住，再把注意力交给肩线或唇角。'
        elif speeds and median(speeds)<.004:
            title='低变化段'
            advice='确认停顿里仍有可读的等待或呼吸。若没有，就让下一段已有动作稍早入画。'
        elif r['speed_peak']:
            title='查动作接力'
            advice='跟住躯干的大方向，别逐帧追头发和手腕。重心停下时，让相机有余地减速。'
        else:
            title='查注意力落点'
            advice='对照前后景，看上一段留下的目标有没有带出新的信息。'
        r.update(title=title,advice=advice)
        steps.append(r)
    return steps


def _guide(seq,m,clips):
    text=' '.join(clips).lower()
    if 'stop' in text or 'brake' in text:return 'brake'
    if 'run' in text:return 'side_run'
    if 'turn' in text:return 'turn_axis'
    if all(x['face']['mouth']['status']=='clipped' for x in seq) and m['eyes']:return 'eye_reveal'
    if m['eyes'] and m['lips']:return 'quiet'
    if m['eyes']:return 'profile'
    return 'wide'


def _plan(shot,doc,plan,data):
    from . import pv_coach
    a,b=shot['start'],shot['end']
    f=shot['eye_peak'] or shot['lip_peak'] or shot['speed_peak'] or (a+b)//2
    try:
        cue=pv_coach.advise(doc,f,focus='eyes' if shot['eyes'] else 'camera',base=plan.parent,
             intent=data['intent'],locked=data['locked'],dialogue=data['dialogue'])
        shot['coach']=dict(frame=f,summary=cue['summary'],missing=cue['missing'],intent=cue['intent'],
                           steps=[dict(area=r['area'],action=r['action'],check=r['check'],when=r['when'])
                                  for r in cue['coordination']['next']])
    except (TypeError,ValueError,RuntimeError,LookupError,OSError,AttributeError) as exc:
        data['warnings'].append('计划指导降级。'+str(exc))


def _inspect(seq,m,fps,add):
    a,b=m['start'],m['end']
    guide=m['guide']
    eyes,mouth,body=m['eye_peak'],m['lip_peak'],m['speed_peak']
    nudge=max(1,round(.09*fps))
    if m['eyes'] and all(r['face']['mouth']['status']=='clipped' for r in seq):
        add(m['first_eye'],'eyes','让眼睛独自完成这一拍',f'F{a}–{b} 眼区有纹理，整段唇框在画外或被裁。',
            '若这是眼部特写，保留原构图。先看近眼有没有明确停住。需读口型时，沿原轴连续退至下唇完整入画，再让嘴角承接。','eye_reveal')
    if len(seq)<3:return
    if eyes and any(max(r['plan_values'].get('blink_L',0),r['plan_values'].get('blink_R',0))>.35 for r in seq if abs(r['frame']-eyes)<=nudge):
        add(eyes,'eyes','眼区变化靠近眨眼',f'F{eyes} 附近计划有闭眼分量。不能从变化峰推断转移视线。','保护闭合和重开的节奏。先查睫毛重新让出瞳孔的那一帧，再决定是否需要嘴角回应。','quiet')
        eyes=None
    if eyes and mouth:
        delta=mouth-eyes
        note=f'眼区局部变化峰 F{eyes}，唇区 F{mouth}。相隔 {abs(delta)} 帧。变化也可能来自遮挡或转头。'
        if abs(delta)<=max(1,round(fps*.045)):
            advice=f'若要“先看懂、再回应”，保持眼睛不动，只在副本把嘴角响应往后试移 {nudge} 帧（不能越过 F{b}）。比较先读到谁。'
            if mouth+nudge>b:advice='若要分清两拍，先压小嘴角峰值一成，保留眼神落点。不要跨出本段搬动关键帧。'
            add(eyes,'mouth','眼唇变化挤在同一拍',note,advice,'confession','low')
        else:
            add(eyes,'mouth','眼区变化峰在唇区之前' if delta>0 else '唇区变化峰在眼区之前',
                note,'若次序符合表演，先保留间隔，慢放看嘴角在视线稳定前有没有抢戏。若要犹豫感，只把先动的一处幅度收小一成再比。','quiet','low')
    if eyes and body and abs(eyes-body)<=nudge and m['eyes']>2:
        r=next(x for x in seq if x['frame']==body)
        speed=r['motion']['subject']['speed']
        if speed>.12 and _head(r) and _head(r)<.48:
            add(body,'body','身体与眼神同时抢注意力',f'人物框内运动峰 F{body}，眼部局部变化峰 F{eyes}，相隔 {abs(eyes-body)} 帧。衣发也会影响两项。',
                f'若重点是认出对方，先把 F{max(a,body-nudge)}–{min(b,body+nudge)} 的相机横移幅度减约一成，原动作不动。看瞳孔能否在肩线转完前被读到。','look_back','low')
    # An eye read during a speed peak is inspected separately from body optical flow.
    if eyes:
        rates=[(r['frame'],d[0]*fps) for l,r in zip(seq,seq[1:]) if (d:=_movement(l,r))]
        if len(rates)>=8:
            f,v=max((p for p in rates if abs(p[0]-eyes)<=nudge),key=lambda p:p[1],default=(eyes,0))
            if v>max(18,1.6*median(x[1] for x in rates)):
                add(f,'camera','视轴加速撞上眼部变化',f'工程视轴 F{f} 约 {v:.1f}°/秒，眼部像素变化峰在 F{eyes}。',
                    f'只把横摇减速点前移到 F{max(a,eyes-nudge)} 附近，保持出发点和终点。等眼睛停住再交给身体。','arc')
    if m['seconds']>=3:
        still=max(_runs(seq,lambda r:r['motion']['still'] and not r['face']['transition']),key=len,default=[])
        if len(still)>=fps*1.2:
            a1,b1=still[0]['frame'],still[-1]['frame']
            add(a1,'camera','长停顿里还有什么在变化',f'F{a1}–{b1} 全画面位移与灰度变化都很低。',
                '若是屏息，保留停顿。若没有等待对象，试把下一段已有的视线启动稍微提前，持续跟住同一人，别用匀速绕拍填空。','quiet','low')
        if len(m['beats'])>2:
            sizes=[_head(r) for r in seq if _head(r)]
            if len(sizes)>fps*3 and max(sizes)<min(sizes)*1.15:
                add((a+b)//2,'camera','长段落的景别接力',f'F{a}–{b} 头部投影最大与最小高度相差不到 15%。',
                    '若观众一直在看同一处，选一次已有的回望或收步，让距离在前后两拍连续拉近约 8%，停在近眼。若靠人物走位已经完成接力，保留固定景别。','arc','low')


def evaluate(data,doc,plan):
    rows=data['rows']; fps=data['fps'];a,b=data['first'],data['last']
    exact=data['step']==1
    shots=[];tips=[]
    locked,dialogue=data['locked'],data['dialogue']
    def add(f,area,title,evidence,suggestion,guide,confidence='medium'):
        tips.append(dict(frame=f,area=area,title=title,evidence=evidence,suggestion=suggestion,
                         guide=guide,confidence=confidence))
    if exact and b>a and a==data['source_start']:
        front=rows[:min(round(fps) or 1,next(iter(data['cuts']),b+1)-a)]
        first=next((r['frame'] for r in front if _eye(r)),None)
        if first and first-a>=.25*fps:
            add(first,'eyes','第一眼出现在哪里',f'F{a} 开始，第一处眼内可辨色块候选在 F{first}，约 {(first-a)/fps:.2f} 秒后。',
                f'若要先让人认出她，B 版把镜头侧移或前景让开的终点提前到 F{max(a,first-round(fps*.12))} 左右。若要先藏后露，保留原版。两版只比第一眼先看哪里。','hidden')
        else:
            f=first or front[0]['frame']
            obs=f'F{first} 已有眼区候选。' if first else '首段没有可判定眼区，先看剪影和动作方向。'
            add(f,'camera','开场把注意力交给谁',obs+f'对照 F{a} 与 F{front[-1]["frame"]}。',
                '静音缩小画面，先辨一处独特轮廓，再看她朝哪儿动。若背景更抢眼，先把经过脸后的高亮移开，沿她的动作自然带出目标。','first_frame','low')
    # Only observed hard-cut candidates separate the visual analysis. Plan marks
    # are not proof of cuts; compare these independent signals in the report.
    boundaries=[a]+sorted(set(x for x in data['cuts'] if a<x<=b))+[b+1]
    style=read(GUIDES/'长镜头.json')[data['take']] if data.get('take') else None
    if style and len(boundaries)>2:
        data['warnings'].append('存在候选切点，暂不把整段长镜头节拍硬套到分镜上。请核实后选连续范围复盘。')
        style=None
    if style and (_duration(rows,fps)<3 or not exact):
        data['warnings'].append('长镜头排练对照至少需要 3 秒连续逐帧取样。')
        style=None
    if style:data['take_title']=style['title']
    if exact and len(rows)>1:
        if len(boundaries)>2:
            f=boundaries[1]
            add(f,'camera','一镜到底先查第一处跳变',f'F{f-1} → F{f} 有明显画面跳变。全段共 {len(boundaries)-2} 处候选。',
                '先排除闪白和遮挡。若确实换机位，选一台连续相机，沿原方向退开接住身体，再用角色转身带出新朝向。复查两侧视轴和移动速度，别用遮挡偷切。','arc')
        else:
            data['warnings'].append('没有检出硬切不等于确认一镜到底。请核对遮挡、闪白、转场与相机轨道。')
    for i,(start,end) in enumerate(zip(boundaries,boundaries[1:])):
        seq=rows[start-a:end-a] if exact else rows
        if not seq:continue
        m=_beat(seq,fps,exact)
        candidates=[s for s in doc.get('shots',[]) if s['start']<=m['end'] and s['end']>=start]
        m['name']=' / '.join(str(s.get('name') or '未命名') for s in candidates[:4]) or '画面段 %02d'%(i+1)
        m['actions']=list(dict.fromkeys(s.get('clip','') for s in doc.get('segments',[]) if s['start']<=m['end'] and s['end']>=start))
        m['guide']=_guide(seq,m,m['actions'])
        m['beats']=_sections(seq,fps,exact,style)
        if doc and i<18:_plan(m,doc,plan,data)
        if exact:_inspect(seq,m,fps,add)
        if seq[0]['camera'] and len(candidates)==1 and candidates[0]['start']==start:
            raw=candidates[0].get('camera',{}).get('lens')
            if isinstance(raw,list) and raw:raw=raw[0][1]
            lens=m['lens'][0]
            if isinstance(raw,(int,float)) and lens and abs(lens-raw)>1.5:
                add(start,'camera','计划和实际机位已不同',f'计划起始焦距 {raw:g} mm，配套工程在 F{start} 读到 {lens:.1f} mm。',
                    '先对照工程相机曲线和成片。保留手调，以实际工程另建副本试改，别用旧计划覆盖。',m['guide'],'high')
        shots.append(m)
    if exact and len(rows)>1:
        tips.extend(data['motion']['findings'])
    tips.extend(data['face']['findings'])
    for t in tips:
        f=t['frame']
        s=next((x for x in shots if x['start']<=f<=x['end']),shots[0])
        n=max(1,round(fps*.1))
        t['check']=sorted(set([max(s['start'],f-n),f,min(s['end'],f+n)]+([f-1] if f in data['cuts'] else [])))
        if locked or dialogue:
            if locked and dialogue:
                edit='保持对白与机位。对照同一音节前后，先核对眉峰与视线是否在身体落稳后可读，必要时仅减弱非对白眉峰。'
            elif locked:
                edit='保持机位、焦点和剪点。若手或发束遮住注视点，先核对原动作中无遮挡的时段，把视线停顿移入这几帧。'
            else:
                edit='保留嘴形与对白时码。若眼神被盖住，只把相机减速点放到这个音节之前，让已有眉眼表演带出反应。'
            t['suggestion']=edit
    for s in shots:
        for h in s['beats']:
            if locked or dialogue:
                h['advice']='锁定项目保持原状。仅核对眼神变化与身体、台词落点的先后。'
                h['cue']=None
    if locked or dialogue:
        for area in ('face','motion'):
            data[area]['findings']=[t for t in tips if t in data[area]['findings']]
    data['shots']=shots
    data['findings']=tips
    data['longest']=max(shots,key=lambda m:m['seconds'])['seconds'] if exact and b>a else None
    data['warnings']=list(dict.fromkeys(data['warnings']))
