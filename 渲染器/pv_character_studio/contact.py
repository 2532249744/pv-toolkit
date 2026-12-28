"""Bounded ambient occlusion on a private PVCS colour branch only."""
from math import isfinite

import bpy


# Radius in character heights, peak mix. Hair and cloth accept wider contacts.
_PROFILE = {
    'FACE': (.006, .30), 'SKIN': (.010, .43), 'HAIR': (.014, .67),
    'CLOTH': (.019, .83), 'SATIN': (.013, .59),
    'LEATHER': (.012, .62), 'METAL': (.008, .36),
}
_TAG = 'pvcs_contact'


def _result(changed, message):
    return dict(changed=changed, message=message)


def _source(pin):
    if pin and len(pin.links)==1 and pin.links[0].is_valid:
        return pin.links[0].from_socket
    return None


def _branch(m):
    """Accept the one direct, opaque terminal created by surfaces.enhance."""
    if not m or m.library or not m.node_tree or m.surface_render_method=='BLENDED':
        return None
    if m.diffuse_color[3]<.999:
        return None
    layers=[n for n in m.node_tree.nodes if n.type=='GROUP' and n.node_tree
            and n.node_tree.get('pvcs_generated')]
    ends=[n for n in m.node_tree.nodes if n.type=='OUTPUT_MATERIAL' and n.is_active_output]
    if len(layers)!=1 or len(ends)!=1:
        return None
    layer=layers[0]
    tree=layer.node_tree
    if (layer.mute or tree.library or tree.users!=1 or not layer.label.startswith('PVCS • ')
            or '原色' not in layer.inputs or '强度' not in layer.inputs
            or '着色' not in layer.outputs):
        return None
    closure=_source(ends[0].inputs.get('Surface'))
    visited=set()
    while closure and closure.node.type=='REROUTE':
        if closure.node in visited:
            return None
        visited.add(closure.node)
        closure=_source(closure.node.inputs[0])
    if not closure or closure.node.mute:
        return None
    n=closure.node
    if n.type=='BSDF_PRINCIPLED':
        alpha=n.inputs['Alpha']
        transmission=n.inputs['Transmission Weight']
        if (alpha.is_linked or alpha.default_value<.999 or transmission.is_linked
                or transmission.default_value>.001):
            return None
        colour=n.inputs['Base Color']
    elif n.type=='EMISSION':
        # Opaque cel materials often use a unit emission terminal. Leave
        # animated / hot emitters and mixed transparent closures alone.
        gain=n.inputs['Strength']
        if gain.is_linked or not 0.<gain.default_value<=1.001:
            return None
        colour=n.inputs['Color']
    else:
        return None
    if _source(colour)!=layer.outputs['着色']:
        return None
    ends=[q for q in tree.nodes if q.type=='GROUP_OUTPUT' and q.is_active_output]
    if len(ends)!=1:
        return None
    source=_source(ends[0].inputs.get('着色'))
    if not source or source.node.type!='MIX_RGB' or source.node.label!='保留原色':
        return None
    target=source.node.inputs[2]
    if not _source(target):
        return None
    return tree,target


def _available():
    scene=bpy.context.scene
    if scene is None or not hasattr(bpy.types,'ShaderNodeAmbientOcclusion'):
        return False
    if scene.render.engine=='BLENDER_EEVEE':
        return True
    if scene.render.engine!='CYCLES' or not hasattr(scene,'cycles'):
        return False
    if scene.cycles.device=='GPU' and scene.cycles.shading_system:
        return False
    # Exclude shadow-caustic setups, where the occlusion shader can be invalid.
    return not any(o.type=='LIGHT' and not o.hide_render
                   and getattr(getattr(o.data,'cycles',None),'is_caustics_light',False)
                   for o in scene.objects)


