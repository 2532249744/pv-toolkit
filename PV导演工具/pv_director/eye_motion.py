"""Deterministic gaze and blink guards."""
import math
import random
from bisect import bisect_right

def _clip(x,lo=0.,hi=1.):
    return max(lo,min(hi,x))


def _smooth(t):
    t=_clip(t)
    return t*t*(3.-2.*t)


def _angles(first,last,fps,opts):
    """Minimum-jerk shifts separated by fixations with slow drift."""
    rng=random.Random(opts.get('seed',17))
    strength=opts.get('saccades',.55)
    cues=opts.get('cues',[])
    rows=[(c['frame'],c.get('yaw',0.),c.get('pitch',0.)) for c in cues]
    if not rows or rows[0][0]>first:rows.insert(0,(first,0.,0.))
    if rows[-1][0]<last:rows.append((last,0.,0.))
    times=[r[0] for r in rows]
    spans=[]
    pos=first
    x=y=0.
    while pos<=last:
        dwell=max(4,round(rng.uniform(.29,1.05)*fps))
        if rng.random()<.19:dwell+=int(.45*fps)
        end=pos+dwell
        nx=rng.uniform(-.87,.87)
        ny=rng.uniform(-.48,.48)
        if rng.random()<.3:nx,ny=-.2*x,-.25*y
        n=max(1,round((.038+.014*math.hypot(nx-x,ny-y))*fps))
        spans.append((pos,end,n,x,y,nx,ny,rng.uniform(-.092,.092),rng.uniform(-.06,.06)))
        pos=end
        x,y=nx,ny
    j=0
    for f in range(first,last+1):
        if f>=spans[j][1]:j+=1
        start,end,n,x,y,nx,ny,dx,dy=spans[j]
        t=_clip((f-end+n)/n)
        u=t*t*t*(10.+t*(-15.+6.*t))
        drift=math.sin(math.pi*(f-start)/(end-start))**2
        env=_smooth(min(f-first,last-f)/max(2.,.18*fps))
        a,b=rows[max(0,bisect_right(times,f)-1)],rows[min(len(rows)-1,bisect_right(times,f))]
        mix=_smooth((f-a[0])/(b[0]-a[0])) if b[0]!=a[0] else 0.
        yield (a[1]+(b[1]-a[1])*mix+strength*env*(x+(nx-x)*u+dx*drift),
               a[2]+(b[2]-a[2])*mix+strength*env*(y+(ny-y)*u+dy*drift))


def _blink_guard(samples,fps):
    # Protect the whole existing closure arc, not just the closed plateau.
    window=max(2,round(fps*.12))
    guard=[1.]*len(samples)
    for i,(b,_) in enumerate(samples):
        if b<=1.e-5:continue
        for j in range(max(0,i-window),min(len(samples),i+window+1)):
            guard[j]=min(guard[j],_smooth((abs(i-j)-1)/window))
    return guard
