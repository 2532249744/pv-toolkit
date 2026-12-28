"""Generic character analysis, tracking focus and lens framing for Blender 5.3.

analyze() reads the evaluated subject, never writes to the source rig.
install() and frame_camera() operate only on a supplied camera, in memory.
No hard-coded model names, material numbers, operators, saves or renders.
All public return values are JSON serializable. Coordinates use world BU.
"""
import math
import re
import unicodedata

import bpy
from mathutils import Matrix, Vector

_TAG = '_pv_character_focus_v1'
_OWNER = '_pv_focus_camera'
_BAD = ('shadow','dummy','target','lookat','eyelid','eyelash','eyebrow','eyeaim',
        'blink','tear','highlight','eyelight','control','helper','twist','_end',
        'eyeliner','eyewhite','socket','glare','cornea','眉','睫','瞼','眼皮','高光',
        '目戻','目先','頭先','眼白','目标','控制','辅助','補助','髪','頭髮')
_MESH_TYPES = {'MESH','CURVE','SURFACE','FONT'}


def _clean(name):
    return unicodedata.normalize('NFKC',name or '').casefold()


def _compact(name):
    return re.sub(r'[\W_]+','',_clean(name))


def _bad(name):
    t=_clean(name)
    return any(w in t for w in _BAD)


def _bone_score(name,role):
    text=_clean(name)
    if _bad(text):
        return -1
    n=_compact(text.split(':')[-1].split('|')[-1])
    if role=='head':
        if n in ('頭','头','头部','頭部','head','biphead','bip001head','jbipchead','ccbasehead'):
            return 110
        if n.endswith(('head','頭','头部','頭部')) and not n.endswith(('forehead','ahead')):
            return 90
        return -1
    left=role=='L'
    side='l' if left else 'r'
    word='left' if left else 'right'
    c='左' if left else '右'
    exact=(word+'eye','eye'+word,'eye'+side,side+'eye',c+'目',c+'眼',c+'眼睛',
           '目'+side,'眼'+side,'眼睛'+side,side+'eyeball','eyeball'+side,word+'eyeball')
    if n in exact:
        return 115
    if n.endswith((side+'faceeye',side+'eyeball',word+'eye','eye'+word,'eyeball'+side,c+'目',c+'眼')):
        return 100
    if n.endswith((side+'eye','eye'+side,'目'+side,'眼'+side,'eyes'+side)):
        return 90
    return -1


def _bone(rig,role,override):
    if override:
        override=override if isinstance(override,str) else override.name
        if not rig or override not in rig.pose.bones:
            raise ValueError('找不到指定的骨骼 '+override)
        return override
    if not rig:
        return ''
    candidates=[(_bone_score(b.name,role),b.bone.use_deform,-len(b.name),b.name)
                for b in rig.pose.bones]
    candidates=[b for b in candidates if b[0]>=0]
    return max(candidates)[-1] if candidates else ''


def _rig_of(obj):
    if obj.type=='ARMATURE':
        return obj
    if obj.type in _MESH_TYPES:
        found=obj.find_armature()
        if found:
            return found
    p=obj.parent
    while p:
        if p.type=='ARMATURE':
            return p
        p=p.parent
    return None


def _eligible(obj):
    return (obj and not obj.get(_TAG) and not obj.get('pvcs_generated'))


def _root(obj):
    while obj.parent:
        obj=obj.parent
    return obj


