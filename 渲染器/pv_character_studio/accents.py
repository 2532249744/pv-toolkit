"""Optional, separate outline shells and sparse, soft airborne highlights."""
import math
import random

import bpy
from mathutils import Vector

_TAG = 'pvcs_accents'
_COLORS = {
    'NEUTRAL': ((.031, .026, .051), (.92, .79, .66)),
    'WINE': ((.063, .014, .037), (1.0, .47, .56)),
    'EMBER': ((.071, .023, .012), (1.0, .46, .16)),
}
# Relative widths and a small, linear-light local tint. Eyes, expression
# overlays and gauze are intentionally absent from the shell.
_INK = {
    'FACE': (.32, (.135, .041, .031)),
    'SKIN': (.47, (.090, .026, .021)),
    'HAIR': (.88, (.006, .002, .012)),
    'CLOTH': (1., (0., 0., 0.)),
    'SATIN': (.69, (.029, .009, .022)),
    'LEATHER': (.86, (.009, .006, .010)),
    'METAL': (.57, (.037, .032, .022)),
    'GEM': (.36, (.042, .018, .054)),
    'GENERIC': (1., (0., 0., 0.)),
}
_WIDTH = 'PVCS.InkWeight'
_TINT = 'PVCS.InkTint'
_SUN = 'PVCS.InkLight'


def _mark(block, kind):
    block['pvcs_generated'] = True
    block[_TAG] = kind
    return block


def _ours(scene):
    return [c for c in scene.collection.children if c.get(_TAG) == 'accents']


def _clear(scene, groups):
    # Collect only IDs belonging to these effects. Never purge unrelated orphans.
    for group in groups:
        if group.users > 1:
            scene.collection.children.unlink(group)
            continue
        meshes, graphs, mats = set(), set(), set()
        for ob in list(group.objects):
            if ob.get(_TAG) not in ('outline', 'dust'):
                continue
            group.objects.unlink(ob)
            if ob.users:
                continue
            if ob.type == 'MESH' and ob.data.get(_TAG) == 'mesh':
                meshes.add(ob.data)
                mats.update(m for m in ob.data.materials if m and m.get(_TAG) == 'material')
            for mod in ob.modifiers:
                if mod.type == 'NODES' and mod.node_group and mod.node_group.get(_TAG) == 'graph':
                    graphs.add(mod.node_group)
            bpy.data.objects.remove(ob)
        for store, ids in ((bpy.data.node_groups,graphs),(bpy.data.meshes,meshes),
                           (bpy.data.materials,mats)):
            for block in ids:
                if block.users == 0:
                    store.remove(block)
        if group.objects or group.children:
            # The user may have linked additional content since the last run.
            del group[_TAG]
            group.pop('pvcs_generated', None)
        else:
            scene.collection.children.unlink(group)
            if group.users == 0:
                bpy.data.collections.remove(group)


def remove(scene):
    groups = _ours(scene)
    _clear(scene, groups)
    return dict(changed=bool(groups), message='已移除描边及微尘' if groups else '描边及微尘已关闭')


def _object(group, name, kind):
    me = _mark(bpy.data.meshes.new(name), 'mesh')
    ob = _mark(bpy.data.objects.new(name, me), kind)
    group.objects.link(ob)
    ob.hide_select = True
    ob.visible_shadow = ob.visible_diffuse = ob.visible_glossy = False
    return ob


def _node(tree, kind, xy, **values):
    n = tree.nodes.new(kind)
    n.location = xy
    for key, value in values.items():
        setattr(n,key,value)
    return n


