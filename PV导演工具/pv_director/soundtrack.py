"""Frame-accurate cue sheet. Source time is Blender time, edit time starts at zero."""
from bisect import bisect_left
from copy import deepcopy
from fractions import Fraction
from pathlib import Path
import hashlib
import math

_TYPES={'air':.52,'cloth':.34,'impact':.43,'shutter':.22}
_CLIP={'file':'计划文件旁的音频或绝对路径','name':'可选短名称','in':'素材入点帧',
       'frames':'使用帧数','at':'精剪零起点帧','db':[-80,6],'fade':'[淡入,淡出] 帧'}
SCHEMA={'music':_CLIP,'effects':[{**_CLIP,'kind':list(_TYPES),
        'cut':'第几段的开始，1 起算','beat':'第几个拍点，1 起算','offset':'相对触发点偏移帧，可负'}],
        'sync':['auto','off','manual'],'beats':'手动精剪帧，从 0 起','max_shift':[0,30],
        'lock':'保持原入点的精剪段序号，1 起算','duck':[0,18],'attack':[0,90],'release':[0,180]}
_EXT={'.mp3','.wav','.m4a','.flac','.ogg','.aac','.aif','.aiff','.opus'}


def _ok(v,msg):
    if not v:raise ValueError('soundtrack · '+msg)


def _int(n,lo=0,hi=2147483647):
    return type(n) is int and lo<=n<=hi


def _number(x,a,b):
    return type(x) in (int,float) and math.isfinite(x) and a<=x<=b


def validate(options):
    _ok(isinstance(options,dict) and set(options)<=set(SCHEMA),'存在未知字段')
    _ok(options.get('sync','auto') in SCHEMA['sync'],'sync 应为 auto、off 或 manual')
    for key in ('max_shift','attack','release'):
        _ok(_int(options.get(key,0),*SCHEMA[key]),key+' 超出帧范围')
    _ok(_number(options.get('duck',0),0,18),'duck 超出范围')
    for key in ('lock','beats'):
        arr=options.get(key,[])
        _ok(isinstance(arr,list) and all(_int(i,int(key=='lock')) for i in arr) and arr==sorted(set(arr)),key+' 需要递增帧号或序号')
    if options.get('sync')=='manual':_ok(options.get('beats'),'手动卡点需要 beats')
    fx=options.get('effects',[])
    _ok(isinstance(fx,list) and len(fx)<=2048,'effects 应为数组，最多 2048 项')
    items=[(True,options['music'])] if 'music' in options else []
    for is_music,row in items+[(False,r) for r in fx]:
        allowed=_CLIP if is_music else SCHEMA['effects'][0]
        _ok(isinstance(row,dict) and set(row)<=set(allowed),'音乐或音效字段无效')
        if 'file' in row:
            path=row['file']
            _ok(isinstance(path,str) and path.isprintable() and Path(path).suffix.lower() in _EXT
                and not path.startswith(('//','\\\\')) and '://' not in path and 'kind' not in row,'请选择本地音频文件')
        else:
            _ok(not is_music and row.get('kind') in _TYPES and 'in' not in row,'需要音频文件或拟音 kind')
        if 'name' in row:
            n=row['name']
            _ok(isinstance(n,str) and n.strip() and n.isprintable() and len(n)<=100,'音轨名称无效')
        for key in ('at','in','frames','beat','cut','offset'):
            if key in row:_ok(_int(row[key],-100000 if key=='offset' else int(key in ('frames','beat','cut'))),key+' 帧号或序号无效')
        if 'kind' in row:_ok(row.get('frames',1)<=600,'单次拟音长度过大')
        if not is_music:_ok(sum(k in row for k in ('at','beat','cut'))==1,'每个音效须指定 at、cut、beat 其中一种')
        _ok(_number(row.get('db',0),-80,6),'db 应在 -80 至 6 之间')
        f=row.get('fade',[0,0])
        _ok(isinstance(f,list) and len(f)==2 and all(_int(i) for i in f),'fade 需要两个非负整数')
    return options


