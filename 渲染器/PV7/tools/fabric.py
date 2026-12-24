"""Small XPBD cloth lattices on the original deform chains. Bake to a separate NLA action."""
import bpy as b
import re,sys,time
from pathlib import Path
import numpy as np
from mathutils import Vector,Quaternion
from math import pi, sin,exp
TRACK='PV7 • 衣料动力学'

def lengths(a):return np.sqrt(np.einsum('ij,ij->i',a,a))

def chain_id(name):
    # Use the native skirt grid. Never include the helper/physics-hammer bones.
    match=re.fullmatch(r'(Dress[AB]?|Coat|Belt[AB]|Sleeve|SleeveBelt)_(\d+)_(\d+)(\.[LR])?',name)
    if match:
        g,row,col,side=match.groups()
        return g+(side or ''),int(row),int(col)
    match=re.fullmatch(r'Sleeve_([A-D])_(\d+)\.(L|R)',name)
    if match:return 'Cuff.'+match[3],int(match[2])-1,ord(match[1])-65
    match=re.fullmatch(r'BackBow_(\d+)\.(L|R)',name)
    if match:return 'Bow.'+match[2],int(match[1]),0

def grid(arm):
    p=arm.pose.bones
    names=[q.name for q in p if chain_id(q.name) is not None and not q.constraints]
    table={n:i for i,n in enumerate(names)}
    parent=np.array([table.get(p[n].parent.name,-1) if p[n].parent else -1 for n in names])
    keys=[chain_id(n) for n in names];lookup={k:i for i,k in enumerate(keys)}
    pts=np.array([tuple(p[n].head) for n in names])
    child={};links=[]
    for i,(g,r,c) in enumerate(keys):
        j=parent[i]
        if j>=0:
            child[j]=i
            links.append((i,j,0.0000008))
            if parent[j]>=0:links.append((i,parent[j],.000069))
        for dr in [0,1,-1]:
            other=lookup.get((g,r+dr,c-1),-1)
            if other>=0 and np.linalg.norm(pts[i]-pts[other])<(.175 if dr==0 else .186):
                links.append((i,other,.000009 if dr==0 else .000115))
    return names,keys,parent,child,links

def sample(s,o,names):
    # Record the rig without any dynamics and sample conventional body capsules.
    p=o.find_armature().pose.bones
    body=['足.L','ひざ.L','足首.L','足.R','ひざ.R','足首.R','腕.L','ひじ.L','手首.L','腕.R','ひじ.R','手首.R','上半身','首']
    points=[];rot=[];joints=[]
    bypass=[m for obj in s.objects for m in obj.modifiers if m.type=='NODES' and m.show_viewport]
    try:
        for m in bypass:m.show_viewport=False
        for f in range(s.frame_start,s.frame_end+1):
            s.frame_set(f)
            points.append([tuple(p[n].head) for n in names])
            rot.append([p[n].matrix.to_quaternion() for n in names])
            joints.append([tuple(p[n].head) for n in body])
    finally:
        for m in bypass:m.show_viewport=True
    return np.array(points),rot,np.array(joints)

def configure(keys,parent,frames):
    sleeve=np.array([g.startswith(('Sleeve','Cuff')) for g,r,c in keys])
    belt=np.array([g.startswith(('Belt','Bow')) for g,r,c in keys])
    side=np.where(frames[0,:,0]>0,1.,-1.)
    # Each hanging panel follows its leg more near the hip than at the free hem.
    depth=np.array([r for g,r,c in keys])
    freedom=np.minimum(1.,depth/np.where(sleeve,4.,9.))
    freedom=np.where(np.array([g.startswith('SleeveBelt') for g,r,c in keys]),1.,freedom)
    mass=np.where(parent<0,0.,.28+.72*freedom)
    stiffness=np.where(sleeve,214.,np.where(belt,84.,121.))+(1-freedom)*360.
    return sleeve,belt,side,freedom,mass,stiffness

def body_project(x,joints,free,sleeve,weight=1.):
    # Resolve closest points against tapered capsules. Differentiate leg,
    # upper body and forearm so tight sleeve roots can stay pinned.
    for j,ra,rb,mask in [(0,.107,.064,~sleeve),(1,.063,.052,~sleeve),
                         (3,.107,.064,~sleeve),(4,.063,.052,~sleeve),
                         (6,.056,.046,sleeve),(7,.047,.036,sleeve),
                         (9,.056,.046,sleeve),(10,.047,.036,sleeve),
                         (12,.149,.14,sleeve)]:
        a=joints[j];v=joints[j+1]-a
        q=x-a
        t=np.clip((q@v)/max(1e-8,v@v),0.,1.)
        q-=v*t[:,None]
        dist=np.maximum(lengths(q),1.e-6)
        gap=(ra+(rb-ra)*t)-dist
        x+=q*(np.maximum(gap,0.)/dist*free*mask*weight)[:,None]
    x[:,2]=np.maximum(x[:,2],.026)

