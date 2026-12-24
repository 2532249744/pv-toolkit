import bpy, tempfile
from pathlib import Path

def format_image(render, kind="PNG", bits="16"):
    opts = render.image_settings
    if hasattr(opts,'media_type'):opts.media_type='IMAGE'
    opts.file_format = kind
    opts.color_mode = "RGBA"
    opts.color_depth = bits
    if kind == "OPEN_EXR":
        opts.exr_codec = "ZIP"
    else:
        opts.compression = 25


def resolve2x(scene, source, width, height):
    """Box-integrate 2x2 premultiplied float pixels in scene-linear space before the view transform."""
    import numpy as np
    image = bpy.data.images.load(str(source), check_existing=False)
    try:
        if tuple(image.size) != (2 * width, 2 * height) or image.channels != 4:
            raise RuntimeError(f"Unexpected SSAA image: {tuple(image.size)} / {image.channels}")
        pixels = np.empty(16 * width * height, dtype=np.float32)
        image.pixels.foreach_get(pixels)
        # Float buffers in Blender are premultiplied; do not divide by alpha before integration.
        p = pixels.reshape(2 * height, 2 * width, 4)
        result = p[::2, ::2] + p[1::2, ::2]
        result += p[::2, 1::2]
        result += p[1::2, 1::2]
        result *= .25
        if not np.all(np.isfinite(result)):
            raise ValueError("Invalid floating point pixels in render")
    finally:
        bpy.data.images.remove(image)
    output = bpy.data.images.new("PV6 • Linear resolve", width, height, alpha=True, float_buffer=True)
    output.alpha_mode = "PREMUL"
    output.pixels.foreach_set(result.ravel())
    output.update()
    return output


def render_frame(scene, path, ssaa, exr):
    render = scene.render
    w, h, percent = render.resolution_x, render.resolution_y, render.resolution_percentage
    width, height = w * percent // 100, h * percent // 100
    result = None
    # Never expose partial output files if a render is interrupted.
    with tempfile.TemporaryDirectory(prefix=".PV6_", dir=path.parent) as tmp:
        folder = Path(tmp)
        try:
            if ssaa == 2:
                render.resolution_x, render.resolution_y = width * 2, height * 2
                render.resolution_percentage = 100
                format_image(render, "OPEN_EXR", "32")
            render.filepath = str(path)
            bpy.ops.render.render(write_still=False)
            raw = bpy.data.images["Render Result"]
            if ssaa == 2:
                raw.save_render(str(folder / "sample.exr"), scene=scene)
                result = resolve2x(scene, folder / "sample.exr", width, height)
            else:
                result = raw
            if exr:
                format_image(render, "OPEN_EXR")
                result.save_render(str(folder / "linear.exr"), scene=scene)
            format_image(render)
            result.save_render(str(folder / "final.png"), scene=scene)
            if exr:
                (folder / "linear.exr").replace(path.with_suffix(".exr"))
            (folder / "final.png").replace(path)
        finally:
            if ssaa == 2 and result is not None:
                bpy.data.images.remove(result)
            render.resolution_x, render.resolution_y, render.resolution_percentage = w, h, percent
            format_image(render)
    print(f"PV6 OK | {width}x{height}, {ssaa}x, {scene.eevee.taa_render_samples} samples | {path}", flush=True)
