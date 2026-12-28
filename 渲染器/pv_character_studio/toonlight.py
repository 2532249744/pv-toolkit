"""EEVEE light response for illustrated emission textures.

Read irradiance through a white diffuse closure, keeping the source emission
colour, alpha, texture coordinates and any material-specific animation intact.
The finished graphs run without Python. Panel edits change group inputs only.
"""
import bpy
from . import surfaces

_TAG = 'pvcs_toonlight'
_FIELDS = (('light_mix', '场景布光', 1.), ('light_floor', '暗部保留', .08),
           ('light_steps', '分色强度', .68), ('light_color', '灯光染色', .65),
           ('face_clean','净化脸部',.5), ('light_gloss','材质反光',.5),
           ('hair_rim','发丝轮廓',.5), ('lit_strength','原受光叠加',.5))


def _has_scene_light(pin):
    # Follow upstream inputs only. View-dependent highlights or AO do not
    # imply a real light response.
    todo = [l.from_node for l in pin.links]
    seen = set()
    while todo:
        n = todo.pop()
        if n in seen or n.mute:
            continue
        seen.add(n)
        if n.type == 'SHADERTORGB':
            return True
        if n.type == 'GROUP' and n.node_tree:
            todo.extend(q for q in n.node_tree.nodes if q.type == 'GROUP_OUTPUT')
        todo.extend(link.from_node for p in n.inputs if p.is_linked for link in p.links)
    return False


def _profile(kind, name):
    if kind in {'FACE','SKIN','IRIS','SCLERA','HAIR','SATIN','LEATHER','METAL','GEM','CLOTH','SHEER'}:
        return kind
    s = name.casefold()
    if any(w in s for w in ('眼', '瞳', 'eye', '_白', 'hi2', 'lash', '眉', '睫', '睑')):
        return 'IRIS'
    if any(w in s for w in ('头饰','臂饰','金属','metal','jewel')):
        return 'METAL'
    if any(w in s for w in ('hair', 'bang', '发束')):
        return 'HAIR_CARD'
    if any(w in s for w in ('袖', 'cloth', '裙')):
        return 'CLOTH'
    return 'SKIN'


