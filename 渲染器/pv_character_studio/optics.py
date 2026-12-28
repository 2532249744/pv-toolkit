"""On-axis thin-lens estimate at the two active iris anchors, in output pixels."""
from math import isfinite,ceil

def eye_blur(scene):
    cam=scene.camera
    if not cam or cam.type!='CAMERA' or cam.data.type!='PERSP':return None
    lens=cam.data
    dof=lens.dof
    target=dof.focus_object
    if not dof.use_dof or not target or target.get('_pv_focus_camera')!=cam:return None
    eyes=[c.target for c in target.constraints if c.type=='COPY_LOCATION' and c.target and not c.mute]
    if len(eyes)!=2:return None
    r=scene.render
    sx=r.resolution_x*r.resolution_percentage*.01
    sy=r.resolution_y*r.resolution_percentage*.01
    aspect=r.pixel_aspect_x/r.pixel_aspect_y
    if lens.sensor_fit=='VERTICAL':
        density=sy/lens.sensor_height
    elif lens.sensor_fit=='HORIZONTAL':
        density=sx/lens.sensor_width
    else:
        density=max(sx,sy/aspect)/lens.sensor_width
    normal=cam.matrix_world.col[2].xyz.normalized()
    scale=scene.unit_settings.scale_length if scene.unit_settings.system!='NONE' else 1.
    def distance(o):
        return (cam.matrix_world.translation-o.matrix_world.translation).dot(normal)*1000*scale
    focus=distance(target)
    f=float(lens.lens)
    aperture=float(dof.aperture_fstop)
    ds=list(map(distance,eyes))
    if min(*ds,focus)<=f or aperture<=0:return None
    worst=max(density*f*f*abs(focus-z)/(aperture*z*(focus-f)) for z in ds)
    if not isfinite(worst): return None
    return worst,ceil(aperture*worst*10.)*.1
