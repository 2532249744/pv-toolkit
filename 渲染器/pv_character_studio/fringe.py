"""Face-local fringe shadow for PV Character Studio, Blender 5.3.

Trace nearby hair on the rest surface once. Store the result as a small bank
of RGB curves inside the private face shader. Generated coordinates follow
the skinned face without a UV map, image, mesh edit, handler or external file.
This is deliberately a head-local contact approximation, not live hair physics.
"""
import math
import re
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

_NX, _NZ = 31, 15
_LEFT, _RIGHT, _BOTTOM, _DZ = -1.1, 1.1, -.36, .1
_TAG='pvcs_fringe_shadow'
_FAN=tuple(Vector((x,-1.,z)).normalized() for x,z in (
    (-.27,.49),(-.57,.40),(-.06,.25),(-.31,.78),(.18,.46),
    (.06,.03),(-.33,.07),(.37,.17),(.46,.74),(-.75,.88),(-.05,1.04)))


def _smooth(a,b,x):
    u=min(1.,max(0.,(x-a)/(b-a)))
    return u*u*(3.-2.*u)


def _landmarks(points):
    """Reject single-eye detail cards and irregular / side-on rest poses."""
    if len(points)<24: return None
    xs=np.sort(points[:,0])
    k=int(np.argmax(np.diff(xs)))
    ids=points[:,0]<=xs[k]
    if min(ids.sum(),(~ids).sum())<max(10,.28*len(points)): return None
    halves=points[ids],points[~ids]
    a,b=[(p.min(0)+p.max(0))*.5 for p in halves]
    gap=float(b[0]-a[0])
    if gap<1.e-7 or xs[k+1]-xs[k]<gap*.31 or max(abs(a[1:]-b[1:]))>.1*gap:
        return None
    for p in halves:
        w,d,h=np.ptp(p,axis=0)/gap
        if not (.14<w<.49 and .13<h<.48 and .54<w/h<1.65 and d<.34): return None
    return (a+b)*.5,gap


def _bvh(xyz,faces):
    ids=sorted({v for f in faces for v in f})
    points=xyz[ids]
    if len(ids)<12 or not np.isfinite(points).all(): return None
    remap={v:i for i,v in enumerate(ids)}
    polys=[tuple(remap[v] for v in f) for f in faces]
    return BVHTree.FromPolygons(points.tolist(),polys)


def _sample(face,hair,x,z):
    hit=face.ray_cast((x,-1.5,z),(0.,1.,0.),2.)[0]
    if hit is None or hit.y>.445: return None
    # Outward hemisphere tilted toward the soft upper-left key. Also include
    # nearly frontal samples and side strands near the temples.
    total=0.
    for ray in _FAN:
        dist=hair.ray_cast(hit+.0015*ray,ray,.62)[3]
        if dist is not None:
            total+=1.-_smooth(.085,.62,dist)
    return total/len(_FAN)


def _field(face,hair):
    rows=np.zeros((_NZ,_NX),float)
    hits=count=0
    for j in range(1,_NZ-1):
        z=_BOTTOM+_DZ*j
        for i in range(1,_NX-1):
            x=_LEFT+(_RIGHT-_LEFT)*i/(_NX-1)
            values=[]
            for dx,dz in ((-.019,-.024),(.019,.024),(-.019,.024),(.019,-.024)):
                v=_sample(face,hair,x+dx,z+dz)
                if v is not None:
                    values.append(v)
                    hits+=int(v>.01)
                    count+=1
            if not values: continue
            # Taper at eye openings, preserve cheeks, nose, lower face and lip.
            radius=math.hypot((abs(x)-.50)/.306,z/.185)
            eye=_smooth(.95,1.48,radius)
            temple=_smooth(.63,.89,abs(x))
            upper=_smooth(-.112,.212,z)
            jaw=_smooth(-.35,-.03,z)
            weight=eye*max(upper,.64*jaw*temple)
            rows[j,i]=weight*sum(values)/4.
    return rows,count,hits


