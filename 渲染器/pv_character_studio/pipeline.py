"""Non-destructive studio setup for a single selected rig in the current scene."""
from math import sin, cos, tau, atan2
from uuid import uuid4
import bpy
from mathutils import Vector
from . import character_focus as focus, roles, surfaces, studio, accents, postfx

TRACK = {'iris_bones':'虹膜与双眼骨', 'eye_bones':'双眼骨', 'eye_meshes':'双眼网格',
         'head_bone':'头骨估算', 'bounds':'身高估算'}
CAM_TAG = 'pvcs_camera_owner'

def _analyze(scene, selected, cfg):
    info = focus.analyze(scene, selected, armature=cfg.rig, head=cfg.head or None,
                         left_eye=cfg.left_eye or None, right_eye=cfg.right_eye or None)
    obs = [scene.objects[n] for n in info['meshes'] if not scene.objects[n].get('pvcs_generated')]
    if not obs:
        raise ValueError('请选择人物网格或骨架')
    for ob in obs:
        if not ob.is_editable or len(ob.users_scene)>1:
            raise ValueError('人物对象被多个场景共享或处于只读状态，请先创建独立本地副本')
    cfg.detected = TRACK[info['source']] + '  ·  ' + ' / '.join(n for n in
                    (info['left_eye'],info['right_eye']) if n)
    if len(info['anchors'])==2 and info['head'] and all(a['bone']==info['head'] for a in info['anchors']):
        cfg.detected='双眼虹膜  ·  跟随 '+info['head']
    cfg.warning = ' '.join(info['warnings'])
    return info, obs

def scan(scene, selected):
    cfg=scene.pvcs
    if cfg.active:
        raise ValueError('请先恢复当前角色，再识别新角色')
    selected=[o for o in selected if o and not o.get('pvcs_generated')]
    info,obs=_analyze(scene, selected, cfg)
    cfg.rows.clear()
    cfg.targets.clear()
    for ob in obs:
        cfg.targets.add().obj=ob
        for i,slot in enumerate(ob.material_slots):
            mat=slot.material
            if not mat: continue
            row=cfg.rows.add()
            row.obj=ob
            row.index=i
            row.orig=mat
            row.link=slot.link
            row.inferred=roles.classify(mat.name)
            row.name=mat.name
    cfg.index=0
    cfg.status=f'{len(obs)} 个角色对象  ·  {len(cfg.rows)} 个材质槽'
    return info

def _slot(row):
    if not row.obj or row.index>=len(row.obj.material_slots): return None
    return row.obj.material_slots[row.index]

def _check(scene, cfg):
    if cfg.owner and any(s!=scene and s.pvcs.owner==cfg.owner for s in bpy.data.scenes):
        raise ValueError('检测到工作室的场景副本，请在独立工程中操作')
    for row in cfg.rows:
        slot=_slot(row)
        expected=row.orig if cfg.comparing else (row.edited or row.orig)
        if not slot or not expected or slot.material!=expected or not row.obj.is_editable or (
               slot.link!=('OBJECT' if row.edited else row.link)):
            raise ValueError('材质槽有外部更改，请先恢复并重新识别')
    if cfg.active and (not scene.camera or scene.camera.get(CAM_TAG)!=cfg.owner):
        raise ValueError('当前相机已更改，请先恢复再应用')

def compare_materials(scene):
    cfg=scene.pvcs
    if not cfg.active: raise ValueError('请先应用效果')
    _check(scene,cfg)
    if any(t.obj and len(t.obj.users_scene)>1 for t in cfg.targets):
        raise ValueError('其他场景正在共享人物对象，请先独立化')
    for row in cfg.rows:
        if row.edited:
            _slot(row).material=row.edited if cfg.comparing else row.orig
    cfg.comparing=not cfg.comparing
    bpy.context.view_layer.update()
    return '原材质' if cfg.comparing else '增强材质'

