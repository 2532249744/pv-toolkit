"""Plan and, only on explicit opt-in, publish a verified silent SDR movie.

The caller authenticates the manifest and frame hashes. This layer also checks
the per-frame PNG format and dimensions before launching FFmpeg.
"""
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile


# Blender PNGs have straight alpha. Apply the sRGB EOTF to RGB only, then
# composite over black in linear light. Using a LUT avoids an alpha-dependent
# color conversion before premultiply on FFmpeg builds with alpha negotiation.
_TO_LINEAR = (
    'if(lte(val/maxval,0.04045),val/12.92,'
    'maxval*pow((val/maxval+0.055)/1.055,2.4))+0.5'
)
_FILTER = ','.join((
    'format=gbrap16le',
    'lutrgb=' + ':'.join(f"{c}='{_TO_LINEAR}'" for c in 'rgb'),
    'premultiply=inplace=1:planes=7',
    # Select planes explicitly. An automatic GBRA16 to GBR16 swscale pass
    # can zero the right half of the last row of every slice on portrait video.
    'mergeplanes=format=gbrp16le:map0p=0:map1p=1:map2p=2',
    'zscale=matrixin=gbr:rangein=full:primariesin=bt709:transferin=linear'
    ':matrix=bt709:range=limited:primaries=bt709:transfer=bt709:chromal=left:dither=error_diffusion',
    'format=yuv420p',
    'limiter=min=16:max=235:planes=1',
    'limiter=min=16:max=240:planes=6',
    'setsar=1',
))
_FIELDS = (
    'stream=codec_type,codec_name,profile,pix_fmt,width,height,color_range,'
    'color_space,color_transfer,color_primaries,r_frame_rate,avg_frame_rate,'
    'nb_read_frames,nb_frames,time_base,duration_ts:frame=pts:format=format_name'
)


def _tools():
    paths = [shutil.which(exe) for exe in ('ffmpeg', 'ffprobe')]
    folder = os.environ.get("KDENLIVE_BIN")
    if folder and not all(paths):
        paths = [p or shutil.which(exe, path=folder) for exe, p in zip(('ffmpeg','ffprobe'), paths)]
    return tuple(str(Path(p).resolve()) if p else None for p in paths)


def _require(test, message):
    if not test:
        raise ValueError(message)


def _spec(meta):
    first, last, count = (meta[k] for k in ('first', 'last', 'frames'))
    _require(all(type(i) is int for i in (first,last,count)) and
             0 <= first <= last and count == last-first+1, '帧号范围与总帧数不一致')
    w, h = meta['size']
    _require(all(type(i) is int and i>0 and i%2==0 for i in (w,h)), '4:2:0 要求宽高为正偶数')
    n, base, fps = (meta[k] for k in ('fps_num','fps_base','fps'))
    _require(all(type(v) in (int,float) and math.isfinite(v) and v>0 for v in (n,base,fps)),
             '视频帧率无效')
    actual = n/base
    _require(math.isclose(actual,fps,rel_tol=2e-6), 'fps 与 fps_num/fps_base 不一致')
    # Blender uses a single-precision base, e.g. 1.0010000467300415.
    for factor in (Fraction(1), Fraction(1000,1001)):
        rate = round(actual/float(factor))*factor
        if rate>0 and math.isclose(float(rate),actual,rel_tol=1e-7):
            break
    else:
        raise ValueError('只支持整数帧率或整数乘 1000/1001 的帧率')
    return first,last,count,w,h,rate