def _material(name, color, intensity=None):
    m = _mark(bpy.data.materials.new(name), 'material')
    m.use_backface_culling = True
    m.use_backface_culling_shadow = True
    m.use_transparent_shadow = True
    m.diffuse_color = (*color,1.)
    t = m.node_tree
    t.nodes.clear()
    link=t.links.new
    out=_node(t,'ShaderNodeOutputMaterial',(760,0))
    mix=_node(t,'ShaderNodeMixShader',(540,0))
    emission=_node(t,'ShaderNodeEmission',(300,-150))
    emission.inputs[0].default_value=(*color,1.)
    clear=_node(t,'ShaderNodeBsdfTransparent',(300,30))
    geo=_node(t,'ShaderNodeNewGeometry',(-680,0))
    light=_node(t,'ShaderNodeLightPath',(-680,390))
    # Camera rays only. The inverted shell must never cast a second shadow.
    visible=_node(t,'ShaderNodeMath',(-400,310),operation='SUBTRACT',use_clamp=True)
    link(light.outputs['Is Camera Ray'],visible.inputs[0])
    link(geo.outputs['Backfacing'],visible.inputs[1])
    alpha=visible.outputs[0]
    if intensity is None:
        tint=_node(t,'ShaderNodeAttribute',(-150,-350),attribute_name=_TINT)
        link(tint.outputs['Color'],emission.inputs['Color'])
        sun=_node(t,'ShaderNodeAttribute',(-400,-100),attribute_name=_SUN)
        value=_node(t,'ShaderNodeMapRange',(-150,-110))
        for pin,number in zip(value.inputs[1:5],(0.,1.,.84,1.48)):
            pin.default_value=number
        link(sun.outputs['Fac'],value.inputs[0])
        link(value.outputs[0],emission.inputs['Strength'])
    else:
        m.surface_render_method='BLENDED'
        dot=_node(t,'ShaderNodeVectorMath',(-420,-60),operation='DOT_PRODUCT')
        link(geo.outputs['Normal'],dot.inputs[0])
        link(geo.outputs['Incoming'],dot.inputs[1])
        fade=_node(t,'ShaderNodeMapRange',(-190,-60),interpolation_type='SMOOTHSTEP')
        link(dot.outputs[1],fade.inputs[0])
        fade.inputs[1].default_value=.22
        fade.inputs[4].default_value=.46*intensity
        mask=_node(t,'ShaderNodeMath',(50,180),operation='MULTIPLY')
        link(alpha,mask.inputs[0])
        link(fade.outputs[0],mask.inputs[1])
        alpha=mask.outputs[0]
        emission.inputs['Strength'].default_value=1.65
    link(alpha,mix.inputs[0])
    link(clear.outputs[0],mix.inputs[1])
    link(emission.outputs[0],mix.inputs[2])
    link(mix.outputs[0],out.inputs[0])
    return m


def _transparent(m):
    if not m:
        return False
    if m.diffuse_color[3]<.999 or m.surface_render_method=='BLENDED':
        return True
    seen=set()
    pending=[m.node_tree]
    while pending:
        tree=pending.pop()
        if tree is None or tree in seen:
            continue
        seen.add(tree)
        for n in tree.nodes:
            if n.type=='GROUP':
                pending.append(n.node_tree)
            if n.type in {'BSDF_TRANSPARENT','HOLDOUT','BSDF_GLASS','BSDF_REFRACTION'}:
                return True
            pin=n.inputs.get('Alpha')
            if pin and (pin.is_linked or (pin.type=='VALUE' and pin.default_value<.999)):
                return True
    return False


def _key_axis(scene,center,front):
    # Sample the light direction without retaining an object reference. The
    # studio rig can then be removed independently of any surviving shells.
    lamps=[o for o in scene.objects if o.type=='LIGHT' and not o.hide_render
           and o.data.energy>0 and ('主光' in o.name or 'key' in o.name.lower()
                                     or o.name.startswith('PVCS • 柔光主灯'))]
    for ob in sorted(lamps,key=lambda o:not o.name.startswith('PVCS • 柔光主灯')):
        axis=(ob.matrix_world.col[2].xyz if ob.data.type=='SUN'
              else ob.matrix_world.translation-center)
        if axis.length>1.e-6:
            return axis.normalized()
    f=Vector(front)
    f.z=0.
    if f.length<1.e-6:
        f=Vector((0,-1,0))
    f.normalize()
    return (f*1.03-Vector((-f.y,f.x,0))*.83+Vector((0,0,1.02))).normalized()