def _own_groups(mat):
    if not mat or not mat.node_tree or not mat.get('pvcs_surface'):return
    for node in mat.node_tree.nodes:
        # Lighting groups are shared by profile. Detail switches must never
        # edit their internals, even when only one slot uses that profile.
        if (node.type=='GROUP' and node.node_tree and not node.get('pvcs_toonlight')
                and node.node_tree.get('pvcs_surface')==mat['pvcs_surface']):
            yield node.node_tree


def _add_fringe(mat,info,strength):
    from . import fringe
    if not info: return
    tree=next(_own_groups(mat))
    final=next(n for n in tree.nodes if n.type=='MIX_RGB' and n.label=='保留原色')
    pin=final.inputs[2]
    old=pin.links[0].from_socket
    if not fringe.apply(mat,info,strength=1.)['changed']:return
    shaded=pin.links[0].from_socket
    switch=tree.nodes.new('ShaderNodeMixRGB')
    switch.label='发际柔影 1.1'
    switch.location=(shaded.node.location.x+245,shaded.node.location.y)
    switch['pvcs_11_mix']=True
    switch['pvcs_field']='bangs'
    switch.inputs[0].default_value=strength
    tree.links.new(old,switch.inputs[1])
    tree.links.new(shaded,switch.inputs[2])
    tree.links.new(switch.outputs[0],pin)
    mat['pvcs_shadow']=True


def sync_lighting(cfg):
    from . import toonlight
    return toonlight.sync(cfg)


def sync_detail(cfg,field):
    # Slider callbacks only touch generated constant factors. Do not force a
    # dependency graph evaluation or reconstruct geometry on every UI event.
    if not cfg.active or not cfg.owner:return
    if any(s!=cfg.id_data and s.pvcs.owner==cfg.owner for s in bpy.data.scenes):return
    value=float(getattr(cfg,field))
    for r in cfg.rows:
        if not r.edited or not r.edited.get('pvcs_11') or r.edited.get('pvcs_surface')!=cfg.owner:continue
        if not r.obj or len(r.obj.users_scene)>1:continue
        for group in _own_groups(r.edited):
            if group.users!=1 or group.library:continue
            for node in group.nodes:
                if node.get('pvcs_field')!=field or not node.get('pvcs_11_mix'):continue
                if node.inputs[0].is_linked:continue
                node['pvcs_11_factor']=value
                if not cfg.base_only:node.inputs[0].default_value=value
                group.update_tag()


def compare_details(scene):
    cfg=scene.pvcs
    if not cfg.active or cfg.comparing:raise ValueError('请先切到增强材质')
    _check(scene,cfg)
    pairs=[]
    for row in cfg.rows:
        for group in _own_groups(row.edited):
            for node in group.nodes:
                if 'pvcs_11_factor' in node:
                    if node.inputs[0].is_linked or group.users!=1:
                        raise ValueError('精修节点被共享或重接，已保留现有设置')
                    pairs.append((group,node))
    if not pairs: raise ValueError('当前材质尚未添加精修层，请先更新效果')
    for group,node in pairs:
        if not cfg.base_only: node['pvcs_11_factor']=node.inputs[0].default_value
        node.inputs[0].default_value=node['pvcs_11_factor'] if cfg.base_only else 0.
        group.update_tag()
    cfg.base_only=not cfg.base_only
    return '已暂时关闭脸、眼、发精修' if cfg.base_only else '已开启脸、眼、发精修'


def _discard(mat,owner):
    if not mat or mat.users or mat.get('pvcs_surface')!=owner: return
    groups={n.node_tree for n in mat.node_tree.nodes if n.type=='GROUP' and n.node_tree and
            n.node_tree.get('pvcs_surface')==owner} if mat.node_tree else set()
    bpy.data.materials.remove(mat)
    for g in groups:
        if not g.users: bpy.data.node_groups.remove(g)

