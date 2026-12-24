"""MMD FK performance transfer. Coordinates in metres, Z up, forward -Y."""
import bpy, json, math
import numpy as np
from pathlib import Path
from mathutils import Vector as V, Quaternion as Q, Matrix
from . import core as C
def limit_limb(o,pole,goal,l,r):
    v=goal-o
    if v.length<1e-6:raise ValueError("目标与肩重合")
    u=v.normalized();d=max(abs(l-r)+.00005,min(v.length,l+r-.00005))
    off=(l*l+d*d-r*r)/(2*d);ray=pole-u*pole.dot(u)
    if ray.length<1e-7:ray=u.orthogonal()
    return o+u*off+ray.normalized()*math.sqrt(max(0,l*l-off*off)),o+u*d


SIDES=('.L','.R')
def fps():
    r=bpy.context.scene.render
    return r.fps/r.fps_base

def frames(cfg):
    lo,hi=cfg['frames']
    if type(lo)!=int or type(hi)!=int or not 0<=hi-lo<10000:raise ValueError('帧区间无效')
    return range(lo,hi+1)

def base():
    a=C.rig()
    ad=a.animation_data
    if not ad or not ad.action or ad.nla_tracks or len(ad.action.slots)!=1 or not C.bag_for(ad.action,ad.action.slots[0]):
        raise ValueError('需要单层、单槽动作，请先激活 FK 动作')
    if abs(bpy.context.scene.unit_settings.scale_length-1)>1e-5 or not a.matrix_world.is_identity:
        raise ValueError('烘焙需要米制、世界原点、未缩放的骨架')
    return a,ad.action

def previous():
    a,act=base()
    src=bpy.data.actions.get(act.get('mk4_parent',''))
    if not src:raise ValueError('没有上一级动作，或已改名')
    rest=json.loads(act['mk4_rest'])
    a.animation_data.action=src
    for key,v in rest.items():
        n,prop=key.split('|')
        setattr(a.pose.bones[n],prop,v)
    s=bpy.context.scene
    s.frame_set(s.frame_current)
    return src

def commit(kind,cfg,tracks,metrics):
    a,src=base()
    s=bpy.context.scene
    if not tracks: raise ValueError('没有可烘焙的通道')
    dst=src.copy()
    try:
        bag=C.bag_for(dst,dst.slots[0])
        rest={}
        for n,series in tracks.items():
            bone=a.pose.bones[n]
            prop='rotation_quaternion' if len(series[0][1])==4 else 'location'
            path=bone.path_from_id(prop)
            if bone.rotation_mode!='QUATERNION' or any(not c.mute and c.influence for c in bone.constraints) or any(c.data_path==path for c in a.animation_data.drivers):
                raise ValueError('需要无活动约束的四元数 FK 通道 '+n)
            rest[n+'|'+prop]=list(getattr(bone,prop))
            vals=np.array([tuple(v) for f,v in series])
            ts=np.array([f for f,v in series])
            # New channels may otherwise extrapolate the first/last pose indefinitely.
            if not any(bag.fcurves.find(path,index=i) for i in range(vals.shape[1])):
                default=np.asarray(rest[n+'|'+prop])
                if ts[0]>s.frame_start:
                    ts=np.r_[ts[0]-1,ts]
                    vals=np.vstack((default,vals))
                if ts[-1]<s.frame_end:
                    ts=np.r_[ts,ts[-1]+1]
                    vals=np.vstack((vals,default))
            if not np.isfinite(vals).all():raise ValueError('非有限数 '+n)
            if prop=='rotation_quaternion':
                for i in range(1,len(vals)):
                    if vals[i].dot(vals[i-1])<0:vals[i]*=-1
            for i,col in enumerate(vals.T):
                c=bag.fcurves.find(path,index=i)
                if c and (c.modifiers or c.mute or c.lock):raise ValueError('通道已锁定、静音或有修改器 '+n)
                if not c:c=bag.fcurves.new(path,index=i)
                pts=c.keyframe_points
                if pts and ts[0]<=pts[0].co.x and ts[-1]>=pts[-1].co.x:pts.clear()
                else:
                    for j in reversed(range(len(pts))):
                        if ts[0]<=pts[j].co.x<=ts[-1]:pts.remove(pts[j],fast=True)
                if not pts:
                    pts.add(len(col))
                    pts.foreach_set('co',np.column_stack([ts,col]).astype('f').ravel())
                    pts.foreach_set('interpolation',np.full(len(col),bpy.types.Keyframe.bl_rna.properties['interpolation'].enum_items['LINEAR'].value,dtype='i'))
                else:
                    c.update()
                    for t,x in zip(ts,col):pts.insert(float(t),float(x),options={'FAST'}).interpolation='LINEAR'
                c.update()
        dst.name='MK4 | '+kind+' '+C.digest(cfg)[:8]
        dst['mk4_kind']=kind
        dst['mk4_parent']=src.name
        dst['mk4_rest']=C.canonical(rest)
        dst['mk4_config']=C.canonical(cfg)
        dst['mk4_metrics']=C.canonical(metrics)
        dst['mk4_source_hash']=C.fingerprint(src)
        src.use_fake_user=dst.use_fake_user=True
        a.animation_data.action=dst
        s.frame_set(s.frame_current)
        return dst
    except Exception:
        a.animation_data.action=src
        bpy.data.actions.remove(dst)
        raise