def _assets(opts):
    return ([opts['music']] if 'music' in opts else [])+[r for r in opts.get('effects',[]) if 'file' in r]


def resolve(opts,base):
    validate(opts)
    for row in _assets(opts):
        p=(base/Path(row['file']).expanduser()).resolve(strict=True)
        _ok(p.is_file() and p.suffix.lower() in _EXT and not str(p).startswith(('//','\\\\')), '音频路径无效')
        row['file']=str(p)


def fingerprint(path):
    with Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def analyze(opts,rate,total,probe):
    """Probe local audio only. A stored map makes verification independent of inference."""
    validate(opts)
    fps=Fraction(rate)
    assets={}
    for row in _assets(opts):
        name=row['file']
        if name not in assets:
            _ok(Path(name).is_absolute(),'音频路径须已解析')
            data=probe(name)
            _ok(data.get('audio') and not data.get('video'),'请选择纯音频素材')
            stream=data['audio']
            if stream.get('duration_ts') not in (None,'N/A') and stream.get('time_base'):
                duration=int(stream['duration_ts'])*Fraction(stream['time_base'])
            else:
                duration=Fraction(str(stream.get('duration') if stream.get('duration') not in (None,'N/A') else data['seconds']))-Fraction(1,2000000)
            length=math.ceil(duration*fps)
            assets[name]=dict(frames=length,sha256=fingerprint(name))
        _ok(row.get('in',0)<assets[name]['frames'],'音频入点超出文件')
    result=dict(beats=[],accents=[],confidence=0.,bpm=0.,warnings=[],mode='off')
    manual=opts.get('beats',[])
    music=opts.get('music')
    if manual:
        _ok(manual[-1]<total,'手动拍点超出精剪时长')
        result.update(mode='manual',beats=manual,confidence=1.)
    elif music and (opts.get('sync','auto')=='auto' or any('beat' in r for r in opts.get('effects',[]))):
        from . import beatmap,encode
        at=music.get('at',0)
        end=min(total,at+music.get('frames',total),at+assets[music['file']]['frames']-music.get('in',0))
        _ok(at<end,'配乐起点超出精剪')
        info=beatmap.analyze(music['file'],rate,end,offset=music.get('in',0),at=at,ffmpeg=encode._tools()[0])
        result.update(info)
        result['mode']='auto'
        if result['confidence']<.55 and result['beats']:
            result['beats']=[]
            result['warnings'].append('低置信度拍点不移动剪辑，保留瞬态标记')
        for key in ('beats','accents'):
            result[key]=sorted(set(f for f in result[key] if at<=f<end))
    result.update(assets=assets,frames=total,fps=rate)
    return result


def before(job,facts,probe):
    """Only the untrimmed original sequence has a one-to-one Blender beat map."""
    if not job.get('soundtrack') or job['assembly'].get('clips') or len(job.get('shots',[]))<2:
        return job,None
    from .assembly import _rate
    opts=job['soundtrack']
    first=job['shots'][0]['start']
    total=job['shots'][-1]['end']-first+1
    analysis=analyze(opts,_rate(facts),total,probe)
    if opts.get('sync')=='off' or not analysis['beats']:return job,analysis
    live=deepcopy(job)
    rhythm=live.setdefault('rhythm',{'min_shot':min(12,min(s['end']-s['start']+1 for s in live['shots']))})
    rhythm['beats']=sorted(set(rhythm.get('beats',[]))|{t+first for t in analysis['beats'] if t>0})
    rhythm['beat_weight']=max(3.2,rhythm.get('beat_weight',0))
    rhythm['max_shift']=min(opts.get('max_shift',8),rhythm.get('max_shift',12))
    locks=opts.get('lock',[])
    _ok(all(i<=len(live['shots']) for i in locks),'锁定镜头超出范围')
    rhythm['locked']=sorted(set(rhythm.get('locked',[]))|{live['shots'][n-1]['start'] for n in locks if n>1})
    return live,analysis

