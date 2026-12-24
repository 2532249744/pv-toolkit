"""Deterministic pose deltas for the active armature. Blender 5.3, no external dependencies."""
import bpy, json, math, hashlib, functools, copy, re
from mathutils import Vector, Quaternion
from pathlib import Path
from math import sin,cos,pi,radians
VERSION="0.5.0"
def canonical(d):return json.dumps(d,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(',',':'))
def digest(d):return hashlib.sha256(canonical(d).encode()).hexdigest()
def dump(path,d):
    p=Path(path);p.parent.mkdir(exist_ok=True,parents=True)
    p.write_text(json.dumps(d,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf8")
def smooth(v):
    t=min(1,max(0,v));return t*t*(3-2*t)
def env(layer,f):
    a,b=layer['frames'];n=layer.get('fade',0)
    if not a<=f<=b:return 0
    if a==b:return 1
    if 'fade_in' in layer or 'fade_out' in layer:
        u=layer.get('fade_in',n);v=layer.get('fade_out',n)
        return (smooth((f-a)/u) if u else 1)*(smooth((b-f)/v) if v else 1)
    if n<=0:return 1
    return smooth(min(f-a,b-f)/min(n,(b-a)/2))
def bag_for(act,slot):
    if not act.layers:return None
    if len(act.layers)!=1 or len(act.layers[0].strips)!=1:raise ValueError('请使用单层源动作')
    return act.layers[0].strips[0].channelbag(slot)
def fingerprint(act):
    bag=bag_for(act,act.slots[0]);h=hashlib.sha256()
    import struct
    for c in sorted(bag.fcurves,key=lambda k:(k.data_path,k.array_index)):
        h.update((c.data_path+str(c.array_index)).encode())
        for k in c.keyframe_points:h.update(struct.pack('<ff',*k.co))
    return h.hexdigest()
REGIONS=('front','front_left','left','back_left','back','back_right','right','front_right')

def rig():
    a=bpy.context.view_layer.objects.active
    if a and a.type=='MESH':a=a.find_armature()
    if not a or a.type!='ARMATURE':raise ValueError('请选中骨架或绑定网格')
    return a

def mesh(a):
    ob=bpy.context.view_layer.objects.active
    if ob and ob.type=='MESH' and ob.find_armature()==a:return ob
    options=[o for o in bpy.context.scene.objects if o.type=='MESH' and o.find_armature()==a]
    if len(options)!=1:raise ValueError('请选中要检查的绑定网格')
    return options[0]

def chains(a):
    columns={}
    for bone in a.pose.bones:
        m=re.fullmatch(r'Dress_(\d+)_(\d+)',bone.name)
        if m:columns.setdefault(int(m[2]),[]).append((int(m[1]),bone.name))
    return {i:[n for _,n in sorted(col)] for i,col in sorted(columns.items())}

def inspect():
    from .hair import discover
    a=rig()
    bones={p.name:dict(parent=p.parent.name if p.parent else None,
             constraints=[c.type for c in p.constraints if c.influence and not c.mute]) for p in a.pose.bones}
    return dict(version=VERSION,bones=len(bones),rig_hash=digest(bones),bone_map=bones,
                skirt=dict(regions=REGIONS,chains=chains(a)),hair=discover(a))

def edit(cfg):
    from . import performance as P
    a,_=P.base();s=bpy.context.scene;old=s.frame_current
    fs=P.frames(cfg);cloth=chains(a);tracks={};ops=[]
    for l in cfg['layers']:
        if not l.get('enabled',True):continue
        if 'bone' in l:
            ops.append((l,l['bone'],1.))
        else:
            if not cloth:raise ValueError('没有找到 Dress_行_列 裙骨')
            count=len(cloth)
            center=round(REGIONS.index(l['region'])*count/len(REGIONS))%count
            r=int(l.get('radius',2))
            if not 0<=r<=13:raise ValueError('radius 0–13')
            lo,hi=l.get('segments',[0,15])
            for i,names in enumerate(cloth.values()):
                dist=min(abs(i-center),count-abs(i-center))
                if dist>r:continue
                for j,n in enumerate(names):
                    if lo<=j<=hi:ops.append((l,n,smooth(1-dist/(r+1))))
    try:
        for f in fs:
            s.frame_set(f);row={}
            for l,n,k in ops:
                bone=a.pose.bones[n]
                typ='location' if 'local_mm' in l else 'rotation_quaternion'
                if n in row and len(row[n])!=len(getattr(bone,typ)):raise ValueError('同一骨的移动和旋转请分两次提交')
                v=row.get(n,getattr(bone,typ).copy())
                w=k*env(dict({'frames':cfg['frames']},**l),f)*l.get('gain',1)
                if typ=='location':v+=Vector(l['local_mm'])*(.001*w)
                else:
                    angle=l['xyz_deg']
                    if 'wind_hz' in l:w*=sin(2*pi*l['wind_hz']*(f-fs.start)/P.fps()-(int(n.split('_')[1]) if n.startswith('Dress_') and n.split('_')[1].isdigit() else 0)*.31)
                    for i,axis in enumerate('XYZ'):v=v@Quaternion(((1,0,0),(0,1,0),(0,0,1))[i],radians(angle[i]*w))
                row[n]=v
            for n,v in row.items():tracks.setdefault(n,[]).append((f,v))
    finally:s.frame_set(old)
    return P.commit('edit',cfg,tracks,dict(channels=len(tracks)))

def measure(frames,out=None,panels=(),body=()):
    from mathutils.bvhtree import BVHTree
    from .performance import frames as interval
    s=bpy.context.scene
    ob=mesh(rig())
    old=s.frame_current
    rows=[]
    left,right=set(panels),set(body)
    if not left or not right or left & right:raise ValueError('两组材质槽都要填写且不能重复')
    try:
        for f in interval({'frames':frames}):
            s.frame_set(f)
            obj=ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
            verts=[obj.matrix_world@v.co for v in obj.data.vertices]
            def tree(slots):
                faces=[tuple(p.vertices) for p in obj.data.polygons if p.material_index in slots]
                if not faces or not slots.issubset({p.material_index for p in obj.data.polygons}):
                    raise ValueError('检查网格和材质槽编号')
                return BVHTree.FromPolygons(verts,faces)
            rows.append(dict(frame=f,overlaps=len(tree(left).overlap(tree(right)))))
    finally:
        s.frame_set(old)
    if out:dump(out,rows)
    return rows