def basis(x,z):
    z=z.normalized()
    y=z.cross(x).normalized()
    if y.length<.1:raise ValueError('退化的手掌或躯干坐标')
    return Matrix((y.cross(z),y,z)).transposed().to_quaternion()

def blend(x,y,w,cap=180):
    angle=2*math.acos(min(1,abs(x.dot(y))))
    return x.slerp(y,min(w,math.radians(cap)/max(1e-7,angle)))

def source_samples(path,cfg):
    with np.load(path,allow_pickle=False) as data:
        pos=data['xyz'].astype(float)
        rot=data['quat'].astype(float)
        names=data['names'].tolist()
        rate=float(data['fps'])
        sha=str(data['sha256'])
    if not 1<=rate<=240 or pos.shape!=(len(pos),62,3) or rot.shape!=(len(pos),62,4) or names[15]!='Head' or names[22]!='LeftHandIndex1' or names[-1]!='RightHandThumb3_end':
        raise ValueError('请用 read_flow.py 转换含手部的 FlowHMR FBX')
    if not np.isfinite(pos).all() or not np.isfinite(rot).all() or np.min(np.linalg.norm(rot,axis=2))<.9:raise ValueError('动捕数据无效')
    ts=np.arange(len(frames(cfg)))*rate/fps()+cfg.get('start_index',0)
    if ts[0]<0 or ts[-1]>len(pos)-1+1e-5:raise ValueError('源区间越界，检查零基起点和场景帧率')
    sigma=cfg.get('smooth_ms',45)*rate/1000
    if not 0<=sigma<=rate*.5:raise ValueError('平滑范围为 0–500 毫秒')
    yaw=Q((0,0,1),math.radians(cfg.get('yaw',0)))
    pos=pos@np.array(yaw.to_matrix()).T
    result=[]
    for t in ts:
        r=max(1,math.ceil(3*sigma))
        ix=np.arange(max(0,int(t)-r),min(len(pos),int(t)+r+2))
        w=np.exp(-.5*((ix-t)/sigma)**2) if sigma>.1 else np.maximum(0,1-abs(ix-t))
        w/=sum(w)
        qq=rot[ix,15]
        q=Q(w@(qq*np.where(qq@qq[len(ix)//2]<0,-1,1)[:,None])).normalized()
        result.append((list(map(V,np.einsum('i,ijk->jk',w,pos[ix]))),yaw@q))
    return result,dict(source_fps=rate,source_count=len(pos),source_sha256=sha,source_range=[float(ts[0]),float(ts[-1])],scene_fps=fps())

def transfer(path,cfg):
    a,act=base()
    s=bpy.context.scene
    old=s.frame_current
    pb=a.pose.bones
    samples,meta=source_samples(path,cfg)
    weights=dict(root=0,chest=.46,head=.48,arms=.24,legs=0,palm=.24,fingers=.68,feet=0)
    if set(cfg.get('weights',{}))-weights.keys():raise ValueError('未知部位权重')
    weights.update(cfg.get('weights',{}))
    if not all(0<=v<=1 for v in weights.values()):raise ValueError('权重范围 0–1')
    fs=frames(cfg)
    for pin in cfg.get('pins',[]):
        if pin['part'] not in ['ankle.L','ankle.R','wrist.L','wrist.R'] or not fs.start<=pin['frames'][0]<=pin['frames'][1]<fs.stop:raise ValueError('锁定范围或部位错误')
    lower=any(weights[k] for k in ('legs','feet','root')) or any(t['part'].startswith('ankle') for t in cfg.get('pins',[])) or cfg.get('root_smooth_ms',0)
    if lower and any(not c.mute and c.influence for t in SIDES for n in ('ひざ','足首','足D','ひざD','足首D') for c in pb[n+t].constraints):
        raise ValueError('当前为 IK 坐姿。保留腿请关闭腿、脚、根、根平滑和踝锁定，或使用独立 FK 副本')
    def rest(n):return pb[n].bone.head_local
    def original(n):return pb[n].matrix.to_quaternion()@pb[n].bone.matrix_local.to_quaternion().inverted()
    def pin_weight(part,f):return max([C.env(t,f) for t in cfg.get('pins',[]) if t['part']==part]+[0])
    tracks={}
    residual={}
    def put(n,q,parent=Q()):
        r=pb[n].bone.matrix_local.to_quaternion()
        v=(r.inverted()@parent.inverted()@q@r).normalized()
        tracks.setdefault(n,[]).append((f,v))
    def mix(n,q,w,cap=180):return blend(original(n),q,w,cap)
    def limb(x,y,z,goal,pole,n1,n2):
        e,end=limit_limb(x,pole,goal,(rest(n2)-rest(n1)).length,(z-y).length)
        up=original(n1)
        up=(up@(rest(n2)-rest(n1))).rotation_difference(e-x)@up
        low=(z-y).rotation_difference(end-e)@original(n2)
        residual[n2]=max(residual.get(n2,0),(end-goal).length*1000)
        return up,low
    # Filter the existing root trajectory too. A clean mocap layer alone cannot
    # remove quantisation in a previously baked root.
    smooth=cfg.get('root_smooth_ms',0)*fps()/1000
    if not 0<=smooth<=fps()/2:raise ValueError('根平滑范围 0–500 毫秒')
    offset={}
    anchors={}
    def pin_point(part,f,fallback):
        for i,t in enumerate(cfg.get('pins',[])):
            if t['part']==part and i in anchors and C.env(t,f)>0:return anchors[i]
        return fallback
    try:
        for i,t in enumerate(cfg.get('pins',[])):
            if 'anchor' in t:
                s.frame_set(t['anchor'])
                anchors[i]=pb[('足首D' if t['part'].startswith('ankle') else '手首')+t['part'][-2:]].head.copy()
        if smooth>.1:
            curves=C.bag_for(act,act.slots[0]).fcurves
            root=pb['全ての親']
            paths=[curves.find(root.path_from_id('location'),index=i) for i in range(3)]
            arr=np.asarray([[c.evaluate(f) if c else root.location[i] for i,c in enumerate(paths)] for f in fs])
            radius=math.ceil(3*smooth)
            weights0=np.exp(-.5*(np.arange(-radius,radius+1)/smooth)**2)
            padded=np.pad(arr,((radius,radius),(0,0)),mode='edge')
            for i,f in enumerate(fs):
                target=weights0@padded[i:i+2*radius+1]/weights0.sum()
                offset[f]=root.bone.matrix_local.to_quaternion()@V(target-arr[i])
        for f,(j,head) in zip(fs,samples):
            s.frame_set(f)
            w={k:v*C.env(cfg,f) for k,v in weights.items()}
            hip=(j[1]+j[2])*.5
            torso=basis(j[16]-j[17],j[12]-hip)
            ch=mix('上半身2',torso,w['chest'],18)
            mid=mix('上半身',Q().slerp(torso,.5),w['chest'],10)
            head=Q((1,0,0),math.radians(cfg.get('head_pitch',0)))@Q((0,0,1),math.radians(cfg.get('head_yaw',0)))@head
            hd=mix('頭',head,w['head'],cfg.get('head_limit',38))
            neck=mix('首',ch.slerp(hd,.62),min(1,w['head']+w['chest']))
            put('上半身',mid,original('上半身')@pb['上半身'].bone.matrix_local.to_quaternion()@pb['上半身'].rotation_quaternion.inverted()@pb['上半身'].bone.matrix_local.to_quaternion().inverted())
            put('上半身2',ch,mid@original('上半身').inverted()@original('上半身1'))
            put('首',neck,ch)
            put('頭',hd,neck)
            root=pb['全ての親']
            if f==fs.start:
                origin=j[0]
                root0=root.head.copy()
                length=(j[1]-j[4]).length+(j[4]-j[7]).length
                scale=((rest('足.L')-rest('ひざ.L')).length+(rest('ひざ.L')-rest('足首.L')).length)/length
                meta['scale']=scale
            diff=(root0+(j[0]-origin)*scale-root.head)*w['root']+offset.get(f,V())*C.env(cfg,f)
            if lower:tracks.setdefault(root.name,[]).append((f,root.location+root.bone.matrix_local.to_quaternion().inverted()@diff))
            for h,side in enumerate(SIDES):
                def B(n):return pb[n+side].head
                def R(n):return rest(n+side)
                if lower:
                    lock=pin_weight('ankle'+side,f)
                    x,y,z=map(B,['足D','ひざD','足首D'])
                    joint=x+diff
                    goal=(z+diff).lerp(joint+(j[7+h]-j[1+h])*scale,w['legs']).lerp(pin_point('ankle'+side,f,z),lock)
                    pole=(y-x).lerp((j[4+h]-j[1+h])*scale,w['legs']*(1-lock))
                    up,low=limb(joint,y,z,goal,pole,'足D'+side,'ひざD'+side)
                    foot=mix('足首D'+side,(R('つま先')-R('足首')).rotation_difference(j[10+h]-j[7+h]),w['feet']*(1-lock),16)
                    for suffix in ('','D'):
                        put('足'+suffix+side,up,original('腰キャンセル'+side))
                        put('ひざ'+suffix+side,low,up)
                        put('足首'+suffix+side,foot,low)
                x,y,z=map(B,['腕','ひじ','手首'])
                hold=pin_weight('wrist'+side,f)
                new_ch=ch@original('上半身2').inverted()
                joint=pb['上半身'].head+diff+mid@original('上半身').inverted()@(pb['上半身2'].head-pb['上半身'].head)+new_ch@(x-pb['上半身2'].head)
                ratio=((y-x).length+(z-y).length)/((j[18+h]-j[16+h]).length+(j[20+h]-j[18+h]).length)
                goal=(z+diff).lerp(joint+(j[20+h]-j[16+h])*ratio,w['arms']).lerp(pin_point('wrist'+side,f,z),hold)
                goal.x+=(1-2*h)*cfg.get('wrist_spread_mm',0)*.001*C.env(cfg.get('spread',cfg),f)*(1-hold)
                pole=(y-x).lerp((j[18+h]-j[16+h])*ratio,w['arms']*(1-hold*.8))
                arm,fore=limb(joint,y,z,goal,pole,'腕'+side,'ひじ'+side)
                put('腕'+side,arm,new_ch@original('肩C'+side))
                put('ひじ'+side,fore,arm@original('腕'+side).inverted()@original('腕捩'+side))
                u=22+h*15
                palm=basis(j[u]-j[u+6],j[u+3]-j[20+h])
                neutral=basis(R('人指１')-R('小指１'),R('中指１')-R('手首'))
                hand=mix('手首'+side,palm@neutral.inverted(),w['palm']*(1-hold),32)
                put('手首'+side,hand,fore@original('ひじ'+side).inverted()@original('手捩'+side))
                for d,name in enumerate('人中小薬親'):
                    names=[name+'指'+k for k in ('０１２' if d==4 else '１２３')]+[(name+'指４' if d in (2,3) else name+'指先')]
                    parent=hand
                    for l,n in enumerate(names[:3]):
                        ix=u+3*d+l
                        direct=j[ix+1 if l<2 else 52+5*h+d]-j[ix]
                        v=R(names[l+1])-R(n)
                        delta=v.rotation_difference(neutral@palm.inverted()@direct)
                        original_delta=original('手首'+side).inverted()@original(n+side)
                        rot=hand@blend(original_delta,delta,w['fingers']*(1-.62*hold),[32,55,72][l])
                        put(n+side,rot,parent)
                        parent=rot
    finally:s.frame_set(old)
    meta.update(max_unreachable_mm=residual,weights=weights,channels=len(tracks))
    return commit('flow',cfg,tracks,meta)
