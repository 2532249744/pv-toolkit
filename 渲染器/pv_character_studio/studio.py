"""Height-relative portrait lights and a seamless studio sweep."""
from array import array
from math import cos, exp, isfinite, pi, sin

import bpy
from mathutils import Vector, Matrix

_OWNER = 'pvcs_studio_owner'
_Z = Vector((0, 0, 1))
_LAMPS=('柔光主灯','反光板','侧后轮廓','眼神灯')
_POWERS=('key_scale','fill_scale','rim_scale','eye_scale')
_SCHEMES={
    'DAWN': ((1.,.83,1.55,1.10),((1.,.845,.715),(.46,.67,1.),(.38,.77,1.),(1.,.93,.80)), -12.),
    'MOON': ((.54, .55,1.92,.86),((.52,.68,1.),(.40,.56,1.),(.34,.77,1.),(.87,.94,1.)), -23.),
    'SUNSET': ((1.26,.78,1.5,.95),((1.,.56,.31),(.43,.55,1.),(1.,.38,.16),(1.,.86,.68)), -32.),
}


def managed_lights(scene, owner):
    """Only private studio lamps. Never take control of an imported rig."""
    if not owner: return []
    return [ob for ob in scene.objects if ob.type=='LIGHT' and _owned(ob,owner)
            and _owned(ob.data,owner) and 'pvcs_lamp' in ob
            and ob.data.users==1 and len(ob.users_scene)==1
            and not ob.library and not ob.data.library]


def sync_lamps(cfg, change='ALL'):
    if not cfg.active or not cfg.owner: return
    scene=cfg.id_data
    if any(s!=scene and s.pvcs.owner==cfg.owner for s in bpy.data.scenes): return
    scheme=_SCHEMES.get(cfg.lamp_look)
    for ob in managed_lights(scene,cfg.owner):
        idx=ob['pvcs_lamp']
        if not 0<=idx<len(_LAMPS): continue
        # Always evaluate relative to the original lamp. Repeated preset
        # changes are reversible and do not accumulate round-off or gain.
        if change in ('ALL','LOOK',_POWERS[idx]):
            scale=getattr(cfg,_POWERS[idx])
            ob.data.energy=ob['pvcs_watts']*scale*(scheme[0][idx] if scheme else 1.)
        if change in ('ALL','LOOK'):
            ob.data.color=scheme[1][idx] if scheme else ob['pvcs_rgb'][:]
        if change in ('ALL','LOOK','angle') and idx!=3:
            pivot=Vector(ob['pvcs_aim'])
            angle=cfg.light_angle+((scheme[2]*pi/180) if scheme and idx==0 else 0.)
            origin=Vector(ob['pvcs_start'])
            ob.location=pivot+Matrix.Rotation(angle,3,'Z')@(origin-pivot) if angle else origin
            ob.rotation_euler=(pivot-ob.location).to_track_quat('-Z','Y').to_euler()
# Key, bounce, rim, backdrop shadow, backdrop glow. Scene-linear RGB.
_PALETTES = {
    'NEUTRAL': ((1.,.88,.76), (.60,.77,1.), (.66,.84,1.),
                (.024,.033,.058), (.20,.27,.36)),
    'WINE': ((1.,.79,.71), (.66,.68,1.), (1.,.39,.56),
             (.044,.012,.035), (.264,.093,.162)),
    'EMBER': ((1.,.77,.58), (.54,.71,1.), (1.,.38,.115),
              (.036,.017,.026), (.256,.104,.065)),
}


def _mark(item, owner):
    item[_OWNER] = owner
    item['pvcs_generated'] = True
    return item


def _owned(item, owner):
    return item and item.get('pvcs_generated') and item.get(_OWNER) == owner


def _groups(scene, owner):
    return [g for g in scene.collection.children if _owned(g, owner)]


def _discard(scene, groups, owner):
    for g in groups:
        # A linked copy of the scene can share this collection and its IDs.
        if g.users > 1:
            scene.collection.children.unlink(g)
            continue
        for ob in list(g.objects):
            if not _owned(ob, owner):
                continue
            g.objects.unlink(ob)
            if ob.users:
                continue
            data = ob.data
            kind = ob.type
            bpy.data.objects.remove(ob)
            if not _owned(data, owner) or data.users:
                continue
            if kind == 'LIGHT':
                bpy.data.lights.remove(data)
            elif kind == 'MESH':
                mats = {m for m in data.materials if _owned(m, owner)}
                bpy.data.meshes.remove(data)
                for mat in mats:
                    if not mat.users:
                        bpy.data.materials.remove(mat)
        if g.objects or g.children:
            del g[_OWNER]
            del g['pvcs_generated']
        else:
            scene.collection.children.unlink(g)
            if not g.users:
                bpy.data.collections.remove(g)


def remove(scene, owner=''):
    groups = _groups(scene, owner)
    _discard(scene, groups, owner)
    return bool(groups)


def _object(group, data):
    ob = _mark(bpy.data.objects.new(data.name, data), group[_OWNER])
    group.objects.link(ob)
    ob.hide_select = True
    return ob


def _area(group, name, position, target, color, h, watts, width, height,
          diffuse=1., specular=.72, shadow=False):
    data = _mark(bpy.data.lights.new('PVCS • '+name, 'AREA'), group[_OWNER])
    ob = _object(group, data)
    ob.location = position
    ob.rotation_euler = (target-position).to_track_quat('-Z','Y').to_euler()
    data.shape = 'RECTANGLE'
    data.size, data.size_y = h*width, h*height
    data.color = color
    data.energy = watts*h*h
    ob['pvcs_lamp']=_LAMPS.index(name)
    ob['pvcs_start']=tuple(position)
    ob['pvcs_aim']=tuple(target)
    ob['pvcs_watts']=float(data.energy)
    ob['pvcs_rgb']=tuple(data.color)
    data.diffuse_factor, data.specular_factor = diffuse, specular
    data.use_shadow = shadow
    if shadow:
        data.use_shadow_jitter = True
    return ob