def prepare(ob,roles):
    """Read a single skinned or static rest mesh. Fail closed on ambiguity."""
    if not ob or ob.type!='MESH' or ob.mode=='EDIT' or not roles: return {}
    mesh=ob.data
    if not mesh.vertices or mesh.texco_mesh: return {}
    size=np.asarray(mesh.texspace_size,float)
    loc=np.asarray(mesh.texspace_location,float)
    if not np.isfinite((size,loc)).all() or size.min()<=1.e-8: return {}
    names={i:s.material.name for i,s in enumerate(ob.material_slots) if s.material}
    slots={i:r for i,r in roles.items() if i in names and r in {'IRIS','HAIR','FACE'}}
    overlay=r'[+＋]|highlight|gloss|overlay|反光|高光|描边|outline|shadow|阴影'
    slots={i:r for i,r in slots.items() if not re.search(overlay,names[i],re.I)}
    if set(slots.values())!={'IRIS','HAIR','FACE'}: return {}
    groups={i:[] for i in slots}
    for p in mesh.polygons:
        if p.material_index in groups:
            groups[p.material_index].append(tuple(p.vertices))
    xyz=np.empty((len(mesh.vertices),3),'f')
    mesh.vertices.foreach_get('co',xyz.ravel())
    markers=[]
    for i,r in slots.items():
        if r=='IRIS':
            ids=sorted({v for f in groups[i] for v in f})
            marks=_landmarks(xyz[ids].astype(float))
            if marks: markers.append(marks)
    if len(markers)!=1: return {}
    center,gap=markers[0]
    local=(xyz-center)/gap
    candidates=[]
    for i,r in slots.items():
        if r!='FACE' or len(groups[i])<24: continue
        points=local[sorted({v for f in groups[i] for v in f})]
        x,y,z=points.T
        cheek=(np.abs(np.abs(x)-.51)<.20)&(np.abs(z+.25)<.17)&(np.abs(y)<.28)
        brow=(np.abs(x)<.74)&(z>.14)&(z<.62)&(y<.08)
        if min((cheek&(x>0)).sum(),(cheek&(x<0)).sum())>=4 and brow.sum()>=8:
            candidates.append(i)
    if len(candidates)!=1: return {}
    face_id=candidates[0]
    hair_ids=[i for i,r in slots.items() if r=='HAIR' and groups[i]]
    # Ignore long tails, back hair and foreign meshes outside the cast volume.
    nearby=(np.abs(local[:,0])<1.84)&(local[:,1]<.6)&(local[:,1]>-1.36)&(
            local[:,2]>-.60)&(local[:,2]<1.91)
    hairs=[f for i in hair_ids for f in groups[i] if any(nearby[v] for v in f)]
    if len(hairs)<8: return {}
    face=_bvh(local,groups[face_id])
    hair=_bvh(local,hairs)
    if face is None or hair is None: return {}
    field,count,hits=_field(face,hair)
    if count<120 or hits<24 or field.max()<.065: return {}
    return dict(face=names[face_id],face_slot=face_id,hair_slots=hair_ids,
        scale=(2.*size/gap).tolist(),offset=((loc-size-center)/gap).tolist(),
        center=center.tolist(),distance=gap,grid=field.tolist(),samples=count,
        contacts=hits,near_faces=len(hairs),peak=float(field.max()))


def _src(pin):
    return pin.links[0].from_socket if pin and len(pin.links)==1 and pin.links[0].is_valid else None


def _skip(reason):
    return dict(changed=False,message=reason)


