"""Dense, editable relief masters. Bind-space transfer keeps expressions and skinning editable."""
import bpy as b
import numpy as np
from shading import prop,drive,layout,connect

def fine_mesh(o,slots):
    me=o.data

    ids=np.empty(len(me.loop_triangles),'i')
    me.loop_triangles.foreach_get('material_index',ids)
    tri=np.empty(len(ids)*3,'i');me.loop_triangles.foreach_get('vertices',tri)
    mask=np.isin(ids,slots)
    faces=tri.reshape(-1,3)[mask]
    valid,inv=np.unique(faces.ravel(),return_inverse=True)
    poly=inv.reshape(-1,3)
    xyz=np.empty(len(me.vertices)*3,'f');me.vertices.foreach_get('co',xyz)
    a=me.attributes.new('PV7.Bind','FLOAT_VECTOR','POINT')
    a.data.foreach_set('vector',xyz)
    xyz=xyz.reshape(-1,3)[valid]
    kind=np.zeros(len(me.vertices),'f')
    kind[valid]=1
    a=me.attributes.new('PV7.Sculpt','FLOAT','POINT')
    a.data.foreach_set('value',kind)
    for level in range(2):
        segments=np.sort(poly[:,[0,1,1,2,2,0]].reshape(-1,2),axis=1)
        edges,index=np.unique(segments,axis=0,return_inverse=True)
        i,j,l=poly.T
        u,v,w=(index.reshape(-1,3)+len(xyz)).T
        poly=np.concatenate([np.c_[i,u,w],np.c_[u,j,v],np.c_[w,v,l],np.c_[u,v,w]])
        xyz=np.concatenate([xyz,xyz[edges].mean(axis=1)])

    mesh=b.data.meshes.new('PV7 • 雕刻底模')
    mesh.vertices.add(len(xyz));mesh.vertices.foreach_set('co',xyz.ravel())
    mesh.loops.add(poly.size);mesh.loops.foreach_set('vertex_index',poly.astype('i').ravel())
    mesh.polygons.add(len(poly));mesh.polygons.foreach_set('loop_start',np.arange(0,poly.size,3,dtype='i'))
    mesh.update(calc_edges=True)
    mesh.polygons.foreach_set('use_smooth',np.ones(len(poly),bool))
    normal=np.empty(xyz.size,'f');mesh.vertices.foreach_get('normal',normal)
    normal=normal.reshape(-1,3)
    for name,data in [('PV7.Rest',xyz),('PV7.Axis',normal)]:
        att=mesh.attributes.new(name,'FLOAT_VECTOR','POINT')
        att.data.foreach_set('vector',data.ravel())
    ob=b.data.objects.new('PV7 • 高模雕刻源',mesh)
    o.users_collection[0].objects.link(ob)
    ob.hide_render=True;ob.hide_set(True)
    ob.shape_key_add(name='基准')
    ob.shape_key_add(name='自由雕刻',from_mix=False).value=1.
    ob.active_shape_key_index=1
    return ob

