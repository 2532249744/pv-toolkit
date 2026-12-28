"""Blender 5.3 output presets. Called explicitly by the studio's buttons.

No operators, saving, file creation, profile installation or scene-level
colour changes. Paths are relative to the current .blend.
"""
import os
import re

import bpy


_QUALITY = {
    # Long edge, EEVEE samples, texture filtering, shadow rays and steps,
    # maximum bokeh radius, compositor device.
    'PREVIEW': (1920, 32, 'FILTER_8', 2, 8, 28., 'GPU'),
    'FINAL': (3840, 192, 'FILTER_16', 4, 16, 56., 'CPU'),
}
_MODES = {
    'PNG': '16 位 SDR PNG 序列',
    'SDR': 'H.264 · 8 位 SDR / Rec.709',
    'HDR': 'H.265 · 10 位 HDR / Rec.2100 PQ',
}
_HDR_VIEW = 'AgX - HDR 1000 nits'
_ROOT = '//PV_Output/'


def _path(scene, mode, x, y):
    name = os.path.splitext(bpy.path.basename(bpy.data.filepath))[0] or 'Studio'
    # Keep room for the frame padding and extension in Blender's name buffer.
    label = re.sub(r'[^\w.-]+', '_', name[:36] + '_' + scene.name[:24])
    stem = f'{_ROOT}PV_{label}_{x}x{y}_{mode}'
    for j in range(10000):
        prefix = stem + (f'_{j:03d}' if j else '')
        # A sequence owns its directory. Never interleave two sets of frames.
        candidate = prefix if mode == 'PNG' else prefix + '.mp4'
        if not os.path.lexists(bpy.path.abspath(candidate)):
            return candidate + '/PV_####' if mode == 'PNG' else candidate
    raise ValueError('输出目录已有过多同名文件，请整理 PV_Output')


def _managed_mode(path):
    path = path.replace(chr(92), '/')
    if not path.startswith(_ROOT + 'PV_'):
        return None
    m = re.search(r'_\d+x\d+_(PNG|SDR|HDR)(?:_\d+)?(?:/PV_####|\.mp4)$', path)
    return m.group(1) if m else None


def resolution(scene, preset):
    """Resize on the current pixel grid. Keep orientation and pixel aspect."""
    if preset not in _QUALITY:
        raise ValueError('请选择预览或成片画质')
    r = scene.render
    if r.engine != 'BLENDER_EEVEE':
        raise ValueError('画质档位需要 EEVEE，已保留当前渲染引擎')
    long, samples, filt, rays, steps, radius, device = _QUALITY[preset]
    x, y = r.resolution_x, r.resolution_y
    short = 2 * round(long * min(x, y) / (2 * max(x, y)))
    if short < 4:
        raise ValueError('当前宽高比过于极端，无法保持原比例')
    x, y = (long, short) if x >= y else (short, long)
    mode = _managed_mode(r.filepath)
    path = _path(scene, mode, x, y) if mode else None
    e = scene.eevee
    settings = [
        (r, 'resolution_x', x), (r, 'resolution_y', y),
        (r, 'resolution_percentage', 100), (r, 'use_high_quality_normals', True),
        (r, 'anisotropic_filter', filt), (r, 'compositor_precision', 'FULL'),
        (r, 'compositor_device', device), (r, 'use_simplify', False),
        (r, 'use_border', False), (r, 'use_crop_to_border', False),
        (e, 'taa_render_samples', samples), (e, 'time_limit', 0.),
        (e, 'use_bokeh_jittered', True), (e, 'bokeh_max_size', radius),
        (e, 'shadow_ray_count', rays), (e, 'shadow_step_count', steps),
    ]
    if path:
        settings.append((r, 'filepath', path))
    before = [(owner, name, getattr(owner, name)) for owner, name, _ in settings]
    try:
        for owner, name, value in settings:
            setattr(owner, name, value)
        if any(getattr(owner, name) != value for owner, name, value in settings):
            raise RuntimeError('参数被当前 Blender 配置限制')
    except Exception as exc:
        for owner, name, old in before:
            setattr(owner, name, old)
        raise RuntimeError('无法应用 EEVEE 画质档位，已恢复原设置') from exc
    return f'{x} × {y} · EEVEE {samples} 采样 · {device} 全精度合成'