def _frames(root, first, last, w, h):
    expected = (b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR' + struct.pack('>IIBB', w,h,16,6))
    for number in range(first,last+1):
        path = root/'frames'/f'pv_{number:06d}.png'
        _require(path.is_file(), f'缺少第 {number} 帧')
        with path.open('rb') as handle:
            _require(handle.read(len(expected))==expected, f'第 {number} 帧不符合 16 位 RGBA PNG 或画幅要求')


def _commands(tools, first, count, rate, movie):
    ffmpeg, ffprobe = tools
    fps = f'{rate.numerator}/{rate.denominator}'
    timescale = rate.numerator * (1000 if rate.denominator==1 else 1)
    # Use bundle-relative input so that any '%' in a parent folder cannot be
    # interpreted as a second image-sequence placeholder by the image2 demuxer.
    command = [
        ffmpeg or 'ffmpeg', '-hide_banner', '-nostdin', '-loglevel','error','-xerror','-n',
        '-f','image2','-pattern_type','sequence','-framerate',fps,
        '-start_number',str(first),'-start_number_range','1','-i','frames/pv_%06d.png',
        '-map','0:v:0','-an','-sn','-dn','-map_metadata','-1','-map_chapters','-1',
        '-frames:v',str(count),'-vf',_FILTER,'-fps_mode:v','cfr','-r:v',fps,
        '-c:v','libx264','-profile:v','high','-preset','slow','-crf','15',
        '-pix_fmt','yuv420p','-color_range','tv','-colorspace','bt709',
        '-color_primaries','bt709','-color_trc','bt709','-chroma_sample_location','left',
        '-video_track_timescale',str(timescale),'-movflags','+faststart','-f','mp4',str(movie),
    ]
    probe = [ffprobe or 'ffprobe','-v','error','-count_frames','-show_frames',
             '-show_entries',_FIELDS,'-of','json',str(movie)]
    return command, probe


def _invoke(argv, root):
    result = subprocess.run(argv, cwd=root, stdin=subprocess.DEVNULL, capture_output=True,
                            shell=False, encoding='utf-8', errors='replace',
                            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode or result.stderr.strip():
        raise RuntimeError(f'{Path(argv[0]).name} 返回 {result.returncode}，{result.stderr[-1600:].strip()}')
    return result.stdout


def _verify(data,w,h,count,rate):
    streams = data['streams']
    _require('mp4' in data['format']['format_name'].split(','), '成片容器并非 MP4')
    _require(len(streams)==1 and streams[0].get('codec_type')=='video','成片须只有一条视频轨道')
    stream = streams[0]
    expected = dict(codec_name='h264',profile='High',pix_fmt='yuv420p',width=w,height=h,
                    color_range='tv',color_space='bt709',color_transfer='bt709',color_primaries='bt709')
    for key, value in expected.items():
        _require(stream.get(key)==value, f'成片 {key} 应为 {value}，实测 {stream.get(key)}')
    for key in ('r_frame_rate','avg_frame_rate'):
        _require(Fraction(stream[key])==rate, f'成片帧率不匹配，{key}={stream[key]}')
    frames = data['frames']
    _require(len(frames)==int(stream['nb_read_frames'])==int(stream['nb_frames'])==count,
             '成片帧数与清单不一致')
    ticks = 1/(rate*Fraction(stream['time_base']))
    _require(ticks>0 and ticks.denominator==1 and int(stream['duration_ts'])==count*ticks,
             '成片时基或总时长错误')
    for i, frame in enumerate(frames):
        _require(int(frame['pts'])==i*ticks.numerator, f'视频第 {i+1} 帧时间戳不符合恒定帧率')
    return {**expected,'frames':count,'verified_pts':count,'audio_tracks':0,
            'time_base':stream['time_base'],'rate':str(rate),'seconds':float(count/rate)}


def run(directory,meta,execute=False,*,publish_verified=None):
    """Return a JSON-safe plan. Only the singleton True may launch a process."""
    try:
        root = Path(directory).resolve()
        movie = root/'film.mp4'
        first,last,count,w,h,rate = _spec(meta)
        tools = _tools()
        command, probe = _commands(tools,first,count,rate,movie)
        plan = dict(ok=True,executed=False,cwd=str(root),input='frames/pv_%06d.png',
                    output=str(movie),output_exists=os.path.lexists(movie),first=first,last=last,
                    frames=count,size=[w,h],rate=f'{rate.numerator}/{rate.denominator}',
                    seconds=float(count/rate),audio_tracks=0,alpha_background='black',
                    command=command,probe_command=probe,
                    missing_tools=[exe for exe,path in zip(('ffmpeg','ffprobe'),tools) if not path])
        if execute is not True:
            return plan
        _require(not plan['output_exists'],'film.mp4 已存在，拒绝覆盖')
        _require(not plan['missing_tools'],'未找到 '+', '.join(plan['missing_tools']))
        _frames(root,first,last,w,h)
        # Publish only after verification. Hard links on POSIX and rename on
        # Windows fail atomically if another process created the destination.
        with tempfile.TemporaryDirectory(prefix='.pv-encode-',dir=root) as work:
            staged = Path(work)/'film.mp4'
            enc, inspect = _commands(tools,first,count,rate,staged)
            _invoke(enc,root)
            _require(staged.is_file() and not staged.is_symlink() and staged.stat().st_size>0,
                     '编码器未写出有效文件')
            verified = _verify(json.loads(_invoke(inspect,root)),w,h,count,rate)
            size = staged.stat().st_size
            if publish_verified is not None:
                publish_verified(staged,verified)
            elif os.name=='nt':
                os.rename(staged,movie)
            else:
                os.link(staged,movie)
        return dict(ok=True,executed=True,output=str(movie),bytes=size,verified=verified,
                    frames=count,size=[w,h],rate=plan['rate'],seconds=plan['seconds'])
    except (OSError,RuntimeError,ValueError,ArithmeticError,KeyError,TypeError,IndexError,
            subprocess.SubprocessError) as exc:
        return dict(ok=False,executed=False,error=str(exc))