def apply(material,info,*,strength=.5):
    """Insert a local multiplier solely on the enhanced FACE colour branch."""
    if not info or not material or not material.node_tree or not 0.<strength<=1.:
        return _skip('未启用刘海柔影或未找到相邻发片')
    if material.library or material.get('pvcs_role','FACE')!='FACE':
        return _skip('仅处理本地面部增强材质')
    label=material.name.removeprefix('PV • ')
    if not info.get('face') or not re.fullmatch(re.escape(info['face'])+r'(?:\.\d+)?',label):
        return _skip('此材质与测量的脸面不符')
    grid=np.asarray(info.get('grid'),float)
    if grid.shape!=(_NZ,_NX) or not np.isfinite(grid).all() or grid.min()<0. or grid.max()>1.:
        return _skip('发际采样无效')
    host=material.node_tree
    layers=[n for n in host.nodes if n.type=='GROUP' and n.node_tree and n.node_tree.get('pvcs_generated')]
    if len(layers)!=1: return _skip('需要独立增强组')
    layer=layers[0]
    t=layer.node_tree
    if (layer.mute or t.users!=1 or t.library or t.get(_TAG) or '着色' not in layer.outputs
        or '原色' not in layer.inputs or '强度' not in layer.inputs or
        not layer.outputs['着色'].is_linked):
        return _skip('增强组共享、已处理或无效')
    end=next((n for n in t.nodes if n.type=='GROUP_OUTPUT' and n.is_active_output),None)
    final=_src(end.inputs.get('着色')) if end else None
    if not final or final.node.type!='MIX_RGB' or final.node.label!='保留原色':
        return _skip('未找到原色混合分支')
    target=final.node.inputs[2]
    old=_src(target)
    if not old: return _skip('没有增强颜色输入')
    source=_src(layer.inputs['原色'])
    # Existing cel-shaded groups already model part of the incident light.
    prelit=bool(source and source.node.type in {'GROUP','SHADERTORGB'})
    gain=float(strength)*(.36 if prelit else 1.)
    nodes=[]
    depths={}
    used={}
    base_y=min(n.location.y for n in t.nodes)-480.
    def add(kind,label,pins=(),**opts):
        n=t.nodes.new('ShaderNode'+kind)
        nodes.append(n)
        n.label=label
        n.select=False
        n[_TAG]=True
        for key,v in opts.items(): setattr(n,key,v)
        depth=0
        for pin,v in zip(n.inputs,pins):
            if isinstance(v,bpy.types.NodeSocket):
                t.links.new(v,pin)
                depth=max(depth,depths.get(v.node,-1)+1)
            elif v is not None:
                pin.default_value=v
        depths[n]=depth
        n.location=(-3220+depth*278,base_y-396*used.get(depth,0))
        used[depth]=used.get(depth,0)+1
        return n
    def vec(op,*args):
        n=add('VectorMath','刘海投影插值',args,operation=op)
        return n.outputs[1 if op=='DOT_PRODUCT' else 0]
    def scalar(op,*args):
        return add('Math','刘海柔影',args,operation=op).outputs[0]
    def smooth(a,b,lo,hi,p,name):
        return add('MapRange',name,(p,a,b,lo,hi),clamp=True,interpolation_type='SMOOTHSTEP').outputs[0]
    try:
        generated=add('TexCoord','脸部原始坐标').outputs['Generated']
        coords=vec('MULTIPLY_ADD',generated,info['scale'],info['offset'])
        x,y,z=add('SeparateXYZ','双眼距坐标',(coords,)).outputs[:3]
        u=scalar('MULTIPLY_ADD',x,1./(_RIGHT-_LEFT),-_LEFT/(_RIGHT-_LEFT))
        v=scalar('MULTIPLY_ADD',z,1./_DZ,-_BOTTOM/_DZ)
        # Pack three adjacent rows in each RGB ramp. Linear interpolation of
        # row weights keeps each sample local and produces a bounded field.
        total=None
        for j in range(0,_NZ,3):
            curve=add('ValToRGB','发际采样 %02d–%02d'%(j+1,j+3),(u,))
            ramp=curve.color_ramp
            ramp.interpolation='LINEAR'
            elements=ramp.elements
            for i in range(_NX):
                item=elements[0] if not i else elements[-1] if i==_NX-1 else elements.new(i/(_NX-1))
                item.color=(*map(float,grid[j:j+3,i]),1.)
            d=vec('ABSOLUTE',vec('SUBTRACT',(j,j+1,j+2),v))
            hat=vec('MAXIMUM',vec('SUBTRACT',(1.,1.,1.),d),(0.,0.,0.))
            term=vec('DOT_PRODUCT',curve.outputs[0],hat)
            total=term if total is None else scalar('ADD',total,term)
        front=smooth(.21,.48,1.,0.,y,'避开耳后和后脑')
        mask=scalar('MULTIPLY',total,front)
        luma=add('RGBToBW','原色暗部保护',(old,)).outputs[0]
        mask=scalar('MULTIPLY',mask,smooth(.04,.30,0.,gain,luma,'保护深色和原有受光'))
        # Only the FACE layer receives this correction. Preserve eyelights.
        guard=next((n.outputs[0] for n in t.nodes if n.label=='原色高光保护'),None)
        if guard is not None:
            mask=scalar('MULTIPLY',mask,scalar('MULTIPLY_ADD',guard,.52,.48))
        result=add('MixRGB','发际与鬓发柔影',(mask,old,(.822,.744,.788,1.)),
                   blend_type='MULTIPLY',use_clamp=False)
        t.links.new(result.outputs[0],target)
        if _src(target)!=result.outputs[0] or any(not l.is_valid for n in nodes for p in n.inputs for l in p.links):
            raise ValueError('无效的柔影连接')
        t[_TAG]=True
    except Exception:
        for n in reversed(nodes): t.nodes.remove(n)
        if _src(target)!=old: t.links.new(old,target)
        raise
    return dict(changed=True,message='刘海与鬓发柔影'+(' · 原受光减量' if prelit else ''),
                gain=gain,nodes=len(nodes),prelit=prelit)
