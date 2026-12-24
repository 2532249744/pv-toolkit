import bpy as b
from math import pi, sin, cos
from shading import connect, layout

def occlusion(o, sun, *, casters, receivers, unit=1., hair_object=None):
    # Query the deformed fringe, before subdivision and inverted-outline expansion.
    t=b.data.node_groups.new('PV6 • 发片投影','GeometryNodeTree')
    for d in ('INPUT','OUTPUT'):
        t.interface.new_socket(name='Geometry',in_out=d,socket_type='NodeSocketGeometry')
    def node(typ,label='',**kw):
        n=t.nodes.new(typ)
        n.label=label
        for k,v in kw.items():setattr(n,k,v)
        return n
    def put(n,k,v):connect(t,n.inputs[k],v)
    def calc(op,a,z):
        n=node('ShaderNodeMath',operation=op)
        put(n,0,a);put(n,1,z)
        return n.outputs[0]
    def smooth(x,near,far):
        n=node('ShaderNodeMapRange','距离衰减',interpolation_type='SMOOTHSTEP')
        for i,v in enumerate((x,near,far,1.,0.)):put(n,i,v)
        return n.outputs[0]
    source=node('NodeGroupInput').outputs[0]
    idx=node('GeometryNodeInputMaterialIndex').outputs[0]
    def mats(indices):
        result=None
        for k in indices:
            n=node('ShaderNodeMath',operation='COMPARE')
            for i,x in enumerate((idx,k,.1)):put(n,i,x)
            result=n.outputs[0] if result is None else calc('MAXIMUM',result,n.outputs[0])
        return result
    geo=node('GeometryNodeSeparateGeometry','仅投影用的发片',domain='FACE')
    hair=source
    if hair_object is not None:
        target=node('GeometryNodeObjectInfo','独立发片物体',transform_space='RELATIVE')
        put(target,'Object',hair_object)
        put(target,'As Instance',False)
        hair=target.outputs['Geometry']
    put(geo,0,hair)
    put(geo,1,mats(casters))
    light=node('GeometryNodeObjectInfo','主光源相对模型坐标',transform_space='RELATIVE')
    put(light,'Object',sun)
    origin=node('GeometryNodeInputPosition')
    result=[]
    for i in range(9):
        angle=2*pi*i/8
        v=node('FunctionNodeRotateVector','光源采样 '+str(i+1))
        put(v,0,(0,0,1) if i==0 else (.185*cos(angle),.185*sin(angle),1))
        put(v,1,light.outputs['Rotation'])
        ray=node('GeometryNodeRaycast','发束 → 面部')
        put(ray,0,geo.outputs[0]);put(ray,'Source Position',origin.outputs[0])
        put(ray,'Ray Direction',v.outputs[0]);put(ray,'Ray Length',.108*unit)
        f=calc('MULTIPLY',ray.outputs['Is Hit'],smooth(ray.outputs['Hit Distance'],.022*unit,.105*unit))
        result.append(calc('MULTIPLY',f,.20 if i==0 else .10))
    while len(result)>1:
        result=[calc('ADD',a,z) for a,z in zip(result[::2],result[1::2])]+(result[-1:] if len(result)%2 else [])
    near=node('GeometryNodeProximity','近距离压暗',target_element='FACES')
    put(near,0,geo.outputs[0])
    ao=smooth(near.outputs['Distance'],.002*unit,.019*unit)
    blend=calc('MAXIMUM',calc('MULTIPLY',ao,.64),result[0])
    blur=node('GeometryNodeBlurAttribute','面光柔边',data_type='FLOAT')
    put(blur,0,blend);put(blur,1,1);put(blur,2,.68)
    store=node('GeometryNodeStoreNamedAttribute','脸和裸露皮肤',domain='POINT',data_type='FLOAT')
    put(store,0,source);put(store,1,mats(receivers))
    put(store,2,'PV6.Penumbra');put(store,3,blur.outputs[0])
    out=node('NodeGroupOutput')
    put(out,0,store.outputs[0]);layout(t,out)
    md=o.modifiers.new('PV6 • 发片投影','NODES')
    md.node_group=t
    idx=o.modifiers.find('PV5 • 曲面精修')
    if idx<0:
        last_rig=max((i for i,m in enumerate(o.modifiers) if m.type=='ARMATURE'),default=-1)
        idx=next((i for i,m in enumerate(o.modifiers) if i>last_rig and m.type in {'SUBSURF','MULTIRES','SOLIDIFY'}),len(o.modifiers)-1)
    if idx<len(o.modifiers)-1:o.modifiers.move(len(o.modifiers)-1,idx)
    return md