def _selection(scene,objects,armature):
    if isinstance(objects,(str,bpy.types.Object)):
        objects=[objects]
    selected=[scene.objects.get(o) if isinstance(o,str) else o for o in (objects or [])]
    selected=[ob for ob in selected if _eligible(ob) and scene.objects.get(ob.name)==ob]
    active=bpy.context.view_layer.objects.active
    if not selected and not armature and _eligible(active) and active.type=='ARMATURE':
        if scene.objects.get(active.name)==active:
            selected=[active]
    if isinstance(armature,str) and armature:
        armature=scene.objects.get(armature)
        if not armature:
            raise ValueError('指定的骨架不在当前场景')
    if armature and (armature.type!='ARMATURE' or scene.objects.get(armature.name)!=armature):
        raise ValueError('指定对象必须是当前场景的骨架')
    expanded=set(selected)
    for ob in selected:
        if ob.type in {'EMPTY','ARMATURE'}:
            expanded.update(ob.children_recursive)
    expanded={o for o in expanded if _eligible(o) and scene.objects.get(o.name)==o}
    rigs={r for r in (_rig_of(o) for o in expanded) if r}
    if not armature and len(rigs)>1:
        raise ValueError('检测到多套骨架，请选择一位角色或手动指定骨架')
    rig=armature or next(iter(rigs),None)
    if rig:
        if scene.objects.get(rig.name)!=rig:
            raise ValueError('网格引用了其他场景中的骨架')
        if not armature and active in selected and active.type in _MESH_TYPES and not _rig_of(active):
            raise ValueError('当前激活的网格未绑定所选骨架，请单独选择角色或明确指定骨架')
        # Include meshes bound by modifier even when the rig is not their parent.
        expanded={o for o in scene.objects if _eligible(o) and o.type in _MESH_TYPES and _rig_of(o)==rig}
    meshes=sorted((o for o in expanded if o.type in _MESH_TYPES and not o.hide_render
                   and not o.get(_TAG)),key=lambda ob:ob.name)
    if not meshes:
        raise ValueError('请选中可渲染的角色网格、其父级空物体或绑定骨架')
    if not rig and len({_root(o) for o in meshes})>1:
        raise ValueError('无骨架选择中包含多个独立对象，请单选角色或选择角色共同父级以排除舞台')
    return rig,meshes


def _material_rank(name):
    n=_clean(name)
    if _bad(n) or any(t in n for t in ('outline','shine','sclera','eye_hi','eye+','eye_+','轮廓','白目')):
        return 0
    if any(t in n for t in ('iris','pupil','瞳','虹膜','眼珠','黑目')):
        return 3
    if re.search(r'(?:^|[^a-z])eyes?(?:ball)?(?:[^a-z]|$)',n) or n.endswith(('eye','eyeball','眼睛','眼球')):
        return 2
    return 0


def _without_glints(vertices, faces, indices):
    """Discard tiny, displaced islands on a pair of dominant iris patches.

    Use rest space even when an eyelid morph flattens an iris. Keep complete
    nested rings, centrally placed pupils and unrelated disconnected pieces.
    """
    if len(indices)<40 or len(indices)>12000:
        return indices
    edges={i:set() for i in indices}
    for vs in faces:
        if not vs: continue
        a=vs[0]
        for b in vs[1:]:
            edges[a].add(b)
            edges[b].add(a)
    todo=set(indices)
    groups=[]
    while todo:
        seed=todo.pop()
        patch={seed}
        stack=[seed]
        while stack:
            for j in edges[stack.pop()]:
                if j in todo:
                    todo.remove(j)
                    patch.add(j)
                    stack.append(j)
        points=[vertices[i].co for i in patch]
        lo,hi=Vector(tuple(map(min,zip(*points)))),Vector(tuple(map(max,zip(*points))))
        groups.append(((hi-lo).length,(lo+hi)*.5,patch))
    if len(groups)<4: return indices
    groups.sort(key=lambda g:-g[0])
    d=groups[0][0]
    if d<1e-7 or groups[1][0]<.78*d: return indices
    large=[g for g in groups if g[0]>.75*d and len(g[2])>=12]
    if not large: return indices
    a=large[0][1]
    b=max((g[1] for g in large),key=lambda v:(v-a).length)
    if not 1.15*d<(b-a).length<5.5*d: return indices
    if any(min((g[1]-a).length,(g[1]-b).length)>.20*d for g in large): return indices
    remove=[set(),set()]
    for radius,p,patch in groups:
        da,db=(p-a).length,(p-b).length
        if radius<=.30*d and .075*d<min(da,db)<.405*d:
            remove[int(db<da)].update(patch)
    if not all(remove): return indices
    return indices.difference(*remove)


