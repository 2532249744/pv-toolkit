"""Art-directed weights in source time. Independent of shot cuts and FPS."""
from bisect import bisect_right

# All targets are deltas from the expression that the character already has.
# Lid weights are relative to the model's own blink, not a mesh scale.
_PRESETS={
    'neutral':{},
    'focus':dict(upper=.088,lower=.026,shade=.215,spark=-.14,diameter=-.044,brow_focus=.085),
    'surprise':dict(upper=-.083,lower=-.042,shade=-.29,spark=.22,diameter=-.104,brow_up=.161),
    'warm':dict(upper=.025,lower=.106,shade=.021,spark=.16,diameter=.048,brow_soft=.102,brow_up=.033),
    # A taut lower lid with a steady upper margin versus an upper lid
    # falling over a relaxed lower one. Preserve authored glint and pupil cues.
    'resolve':dict(upper=.054,lower=.138,shade=.332,spark=.045,diameter=-.069,brow_focus=.236),
    'sad':dict(upper=.158,lower=-.035,shade=.129,spark=-1.,diameter=.025,brow_worry=.228,brow_up=.048),
    'fear':dict(upper=-.088,lower=-.026,shade=-.251,spark=-.34,diameter=-.202,brow_up=.122,brow_worry=.089),
}
MOODS=tuple(_PRESETS)
BROWS=('brow_up','brow_focus','brow_worry','brow_soft')
FIELDS=('upper','lower','shade','spark','diameter',*BROWS)

def sample(first,last,fps,cues,gain=1.):
    """The authored frame marks the eye beat. Brows follow, then lid tension."""
    if type(gain) not in (int,float) or not 0.<=gain<=1.5:
        raise ValueError('expression_gain 需要 0 到 1.5 之间的数值')
    points={first:{},last:{}}
    for c in cues:
        points[c['frame']]={k:v*c['amount'] for k,v in _PRESETS[c['mood']].items()}
    times=sorted(points)
    def between(t):
        i=bisect_right(times,t)
        a=times[max(i-1,0)]
        b=times[min(i,len(times)-1)]
        u=(t-a)/(b-a) if a!=b else 0.
        u=u*u*(3.-2.*u)
        return {k:(1.-u)*points[a].get(k,0.)+u*points[b].get(k,0.) for k in FIELDS}
    rows=[]
    for f in range(first,last+1):
        # Ease the delay back to zero at the end, preserving a final neutral.
        tail=min(1.,(last-f)/max(1.,.16*fps))
        current=between(f)
        if cues:
            brows=between(max(first,f-.054*fps*tail))
            lids=between(max(first,f-.082*fps*tail))
            current.update({k:brows[k] for k in BROWS})
            current.update({k:lids[k] for k in ('upper','lower','shade')})
        for k in ('upper','lower',*BROWS):
            current[k]*=gain
        current['spark']=max(0.,min(1.5,1.+current['spark']))
        current['shade']=max(0.,min(1.,.5+gain*current['shade']))
        rows.append(current)
    return rows