def solve(s,arm,names,keys,parent,links,frames,joints,wind,substeps=4,iterations=6):
    n=len(keys)
    sleeve,belt,side,f,mass,k=configure(keys,parent,frames)
    dt=s.render.fps_base/s.render.fps/substeps
    free=mass>0
    pairs=np.array(links)
    i,j=pairs[:,:2].astype(int).T
    limit=pairs[:,2]/dt**2
    L=lengths(frames[0,i]-frames[0,j])
    total=mass[i]+mass[j]+limit
    degree=np.bincount(np.r_[i,j],minlength=n)
    relax=np.minimum(.89,2.05/np.maximum(degree,1))[:,None]
    p=frames[0].copy()
    v=np.zeros_like(p)
    result=[]
    direction=-1 if s.get('PV7 风向',1)<0 else 1
    # Bind the front panels loosely to the leg line to prevent a swinging leg
    # crossing to the other side of a single-sided sheet during a stride.
    rest=np.array([tuple(arm.data.bones[name].head_local) for name in names])
    rest_j=np.array([tuple(arm.data.bones[name].head_local) for name in ('足.L','ひざ.L','足首.L','足.R','ひざ.R','足首.R')])
    z=rest[:,2]
    strength=(~sleeve)*np.clip((1.32-z)*6,0.,1.)*np.clip((z-.16)*2.4,.19,1.)
    strength*=np.clip((.21-rest[:,1])*5.1,0.,.89)
    old=frames[0];bones=joints[0]
    straps=np.where(sleeve,1.,.68)+belt*.29
    for index in range(-10,len(frames)):
        frame=max(0,index)
        for sub in range(1,substeps+1):
            frac=sub/substeps
            guide=old+(frames[frame]-old)*frac
            body=bones+(joints[frame]-bones)*frac
            target=guide.copy()
            for a,sign in [(0,1),(3,-1)]:
                t=np.clip((1.21-z)/.53,0.,2.)
                seg=np.minimum(t.astype(int),1)
                disp=body[:6]-rest_j
                d=disp[a+seg]+(disp[a+seg+1]-disp[a+seg])*(t-seg)[:,None]
                target[:,:2]+=(rest[:,:2]+d[:,:2]-guide[:,:2])*(strength*(side==sign))[:,None]
            clock=index+frac-1
            wave=sin(clock*.155+.7)
            burst=exp(-((clock-30.)/9.)**2)+.58*exp(-((clock-55)/7.)**2)
            accel=np.zeros_like(p)
            accel[:,2]=-9.81
            accel[:,0]=direction*wind*(1.26*wave-8.8*burst+np.sin(7*z+clock*.178)*2.24)*straps
            accel[:,1]=wind*(1.3+8.2*burst+1.9*np.sin(4.2*rest[:,0]-clock*.165))*straps
            accel[:,2]+=wind*5.5*burst*straps
            last=p.copy()
            p+=v*dt+accel*dt*dt
            p[~free]=guide[~free]
            lam=np.zeros(len(i));feed=np.zeros_like(p)
            compliance=1./(dt**2*k)
            for it in range(iterations):
                dl=-(p-target+compliance[:,None]*feed)/(mass+compliance)[:,None]
                feed+=dl
                p+=dl*mass[:,None]
                diff=p[i]-p[j]
                length=np.maximum(lengths(diff),1e-7)
                step=(L-length-limit*lam)/total
                lam+=step
                corr=diff*(step/length)[:,None]
                accum=np.stack([np.bincount(i,c,minlength=n)-np.bincount(j,c,minlength=n) for c in corr.T],axis=1)
                p+=mass[:,None]*relax*accum
                if it in (iterations//2,iterations-1):body_project(p,body,free,sleeve)
                delta=p-guide
                cap=np.where(sleeve,.052+.142*f,.032+.178*f)
                p=guide+delta*np.minimum(1.,cap/np.maximum(1e-8,lengths(delta)))[:,None]
            v=(p-last)*(exp(-dt*6.8)/dt)
            speed=lengths(v)
            v*=np.minimum(1,4.4/np.maximum(speed,1e-7))[:,None]
        old=frames[frame];bones=joints[frame]
        if index>=0:result.append(p.copy())
    return np.array(result)

def bake(s,o,wind=1.):
    started=time.monotonic()
    arm=o.find_armature()
    if not arm:raise ValueError('Expected a skinned mesh')
    ad=arm.animation_data
    if not ad or not ad.action:raise ValueError('Make the full body action first')
    track=ad.nla_tracks.get(TRACK)
    if ad.use_tweak_mode or not ad.use_nla:raise ValueError('Exit tweak mode and enable NLA')
    # Re-bake from the unmodified body. Blender leaves the last evaluated value
    # on disconnected rotations. Only reset the channels we own.
    old=None; muted=False
    if track:
        if len(track.strips)!=1 or not track.strips[0].action or not track.strips[0].action.get('pv7_cloth_v1'):
            raise ValueError('Unrecognised cloth track')
        old=track.strips[0].action
        muted=track.mute
        track.mute=True
        for name in old['pv7_names'].split('|'):
            arm.pose.bones[name].rotation_quaternion=Quaternion()
        arm.update_tag()
    s.frame_set(s.frame_start)
    names,keys,parent,child,links=grid(arm)
    if len(child)==0 or not links:raise ValueError('No compatible clothing chains')
    frames,rot,joints=sample(s,o,names)
    solved=solve(s,arm,names,keys,parent,links,frames,joints,wind)
    if not np.isfinite(solved).all():raise ArithmeticError('Non-finite proxy simulation')
    dist=np.linalg.norm(solved-frames,axis=2)
    print('CLOTH',arm.name,len(names),len(links),len(child),float(dist.max()),flush=True)
    qdata={i:[] for i in child}
    # Transfer the solved world-space swing to native bone-local quaternion keys.
    # No animated bone translation, no stretch of the source mesh or skeleton.
    for f,(src,res) in enumerate(zip(frames,solved)):
        delta={}
        for a,y in child.items():
            before=Vector(src[y]-src[a]);after=Vector(res[y]-res[a])
            dq=before.rotation_difference(after)
            cap=.68 if keys[a][0].startswith(('Sleeve','Cuff')) else .49
            if dq.angle>cap:dq=Quaternion().slerp(dq,cap/dq.angle)
            delta[a]=dq
        for a in child:
            basis=rot[f][a]
            q=(basis.inverted()@delta.get(parent[a],Quaternion()).inverted()@delta[a]@basis).normalized()
            if q.w<0:q.negate()
            qdata[a].append(tuple(q))
    act=b.data.actions.new(TRACK+' • '+arm.name)
    act['pv7_cloth_v1']=True
    act['pv7_names']='|'.join(names[i] for i in child)
    slot=act.slots.new('OBJECT',arm.name)
    layer=act.layers.new('XPBD')
    strip=layer.strips.new(type='KEYFRAME')
    bag=strip.channelbag(slot,ensure=True)
    times=np.arange(s.frame_start,s.frame_end+1,dtype='f')
    p=arm.pose.bones
    for a,values in qdata.items():
        bone=p[names[a]]
        if bone.rotation_mode!='QUATERNION':raise ValueError(bone.name)
        path=bone.path_from_id('rotation_quaternion')
        for j,channel in enumerate(np.array(values,dtype='f').T):
            curve=bag.fcurves.new(path,index=j)
            points=curve.keyframe_points
            points.add(len(times))
            points.foreach_set('co',np.column_stack((times,channel)).ravel())
            for key in points:key.interpolation='LINEAR'
            curve.update()
    if old:
        ad.nla_tracks.remove(track)
        if not old.users:b.data.actions.remove(old)
        act.name=TRACK+' • '+arm.name
    track=ad.nla_tracks.new();track.name=TRACK
    track.mute=muted
    blend=track.strips.new(TRACK,s.frame_start,act)
    blend.action_slot=slot
    blend.blend_type='REPLACE'
    blend.extrapolation='HOLD'
    ad.use_nla=True
    s.frame_set(s.frame_start)
    s['PV7 布料代理点']=len(names);s['PV7 约束数']=len(links)
    s['PV7 布料骨骼']=len(child);s['PV7 风力']=wind
    s['PV7 采样频率']=int(4*s.render.fps/s.render.fps_base)
    s['PV7 最大代理偏移']=float(dist.max())
    print('BAKE',time.monotonic()-started,'sec',flush=True)
    return names,frames,joints
