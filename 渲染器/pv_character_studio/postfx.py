"""Scene-local Blender 5.3 finishing. Only the final image passes through this group."""
import math
import zlib
import bpy

_MARK = 'pvcs_post_v1'
_PALETTES = {
    'NEUTRAL': ((1.,1.,1.,1.), (1.,1.,1.,1.)),
    'WINE': ((1.11,.918,.975,1.), (1.075,1.016,.915,1.)),
    'EMBER': ((.897,1.026,1.077,1.), (1.119,.974,.866,1.)),
}


def _status(changed, msg):
    return dict(changed=changed, message=msg)


def _put(t, socket, value):
    if isinstance(value,bpy.types.NodeSocket):
        t.links.new(value,socket)
    else:
        socket.default_value=value


def _group():
    t=bpy.data.node_groups.new('PV Studio • 镜头后期','CompositorNodeTree')
    t[_MARK]=True
    for key in ['Image','调色','暗部','亮部','辉光','暗角','色散','颗粒']:
        color=key in ('Image','暗部','亮部')
        pin=t.interface.new_socket(name=key,in_out='INPUT',socket_type='NodeSocketColor' if color else 'NodeSocketFloat')
        if not color:
            pin.min_value=0.
            pin.max_value=1.
        elif key!='Image':
            pin.default_value=(1.,1.,1.,1.)
    t.interface.new_socket(name='Image',in_out='OUTPUT',socket_type='NodeSocketColor')

    def node(kind,name,x,y):
        n=t.nodes.new(kind)
        n.name=n.label=name
        n.location=(x*218,y*280)
        n.width=176
        return n

    def calc(op,a,b,name,x,y):
        n=node('ShaderNodeMath',name,x,y)
        n.operation=op
        _put(t,n.inputs[0],a)
        if b is not None:_put(t,n.inputs[1],b)
        return n.outputs[0]

    def mix(mode,f,a,b,name,x,y):
        n=node('ShaderNodeMix',name,x,y)
        n.data_type='RGBA'
        n.blend_type=mode
        n.clamp_factor=True
        n.clamp_result=False
        for i,v in [(0,f),(6,a),(7,b)]:_put(t,n.inputs[i],v)
        return n.outputs[2]

    def gate(value,off,on,name,x,y):
        n=node('CompositorNodeSwitch',name,x,y)
        positive=calc('GREATER_THAN',value,0.,name+'阈值',x,y-1.25)
        for i,v in enumerate((positive,off,on)):_put(t,n.inputs[i],v)
        return n.outputs[0]

    p=node('NodeGroupInput','场景',0,0).outputs
    src=p['Image']
    parts=node('CompositorNodeSeparateColor','原覆盖率',1,2)
    _put(t,parts.inputs[0],src)
    lens=node('CompositorNodeLensdist','微量色散',2,0)
    _put(t,lens.inputs[0],src)
    _put(t,lens.inputs['Dispersion'],calc('MULTIPLY',p['色散'],.006,'色散范围',1,-1))
    distorted=gate(p['色散'],src,lens.outputs[0],'色散开关',3,0)
    plain=node('CompositorNodePremulKey','转直通色',4,0)
    plain.inputs['Type'].default_value='To Straight'
    _put(t,plain.inputs[0],distorted)
    glare=node('CompositorNodeGlare','局部高光',2,3)
    for k,v in [('Image',src),('Type','Bloom'),('Quality','High'),('Threshold',.96),
                ('Smoothness',.43),('Size',.41),('Clamp',False),('Strength',p['辉光'])]:
        _put(t,glare.inputs[k],v)
    diffused=mix('ADD',1.,plain.outputs[0],glare.outputs['Glare'],'散射',5,2)
    image=gate(p['辉光'],plain.outputs[0],diffused,'辉光开关',6,1)
    lum=node('CompositorNodeRGBToBW','线性亮度',7,1)
    _put(t,lum.inputs[0],image)
    y=lum.outputs[0]
    blend=node('ShaderNodeMapRange','明暗分区',8,2)
    blend.interpolation_type='SMOOTHSTEP'
    for i,v in enumerate([y,.042,.64,0.,1.]):_put(t,blend.inputs[i],v)
    tint=mix('MIX',blend.outputs[0],p['暗部'],p['亮部'],'分区色彩',9,2)
    # Gently return intense specular highlights to neutral. Unbounded shoulder,
    # continuous slope at 1, no per-channel clipping or transfer function.
    peak=calc('SUBTRACT',y,1.,'亮度余量',8,0)
    e=calc('MAXIMUM',peak,0.,'保护区',9,0)
    den=calc('ADD',e,1.,'高光保护',10,0)
    neutral=calc('DIVIDE',1.,den,'着色权重',11,0)
    tinted=mix('MULTIPLY',neutral,image,tint,'调色',12,2)
    shoulder=calc('MULTIPLY',e,.085,'肩部过渡',10,-1)
    shoulder=calc('MULTIPLY',shoulder,e,'柔和高光',11,-1)
    shoulder=calc('DIVIDE',shoulder,den,'高光范围',12,-1)
    shoulder=calc('ADD',shoulder,1.,'增益分母',13,-1)
    scale=calc('INVERSE_SQRT',shoulder,None,'高光增益',14,-1)
    grade=mix('MULTIPLY',1.,tinted,scale,'压缩亮部',15,2)
    image=mix('MIX',p['调色'],image,grade,'调色强度',16,2)

    coords=node('CompositorNodeImageCoordinates','坐标',6,-2)
    _put(t,coords.inputs[0],src)
    info=node('CompositorNodeImageInfo','画幅',4,-3)
    _put(t,info.inputs[0],src)
    xy=node('ShaderNodeVectorMath','像素中心',5,-4)
    xy.operation='ADD'
    _put(t,xy.inputs[0],coords.outputs['Pixel'])
    _put(t,xy.inputs[1],(.5,.5,0.))
    uv=node('ShaderNodeVectorMath','归一坐标',6,-4)
    uv.operation='DIVIDE'
    _put(t,uv.inputs[0],xy.outputs[0])
    _put(t,uv.inputs[1],info.outputs['Resolution'])
    center=node('ShaderNodeVectorMath','光轴',7,-2)
    center.operation='SUBTRACT'
    _put(t,center.inputs[0],uv.outputs[0])
    _put(t,center.inputs[1],(.5,.5,0.))
    radius=node('ShaderNodeVectorMath','离轴距离',8,-2)
    radius.operation='DOT_PRODUCT'
    for i in (0,1):_put(t,radius.inputs[i],center.outputs[0])
    r=radius.outputs[1]
    edge=calc('MULTIPLY',r,r,'径向衰减',9,-2)
    gain=calc('MULTIPLY_ADD',edge,-3.25,'透光率',10,-2)
    gain.node.inputs[2].default_value=1.
    gain.node.use_clamp=True
    image=mix('MULTIPLY',p['暗角'],image,gain,'镜头暗角',17,2)
    noise=node('ShaderNodeTexWhiteNoise','逐帧细颗粒',9,-3)
    noise.noise_dimensions='4D'
    _put(t,noise.inputs['Vector'],coords.outputs['Pixel'])
    _put(t,noise.inputs['W'],node('CompositorNodeSceneTime','帧',8,-3).outputs['Frame'])
    grain=calc('MULTIPLY_ADD',noise.outputs[0],.072,'中性颗粒',10,-3)
    grain.node.inputs[2].default_value=.964
    image=mix('MULTIPLY',p['颗粒'],image,grain,'颗粒强度',18,2)
    restore=node('CompositorNodeSetAlpha','恢复原透明度',19,2)
    restore.inputs['Type'].default_value='Replace Alpha'
    _put(t,restore.inputs[0],image)
    _put(t,restore.inputs[1],parts.outputs['Alpha'])
    premul=node('CompositorNodePremulKey','预乘色',20,2)
    premul.inputs['Type'].default_value='To Premultiplied'
    _put(t,premul.inputs[0],restore.outputs[0])
    _put(t,node('NodeGroupOutput','输出',21,2).inputs[0],premul.outputs[0])
    t['pvcs_initial']=_stamp(t)
    return t