def _materials(cfg, analysis, camera):
    from . import contact, portrait, face, fringe, toonlight
    height=analysis['height']
    hair_shadows={}
    marks={}
    role_map={}
    for r in cfg.rows:
        role_map.setdefault(r.obj,{})[r.index]=r.inferred if r.role=='AUTO' else r.role
    if cfg.strength and (cfg.portrait or cfg.eye_detail or cfg.face_detail or cfg.bangs):
        for ob,labels in role_map.items():
            if ob.type=='MESH' and 'IRIS' in labels.values():
                marks[ob]=portrait.prepare(ob,labels)
                if cfg.bangs and 'FACE' in labels.values() and 'HAIR' in labels.values():
                    hair_shadows[ob]=fringe.prepare(ob,labels)
    changed=0
    for row in cfg.rows:
        kind=row.inferred if row.role=='AUTO' else row.role
        row.message=roles.NAMES.get(kind,'原样')
        # An explicit opt-out is stronger than automatic classification.
        # Small emission overlays still need to respond to the same lights.
        if row.role=='SKIP':
            continue
        original=row.orig.node_tree
        terminal=surfaces._pick(original) if original else None
        refine=bool(cfg.strength) and kind not in ('SKIP','OTHER','LIGHT_ONLY')
        emission=terminal is not None and terminal.type=='EMISSION'
        if not terminal or (not emission and not refine):
            row.message='保留原理化受光' if terminal else '保留原着色'
            continue
        slot=_slot(row)
        new=row.orig.copy()
        new.use_fake_user=False
        new.name='PV • '+row.orig.name
        new['pvcs_surface']=cfg.owner
        new['pvcs_role']=kind
        try:
            enhanced=False
            if refine:
                result=surfaces.enhance(new,kind,palette=cfg.palette,strength=cfg.strength,detail=cfg.detail,
                    hair_detail=cfg.hair_detail,hair_axis=cfg.hair_axis,hair_object=row.obj,hair_slot=row.index)
                enhanced=result['changed']
                row.message=result['message']
            if enhanced:
                existing={n.node_tree for n in original.nodes if n.type=='GROUP'}
                for n in new.node_tree.nodes:
                    if (n.type=='GROUP' and n.node_tree and n.node_tree not in existing
                            and n.node_tree.get('pvcs_generated') and n.name.startswith('PVCS')):
                        n.node_tree['pvcs_surface']=cfg.owner
                if row.obj in marks and kind in {'FACE','IRIS','SCLERA'}:
                    if portrait.apply(new,kind,marks[row.obj],strength=cfg.portrait,eye_detail=cfg.eye_detail)['changed']:
                        row.message+=' · 局部光'
                        new['pvcs_portrait']=True
                    if kind=='FACE':
                        mark=marks[row.obj]
                        result=face.apply(new,row.obj,row.index,mark,camera,analysis,cfg.face_detail)
                        if result:
                            new['pvcs_face_details']=result['regions']
                            new['pvcs_dynamic_face']=result['dynamic']
                        if row.obj in hair_shadows and mark.get('slots',{}).get(row.index)=='FACE':
                            _add_fringe(new,hair_shadows[row.obj],cfg.bangs)
                for group in _own_groups(new):
                    for node in group.nodes:
                        if node.get('pvcs_11_mix'):
                            if 'pvcs_field' not in node:
                                node['pvcs_field']={'FACE':'face_detail','IRIS':'eye_detail',
                                                    'SCLERA':'eye_detail','HAIR':'hair_detail'}[kind]
                            node['pvcs_11_factor']=node.inputs[0].default_value
                            new['pvcs_11']=True
                if cfg.contact and contact.apply(new,kind,height=height,strength=cfg.contact)['changed']:
                    row.message+=' · 接触'
                    new['pvcs_contact']=True
            # The scene light response wraps the finished colour. It remains
            # live even when material strength or the 1.1 detail switch is zero.
            lit=emission and toonlight.attach(new,kind,cfg)
            if lit:
                new['pvcs_12']=True
                row.message=(row.message+' · 受光') if enhanced else '仅跟随光照'
            if enhanced or lit:
                row.edited=new
                slot.link='OBJECT'
                slot.material=new
                changed+=1
        finally:
            if not row.edited: _discard(new,cfg.owner)
    return changed

