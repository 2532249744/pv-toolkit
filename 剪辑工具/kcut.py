"""KCut: a small command line adapter to the installed Kdenlive MLT + FFmpeg tools."""
from __future__ import annotations
import argparse, json, math, os, re, shutil, subprocess, sys, tempfile, time, uuid
from contextlib import contextmanager
from fractions import Fraction
from pathlib import Path
import xml.etree.ElementTree as ET

PROFILES=("vertical_hd_30","vertical_hd_60","atsc_1080p_30","atsc_1080p_60","square_1080p_30","square_1080p_60")
_SIZES={"vertical_hd":(1080,1920,"Vertical HD"),"atsc_1080p":(1920,1080,"HD 1080p"),
        "square_1080p":(1080,1080,"Square 1080p")}

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

def check(truth, message):
    if not truth:
        raise ValueError(message)

def apps():
    roots = [Path(os.environ["KDENLIVE_BIN"])] if os.getenv("KDENLIVE_BIN") else []
    roots += [Path(p).parent for n in ("kdenlive","melt") if (p:=shutil.which(n))]
    roots += [Path("C:/Program Files/kdenlive/bin"),Path("C:/Program Files/KDE/bin")]
    bindir = next((b for b in roots if (b/"melt.exe").is_file() and (b/"kdenlive.exe").is_file()),None)
    def get(name):
        if bindir and (bindir/(name+".exe")).is_file():
            return str((bindir/(name+".exe")).resolve())
        return shutil.which(name)
    return {n:get(n) for n in ("kdenlive","melt","ffprobe","ffmpeg")}

APP = apps()
def run(name,*args):
    check(APP[name],f"找不到 {name}，请设置 KDENLIVE_BIN 指向 Kdenlive 的 bin 文件夹")
    env = os.environ.copy()
    env["PATH"] = str(Path(APP[name]).parent)+os.pathsep+env.get("PATH","")
    r=subprocess.run([APP[name],*map(str,args)],capture_output=True,env=env,stdin=subprocess.DEVNULL)
    err=r.stderr.decode("utf-8","replace").replace("\r","\n")
    if r.returncode:
        raise RuntimeError(f"{name} exit {r.returncode}\n{err[-1400:]}")
    return r.stdout.decode("utf-8","replace"),err

def existing(name):
    f=Path(name).expanduser().resolve(strict=True)
    check(f.is_file(),f"需要文件 {name}")
    return f

def new(name,extensions):
    f=Path(name).expanduser().resolve()
    check(f.suffix.lower() in extensions, "输出扩展名应为 "+str(extensions))
    check(not f.exists(),f"拒绝覆盖已有路径 {f}")
    f.parent.mkdir(exist_ok=True,parents=True)
    return f

def info(path):
    p=existing(path)
    fields="stream=index,codec_type,codec_name,width,height,avg_frame_rate,display_aspect_ratio,pix_fmt,color_transfer,color_space,color_primaries,channels,sample_rate,duration,duration_ts,time_base,nb_frames,start_time,bit_rate:stream_disposition=attached_pic:stream_side_data=rotation"
    meta=json.loads(run("ffprobe","-v","error","-show_entries","format=duration,format_name:"+fields,"-of","json",p)[0])
    streams=meta["streams"]
    video=next((s for s in streams if s["codec_type"]=="video" and not s["disposition"].get("attached_pic")),None)
    audio=next((s for s in streams if s["codec_type"]=="audio"),None)
    return {"file":str(p),"seconds":float(meta["format"]["duration"]),"video":video,"audio":audio,
            "container":meta["format"].get("format_name"),"audio_tracks":sum(s["codec_type"]=="audio" for s in streams)}

def prop(node,props):
    for key,value in props.items():
        ET.SubElement(node,"property",name=key).text=str(value)

def kde(node,**props):
    prop(node,{"kdenlive:"+key:value for key,value in props.items()})

def mkfilter(entry,name,**values):
    # Preserve source-relative timing when the clip has a non-zero in point.
    e=ET.SubElement(entry,"filter")
    prop(e,{"mlt_service":name,"kdenlive_id":name,**values})

def nframe(x):
    check(type(x)==int and x>=0,f"帧号必须为非负整数 {x}")
    return x

def num(x,lo,hi):
    check(type(x) in (float,int) and math.isfinite(x) and lo<=x<=hi, f"数值超出 {lo}…{hi} 范围 {x}")
    return x

def keys(arr,duration,width=6):
    check(isinstance(arr,list) and arr and all(isinstance(row,list) and len(row)==width for row in arr)
          and arr[0][0]==0, f"关键帧每行 {width} 项，从片段局部第 0 帧开始")
    last=-1
    for row in arr:
        f=nframe(row[0])
        check(last<f<duration,"关键帧必须按时间递增并处于片段内")
        last=f
    return arr

