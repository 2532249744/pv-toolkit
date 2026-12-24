"""Optional read-only signal measurements for KCut. No models, playback, or media export."""
from __future__ import annotations
from fractions import Fraction
import html, json, math, re, subprocess
from pathlib import Path
try:
    import numpy as np
    from scipy import signal
except ImportError as ex:
    raise RuntimeError("audio 需要 NumPy 和 SciPy。请使用装有这两个包的 Python，其他命令不依赖它们。") from ex

RATE = 16000
HOP = 80  # 5 ms

def rnd(x, n=3):
    return round(float(x), n) if np.isfinite(x) else None

def db(power):
    return 10*np.log10(np.maximum(1e-12, power))

def decode(app, meta, start, stop):
    """Use the same file timeline as the video filters, including delayed audio."""
    stream=meta['audio']
    channels=min(int(stream['channels']),2)
    # A single decode feeds BS.1770 at the input rate and a downsampled analysis copy.
    af=(f"aresample=async=1:first_pts=0,atrim=start={start:.8f}:end={stop:.8f},"
        "asetpts=PTS-STARTPTS,ebur128=peak=true:framelog=verbose")
    cmd=[app,'-nostdin','-hide_banner','-nostats','-xerror','-i',meta['file'],
         '-map',f"0:{stream['index']}",'-vn','-af',af,'-ar',str(RATE),'-ac',str(channels),
         '-c:a','pcm_f32le','-f','f32le','-']
    r=subprocess.run(cmd,capture_output=True,stdin=subprocess.DEVNULL)
    log=r.stderr.decode('utf-8','replace')
    if r.returncode: raise ValueError('FFmpeg 读取音频失败 '+log[-520:])
    data=np.frombuffer(r.stdout,dtype='<f4').reshape(-1,channels)
    if len(data)<RATE//5: raise ValueError('有效音频不足 0.2 秒，请换一个分析区间')
    sec=len(data)/RATE
    def metric(name):
        found=re.findall(r'(?m)^\s*'+name+r':\s+([-\d.]+)\s',log)
        return float(found[-1]) if found else None
    loudness=dict(integrated_LUFS=metric('I') if sec>=.4 else None,
                  LRA_LU=metric('LRA') if sec>=10 else None,true_peak_dBTP=metric('Peak'))
    if abs(data).max()<1e-7:
        loudness.update(integrated_LUFS=None,LRA_LU=None)
    if channels==2:
        c=data.astype(np.float64)
        c-=np.mean(c,axis=0)
        en=(c*c).mean(axis=0)
        if min(en)>1e-12:
            loudness['LR_corr']=rnd(np.clip(np.mean(c[:,0]*c[:,1])/np.sqrt(en.prod()),-1,1),5)
    return data,loudness

def frame_stats(data):
    # Use both channels for energy, a single channel for spectral analysis if the mix cancels.
    mono=data.mean(axis=1)
    if np.mean(mono**2)<.05*np.mean(data**2): mono=data[:,0]
    n=len(mono)//HOP
    power=(data[:n*HOP].reshape(n,HOP,-1)**2).mean(axis=(1,2),dtype=np.float64)
    bass=signal.sosfilt(signal.butter(4,[42,110],btype='bandpass',fs=RATE,output='sos'),mono)
    low=(bass[:n*HOP].reshape(n,HOP)**2).mean(axis=1)
    # Positive changes across frequency bins. A 40 ms analysis window limits timing precision.
    win=np.hanning(640).astype('f')
    blocks=np.lib.stride_tricks.sliding_window_view(np.pad(mono,320),640)[::HOP][:n]
    attacks=np.zeros((n,2))
    for j in range(0,n,1000):
        left=max(0,j-3)
        mag=abs(np.fft.rfft(blocks[left:j+1000]*win,axis=1))
        logs=np.log1p(mag*5)
        flux=np.maximum(0,logs[3:]-logs[:-3])
        attacks[left+3:left+3+len(flux),0]=flux[:,2:300].mean(axis=1)
        attacks[left+3:left+3+len(flux),1]=flux[:,1:7].mean(axis=1)
    return mono,power,low,attacks

