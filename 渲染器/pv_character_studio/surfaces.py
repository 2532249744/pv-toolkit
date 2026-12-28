"""Material-local portrait accents for Blender 5.3.

The caller supplies a private copy of a material. We follow only the surface
closure, never descend into a group's internals, and insert a colour filter
before a single visible Principled or Emission closure. The filter models a
camera-relative softbox. It makes no assumptions about the rig or scene lights.
"""
import math

import bpy


_NAMES = {
    'SKIN': '暖肤', 'FACE': '面部柔光', 'HAIR': '发束', 'IRIS': '虹膜',
    'SCLERA': '眼白', 'SATIN': '缎面', 'CLOTH': '织物', 'LEATHER': '漆皮',
    'METAL': '金属', 'GEM': '晶体', 'SHEER': '薄纱',
}
_PALETTE = {
    'NEUTRAL': ((1., .975, .936), (.82, .893, 1.)),
    'WINE': ((1., .814, .738), (.94, .735, .913)),
    'EMBER': ((1., .736, .494), (1., .542, .373)),
}

# Floors for native lobes, ceilings for roughness. Leave strong authored
# reflections in place and never replace an incoming map or animated value.
_NATIVE = {
    'FACE': {'Diffuse Roughness': .24},
    'SKIN': {'Diffuse Roughness': .28},
    'HAIR': {'Anisotropic': .49, 'Roughness': .39},
    'IRIS': {'Coat Weight': .25, 'Coat Roughness': .115},
    'SCLERA': {'Coat Weight': .08},
    'SATIN': {'Sheen Weight': .23, 'Anisotropic': .35, 'Roughness': .385},
    'CLOTH': {'Sheen Weight': .17, 'Diffuse Roughness': .36},
    'LEATHER': {'Coat Weight': .46, 'Coat Roughness': .14, 'Roughness': .32},
    'METAL': {'Metallic': .9, 'Roughness': .29, 'Anisotropic': .17},
    'GEM': {'Coat Weight': .33, 'Coat Roughness': .096, 'Roughness': .19},
    'SHEER': {'Sheen Weight': .19},
}


def _pick(tree):
    """One active terminal, optionally mixed with a transparent closure."""
    outputs = [n for n in tree.nodes if n.type == 'OUTPUT_MATERIAL' and n.is_active_output]
    if len(outputs) != 1:
        return None
    roots = []
    visited = set()

    def follow(pin):
        if not pin.is_linked:
            return False
        link = pin.links[0]
        n = link.from_node
        if n.mute or not link.is_valid or n in visited:
            return False
        visited.add(n)
        if n.type == 'REROUTE':
            return follow(n.inputs[0])
        if n.type == 'BSDF_TRANSPARENT':
            return True
        if n.type == 'MIX_SHADER':
            return follow(n.inputs[1]) and follow(n.inputs[2])
        if n.type in ('BSDF_PRINCIPLED', 'EMISSION'):
            roots.append(n)
            return True
        return False

    if follow(outputs[0].inputs['Surface']) and len(roots) == 1:
        return roots[0]
    return None


def _number(v):
    val = float(v)
    if not math.isfinite(val):
        raise ValueError('材质参数需要有限数值')
    return min(1., max(0., val))


def _already_lit(source):
    """Conservatively recognize existing view or lighting response, read-only."""
    if source is None:
        return False
    todo, seen = [source.node], set()
    while todo:
        n = todo.pop()
        if n in seen:
            continue
        seen.add(n)
        if n.type in ('NEW_GEOMETRY', 'LAYER_WEIGHT', 'FRESNEL', 'SHADERTORGB'):
            return True
        if n.type == 'GROUP' and n.node_tree:
            todo.extend(q for q in n.node_tree.nodes if q.type == 'GROUP_OUTPUT')
        todo.extend(link.from_node for pin in n.inputs if pin.is_linked for link in pin.links)
    return False