def _restore_slots(cfg):
    kept=0
    for row in cfg.rows:
        mat=row.edited
        if not mat: continue
        slot=_slot(row)
        if slot and slot.link=='OBJECT' and slot.material==(row.orig if cfg.comparing else mat) and row.orig and row.obj.is_editable:
            if row.link=='DATA':
                slot.material=None
                slot.link='DATA'
            else:
                slot.material=row.orig
        else: kept+=1
        row.edited=None
        row.message=''
        _discard(mat,cfg.owner)
    return kept

def _camera(scene, cfg, info, front, follow):
    src=cfg.source_cam
    if follow:
        cam=src.copy()
        cam.data=src.data.copy()
    else:
        cam=bpy.data.objects.new('PV • 机位',bpy.data.cameras.new('PV • 人像镜头'))
    cam.name='PV • '+('原运镜跟焦' if follow else '人像镜头')
    cam[CAM_TAG]=cam.data[CAM_TAG]=cfg.owner
    cam['pvcs_generated']=True
    cam.use_fake_user=cam.data.use_fake_user=False
    scene.collection.objects.link(cam)
    scene.camera=cam
    if not follow:
        shot='half' if cfg.shot=='AUTO' else cfg.shot.lower()
        focus.frame_camera(scene,cam,info,shot=shot,front=front)
        if cfg.breath>0:
            # Lens modulation is confined to the new camera. No source actions.
            period=max(1.,4.8*scene.render.fps/scene.render.fps_base)
            cam.data.driver_add('lens').driver.expression=(
                f'{cam.data.lens:.6f}*(1+{.009*cfg.breath:.7f}*sin((frame-{scene.frame_start})*{tau/period:.9f}))')
    try:
        result=focus.install(scene,cam,info,fstop=cfg.fstop)
    finally:
        for h in scene.objects:
            if h.get('_pv_focus_camera')==cam:
                h[CAM_TAG]=cfg.owner
                h['pvcs_generated']=True
                h.hide_select=True
                h.hide_render=True
    if not follow and cfg.follow and shot in ('portrait','half') and len(info['anchors'])==2:
        # Keep the subject's screen position as it moves, without rotating with gaze.
        target=cam.data.dof.focus_object
        cam.location-=target.matrix_world.translation
        track=cam.constraints.new('COPY_LOCATION')
        track.name='PV • 跟随双眼位移'
        track.target=target
        track.use_offset=True
        track.owner_space=track.target_space='WORLD'
        bpy.context.view_layer.update()
    if result['warnings']:
        cfg.warning=' '.join(result['warnings'])
    return cam

def _remove_camera(scene,cfg):
    if scene.camera is None or scene.camera.get(CAM_TAG)==cfg.owner:
        scene.camera=cfg.source_cam if cfg.source_cam and cfg.source_cam.name in scene.objects else None
    owned=[o for o in scene.objects if o.get(CAM_TAG)==cfg.owner]
    for ob in sorted(owned,key=lambda o:o.type!='CAMERA'):
        if len(ob.users_scene)>1: continue
        data=ob.data
        bpy.data.objects.remove(ob,do_unlink=True)
        if data and data.get(CAM_TAG)==cfg.owner and not data.users:
            bpy.data.cameras.remove(data)
    cfg.source_cam=None

def restore(scene):
    cfg=scene.pvcs
    if not cfg.active: return 0
    if any(s!=scene and s.pvcs.owner==cfg.owner for s in bpy.data.scenes):
        raise ValueError('场景副本正在共享角色，请在独立工程中恢复')
    if any(v.obj and len(v.obj.users_scene)>1 for v in cfg.targets):
        raise ValueError('其他场景正在共享人物对象，请先独立化')
    accents.remove(scene)
    if cfg.post_added:
        result=postfx.remove(scene)
        if not result['changed']: cfg.warning=result['message']
        cfg.post_added=False
    studio.remove(scene,cfg.owner)
    _remove_camera(scene,cfg)
    kept=_restore_slots(cfg)
    cfg.active=False
    cfg.comparing=False
    cfg.base_only=False
    cfg.owner=''
    cfg.status='已恢复原设置' if not kept else f'已恢复，保留 {kept} 个外部改动'
    bpy.context.view_layer.update()
    return kept