class _Graph:
    def __init__(self, tree):
        self.t = tree

    def node(self, typ, label='', **kw):
        n = self.t.nodes.new(typ)
        n.select = False
        n.label = label
        for key, value in kw.items():
            setattr(n, key, value)
        return n

    def put(self, n, index, source):
        dst = n.inputs[index]
        if isinstance(source, bpy.types.NodeSocket):
            self.t.links.new(source, dst)
        elif dst.type == 'RGBA':
            dst.default_value = (*source, 1.) if len(source)==3 else source
        else:
            dst.default_value = source

    def op(self, op, a, b, label=''):
        n = self.node('ShaderNodeMath', label, operation=op)
        self.put(n, 0, a)
        self.put(n, 1, b)
        return n.outputs[0]

    def add(self, a, b): return self.op('ADD', a, b)
    def mul(self, a, b): return self.op('MULTIPLY', a, b)

    def vec(self, op, a, b, label=''):
        n = self.node('ShaderNodeVectorMath', label, operation=op)
        self.put(n, 0, a)
        self.put(n, 3 if op == 'SCALE' else 1, b)
        return n.outputs[0]

    def step(self, a, lo, hi, label):
        n = self.node('ShaderNodeMapRange', label, interpolation_type='SMOOTHSTEP')
        for i,v in enumerate((a, lo, hi, 0., 1.)):
            self.put(n, i, v)
        return n.outputs[0]

    def mix(self, factor, a, b, label='', op='MIX'):
        n = self.node('ShaderNodeMixRGB', label, blend_type=op)
        for i,v in enumerate((factor, a, b)):
            self.put(n, i, v)
        return n.outputs[0]

    def arrange(self, end):
        parents = {}
        for link in self.t.links:
            parents.setdefault(link.to_node, []).append(link.from_node)
        depth, queue, rows = {end:0}, [end], {}
        while queue:
            n = queue.pop()
            for p in parents.get(n, ()):
                if depth.get(p, -1) <= depth[n]:
                    depth[p] = depth[n]+1
                    queue.append(p)
        for n, level in depth.items():
            n.width = 175
            for pin in n.outputs: pin.hide = not pin.is_linked
            n.location = (-220*level, rows.get(level, 0))
            rows[level] = n.location.y - (405 if n.type in ('BSDF_GLOSSY','MAP_RANGE') else 295)

    def measure(self, glossy=0., face=None):
        if glossy:
            shader = self.node('ShaderNodeBsdfAnisotropic', '实灯高光')
            shader.inputs['Roughness'].default_value = glossy
        else:
            shader = self.node('ShaderNodeBsdfDiffuse', '白色漫反射 · 含投影')
        if face is not None:
            geo = self.node('ShaderNodeNewGeometry','保留转面，柔化鼻翼').outputs
            strength = self.mul(.74,face)
            view = self.vec('SCALE',geo['Incoming'], strength)
            surface = self.vec('SCALE',geo['Normal'], self.op('SUBTRACT',1.,strength))
            direction = self.node('ShaderNodeVectorMath','人像法线',operation='NORMALIZE')
            self.put(direction,0,self.vec('ADD',surface,view))
            self.put(shader,'Normal',direction.outputs[0])
        self.put(shader, 'Color', (1.,1.,1.))
        sample = self.node('ShaderNodeShaderToRGB', '场景反射' if glossy else '场景受光')
        self.put(sample, 0, shader.outputs[0])
        return sample.outputs[0]

    def build(self, role, prelit):
        port = self.t.interface.new_socket
        port(name='底色', in_out='INPUT', socket_type='NodeSocketColor')
        fields=list(_FIELDS[:4])
        if role=='FACE': fields.append(_FIELDS[4])
        if prelit: fields.append(_FIELDS[7])
        elif role in {'METAL','GEM','SATIN','LEATHER','HAIR'}:
            fields.append(_FIELDS[5])
            if role=='HAIR': fields.append(_FIELDS[6])
        for field, name, default in fields:
            f = port(name=name, in_out='INPUT', socket_type='NodeSocketFloat')
            f.min_value, f.max_value, f.default_value = 0., 1., default
        port(name='颜色', in_out='OUTPUT', socket_type='NodeSocketColor')
        src = self.node('NodeGroupInput').outputs
        albedo, weight, floor, bands, chroma = [src[i] for i in range(5)]
        soft = role in {'SKIN','FACE','IRIS','SCLERA'}
        eye = role in {'IRIS','SCLERA'}
        hair = role in {'HAIR','HAIR_CARD'}
        rgb = self.measure(face=src['净化脸部'] if role=='FACE' else None)
        lum = self.node('ShaderNodeRGBToBW','入射亮度')
        self.put(lum, 0, rgb)
        y = self.op('MAXIMUM', lum.outputs[0], 0.)
        # A smooth low-light toe, a two-step cel transition and a restrained
        # shoulder. Never normalize the whole image or drive it from the frame.
        toe = self.op('DIVIDE', y, self.add(y, .042 if soft else .080), '弱光过渡')
        ramp = self.step(y, .14 if soft else .18, .46 if soft else .40, '明暗交界')
        upper = self.step(y, .55, .98, '亮面分区')
        flat = self.add(self.mul(toe, .77 if soft else .63),
                        self.add(self.mul(ramp,.36 if soft else .46), self.mul(upper,.16 if soft else .24)))
        raw = self.op('DIVIDE', self.mul(y, 1.62 if soft else 1.78),
                      self.add(y, .245 if soft else .365), '连续明暗')
        gain = self.add(raw, self.mul(bands,self.op('SUBTRACT',flat,raw)))
        if role=='FACE':
            # Roll off local contrast for strong side lighting, without
            # introducing light when irradiance is zero.
            clean = self.step(src['净化脸部'],.5,1.,'柔化侧光')
            lift = self.mul(self.op('DIVIDE',y,self.add(y,.022)),1.04)
            gain = self.add(gain,self.mul(self.mul(.52,clean),self.op('SUBTRACT',lift,gain)))
        # Keep existing SDF shading, eyelids and colour separation on rigs
        # which have already processed the scene lights upstream.
        if prelit or eye:
            coverage = self.op('DIVIDE',y,self.add(y,.022 if prelit else .033))
            keep = .72 if prelit else .44
            gain = self.add(self.mul(gain,1.-keep), self.mul(coverage,keep*1.05))
        gain = self.add(floor,self.mul(self.op('SUBTRACT',1.,floor),gain))
        # Colour and intensity are separated. A floor in the denominator
        # prevents saturated primaries and nearly black samples from exploding.
        split = self.node('ShaderNodeSeparateColor', '光色分离')
        self.put(split, 0, rgb)
        peak = self.op('MAXIMUM',split.outputs[0],self.op('MAXIMUM',split.outputs[1],split.outputs[2]))
        denom = self.op('MAXIMUM', .0001, self.add(self.mul(.63,y),self.mul(.37,peak)))
        hue = self.vec('SCALE',rgb,self.op('DIVIDE',1.,denom),'灯光色相')
        tint = self.mul(chroma,self.mul(self.step(y,.001,.095,'暗处去色'),
                                       .30 if prelit else (.62 if soft else .92)))
        paint = self.mix(tint,albedo,hue,'灯光染色','MULTIPLY')
        shade = self.mul(self.op('SUBTRACT',1.,ramp), .25 if prelit else .74)
        cool = (1.,.79,.86) if soft else (.77,.83,1.)
        paint = self.mix(shade, paint, cool, '暗部固有色','MULTIPLY')
        out = self.vec('SCALE',paint,gain,'材质明暗')
        # Add a tiny light-dependent coloured edge to dark hair. Metal and
        # satin use actual EEVEE specular lighting with a bounded magnitude.
        if hair and not prelit:
            hair_luma = self.node('ShaderNodeRGBToBW','发色判断')
            self.put(hair_luma,0,albedo)
            dark=self.step(hair_luma.outputs[0],.39,.135,'深色发束')
            out = self.mix(dark,out,(.73,.77,.85),'深发色保护','MULTIPLY')
        if role=='HAIR' and not prelit:
            layer = self.node('ShaderNodeLayerWeight','发丝边光')
            self.put(layer, 'Blend', .5)
            rim = self.step(layer.outputs['Facing'],.54,.95,'掠射角')
            edge=self.mul(self.mul(.046,src['发丝轮廓']),self.mul(rim,toe))
            out = self.mix(edge,out,hue,'受光轮廓','ADD')
        if role in {'METAL','GEM','SATIN','LEATHER','HAIR'} and not prelit:
            spec = self.measure(.44 if hair else .33 if role in {'METAL','GEM'} else .54)
            gloss = self.vec('DIVIDE',spec,self.vec('ADD',spec,(1.,1.,1.)), '压低高光峰值')
            amount = {'METAL':.28,'GEM':.24,'SATIN':.095,'LEATHER':.12,'HAIR':.033}[role]
            out = self.mix(self.mul(2.*amount,src['材质反光']),out,gloss,'光泽','ADD')
        if prelit:
            # Avoid multiplying an existing face SDF or toon ramp by a second
            # full set of shadows. The original rig remains the key light.
            w = self.mul(.32 if role=='FACE' or eye else .8, src['原受光叠加'])
            out = self.mix(w,albedo,out,'原有光照保护')
        end = self.node('NodeGroupOutput')
        self.put(end,0,self.mix(weight,albedo,out,'保留原画'))
        self.arrange(end)