def tempo(attacks,low,start):
    """Look for a supported pulse, with a second check at twice the period."""
    n=len(low)
    if n<1200 or np.max(low)<1e-10:return None
    ac=np.zeros(410)
    for y,weight in ((attacks[:,0],.5),(attacks[:,1],.3),(np.sqrt(low),.2)):
        z=y-np.mean(y)
        c=signal.correlate(z,z,mode='full',method='fft')[n-1:n+409]
        if c[0]>1e-10: ac+=weight*c/c[0]
    lags=np.arange(67,201)   # about 60-180 BPM
    strength=ac[lags]+.42*np.maximum(0,ac[2*lags])
    idx=int(np.argmax(strength)); lag=int(lags[idx])
    if ac[lag]<.15 or strength[idx]<.21 or ac[lag]<max(ac[lag-1],ac[lag+1]):
        return None
    def refined(i):
        x,y,z=ac[i-1:i+2]
        return i+np.clip(.5*(x-z)/(x-2*y+z+1e-12),-.5,.5)
    period=refined(lag)
    k=2*lag-2+int(np.argmax(ac[2*lag-2:2*lag+3]))
    if ac[k]>.25 and abs(k-2*period)<1.8:period=.3*period+.7*refined(k)/2
    env=sum(c*y/(np.std(y)+1e-9) for y,c in [(attacks[:,0],.42),(attacks[:,1],.58)])
    # Accumulate observed attacks on a repeating grid. Phase is not a downbeat classification.
    grid=np.arange(math.ceil(period))
    samples=grid[:,None]+np.arange(int(n/period))[None,:]*period
    phase=int(np.argmax(np.interp(samples,np.arange(n),env,right=0).mean(axis=1)))
    return dict(bpm=rnd(12000/period,1),period_s=rnd(period/200,5),
                half_s=rnd(period/400,4),four_s=rnd(period/50,4),
                grid_origin_s=rnd(start+phase/200,4),periodicity=rnd(ac[lag],2))

def detect(attacks,power,start):
    y=attacks[:,0]
    floor=np.median(y)
    peaks,_=signal.find_peaks(y,distance=14,prominence=max(.0001,np.std(y)*.85),
                             height=max(.001,floor+.42*np.std(y)))
    peaks=[int(i) for i in peaks if power[max(0,i-3):i+7].max()>1e-8]
    # Compare the same 150 ms windows. Leave 100 ms between them around the attack.
    def level(i,j): return rnd(db(np.mean(power[i:j])),1)
    rebounds=[]
    for i in peaks:
        if i<90 or i+40>len(power):continue
        before,quiet,after=level(i-90,i-60),level(i-40,i-10),level(i+10,i+40)
        if after-quiet>=7 and before-quiet>=4 and after>-50:
            rebounds.append(dict(at_s=rnd(start+i/200),quiet_dBFS=quiet,
                                 after_dBFS=after,rise_dB=round(after-quiet,1)))
    return peaks,sorted(rebounds,key=lambda e:-e['rise_dB'])[:5]