def effects(node,c,d,audio,w,h,ar):
    offset=c.get("in",0)
    if audio:
        gain=c.get("gain",0)
        if isinstance(gain,list):
            # MLT volume.level uses linear dB interpolation on the source clock.
            v=";".join(f"{i+offset}={num(g,-100,30)}" for i,g in keys(gain,d,2))
        elif num(gain,-100,30)==0:
            return
        else:
            v=f"{offset}={num(gain,-100,30)}"
        mkfilter(node,"volume",level=v)
        return
    if eq:=c.get("eq"):
        limits=dict(contrast=(0,3),brightness=(-1,1),saturation=(0,5),gamma=(0.1,3))
        check(set(eq)<=set(limits),"eq 可用 contrast、brightness、saturation、gamma")
        mkfilter(node,"avfilter.eq",**{"av."+k:num(v,*limits[k]) for k,v in eq.items()})
    check(c.get('fit','contain') in ('contain','cover'),"fit 仅支持 contain、cover")
    base=max(ar*h/w,w/h/ar) if c.get('fit')=='cover' else 1
    if "motion" in c or base!=1:
        rect=[]; rot=[]
        for f,z,x,y,alpha,r in keys(c.get("motion",[[0,1,0,0,1,0]]),d):
            scale=base*num(z,.02,32)
            X=round(w*(1-scale)/2+num(x,-20,20)*w)
            Y=round(h*(1-scale)/2+num(y,-20,20)*h)
            sep="~=" if c.get("smooth") else "="
            rect.append(f"{f+offset}{sep}{X} {Y} {round(w*scale)} {round(h*scale)} {num(alpha,0,1)}")
            rot.append(f"{f+offset}{sep}{num(r,-360,360)}")
        mkfilter(node,"qtblend",rect=";".join(rect),rotation=";".join(rot),
                 rotate_anchor=f"{offset}=0.5 0.5 0 0",rotate_center=1,distort=0,compositing=0,shutter_angle=num(c.get("shutter",0),0,360),
                 samples=4 if c.get("shutter") else 1)

def _rate(value):
    check(type(value)==int or isinstance(value,str) and re.fullmatch(r"[1-9][0-9]*/[1-9][0-9]*",value),
          'fps 应为正整数或精确分数，例如 "24000/1001"')
    rate=Fraction(value)
    check(0<rate.numerator<=2147483647 and rate.denominator<=2147483647,"fps 超出 MLT 正整数范围")
    return rate

def _json_rate(rate):
    return rate.numerator if rate.denominator==1 else str(rate)

def _geometry(spec):
    w,h=spec["width"],spec["height"]
    check(all(type(n)==int and 0<n<=2147483647 and n%2==0 for n in (w,h)),"宽和高应为正偶数")
    return w,h,_rate(spec["fps"])

def _profile(spec):
    # Mirror the six bundled profiles so planning also works without installed media tools.
    if isinstance(spec,str) and spec in PROFILES:
        preset,rate=spec.rsplit("_",1)
        w,h,title=_SIZES[preset]
        fps=Fraction(rate)
        description=f"{title} {fps} fps"
    else:
        check(isinstance(spec,dict) and set(spec)=={"width","height","fps"},"profile 应为预设名或包含 width、height、fps 的对象")
        w,h,fps=_geometry(spec)
        description=f"KCut {w}x{h} {fps} fps"
    aspect=Fraction(w,h)
    attrs=dict(description=description,frame_rate_num=fps.numerator,frame_rate_den=fps.denominator,
               width=w,height=h,progressive=1,sample_aspect_num=1,sample_aspect_den=1,
               display_aspect_num=aspect.numerator,display_aspect_den=aspect.denominator,colorspace=709)
    return {k:str(v) for k,v in attrs.items()},w,h,fps

def _declared(meta,fps):
    if isinstance(meta,dict) and meta.get("audio") is True:
        check(set(meta)=={"audio","frames","fps"} and _rate(meta["fps"])==fps
              and 0<nframe(meta["frames"])<=2147483647,"拟音声明须有正确的 fps 与 frames")
        return dict(audio=True,frames=meta["frames"],fps=_json_rate(fps))
    check(isinstance(meta,dict) and set(meta)=={"width","height","fps","frames"},
          "media 每项必须声明无声视频的 width、height、fps、frames")
    w,h,rate=_geometry(meta)
    check(rate==fps,"media 帧率应与工程一致，以便按帧剪辑")
    frames=nframe(meta["frames"])
    check(0<frames<=2147483647,"media 帧数应为正整数且在 MLT 范围内")
    return dict(width=w,height=h,fps=_json_rate(rate),frames=frames)

def _verify_media(a,meta):
    v=a["video"]
    name=a["file"]
    if meta.get("audio"):
        s=a["audio"]
        check(Path(name).suffix.lower()==".wav" and a.get("container","wav")=="wav" and
              a.get("audio_tracks",1)==1 and not v and s and s["index"]==0
              and int(s.get("sample_rate",0))==48000 and s.get("channels")==2,
              f"{name} 应为 48 kHz 双声道 WAV")
        measured=_audio_duration(a)*_rate(meta["fps"])
        check(measured>0 and abs(measured-meta["frames"])<=1,
              f"{name} 拟音时长与声明不符")
        return
    check(v and not a["audio"],f"{name} 必须为无声视频")
    check((v["width"],v["height"])==(meta["width"],meta["height"]),f"{name} 尺寸与 media 不符")
    check(v.get("color_transfer") not in ("smpte2084","arib-std-b67"),"此项目为 SDR，请先明确 HDR 转换方案")
    try:
        fps=Fraction(v.get("avg_frame_rate",""))
        frames=int(v.get("nb_frames",""))
    except (ValueError,TypeError,ZeroDivisionError):
        raise ValueError(f"{name} 无法核验准确帧率和帧数") from None
    check(fps==_rate(meta["fps"]),f"{name} 帧率与 media 不符")
    check(frames==meta["frames"],f"{name} 帧数与 media 不符")