def _set(node, cfg):
    for field,name,default in _FIELDS:
        pin = node.inputs.get(name)
        if not pin or pin.is_linked: continue
        v = 0. if field=='light_mix' and getattr(cfg,'light_bypass',False) else float(getattr(cfg,field,default))
        if abs(pin.default_value-v) > 1e-7:
            pin.default_value = v


def _softbox(mat,cfg):
    # The 1.1 virtual key remains available for instant A/B comparisons.
    mix = 0. if getattr(cfg,'light_bypass',False) else getattr(cfg,'light_mix',1.)
    for node in mat.node_tree.nodes:
        if node.type!='GROUP' or not node.node_tree or node.node_tree.get('pvcs_surface')!=cfg.owner: continue
        pin = node.inputs.get('镜头补光')
        if pin and not pin.is_linked:
            if mat.get(_TAG,'').endswith('_LIT'): mix *= getattr(cfg,'lit_strength',.5)*2.
            pin.default_value = max(0.,1. - .84*mix)


def sync(cfg):
    if not cfg.active or not cfg.owner: return
    if any(s!=cfg.id_data and s.pvcs.owner==cfg.owner for s in bpy.data.scenes): return
    for row in cfg.rows:
        mat = row.edited
        if not mat or mat.library or mat.get('pvcs_surface')!=cfg.owner: continue
        if not row.obj or len(row.obj.users_scene)>1 or not mat.node_tree: continue
        if mat.get(_TAG): _softbox(mat,cfg)
        for n in mat.node_tree.nodes:
            if n.get(_TAG) and n.type=='GROUP' and n.node_tree and n.node_tree.get('pvcs_surface')==cfg.owner:
                _set(n,cfg)


