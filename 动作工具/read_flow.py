"""Run using FlowHMR runtime/python.exe (Autodesk fbx + numpy)."""
import fbx, numpy as np, hashlib, argparse
from pathlib import Path

def convert(source, dest):
    m=fbx.FbxManager.Create()
    scene=fbx.FbxScene.Create(m,'capture')
    imp=fbx.FbxImporter.Create(m,'fbx')
    try:
        if not imp.Initialize(str(source)) or not imp.Import(scene):
            raise ValueError(imp.GetStatus().GetErrorString())
        span=scene.GetCurrentAnimationStack().GetLocalTimeSpan()
        settings=scene.GetGlobalSettings()
        rate=fbx.FbxTime.GetFrameRate(settings.GetTimeMode())
        if not 1<=rate<=240: raise ValueError("FBX 帧率不支持")
        scale=settings.GetSystemUnit().GetScaleFactor()/100
        start=span.GetStart().GetSecondDouble()
        count=round((span.GetStop().GetSecondDouble()-start)*rate)+1
        names='Hips LeftUpLeg RightUpLeg Spine LeftLeg RightLeg Spine1 LeftFoot RightFoot Spine2 LeftToeBase RightToeBase Neck LeftShoulder RightShoulder Head LeftArm RightArm LeftForeArm RightForeArm LeftHand RightHand'.split()
        digits=[s+'Hand'+x for s in ('Left','Right') for x in ('Index','Middle','Pinky','Ring','Thumb')]
        names += [n+str(j) for n in digits for j in (1,2,3)]+[n+'3_end' for n in digits]
        nodes=[scene.GetNode(i) for i in range(scene.GetNodeCount())]
        def find(n):
            opts=[o for o in nodes if o.GetName().split(':')[-1]==n]
            if len(opts)!=1: raise ValueError('需要含手部的 FlowHMR 骨架，找不到唯一节点 '+n)
            return opts[0]
        bones=list(map(find,names))
        t=fbx.FbxTime()
        data=np.empty((count,len(names),7),dtype='f')
        for i in range(count):
            t.SetSecondDouble(start+i/rate)
            for j,node in enumerate(bones):
                mat=node.EvaluateGlobalTransform(t)
                x,y,z,_=mat.GetT()
                a,b,c,w=mat.GetQ()
                data[i,j]=x*scale,-z*scale,y*scale,w,a,-c,b
        if not np.isfinite(data).all(): raise ValueError('非有限动捕数据')
        np.savez_compressed(dest,names=names,xyz=data[:,:,:3],quat=data[:,:,3:],fps=rate,
                            sha256=hashlib.sha256(Path(source).read_bytes()).hexdigest(),start=start)
        print('FlowHMR',count,rate,len(names),dest)
    finally:
        m.Destroy()

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('fbx')
    p.add_argument('npz')
    args=p.parse_args()
    convert(args.fbx,args.npz)
