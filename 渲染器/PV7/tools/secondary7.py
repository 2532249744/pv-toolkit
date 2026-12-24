"""PV7 hair and ornament dynamics. Blender 5.3, native quaternion NLA.
Call apply(scene, chains) after the body and cloth are animated. An existing generated
strip is replaced. Use set_enabled(scene, bool) to clear any cached NLA pose.
No handlers, external dependencies, operators, file writes or rendering.
"""
import math
import re
from collections import Counter

import bpy
from mathutils import Quaternion, Vector

TRACK = 'PV7 • 发束与饰带回摆'
OWNER = 'pv7_secondary_v1'
_PATH = re.compile(r'^pose\.bones\["([^"]+)"\]')


def _rig(scene):
    rig=bpy.context.view_layer.objects.active
    if rig and rig.type=='MESH':rig=rig.find_armature()
    if not rig or rig.type!='ARMATURE' or not rig.animation_data or not rig.animation_data.action:
        raise ValueError('Select an animated armature or its skinned mesh')
    return rig.name,rig

def _own(ad):
    tr = ad.nla_tracks.get(TRACK)
    if tr is not None:
        if len(tr.strips)!=1 or not tr.strips[0].action or not tr.strips[0].action.get(OWNER):
            raise ValueError('Refusing to replace an unrelated NLA track')
    return tr


def _channels(ad, own):
    used = set()
    def visit(curves):
        for fc in curves:
            m = _PATH.match(fc.data_path)
            if m:
                used.add(m[1])
    def action(act):
        if act:
            for layer in act.layers:
                for st in layer.strips:
                    for bag in st.channelbags:
                        visit(bag.fcurves)
    def strips(items):
        for st in items:
            if st.type=='META':
                strips(st.strips)
            elif st.type=='CLIP':
                action(st.action)
    action(ad.action)
    visit(ad.drivers)
    for track in ad.nla_tracks:
        if track!=own:
            strips(track.strips)
    return used


def _chains(rig,chains):
    seen=set()
    for spec in chains:
        names=list(spec['bones'])
        if not names or any(n not in rig.pose.bones for n in names):
            raise ValueError('Supply existing bones in root-to-tip order')
        if len(set(names))!=len(names) or seen.intersection(names) or '頭' in names:
            raise ValueError('Do not reuse bones or animate the head driver')
        seen.update(names)
        for a,c in zip(names,names[1:]):
            if rig.pose.bones[c].parent!=rig.pose.bones[a]:
                raise ValueError('Chain has a gap')
        yield spec.get('kind','hair'),names,6.,3.0,1.4

def _samples(scene,rig,frames):
    # Head rest-to-world matrices are independent of the generated descendants.
    head=rig.pose.bones['頭']
    inv=head.bone.matrix_local.inverted()
    transforms=[]
    bypass=[m for o in scene.objects if o.type=='MESH' and o.find_armature()==rig
            for m in o.modifiers if m.type=='NODES' and m.show_viewport]
    try:
        for m in bypass:
            m.show_viewport=False
        for frame in frames:
            scene.frame_set(frame)
            transforms.append(rig.matrix_world @ head.matrix @ inv)
    finally:
        for m in bypass:
            m.show_viewport=True
    return transforms


def _solve(bone, transforms, dt, freq, cap, kind, depth):
    # Model a damped pendulum in the frame of its moving attachment. The
    # guide is the rigidly carried tip; its acceleration includes the turn,
    # lateral travel and centripetal acceleration. Relative angular drag
    # provides lag during a steady turn. No time-driven oscillators.
    rest=bone.bone
    # Bone.head/tail are parent-relative. The acceleration here is in
    # armature rest space, so the lever must use head_local/tail_local.
    direction=(rest.tail_local-rest.head_local).normalized()
    basis=rest.matrix_local.to_quaternion()
    inv=basis.inverted()
    tip=[m @ rest.tail_local for m in transforms]
    light=kind in {'hat','bow','ornament','ribbon'}
    omega=2*math.pi*freq
    zeta=(.56 if light else .64)-.14*depth
    h=dt/5.
    theta=Vector()
    speed=Vector()
    last_force=Vector()
    keys=[]
    peak=0.
    for i,m in enumerate(transforms):
        prev=tip[max(0,i-1)]
        nxt=tip[min(len(tip)-1,i+1)]
        accel=((nxt-tip[i])-(tip[i]-prev))/(dt*dt) if 0<i<len(tip)-1 else Vector()
        vel=(tip[i]-prev)/dt
        # Suppress noisy acceleration around the two-frame authored keys.
        local=m.to_quaternion().inverted() @ (-accel-vel*(3.4 if light else 2.2))
        force=direction.cross(local)*((.78 if light else .48)/(max(rest.length,.04)+(.07 if light else .34)))
        if kind=='braid':
            force.x*=.38  # reduce front/back motion against the shoulder
        for sub in range(1,6):
            load=last_force.lerp(force,sub*.2)
            speed+=(load-theta*(omega**2)-speed*(2*zeta*omega))*h
            theta+=speed*h
        last_force=force
        # Normalize response to a bounded, distributed chain bend. Rotating
        # about a transverse axis preserves strand length and removes twist.
        gain=13. if light else (29. if kind in {'back','back_tip'} else 18.)
        angle=cap*math.tanh(theta.length*gain)
        peak=max(peak,angle)
        axis=inv @ theta
        q=Quaternion(axis.normalized(),angle) if axis.length>1.e-10 else Quaternion()
        if not all(math.isfinite(x) for x in q):
            raise ArithmeticError('Nonfinite rotation on '+bone.name)
        keys.append(tuple(q.normalized()))
    return keys, math.degrees(peak)