def _eye_geometry(meshes,dg,bone_names,heads,height,head_name):
    """Prefer iris-specific surfaces. A named eye object can also stand alone."""
    winners=[None,None]
    for original in meshes:
        if original.type!='MESH':
            continue
        ob=original.evaluated_get(dg)
        mesh=ob.data
        ranks={i:_material_rank(m.material.name) for i,m in enumerate(ob.material_slots) if m.material}
        ranks={i:r for i,r in ranks.items() if r}
        side_scores=[_bone_score(ob.name,k) for k in ('L','R')]
        if not ranks and max(side_scores)<0:
            continue
        sets={}
        pieces={}
        for poly in mesh.polygons:
            rank=ranks.get(poly.material_index,0)
            if rank:
                vs=tuple(poly.vertices)
                sets.setdefault(rank,set()).update(vs)
                pieces.setdefault(rank,[]).append(vs)
        if len(mesh.vertices)==len(original.data.vertices) and len(mesh.polygons)==len(original.data.polygons):
            for rank in pieces:
                sets[rank]=_without_glints(original.data.vertices,pieces[rank],sets[rank])
        if not sets and max(side_scores)>=0 and len(mesh.vertices):
            sets={1:range(len(mesh.vertices))}
        groups=[ob.vertex_groups.get(n) if n else None for n in bone_names]
        skull=ob.vertex_groups.get(head_name) if head_name else None
        for rank,indices in sets.items():
            if len(indices)<3: continue
            buckets=[[],[]]
            ids=[[],[]]
            # If neither eye is named, accept only two clearly separated
            # iris patches along the mesh's local left/right axis.
            split=None
            if max(side_scores)<0 and not all(h is not None for h in heads):
                xs=sorted(mesh.vertices[i].co.x for i in indices)
                if len(xs)>=6 and xs[-1]>xs[0]:
                    gap,i=max((xs[i]-xs[i-1],i) for i in range(3,len(xs)-2))
                    if gap>.14*(xs[-1]-xs[0]) and .15<=i/len(xs)<=.85:
                        split=(xs[i]+xs[i-1])*.5
            for idx in indices:
                v=mesh.vertices[idx]
                pos=ob.matrix_world@v.co
                group_side=next((i for i,g in enumerate(groups) if g and
                                 any(w.group==g.index and w.weight>.50 for w in v.groups)),None)
                if group_side is not None:
                    side=group_side
                elif max(side_scores)>0:
                    side=side_scores.index(max(side_scores))
                elif all(h is not None for h in heads):
                    side=int((pos-heads[1]).length_squared<(pos-heads[0]).length_squared)
                elif split is not None:
                    side=int(v.co.x<split)
                else:
                    continue
                buckets[side].append(pos)
                ids[side].append(idx)
            for side,pts in enumerate(buckets):
                if len(pts)<3: continue
                avg=Vector(tuple(math.fsum(col)/len(pts) for col in zip(*pts)))
                if heads[side] is not None and (avg-heads[side]).length>height*.11: continue
                if max((v-avg).length for v in pts)>height*.19: continue
                # The character may have gaze controls while the actual iris
                # is rigidly skinned to the skull. Check the evaluated weights.
                bound=''
                for g in (groups[side],skull):
                    if g and all(any(w.group==g.index and w.weight>=.9999
                                    for w in mesh.vertices[j].groups) for j in ids[side]):
                        bound=g.name
                        break
                score=(rank,len(pts))
                if not winners[side] or score>winners[side][0]:
                    winners[side]=(score,avg,original.name,bound,ids[side])
    if all(winners) and .001*height<(winners[0][1]-winners[1][1]).length<.48*height:
        return winners
    return [None,None]


def _context(scene):
    if scene!=bpy.context.scene:
        raise ValueError('请先切换至待处理场景')
    bpy.context.view_layer.update()
    return bpy.context.evaluated_depsgraph_get()


