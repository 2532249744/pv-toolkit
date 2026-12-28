"""Read-only onset and pulse analysis. Coordinates are zero-based edit frames.

No decoded samples leave the process. The pulse estimate is a rhythmic grid
supported by measured attacks, not a meter or a bar/downbeat classification.
"""
from fractions import Fraction
from pathlib import Path
import math
import re
import shutil
import subprocess


_RATE = 16000
_HOP = 80
_HZ = _RATE // _HOP


def _deps():
    try:
        import numpy
        import scipy.signal
        import scipy.ndimage
    except ImportError as exc:
        raise ValueError('自动卡点需要 NumPy 和 SciPy') from exc
    return numpy, scipy.signal, scipy.ndimage


def _rate(fps):
    if type(fps) is not int and not (isinstance(fps, str) and re.fullmatch(r'[1-9][0-9]*/[1-9][0-9]*', fps)):
        raise ValueError('fps 需要正整数或精确分数，例如 30000/1001')
    rate = Fraction(fps)
    if not 0 < rate <= 1000:
        raise ValueError('无效帧率')
    return rate


def _decode(path, rate, offset, count, ffmpeg):
    np, _, _ = _deps()
    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise ValueError(f'找不到音频文件 {source}')
    app = ffmpeg or shutil.which('ffmpeg')
    if not app:
        raise ValueError('未找到 FFmpeg，无法读取节拍')
    start = float(offset/rate)
    span = float(count/rate)
    # Output-side seeking uses the decoded timeline, including codec delay.
    # Read from a local file only. Raw stereo goes straight to a private pipe.
    cmd = [str(app), '-nostdin', '-hide_banner', '-loglevel', 'error', '-xerror',
           '-protocol_whitelist', 'file,pipe', '-i', str(source), '-map', '0:a:0',
           '-vn', '-sn', '-dn', '-ss', f'{start:.9f}', '-t', f'{span:.9f}',
           '-ar', str(_RATE), '-ac', '2', '-f', 'f32le', 'pipe:1']
    try:
        result = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                                timeout=max(90, (start+span)*.5))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError(f'无法用 FFmpeg 读取音频 {source.name}') from exc
    if result.returncode or len(result.stdout) % 8:
        msg = result.stderr.decode('utf-8', 'replace')[-350:].strip()
        raise ValueError('音频解码失败 ' + msg)
    return np.frombuffer(result.stdout, dtype='<f4').reshape(-1, 2)