def _hair_frame(obj, slot, requested, authored):
    """Measure UV alignment to the long axes of connected locks in rest space.

    A single slot can share one shader across many UV islands. Use area and
    elongation to de-emphasize round scalp caps. No mesh attributes are stored.
    """
    info = {'axis': 'TANGENT' if authored and requested == 'AUTO' else
            ('V' if requested == 'AUTO' else requested), 'span': 2., 'uv': '',
            'method': 'authored' if authored and requested == 'AUTO' else
            ('fallback' if requested == 'AUTO' else 'manual')}
    if obj is None or getattr(obj, 'type', None) != 'MESH':
        return info
    import numpy as np

    def array(items, key, width, dtype):
        values = np.empty(len(items) * width, dtype=dtype)
        items.foreach_get(key, values)
        return values.reshape(-1, width)

    mesh = obj.data
    if not len(mesh.vertices):
        return info
    xyz = array(mesh.vertices, 'co', 3, 'f') @ np.asarray(obj.matrix_world.to_3x3()).T
    info['span'] = max(.0001, float(np.ptp(xyz, axis=0).max()))
    layer = next((v for v in mesh.uv_layers if v.active_render), mesh.uv_layers.active)
    if info['axis'] == 'TANGENT':
        return info
    if layer is None:
        info.update(axis='NONE', method='no_uv')
        return info
    info['uv'] = layer.name
    if requested != 'AUTO' or slot is None:
        return info
    triangles = mesh.loop_triangles
    mask = array(triangles, 'material_index', 1, 'i')[:, 0] == slot
    if not mask.any():
        return info
    idx = array(triangles, 'vertices', 3, 'i')[mask]
    corners = array(triangles, 'loops', 3, 'i')[mask]
    st = array(layer.uv, 'vector', 2, 'f')[corners]
    du, dv = st[:, 1] - st[:, 0], st[:, 2] - st[:, 0]
    pos = xyz[idx]
    a, b = pos[:, 1] - pos[:, 0], pos[:, 2] - pos[:, 0]
    norm = np.cross(a, b)
    area = np.linalg.norm(norm, axis=1)
    u = a * dv[:, 1:] - b * du[:, 1:]
    u /= np.maximum(np.linalg.norm(u, axis=1, keepdims=True), 1.e-16)
    v = np.cross(norm / np.maximum(area[:, None], 1.e-16), u)
    valid = np.abs(du[:, 0] * dv[:, 1] - du[:, 1] * dv[:, 0]) > 1.e-12
    if not valid.any():
        info.update(axis='NONE', method='no_uv')
        return info
    area[~valid] = 0.
    parent = {}

    def root(i):
        while i != parent.setdefault(i, i):
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    faces = idx.tolist()
    for i, j, k in faces:
        parent[root(j)] = parent[root(i)]
        parent[root(k)] = root(i)
    locks = {}
    for i, (a, _, _) in enumerate(faces):
        locks.setdefault(root(a), []).append(i)
    score = np.zeros(2)
    for ids in locks.values():
        if len(ids) < 2:
            continue
        p = pos[ids].reshape(-1, 3)
        p -= p.mean(axis=0)
        eigen, axes = np.linalg.eigh(p.T @ p)
        elongation = 1. - eigen[1] / max(eigen[2], 1.e-16)
        w = area[ids] * elongation
        for j, axis in enumerate((u, v)):
            score[j] += w @ ((axis[ids] @ axes[:, 2]) ** 2)
    if score.sum() > max(1.e-14, area.sum() * .04):
        frac = float(score[0] / score.sum())
        info.update(u_fraction=round(frac, 4), components=len(locks))
        if abs(frac - .5) > .06:
            info.update(axis='U' if frac > .5 else 'V', method='geometry')
    return info