def _nearest(points,f):
    i=bisect_left(points,f)
    return min(points[max(i-1,0):i+1],key=lambda b:abs(f-b),default=None)


def _align(meta,edit,opts,analysis,trimmed):
    """Move edit boundaries jointly. Never stretch motion or cross a source shot."""
    rows=edit['timeline']
    cap={s['name']:s for s in meta['shots']}
    locks=opts.get('lock',[])
    _ok(all(n<=len(rows) for n in locks),'锁定段序号超出精剪范围')
    beats=analysis['beats']
    shifts=opts.get('max_shift',8)
    old=[r['at'] for r in rows]+[edit['frames']]
    chosen=list(old)
    if trimmed and beats and shifts and opts.get('sync')!='off':
        layers=[{0:(0.,0,None)}]
        for i,q in enumerate(rows):
            shot=cap[q['name']]
            capacity=shot['end']-shot['start']+1
            minimum=min(q['frames'],max(2,round(float(Fraction(analysis['fps']))*.35)))
            if q['frames']==1:capacity=1
            anchor=old[i+1]
            radius=0 if i+1==len(rows) or i+2 in locks else shifts
            layer={}
            for end in range(anchor-radius,anchor+radius+1):
                candidates=[(v[0]+.12*abs(end-start-q['frames'])/shifts,v[1],start)
                            for start,v in layers[-1].items() if minimum<=end-start<=capacity]
                if not candidates:continue
                cost,movement,prev=min(candidates)
                beat=_nearest(beats,end)
                delta=abs(end-anchor)
                score=min(1,abs(beat-end)/max(1,shifts*.65))+.31*(delta/shifts)**2
                layer[end]=(cost+score,movement+delta,prev)
            _ok(layer,'无满足剪辑长度的拍点组合')
            layers.append(layer)
        for i in range(len(rows)-1,-1,-1):
            chosen[i]=layers[i+1][chosen[i+1]][2]
    report=[]
    for i,(q,c) in enumerate(zip(rows,edit['plan']['clips'])):
        at=chosen[i]
        n=chosen[i+1]-at
        shot=cap[q['name']]
        start=max(shot['start'],min(q['source_start']+at-old[i],shot['end']+1-n))
        q.update(at=at,frames=n,source_start=start,source_end=start+n-1)
        q['in']=start-meta['first']
        for key in ('at','in','frames'):c[key]=q[key]
        if len(c.get('motion',[]))>1:c['motion'][-1][0]=n-1
        if i:
            b=_nearest(beats,at)
            report.append(dict(segment=i+1,name=q['name'],at=at,original=old[i],beat=b,
                               shift=at-old[i],error=None if b is None else at-b,locked=i+1 in locks))
    return report


def _envelope(length,level,fade,ducks=()):
    """Linear dB envelope. Use the deepest active attenuation, never stack dips."""
    a,b=fade
    _ok(a+b<length,'淡入淡出超过片段长度')
    times={0,length-1,a,length-1-b}
    for lo,on,off,hi,depth in ducks:
        times.update(t for t in (lo,on,off,hi) if 0<=t<length)
    keys=[]
    for t in sorted(times):
        db=level
        if a and t<a:db=-100+(100+level)*t/a
        if b and t>=length-b:db=-100+(100+level)*(length-1-t)/b
        for lo,on,off,hi,depth in ducks:
            if lo<=t<=hi:
                fraction=(t-lo)/max(1,on-lo) if t<on else ((hi-t)/max(1,hi-off) if t>off else 1)
                db=min(db,level-depth*fraction)
        keys.append([t,round(max(-100.,db),3)])
    return keys if len({k[1] for k in keys})>1 else keys[0][1]


