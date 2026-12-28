"""Opt-in, non-tonal Foley for a verified edit. No output on plan or import."""
from fractions import Fraction
from pathlib import Path
import os
import re
import stat
import struct
import tempfile


_RATE = 48000
_KINDS = ('air', 'cloth', 'impact', 'shutter')


def _require(ok, reason):
    if not ok:
        raise ValueError('拟音 · ' + reason)


def _info(path):
    try:
        st = path.lstat()
    except FileNotFoundError:
        return None
    _require(not stat.S_ISLNK(st.st_mode) and
             not (getattr(st, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT),
             f'不接受链接或重解析点 {path}')
    return st


def _root(folder):
    folder = Path(folder).expanduser().absolute()
    _require('..' not in folder.parts and not str(folder).startswith(('//', '\\\\')), '需要本地工程目录')
    for item in (*reversed(folder.parents), folder):
        st = _info(item)
        _require(st and stat.S_ISDIR(st.st_mode), f'不是有效工程目录 {item}')
    return folder


def _existing(folder, name):
    sub = folder/'fx'
    st = _info(sub)
    if st is None:
        return False
    _require(stat.S_ISDIR(st.st_mode), 'fx 不是目录')
    target = folder/name
    st = _info(target)
    if st is None:
        return False
    _require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1, f'同名目标不是独立的常规文件 {name}')
    return True


def _plan(events, fps):
    _require(type(fps) is int or (isinstance(fps, str) and
             re.fullmatch(r'[1-9][0-9]*/[1-9][0-9]*', fps)), '帧率应为整数或分数')
    rate = Fraction(fps)
    _require(0 < rate <= 1000, '无效帧率')
    _require(isinstance(events, list) and len(events) <= 2048, '拟音清单不合法')
    result, used = [], set()
    for item in events:
        _require(isinstance(item, dict) and set(item) == {'file','frames','kind','seed'}, '拟音字段不符')
        kind, seed, n = item['kind'], item['seed'], item['frames']
        _require(kind in _KINDS, '未知拟音类型')
        _require(type(seed) is int and 1 <= seed <= 2048 and seed not in used, '编号无效或重复')
        used.add(seed)
        _require(item['file'] == f'fx/{seed:03d}-{kind}.wav', '文件路径必须与拟音编号和类型一致')
        _require(type(n) is int and 0 < n <= 12*rate, '单段拟音应在 12 秒以内')
        # Nearest whole sample, with half ties rounded up, without float drift.
        samples = int(Fraction(n*_RATE, rate) + Fraction(1, 2))
        result.append(dict(item, samples=samples))
    return result


