"""Manual scene-linear exposure transition for the private PV Studio post group.

Scene Time drives a smoothstep in EV. No metering, keyframes, actions, Python
expressions or scene color-management changes are involved.
"""
import math

if __package__:
    from . import postfx
else:  # Standalone Blender background checks.
    import postfx


_TAG = 'pvcs_manual_ev_v1'
_TIME = '曝光时间'
_RAMP = '曝光平滑过渡'
_GAIN = '手动曝光补偿'
_FEEDS = (('微量色散', 'Image'), ('色散开关', 'Off'), ('局部高光', 'Image'))


def _new(tree, kind, label, x, y):
    n = tree.nodes.new(kind)
    n.name = n.label = label
    n.location = (x, y)
    n.width = 184
    return n


def apply(scene, *, ev=0., end_ev=0., start=1, end=48):
    """Set a manual EV ramp on the already-installed post group. Zeroes remove it."""
    report = postfx._status
    ev, end_ev, start, end = map(float, (ev, end_ev, start, end))
    if not all(map(math.isfinite, (ev, end_ev, start, end))):
        return report(False, '曝光补偿和帧号必须是有限数值')
    enabled = bool(ev or end_ev)
    if enabled and start >= end:
        return report(False, '曝光结束帧应晚于起始帧')
    found = postfx._find(scene)
    if len(found) != 1:
        return report(False, '需要一个 PV Studio 镜头后期组')
    effect, node = found[0]
    tree = node.node_tree
    installed = bool(tree.get(_TAG))
    if not enabled and not installed:
        return report(False, '未启用曝光补偿')
    if (tree.bl_idname != 'CompositorNodeTree' or not tree.get('pvcs_post_v1')
            or tree.library or tree.animation_data or effect.node_group.library
            or effect.node_group.users > 1):
        return report(False, '合成树已共享、链接或带有动画，保留当前设置')
    # Re-baseline only a pristine postfx group. Changes from the user must still
    # be detected by postfx.remove, even after an exposure update or reset.
    if tree.get('pvcs_initial') != postfx._stamp(tree):
        return report(False, '后期组已手动编辑，保留当前设置')
    if any((key in tree.nodes) != installed for key in (_TIME, _RAMP, _GAIN)):
        return report(False, '曝光节点不完整，请检查镜头后期组')
    if tree.users > 1:
        tree = tree.copy()
        node.node_tree = tree
    src = tree.nodes['场景'].outputs['Image']
    feeds = [tree.nodes[k].inputs[pin] for k, pin in _FEEDS]
    if not enabled:
        for pin in feeds:
            tree.links.new(src, pin)
        for label in (_GAIN, _RAMP, _TIME):
            tree.nodes.remove(tree.nodes[label])
        del tree[_TAG]
        message = '已移除手动曝光补偿'
    else:
        if not installed:
            clock = _new(tree, 'CompositorNodeSceneTime', _TIME, -460, 550)
            ramp = _new(tree, 'ShaderNodeMapRange', _RAMP, -240, 550)
            gain = _new(tree, 'CompositorNodeExposure', _GAIN, 0, 300)
            ramp.data_type = 'FLOAT'
            ramp.interpolation_type = 'SMOOTHSTEP'
            ramp.clamp = True
            tree.links.new(clock.outputs['Frame'], ramp.inputs[0])
            tree.links.new(ramp.outputs[0], gain.inputs['Exposure'])
            tree.links.new(src, gain.inputs['Image'])
            for pin in feeds:
                tree.links.new(gain.outputs['Image'], pin)
            tree[_TAG] = True
        ramp = tree.nodes[_RAMP]
        for index, value in enumerate((start, end, ev, end_ev), 1):
            ramp.inputs[index].default_value = value
        message = f'手动曝光补偿 {ev:+.2f} → {end_ev:+.2f} EV（{start:g}–{end:g} 帧）'
    tree.update_tag()
    tree['pvcs_initial'] = postfx._stamp(tree)
    return report(True, message)