def _envelope(samples):
    """Positive log-spectrum changes, in 5 ms hops. Measure L/R before summing."""
    np, _, ndi = _deps()
    size = 640
    hops = math.ceil(len(samples)/_HOP)
    # A zero-padded tail would manufacture an attack at the out point.
    wave = np.pad(samples, ((size//2 + 2*_HOP, size//2), (0,0)), mode='edge')
    wave[:size//2+2*_HOP] = 0
    windows = np.lib.stride_tricks.sliding_window_view(wave, size, axis=0)[::_HOP]
    taper = np.hanning(size).astype('f')
    flux = np.empty(hops, dtype=float)
    for i in range(0, hops, 512):
        spec = abs(np.fft.rfft(windows[i:min(i+512,hops)+2] * taper, axis=2))
        spec = np.log1p(spec.mean(axis=1) * 4)
        change = np.maximum(0, spec[2:] - spec[:-2])
        flux[i:i+len(change)] = .75*change[:,2:290].mean(1) + .25*change[:,2:9].mean(1)
    local = ndi.percentile_filter(flux, 35, size=35, mode='reflect')
    return ndi.gaussian_filter1d(np.maximum(0, flux-local), .85)


def _pulse(env, peaks):
    """Estimate a steady local pulse. Report only attacks supported by the grid."""
    np, signal, ndi = _deps()
    if len(peaks) < 4 or len(env) < 2*_HZ:
        return [], 0., 0.
    cap = np.percentile(env[peaks], 80)
    z = ndi.gaussian_filter1d(np.minimum(env, cap), 1.25)
    z -= z.mean()
    corr = signal.correlate(z, z, mode='full', method='fft')[len(z)-1:]
    if corr[0] <= 1e-12:
        return [], 0., 0.
    corr /= corr[0]
    # 60–200 BPM. A second and third cycle reduce half-time aliases.
    lags = np.arange(60, min(201, len(env)//3))
    candidates = corr[lags] + .40*np.maximum(0, corr[2*lags]) + .18*np.maximum(0, corr[3*lags])
    lag = int(lags[np.argmax(candidates)])
    periodicity = float(corr[lag])
    if periodicity < .13:
        return [], 0., 0.
    period = float(lag)
    refinements = []
    for k in range(1, min(9, (len(env)-8)//lag+1)):
        radius = 1 + k
        j = k*lag - radius
        i = j + int(np.argmax(corr[j:min(len(corr)-1,j+2*radius+1)]))
        a,b,c = corr[i-1:i+2]
        if b > .09 and b >= max(a,c):
            step = np.clip(.5*(a-c)/(a-2*b+c+1e-12), -.5, .5)
            refinements.append(((i+step)/k, b*k))
    if refinements:
        periods, weights = zip(*refinements)
        period = float(np.average(periods, weights=weights))
    # A cyclic histogram estimates phase even when a weak or absent attack
    # occurs at the first grid location. Never fill silent gaps with fake hits.
    width = round(period)
    phase = np.rint(peaks * width / period).astype(int) % width
    weights = np.minimum(env[peaks], cap) / cap
    hist = np.bincount(phase, weights=weights, minlength=width)
    origin = int(ndi.gaussian_filter1d(hist, 3., mode='wrap').argmax()) * period / width
    chosen = []
    for t in np.arange(origin - period, len(env) + 1, period):
        lo, hi = peaks.searchsorted([t-9, t+9], side='left')
        if hi > lo:
            pick = lo + np.argmax(weights[lo:hi]*np.exp(-.5*((peaks[lo:hi]-t)/5)**2))
            chosen.append(int(peaks[pick]))
    support = min(1., len(chosen)*period/len(env))
    strength = min(1., periodicity/.68)
    confidence = (.70*strength + .30*support)*min(1., len(chosen)/8)
    if len(chosen) < 4 or support < .35 or confidence < .32:
        return [], 0., 0.
    return chosen, round(60*_HZ/period, 2), round(confidence, 3)


def _measure(samples, rate, frames, offset=0, at=0):
    np, signal, _ = _deps()
    samples = np.asarray(samples, dtype='f')
    if samples.ndim == 1:
        samples = samples[:,None]
    samples = samples[:math.ceil((frames-at)*_RATE/rate)]
    n = len(samples)
    stop = min(frames, at + math.ceil(n * rate / _RATE))
    warnings = []
    result = dict(beats=[], accents=[], bpm=0., confidence=0., warnings=warnings,
                  offset=offset, at=at, end_exclusive=stop, seconds=round(n/_RATE, 6))
    if not n:
        warnings.append('指定入点后没有可分析的音频。')
        return result
    if not np.isfinite(samples).all():
        raise ValueError('解码后的音频含非有限值')
    if stop < frames:
        warnings.append(f'音乐早于剪辑结束，仅分析精剪第 {at}–{stop-1} 帧。')
    if n < _RATE*.08:
        warnings.append('音频不足 80 毫秒，无法可靠检测瞬态。')
        return result
    if np.max(abs(samples)) < 1e-5 or np.std(samples) < 1e-6:
        warnings.append('音频静音或电平过低，未推测节拍。')
        return result
    env = _envelope(samples)
    center = np.median(env)
    spread = np.median(abs(env-center))
    threshold = max(.0006, center + 3.5*spread, env.max()*.035)
    peaks, _ = signal.find_peaks(np.pad(env, 1), distance=16, height=threshold,
                                 prominence=max(threshold*.55, env.std()*.4))
    peaks -= 1
    if peaks.size and peaks[-1] >= len(env)-3:
        if np.max(abs(samples[-3*_HOP:])) < 2*np.max(abs(samples[-12*_HOP:-3*_HOP])):
            peaks = peaks[:-1]
    if not len(peaks):
        warnings.append('未检测到稳定瞬态，保留原切点。')
        return result
    # At the left edit boundary the step from zero can mimic a drum hit.
    if peaks[0] < 3 and np.max(abs(samples[:3*_HOP])) < 2*np.max(abs(samples[3*_HOP:12*_HOP])):
        peaks = peaks[1:]
    if not len(peaks):
        warnings.append('未检测到可用节拍。')
        return result
    chosen, bpm, confidence = _pulse(env, peaks)
    # The analysis window starts responding slightly before the transient.
    # Snap isolated impacts to the actual peak sample within the local window.
    def timestamp(i):
        middle = int(i) * _HOP
        start = max(0, middle-_HOP)
        local = np.max(abs(samples[start:middle+4*_HOP]), axis=1)
        k = int(np.argmax(local))
        if local[k] > 4 * np.sqrt(np.mean(local*local)):
            return start + k
        return min(n-1, middle+_HOP)
    def convert(indices):
        return sorted({min(stop-1, at+round(timestamp(i)*rate/_RATE)) for i in indices})
    strong = peaks[env[peaks] >= max(threshold, .80*np.percentile(env[peaks], 80))]
    if peaks[0] == 0 and np.max(abs(samples[:_HOP])) > 2*np.max(abs(samples[_HOP:8*_HOP])):
        strong = np.union1d(strong, [0])
    if not chosen and n >= _RATE:
        # Stationary broadband noise contains random spectral peaks, but no
        # meaningful level changes. Avoid treating them as cut suggestions.
        window = 8*_HOP
        blocks = samples[:n//window*window].reshape(-1, window, samples.shape[1])
        rms = np.sqrt((blocks**2).mean(axis=(1,2)))
        if rms.max() < 1.3*rms.mean() and rms.std() < .08*rms.mean():
            warnings.append('音量平稳，未检测到可靠的节拍或重音。')
            return result
    result.update(beats=convert(chosen), accents=convert(strong), bpm=bpm, confidence=confidence)
    if not chosen:
        reason = '音频区间较短' if n < 2*_RATE else '节拍的重复性不足'
        warnings.append(reason + '，仅标记实测瞬态。')
    elif confidence < .55:
        warnings.append('节拍置信度偏低，请复核自动切点。')
    return result


def analyze(path, fps, frames, *, offset=0, at=0, ffmpeg=None):
    """Measure audible hits in [at, frames), starting at audio frame offset.

    confidence is a 0–1 heuristic from periodicity, supported grid positions
    and hit count. It is not the probability of a correct BPM estimate.
    """
    rate = _rate(fps)
    if not all(type(v) is int and 0 <= v <= 2147483647 for v in (frames, offset, at)) or frames == 0:
        raise ValueError('frames 应为正整数，offset、at 应为非负整数帧')
    if at >= frames:
        return dict(beats=[], accents=[], bpm=0., confidence=0., offset=offset, at=at,
                    end_exclusive=at, seconds=0., warnings=['音乐播入点在时间线之外。'])
    return _measure(_decode(path, rate, offset, frames-at, ffmpeg), rate, frames, offset, at)