def install(s,o,master,slots):
    if o.type!='MESH' or o.data.users!=1 or o.mode!='OBJECT':
        raise ValueError('Choose an unshared mesh in Object Mode')
    slots=list(dict.fromkeys(slots))
    if not slots or not set(slots)<={p.material_index for p in o.data.polygons}:
        raise ValueError('Supply existing material slot indices')
    if 'PV7.Sculpt' in o.data.attributes or 'PV7.Bind' in o.data.attributes or '高模细节' in master:
        raise ValueError('Already installed or attribute conflict')
    src=fine_mesh(o,slots)
    prop(master,'高模细节',1.,'沿原始表面采样高模的法线位移',1.5)
    t=b.data.node_groups.new('PV7 • 高模转印','GeometryNodeTree')
    for d in ('INPUT','OUTPUT'):t.interface.new_socket(name='Geometry',in_out=d,socket_type='NodeSocketGeometry')
    def make(typ,label='',**kw):
        n=t.nodes.new(typ);n.label=label
        for k,v in kw.items():setattr(n,k,v)
        return n
    def put(n,k,v):connect(t,n.inputs[k],v)
    def attr(name,typ='FLOAT_VECTOR'):
        n=make('GeometryNodeInputNamedAttribute',name,data_type=typ)
        put(n,0,name)
        return n.outputs[0]
    def vec(op,a,z):
        n=make('ShaderNodeVectorMath',operation=op);put(n,0,a);put(n,3 if op=='SCALE' else 1,z)
        return n.outputs[1 if op=='DOT_PRODUCT' else 0]
    source=make('GeometryNodeObjectInfo','可编辑雕刻源',transform_space='ORIGINAL')
    put(source,'Object',src)
    rest=attr('PV7.Rest')
    value=vec('DOT_PRODUCT',vec('SUBTRACT',make('GeometryNodeInputPosition').outputs[0],rest),attr('PV7.Axis'))
    store=make('GeometryNodeStoreNamedAttribute','记录雕刻高度',data_type='FLOAT',domain='POINT')
    put(store,0,source.outputs['Geometry']);put(store,2,'PV7.Height');put(store,3,value)
    flat=make('GeometryNodeSetPosition','还原绑定表面')
    put(flat,0,store.outputs[0]);put(flat,'Position',rest)
    sample=make('GeometryNodeSampleNearestSurface','绑定空间投射',data_type='FLOAT')
    put(sample,0,flat.outputs[0]);put(sample,1,attr('PV7.Height','FLOAT'));put(sample,'Sample Position',attr('PV7.Bind'))
    geo=make('NodeGroupInput').outputs[0]
    # Subdivide only the facial patch, preserving interpolated corner normals.
    pick=make('ShaderNodeMath',operation='COMPARE')
    put(pick,0,make('GeometryNodeInputMaterialIndex').outputs[0]);put(pick,1,float(slots[0]));put(pick,2,.1)
    capture=make('GeometryNodeCaptureAttribute','捕获美术法线',domain='CORNER')
    capture.capture_items.clear();capture.capture_items.new('VECTOR','角法线')
    put(capture,0,geo);put(capture,'角法线',make('GeometryNodeInputNormal').outputs['Normal'])
    separate=make('GeometryNodeSeparateGeometry','面部局部加密',domain='FACE')
    put(separate,0,capture.outputs[0]);put(separate,1,pick.outputs[0])
    sub=make('GeometryNodeSubdivideMesh','额外一级面雕')
    put(sub,0,separate.outputs[0]);put(sub,1,1)
    join=make('GeometryNodeJoinGeometry');put(join,0,sub.outputs[0]);put(join,0,separate.outputs[1])
    amount=make('ShaderNodeValue','雕刻转印')
    amount.outputs[0].default_value=1.
    drive(amount.outputs[0],master,'高模细节')
    power=make('ShaderNodeMath',operation='MULTIPLY');put(power,0,sample.outputs[0]);put(power,1,amount.outputs[0])
    bound=make('ShaderNodeClamp','防止极端位移');put(bound,0,power.outputs[0]);put(bound,1,-.006);put(bound,2,.006)
    offset=vec('SCALE',make('GeometryNodeInputNormal').outputs['True Normal'],bound.outputs[0])
    baseline=make('GeometryNodeCaptureAttribute','位移前的几何法线',domain='POINT')
    baseline.capture_items.clear();baseline.capture_items.new('VECTOR','底面')
    put(baseline,0,join.outputs[0]);put(baseline,'底面',make('GeometryNodeInputNormal').outputs['True Normal'])
    raised=make('GeometryNodeSetPosition','恢复雕刻细节')
    put(raised,0,baseline.outputs[0]);put(raised,1,attr('PV7.Sculpt','FLOAT'));put(raised,'Offset',offset)
    norm=make('ShaderNodeVectorMath',operation='NORMALIZE')
    after=make('GeometryNodeCaptureAttribute','位移后的几何法线',domain='POINT')
    after.capture_items.clear();after.capture_items.new('VECTOR','细节面')
    put(after,0,raised.outputs[0]);put(after,'细节面',make('GeometryNodeInputNormal').outputs['True Normal'])
    delta=vec('SUBTRACT',after.outputs['细节面'],baseline.outputs['底面'])
    gain=make('ShaderNodeMath',operation='MULTIPLY_ADD')
    put(gain,0,pick.outputs[0]);put(gain,1,-.48);put(gain,2,.70)
    # Use less relief on the face so the authored cel-shading stays legible.
    put(norm,0,vec('ADD',capture.outputs['角法线'],vec('SCALE',delta,gain.outputs[0])))
    restored=make('GeometryNodeSetMeshNormal','恢复美术法线',mode='FREE',domain='CORNER')
    put(restored,0,after.outputs[0]);put(restored,1,norm.outputs[0])
    end=make('NodeGroupOutput');put(end,0,restored.outputs[0]);layout(t,end)
    md=o.modifiers.new('PV7 • 高模转印','NODES');md.node_group=t
    idx=o.modifiers.find('PV • 轮廓线')
    if idx>=0:o.modifiers.move(len(o.modifiers)-1,idx)
    md.show_viewport=False
    s['PV7 雕刻面数']=len(src.data.polygons)
    s['PV7 雕刻顶点数']=len(src.data.vertices)

    return src