def _anchor_matrix(obj,bone,dg):
    ev=obj.evaluated_get(dg)
    return ev.matrix_world@ev.pose.bones[bone].matrix if bone else ev.matrix_world.copy()


def _face_front(anchors,skull):
    fallback=Vector((0.,-1.,0.))
    if len(anchors)!=2:
        return fallback
    a,b=(p[2] for p in anchors)
    v=a-b
    n=Vector((v.y,-v.x,0.))
    if n.length<1.e-7:
        return fallback
    if skull is not None and n.dot((a+b)*.5-skull)<0:
        n.negate()
    return n.normalized()


def _morphs(mesh_obj,rig,bone,indices,dg):
    """Iris centroid offsets in rest-bone coordinates. Only simple skinning.

    Source meshes and Key data remain untouched. Limit to a short linear
    expression per axis, with no Python callback or registered namespace.
    """
    keys=mesh_obj.data.shape_keys
    if not keys or not keys.use_relative or not rig or not bone:
        return []
    mods=[m for m in mesh_obj.modifiers if m.show_viewport]
    if (len(mods)!=1 or mods[0].type!='ARMATURE' or mods[0].object!=rig or
        not mods[0].use_vertex_groups or mods[0].vertex_group or
        rig.data.bones[bone].use_relative_parent or not rig.data.bones[bone].use_deform or
        max(indices)>=len(mesh_obj.data.vertices)):
        return []
    transform=(rig.data.bones[bone].matrix_local.inverted_safe() @
               rig.evaluated_get(dg).matrix_world.inverted_safe() @
               mesh_obj.evaluated_get(dg).matrix_world).to_3x3()
    terms=[]
    for k in keys.key_blocks[1:]:
        if k.mute or k.vertex_group:
            continue
        data=k.data
        ref=k.relative_key.data
        offset=transform@(sum((data[i].co-ref[i].co for i in indices),Vector())/len(indices))
        if offset.length>1.e-8:
            terms.append(dict(name=k.name,offset=list(offset),baseline=float(k.value)))
    # Blender expressions are limited in length. Reject the whole correction
    # if it cannot be represented, rather than partially tracking one eye.
    if len(terms)>40 or any(len(_shape_expression([t['offset'][j] for t in terms])[0])>250
                            for j in range(3)):
        return []
    return terms


def _shape_expression(values):
    # Many facial expression presets share exactly the same iris displacement.
    # Group equal multipliers for Blender's restricted expression evaluator.
    groups={}
    selected=[]
    for index,v in enumerate(values):
        if abs(v)<=1.e-10:
            continue
        symbol='v'+str(len(selected))
        selected.append(index)
        groups.setdefault(f'{v:.7g}',[]).append(symbol)
    expression='+'.join(f"({'+'.join(names)})*{v}" for v,names in groups.items())
    return expression,selected