def apply(scene):
    cfg=scene.pvcs
    if not cfg.targets: scan(scene,bpy.context.selected_objects)
    _check(scene,cfg)
    if cfg.post and (cfg.ev or cfg.end_ev) and cfg.ev_start>=cfg.ev_end:
        raise ValueError('曝光结束帧应晚于起始帧')
    if any(not t.obj or t.obj.name not in scene.objects for t in cfg.targets):
        raise ValueError('人物已变动，请先重新识别')
    src=cfg.source_cam if cfg.active else scene.camera
    follow=cfg.shot=='KEEP' or (cfg.shot=='AUTO' and src is not None)
    if follow and (not src or src.type!='CAMERA' or src.data.type!='PERSP' or src.name not in scene.objects):
        raise ValueError('没有可用的原透视相机，请选择全身、半身或特写')
    if any(marker.camera for marker in scene.timeline_markers):
        raise ValueError('存在多机位切换标记，暂不接管此场景')
    targets=[t.obj for t in cfg.targets]
    info,obs=_analyze(scene, targets, cfg)
    if set(obs)!=set(targets):
        raise ValueError('角色关联对象有变化，请恢复并重新识别')
    if cfg.active:
        restore(scene)
        # Read original iris names instead of names of temporary copies.
        info,obs=_analyze(scene,targets,cfg)
    cfg.owner=uuid4().hex
    cfg.source_cam=src
    cfg.active=True
    try:
        axis=info.get('recommended_front',(0,-1,0))
        theta=cfg.angle+(atan2(axis[0],-axis[1]) if cfg.auto_face else 0.)
        front=Vector((sin(theta),-cos(theta),0))
        cam=_camera(scene,cfg,info,front,follow)
        if follow:
            delta=cam.matrix_world.translation-Vector(info['eye_center'])
            delta.z=0
            if delta.length>1.e-5: front=delta.normalized()
        lights=cfg.studio=='ON' or (cfg.studio=='AUTO' and not any(
               o.type=='LIGHT' and not o.hide_render for o in scene.objects))
        backdrop=cfg.background=='ON' or (cfg.background=='AUTO' and src is None and
                   not scene.render.film_transparent and not any(o.type=='MESH' and o not in obs and
                   not o.hide_render for o in scene.objects))
        studio.apply(scene,info,palette=cfg.palette,lights=lights,backdrop=backdrop,front=front,owner=cfg.owner)
        if lights:
            studio.sync_lamps(cfg)
        bpy.context.view_layer.update()
        count=_materials(cfg,info,cam)
        cfg.post_added=False
        if cfg.post>0:
            result=postfx.apply(scene,palette=cfg.palette,amount=cfg.post,bloom=cfg.bloom,
                                vignette=cfg.vignette,fringe=cfg.fringe,grain=cfg.grain)
            cfg.post_added=result['changed']
            if not cfg.post_added: cfg.warning=result['message']
            if cfg.post_added and (cfg.ev or cfg.end_ev):
                from . import exposure
                ramp=exposure.apply(scene,ev=cfg.ev,end_ev=cfg.end_ev,start=cfg.ev_start,end=cfg.ev_end)
                if not ramp['changed']: cfg.warning=ramp['message']
        if cfg.outline or cfg.dust:
            accents.apply(scene,obs,info,palette=cfg.palette,outline=cfg.outline,dust=cfg.dust,front=front,classified_only=True)
        cfg.status=f'增强 {count} 个材质槽  ·  保留 {len(cfg.rows)-count} 个'
        bpy.context.view_layer.update()
        return info
    except Exception:
        restore(scene)
        raise