def _media_path(base,name):
    check(isinstance(name,str) and name.strip() and "\x00" not in name,"素材路径不能为空")
    return (base/name).resolve()

def _audio_duration(asset):
    s=asset["audio"]
    check(s,f"{asset['file']} 缺少可用音轨")
    try:
        if s.get("duration_ts") not in (None,"N/A") and s.get("time_base"):
            return int(s["duration_ts"])*Fraction(s["time_base"])
        sec=s.get("duration")
        if sec in (None,"N/A"):sec=asset["seconds"]
        return Fraction(str(sec))
    except (KeyError,TypeError,ValueError,OverflowError,ZeroDivisionError):
        raise ValueError(f"{asset['file']} 音轨时长无法核实") from None
def _audio_spec(asset,fps):
    s=asset["audio"]
    duration=_audio_duration(asset)
    # Decimal ffprobe durations have only six places, unlike exact time-base ticks.
    if s.get("duration_ts") in (None,"N/A") or not s.get("time_base"):
        duration-=Fraction(1,2000000)
    total=math.ceil(duration*fps)
    check(0<total<=2147483647,"音轨时长无效")
    return dict(frames=total,index=nframe(s["index"]))

def build(spec,target,offline=False):
    source=existing(spec)
    data=json.loads(source.read_text(encoding="utf-8-sig"))
    check(type(offline)==bool,"offline 必须为布尔值")
    check(isinstance(data,dict) and set(data)<={"profile","clips","title","media"},"工程字段只支持 profile、title、clips、media")
    check(isinstance(data.get("clips"),list),"需要 clips 列表")
    profile=data.get("profile","vertical_hd_30")
    prof,w,h,fps=_profile(profile)
    if isinstance(profile,dict):profile=prof["description"]
    declarations={}
    check(isinstance(data.get("media",{}),dict),"media 应为按素材路径索引的对象")
    for filename,meta in data.get("media",{}).items():
        p=_media_path(source.parent,filename)
        check(p not in declarations,f"media 路径重复 {filename}")
        declarations[p]=_declared(meta,fps)
        check(not meta.get("audio") or p.suffix.lower()==".wav","拟音声明仅支持 WAV")
    root=ET.Element("mlt",{"LC_NUMERIC":"C","producer":"main_bin","version":"7.43.0"})
    ET.SubElement(root,"profile",prof)
    uid="{"+str(uuid.uuid4())+"}"
    target=new(target,{".kdenlive"})
    check(target not in declarations,"工程路径不能覆盖预留的素材路径")
    doc=str(time.time_ns()//1000000)
    clips=data["clips"]
    check(all(isinstance(c,dict) and isinstance(c.get("track"),str)
              and re.fullmatch("A[1-8]|V[12]",c["track"]) and "frames" in c and "file" in c
              for c in clips),"片段须含 file、frames 和 track（A1–A8、V1、V2）")
    n_audio=max([2]+[int(c["track"][1]) for c in clips if c["track"].startswith("A")])
    tracks={f"A{i}":[] for i in range(n_audio,0,-1)}
    tracks.update(V1=[],V2=[])
    assets={}
    for c in data["clips"]:
        t=c["track"]
        audio=t.startswith("A")
        check(set(c)<=({"track","file","at","in","frames","name"}|({"gain"} if audio else {"eq","motion","fit","smooth","shutter"})),f"{t} 有未知属性")
        if "name" in c:
            check(isinstance(c["name"],str) and c["name"].strip() and not re.search(r"[\x00-\x1f]",c["name"]),"镜头名须为非空单行文本")
        p=_media_path(source.parent,c["file"])
        meta=declarations.get(p)
        check(not meta or audio==bool(meta.get("audio")),f"{p.name} 声明的类型与轨道不符")
        check(not offline or meta or audio,f"离线工程需要在 media 声明视频 {p.name}")
        if p not in assets:
            if offline and meta:
                check(not p.exists() or p.is_file(),f"素材路径不是文件 {p}")
                if audio:
                    a=dict(file=str(p),video=None,audio=dict(index=0))
                else:
                    a=dict(file=str(p),video=dict(index=0,width=meta["width"],height=meta["height"]),audio=None)
            else:
                a=info(existing(p))
                if meta:_verify_media(a,meta)
            a["meta"]=meta
            a["length"]=meta["frames"] if meta else math.ceil(a["seconds"]*fps-.0001)
            a["audio_spec"]=None
            a["used_video"]=False
            a.update(id=str(4+len(assets)),uuid="{"+str(uuid.uuid4())+"}",
                     path=Path(os.path.relpath(p,target.parent)).as_posix() if p.anchor==target.anchor else p.as_posix())
            assets[p]=a
        a=assets[p]; stream=a["audio" if audio else "video"]
        check(stream,f"{p.name} 缺少 {t} 需要的流")
        if not audio:
            a["used_video"]=True
            check(stream.get('color_transfer') not in ('smpte2084','arib-std-b67'),"此项目为 SDR，请先明确 HDR 转换方案")
        at=nframe(c.get("at",0)); start=nframe(c.get("in",0)); d=nframe(c["frames"])
        if audio:
            a["audio_spec"]=dict(frames=meta["frames"],index=0) if meta else _audio_spec(a,fps)
            total=a["audio_spec"]["frames"]
            a["length"]=max(a["length"],total)
        else:
            total=a["length"] if meta else math.ceil(float(stream.get("duration",a["seconds"]))*fps-0.0001)
        check(d and start+d<=total,f"{p.name} 取段 {start}+{d} 超出 {total} 帧")
        tracks[t].append((at,d,start,c,a))
    check(tracks['V1'] or tracks['V2'],"至少要有一段视频")
    length=max(at+d for items in (tracks["V1"],tracks["V2"]) for at,d,*_ in items)
    check(all(at+d<=length for t,items in tracks.items() if t.startswith("A") for at,d,*_ in items),
          "音频超过视频结束帧，请缩短音频片段或补足画面")
    for a in assets.values():
        if not a["used_video"]:a["length"]=a["audio_spec"]["frames"]
    check(length<=2147483647,"工程超出 MLT 帧数范围")
    last=str(length-1)
    def chain(a,identifier,kind,name=None):
        total=a["length"]
        e=ET.SubElement(root,"chain",id=identifier,out=str(total-1))
        prop(e,dict(length=total,eof="pause",resource=a["path"],mlt_service="avformat",
                    audio_index=a["audio"]["index"] if a["audio"] and kind!="V" else -1,
                    video_index=a["video"]["index"] if a["used_video"] and kind!="A" else -1))
        if a["meta"]:prop(e,{"kcut:media":json.dumps(a["meta"],separators=(",",":"))})
        if a["audio_spec"] and kind!="V":
            prop(e,{"kcut:audio":json.dumps(a["audio_spec"],separators=(",",":"))})
        kde(e,clipname=name or Path(a["file"]).name,folderid=-1,id=a["id"],control_uuid=a["uuid"],clip_type=0)
    bg=ET.SubElement(root,"producer",{"id":"black","in":"0","out":last})
    prop(bg,dict(length=2147483647,eof="continue",resource="black",mlt_service="color",mlt_image_format="rgba"))
    kde(bg,playlistid="black_track")
    for a in assets.values():
        chain(a,"bin"+a["id"],"bin")
    for i,(t,clips) in enumerate(tracks.items()):
        audio=t[0]=="A"
        clips.sort(key=lambda item:item[0])
        for j,(*_,c,a) in enumerate(clips):
            chain(a,f"c{i}_{j}",t[0],c.get("name"))
        pl=ET.SubElement(root,"playlist",id=f"p{i}")
        blank=ET.SubElement(root,"playlist",id=f"p{i}b")
        if audio:
            kde(pl,audio_track=1);kde(blank,audio_track=1)
        cursor=0
        for j,(at,d,start,c,a) in enumerate(clips):
            check(at>=cursor,f"{t} 第 {at} 帧重叠，请移到另一轨")
            if at>cursor: ET.SubElement(pl,"blank",length=str(at-cursor))
            ent=ET.SubElement(pl,"entry",{"producer":f"c{i}_{j}","in":str(start),"out":str(start+d-1)})
            kde(ent,id=a["id"])
            if "name" in c:kde(ent,clipname=c["name"])
            v=a["video"] or {}
            dar=v.get("display_aspect_ratio","0:1")
            ar=float(Fraction(dar.replace(':','/'))) if dar and dar!="N/A" else 0
            ar=ar or v.get('width',1)/v.get('height',1)
            if any(x.get("rotation",0)%180 for x in v.get('side_data_list',[])):ar=1/ar
            effects(ent,c,d,audio,w,h,ar)
            cursor=at+d
        descr={"id":f"tr{i}","in":"0"}
        if cursor:descr["out"]=str(cursor-1)
        tr=ET.SubElement(root,"tractor",descr)
        kde(tr,track_name=t,trackheight=72,timeline_active=1,collapsed=0)
        if audio:kde(tr,audio_track=1)
        for name in [f"p{i}",f"p{i}b"]: ET.SubElement(tr,"track",producer=name,hide="video" if audio else "audio")
    seq=ET.SubElement(root,"tractor",{"id":"sequence","in":"0","out":last})
    kde(seq,uuid=uid,id=3,folderid=2,clipname=data.get("title","Sequence 1"),producer_type=17,
        control_uuid="{"+str(uuid.uuid4())+"}",clip_type=0,duration=length,maxduration=length)
    sp=dict(activeTrack=n_audio,audioChannels=2,audioTarget=n_audio-1,documentuuid=uid,hasAudio=1,hasVideo=1,
            position=0,tracks=len(tracks),tracksCount=len(tracks),videoTarget=n_audio,zonein=0,zoneout=length,zoom=2 if length<=8*fps else 6,groups="[]",guides="[]")
    prop(seq,{"kdenlive:sequenceproperties."+k:v for k,v in sp.items()})
    ET.SubElement(seq,"track",producer="black")
    for i in range(len(tracks)):ET.SubElement(seq,"track",producer=f"tr{i}")
    for i in range(len(tracks)):
        t=ET.SubElement(seq,"transition",id=f"trans{i}")
        prop(t,dict(a_track=0,b_track=i+1,always_active=1,internal_added=237,mlt_service="mix" if i<n_audio else "qtblend"))
        if i<n_audio:prop(t,dict(sum=1,accepts_blanks=1,kdenlive_id="mix"))
    main=ET.SubElement(root,"playlist",id="main_bin")
    prop(main,{"kdenlive:folder.-1.2":"Sequences","xml_retain":1})
    props=dict(activetimeline=uid,opensequences=uid,uuid=uid,documentid=doc,profile=profile,version="1.1",compositing=1,
               enableproxy=0,generateproxy=0,enableexternalproxy=0)
    prop(main,{"kdenlive:docproperties."+k:v for k,v in props.items()})
    ET.SubElement(main,"entry",{"producer":"sequence","in":"0","out":last})
    for a in assets.values():
        ET.SubElement(main,"entry",{"producer":"bin"+a["id"],"in":"0","out":str(a["length"]-1)})
    tr=ET.SubElement(root,"tractor",{"id":"project","in":"0","out":last})
    kde(tr,projectTractor=1)
    ET.SubElement(tr,"track",{"producer":"sequence","in":"0","out":last})
    ET.indent(root)
    with target.open("xb") as f:ET.ElementTree(root).write(f,encoding="utf-8",xml_declaration=True)
    return dict(file=str(target),fps=_json_rate(fps),frames=length,clips=len(data["clips"]),sources=len(assets),
                width=w,height=h,offline=offline,audio_tracks=sum(bool(items) for t,items in tracks.items() if t.startswith("A")))

def doctor():
    from importlib.util import find_spec
    check(all(APP.values()),f"未找全 Kdenlive、melt 和 FFmpeg 工具 {APP}")
    version=" ".join(run("melt","-version")).strip().splitlines()[0]
    out,err=run("melt","-query","filters")
    plugins=set(re.findall(r"^\s*-\s+(\S+)"," ".join([out,err]),re.M))
    return dict(bin=str(Path(APP["melt"]).parent),mlt=version,
                audio={k:find_spec(k) is not None for k in ("kcut_audio","numpy","scipy")},
                ffmpeg=run("ffmpeg","-version")[0].splitlines()[0].split(" Copyright")[0],
                filters={k:k in plugins for k in ("volume","qtblend","avfilter.eq")},
                warnings=["SoX 模块未加载，避免调用 sox 效果"] if "libmltsox" in err else [])

def to_frames(t,fps):
    if t.isdigit():return int(t)
    h,m,s=t.replace(",",".").split(":")
    return round((int(h)*3600+int(m)*60+Fraction(s))*fps)

def _project_profile(root):
    node=root.find("profile")
    check(node is not None,"缺少工程 profile")
    attrs=node.attrib
    name=root.findtext(".//property[@name='kdenlive:docproperties.profile']")
    if name in PROFILES:
        spec=name
    else:
        # A Kdenlive re-save can change the custom profile ID. Never pass that
        # ID or arbitrary XML strings to melt as a path or a configuration.
        spec=dict(width=int(attrs["width"]),height=int(attrs["height"]),
                  fps=attrs["frame_rate_num"]+"/"+attrs["frame_rate_den"])
    prof,w,h,fps=_profile(spec)
    check(all(attrs.get(k)==v for k,v in prof.items() if k!="description"),
          "工程 profile 不一致，需逐行、方形像素、Rec.709 且显示比例匹配")
    return (name if name in PROFILES else prof),w,h,fps

@contextmanager
def _mlt_profile(profile):
    if isinstance(profile,str):
        check(profile in PROFILES,"不支持的预设")
        yield profile
        return
    with tempfile.TemporaryDirectory(prefix="kcut-profile-") as folder:
        file=Path(folder)/"profile"
        file.write_text("".join(f"{k}={v}\n" for k,v in profile.items()),encoding="ascii",newline="\n")
        yield file.as_posix()

def _check_sources(root,path,fps):
    checked={}; audio={}
    for chain in root.findall("chain"):
        resource=chain.findtext("property[@name='resource']")
        check(resource and (path.parent/resource).is_file(),f"素材缺失或不是本地文件 {resource}")
        declaration=chain.findtext("property[@name='kcut:media']")
        if declaration is not None:
            p=(path.parent/resource).resolve()
            meta=_declared(json.loads(declaration),fps)
            if p not in checked:
                _verify_media(info(p),meta)
                checked[p]=meta
            check(checked[p]==meta,f"工程中同一素材的声明不一致 {p.name}")
        spec=chain.findtext("property[@name='kcut:audio']")
        if spec is not None and declaration is None:
            p=(path.parent/resource).resolve()
            if p not in audio:audio[p]=_audio_spec(info(p),fps)
            check(audio[p]==json.loads(spec) and str(audio[p]["index"])==chain.findtext("property[@name='audio_index']"),
                  f"{p.name} 音轨或时长已变化，请重建工程")

def render(project,output,start,count,preview):
    path=existing(project)
    check(path.suffix.lower()==".kdenlive","需要本地 .kdenlive 工程")
    root=ET.parse(path).getroot()
    profile,w,h,fps=_project_profile(root)
    tractors=root.findall("tractor")
    seqs=[t for t in tractors if t.find("property[@name='kdenlive:uuid']") is not None]
    check(len(seqs)==1,"仅支持单序列工程")
    duration=to_frames(tractors[-1].get("out"),fps)+1
    # Native Kdenlive sometimes stores a trailing frame in the project tractor.
    if seqs[0].findtext("property[@name='kdenlive:maxduration']"):
        lim=int(seqs[0].findtext("property[@name='kdenlive:maxduration']"))
        if lim==duration-1:duration=lim
    start=nframe(start)
    count=nframe(count) if count is not None else duration-start
    check(0<count and start+count<=duration,f"范围越界，工程共 {duration} 帧")
    _check_sources(root,path,fps)
    audio=any(pl.findtext("property[@name='kdenlive:audio_track']")=="1" and pl.find("entry") is not None
              for pl in root.findall("playlist"))
    # Keep the project canvas. Smaller MLT consumer geometry would crop qtblend pixel keyframes.
    dest=new(output,{".mp4"})
    tmp=dest.with_name("kcut-"+uuid.uuid4().hex+".mp4")
    raw=tmp.with_suffix(".mov") if audio else tmp
    try:
        opts=["acodec=pcm_s16le","frequency=48000","channels=2"] if audio else ["an=1"]
        with _mlt_profile(profile) as mlt_profile:
            _,err=run("melt","-silent","-profile",mlt_profile,"xml:"+path.as_posix(),f"in={start}",f"out={start+count-1}",
                      "-consumer","avformat:"+raw.as_posix(),"real_time=-1","vcodec=libx264","threads=6",
                      "preset=ultrafast" if preview else "preset=fast","crf=21" if preview else "crf=17",
                      "pix_fmt=yuv420p","movflags=+faststart",f"s={w}x{h}",*opts)
        check(raw.is_file(),"未生成文件 "+err[-800:])
        if audio:
            # Avoid extra AAC padding from the bundled MLT MP4 consumer.
            samples=round(48000*count/fps)
            run("ffmpeg","-v","error","-n","-i",raw,"-map","0:v:0","-map","0:a:0","-c:v","copy",
                "-af",f"apad=whole_len={samples},atrim=end_sample={samples},asetpts=N/SR/TB",
                "-ar","48000","-ac","2","-c:a","aac","-b:a","192k","-movflags","+faststart",tmp)
        m=info(tmp); v=m["video"]
        check(v and int(v.get("nb_frames",0))==count and (v["width"],v["height"])==(w,h) and
              Fraction(v["avg_frame_rate"])==fps,"导出帧数或预设不符 "+str(v))
        check(bool(m["audio"])==audio,"音轨与计划不一致")
        if audio:
            s=m["audio"]
            check(s["codec_name"]=="aac" and int(s["sample_rate"])==48000 and s["channels"]==2,"应输出 48 kHz 双声道 AAC")
            check(abs(float(s["duration"])-count/fps)<0.002 and
                  abs(float(s.get("start_time",0))-float(v.get("start_time",0)))<0.002,
                  "音频起点或长度不符，请核对源文件时间戳")
        check(not dest.exists(),"输出文件已存在")
        tmp.rename(dest)
        result=dict(file=str(dest),size=[w,h],fps=_json_rate(fps),start=start,frames=count,seconds=m["seconds"],audio=bool(m["audio"]))
        notices=[l for l in err.splitlines() if re.search(r'\b(error|invalid|failed|missing|not found)\b',l,re.I) and "libmltsox" not in l]
        if notices:result["warnings"]=notices[:4]
        return result
    finally:
        tmp.unlink(missing_ok=True)
        if audio:raw.unlink(missing_ok=True)

def ffread(path,*opts):
    return run("ffmpeg","-hide_banner","-nostats","-nostdin","-xerror","-i",path,*opts,"-f","null","-")[1]

def sheet(path,output,start,step,count,cols):
    m=info(path); v=m["video"]
    check(v,"文件没有视频")
    check(0<count<=64 and 0<cols<=8 and step>=1,"取 1~64 张，1~8 列，步长至少 1")
    indices=[nframe(start)+i*step for i in range(count)]
    if v.get("nb_frames"):check(indices[-1]<int(v["nb_frames"]),f"取帧越界，总帧数 {v['nb_frames']}")
    dest=new(output,{".jpg",".png"})
    height,width=(320,180) if v["width"]<v["height"] else (180,320)
    cols=min(cols,count)
    vf=(f"trim=end_frame={indices[-1]+1},select='gte(n,{start})*not(mod(n-{start},{step}))',"
        f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,"
        f"setsar=1,showinfo,tile={cols}x{math.ceil(count/cols)}:padding=2:color=0x222529")
    _,err=run("ffmpeg","-nostats","-hide_banner","-n","-i",m["file"],"-map",f"0:{v['index']}",
              "-vf",vf,"-frames:v","1","-q:v","2","-update","1",dest)
    times=re.findall(r"\bpts_time:\s*([-\d.e+]+)",err)
    check(dest.exists() and times,"没有取到画面")
    return dict(file=str(dest),columns=cols,frames=indices[:len(times)],seconds=list(map(float,times[:count])))

def inspect_file(path):
    m=info(path);v,a=m["video"],m["audio"]; opts=[]
    if v:opts.extend(["-map",f"0:{v['index']}","-vf","blackdetect=d=0.06:pix_th=0.08,freezedetect=n=-50dB:d=0.5"])
    if a:
        tail=float(a.get("duration",m["seconds"]))
        opts.extend(["-map",f"0:{a['index']}","-af",f"atrim=duration={tail},ebur128=peak=true:framelog=verbose,silencedetect=n=-45dB:d=0.2"])
    check(opts,"没有可检查的音视频流")
    log=ffread(m["file"],*opts)
    res=dict(seconds=m["seconds"],video=bool(v),audio=bool(a))
    if a:
        for field,pat in [("integrated_LUFS",r"\bI:\s+(\S+) LUFS"),("true_peak_dBTP",r"Peak:\s+(\S+) dBFS")]:
            val=re.findall(pat,log)
            if val:res[field]=val[-1]
    if v and a:
        for k,field in [("start_time","audio_minus_video_start_ms"),("duration","audio_minus_video_duration_ms")]:
            if k in a and k in v:res[field]=round(1000*(float(a[k])-float(v[k])),2)
    for ev in ["black","freeze","silence"]:
        starts=re.findall(ev+r"_start:\s*([\d.e+-]+)",log)
        ends=re.findall(ev+r"_end:\s*([\d.e+-]+)",log)
        res[ev+"_count"]=len(starts)
        if starts:res[ev+"_sec"]=[[float(t),min(float(ends[i]),m["seconds"]) if i<len(ends) else None] for i,t in enumerate(starts[:20])]
    return res

def cuts(path,threshold):
    m=info(path); check(m["video"],"需要视频")
    th=num(threshold,0,1)
    log=ffread(m["file"],"-an","-vf",f"scale=320:-2,select='gt(scene,{th})',showinfo")
    times=re.findall(r"\bpts_time:\s*([-\d.e+]+)",log)
    return dict(count=len(times),seconds=list(map(float,times[:100])),threshold=th)

def wave(path,output,start,seconds):
    m=info(path);a=m["audio"];check(a,"文件缺少音轨")
    num(start,0,m["seconds"]);num(seconds,.01,120)
    end=min(start+seconds,float(a.get("duration",m["seconds"])))
    check(end>start,"开始时间已超过音频末尾")
    dest=new(output,{".png"})
    filt=(f"[0:{a['index']}]atrim=start={start}:end={end},asetpts=PTS-STARTPTS,aformat=channel_layouts=mono,"
          "asplit=2[a][b];[a]showwavespic=s=1200x190:colors=0x60e6da:scale=sqrt,format=rgb24[w];"
          "[b]showspectrumpic=s=1200x330:legend=0:scale=log:fscale=log:color=intensity,format=rgb24[s];"
          "[w][s]vstack=inputs=2[out]")
    run("ffmpeg","-v","error","-n","-i",m["file"],"-filter_complex",filt,"-map","[out]","-frames:v","1","-update","1",dest)
    check(dest.is_file(),"未能生成波形")
    return dict(file=str(dest),start_sec=start,end_sec=end,ms_per_pixel=round((end-start)*1000/1200,4))

def tips(topic):
    path=Path(__file__).resolve().with_name("剪辑经验.md")
    blocks=re.split(r"(?m)^## ",path.read_text(encoding="utf-8-sig"))[1:]
    sections={b.split(maxsplit=1)[0]:b.strip() for b in blocks}
    if not topic:return {k:b.splitlines()[0].split(" · ",1)[-1] for k,b in sections.items()}
    check(topic in sections,"可用主题 "+", ".join(sections))
    return {"topic":topic,"lines":sections[topic].splitlines()[1:]}

def main():
    p=argparse.ArgumentParser(description="KCut · Kdenlive 和 FFmpeg 的本地剪辑接口。输出为 JSON，不覆盖已有文件。")
    sub=p.add_subparsers(dest="cmd",required=True)
    def command(name,help,output=False):
        q=sub.add_parser(name,help=help,description=help)
        if name!="doctor":q.add_argument("input")
        if output:q.add_argument("output")
        return q
    command("doctor","检查本机工具与滤镜")
    command("probe","查询媒体编码、帧率、色彩标签和音轨")
    q=sub.add_parser("tips",help="按需查阅剪辑经验。无参数列出主题，tips audio 查看音频建议")
    q.add_argument("topic",nargs="?",help="单个主题，如 audio、sync、mix")
    q=command("audio","测节拍和音量回升。用 --at 秒检查音画落点，--pitch 估算主导音高",False)
    q.add_argument("--start",type=float,help="分析起点秒数。默认从头，指定 --at 时提前至多 1.5 秒")
    q.add_argument("--seconds",type=float,help="分析 0.2 到 120 秒，默认 120 秒，指定 --at 时默认 3.5 秒")
    q.add_argument("--at",type=float,help="画面动作或切镜在文件中的绝对秒数，比较附近的声音和画面变化")
    q.add_argument("--fps",type=float,help="按工程 fps 计算帧差，默认源平均帧率")
    q.add_argument("--pitch",action="store_true",help="主导周期估计，适合独立人声。混音只供参考")
    q.add_argument("--report",help="输出交互图表 .html，不含音视频")
    q.add_argument("--details",help="保存完整曲线及瞬态时间列表 .json")
    q.epilog="例子见 tips audio。按需加载 NumPy 和 SciPy。每次分析第一条音轨，默认只打印摘要。"
    q=command("project","剪辑计划 JSON → 可编辑的 .kdenlive",True)
    q.add_argument("--offline",action="store_true",help="按 media 声明预留无声视频，已有音频仍用 ffprobe 核对")
    q.formatter_class=argparse.RawDescriptionHelpFormatter
    q.epilog="""示例见脚本旁的 demo/plan.json。file 路径相对 JSON，帧号从 0 起，按工程帧率。
离线建项时提供预留素材的准确帧数。可用正偶数画幅，fps 如 24 或 "24000/1001"。
{"profile":{"width":3072,"height":3840,"fps":24},
 "media":{"film.mp4":{"width":3072,"height":3840,"fps":24,"frames":72}},
 "clips":[{"track":"V1","name":"开场","file":"film.mp4","frames":72}]}
常规建项会核对已声明的素材，未声明的素材仍按实际媒体读取。
{"profile":"vertical_hd_30","clips":[
 {"track":"V1","file":"a.mp4","at":0,"in":0,"frames":60,"fit":"cover",
  "motion":[[0,1,0,0,1,0],[59,1.1,0,0,1,0]],"smooth":true,"shutter":120},
 {"track":"A1","file":"a.mp4","at":0,"in":0,"frames":60,"gain":-2}]}
V1/V2 只取画面，A1–A8 取首条音轨。现有本地音频不放入 media。
预留 48 kHz 双声道拟音时在 media 加 "fx/name.wav":{"audio":true,"frames":12,"fps":24}。
同轨不可重叠，声音不能长于画面。gain 关键帧按片段局部帧线性插值，-100 至 +30 dB。
例：[[0,-100],[5,-6],[53,-6],[59,-100]] 为 60 帧片段的淡入淡出。
motion 行为 [局部帧,倍率,横移比例,纵移比例,不透明度,旋转度]。
gain 是 dB 数值或 [[0,-3],[59,-9]]。预设有 """+", ".join(PROFILES)
    q=command("render","本地可信工程 → MP4。区间用工程帧号，--preview 保留构图并使用较快编码",True)
    q.add_argument("--start",type=int,default=0)
    q.add_argument("--frames",type=int)
    q.add_argument("--preview",action="store_true")
    q=command("frames","视频 → JPG 或 PNG 画格表。按源文件帧号取样，返回帧号与时间",True)
    for k,d in [("start",0),("step",1),("count",12),("cols",4)]:q.add_argument("--"+k,type=int,default=d)
    q=command("cuts","按画面变化强度列出候选切点，最多返回前 100 个")
    q.add_argument("--threshold",type=float,help="固定阈值默认 0.3，自适应模式的最低变化量默认 0.043")
    q.add_argument("--adaptive",action="store_true",help="按局部运动强度检测硬切，过滤短闪，返回源帧号和时间戳（需要 NumPy）")
    q.add_argument("--min-gap",type=int,help="自适应模式下相邻切点最少间隔的源帧数，默认 4")
    q=command("wave","音频或视频 → 波形和频谱 PNG，时间单位为秒",True)
    q.add_argument("--start",type=float,default=0)
    q.add_argument("--seconds",type=float,default=15)
    command("check","测量响度、时间戳和时长差，列出疑似黑帧、静帧及静音区间")
    a=p.parse_args()
    if a.cmd=="tips":return tips(a.topic)
    if a.cmd=="audio":
        sys.dont_write_bytecode=True
        import kcut_audio
        return kcut_audio.analyze(sys.modules[__name__],a)
    if a.cmd=="doctor":return doctor()
    if a.cmd=="probe":return info(a.input)
    if a.cmd=="project":return build(a.input,a.output,offline=a.offline)
    if a.cmd=="render":return render(a.input,a.output,a.start,a.frames,a.preview)
    if a.cmd=="frames":return sheet(a.input,a.output,a.start,a.step,a.count,a.cols)
    if a.cmd=="cuts":
        if a.adaptive:
            sys.dont_write_bytecode=True
            from adaptive_cuts import detect
            return detect(APP["ffmpeg"],info(a.input),a.threshold,4 if a.min_gap is None else a.min_gap)
        check(a.min_gap is None,"--min-gap 需要同时指定 --adaptive")
        return cuts(a.input,.3 if a.threshold is None else a.threshold)
    if a.cmd=="wave":return wave(a.input,a.output,a.start,a.seconds)
    if a.cmd=="check":return inspect_file(a.input)

if __name__=="__main__":
    try:
        print(json.dumps(main(),ensure_ascii=False))
    except Exception as exc:
        print(json.dumps({"error":str(exc)},ensure_ascii=False),file=sys.stderr)
        sys.exit(1)
