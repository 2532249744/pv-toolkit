"""Check KCut's audio graph and return a video-only copy for assembly._inspect."""
from copy import deepcopy
from pathlib import Path
from fractions import Fraction
import json
import re


def _check(ok,why):
    if not ok:
        raise ValueError('音轨核验失败 '+why)


def _props(node):
    items=[(n.get('name'),n.text) for n in node.findall('property')]
    _check(len(dict(items))==len(items),'重复属性')
    return dict(items)


def _gain(entry,clip):
    gain=clip.get('gain',0)
    offset=clip.get('in',0)
    filters=entry.findall('filter')
    if type(gain) in (int,float) and gain==0:
        _check(not filters,'出现额外音量滤镜')
        return
    rows=gain if isinstance(gain,list) else [[0,gain]]
    _check(rows and rows[0][0]==0 and len(filters)==1,'缺少音量关键帧或滤镜')
    last=-1
    levels=[]
    for frame,db in rows:
        _check(type(frame)==int and last<frame<clip['frames'] and type(db) in (int,float)
               and -100<=db<=30,'音量关键帧越界')
        levels.append(f'{frame+offset}={db}')
        last=frame
    effect=filters[0]
    _check(not effect.attrib and _props(effect)==dict(mlt_service='volume',kdenlive_id='volume',
           level=';'.join(levels)) and all(n.tag=='property' for n in effect),'音量或关键帧与计划不符')


def inspect(root,assembly,folder):
    try:
        return _inspect(root,assembly,Path(folder))
    except (OSError,TypeError,LookupError,ArithmeticError,AttributeError) as e:
        raise ValueError(f'音轨结构不完整 {e}') from None


