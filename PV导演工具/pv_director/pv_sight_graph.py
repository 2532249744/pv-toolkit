"""Self-contained synchronized frame plots for local review reports."""
import json
import math


def _number(value):
    if type(value) in (float,int) and math.isfinite(value) and value>=0:
        return round(value,6)


def _turn(a,b,fps):
    p,q = [(r.get("camera") or {}).get("forward") for r in (a,b)]
    if not p or not q or len(p)!=3 or len(q)!=3:
        return None
    if any(type(v) not in (float,int) or not math.isfinite(v) for v in (*p,*q)):
        return None
    scale=math.hypot(*p)*math.hypot(*q)
    if scale>1e-8:
        cosine=sum(i*j for i,j in zip(p,q))/scale
        return _number(math.degrees(math.acos(max(-1.,min(1.,cosine))))*fps)


def _speed(info):
    if info and info.get("confidence") in ("high","medium"):
        return _number(info.get("speed"))


def _series(data):
    rows=data["rows"]
    first,last=rows[0]["frame"],rows[-1]["frame"]
    cuts=set(data.get("cuts",[]))
    marks=set(data.get("marks",[]))
    values=[]
    prev=None
    for row in rows:
        f=row["frame"]
        motion=row.get("motion") or {}
        if motion.get("cut"):
            cuts.add(f)
        sample=[None]*5
        if (prev and f==prev["frame"]+1 and not motion.get("sparse")
                and f not in cuts and f not in marks):
            face=row.get("face") or {}
            bg=motion.get("background") or {}
            sample=[_number(face.get("eye_change")),_number(face.get("mouth_change")),
                    _speed(motion.get("subject")),_turn(prev,row,data["fps"]),
                    _speed(bg) if bg.get("source")=="outside_subject" else None]
        values.append(sample)
        prev=row
    # Never substitute background flow into a gap in angular velocity.
    turns=any(v[3] is not None for v in values)
    background=not turns and any(v[4] is not None for v in values)
    points=[v[:3]+[v[4 if background else 3]] for v in values]
    return dict(first=first,last=last,step=int(data.get("step",1)),points=points,
                cuts=sorted(f for f in cuts if first<f<=last),bg=background,
                picks=sorted(int(f) for f in data.get("images",[]) if first<=int(f)<=last))


def html(data):
    """All embedded JS values are numeric arrays, booleans or null."""
    if not data.get("rows"):
        return ""
    info=_series(data)
    return _BLOCK.replace("__SGDATA__",json.dumps(info,allow_nan=False,separators=(",",":")).replace("<",r"\u003c"))