def _stamp(t):
    # Restore a shared tree only if our local copy and the original still agree.
    # Ignore UI selection changes. Keep local edits to nodes, sockets and wiring.
    def value(v):
        if isinstance(v,bpy.types.ID):return v.name_full
        if isinstance(v,(int,str,float,bool,type(None))):return v
        try:return tuple(v)
        except TypeError:return str(v)
    rows=[]
    for n in t.nodes:
        props=[(k.identifier,value(getattr(n,k.identifier))) for k in n.bl_rna.properties
               if k.identifier not in ('select','dimensions','location_absolute','rna_type','parent')
               and k.type in ('BOOLEAN','INT','FLOAT','STRING','ENUM')]
        pins=[(v.identifier,value(getattr(v,'default_value',None))) for v in (*n.inputs,*n.outputs)]
        refs=[(k,value(getattr(n,k))) for k in ('image','node_tree','scene','texture','mask','clip') if hasattr(n,k)]
        # Nested editable settings are deliberately conservative. Never switch
        # back to a different copy when these cannot be fully compared.
        nested=any(hasattr(n,key) for key in ('mapping','color_ramp','file_output_items','curve'))
        tag=t.name_full if (nested or len(n.keys())) else ''
        rows.append((n.bl_idname,props,pins,refs,sorted(n.keys()),tag))
    rows.extend(sorted((l.from_node.name,l.from_socket.identifier,l.to_node.name,l.to_socket.identifier,l.is_muted)
                       for l in t.links))
    rows.extend((q.name,q.identifier,q.in_out,value(getattr(q,'default_value',None)))
                for q in t.interface.items_tree if q.item_type=='SOCKET')
    return str(zlib.crc32(repr(rows).encode('utf-8')))


def _find(s):
    return [(e,n) for e in s.compositor_effects if e.node_group for n in e.node_group.nodes
            if n.type=='GROUP' and n.get(_MARK) and n.node_tree and n.node_tree.get(_MARK)]