def analyze(scene,objects,*,armature=None,head=None,left_eye=None,right_eye=None):
    """Inspect one selected character. Optional overrides are bone names."""
    rig,meshes=_selection(scene,objects,armature)
    dg=_context(scene)
    actual=rig.evaluated_get(dg) if rig else None
    heads=[]
    names=[_bone(rig,'L',left_eye),_bone(rig,'R',right_eye)]
    head_name=_bone(rig,'head',head)
    if names[0] and names[0]==names[1]:
        raise ValueError('左右眼不能指定同一根骨骼')
    pts=[];sizes={}
    for original in meshes:
        ob=original.evaluated_get(dg)
        corners=[ob.matrix_world@Vector(c) for c in ob.bound_box]
        if not corners or all(tuple(c)==(-1.,-1.,-1.) for c in ob.bound_box):
            continue
        pts.extend(corners)
        sizes[original.name]=(corners[6]-corners[0]).length
    if not pts:
        raise ValueError('没有可用的角色包围盒')
    lo=Vector(tuple(map(min,zip(*pts))));hi=Vector(tuple(map(max,zip(*pts))))
    center=(hi+lo)*.5
    height=float(hi.z-lo.z)
    if height<1e-6 or not all(math.isfinite(v) for v in (*lo,*hi)):
        raise ValueError('角色高度无效，请检查姿态与缩放')
    if not rig and max(hi.x-lo.x,hi.y-lo.y)>height*3.5:
        raise ValueError('所选网格接近水平地面或舞台，请选择直立人物网格或明确指定骨架')
    for n in names:
        heads.append(actual.matrix_world@actual.pose.bones[n].head if n else None)
    warnings=[]
    geo=_eye_geometry(meshes,dg,names,heads,height,head_name)
    head_center=None
    if head_name:
        pb=actual.pose.bones[head_name]
        head_center=actual.matrix_world@pb.head.lerp(pb.tail,.54)
    base=rig.name if rig else max(sizes,key=sizes.get)
    anchors=[]
    morphs=[[],[]]
    if all(geo):
        source='iris_bones' if all(names) else 'eye_meshes'
        confidence=.98 if all(names) else .88
        for i,(_,p,obname,weight,indices) in enumerate(geo):
            parent=names[i] if (left_eye,right_eye)[i] else weight or names[i]
            anchors.append((rig.name if parent else obname,parent,p))
            if weight and weight==parent:
                morphs[i]=_morphs(scene.objects[obname],rig,parent,indices,dg)
        if head_name and any(a[1]==head_name for a in anchors):
            warnings.append('虹膜由头骨变形，按实际蒙皮跟随头骨上的双眼位置')
    elif all(p is not None for p in heads) and (heads[0]-heads[1]).length>height*.001:
        source='eye_bones';confidence=.88
        anchors=[(rig.name,n,pt) for n,pt in zip(names,heads)]
        warnings.append('眼骨中心用于近似眼位，特写可手动微调焦点')
    elif head_center is not None:
        source='head_bone';confidence=.62
        anchors=[(rig.name,head_name,head_center)]
        warnings.append('未识别完整双眼，焦点跟随头骨中段')
    else:
        source='bounds';confidence=.32
        estimate=Vector((center.x,center.y,lo.z+.90*height))
        anchors=[(base,'',estimate)]
        warnings.append('按直立角色包围盒估算眼高，坐姿、头饰或非人形角色请手动调整')
    mid=sum((a[2] for a in anchors),Vector())/len(anchors)
    front=_face_front(anchors,head_center)
    refs=[]
    for i,(ob,bone,p) in enumerate(anchors):
        mat=_anchor_matrix(scene.objects[ob],bone,dg)
        if abs(mat.to_3x3().determinant())<1.e-16:
            raise ValueError('跟随目标的缩放接近零，请检查骨架或角色对象')
        refs.append(dict(object=ob,bone=bone,point=list(p),local=list(mat.inverted_safe()@p),
                         mesh=geo[i][2] if geo[i] else '',morphs=morphs[i]))
    if head_center is None:
        head_center=mid.copy()
    return dict(center=list(center),height=height,bounds_min=list(lo),bounds_max=list(hi),
                head_center=list(head_center),eye_center=list(mid),source=source,confidence=confidence,
                armature=rig.name if rig else '',head=head_name,left_eye=names[0],right_eye=names[1],
                meshes=[o.name for o in meshes],warnings=warnings,
                anchors=refs,recommended_front=list(front),
                front_degrees=math.degrees(math.atan2(front.x,-front.y)),
                iris_vertices=[g[0][1] if g else 0 for g in geo])


def _helper(scene,camera,role,size):
    for o in scene.objects:
        if o.type!='EMPTY' or not o.get(_TAG) or not o.get(_OWNER):
            continue
        if o.get(_OWNER)==camera and o.get('role')==role:
            o[_TAG]=camera.name
            o.empty_display_size=size
            return o
        if o.get(_OWNER)!=camera and o.get(_TAG)==camera.name:
            o[_TAG]=o[_OWNER].name
    o=bpy.data.objects.new('PV • '+role,None)
    o[_TAG]=camera.name
    o[_OWNER]=camera
    o['role']=role
    scene.collection.objects.link(o)
    o.empty_display_type='PLAIN_AXES'
    o.empty_display_size=size
    return o