def pitch_track(mono):
    """A normalized difference estimate for a dominant periodic voice, with unvoiced gaps."""
    # 50 ms frames, a 25 ms shift; compare equal-length windows to avoid edge bias.
    y=signal.sosfilt(signal.butter(3,105,fs=RATE,btype='highpass',output='sos'),mono)
    windows=np.lib.stride_tricks.sliding_window_view(y,800)[::400]
    values=[]
    for v in windows:
        if np.mean(v*v)<1e-7: values.append(None);continue
        a=v[:600]
        c=signal.correlate(v,a,mode='valid',method='direct')
        energy=np.r_[0,np.cumsum(v*v)]
        d=np.maximum(0,energy[600]+energy[600:]-energy[:-600]-2*c)
        q=np.r_[1,d[1:]*np.arange(1,len(d))/(np.cumsum(d[1:])+1e-12)]
        minima=np.flatnonzero((q[1:-1]<q[:-2])&(q[1:-1]<=q[2:])&(q[1:-1]<.45))+1
        minima=minima[minima>=23]
        valid=minima[q[minima]<.23]
        # A competing tone can make a doubled or tripled lag look more periodic.
        # Prefer an observed minimum near the previous estimate; never fill gaps.
        recent=[f for f in values[-3:] if f is not None]
        if recent and len(valid):
            prev=recent[-1]
            near=minima[abs(RATE/minima/prev-1)<.12]
            if len(near) and prev*valid[0]/RATE>1.65:
                valid=near[np.argsort(q[near])]
        if not len(valid):values.append(None);continue
        i=int(valid[0]); x0,x1,x2=q[i-1:i+2]
        lag=i+np.clip(.5*(x0-x2)/(x0-2*x1+x2+1e-12),-.5,.5)
        values.append(rnd(RATE/lag,1))
    return values

def scene_scores(api,meta,t):
    if not meta['video']:return []
    # Keep input PTS, including a possible audio/video start offset.
    vf=(f"trim=start={max(t-.34,0):.7f}:end={t+.28:.7f},scale=192:-2,"
        "select='gt(scene,0.06)',metadata=print:key=lavfi.scene_score")
    log=api.ffread(meta['file'],'-map',f"0:{meta['video']['index']}",'-an','-vf',vf)
    pairs=re.findall(r'pts_time:\s*([\d.e+-]+)[^\n]*\n+.*?lavfi\.scene_score=([\d.]+)',log)
    scores=[(float(s),float(v)) for s,v in pairs if abs(float(s)-t)<=.25]
    return sorted(sorted(scores,key=lambda p:-p[1])[:6])

def align(api,meta,t,rate,start,peaks,power):
    result={'anchor_s':rnd(t,5)}
    scores=scene_scores(api,meta,t)
    if scores:result['visual_changes_s']=[rnd(s,5) for s,v in scores]
    if rate:result['anchor_frame']=round(t*rate)
    nearby=[i for i in peaks if abs(start+i/200-t)<=.20]
    if nearby:
        i=min(nearby,key=lambda i:abs(start+i/200-t))
        moment=start+i/200
        result.update(transient_s=rnd(moment,5),audio_minus_anchor_ms=rnd((moment-t)*1000,1))
        if rate:result['audio_minus_anchor_frames']=rnd((moment-t)*rate,2)
        def part(lo,hi):
            a=i+lo;b=i+hi
            if a<0 or b>len(power):return None
            return [rnd(start+a/200),rnd(start+b/200),rnd(db(np.mean(power[a:b])),1)]
        before,after=part(-40,-10),part(10,40)
        if before and after:
            rise=round(after[2]-before[2],1)
            result.update(before_s_s_dBFS=before,after_s_s_dBFS=after,rise_dB=rise)
            if rise>=7:
                threshold=before[2]+6
                for j in range(i-10,i+1):
                    if db(np.mean(power[j:j+3]))>=threshold and db(np.mean(power[j+3:j+6]))>=threshold:
                        first=start+j/200
                        result.update(rise_start_s=rnd(first,5),rise_minus_anchor_ms=rnd((first-t)*1e3,1))
                        if rate:result['rise_minus_anchor_frames']=rnd((first-t)*rate,2)
                        break
    else:result['transient_s']=None
    return result

