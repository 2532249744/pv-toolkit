"""PV6 EEVEE animation export with resumable frames and optional temporal integration.

python sequence.py take.blend frames/first --start 1 --end 60
python sequence.py take.blend frames/second --steps 4 --shutter 144 --samples 32 --exr
"""
import argparse
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile

def arguments(argv):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path)
    p.add_argument('dest',type=Path)
    p.add_argument('--start',type=int)
    p.add_argument('--end',type=int)
    p.add_argument('--samples',type=int,default=32)
    p.add_argument('--steps',type=int,choices=(1,2,3,4,6,8,12,16),default=1)
    p.add_argument('--shutter',type=float,default=144.)
    p.add_argument('--size',choices=('scene','720p','1080p','4k'),default='scene')
    p.add_argument('--exr',action='store_true')
    p.add_argument('--alpha',action='store_true')
    p.add_argument('--preview',action='store_true')
    a=p.parse_args(argv)
    a.source=a.source.resolve(strict=True)
    a.dest=a.dest.resolve()
    if a.source.suffix.lower()!='.blend' or not a.source.is_file():p.error('Need a .blend file')
    if not (0<a.shutter<=360 and 1<=a.samples<=4096):p.error('Invalid shutter or EEVEE sample count')
    return a

def launch(a):
    default=Path(os.environ.get('ProgramFiles','C:/Program Files'))/'Blender Foundation/Blender 5.3/blender.exe'
    exe=os.environ.get('BLENDER_BIN') or (str(default) if default.exists() else shutil.which('blender'))
    if not exe:raise FileNotFoundError('Set BLENDER_BIN to blender.exe')
    subprocess.run([exe,'-b','-t','9','--factory-startup','--disable-autoexec','--python-exit-code','1',
                    str(a.source),'-P',str(Path(__file__).resolve()),'--',*sys.argv[1:]],check=True)

def belongs_to_export(folder,meta):
    # Protect against accidentally mixing two resolutions, shutter settings or scene revisions.
    folder.mkdir(parents=True,exist_ok=True)
    marker=folder/'PV6-export.json'
    if marker.exists():
        if json.loads(marker.read_text(encoding='utf-8'))!=meta:
            raise ValueError('Settings changed. Please select a new destination.')
    else:
        if any(folder.glob('frame-*')):raise FileExistsError('Unmanaged sequence in destination')
        with marker.open('x',encoding='utf-8') as f:json.dump(meta,f,ensure_ascii=False,indent=2)

def done(path,w,h,exr):
    if not path.exists() or path.stat().st_size<80:return False
    with path.open('rb') as f:
        if f.read(8)!=b'\x89PNG\r\n\x1a\n':return False
        f.seek(16)
        if struct.unpack('>IIBB',f.read(10))!=(w,h,16,6):return False
        f.seek(-12,2)
        if f.read()!=b'\0\0\0\0IEND\xaeB`\x82':return False
    if not exr:return True
    aux=path.with_suffix('.exr')
    if not aux.exists() or aux.stat().st_size<200:return False
    with aux.open('rb') as f:return f.read(4)==b'v/1\x01'

def shutter_frame(s,k,a,w,h,out):
    import bpy
    import numpy as np
    from control import format_image
    # Blender's Render Result and float EXRs carry associated alpha. Average in
    # that space to avoid dark or coloured seams around moving eyelashes.
    render=s.render
    buf=np.zeros(w*h*4,'f')
    sample=np.empty_like(buf)
    exposure=a.shutter/360
    with tempfile.TemporaryDirectory(prefix='.pv6-',dir=a.dest) as tmp:
        folder=Path(tmp)
        format_image(render,'OPEN_EXR','32')
        for j in range(a.steps):
            t=k+((j+.5)/a.steps-.5)*exposure
            t=max(s.frame_start,min(s.frame_end,t))
            whole=math.floor(t)
            s.frame_set(whole,subframe=t-whole)
            bpy.ops.render.render(write_still=False)
            temp=folder/'subframe.exr'
            bpy.data.images['Render Result'].save_render(str(temp),scene=s)
            im=bpy.data.images.load(str(temp),check_existing=False)
            try:
                if tuple(im.size)!=(w,h) or im.channels!=4:raise ValueError('Unexpected frame format')
                im.pixels.foreach_get(sample)
                if not np.all(np.isfinite(sample)):raise ValueError(f'Invalid pixel at time {t}')
                buf+=sample
            finally:bpy.data.images.remove(im)
        buf/=a.steps
        final=bpy.data.images.new('PV6 • Shutter',w,h,alpha=True,float_buffer=True)
        try:
            final.alpha_mode='PREMUL'
            final.pixels.foreach_set(buf)
            final.update()
            if a.exr:
                format_image(render,'OPEN_EXR')
                final.save_render(str(folder/'frame.exr'),scene=s)
            format_image(render)
            final.save_render(str(folder/'frame.png'),scene=s)
            if a.exr:(folder/'frame.exr').replace(out.with_suffix('.exr'))
            (folder/'frame.png').replace(out)
        finally:
            bpy.data.images.remove(final)
            format_image(render)

def export(a):
    import bpy
    sys.dont_write_bytecode=True
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from control import format_image,render_frame
    s=bpy.context.scene
    if Path(bpy.data.filepath).resolve()!=a.source or s.render.engine!='BLENDER_EEVEE' or not s.camera:
        raise ValueError('Open the specified EEVEE scene with an active camera')
    start=s.frame_start if a.start is None else a.start
    end=s.frame_end if a.end is None else a.end
    if not s.frame_start<=start<=end<=s.frame_end:raise ValueError('Range outside timeline')
    r=s.render
    if a.size!='scene':
        r.resolution_x,r.resolution_y={'720p':(1280,720),'1080p':(1920,1080),'4k':(3840,2160)}[a.size]
        r.resolution_percentage=100
    w,h=[size*r.resolution_percentage//100 for size in (r.resolution_x,r.resolution_y)]
    s.eevee.taa_render_samples=a.samples
    r.use_compositing=True
    r.use_border=False
    if a.alpha:r.film_transparent=True
    if hasattr(r,'use_motion_blur') and a.steps>1:r.use_motion_blur=False
    if a.preview:
        for ob in s.objects:
            for mod in ob.modifiers:
                if mod.name=='PV5 • 曲面精修' and mod.type=='NODES':mod.show_render=False
    format_image(r)
    belongs_to_export(a.dest,dict(source=str(a.source),revision=a.source.stat().st_mtime_ns,w=w,h=h,
        fps=r.fps/r.fps_base,steps=a.steps,shutter=a.shutter,samples=a.samples,alpha=a.alpha,
        preview=a.preview,exr=a.exr,exporter=1))
    for k in range(start,end+1):
        path=a.dest/f'frame-{k:04d}.png'
        if done(path,w,h,a.exr):
            print('PV6 resume |',k,flush=True)
            continue
        if a.steps>1:shutter_frame(s,k,a,w,h,path)
        else:
            s.frame_set(k)
            render_frame(s,path,1,a.exr)
        if not done(path,w,h,a.exr):raise RuntimeError(f'Unexpected output: {path}')
        print('PV6 frame |',k,'/',end,flush=True)

if __name__=='__main__':
    if 'bpy' in sys.modules and '--' in sys.argv:export(arguments(sys.argv[sys.argv.index('--')+1:]))
    else:launch(arguments(sys.argv[1:]))