class _Accent:
    def __init__(self, tree, role, palette, strength, detail, normal, tangent, emitted, prelit,
                 hair_detail=0., hair_frame=None):
        self.tree = tree
        self.key, self.rim = _PALETTE[palette]
        self.detail = detail
        self.hair_detail, self.hair_frame = hair_detail, hair_frame
        for name, typ in [('原色', 'Color'), ('强度', 'Float')]:
            port = tree.interface.new_socket(name=name, in_out='INPUT',
                                             socket_type='NodeSocket' + typ)
            if typ == 'Float':
                port.min_value, port.max_value, port.default_value = 0., 1., strength
        if normal:
            tree.interface.new_socket(name='法线', in_out='INPUT', socket_type='NodeSocketVector')
        if tangent:
            tree.interface.new_socket(name='切线', in_out='INPUT', socket_type='NodeSocketVector')
        tree.interface.new_socket(name='着色', in_out='OUTPUT', socket_type='NodeSocketColor')
        if emitted:
            room = tree.interface.new_socket(name='镜头补光', in_out='INPUT', socket_type='NodeSocketFloat')
            room.min_value, room.max_value, room.default_value = 0., 1., 1.
        self.src = self.new('NodeGroupInput').outputs
        original = self.base = self.src['原色']
        geo = self.new('ShaderNodeNewGeometry').outputs
        self.view = geo['Incoming']
        self.normal = self.unit(self.src['法线']) if normal else geo['Normal']
        self.luma = self.dot(self.base, (.2126, .7152, .0722))
        # Luma alone misses almost-clipped reds and magentas. Protect the
        # brightest primary before adding or tinting any specular accents.
        split = self.new('ShaderNodeSeparateXYZ')
        self.bind(split, 0, self.base)
        r, g, b = split.outputs[:3]
        peak = self.math('MAXIMUM', r, self.math('MAXIMUM', g, b))
        self.tones = self.ramp(self.luma, 1.16, .34, '保留明度层次')
        self.room = self.mul(self.tones, self.ramp(peak, 1.04, .724, '原色高光保护'))
        self.fill = self.room
        if role in ('HAIR', 'CLOTH', 'SATIN', 'SHEER'):
            # Determine the response from the unmodified colour, not the
            # current lobe. This prevents additive white rims on dark strands.
            low, top = (.09, .114) if role == 'HAIR' else (.24, .077)
            self.fill = self.mul(self.fill, self.ramp(self.luma, 0., top, '深色反射保护', low, 1.))
        self.diffuse_gain = .28 if prelit else 1.
        if prelit:
            self.fill = self.mul(self.fill, .65)
        if emitted:
            self.base = self.mix(self.src['镜头补光'], self.base, self.relight(role), 'MIX', '镜头补光过渡')
        if role in ('SKIN', 'FACE', 'HAIR', 'SCLERA', 'CLOTH', 'SHEER', 'GEM'):
            self.nv = self.math('ABSOLUTE', self.dot(self.normal, self.view))
        if role not in ('SCLERA', 'SHEER', 'CLOTH'):
            # A lateral camera-space offset avoids a fixed world-space highlight.
            axes = self.axis((-.34, .305, 0.))
            self.half = self.unit(self.vec('ADD', self.view, axes))
            self.nh = self.dot(self.normal, self.half)
        out = getattr(self, role.lower())()
        result = self.mix(self.src['强度'], original, out, 'MIX', '保留原色')
        end = self.new('NodeGroupOutput')
        tree.links.new(result, end.inputs[0])
        self.arrange(end)

    def new(self, typ, label='', **kwargs):
        n = self.tree.nodes.new(typ)
        n.label = label
        for k, v in kwargs.items():
            setattr(n, k, v)
        return n

    def arrange(self, end):
        edges, rank, rows = {}, {end: 0}, {}
        for link in self.tree.links:
            edges.setdefault(link.to_node, []).append(link.from_node)
        stack = [end]
        while stack:
            n = stack.pop()
            for origin in edges.get(n, ()):
                if rank.get(origin, -1) <= rank[n]:
                    rank[origin] = rank[n] + 1
                    stack.append(origin)
        for node, col in rank.items():
            node.location = (-232 * col, rows.get(col, 0))
            node.width = 186
            node.select = False
            for port in node.outputs:
                port.hide = not port.is_linked
            rows[col] = node.location.y - (470 if node.type in ('TEX_NOISE', 'TEX_COORD') else 323)

    def bind(self, n, i, val):
        pin = n.inputs[i]
        if isinstance(val, bpy.types.NodeSocket):
            self.tree.links.new(val, pin)
        else:
            pin.default_value = val + (1.,) if pin.type == 'RGBA' and len(val) == 3 else val

    def math(self, op, a, b=None):
        n = self.new('ShaderNodeMath', operation=op)
        self.bind(n, 0, a)
        if b is not None:
            self.bind(n, 1, b)
        return n.outputs[0]

    def mul(self, a, *args):
        for b in args:
            a = self.math('MULTIPLY', a, b)
        return a

    def vec(self, op, a, b=None):
        n = self.new('ShaderNodeVectorMath', operation=op)
        self.bind(n, 0, a)
        if b is not None:
            self.bind(n, 1, b)
        return n.outputs[1 if op in ('DOT_PRODUCT', 'LENGTH') else 0]

    def unit(self, v):
        return self.vec('NORMALIZE', v)

    def dot(self, a, b):
        return self.vec('DOT_PRODUCT', a, b)

    def axis(self, direction):
        n = self.new('ShaderNodeVectorTransform', '镜头柔光箱', vector_type='VECTOR',
                     convert_from='CAMERA', convert_to='WORLD')
        self.bind(n, 'Vector', direction)
        return n.outputs[0]

    def ramp(self, val, a, b, name='', low=0., high=1.):
        n = self.new('ShaderNodeMapRange', name, interpolation_type='SMOOTHSTEP')
        for i, v in enumerate((val, a, b, low, high)):
            self.bind(n, i, v)
        return n.outputs[0]

    def mix(self, f, base, colour, operation, label):
        n = self.new('ShaderNodeMixRGB', label, blend_type=operation, use_clamp=False)
        for i, v in enumerate((f, base, colour)):
            self.bind(n, i, v)
        return n.outputs[0]

    def light(self, base, weight, rgb, name):
        return self.mix(self.mul(self.fill, weight), base, rgb, 'ADD', name)

    def tint(self, base, weight, rgb, name):
        return self.mix(weight, base, rgb, 'MULTIPLY', name)

    def grain(self, stretch, name):
        # Generated coordinates stay in rest space and also work on meshes
        # without UVs. Never request a particular image or UV map by name.
        tex = self.new('ShaderNodeTexCoord').outputs['Generated']
        noise = self.new('ShaderNodeTexNoise', name)
        self.bind(noise, 'Vector', self.vec('MULTIPLY', tex, stretch))
        self.bind(noise, 'Scale', 1.)
        self.bind(noise, 'Detail', 1.)
        return noise.outputs['Fac']

    def relight(self, role):
        # Pure Emission has no diffuse response. Shape it explicitly without
        # replacing the closure or letting an arbitrary scene light blow it out.
        axis = self.axis((-.91, .72, 0.))
        light = self.unit(self.vec('ADD', self.view, axis))
        nl = self.dot(self.normal, light)
        soft = role in ('SKIN', 'FACE', 'IRIS', 'SCLERA')
        # Fringes often use nearly parallel, smoothed normals. Keep their
        # light response gradual well past the clothing's brighter plateau.
        upper = .64 if soft else (.84 if role == 'HAIR' else .51)
        lit = self.ramp(nl, -.41 if soft else -.25, upper, '镜头左上主光')
        back = self.math('SUBTRACT', 1., lit)
        shade = (.78, .675, .703) if soft else (.535, .568, .665)
        mid = self.tint(self.base, self.mul(back, self.tones, self.diffuse_gain), shade, '背光面')
        warm = tuple(1. + .17 * c for c in self.key)
        mid = self.tint(mid, self.mul(lit, self.room, self.diffuse_gain), warm, '受光面')
        # A wide coloured return preserves form on near-black hair and cloth.
        if not soft:
            fill = self.ramp(self.dot(self.normal, self.axis((1., 0., 0.))), .34, .94)
            mid = self.light(mid, self.mul(fill, back, .043), self.rim, '右侧反光板')
        return mid

    def complexion(self, amount):
        weight = self.ramp(self.nv, .1, .78, '正面补光', .32, 1.)
        pigment = self.ramp(self.luma, .014, .18, '保护五官暗线')
        lift = self.mul(self.ramp(self.luma, .88, .13), weight, pigment, amount)
        p = self.tint(self.base, self.mul(pigment, self.room), (1.045, 1., .966), '暖肤')
        p = self.light(p, lift, (1., .756, .659), '反光板')
        return self.light(p, self.mul(self.ramp(self.nh, .80, .99), pigment, .035), self.key, '柔亮面')

    def skin(self):
        return self.complexion(.066)

    def face(self):
        return self.complexion(.115)

    def hair(self):
        # Use an authored tangent when provided. Otherwise expect strands to
        # run along active UV V. Degenerate UVs fade the directional response.
        if '切线' in self.src:
            strand = self.src['切线']
        else:
            u = self.new('ShaderNodeTangent', '当前 UV 的 U 向', direction_type='UV_MAP').outputs[0]
            strand = self.vec('CROSS_PRODUCT', self.normal, u)
        valid = self.ramp(self.vec('LENGTH', strand), .06, .51)
        incidence = self.math('ABSOLUTE', self.dot(self.unit(strand), self.half))
        band = self.ramp(incidence, .30, .046, '发束切向光带')
        facing = self.ramp(self.nh, .01, .82)
        weight = self.mul(valid, band, facing, .089 + .046 * self.detail)
        p = self.light(self.base, weight, self.key, '顺丝柔光')
        reserve = self.math('SUBTRACT', 1., self.mul(valid, band, .72))
        edge = self.mul(self.ramp(self.nv, .49, .055), self.ramp(self.nh, -.32, .5), reserve, .075)
        original = self.light(p, edge, self.rim, '透光边缘')
        if not self.hair_detail or self.hair_frame['axis'] == 'NONE':
            return original
        refined = self.strand_response(strand)
        result = self.mix(self.hair_detail, original, refined, 'MIX', '发束精修 1.1')
        result.node['pvcs_11_mix'] = True
        return result

    def strand_response(self, original):
        """A parallel replacement for the v1 lobes, never a second overlay."""
        frame = self.hair_frame
        axis = frame['axis']
        # Reuse the original V tangent unless an authored tangent has to be
        # bypassed by an explicit U or V selection.
        if axis == 'TANGENT' or (axis == 'V' and '切线' not in self.src):
            strand = original
        else:
            u = self.new('ShaderNodeTangent', '发束 UV 轴', direction_type='UV_MAP',
                         uv_map=frame['uv']).outputs[0]
            strand = u if axis == 'U' else self.vec('CROSS_PRODUCT', self.normal, u)
        valid = self.ramp(self.vec('LENGTH', strand), .045, .46, '切向有效性')
        tangent = self.unit(strand)
        # Only low-frequency shifts in rest UVs. There are no per-pixel
        # random highlights, screen-space hashes or time-varying seeds.
        if axis == 'TANGENT':
            coord = self.new('ShaderNodeTexCoord').outputs['Generated']
            scale = (8., 8., 5.)
        else:
            coord = self.new('ShaderNodeUVMap', '原始发片 UV', uv_map=frame['uv']).outputs[0]
            scale = (3., 24., 1.) if axis == 'U' else (24., 3., 1.)
        noise = self.new('ShaderNodeTexNoise', '宽束差异')
        self.bind(noise, 'Vector', self.vec('MULTIPLY', coord, scale))
        self.bind(noise, 'Scale', 1.)
        self.bind(noise, 'Detail', 0.)
        lock = noise.outputs[0]
        variation = self.ramp(lock, .26, .74, '发片明暗', .72, 1.)
        shift = self.ramp(lock, .24, .76, '毛鳞倾角差', -.049, .049)

        # Sign-independent Kajiya-Kay response works on mirrored islands.
        dot = self.math('ABSOLUTE', self.dot(tangent, self.half))
        a = self.math('ADD', dot, shift)
        sin2 = self.math('MAXIMUM', 0., self.math('SUBTRACT', 1., self.mul(a, a)))
        lobe = self.math('POWER', sin2, 12.)
        lobe.node.label = '暖色主瓣'
        facing = self.ramp(self.nh, .015, .81)
        front = self.ramp(self.nv, .02, .35, '轮廓衰减')
        gain = self.mul(valid, variation, front)
        primary = self.mul(lobe, facing, gain, .134 + .039 * self.detail)

        # A second camera-side strip illuminates a wider part of each lock.
        # Attenuate only the finer reflection as distance increases.
        other = self.unit(self.vec('ADD', self.view, self.axis((.37, .13, 0.))))
        second = self.math('ABSOLUTE', self.dot(tangent, other))
        offset = self.math('SUBTRACT', second, self.math('ADD', .235, shift))
        broken = self.ramp(self.math('ABSOLUTE', offset), .151, .027, '副瓣软边')
        distance = self.new('ShaderNodeCameraData', '摄影机距离').outputs['View Distance']
        close = self.ramp(distance, frame['span'] * 3.4, frame['span'] * .54, '远景抑制', .08, 1.)
        free = self.math('SUBTRACT', 1., self.mul(lobe, facing, .83))
        side = self.ramp(self.dot(self.normal, other), .06, .88)
        secondary = self.mul(broken, close, side, free, gain, .048 + .042 * self.detail)

        # Tint only the original broad blocks. The existing response to peak
        # colour, dark fibre, and prelit graphs gates both specular weights.
        shade = self.mul(self.ramp(lock, .50, .245), valid, self.room, .53)
        p = self.tint(self.base, shade, (.867, .853, .893), '暗束层次')
        p = self.light(p, primary, self.key, '顺切线主光带')
        p = self.light(p, secondary, self.rim, '偏移副光带')
        edge = self.mul(self.ramp(self.nv, .51, .14), front, free, facing, .049)
        return self.light(p, edge, self.rim, '掠射柔边')

    def iris(self):
        # Many imported eyes occupy only part of an atlas. Use pigment and
        # normal response instead of painting a guessed pupil at UV (0.5,0.5).
        pigment = self.mul(self.ramp(self.luma, .009, .11), self.ramp(self.luma, .81, .23))
        lower = self.ramp(self.dot(self.normal, self.axis((0., 1., 0.))), .2, -.27)
        p = self.tint(self.base, self.mul(pigment, self.room), (1.14, 1.08, 1.05), '虹膜色层')
        p = self.light(p, self.mul(pigment, lower, .092), self.rim, '下缘折光')
        glint = self.ramp(self.nh, .967, .998, '角膜光')
        return self.light(p, self.mul(glint, .12 + .11 * self.detail), self.key, '角膜映光')

    def sclera(self):
        fill = self.mul(self.ramp(self.nv, .08, .77), self.ramp(self.luma, .09, .37), .099)
        return self.light(self.base, fill, (.945, .957, 1.), '眼白补光')

    def satin(self):
        gloss = self.ramp(self.nh, .69, .99, '缎面宽反射')
        return self.light(self.base, self.mul(gloss, .069 + self.detail * .058), self.key, '缎光')

    def cloth(self):
        p = self.base
        if self.detail:
            a = self.grain((96., 20., 28.), '经向')
            b = self.grain((23., 89., 105.), '纬向')
            weave = self.ramp(self.math('ADD', a, b), .68, 1.32, '织纹')
            p = self.tint(p, self.mul(weave, self.detail), (.847, .85, .868), '经纬暗部')
        return self.light(p, self.mul(self.ramp(self.nv, .64, .08), .051), self.rim, '绒面')

    def leather(self):
        dark = self.ramp(self.luma, .29, .035)
        p = self.tint(self.base, dark, (.77, .792, .855), '深色皮面')
        strip = self.ramp(self.nh, .947, .998, '漆面反射')
        return self.light(p, self.mul(strip, .147 + .059 * self.detail), self.key, '窄高光')

    def metal(self):
        p = self.base
        if self.detail:
            brush = self.grain((152., 7., 18.), '拉丝方向')
            scratch = self.ramp(brush, .588, .758, '划痕')
            p = self.tint(p, self.mul(scratch, self.detail), (.75, .76, .794), '拉丝')
        lobe = self.ramp(self.nh, .878, .996, '柔反射')
        return self.light(p, self.mul(lobe, .16), self.key, '金属暖光')

    def gem(self):
        inner = self.mul(self.ramp(self.nv, .055, .49), self.ramp(self.nv, .96, .59))
        p = self.tint(self.base, self.mul(inner, self.room), (1.28, 1.23, 1.29), '晶体内色')
        p = self.light(p, self.mul(inner, .055), self.rim, '内层折光')
        pin = self.ramp(self.nh, .975, .999)
        return self.light(p, self.mul(pin, .27 + .17 * self.detail), self.key, '切面光')

    def sheer(self):
        edge = self.ramp(self.nv, .59, .045, '掠射透光')
        return self.light(self.base, self.mul(edge, .111), self.rim, '薄纱边缘')