def apply(material, role, *, height, strength=.25):
    """Insert a short-range filter, preserving both the input and global bypass."""
    if role not in _PROFILE or not material or material.get('pvcs_role',role)!=role:
        return _result(False,'此部位保留原有明暗')
    if not isfinite(height) or height<=0 or not isfinite(strength):
        return _result(False,'接触距离或强度无效')
    branch=_branch(material)
    if not branch:
        return _result(False,'未找到独立的不透明角色增强层')
    tree,target=branch
    radius,amount=_PROFILE[role]
    radius*=height
    amount*=min(1.,max(0.,strength))
    available=_available()
    previous={n[_TAG]:n for n in tree.nodes if _TAG in n}
    if previous:
        blend=previous.get('blend')
        if (not blend or _source(target)!=blend.outputs[0] or not _source(blend.inputs[1])
                or not {'ao','guard'}<=previous.keys()
                or any(link.to_socket!=target and link.to_node not in previous.values()
                       for n in previous.values() for pin in n.outputs for link in pin.links)):
            return _result(False,'保留手工修改的接触层')
        if not amount or not available:
            tree.links.new(_source(blend.inputs[1]),target)
            for n in previous.values():
                tree.nodes.remove(n)
            return _result(True,'已关闭接触暗部')
        distance=previous['ao'].inputs['Distance']
        mix=previous['guard'].inputs[3]
        if abs(distance.default_value-radius)<1.e-7 and abs(mix.default_value-amount)<1.e-7:
            return _result(False,'已应用相同接触参数')
        distance.default_value=radius
        mix.default_value=amount
        return _result(True,'已更新接触暗部')
    if not available or not amount:
        return _result(False,'当前渲染配置或强度已关闭接触暗部')

    original=_source(target)
    x=target.node.location.x
    y=min(n.location.y for n in tree.nodes)-460.
    made=[]

    def add(kind, key, label, column, row=0, **attrs):
        n=tree.nodes.new(kind)
        made.append(n)
        n[_TAG]=key
        n.label=label
        n.location=(x+(column-5)*218,y-row*356)
        n.select=False
        for attr,value in attrs.items():
            setattr(n,attr,value)
        return n

    link=tree.links.new
    try:
        ao=add('ShaderNodeAmbientOcclusion','ao','短程接触',1,1)
        ao.samples=4
        ao.only_local=False
        ao.inside=False
        ao.inputs['Distance'].default_value=radius
        shade=add('ShaderNodeMapRange','shade','柔化接触',2,1,interpolation_type='SMOOTHSTEP')
        link(ao.outputs['AO'],shade.inputs[0])
        for pin,value in zip(shade.inputs[1:5],(.17,.985,1.,0.)):
            pin.default_value=value
        # Protect saturated as well as white highlights in linear colour.
        split=add('ShaderNodeSeparateColor','rgb','着色通道',0)
        link(original,split.inputs[0])
        peak=split.outputs[0]
        for i in (1,2):
            high=add('ShaderNodeMath','max'+str(i),'亮部峰值',i,operation='MAXIMUM')
            link(peak,high.inputs[0])
            link(split.outputs[i],high.inputs[1])
            peak=high.outputs[0]
        guard=add('ShaderNodeMapRange','guard','亮部保护',3,interpolation_type='SMOOTHSTEP')
        link(peak,guard.inputs[0])
        for pin,value in zip(guard.inputs[1:5],(.50,1.,amount,0.)):
            pin.default_value=value
        mask=add('ShaderNodeMath','mask','受保护的接触强度',3,1,operation='MULTIPLY',use_clamp=True)
        link(guard.outputs[0],mask.inputs[0])
        link(shade.outputs[0],mask.inputs[1])
        blend=add('ShaderNodeMixRGB','blend','接触暗部',4,blend_type='MULTIPLY')
        link(mask.outputs[0],blend.inputs[0])
        link(original,blend.inputs[1])
        blend.inputs[2].default_value=(.32,.23,.18,1.) if role in ('FACE','SKIN') else (.17,.19,.24,1.)
        link(blend.outputs[0],target)
        if _source(target)!=blend.outputs[0] or any(not l.is_valid for n in made for p in n.inputs for l in p.links):
            raise ValueError('无效的着色连接')
    except (RuntimeError,ValueError,KeyError,TypeError,AttributeError):
        for n in made:
            tree.nodes.remove(n)
        if _source(target)!=original:
            link(original,target)
        return _result(False,'当前节点不支持接触暗部，保留原着色')
    return _result(True,'已添加短程接触暗部')