def _wave(spec):
    """Deterministic stereo noise layers with independent, nonperiodic envelopes."""
    try:
        import numpy as np
        from scipy.signal import lfilter
    except ImportError as exc:
        raise ValueError('拟音需要 NumPy 和 SciPy') from exc
    n, kind = spec['samples'], spec['kind']
    rng = np.random.PCG64(spec['seed']*17 + _KINDS.index(kind))
    def noise(count):
        return (rng.random_raw(count) >> 11).astype(np.float64) * (2.0**-52) - 1.
    def low(x, hz):
        r = np.exp(-2*np.pi*hz/_RATE)
        return lfilter([1-r], [1., -r], x)
    def band(lo, hi):
        x = noise(n)
        y = low(x-low(x, lo), hi)
        y = low(y, hi)
        return y / max(1e-12, float(np.sqrt(np.mean(y*y))))
    u = np.arange(n, dtype=np.float64) / (n-1)
    t = u * (n-1) / _RATE
    def pulse(center, rise, fall):
        x = t - center
        return np.exp(np.minimum(x,0)/rise - np.maximum(x,0)/fall)
    def flutter(count):
        return np.interp(u, np.linspace(0,1,count), noise(count))
    direction = -1 if spec['seed'] % 2 else 1
    if kind == 'air':
        swell = (u**2)*(1-u)**1.6
        front = np.exp(-((u-.61)/.17)**2)
        mid = swell * (band(90,820) + front*band(710,5700)) * (1+.22*flutter(12))
        side = swell * .33*band(390,5000)
        pan = .80 * (2*u-1)
    elif kind == 'cloth':
        env = np.zeros(n)
        count = max(5, round(n/_RATE*23))
        for pos, gain in zip(noise(count), noise(count)):
            env += (1+.6*gain)*pulse((.50+.43*pos)*t[-1], .004, .015)
        env *= (.75+.25*flutter(2*count)) * u*(1-u)
        mid = env*(band(450,3100)+.34*band(3400,11000))
        side = env*.38*band(1700,7800)
        pan = .30*(2*u-1) + .15*flutter(5)
    elif kind == 'impact':
        hit = min(.007,.07*t[-1])
        transient = pulse(hit,.0006,.009)
        thud = pulse(hit+.003,.002,.077)
        debris = pulse(hit+.038,.003,.044)
        mid = thud*band(40,155) + .65*transient*band(400,5400) + .19*debris*band(150,1100)
        side = (.13*debris+.08*thud)*band(250,2000)
        pan = .10*np.exp(-t/.08)
    else:
        # Asymmetric latch, travel and release with no periodic oscillator.
        a = min(.004, .05*t[-1])
        b = min(.078, .57*t[-1]) * (1+.08*noise(1)[0])
        latch = pulse(a,.00035,.004) + .48*pulse(a+.009,.0005,.007)
        release = pulse(b,.00045,.005) + .32*pulse(b+.017,.0006,.009)
        slide = pulse((a+b)*.5,.009,.018)
        mid = latch*band(2300,10500) + .84*release*band(900,6400) + .22*slide*band(400,2300)
        side = (.17*latch+.24*release+.10*slide)*band(1100,9700)
        pan = .26*np.tanh((t-b*.6)/.009)
    pan *= direction
    pair = np.column_stack(((mid+side)*np.sqrt(1-pan), (mid-side)*np.sqrt(1+pan)))
    edge = np.clip(np.minimum(t/.0008, (t[-1]-t)/.005), 0., 1.)
    pair *= (edge*edge*(3-2*edge))[:,None]
    peak = float(np.max(np.abs(pair)))
    _require(peak > 0 and np.isfinite(peak), '拟音层电平异常')
    pcm = np.rint(pair*(.82*32767/peak)).astype('<i2').tobytes()
    header = struct.pack('<4sI4s4sIHHIIHH4sI', b'RIFF', 36+len(pcm), b'WAVE', b'fmt ',
                         16, 1, 2, _RATE, _RATE*4, 4, 16, b'data', len(pcm))
    return header+pcm


def _match(folder, spec, payload):
    name = spec['file']
    target = folder/name
    _require(_existing(folder, name) and target.lstat().st_size == len(payload),
             f'拒绝替换已有文件 {name}')
    with target.open('rb') as src:
        _require(src.read(len(payload)+1) == payload, f'同名文件内容不同 {name}')


def _publish(folder, spec, payload):
    name = spec['file']
    target = folder/name
    _existing(folder, name)
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix='.foley-', delete=False) as out:
        stage = Path(out.name)
        try:
            out.write(payload)
            out.flush()
            os.fsync(out.fileno())
        except BaseException:
            out.close()
            stage.unlink(missing_ok=True)
            raise
    try:
        _existing(folder, name)
        try:
            if os.name == 'nt':
                os.rename(stage, target)
            else:
                os.link(stage, target)
        except FileExistsError:
            _match(folder, spec, payload)
            return False
        return True
    finally:
        stage.unlink(missing_ok=True)


def materialize(folder, events, fps, *, execute=False):
    """Plan by default. Only literal True may compare or synthesize sample bytes."""
    files = _plan(events, fps)
    folder = _root(folder)
    existing = [spec for spec in files if _existing(folder, spec['file'])]
    report = dict(ok=True, executed=execute is True, planned=len(files), written=0, reused=0, files=files)
    if execute is not True or not files:
        return report
    # Reject unknown pre-existing files before publishing any new event.
    for spec in existing:
        _match(folder, spec, _wave(spec))
        report['reused'] += 1
    (folder/'fx').mkdir(exist_ok=True)
    checked = {item['file'] for item in existing}
    for spec in files:
        if spec['file'] not in checked:
            made = _publish(folder, spec, _wave(spec))
            report['written' if made else 'reused'] += 1
    return report