def enhance(material, role, *, palette='NEUTRAL', strength=.7, detail=.45,
            hair_detail=0., hair_axis='AUTO', hair_object=None, hair_slot=None):
    """Enhance one *copied* material and report why an unsupported graph was skipped."""
    def skip(message):
        return {'changed': False, 'message': message}

    if role not in _NAMES:
        return skip('未指定可增强的材质类别')
    if palette not in _PALETTE:
        return skip('未识别的配色')
    strength, detail = _number(strength), _number(detail)
    if not strength:
        return skip('强度为零')
    if not material or material.library or not material.node_tree:
        return skip('需要可编辑的本地节点材质')
    host = material.node_tree
    closure = _pick(host)
    if not closure:
        return skip('仅支持单一原理化或自发光表面，可带透明混合和转接点')
    physical = closure.type == 'BSDF_PRINCIPLED'
    colour = closure.inputs['Base Color' if physical else 'Color']
    source = colour.links[0].from_socket if colour.is_linked else None
    if source and (source.type == 'SHADER' or not colour.links[0].is_valid):
        return skip('颜色输入无效')
    if not source and host.animation_data:
        return skip('保留带动画的无贴图颜色')
    if source and source.node.type == 'GROUP' and source.node.node_tree and source.node.node_tree.get('pvcs_generated'):
        return skip('该材质已有增强层')
    ports = {}
    if physical:
        for k, title in [('Normal', '法线'), ('Tangent', '切线')]:
            if k == 'Tangent' and role != 'HAIR':
                continue
            pin = closure.inputs.get(k)
            if pin and pin.is_linked:
                ports[title] = pin.links[0].from_socket
    frame = None
    hair_detail = _number(hair_detail) if role == 'HAIR' else 0.
    if hair_detail:
        if hair_axis not in ('AUTO', 'U', 'V'):
            raise ValueError('发束方向仅支持 AUTO、U、V')
        frame = _hair_frame(hair_object, hair_slot, hair_axis, '切线' in ports)
    label = 'PVCS • ' + _NAMES[role]
    prelit = not physical and _already_lit(source)
    group = bpy.data.node_groups.new(label, 'ShaderNodeTree')
    group['pvcs_generated'] = True
    layer = None
    native = {}
    try:
        _Accent(group, role, palette, strength, detail, '法线' in ports, '切线' in ports, not physical, prelit,
                hair_detail, frame)
        layer = host.nodes.new('ShaderNodeGroup')
        layer.node_tree = group
        layer.name = layer.label = label
        layer.width = 191
        layer.parent = closure.parent
        layer.location = (closure.location.x - 241, closure.location.y + 297)
        layer.select = False
        layer.inputs['强度'].default_value = strength
        if source:
            host.links.new(source, layer.inputs['原色'])
        else:
            layer.inputs['原色'].default_value = colour.default_value[:]
        for k, link in ports.items():
            host.links.new(link, layer.inputs[k])
        if physical and not host.animation_data:
            for name, target in _NATIVE[role].items():
                pin = closure.inputs.get(name)
                if not pin or pin.is_linked or not pin.enabled:
                    continue
                old = pin.default_value
                goal = (min if name in ('Roughness', 'Coat Roughness') else max)(old, target)
                if goal != old:
                    native[name] = old
                    pin.default_value = old + (goal - old) * strength
        host.links.new(layer.outputs[0], colour)
        result = {'changed': True, 'message': _NAMES[role] + (' · 原理化' if physical else ' · 自发光调色'),
                  'shader': closure.type, 'native': list(native), 'prelit': prelit}
        if frame:
            axis = frame['axis']
            result['hair'] = frame
            suffix = {'NONE': '无有效 UV，沿用原发束', 'TANGENT': '沿用切线'}.get(axis, '发束 ' + axis)
            result['message'] += ' · ' + suffix
        return result
    except Exception:
        if layer:
            host.nodes.remove(layer)
        if source and not colour.is_linked:
            host.links.new(source, colour)
        for name, value in native.items():
            closure.inputs[name].default_value = value
        if not group.users:
            bpy.data.node_groups.remove(group)
        raise