def _camera(scene,camera):
    if not camera or camera.type!='CAMERA' or scene.objects.get(camera.name)!=camera or camera.data.type!='PERSP':
        raise ValueError('请选择场景内的透视相机')
    if not camera.is_editable:
        raise ValueError('请使用可编辑的本地相机')
    if camera.data.users>1 or not camera.data.is_editable:
        camera.data=camera.data.copy()


def _anchor_position(scene,a,dg):
    parent=scene.objects.get(a['object'])
    if not parent or (a['bone'] and (not parent.pose or a['bone'] not in parent.pose.bones)):
        raise ValueError('角色或骨骼已更新，请重新识别')
    if 'local' not in a:
        return Vector(a['point']),None,[]
    transform=_anchor_matrix(parent,a['bone'],dg)
    base=Vector(a['local'])
    keys=None
    if a.get('morphs'):
        eye=scene.objects.get(a['mesh'])
        keys=eye.data.shape_keys if eye and eye.type=='MESH' else None
        if not keys or any(t['name'] not in keys.key_blocks for t in a['morphs']):
            raise ValueError('眼部形态键已更新，请重新识别')
        for t in a['morphs']:
            base-=Vector(t['offset'])*float(t['baseline'])
    terms=[(keys.key_blocks[t['name']],Vector(t['offset'])) for t in a.get('morphs',())]
    origin=transform@base
    current=transform@(base+sum((offset*k.value for k,offset in terms),Vector()))
    return origin,current,terms


def _shape_follow(marker,terms):
    for axis in range(3):
        expression,selected=_shape_expression([offset[axis] for _,offset in terms])
        if not selected:
            continue
        curve=marker.driver_add('delta_location',axis)
        # The default 0/1 mapping snaps tiny positive eyelid motion to 0.
        # This is a newly created helper driver, not a source animation.
        curve.keyframe_points.clear()
        d=curve.driver
        d.type='SCRIPTED'
        for index,i in enumerate(selected):
            key=terms[i][0]
            v=d.variables.new()
            v.name='v'+str(index)
            v.type='SINGLE_PROP'
            var=v.targets[0]
            var.id_type='KEY'
            var.id=key.id_data
            var.data_path=key.path_from_id('value')
        d.expression=expression


def install(scene,camera,info,*,fstop=7.4):
    """Attach reusable helpers to evaluated bones/objects. Set camera DOF only."""
    stop=float(fstop)
    if not math.isfinite(stop) or not .1<=stop<=128:
        raise ValueError('光圈值应在 0.1 至 128 之间')
    refs=info['anchors']
    if len(refs) not in (1,2):
        raise ValueError('无效的跟随目标')
    dg=_context(scene)
    positions=[_anchor_position(scene,a,dg) for a in refs]
    expected=sum((p if c is None else c for p,c,_ in positions),Vector())/len(refs)
    _camera(scene,camera)
    helpers=[]
    height=info['height']
    for i,ref in enumerate(refs):
        role='眼位.'+('L' if i==0 else 'R')
        marker=_helper(scene,camera,role,height*.003)
        if marker.animation_data:
            for axis in range(3):
                marker.driver_remove('delta_location',axis)
        marker.delta_location=(0.,0.,0.)
        marker.parent=scene.objects[ref['object']]
        marker.parent_type='BONE' if ref['bone'] else 'OBJECT'
        marker.parent_bone=ref['bone']
        marker.matrix_parent_inverse=Matrix.Identity(4)
        marker.matrix_basis=Matrix.Identity(4)
        helpers.append(marker)
    # Use Blender's evaluated parent matrix, accounting for bone tail offsets,
    # relative parenting and transformed armatures without changing the rig.
    _context(scene)
    for ob,(pt,_,terms) in zip(helpers,positions):
        ob.location=ob.matrix_world.inverted_safe()@pt
        if terms:
            _shape_follow(ob,terms)
    target=_helper(scene,camera,'双眼焦点',height*.007)
    target.constraints.clear()
    if len(refs)==1:
        for o in list(scene.objects):
            if o.type=='EMPTY' and o.get(_OWNER)==camera and o.get('role')=='眼位.R':
                if o.users<=1:
                    bpy.data.objects.remove(o,do_unlink=True)
                else:
                    o.parent=None
                    o.parent_bone=''
                    o.animation_data_clear()
    target.matrix_basis=Matrix.Identity(4)
    for i,ob in enumerate(helpers):
        c=target.constraints.new('COPY_LOCATION')
        c.target=ob
        c.owner_space=c.target_space='WORLD'
        c.influence=1./(i+1)
    _context(scene)
    mid=target.matrix_world.translation.copy()
    if (mid-expected).length>max(height*1e-4,1e-6):
        raise ValueError('跟随目标未正确求值，请检查视图层和骨架缩放')
    z=(mid-camera.matrix_world.translation).dot(-camera.matrix_world.col[2].xyz.normalized())
    dof=camera.data.dof
    dof.focus_subtarget=''
    dof.focus_object=target
    dof.focus_distance=max(z,.0001)
    dof.aperture_fstop=stop
    dof.use_dof=True
    _context(scene)
    return dict(focus_object=target.name,helpers=[o.name for o in helpers]+[target.name],
                morph_counts=[len(terms) for _,_,terms in positions],
                source=info['source'],focus_distance=float(z),midpoint=list(mid),fstop=float(dof.aperture_fstop),
                warnings=[] if z>0 else ['焦点位于镜头后方，请先完成相机构图'])


