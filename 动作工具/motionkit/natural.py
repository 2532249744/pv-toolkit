"""Frame-level numerical review of evaluated animation, including FK and IK."""
import bpy, math
import numpy as np
from pathlib import Path
from mathutils import Vector
from . import core as C
from .performance import fps,frames,SIDES

DEFAULTS=dict(jitter_mm=1.5,slip_mm=9,slide_mm_s=105,near_mm=13,ground_mm=0,
              knee_deg=157,elbow_deg=155,wrist_deg=84,neck_deg=72,spin_deg_s=600,
              finger_deg_s=920,contact_ms=125)

def runs(mask):
    edges=np.flatnonzero(np.diff(np.r_[False,mask,False].astype(int)))
    return list(zip(edges[::2],edges[1::2]))

def angle(u,v):
    n=np.linalg.norm(u,axis=1)*np.linalg.norm(v,axis=1)
    if np.min(n)<1e-6:raise ValueError('退化关节')
    return np.rad2deg(np.arccos(np.clip((u*v).sum(1)/n,-1,1)))

def sample(interval):
    a=C.rig()
    s=bpy.context.scene
    scale=s.unit_settings.scale_length*1000
    xyz={}
    rot={}
    names=['腰','頭','首','上半身2']+[n+t for t in SIDES for n in ('足D','ひざD','足首D','腕','ひじ','手首','中指１')]
    fingers=[n.name for n in a.pose.bones if '指' in n.name and n.name[-3] in '０１２３４５' and n.name.endswith(SIDES)]
    old,sub=s.frame_current,s.frame_subframe
    try:
        for f in frames({'frames':interval}):
            s.frame_set(f)
            ob=a.evaluated_get(bpy.context.evaluated_depsgraph_get())
            pb=ob.pose.bones
            for n in dict.fromkeys(names+fingers):
                bone=pb[n]
                mat=bone.matrix
                if n in names:xyz.setdefault(n,[]).append(tuple(ob.matrix_world@mat.translation*scale))
                parent=bone.parent
                q=(parent.matrix.to_quaternion().inverted()@mat.to_quaternion()) if parent else mat.to_quaternion()
                rot.setdefault(n,[]).append(tuple(q))
            for t in SIDES:
                ankle=pb['足首D'+t]
                rest=ankle.bone
                m=ob.matrix_world@ankle.matrix@rest.matrix_local.inverted()
                for part,dy in [('heel',.018),('toe',-.161)]:
                    v=rest.head_local.copy()
                    v.y+=dy
                    v.z=0
                    xyz.setdefault(part+t,[]).append(tuple(m@v*scale))
    finally:s.frame_set(old,subframe=sub)
    return {k:np.asarray(v) for k,v in xyz.items()},{k:np.asarray(v) for k,v in rot.items()}

def analyze(x,q,interval,rate,limits=None,plants=None):
    lo,hi=interval
    ts=np.arange(lo,hi+1)
    cfg=dict(DEFAULTS,**(limits or {}))
    if cfg.keys()!=DEFAULTS.keys() or any(not math.isfinite(v) or (k!='ground_mm' and v<0) for k,v in cfg.items()):raise ValueError('检查诊断阈值')
    if len(ts)<5:raise ValueError('自然度诊断至少需要连续 5 帧')
    events=[]
    metrics={}
    contacts=[]
    def track(kind,part,v,unit,limit,valid=None):
        if not np.isfinite(v).all():raise ValueError('非有限数 '+part)
        active=np.ones(len(ts),dtype=bool) if valid is None else valid
        peak=int(np.argmax(np.where(active,v,-np.inf)))
        metrics[kind+'/'+part]=dict(peak=round(float(v[peak]),5) if active.any() else None,frame=lo+peak if active.any() else None,unit=unit,limit=limit)
        for l,r in runs((v>limit)&active):
            k=int(l+np.argmax(v[l:r]))
            events.append(dict(kind=kind,part=part,start=int(lo+l),end=int(lo+r-1),frame=lo+k,peak=round(float(v[k]),5),unit=unit,limit=limit))
    for n,v in x.items():
        # Symmetric fourth-difference high-pass response, unity at Nyquist.
        if n.startswith(('heel','toe')):continue
        jitter=np.pad(np.linalg.norm(np.diff(v,n=4,axis=0),axis=1)/16,(2,2))
        track('jitter',n,jitter,'mm',cfg['jitter_mm'])
    for n,qs in q.items():
        qs=qs/np.linalg.norm(qs,axis=1)[:,None]
        spin=np.r_[0,2*np.degrees(np.arccos(np.clip(abs((qs[1:]*qs[:-1]).sum(1)),0,1)))*rate]
        track('spin',n,spin,'deg/s',cfg['finger_deg_s' if '指' in n else 'spin_deg_s'])
    def bend(name,i,j,k,part):
        track('bend',part,angle(x[j]-x[i],x[k]-x[j]),'deg',cfg[name+'_deg'])
    bend('neck','上半身2','首','頭','首')
    for t in SIDES:
        for name,i,j,k in [('elbow','腕','ひじ','手首'),('wrist','ひじ','手首','中指１'),('knee','足D','ひざD','足首D')]:
            bend(name,i+t,j+t,k+t,j+t)
        for part in ['heel'+t,'toe'+t]:
            v=x[part]
            z=v[:,2]-cfg['ground_mm']
            mask=abs(z)<=cfg['near_mm']
            manual=(plants or {}).get(t[-1])
            if manual is not None:
                mask=np.zeros(len(ts),dtype=bool)
                for l,r in manual:
                    if r<l:raise ValueError('支撑区间反向')
                    mask|=(ts>=l)&(ts<=r)
            drift=np.zeros(len(ts))
            speed=drift.copy()
            valid=np.zeros(len(ts),dtype=bool)
            for l,r in runs(mask):
                if manual is None and r-l<max(2,round(cfg['contact_ms']*rate/1000)):continue
                d=v[l:r,:2]
                drift[l:r]=np.linalg.norm(d-d[0],axis=1)
                speed[l+1:r]=np.linalg.norm(np.diff(d,axis=0),axis=1)*rate
                valid[l:r]=True
                contacts.append(dict(part=part,start=int(lo+l),end=int(lo+r-1),manual=manual is not None,
                    max_drift_mm=round(float(drift[l:r].max()),5),height_mm=[round(float(z[l:r].min()),4),round(float(z[l:r].max()),4)]))
            track('slip',part,drift,'mm',cfg['slip_mm'],valid)
            track('slide',part,speed,'mm/s',cfg['slide_mm_s'],valid)
            track('ground',part,abs(z) if manual is not None else -z,'mm',cfg['near_mm'],valid if manual is not None else None)
    events.sort(key=lambda e:(e['frame'],e['kind'],e['part']))
    counts={k:len({f for e in events if e['kind']==k for f in range(e['start'],e['end']+1)}) for k in ('jitter','slip','slide','ground','bend','spin')}
    return dict(frames=list(interval),fps=rate,limits=cfg,affected_frames=counts,events=events,contacts=contacts,metrics=metrics)

def scan(interval,out=None,limits=None,plants=None):
    a=C.rig()
    data=analyze(*sample(interval),interval,fps(),limits,plants)
    act=a.animation_data and a.animation_data.action
    data.update(version=C.VERSION,action=act.name if act else None,hash=C.fingerprint(act) if act and act.slots and act.layers else None)
    if out:C.dump(Path(out)/'natural.json',data)
    return data