def _item(row,start,track,analysis,index=0):
    total=analysis['frames']
    rate=analysis['fps']
    fps=float(Fraction(rate))
    music=track=='A1'
    _ok(0<=start<total,'声音触发点超出时间线 '+str(start))
    offset=row.get('in',0)
    kind=row.get('kind')
    name=row.get('name') or ('配乐' if music else '音效 '+str(index))
    if kind:
        length=row.get('frames',max(2,round(fps*_TYPES[kind])))
        _ok(0<length/fps<=12,'拟音限 12 秒内')
        path=f'fx/{index:03d}-{kind}.wav'
    else:
        path=row['file']
        available=analysis['assets'][path]['frames']-offset
        length=row.get('frames',available)
        _ok(0<length<=available,f'{name} 的取段超出素材时长')
    if start+length>total and 'frames' in row:
        raise ValueError(name+' 超出精剪结尾，请缩短时长')
    n=min(total-start,length)
    _ok(n>0,'音频取段不能为空')
    if music and n<total-start and 'frames' not in row:
        edit_warning=f'配乐比时间线短 {total-start-n} 帧，尾部不会自动循环'
    else:edit_warning=None
    default=min(n//4,round(.24*fps)) if music else (0 if kind else min(1,n//3))
    fade=row.get('fade',[default,default])
    gain=row.get('db',-12 if music else -15)
    c={'file':path,'in':offset,'at':start,'track':track,'frames':n,'name':name,
       'gain':_envelope(n,gain,fade)}
    return c,fade,gain,edit_warning


def compose(meta,job,edit,analysis):
    opts=job['soundtrack']
    plan=edit['plan']
    _ok(analysis['fps']==plan['profile']['fps'] and analysis['frames']==edit['frames'],'声音与画面时间基不符')
    trimmed=bool(job['assembly'].get('clips'))
    cuts=_align(meta,edit,opts,analysis,trimmed)
    if not trimmed:
        for cut,src in zip(cuts,job.get('shots',[])[1:]):
            cut['original']=src['start']-meta['first']
            cut['shift']=cut['at']-cut['original']
    warnings=list(analysis['warnings'])
    effects=[]
    for i,row in enumerate(opts.get('effects',[]),1):
        if 'beat' in row:
            _ok(row['beat']<=len(analysis['beats']),'找不到指定的节拍，请设置手动拍点')
            start=analysis['beats'][row['beat']-1]
        elif 'cut' in row:
            _ok(row['cut']<=len(edit['timeline']),'音效对应的镜头段不存在')
            start=edit['timeline'][row['cut']-1]['at']
        else:start=row['at']
        effects.append((start+row.get('offset',0),i,row))
    lanes=[0]*7
    audio=[]
    pending=[]
    for at,i,row in sorted(effects):
        lane=next((j for j,t in enumerate(lanes) if at>=t),None)
        _ok(lane is not None and at>=0,'音效超出时间线或七条轨道已满')
        c,_,_,_=_item(row,at,f'A{lane+2}',analysis,i)
        lanes[lane]=at+c['frames']
        if 'kind' in row:
            plan['media'][c['file']]=dict(audio=True,frames=c['frames'],fps=analysis['fps'])
            pending.append(dict(file=c['file'],frames=c['frames'],kind=row['kind'],seed=i))
        audio.append(c)
    if 'music' in opts:
        music=opts['music']
        at=music.get('at',0)
        c,fade,db,msg=_item(music,at,'A1',analysis)
        if msg:warnings.append(msg)
        dips=[]
        if opts.get('duck',3):
            for fx in audio:
                start=fx['at']-at
                last=start+fx['frames']-1
                dips.append((start-max(1,opts.get('attack',3)),start,last,
                             last+max(1,opts.get('release',5)),opts.get('duck',3)))
        c['gain']=_envelope(c['frames'],db,fade,dips)
        audio.insert(0,c)
    plan['clips'].extend(audio)
    if audio or any(s['shift'] for s in cuts):edit['identity']=False
    edit['warnings'].extend(warnings)
    edit['sound']=dict(analysis=analysis,events=audio,foley=pending,cuts=cuts,
                       aligned=sum(item['error']==0 for item in cuts),
                       method='edit' if job['assembly'].get('clips') else 'camera')
    return edit