def _backdrop(group, origin, right, front, h, low, high):
    mesh = _mark(bpy.data.meshes.new('PVCS • 无缝影棚'), group[_OWNER])
    ob = _object(group, mesh)
    ob.location = origin
    ob.scale = (h,h,h)
    ob.visible_shadow = False
    # Floor and curved sweep share vertices, so no horizon seam is visible.
    # Place the entire bend behind the rim light, away from the subject.
    rows = [(-6.,0.),(-2.,0.)] + [(i/16,0.) for i in range(-16,20)]
    for j in range(1,25):
        a = pi*j/48
        rows.append((19/16+.58*sin(a), .58*(1-cos(a))))
    rows += [(.58+19/16, .58+i/16) for i in range(1,41)]
    rows.append((.58+19/16,5.))
    xs = [-6.,-3.] + [i/16 for i in range(-32,33)] + [3.,6.]
    stride = len(xs)
    verts, faces, colors = [], [], array('f')
    for j,(depth,z) in enumerate(rows):
        for i,x in enumerate(xs):
            verts.append(right*x-front*depth+_Z*z)
            if i and j:
                n = j*stride+i
                faces.append((n-stride-1,n-stride,n,n-1))
            # Soft asymmetrical pool of colour behind the shoulders. Contact
            # shading is deliberately broad so moving feet retain real shadows.
            glow = exp(-((x+.22)/1.16)**2-((z-.84)/.91)**2)
            floor = .46+.54*min(1.,max(0.,depth/1.6))
            base = 1.-.17*exp(-(x/.34)**2-(depth/.24)**2)
            colors.extend((*[base*(a+(b-a)*glow*floor) for a,b in zip(low,high)],1.))
    mesh.from_pydata(verts,[],faces)
    mesh.polygons.foreach_set('use_smooth',[True]*len(faces))
    attr = mesh.color_attributes.new(name='PVCS Studio',type='FLOAT_COLOR',domain='POINT')
    attr.data.foreach_set('color',colors)
    mesh.update()
    mat = _mark(bpy.data.materials.new('PVCS • 雾面渐变'),group[_OWNER])
    mesh.materials.append(mat)
    tree = mat.node_tree
    shader = next(n for n in tree.nodes if n.type=='BSDF_PRINCIPLED')
    shader.inputs['Roughness'].default_value = 1.
    shader.inputs['Specular IOR Level'].default_value = .06
    tex = tree.nodes.new('ShaderNodeVertexColor')
    tex.layer_name = attr.name
    tex.location = (-740,250)
    noise = tree.nodes.new('ShaderNodeTexNoise')
    noise.inputs['Scale'].default_value = 330.
    noise.inputs['Detail'].default_value = 1.5
    noise.location = (-740,-20)
    mix = tree.nodes.new('ShaderNodeMixRGB')
    mix.blend_type = 'MULTIPLY'
    mix.inputs[0].default_value = .105
    mix.location = (-460,240)
    tree.links.new(tex.outputs['Color'],mix.inputs[1])
    tree.links.new(noise.outputs['Fac'],mix.inputs[2])
    tree.links.new(mix.outputs[0],shader.inputs['Base Color'])
    tree.links.new(mix.outputs[0],shader.inputs['Emission Color'])
    shader.inputs['Emission Strength'].default_value = .38
    return ob


def apply(scene, info, *, palette='NEUTRAL', lights=True, backdrop=True,
          front=(0,-1,0), owner=''):
    previous = _groups(scene,owner)
    if not lights and not backdrop:
        _discard(scene,previous,owner)
        return []
    get = info.get if hasattr(info,'get') else lambda k,d=None:getattr(info,k,d)
    h = float(get('height'))
    center = Vector(get('center'))
    outward = Vector(front)
    outward.z = 0.
    if outward.length<1.e-6:
        outward = Vector((0,-1,0))
    outward.normalize()
    right = _Z.cross(outward)
    low = Vector(get('bounds_min',center-.5*h*_Z))
    eye = Vector(get('eye_center') or get('head_center') or (center+.37*h*_Z))
    if h<=0 or not all(isfinite(v) for v in (h,*center,*eye,*low,*outward)):
        raise ValueError('影棚需要有效的角色尺寸和朝向')
    origin = Vector((center.x,center.y,low.z-.0015*h))
    key,fill,rim,dark,glow = _PALETTES[palette]
    group = _mark(bpy.data.collections.new('PVCS • 摄影棚'),owner)
    scene.collection.children.link(group)
    def position(x,y,z):
        return origin+h*(x*right+y*outward+z*_Z)
    try:
        if lights:
            target = center.lerp(eye,.52)
            _area(group,'柔光主灯',position(-.83,1.03,1.52),target,key,h,
                  21.,.80,1.04,shadow=True)
            _area(group,'反光板',position(.93,.74,.82),target,fill,h,
                  6.2,1.10,1.25,specular=.25)
            _area(group,'侧后轮廓',position(.70,-.86,1.32),target,rim,h,
                  12.5,.26,.92,specular=.52)
            _area(group,'眼神灯',eye+h*(outward*.55+_Z*.13-right*.09),eye,
                  (1.,.945,.87),h,.31,.090,.064,diffuse=.04,specular=.95)
        if backdrop:
            _backdrop(group,origin,right,outward,h,dark,glow)
    except Exception:
        _discard(scene,[group],owner)
        raise
    _discard(scene,previous,owner)
    return [o.name for o in group.objects]