def _bake(arm,frames,curves,hero):
    act=bpy.data.actions.new(TRACK+' • '+hero)
    try:
        act[OWNER]=True
        slot=act.slots.new('OBJECT',arm.name)
        strip=act.layers.new('Secondary').strips.new(type='KEYFRAME')
        bag=strip.channelbag(slot,ensure=True)
        for name,values in curves.items():
            path=arm.pose.bones[name].path_from_id('rotation_quaternion')
            for idx in range(4):
                fc=bag.fcurves.new(path,index=idx)
                points=fc.keyframe_points
                points.add(len(frames))
                points.foreach_set('co',[v for f,q in zip(frames,values) for v in (f,q[idx])])
                for point in points:
                    point.interpolation='LINEAR'
                fc.update()
        return act,slot
    except Exception:
        if not act.users:
            bpy.data.actions.remove(act)
        raise


def apply(scene,chains):
    """Bake only free deform rotations. Return JSON-safe statistics."""
    hero,rig=_rig(scene)
    ad=rig.animation_data
    old=_own(ad)
    if not ad.use_nla or ad.use_tweak_mode:
        raise ValueError('Enable NLA and leave tweak mode before baking')
    frames=range(scene.frame_start,scene.frame_end+1)
    if len(frames)<3:
        raise ValueError('Expected an animated frame range')
    used=_channels(ad,old)
    pose=rig.pose.bones
    start=scene.frame_current,scene.frame_subframe
    previous=old.strips[0].action if old else None
    prior=set(previous.get('pv7_names','').split('|')) if previous else set()
    nonneutral={b.name for b in pose if b.name not in prior and
                any(abs(x)>1.e-6 for x in tuple(b.rotation_quaternion)[1:])}
    counts=Counter()
    peaks={}
    skipped=[]
    curves={}
    dt=scene.render.fps_base/scene.render.fps
    try:
        samples=_samples(scene,rig,frames)
        for kind,names,budget,root,tip in _chains(rig,chains):
            # Weights sum to one per chain. Roots remain comparatively stiff.
            weights=[.46+.54*(i+1)/len(names) for i in range(len(names))]
            for i,name in enumerate(names):
                bone=pose.get(name)
                if (not bone or name in used or name in nonneutral or bone.constraints or bone.rotation_mode!='QUATERNION'
                        or any(bone.lock_rotation) or bone.lock_rotation_w or not bone.bone.use_deform
                        or bone.bone.length<1.e-5):
                    skipped.append(name)
                    continue
                depth=i/max(1,len(names)-1)
                cap=math.radians(min(2.15,budget*weights[i]/sum(weights)))
                q,peak=_solve(bone,samples,dt,root+(tip-root)*depth,cap,kind,depth)
                curves[name]=q
                peaks[kind]=max(peak,peaks.get(kind,0.))
                counts[kind]+=1
        if not curves:
            raise ValueError('No free secondary chains')
        act,slot=_bake(rig,frames,curves,hero)
        act['pv7_names']='|'.join(curves)
        track=None
        try:
            track=ad.nla_tracks.new()
            track.name=TRACK+' [pending]'
            clip=track.strips.new(TRACK,frames.start,act)
            clip.action_slot=slot
            clip.blend_type='COMBINE'
            clip.extrapolation='NOTHING'
            track.mute=old.mute if old else False
        except Exception:
            if track is not None:
                ad.nla_tracks.remove(track)
            if not act.users:
                bpy.data.actions.remove(act)
            raise
        if old:
            ad.nla_tracks.remove(old)
            if not previous.users:
                bpy.data.actions.remove(previous)
        track.name=TRACK
        act.name=TRACK+' • '+hero
        rig.update_tag()
        return dict(hero=hero,track=track.name,action=act.name,frames=len(frames),
                    bones=len(curves),groups=dict(counts),skipped=skipped,enabled=not track.mute,
                    keyed_channels=len(curves)*4,protected_bones=len(used),
                    max_local_deg={k:round(v,5) for k,v in peaks.items()})
    finally:
        scene.frame_set(start[0],subframe=start[1])


def set_enabled(scene,enabled):
    """Toggle the generated track only."""
    _,rig=_rig(scene)
    track=_own(rig.animation_data)
    if track is None:
        raise ValueError('Call apply(scene, chains) first')
    track.mute=not enabled
    # Blender does not reset the last evaluated rotation if no other track
    # keys that channel. Only our originally neutral free bones may be reset.
    if not enabled:
        busy=_channels(rig.animation_data,track)
        for name in track.strips[0].action['pv7_names'].split('|'):
            pb=rig.pose.bones.get(name)
            if pb and name not in busy and not pb.constraints and pb.rotation_mode=='QUATERNION':
                pb.rotation_quaternion=Quaternion()
    rig.update_tag()
    scene.frame_set(scene.frame_current,subframe=scene.frame_subframe)
    return not track.mute
