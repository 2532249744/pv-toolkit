"""Bounded rotational smoothing for dense quaternion FK takes in Blender 5.3."""
bl_info = {
    "name": "MotionPolish · 动作去抖", "author": "MotionPolish",
    "version": (1, 0, 0), "blender": (5, 3, 0),
    "location": "3D 视图 > 侧栏 > 动作精修", "category": "Animation",
}
import math
import bpy
from bpy.props import FloatProperty
from mathutils import Quaternion, Vector

PREV = 'MotionPolish_previous'


def filtered(rotations, strength, limit, times=None):
    """Five-point quadratic filter in the tangent space at each rotation."""
    source = []
    for q in rotations:
        if not all(math.isfinite(v) for v in q) or q.magnitude < 1e-7:
            raise ValueError('输入含无效四元数')
        source.append(q.normalized())
    if times is None:times=range(len(source))
    result = [q.copy() for q in source]
    peak = 0.
    count = 0
    for i in range(2,len(source)-2):
        center = source[i]
        inverse = center.conjugated()
        offsets = []
        for k in (-2,-1,1,2):
            delta = inverse @ source[i+k]
            if delta.w < 0:
                delta.negate()
            v = Vector((delta.x,delta.y,delta.z))
            offsets.append(v * (2*math.atan2(v.length,delta.w)/v.length if v.length>1.e-8 else 2.))
        a,b,c,d = offsets
        # Protect cuts, fast flips and perfectly static held poses.
        if max(v.length for v in offsets) > math.radians(80):continue
        if b.length < 1e-6 and c.length < 1e-6:continue
        steps=[times[k+1]-times[k] for k in range(i-2,i+2)]
        if min(steps)==max(steps):
            correction = ((b+c)*12 - (a+d)*3) * (strength/35.)
        else:
            # A two-frame take often has a final one-frame interval. Fit in time.
            import numpy as np
            t = np.asarray(times[i-2:i+3])-times[i]
            w = np.linalg.pinv(np.column_stack((np.ones(5),t,t*t)))[0]
            correction=(a*float(w[0])+b*float(w[1])+c*float(w[3])+d*float(w[4]))*strength
        # A steadily turning joint keeps its phase. Rapid moves receive less correction.
        correction *= 1./(1.+((c-b).length/(math.radians(16)*(times[i+1]-times[i-1])))**2)
        angle = correction.length
        if angle <= 1e-6:continue
        if angle > limit:
            correction *= limit/angle
        result[i] = (center @ Quaternion(correction)).normalized()
        peak = max(peak,correction.length)
        count += 1
    return result, count, math.degrees(peak)


def curves(action):
    if (len(action.slots)!=1 or len(action.layers)!=1 or
            len(action.layers[0].strips)!=1 or action.layers[0].strips[0].type!='KEYFRAME'):
        raise ValueError('仅支持单槽、单层、单片段的动作')
    strip = action.layers[0].strips[0]
    bag = strip.channelbag(action.slots[0])
    if bag is None:raise ValueError('找不到该槽的动作曲线')
    return {(fc.data_path, fc.array_index):fc for fc in bag.fcurves}


def busy_paths(ad):
    used = {d.data_path for d in ad.drivers}
    def visit(strips):
        for st in strips:
            if st.mute:continue
            if st.type=='META':
                visit(st.strips)
            elif st.type=='CLIP' and st.action:
                for layer in st.action.layers:
                    for strip in layer.strips:
                        for bag in getattr(strip,'channelbags',()):
                            used.update(c.data_path for c in bag.fcurves)
    if ad.use_nla:
        for track in ad.nla_tracks:
            if not track.mute:visit(track.strips)
    return used


def active(arm):
    if not arm or arm.type!='ARMATURE' or not arm.animation_data or not arm.animation_data.action:
        raise ValueError('请选中带有主动作的骨架')
    if arm.animation_data.use_tweak_mode:raise ValueError('请先退出 NLA 微调模式')
    return arm.animation_data


