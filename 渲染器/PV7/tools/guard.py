"""Per-vertex front panel contact and rest-coordinate drape displacement."""
import bpy as b,numpy as np
from shading import connect,layout,drive,prop

def apply(s,o,master,panels,body,center_y=0.,leg_offset=.10):
    me=o.data
    slots={f.material_index for f in me.polygons}
    if not panels or not body or set(panels)&set(body) or not (set(panels)|set(body))<=slots:
        raise ValueError('Choose distinct existing material slots')
    if 'PV7.Front' in me.attributes or 'PV7.DrapeNormal' in me.attributes:
        raise ValueError('Guard attributes already present')
    co=np.empty(len(me.vertices)*3,'f')
    me.vertices.foreach_get('co',co)
    x,y,z=co.reshape(-1,3).T
    idx=np.empty(len(me.polygons),'i')
    me.polygons.foreach_get('material_index',idx)
    mask=np.zeros(len(x),'f')
    for f in np.where(np.isin(idx,list(panels)))[0]:
        mask[list(me.polygons[int(f)].vertices)]=1

    # Directions follow the front, outside and back panels separately. The centre
    # strip stays longitudinal, so rays do not travel through both thighs.
    dx=np.sign(x)*np.maximum(0.,np.abs(x)-leg_offset)
    dy=y-center_y
    d=np.column_stack((dx,dy,np.zeros_like(dx)))
    d/=np.maximum(1.e-6,np.linalg.norm(d,axis=1,keepdims=True))
    attr=me.attributes.new('PV7.DrapeNormal','FLOAT_VECTOR','POINT')
    attr.data.foreach_set('vector',d.ravel())
    attr=me.attributes.new('PV7.Front','FLOAT','POINT')
    attr.data.foreach_set('value',mask)
    prop(master,'裙摆避让',1.,'裙摆在骨架变形后避开实际腿部和内层衣料')
    t=b.data.node_groups.new('PV7 • 裙摆接触','GeometryNodeTree')
    for q in ('INPUT','OUTPUT'):t.interface.new_socket(name='Geometry',in_out=q,socket_type='NodeSocketGeometry')
    def node(typ,tag='',**kw):
        n=t.nodes.new(typ);n.label=tag
        for k,v in kw.items():setattr(n,k,v)
        return n
    def put(n,k,v):connect(t,n.inputs[k],v)
    def calc(op,*args):
        n=node('ShaderNodeMath',operation=op)
        for i,v in enumerate(args):put(n,i,v)
        return n.outputs[0]
    src=node('NodeGroupInput').outputs[0]
    mi=node('GeometryNodeInputMaterialIndex').outputs[0]
    hit=0.
    for val in body:
        hit=calc('MAXIMUM',hit,calc('COMPARE',mi,val,.1))
    target=node('GeometryNodeSeparateGeometry','实际腿部与内层衣料',domain='FACE')
    put(target,0,src);put(target,1,hit)
    pos=node('GeometryNodeInputPosition').outputs[0]
    direction=node('GeometryNodeInputNamedAttribute','版片展开方向',data_type='FLOAT_VECTOR')
    put(direction,0,'PV7.DrapeNormal')
    def scale(d,v):
        n=node('ShaderNodeVectorMath',operation='SCALE')
        put(n,0,d);put(n,'Scale',v)
        return n.outputs[0]
    outward=direction.outputs[0]
    start=node('ShaderNodeVectorMath',operation='ADD')
    put(start,0,pos);put(start,1,scale(outward,.45))
    ray=node('GeometryNodeRaycast','沿版片方向求交')
    shell=node('GeometryNodeSetPosition','法向接触余量')
    put(shell,0,target.outputs[0])
    put(shell,'Offset',scale(node('GeometryNodeInputNormal').outputs['True Normal'],.0065))
    put(ray,0,shell.outputs[0]);put(ray,'Source Position',start.outputs[0])
    put(ray,'Ray Direction',scale(outward,-1.));put(ray,'Ray Length',.51)
    field=node('GeometryNodeInputNamedAttribute','裙摆遮罩',data_type='FLOAT')
    put(field,0,'PV7.Front')
    strength=node('ShaderNodeValue','避让强度')
    strength.outputs[0].default_value=1.
    drive(strength.outputs[0],master,'裙摆避让')
    amount=calc('MULTIPLY',field.outputs[0],strength.outputs[0])
    depth=calc('MAXIMUM',0.,calc('SUBTRACT',.462,ray.outputs['Hit Distance']))
    gap=calc('MULTIPLY',amount,calc('MULTIPLY',ray.outputs['Is Hit'],calc('MINIMUM',.24,depth)))
    blur=node('GeometryNodeBlurAttribute','沿曲面扩散接触',data_type='FLOAT')
    put(blur,0,gap);put(blur,1,2)
    # Fill grazing misses at seams. Use a local envelope to limit displacement
    # differences between neighbouring vertices, even on split cloth panels.
    envelope=calc('MAXIMUM',gap,calc('MULTIPLY',1.21,blur.outputs[0]))
    smooth=node('GeometryNodeBlurAttribute','接缝支撑',data_type='FLOAT')
    put(smooth,0,envelope);put(smooth,1,1)
    normal=calc('MAXIMUM',calc('MULTIPLY',.91,gap),calc('MULTIPLY',1.16,smooth.outputs[0]))
    disp=scale(outward,normal)
    offset=node('GeometryNodeSetPosition','表面推离')
    put(offset,0,src);put(offset,1,calc('GREATER_THAN',amount,0.));put(offset,'Offset',disp)
    current=offset.outputs[0]
    out=node('NodeGroupOutput')
    put(out,0,current);layout(t,out)
    md=o.modifiers.new('PV7 • 动态防穿','NODES');md.node_group=t
    target=next((i for i,m in enumerate(o.modifiers) if m.name in ('PV5 • 曲面精修','PV7 • 高模转印') or m.type=='SOLIDIFY'),None)
    if target is not None:o.modifiers.move(len(o.modifiers)-1,target)
    return md
