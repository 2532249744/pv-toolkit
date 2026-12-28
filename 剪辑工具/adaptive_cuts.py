"""Streaming hard cut detector for KCut. Reads a reduced video stream, no image files."""
from collections import deque
import os
import re
from statistics import median
import subprocess
import tempfile


def detect(app, media, threshold=None, min_gap=4):
    import numpy as np
    if not app:
        raise ValueError("自适应切镜需要 FFmpeg")
    if not media["video"]:
        raise ValueError("需要视频流")
    if threshold is None:
        threshold = .043
    if not 0 <= threshold <= 1 or min_gap < 1:
        raise ValueError("threshold 取 0–1，min-gap 至少为 1 帧")
    stream = media["video"]
    width,height = 96,54
    # Showinfo is placed after scaling. The passthrough output preserves input
    # frame order and variable-rate timestamps, without synthetic duplicates.
    cmd = [app, "-hide_banner","-nostdin","-nostats","-xerror","-i",media["file"],
           "-map",f"0:{stream['index']}","-an","-sn","-dn",
           "-vf",f"scale={width}:{height}:flags=area,format=rgb24,showinfo=checksum=0",
           "-fps_mode","passthrough","-pix_fmt","rgb24","-f","rawvideo","pipe:1"]
    window = deque(maxlen=4)
    deltas, bridges = [], []
    def diff(a,b):
        d = np.abs(a-b)
        return float(np.max(d,axis=2).mean())/255.
    env=os.environ.copy()
    env["PATH"]=os.path.dirname(app)+os.pathsep+env.get("PATH","")
    # Spool metadata separately so stderr cannot block the raw-video pipe.
    with tempfile.TemporaryFile() as log:
        with subprocess.Popen(cmd, stdout=subprocess.PIPE,stderr=log,env=env,
                              stdin=subprocess.DEVNULL) as proc:
            try:
                while True:
                    data=proc.stdout.read(width*height*3)
                    if not data:break
                    if len(data)!=width*height*3:raise ValueError("视频解码中断")
                    cur=np.frombuffer(data,np.uint8).reshape(height,width,3).astype(np.int16)
                    deltas.append(diff(cur,window[-1]) if window else 0.)
                    # A flash lasting one or two frames returns to its starting
                    # composition. A true cut stays different on either side.
                    bridges.append([diff(cur,window[-i]) for i in (2,3) if len(window)>=i])
                    window.append(cur)
            except BaseException:
                proc.kill()
                raise
            code=proc.wait()
        if code:
            log.seek(max(0,log.tell()-1200))
            raise RuntimeError(log.read().decode("utf8","replace"))
        log.seek(0)
        times=[]
        pattern=re.compile(rb"\bn:\s*(\d+)\s+pts:\s*\S+\s+pts_time:\s*([-+.0-9eE]+)")
        for row in log:
            m=pattern.search(row)
            if m:
                if int(m[1])!=len(times):
                    raise ValueError("视频在中途切换了编码参数，请先分段分析")
                times.append(float(m[2]))
    if not deltas or len(times)!=len(deltas):
        raise ValueError("没有取得完整的帧时间戳")
    selected=[]
    n=len(deltas)
    # Keep the first and last shots usable too. Motion at the end of a pan
    # can otherwise look like an isolated cut with no following context.
    for i in range(min_gap,n-min_gap+1):
        score=deltas[i]
        if score<threshold:continue
        nearby=deltas[max(1,i-10):i-1]+deltas[i+2:i+11]
        base=median(nearby) if nearby else 0.
        noise=median(abs(v-base) for v in nearby) if nearby else 0.
        if score < max(base*2.25,base+max(.018,5*noise)):continue
        aligned=[bridges[end][lag-2] for lag in (2,3) for end in range(i,i+lag)
                 if lag<=end<n]
        if aligned and min(aligned)<score*.40:continue
        if selected and i-selected[-1]<min_gap:
            if score<=deltas[selected[-1]]:continue
            selected.pop()
        selected.append(i)
    first=selected[:100]
    return dict(mode="adaptive",count=len(selected),seconds=[times[i] for i in first],
                frames=first,scores=[round(deltas[i],5) for i in first],threshold=threshold,
                min_gap=min_gap,decoded_frames=n,truncated=len(selected)>len(first))