def frame_camera(scene,camera,info,*,shot='portrait',front=(0,-1,0)):
    """Frame an upright subject, using the actual sensor fit and aspect ratio."""
    if shot not in ('full','half','portrait'):
        raise ValueError('shot must be full, half or portrait')
    if front is None or (isinstance(front,str) and front=='AUTO'):
        front=info.get('recommended_front',(0,-1,0))
    outward=Vector(front)
    if len(outward)!=3 or outward.length<1.e-6 or not all(math.isfinite(x) for x in outward):
        raise ValueError('无效的相机朝向')
    outward.normalize()
    _context(scene)
    _camera(scene,camera)
    d=camera.data
    d.lens={'full':55.,'half':70.,'portrait':85.}[shot]
    d.shift_x=d.shift_y=0.
    corners=d.view_frame(scene=scene)
    w=max(abs(v.x/v.z) for v in corners)
    h=max(abs(v.y/v.z) for v in corners)
    q=(-outward).to_track_quat('-Z','Y')
    t=info['height']
    eye=Vector(info['eye_center'])
    if shot=='full':
        aim=Vector(info['center'])
        lo,hi=info['bounds_min'],info['bounds_max']
        box=[Vector((x,y,z)) for x in (lo[0],hi[0]) for y in (lo[1],hi[1]) for z in (lo[2],hi[2])]
        local=[q.inverted()@(p-aim) for p in box]
        distance=max(p.z+max(abs(p.x)/w,abs(p.y)/h)/.91 for p in local)
    else:
        tall,wide,offset=(.64,.32,.176) if shot=='half' else (.318,.20,.048)
        # Keep the crown in frame on seated poses as well as standing ones.
        # Limit adjustment for raised weapons or very high accessories.
        rise=min(.175,max(0.,(info['bounds_max'][2]-eye.z)/t))
        tall=max(tall,2.25*(rise+offset))
        distance=max(t*tall/(2*h),t*wide/(2*w))
        aim=eye-(q@Vector((0,t*offset,0)))
    camera.matrix_world=Matrix.Translation(aim+outward*distance)@q.to_matrix().to_4x4()
    d.clip_start=min(d.clip_start,max(.0001,t*.005))
    d.clip_end=max(d.clip_end,distance+5*t)
    _context(scene)
    return dict(shot=shot,aim=list(aim),distance=float(distance),lens_mm=float(d.lens),
                camera=camera.name,location=list(camera.matrix_world.translation))