def apply(arm, names, start, end, strength=.80, max_deg=1.25):
    ad = active(arm)
    src = ad.action
    if end-start<4:raise ValueError('帧段至少需要 5 帧')
    if not 0 < strength <= 1 or not 0 < max_deg <= 10:
        raise ValueError('强度需在 (0,1]，最大修正角需在 (0,10] 度')
    lookup, busy = curves(src),busy_paths(ad)
    changes = {}
    skipped = []
    peak, total = 0., 0
    for name in dict.fromkeys(names):
        bone = arm.pose.bones.get(name)
        if (not bone or bone.rotation_mode!='QUATERNION' or
                any(not c.mute and c.influence for c in bone.constraints)):
            skipped.append(name)
            continue
        path = bone.path_from_id('rotation_quaternion')
        fc = [lookup.get((path,k)) for k in range(4)]
        if path in busy or any(not c or c.lock or c.mute or c.modifiers or
                               (c.group and (c.group.lock or c.group.mute)) for c in fc):
            skipped.append(name)
            continue
        channels = [[(i,p) for i,p in enumerate(c.keyframe_points)
                      if start <= p.co.x <= end] for c in fc]
        ts = [p.co.x for i,p in channels[0]]
        if (len(ts)<5 or any(y-x not in (1,2) for x,y in zip(ts,ts[1:])) or
            any([p.co.x for i,p in points]!=ts for points in channels) or
            any(p.interpolation not in {'LINEAR','BEZIER'} for pts in channels for _,p in pts)):
            skipped.append(name)
            continue
        qs = [Quaternion(tuple(col[i][1].co.y for col in channels)) for i in range(len(ts))]
        new, count, delta = filtered(qs,strength,math.radians(max_deg),ts)
        if not count:continue
        total += count
        peak = max(peak,delta)
        for k,col in enumerate(channels):
            changes[path,k] = [(col[i][0],new[i][k]) for i in range(2,len(ts)-2)
                               if tuple(new[i])!=tuple(qs[i].normalized())]
    if not changes:raise ValueError('无可修正通道。请选择有密集四元数关键帧的 FK 骨，检查约束、锁定、NLA 和帧段')
    dst = src.copy()
    try:
        target = curves(dst)
        for k,records in changes.items():
            curve = target[k]
            for index,value in records:
                key = curve.keyframe_points[index]
                key.co_ui.y = value
            curve.update()
        dst.name = '去抖 · '+src.name
        dst[PREV] = src
        ad.action = dst
        ad.action_slot = dst.slots[0]
        arm.update_tag()
    except Exception:
        ad.action = src
        ad.action_slot = src.slots[0]
        if dst.users==0:bpy.data.actions.remove(dst)
        raise
    return dict(bones=len(changes)//4, samples=total, max_deg=peak, skipped=skipped)


def previous(arm):
    ad = active(arm)
    prior = ad.action.get(PREV)
    if not isinstance(prior,bpy.types.Action) or len(prior.slots)!=1:
        raise ValueError('当前动作没有可回退的去抖版本')
    ad.action = prior
    ad.action_slot = prior.slots[0]
    arm.update_tag()
    return prior.name


class MOTIONPOLISH_OT_smooth(bpy.types.Operator):
    bl_idname = 'motionpolish.smooth'
    bl_label = '复制动作并去抖'
    bl_options = {'REGISTER','UNDO'}
    def execute(self,context):
        s = context.scene
        try:
            names = [q.name for q in context.selected_pose_bones or () if q.id_data==context.object]
            if not names:raise ValueError('请在姿态模式中选择 FK 骨骼')
            start,end = ((s.frame_preview_start,s.frame_preview_end) if s.use_preview_range
                         else (s.frame_start,s.frame_end))
            r = apply(context.object,names,start,end,s.motionpolish_weight,s.motionpolish_degrees)
            self.report({'INFO'}, f"处理 {r['bones']} 骨，跳过 {len(r['skipped'])} 骨，最大修正 {r['max_deg']:.3f}°")
            return {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'},str(e));return {'CANCELLED'}


class MOTIONPOLISH_OT_restore(bpy.types.Operator):
    bl_idname = 'motionpolish.restore'
    bl_label = '退回上一层动作'
    bl_options = {'REGISTER','UNDO'}
    def execute(self,context):
        try:
            self.report({'INFO'},previous(context.object))
            return {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'},str(e));return {'CANCELLED'}


class MOTIONPOLISH_PT_main(bpy.types.Panel):
    bl_label = '动作精修 · 角度去抖'
    bl_category = '动作精修'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    def draw(self,context):
        ui = self.layout
        s = context.scene
        ui.label(text="只处理选中骨骼的密集四元数")
        ui.label(text="范围使用预览帧段" if s.use_preview_range else "范围使用场景帧段")
        ui.prop(s,'motionpolish_weight',slider=True)
        ui.prop(s,'motionpolish_degrees')
        ui.operator('motionpolish.smooth')
        ui.operator('motionpolish.restore')


CLASSES=(MOTIONPOLISH_OT_smooth,MOTIONPOLISH_OT_restore,MOTIONPOLISH_PT_main)

def register():
    for c in CLASSES:bpy.utils.register_class(c)
    bpy.types.Scene.motionpolish_weight=FloatProperty(name='去抖强度',default=.8,min=.01,max=1.)
    bpy.types.Scene.motionpolish_degrees=FloatProperty(name='单帧最大修正 °',default=1.25,min=.01,max=10.)


def unregister():
    del bpy.types.Scene.motionpolish_degrees
    del bpy.types.Scene.motionpolish_weight
    for c in reversed(CLASSES):bpy.utils.unregister_class(c)


if __name__=='__main__':register()