def _shell(group, src, mat, profiles, h, strength, axis):
    ob=_object(group,'PVCS • 细描边 • '+src.name,'outline')
    ob.data.materials.append(mat)
    t=_mark(bpy.data.node_groups.new(ob.name,'GeometryNodeTree'),'graph')
    ob.modifiers.new('PVCS • 细描边','NODES').node_group=t
    t.interface.new_socket(name='Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
    link=t.links.new
    source=_node(t,'GeometryNodeObjectInfo',(-1080,420),transform_space='RELATIVE')
    source.inputs['Object'].default_value=src
    shape=source.outputs['Geometry']
    # Capture on the face domain before replacing materials. This remains
    # valid for animated separate meshes as well as a single skinned mesh.
    idx=_node(t,'GeometryNodeInputMaterialIndex',(-1600,820))
    def table(kind,x,values):
        n=_node(t,'GeometryNodeIndexSwitch',(x,1000),data_type=kind)
        link(idx.outputs[0],n.inputs['Index'])
        while len(n.index_switch_items)<len(values):
            n.index_switch_items.new()
        for i,v in enumerate(values):
            n.inputs[i+1].default_value=v
        return n.outputs[0]
    def store(geo,field,kind,name,domain,x):
        n=_node(t,'GeometryNodeStoreNamedAttribute',(x,440),data_type=kind,domain=domain)
        n.inputs['Name'].default_value=name
        link(geo,n.inputs['Geometry'])
        link(field,n.inputs['Value'])
        return n.outputs[0]
    weights=table('FLOAT',-1370,[w for w,c in profiles])
    colors=table('RGBA',-1140,[c for w,c in profiles])
    shape=store(shape,weights,'FLOAT',_WIDTH,'FACE',-850)
    shape=store(shape,colors,'FLOAT_COLOR',_TINT,'FACE',-600)
    weight=_node(t,'GeometryNodeInputNamedAttribute',(-560,850),data_type='FLOAT')
    weight.inputs['Name'].default_value=_WIDTH
    omit=_node(t,'ShaderNodeMath',(-300,840),operation='LESS_THAN')
    link(weight.outputs[0],omit.inputs[0])
    omit.inputs[1].default_value=.01
    delete=_node(t,'GeometryNodeDeleteGeometry',(-320,440),domain='FACE')
    link(shape,delete.inputs['Geometry'])
    link(omit.outputs[0],delete.inputs['Selection'])
    shape=delete.outputs[0]
    active=_node(t,'GeometryNodeInputActiveCamera',(-1120,-150)).outputs[0]
    cam=_node(t,'GeometryNodeCameraInfo',(-850,-310))
    location=_node(t,'GeometryNodeObjectInfo',(-850,-30),transform_space='RELATIVE')
    link(active,cam.inputs['Camera'])
    link(active,location.inputs['Object'])
    position=_node(t,'GeometryNodeInputPosition',(-850,100))
    d=_node(t,'ShaderNodeVectorMath',(-640,-30),operation='DISTANCE')
    link(position.outputs[0],d.inputs[0])
    link(location.outputs['Location'],d.inputs[1])
    def math_node(x,op,a,b):
        n=_node(t,'ShaderNodeMath',(x,-220),operation=op)
        for p,q in zip(n.inputs,(a,b)):
            if isinstance(q,bpy.types.NodeSocket):
                link(q,p)
            else:
                p.default_value=q
        return n.outputs[0]
    # World-space width follows camera distance, with near and far guards.
    angle=math_node(-440,'DIVIDE',d.outputs[1],cam.outputs['Focal Length'])
    span=math_node(-240,'MULTIPLY',angle,36.)
    sw=_node(t,'GeometryNodeSwitch',(-35,-200),input_type='FLOAT')
    link(cam.outputs['Is Orthographic'],sw.inputs['Switch'])
    link(span,sw.inputs['False'])
    link(cam.outputs['Orthographic Scale'],sw.inputs['True'])
    width=_node(t,'ShaderNodeMapRange',(160,-210))
    link(sw.outputs[0],width.inputs[0])
    for pin,val in zip(width.inputs[1:5],(.18*h,1.65*h,.00016*h*strength,.00086*h*strength)):
        pin.default_value=val
    normal=_node(t,'GeometryNodeInputNormal',(-50,120))
    dot=_node(t,'ShaderNodeVectorMath',(160,190),operation='DOT_PRODUCT')
    link(normal.outputs[0],dot.inputs[0])
    dot.inputs[1].default_value=axis
    sun=_node(t,'ShaderNodeMapRange',(390,210),interpolation_type='SMOOTHSTEP')
    link(dot.outputs[1],sun.inputs[0])
    sun.inputs[1].default_value=-.12
    sun.inputs[2].default_value=.79
    shape=store(shape,sun.outputs[0],'FLOAT',_SUN,'POINT',650)
    # Taper exposed edges at cutouts, notably the openings for eyes and lips.
    adj=_node(t,'GeometryNodeInputMeshVertexNeighbors',(160,-600))
    border=_node(t,'ShaderNodeMath',(390,-610),operation='GREATER_THAN')
    link(adj.outputs['Vertex Count'],border.inputs[0])
    link(adj.outputs['Face Count'],border.inputs[1])
    fade=_node(t,'ShaderNodeMapRange',(630,135))
    link(sun.outputs[0],fade.inputs[0])
    fade.inputs[3].default_value=1.
    fade.inputs[4].default_value=.23
    taper=_node(t,'ShaderNodeMapRange',(630,-560))
    link(border.outputs[0],taper.inputs[0])
    taper.inputs[3].default_value=1.
    taper.inputs[4].default_value=.18
    gauge=math_node(430,'MULTIPLY',width.outputs[0],weight.outputs[0])
    lit=math_node(850,'MULTIPLY',gauge,fade.outputs[0])
    final=math_node(1050,'MULTIPLY',lit,taper.outputs[0])
    offset=_node(t,'ShaderNodeVectorMath',(1260,10),operation='SCALE')
    link(normal.outputs[0],offset.inputs[0])
    link(final,offset.inputs['Scale'])
    # Narrow triangles can turn inside out when neighbouring vertices have
    # different ink widths. Capture the deformed face direction each frame
    # and cull only inverted shell faces before the intended winding flip.
    original=_node(t,'GeometryNodeCaptureAttribute',(1030,440),domain='FACE')
    original.capture_items.new('VECTOR','偏移前面法线')
    link(shape,original.inputs['Geometry'])
    link(normal.outputs['True Normal'],original.inputs['偏移前面法线'])
    move=_node(t,'GeometryNodeSetPosition',(1480,420))
    link(original.outputs['Geometry'],move.inputs[0])
    link(offset.outputs[0],move.inputs['Offset'])
    agreement=_node(t,'ShaderNodeVectorMath',(1480,90),operation='DOT_PRODUCT')
    link(original.outputs['偏移前面法线'],agreement.inputs[0])
    link(normal.outputs['True Normal'],agreement.inputs[1])
    inverted=_node(t,'ShaderNodeMath',(1690,90),operation='LESS_THAN')
    link(agreement.outputs['Value'],inverted.inputs[0])
    inverted.inputs[1].default_value=0.
    clean=_node(t,'GeometryNodeDeleteGeometry',(1900,420),domain='FACE')
    link(move.outputs[0],clean.inputs['Geometry'])
    link(inverted.outputs[0],clean.inputs['Selection'])
    flip=_node(t,'GeometryNodeFlipFaces',(2110,420))
    link(clean.outputs[0],flip.inputs[0])
    assign=_node(t,'GeometryNodeSetMaterial',(2320,420))
    assign.inputs['Material'].default_value=mat
    link(flip.outputs[0],assign.inputs[0])
    link(assign.outputs[0],_node(t,'NodeGroupOutput',(2540,420)).inputs[0])


def _dust(group, center, h, front, amount, color):
    ob=_object(group,'PVCS • 浮尘','dust')
    ob.data.materials.append(_material('PVCS • 柔光微尘',color,amount))
    forward=Vector(front)
    forward.z=0.
    if forward.length<1.e-6:
        forward=Vector((0,-1,0))
    forward.normalize()
    side=Vector((-forward.y,forward.x,0))
    rng=random.Random(7308)
    verts,faces=[],[]
    for j in range(42):
        near=j<7
        x=rng.uniform(.13 if near else .095,.47)*(-1 if j%2 else 1)
        y=rng.uniform(.22,.39) if near else rng.uniform(-.5,.04)
        z=rng.uniform(-.48,.55)
        c=center+h*(side*x+forward*y+Vector((0,0,z)))
        radius=h*rng.uniform(.0028,.0052) if near else h*rng.uniform(.00045,.00135)
        first=len(verts)
        verts.extend(c+Vector(v)*radius for v in ((0,0,1),(0,0,-1)))
        for k in range(8):
            theta=math.pi*k/4
            verts.append(c+radius*Vector((math.cos(theta),math.sin(theta),0)))
            i=first+2+k
            nxt=first+2+(k+1)%8
            faces.extend(((first,i,nxt),(first+1,nxt,i)))
    ob.data.from_pydata(verts,[],faces)
    ob.data.polygons.foreach_set('use_smooth',[True]*len(faces))
    ob.data.update()
    for axis,expr in ((0,'sin(frame*.032)'),(2,'sin(frame*.021-.9)')):
        ob.driver_add('location',axis).driver.expression=f'{.011*h:.9g}*{expr}'


def apply(scene, objects, info, *, palette='NEUTRAL', outline=0., dust=0., front=(0,-1,0), classified_only=False):
    outline,dust=[max(0.,min(1.,float(v))) for v in (outline,dust)]
    if not (outline or dust):
        return remove(scene)
    get=info.get if hasattr(info,'get') else lambda k:getattr(info,k)
    h=float(get('height'))
    center=Vector(get('center'))
    if not math.isfinite(h) or h<=0 or not all(math.isfinite(v) for v in center):
        raise ValueError('请检查角色高度和中心坐标。')
    ink,glow=_COLORS.get(palette,_COLORS['NEUTRAL'])
    old=_ours(scene)
    group=_mark(bpy.data.collections.new('PVCS • 描边与微尘'),'accents')
    scene.collection.children.link(group)
    count=skipped=0
    try:
        mat=None
        if outline:
            sources=[o for o in dict.fromkeys(objects) if o.type=='MESH' and not o.hide_render
                     and not o.get('pvcs_generated') and o.name in scene.objects]
            tagged=classified_only or any(slot.material and 'pvcs_role' in slot.material
                       for src in sources for slot in src.material_slots)
            axis=_key_axis(scene,center,front)
            for src in sources:
                profiles=[]
                for m in [slot.material for slot in src.material_slots] or [None]:
                    role=(m.get('pvcs_role') if m else None) if tagged else 'GENERIC'
                    w,tint=_INK.get(role,(0.,(0.,0.,0.)))
                    if _transparent(m):
                        w=0.
                    profiles.append((w,(*(a+b for a,b in zip(ink,tint)),1.)))
                    skipped+=int(not w)
                if not any(w for w,c in profiles):
                    continue
                if mat is None:
                    mat=_material('PVCS • 彩墨',ink)
                _shell(group,src,mat,profiles,h,outline,axis)
                count+=1
        if dust:
            _dust(group,center,h,front,dust,glow)
    except Exception:
        _clear(scene,[group])
        raise
    _clear(scene,old)
    if not count and not dust:
        _clear(scene,[group])
    return dict(changed=bool(old or count or dust),outlines=count,skipped=skipped,
                message=f'细描边 {count} 个，保护或跳过材质槽 {skipped} 个，微尘{"开" if dust else "关"}')