def _colour(scene, hdr):
    # This Blender 5.3 installation maps video_rec709 to sRGB in config.ocio.
    # Do not leave a stale PQ override behind when switching to FOLLOW_SCENE.
    im = scene.render.image_settings
    im.color_management = 'OVERRIDE'
    im.display_settings.display_device = 'Rec.2100-PQ' if hdr else 'sRGB'
    view = im.view_settings
    src = scene.view_settings
    if hdr:
        view.view_transform = _HDR_VIEW
        view.look = 'None'
        view.gamma = 1.
    else:
        try:
            view.view_transform = src.view_transform
            view.look = src.look
        except (TypeError, ValueError):
            # An HDR-specific transform cannot be used on an sRGB display.
            view.view_transform = 'AgX' if src.view_transform.startswith('AgX') else 'Standard'
            view.look = 'None'
        view.gamma = src.gamma
    view.exposure = src.exposure
    if not hdr and scene.display_settings.display_device == 'sRGB':
        im.color_management = 'FOLLOW_SCENE'


def _backup(r):
    im = r.image_settings
    ff = r.ffmpeg
    props = [(im, 'media_type')]
    if im.media_type != 'VIDEO':
        props.append((im, 'file_format'))
    props += [(ff, key) for key in ('format', 'codec', 'use_autosplit',
                                    'constant_rate_factor', 'ffmpeg_preset')]
    props += [(im, 'color_mode'), (im, 'color_depth'),
              (im.display_settings, 'display_device')]
    props += [(im.view_settings, key) for key in ('view_transform', 'look', 'gamma', 'exposure')]
    props += [(im, 'color_management'), (r, 'filepath'), (r, 'use_file_extension'),
              (r, 'use_overwrite')]
    return [(owner, prop, getattr(owner, prop)) for owner, prop in props]


def delivery(scene, mode):
    """Choose a delivery format without changing FPS, frame ranges or the viewport."""
    if mode not in _MODES:
        raise ValueError('请选择 PNG、SDR 或 HDR')
    r = scene.render
    im = r.image_settings
    hdr = mode == 'HDR'
    video = mode != 'PNG'
    ff = r.ffmpeg
    if video and not bpy.app.build_options.codec_ffmpeg:
        raise ValueError('当前 Blender 不支持 FFmpeg 视频输出')
    x, y = [int(n * r.resolution_percentage / 100) for n in (r.resolution_x, r.resolution_y)]
    if video and (x % 2 or y % 2):
        raise ValueError('视频宽高需要偶数像素，请先选择画质档位')
    path = _path(scene, mode, x, y)
    before = _backup(r)
    depth = '16' if not video else ('10' if hdr else '8')
    codec = 'H265' if hdr else 'H264'
    try:
        if video:
            im.media_type = 'VIDEO'
            ff.format = 'MPEG4'
            ff.codec = codec
            ff.use_autosplit = False
            ff.constant_rate_factor = 'PERC_LOSSLESS'
            ff.ffmpeg_preset = 'GOOD'
            im.color_mode = 'RGB'
        else:
            im.media_type = 'IMAGE'
            im.file_format = 'PNG'
            im.color_mode = 'RGBA'
        im.color_depth = depth
        _colour(scene, hdr)
        r.use_file_extension = True
        r.use_overwrite = False
        r.filepath = path
        cm = scene if im.color_management == 'FOLLOW_SCENE' else im
        if (im.color_depth != depth or r.filepath != path
                or cm.display_settings.display_device != ('Rec.2100-PQ' if hdr else 'sRGB')
                or (hdr and cm.view_settings.view_transform != _HDR_VIEW)
                or (video and (im.media_type != 'VIDEO' or ff.codec != codec or ff.format != 'MPEG4'))
                or (not video and (im.media_type != 'IMAGE' or im.file_format != 'PNG'))):
            raise RuntimeError('编码器或色彩配置未生效')
    except Exception as exc:
        im.color_management = 'OVERRIDE'
        for owner, name, old in before:
            setattr(owner, name, old)
        raise RuntimeError(f'当前 Blender 不支持 {_MODES[mode]}，已恢复原输出设置') from exc
    return f'{_MODES[mode]} · {path}'