def analyze(api,args):
    meta=api.info(args.input)
    stream=meta['audio']
    api.check(stream,"这个文件没有音轨")
    end=float(meta['seconds'])
    at=args.at
    if at is not None:api.check(math.isfinite(at) and 0<=at<end,"--at 必须在文件时长内")
    duration=args.seconds if args.seconds is not None else (3.5 if at is not None else 120.)
    api.num(duration,.2,120.)
    start=args.start if args.start is not None else (max(0,at-min(1.5,duration/2)) if at is not None else 0.)
    api.num(start,0,end)
    stop=min(start+duration,end)
    api.check(stop-start>=.19999 and (at is None or start<=at<stop),"分析区间需至少 0.2 秒，且包含 --at 指定的时刻")
    rate=args.fps
    if rate is None and meta['video']:
        value=meta['video'].get('avg_frame_rate','0/0')
        if value not in ('0/0','N/A'):rate=float(Fraction(value)) or None
    if rate is not None:api.num(rate,.01,1000)
    report=api.new(args.report,{'.html'}) if args.report else None
    details=api.new(args.details,{'.json'}) if args.details else None
    api.check(api.APP['ffmpeg'],'缺少 FFmpeg')
    data,meters=decode(api.APP['ffmpeg'],meta,start,stop)
    stop=min(stop,start+len(data)/RATE)
    api.check(at is None or at<stop,'选定落点已经超过有效音频末尾')
    mono,power,low,attacks=frame_stats(data)
    pulse=tempo(attacks,low,start)
    peaks,rises=detect(attacks,power,start)
    measured=dict(source=Path(meta['file']).name,range_s=[rnd(start,5),rnd(stop,5)],
                  fps=rnd(rate,5) if rate else None,**meters,pulse=pulse,
                  transient_count=len(peaks),rebounds=rises)
    if at is not None:measured['alignment']=align(api,meta,at,rate,start,peaks,power)
    notes=[]
    if stop<end-.01 and args.seconds is None and at is None:notes.append('仅分析前 120 秒，可用 --start 分段')
    if meters.get('true_peak_dBTP') is not None and meters['true_peak_dBTP']>=0:
        notes.append('真峰值已到或超过 0 dBTP，导出时检查峰值余量')
    if meters.get('LR_corr',0)>.995:notes.append('左右声道接近相同，不宜依靠声道相减提取对白')
    if pulse is None and stop-start>=6:notes.append('未找到足够稳定的脉冲')
    if rate and meta['video'] and args.fps is None:
        notes.append('用源平均帧率换算帧差，工程帧率可用 --fps 指定')
    pitch=None
    if args.pitch:
        pitch=pitch_track(mono)
        valid=[v for v in pitch if v is not None]
        measured['pitch']=dict(voiced_fraction=rnd(len(valid)/max(1,len(pitch))),
            p10_p50_p90_Hz=[rnd(v,1) for v in np.percentile(valid,[10,50,90])] if valid else None)
        if at is not None:
            samples=[]
            for j in range(10):
                t=at+.1*j
                if t>=stop:break
                v=[f for i,f in enumerate(pitch) if f and t<=start+(i+1)*.025<t+.1]
                samples.append([rnd(t),rnd(np.median(v),1) if len(v)>=2 else None])
            measured['pitch']['after_anchor_100ms_Hz']=samples
        notes.append('音高仅代表主导周期，混音可能串入伴奏或出现倍频误差')
    measured['notes']=notes
    def curve(p):
        size=5
        frames=p[:(len(p)//size)*size].reshape(-1,size)
        return [rnd(z,1) for z in db(frames.mean(axis=1))]
    if details or report:
        series=dict(step_s=.025,RMS_dBFS=curve(power),bass42_110_dBFS=curve(low),
                    transients_s=[rnd(start+i/200,5) for i in peaks])
        if pitch is not None: series.update(pitch_start_s=rnd(start+.025,5),pitch_Hz=pitch)
        if report:
            page=html_page(measured,series)
            with report.open('x',encoding='utf-8') as f:f.write(page)
        if details:
            with details.open('x',encoding='utf-8') as f:
                json.dump(dict(summary=measured,series=series),f,ensure_ascii=False,allow_nan=False)
    if report:measured['report']=str(report)
    if details:measured['details']=str(details)
    return measured

def html_page(m,s):
    # Only numerical fields cross into JavaScript. Filenames are HTML-escaped.
    def show(x,u):return '—' if x is None else str(x)+' '+u
    pulse=m['pulse'] or {}
    a=m.get('alignment',{})
    cards=[('节拍估算',show(pulse.get('bpm'),'BPM')),('综合响度',show(m['integrated_LUFS'],'LUFS')),
           ('真峰值',show(m['true_peak_dBTP'],'dBTP')),('左右相关性',show(m.get('LR_corr'),''))]
    metrics=''.join('<div>'+k+'<strong>'+v+'</strong></div>' for k,v in cards)
    extra=''
    if a:
        items=[('画面对照点','anchor_s','秒'),('电平起升','rise_start_s','秒'),
               ('瞬态峰','transient_s','秒'),('前后电平差','rise_dB','dB')]
        extra='<p class="summary">'+'　·　'.join(k+' '+show(a.get(v),u) for k,v,u in items)+'</p>'
    obj=json.dumps(dict(**s,times=m['range_s'],pulse=pulse,anchor=a,hits=m['rebounds']),
                   allow_nan=False,separators=(',',':'))
    return '''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>KCut 音频观察</title>
<style>
*{box-sizing:border-box}body{background:#101822;color:#f0f6fe;font:15px/1.65 "Segoe UI","Microsoft YaHei",sans-serif;
margin:0 auto;max-width:1170px;padding:5vh 4vw}header{color:#69dece;letter-spacing:3px;font-weight:700}
h1{font-size:clamp(17px,2.4vw,26px);overflow-wrap:anywhere;margin:7px 0 19px}b{font-weight:600}
section{display:grid;grid-template-columns:repeat(4,1fr);gap:9px}section div{color:#b7c6d9;background:#1c2939;
padding:14px 18px;border-radius:12px}strong{display:block;color:#fff;font-size:clamp(16px,2vw,24px)}
p,footer{color:#aebed2;font-size:14px}.summary{color:#ffda8d}
main{background:#152131;border:1px solid #2b3c50;border-radius:14px;padding:12px;margin:14px 0}
canvas{width:100%;height:355px;display:block;touch-action:pan-y}output{display:block;color:#d4dfec;
font-variant-numeric:tabular-nums;padding:7px}button{background:#25394d;border:1px solid #415368;
padding:7px 11px;color:#ecf6ff;border-radius:8px;cursor:pointer;margin:5px 6px 1px 0}
button:hover,button:focus{background:#37516b}footer{margin-top:22px;border-top:1px solid #32445b;padding-top:15px}
@media(max-width:650px){section{grid-template-columns:1fr 1fr}section div{padding:9px}body{padding:14px}}
</style><header>KCUT　/　声音与时间线</header><h1>'''+html.escape(m['source'])+'''</h1>
<section>'''+metrics+'''</section>'''+extra+'''
<div id="controls"></div><main><canvas id="plot" tabindex="0" aria-label="音频分析时间线，左右方向键逐格查看"></canvas>
<output id="readout"></output></main>
<p>青色为混音电平，蓝色为 42–110 Hz 低频。灰色竖线是估算的节拍，顶部短线是声音瞬态。黄色竖线为指定的画面对照点，粉色竖线标出附近的瞬态峰。</p>
<p>电平每 25 毫秒取一格。移动指针或按方向键查看数值。点击上方按钮放大声音回升处。回升幅度比较的是前后各 150 毫秒的 RMS。</p>
<footer>'''+html.escape('。'.join(m['notes']))+'''<br>按所选区间计算。图表不含音视频，离线可用。</footer>
<script>
const d='''+obj+''',c=document.getElementById('plot'),g=c.getContext('2d'),r=document.getElementById('readout');
let [lo,hi]=d.times,t=d.anchor.anchor_s??d.hits[0]?.at_s??lo;
const clamp=(n,l,h)=>Math.max(l,Math.min(h,n)),fmt=n=>n==null?'—':n.toFixed(1);
function draw(){
 const W=c.clientWidth,H=c.clientHeight,D=window.devicePixelRatio||1;
 c.width=Math.round(W*D);c.height=Math.round(H*D);g.scale(D,D);g.font='12px "Segoe UI",sans-serif';
 const X=v=>18+(v-lo)/(hi-lo)*(W-36),V=(v,y,b,color)=>{if(v<lo||v>hi)return;
 g.fillStyle=color;g.fillRect(X(v),y,1.4,b-y)};
 if(d.pulse.period_s)for(let v=d.pulse.grid_origin_s;v<=hi;v+=d.pulse.period_s)V(v,24,H-29,'#2d4257');
 d.transients_s.forEach(v=>V(v,4,14,'#819bb6'));
 const lines=[['混音   dBFS',d.RMS_dBFS,-60,0,'#60decc'],['低频   dBFS',d.bass42_110_dBFS,-60,0,'#80afff']];
 if(d.pitch_Hz)lines.push(['主导音高估计   Hz',d.pitch_Hz,80,Math.max(400,...d.pitch_Hz),'#ffd086']);
 const h=(H-51)/lines.length;
 lines.forEach(([name,data,min,max,color],k)=>{
   const y=22+h*k;g.fillStyle=color; g.fillText(name,14,y+12);g.fillStyle='#33465a';g.fillRect(14,y+h-6,W-28,1);
   let pen=false;g.beginPath();g.strokeStyle=color;g.lineWidth=1.65;
   data.forEach((b,i)=>{const sec=d.times[0]+d.step_s*(i+(k===2?1:.5));
     if(b==null||sec<lo||sec>hi){pen=false;return}
     const x=X(sec),z=y+19+(h-25)*(1-clamp((b-min)/(max-min),0,1));
     if(k===2){g.fillStyle=color;g.fillRect(x-1,z-1,2.5,2.5)}
     if(pen)g.lineTo(x,z);else g.moveTo(x,z);pen=true});g.stroke()
 });
 if(d.anchor.anchor_s!=null)V(d.anchor.anchor_s,2,H-23,'#ffd283');
 if(d.anchor.transient_s!=null)V(d.anchor.transient_s,2,H-23,'#ff8198');
 V(t,2,H-23,'#d9ecff99');g.fillStyle='#b3c7d8';
 let n=Math.max(2,Math.floor(W/90));
 for(let i=0;i<=n;i++){let v=lo+(hi-lo)*i/n;g.fillText(v.toFixed(2)+'s',clamp(X(v)-17,1,W-47),H-6)}
 let j=clamp(Math.floor((t-d.times[0])/d.step_s),0,d.RMS_dBFS.length-1);
 r.textContent=t.toFixed(3)+' 秒　混音 '+fmt(d.RMS_dBFS[j])+' dBFS　低频 '+fmt(d.bass42_110_dBFS[j])+' dBFS'+
 (d.pitch_Hz?'　音高 '+fmt(d.pitch_Hz[Math.round((t-d.pitch_start_s)/d.step_s)])+' Hz':'')
}
function btn(label,v){const b=document.createElement('button');b.textContent=label;b.onclick=()=>{
 [lo,hi]=d.times;if(v!=null){t=v;lo=Math.max(lo,v-1.25);hi=Math.min(hi,v+1.25)}draw()};
 document.getElementById('controls').append(b)}
btn('整个区间');if(d.anchor.anchor_s!=null)btn('画面对照点',d.anchor.anchor_s);
d.hits.forEach(h=>btn(h.at_s.toFixed(3)+'s　+'+h.rise_dB+' dB',h.at_s));
c.onpointermove=c.onpointerdown=e=>{t=lo+clamp((e.clientX-c.getBoundingClientRect().left-18)/(c.clientWidth-36),0,1)*(hi-lo);draw()};
c.onkeydown=e=>{if(['ArrowLeft','ArrowRight'].includes(e.key)){
 e.preventDefault();t=clamp(t+(e.key==='ArrowLeft'?-1:1)*d.step_s,lo,hi);draw()}};
window.onresize=draw;draw();
</script></html>'''