def attach(mat, kind, cfg):
    """Attach once to an owned copy. Leave physical materials and alpha alone."""
    if not mat or not mat.node_tree or not cfg.owner or mat.get('pvcs_surface')!=cfg.owner: return False
    if cfg.id_data.render.engine!='BLENDER_EEVEE': return False
    host = mat.node_tree
    terminal = surfaces._pick(host)
    if not terminal or terminal.type!='EMISSION' or any(n.get(_TAG) for n in host.nodes): return False
    pin = terminal.inputs['Color']
    if not pin.is_linked and host.animation_data: return False
    original = pin.links[0].from_socket if pin.is_linked else None
    if original and (original.type=='SHADER' or not pin.links[0].is_valid): return False
    prelit = _has_scene_light(pin)
    role = _profile(kind,mat.name)
    key = role+('_LIT' if prelit else '_RAW')
    group = next((g for g in bpy.data.node_groups if g.get(_TAG)==key and
                  g.get('pvcs_surface')==cfg.owner and not g.library), None)
    layer = None
    try:
        if not group:
            group = bpy.data.node_groups.new('PVCS • 受光 · '+key, 'ShaderNodeTree')
            group[_TAG] = key
            group['pvcs_surface'] = cfg.owner
            group['pvcs_generated'] = True
            _Graph(group).build(role,prelit)
        layer = host.nodes.new('ShaderNodeGroup')
        layer.node_tree = group
        layer[_TAG] = key
        layer.name = layer.label = 'PVCS • 场景光照' + (' · 已受光保护' if prelit else '')
        layer.width = 200
        layer.parent = terminal.parent
        layer.location = (terminal.location.x-232,min(n.location.y for n in host.nodes)-365)
        layer.select = False
        if original: host.links.new(original,layer.inputs[0])
        else: layer.inputs[0].default_value = tuple(pin.default_value)
        _set(layer,cfg)
        host.links.new(layer.outputs[0],pin)
        if not pin.is_linked or not pin.links[0].is_valid: raise ValueError('角色受光连接失败')
        mat[_TAG] = key
        _softbox(mat,cfg)
        # Dithered prepasses on coincident eye/strand highlight cards may
        # discard the underlying lit surface. Only change generated overlays
        # with image alpha, never the solid base or a shadow-path mix.
        if role in {'HAIR_CARD','IRIS','SCLERA'} and any(
                n.type=='MIX_SHADER' and n.inputs[0].is_linked and
                n.inputs[0].links[0].from_node.type=='TEX_IMAGE'
                for n in host.nodes):
            mat.surface_render_method='BLENDED'
        return True
    except Exception:
        if layer: host.nodes.remove(layer)
        if original: host.links.new(original,pin)
        if group and not group.users: bpy.data.node_groups.remove(group)
        raise