def _output(t):
    out=next((n for n in t.nodes if n.type=='GROUP_OUTPUT' and n.is_active_output),None)
    if out is not None:
        return next((i for i in out.inputs if i.type=='RGBA'),None)


def _local(effect):
    t=effect.node_group
    if t.users>1 or t.library:
        original=t
        t=original.copy()
        effect.node_group=t
        if 'pvcs_original' not in t and not original.animation_data:
            t['pvcs_original']=original
            t['pvcs_stamp']=_stamp(t)
    return t


def _base(s):
    t=bpy.data.node_groups.new('PV Studio • 场景','CompositorNodeTree')
    t.allow_usage_in_scene_compositor_effect=True
    t.interface.new_socket(name='Image',in_out='OUTPUT',socket_type='NodeSocketColor')
    src=t.nodes.new('CompositorNodeRLayers')
    src.scene=s
    src.layer=next((v.name for v in s.view_layers if v.use),s.view_layers[0].name)
    end=t.nodes.new('NodeGroupOutput')
    end.location=(680,0)
    t.links.new(src.outputs['Image'],end.inputs[0])
    effect=s.compositor_effects.new('PV Studio')
    effect.node_group=t
    t[_MARK]=src.layer
    t['pvcs_base']=_stamp(t)
    t['pvcs_composite_before']=s.render.use_compositing
    return effect


def apply(scene, *, palette='NEUTRAL', amount=.7, bloom=.12, vignette=.1, fringe=0., grain=0.):
    """Adjust this scene's final image, leaving other outputs and scenes alone."""
    values=(amount,bloom,vignette,fringe,grain)
    if palette not in _PALETTES or not all(math.isfinite(v) and 0<=v<=1 for v in values):
        return _status(False,'请选择有效色调，参数范围为 0 到 1')
    found=_find(scene)
    if len(found)>1:
        return _status(False,'存在多个后期组，请先确认要保留哪一个')
    if found:
        effect,old=found[0]
        name=old.name
        t=_local(effect)
        n=t.nodes[name]
        msg='已更新镜头后期'
    else:
        effect=next((e for e in reversed(list(scene.compositor_effects)) if e.node_group and e.enable_for_render),None)
        if effect:
            pin=_output(effect.node_group)
            if not scene.render.use_compositing:
                return _status(False,'现有合成已禁用，请先确认原合成链可以启用')
            if not pin or not pin.is_linked or pin.links[0].is_muted:
                return _status(False,'原合成器未连接有效图像，已保留原设置')
        else:
            effect=_base(scene)
        t=_local(effect)
        pin=_output(t)
        source=pin.links[0].from_socket
        n=t.nodes.new('CompositorNodeGroup')
        n.name=n.label='PV Studio • 镜头后期'
        n.node_tree=_group()
        n[_MARK]=True
        n.width=210
        n.location=(pin.node.location.x-250,pin.node.location.y-230)
        t.links.new(source,n.inputs[0])
        t.links.new(n.outputs[0],pin)
        scene.render.use_compositing=True
        msg='已添加镜头后期'
    for i,v in enumerate((amount,*_PALETTES[palette],bloom,vignette,fringe,grain),1):
        if not n.inputs[i].is_linked:n.inputs[i].default_value=v
    t.update_tag()
    return _status(True,msg)


def remove(scene):
    found=_find(scene)
    if len(found)!=1:return _status(False,'未找到唯一的镜头后期组')
    effect,n=found[0]
    if not n.inputs[0].is_linked or any(v.is_linked for v in list(n.inputs)[1:]):
        return _status(False,'节点已手动重接，保留当前合成')
    name=n.name
    t=_local(effect)
    n=t.nodes[name]
    source=n.inputs[0].links[0].from_socket
    targets=[l.to_socket for l in n.outputs[0].links]
    group=n.node_tree
    for dest in targets:t.links.new(source,dest)
    t.nodes.remove(n)
    if group.users==0:
        if group.get('pvcs_initial')==_stamp(group) and not group.animation_data:
            bpy.data.node_groups.remove(group)
        else:
            group.use_fake_user=True
    if 'pvcs_original' in t:
        original=t.get('pvcs_original')
        stamp=t.get('pvcs_stamp')
        del t['pvcs_original'],t['pvcs_stamp']
        if (original and not t.animation_data and not original.animation_data
                and stamp==_stamp(t)==_stamp(original)):
            effect.node_group=original
            if not t.users:bpy.data.node_groups.remove(t)
            return _status(True,'已移除镜头后期并恢复共享合成')

    if (t.get(_MARK) and t.get('pvcs_base')==_stamp(t) and len(t.nodes)==2 and len(t.links)==1 and not t.animation_data and
            source.node.type=='R_LAYERS' and source.node.layer==t[_MARK] and source.node.scene==scene and
            source.name=='Image' and len(targets)==1 and targets[0]==_output(t) and len(t.interface.items_tree)==1):
        previous=t['pvcs_composite_before']
        scene.compositor_effects.remove(effect)
        if not t.users:bpy.data.node_groups.remove(t)
        if not scene.compositor_effects:scene.render.use_compositing=previous
    return _status(True,'已移除镜头后期')