def _inspect(source,assembly,folder):
    plan=assembly['plan']
    clips=[c for c in plan['clips'] if c['track']!='V1']
    if not clips:
        return source
    _check(all(re.fullmatch('A[1-8]',c['track']) for c in clips),'只允许 V1 和 A1 至 A8')
    root=deepcopy(source)
    count=max([2]+[int(c['track'][1:]) for c in clips])
    tracks=count+2
    ids={x.get('id'):x for x in root if x.get('id')}
    _check(len(ids)==sum(bool(x.get('id')) for x in root),'XML 节点编号重复')
    for tag,want in [('tractor',{'sequence','project'}|{f'tr{i}' for i in range(tracks)}),
                     ('playlist',{'main_bin'}|{f'p{i}{s}' for i in range(tracks) for s in ('','b')})]:
        _check(sorted(x.get('id','') for x in root.findall(tag))==sorted(want),'多余或缺失的轨道')
    seq=ids['sequence']
    seq_tracks=seq.findall('track')
    transitions=seq.findall('transition')
    _check([t.attrib for t in seq_tracks]==[dict(producer='black')]+[dict(producer=f'tr{i}') for i in range(tracks)]
           and len(transitions)==tracks,'主序列顺序或混音数量不符')
    _check(seq.find('filter') is None,'序列含额外滤镜')
    sp=_props(seq)
    for key,value in dict(activeTrack=count,audioTarget=count-1,tracks=tracks,tracksCount=tracks,videoTarget=count).items():
        prop='kdenlive:sequenceproperties.'+key
        _check(sp[prop]==str(value),'轨道索引不符 '+key)
        seq.find(f"property[@name='{prop}']").text=str(value-(count-2))

    def path(name):
        _check(isinstance(name,str) and name.strip(),'素材路径为空')
        return (folder/name).resolve()

    declared={path(name):meta for name,meta in plan.get('media',{}).items()}
    files=list(dict.fromkeys(path(c['file']) for c in clips))
    main=ids['main_bin']
    entries=main.findall('entry')
    _check(len(entries)==2+len(files) and entries[1].get('producer')=='bin4','媒体箱数量或首素材不符')
    assets={}

    def sound(identifier,filename,asset_id,name):
        node=ids[identifier]
        p=_props(node)
        _check(node.tag=='chain' and all(x.tag=='property' for x in node),'音轨素材节点异常')
        meta=json.loads(p['kcut:audio'])
        length=meta['frames']
        _check(type(length)==int and length>0 and type(meta['index'])==int and meta['index']>=0
               and p['audio_index']==str(meta['index']) and p['video_index']=='-1' and p['length']==str(length)
               and node.get('out')==str(length-1) and node.get('in','0')=='0'
               and p['mlt_service']=='avformat' and p['eof']=='pause' and path(p['resource'])==filename
               and p['kdenlive:id']==asset_id and p['kdenlive:clipname']==name,'音频来源、长度或索引不符 '+identifier)
        if filename in declared:
            spec=declared[filename]
            _check(spec.get('audio') is True and filename.suffix.lower()=='.wav' and spec['frames']==length
                   and Fraction(spec['fps'])==Fraction(plan['profile']['fps']) and meta['index']==0
                   and json.loads(p['kcut:media'])==spec,'预留拟音与计划不符')
        else:
            _check('kcut:media' not in p,'本地音频不能标记为预留素材')
        root.remove(node)
        return length,meta['index'],p['kdenlive:control_uuid']

    for i,file in enumerate(files,5):
        entry=entries[i-3]
        identifier=f'bin{i}'
        asset=sound(identifier,file,str(i),file.name)
        _check(entry.attrib=={'producer':identifier,'in':'0','out':str(asset[0]-1)} and not len(entry),
               '媒体箱音轨入出点不符')
        assets[file]=(str(i),asset)
        main.remove(entry)

    for i in range(tracks):
        audio=i<count
        name=f'A{count-i}' if audio else f'V{i-count+1}'
        tr,pl,other=(ids[k] for k in (f'tr{i}',f'p{i}',f'p{i}b'))
        transition=transitions[i]
        mix=dict(a_track='0',b_track=str(i+1),always_active='1',internal_added='237',
                 mlt_service='mix' if audio else 'qtblend')
        if audio:mix.update(sum='1',accepts_blanks='1',kdenlive_id='mix')
        _check(_props(transition)==mix and transition.attrib=={'id':f'trans{i}'} and
               all(n.tag=='property' for n in transition),'混音连接不符 '+name)
        tp=_props(tr)
        _check(tp['kdenlive:track_name']==name and (tp.get('kdenlive:audio_track')=='1')==audio
               and tr.find('filter') is None and [x.attrib for x in tr.findall('track')]==[
                   dict(producer=f'p{i}{s}',hide='video' if audio else 'audio') for s in ('','b')],
               '轨道位置、名称或可见性不符 '+name)
        expected={'kdenlive:audio_track':'1'} if audio else {}
        _check(_props(other)==expected and len(other)==len(expected) and _props(pl)==expected,
               '额外内容或轨道标记错误 '+name)
        if audio:
            rows=sorted((c for c in clips if c['track']==name),key=lambda x:x.get('at',0))
            nodes=[x for x in pl if x.tag!='property']
            pos=cursor=0
            for j,c in enumerate(rows):
                at,start,n=c.get('at',0),c.get('in',0),c['frames']
                _check(at>=cursor and 0<n and at+n<=assembly['frames'],'同轨重叠或超出画面 '+name)
                if at>cursor:
                    gap=nodes[pos]
                    _check(gap.tag=='blank' and gap.attrib==dict(length=str(at-cursor)) and not len(gap),
                           '音轨空隙不符 '+name)
                    pos+=1
                e=nodes[pos]
                pos+=1
                ref=f'c{i}_{j}'
                file=path(c['file'])
                asset_id,asset=assets[file]
                _check(e.tag=='entry' and e.attrib=={'producer':ref,'in':str(start),'out':str(start+n-1)}
                       and 0<=start and start+n<=asset[0] and all(x.tag in ('property','filter') for x in e),
                       '音频片段偏移或长度不符 '+name)
                props={'kdenlive:id':asset_id}
                if 'name' in c:props['kdenlive:clipname']=c['name']
                _check(_props(e)==props and sound(ref,file,asset_id,c.get('name',file.name))==asset,
                       '素材引用或名称不符 '+name)
                _gain(e,c)
                cursor=at+n
            _check(pos==len(nodes) and tr.get('in')=='0' and tr.get('out')==(str(cursor-1) if cursor else None),
                   '轨道长度或附加片段异常 '+name)
            for child in nodes:pl.remove(child)
            tr.attrib.pop('out',None)
        # Return a two-audio-track shell compatible with the video verifier.
        if i<count-2:
            for node in (tr,pl,other):root.remove(node)
            seq.remove(seq_tracks[i+1])
            seq.remove(transition)
        else:
            k=i-(count-2)
            tr.set('id',f'tr{k}')
            seq_tracks[i+1].set('producer',f'tr{k}')
            transition.set('id',f'trans{k}')
            transition.find("property[@name='b_track']").text=str(k+1)
            for link,playlist,suffix in zip(tr.findall('track'),(pl,other),('','b')):
                playlist.set('id',f'p{k}{suffix}')
                link.set('producer',playlist.get('id'))
    return root
