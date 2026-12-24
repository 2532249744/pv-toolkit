"""Guided spring bones with length preservation and capsule contacts."""
import math, bpy, re
from mathutils import Vector as V,Quaternion as Q
from . import performance as P,core as C

def discover(a):
    groups={}
    for bone in a.pose.bones:
        m=re.fullmatch(r'(?:BHair|Hair)_([^_]+)_(\d+)(\.[LR])?',bone.name)
        if m:groups.setdefault(m[1]+(m[3] or ''),[]).append((int(m[2]),bone.name))
    return {k:[n for _,n in sorted(seq)] for k,seq in groups.items() if len(seq)>=2}

def separate(point,capsules,plane):
    pt=point.copy()
    for a,b,r in capsules:
        v=b-a
        near=a+v*min(1,max(0,(pt-a).dot(v)/max(1e-8,v.length_squared)))
        d=pt-near
        if d.length<r:pt=near+(d.normalized() if d.length>.00001 else V((0,1,0)))*r
    if plane:
        origin,norm=plane
        pt+=norm*max(0,-(pt-origin).dot(norm))
    return pt

def bake(cfg,out=None):
    a,src=P.base()
    if src.get('mk4_kind')=='hair':raise ValueError('请先退回上一层再调发丝，避免重复叠加')
    CHAINS=cfg.get('bone_chains') or discover(a)
    names=cfg.get('chains',list(CHAINS))
    if not names or len(set(names))!=len(names) or set(names)-CHAINS.keys():raise ValueError('未知或重复的发束')
    hz=cfg.get('hz',2.35)
    damp=cfg.get('damping',.62)
    amp=cfg.get('wind',3.4)
    angle=cfg.get('limit_deg',22)
    strength=cfg.get('strength',1)
    gravity=cfg.get('gravity',1.5)
    radius=cfg.get('radius_mm',9)*.001
    if not (.5<=hz<=8 and .05<=damp<=1.5 and 0<=amp<=25 and 0<=angle<=55 and 0<=strength<=1 and 0<=gravity<=12 and 0<=radius<=.05):
        raise ValueError('检查回弹、阻尼、风、重力、角限或碰撞半径')
    theta=math.radians(cfg.get('direction',90))
    direction=V((math.sin(theta),-math.cos(theta),0))
    fs=P.frames(cfg)
    s=bpy.context.scene
    old=s.frame_current
    pb=a.pose.bones
    for key in names:
        chain=CHAINS[key]
        if len(chain)<2 or any(n not in pb for n in chain) or any(pb[n].parent!=pb[pr] for n,pr in zip(chain[1:],chain)):
            raise ValueError('发束拓扑不匹配 '+key)
    for t in cfg.get('gusts',[]):
        if abs(t['gain'])>5 or t['frames'][0]>t['frames'][1]:raise ValueError('阵风参数无效')
    rate=P.fps()
    substeps=max(2,math.ceil(12*hz/rate))
    dt=1/(substeps*rate)
    tracks={}
    state={}
    rows=[]
    max_error=0.
    def h(n):return pb[n].head.copy()
    try:
        for f in fs:
            s.frame_set(f)
            caps=[]
            if cfg.get('collision',True):
                caps=[(h('上半身'),h('首'),.103+radius),(h('腕.L'),h('腕.R'),.081+radius)]
                caps.extend((h('腕'+side),h('ひじ'+side),.069+radius) for side in P.SIDES)
            plane=None
            if cfg.get('backrest'):
                ob=s.objects[cfg['backrest']]
                normal=(ob.matrix_world.to_quaternion()@V((0,-1,0))).normalized()
                plane=(ob.matrix_world@V((0,min(v[1] for v in ob.bound_box),0))+normal*radius,normal)
            t=(f-fs.start)/rate
            gust=1+sum(C.env(g,f)*g['gain'] for g in cfg.get('gusts',[]))
            row=dict(frame=f,chains={})

            for key in sorted(names):
                chain=CHAINS[key]
                point=h(chain[0])
                # Keep long back strands on the posterior side of the shoulders.
                # Distribute clearance over ancestors before the segment meets a capsule.
                axis=(h('腕.L')-h('腕.R')).normalized()
                up=(h('首')-h('上半身')).normalized()
                back=up.cross(axis).normalized()
                center=(h('腕.L')+h('腕.R'))*.5
                shift=0.
                if caps and cfg.get('back_clearance',True):
                    for k,n0 in enumerate(chain[1:],1):
                        v=h(n0)-center
                        band=C.smooth((.18-v.dot(up))/.12)
                        clearance=(.110+radius-v.dot(back))*band
                        shift=max(shift,clearance/max(.3,min(1,k/5)))
                parent=Q()
                max_hit=0.
                contacts=0
                for j,n in enumerate(chain[:-1]):
                    b=pb[n]
                    end=h(chain[j+1])
                    u=(j+1)/(len(chain)-1)
                    guide=end-h(n)
                    omega=math.tau*hz*(1.7-.7*u)
                    pos,vel,last=state.get(n,(end.copy(),V(),end))
                    for k in range(substeps):
                        target=last.lerp(end,(k+1)/substeps)
                        wave=.4+.44*math.sin(3.5*t-1.6*u)+.16*math.sin(7.13*t+end.x*2-u)
                        force=(direction*(amp*wave*gust)+V((0,0,-gravity)))*u**1.6
                        vel=(vel+((target-pos)*omega**2+force)*dt)/(1+2*damp*omega*dt)
                        pos=pos+vel*dt
                    state[n]=pos,vel,end
                    mix=strength*C.env(cfg,f)
                    desired=end.lerp(pos,mix)
                    desired+=back*(shift*min(1,(j+1)/5)*mix)
                    limit=angle*(.62+.38*u)*mix
                    def project(v):
                        delta=guide.rotation_difference(v-point)
                        return P.blend(Q(),delta,1,limit)
                    delta=project(desired)
                    for k in range(6):
                        tip=point+delta@guide
                        pushed=separate(tip,caps,plane)
                        if (pushed-tip).length<1e-6:break
                        if not k:contacts+=1
                        delta=project(pushed)
                    point+=delta@guide
                    max_hit=max(max_hit,(point-separate(point,caps,plane)).length*1000)
                    max_error=max(max_error,abs((delta@guide).length-guide.length)*1000)
                    rot=b.matrix.to_quaternion()
                    v=(b.rotation_quaternion@rot.inverted()@parent.inverted()@delta@rot).normalized()
                    tracks.setdefault(n,[]).append((f,v))
                    parent=delta

                row['chains'][key]=dict(tip_mm=round((point-end).length*1000,4),
                                        contact_nodes=contacts,residual_mm=round(max_hit,4),
                                        tip_m=[round(v,6) for v in point])
            rows.append(row)
    finally:s.frame_set(old)
    items=[v for row in rows for v in row['chains'].values()]
    metrics=dict(fps=rate,substeps=substeps,bones=len(tracks),chains=len(names),
        peak_tip_mm=max(v['tip_mm'] for v in items),max_length_error_mm=max_error,
        peak_proxy_residual_mm=max(v['residual_mm'] for v in items),
        contact_frames=sum(any(v['contact_nodes'] for v in r['chains'].values()) for r in rows))
    dst=P.commit('hair',cfg,tracks,metrics)
    if out:C.dump(out,dict(config=cfg,metrics=metrics,rows=rows,source=dst['mk4_source_hash']))
    return dst