_BLOCK=r"""
<div class="sgChart">
<style>
.sgChart{--sgA:#75e4d0;--sgB:#f2c17e;container-type:inline-size;margin:9px 0;padding:7px 10px 6px;background:#0b141c;border:1px solid #283c46;border-radius:10px;color:#bed0db;font:12px/1.35 'Microsoft YaHei',sans-serif;font-variant-numeric:tabular-nums}
.sgTop,.sgFoot{display:flex;align-items:center;justify-content:space-between;gap:5px;white-space:nowrap}
.sgTop{height:20px}.sgTop strong{font-weight:600;color:#e9f4f6;letter-spacing:.03em}
.sgTag{color:var(--sgB)}.sgFoot{color:#99adbc;font-size:11px;height:18px}
.sgGrid{display:grid;grid-template-columns:54px minmax(0,1fr) 67px;align-items:center;margin:3px 0}
.sgTrack,.sgValues{display:grid;grid-auto-rows:25px;align-items:center;white-space:nowrap}
.sgTrack span,.sgValues span{color:var(--sgA)}.sgTrack span:nth-child(even),.sgValues span:nth-child(even){color:var(--sgB)}
.sgValues{text-align:right;font-size:11px}.sgCanvas{height:100px;position:relative;cursor:crosshair;touch-action:pan-y}
.sgCanvas:focus-visible{outline:1px solid var(--sgA);outline-offset:2px}
.sgCanvas svg{display:block;height:100%;width:100%;overflow:hidden}
.sgPin,.sgHover{position:absolute;top:0;height:100%;left:0;width:1px;background:#fff;pointer-events:none}
.sgPin:before{position:absolute;content:"";left:-3px;top:-1px;border:4px solid transparent;border-top-color:white}
.sgHover{background:#c2e2ec8c}.sgMouse{color:#dfe8f3}
@container(max-width:380px){.sgGrid{grid-template-columns:50px minmax(0,1fr) 60px}.sgChart .sgTop,.sgTrack{font-size:11px}.sgHint{display:none}}
</style>
<div class="sgTop"><strong>表演与运镜</strong><span class="sgHint">各行独立量程 · 空白处无可靠读数</span><span class="sgTag"></span></div>
<div class="sgGrid">
<div class="sgTrack"><span title="眼区对齐后相邻帧的像素变化，已扣除整体明暗偏差">眼区变化</span><span title="唇区对齐后相邻帧的像素变化，包含唇形与遮挡变化">唇区变化</span><span title="人物框内特征点的位移速度，单位为画幅对角线百分比每秒">人物框内</span><span class="sgCamera" title="工程相机视轴方向的帧间夹角乘以帧率，不含平移和变焦">视轴转速</span></div>
<div class="sgCanvas" role="slider" tabindex="0" aria-label="表演时间轴，左右键跳转到选帧">
<svg viewBox="0 0 720 100" preserveAspectRatio="none" aria-hidden="true"></svg>
<div class="sgPin"></div><div class="sgHover" hidden></div>
</div>
<div class="sgValues"><span>—</span><span>—</span><span>—</span><span>—</span></div>
</div>
<div class="sgFoot"><span class="sgLeft"></span><span class="sgNote">点击曲线跳到最近选帧</span><span class="sgRight"></span></div>
<script>
(()=>{
 const root=document.currentScript.parentElement,q=name=>root.querySelector(name);
 const {first,last,step,points,cuts,picks,bg}=__SGDATA__;
 const svg=q("svg"),box=q(".sgCanvas"),vals=root.querySelectorAll(".sgValues span");
 const width=Math.max(1,last-first),pct=f=>100*(f-first)/width+"%";
 const nearest=f=>picks.reduce((r,v)=>Math.abs(v-f)<Math.abs(r-f)?v:r,picks[0]);
 const tag=q(".sgTag"),pin=q(".sgPin"),hover=q(".sgHover");
 let current=picks[0]??first;
 if(bg){q(".sgCamera").textContent="背景位移";q(".sgCamera").title="人物框外可靠背景光流的速度，单位为画幅对角线百分比每秒，无法据此推断视轴角速度"}
 q(".sgLeft").textContent="F"+first;q(".sgRight").textContent="F"+last;
 q(".sgNote").textContent=step>1?"请逐帧复盘以查看变化":first===last?"单帧无连续变化":(cuts.length?"虚线为候选切点 · ":"")+"点击跳至选帧";
 const path=(d,color,sw=1,dash=null)=>{
   if(!d)return;
   const p=document.createElementNS("http://www.w3.org/2000/svg","path");
   p.setAttribute("d",d);p.setAttribute("stroke",color);p.setAttribute("fill","none");
   p.setAttribute("stroke-width",sw);p.setAttribute("vector-effect","non-scaling-stroke");
   p.setAttribute("stroke-linejoin","round");p.setAttribute("stroke-linecap","round");
   if(dash)p.setAttribute("stroke-dasharray",dash);svg.append(p);
 };
 for(let i=0;i<4;i++){
   const base=22+25*i;
   path("M0 "+base+"H720","#243740");
   let max=0;
   for(const v of points)if(v[i]!=null)max=Math.max(max,v[i]);
   let d="",open=false;
   points.forEach((v,j)=>{
     if(v[i]==null){open=false;return}
     const x=(720*j*step/width).toFixed(2),y=(base-18*v[i]/(max||1)).toFixed(2);
     d+=(open?"L":"M")+x+" "+y;
     if(!open)d+="h0.02";open=true;
   });
   path(d,i%2?"#f2c17e":"#75e4d0",1.35);
 }
 path(cuts.map(f=>"M"+(720*(f-first)/width).toFixed(2)+" 0V100").join(""),"#c5d3de88",1,"2 4");
 const paint=f=>{
   const v=points[Math.round((f-first)/step)]||[];
   tag.textContent="F"+f;
   vals.forEach((node,i)=>{
     let n=v[i],degrees=i===3&&!bg;
     if(n==null){node.textContent="—";return}
     if(!degrees)n*=100;
     node.textContent=n.toFixed(n>=100?0:n>=10?1:2)+(degrees?"°/s":i<2?"%":"%/s");
   });
 };
 const select=f=>{
   if(!Number.isFinite(f))return;
   current=Math.max(first,Math.min(last,Math.round(f)));
   pin.style.left=pct(current);hover.hidden=true;paint(current);
   box.setAttribute("aria-valuenow",current);
 };
 const at=e=>{
   const r=box.getBoundingClientRect();
   return first+step*Math.round((last-first)/step*Math.max(0,Math.min(1,(e.clientX-r.left)/Math.max(1,r.width))));
 };
 const jump=f=>{
   if(!picks.length)return;
   const target=nearest(f);select(target);
   document.dispatchEvent(new CustomEvent("pvjump",{detail:target}));
 };
 box.setAttribute("aria-valuemin",first);box.setAttribute("aria-valuemax",last);
 box.addEventListener("pointermove",e=>{const f=at(e);hover.hidden=false;hover.style.left=pct(f);paint(f)});
 box.addEventListener("pointerleave",()=>select(current));
 box.addEventListener("click",e=>jump(at(e)));
 box.addEventListener("keydown",e=>{
   if(!picks.length||!["ArrowLeft","ArrowRight","Home","End"].includes(e.key))return;
   e.preventDefault();e.stopPropagation();
   let i=picks.indexOf(nearest(current));
   i=e.key==="Home"?0:e.key==="End"?picks.length-1:i+(e.key==="ArrowRight"?1:-1);
   jump(picks[Math.min(picks.length-1,Math.max(0,i))]);
 });
 document.addEventListener("pvframe",e=>select(Number(e.detail)));
 select(current);
})();
</script>
</div>
"""
