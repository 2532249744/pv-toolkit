"""Generate original test geometry, evaluate the published modifiers and store geometry only."""
import sys,math,json
from pathlib import Path
import bpy as b
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from math import pi,sin,cos
sys.dont_write_bytecode=True
base=Path(sys.argv[sys.argv.index('--')+1]).resolve()
for d in ('动作工具','渲染器/PV7/tools'):
    sys.path.insert(0,str(base/d))
import motionkit as mk,guard
scene=b.context.scene
N=150
scene.frame_start=1;scene.frame_end=N;scene.render.fps=30
# Woven sample with a modest pleat; sphere is a separate material on this mesh.
U,V=87,59
pos=[]
for i in range(V):
    v=i/(V-1)
    for j in range(U):
        u=j/(U-1)
        pos.append(((u-.5)*.94,-.28+.009*sin(u*15*pi+v*1.1)+.003*sin(u*32*pi+v*4),(v-.5)*.595))
faces=[(i,i+1,i+U+1,i+U) for i in range(U*V-U) if i%U<U-1]
npan=len(faces)
M=U*V
# Geodesic ball with smooth normals.
import bmesh
mesh=b.data.meshes.new('Probe')
bm=bmesh.new();bmesh.ops.create_icosphere(bm,subdivisions=4,radius=.155)
bm.to_mesh(mesh);bm.free()
sphere=np.array([tuple(v.co) for v in mesh.vertices])
pos+=sphere.tolist()
faces+=[tuple(k+M for k in p.vertices) for p in mesh.polygons]
me=b.data.meshes.new('Swatch');me.from_pydata(pos,[],faces);me.update()
ob=b.data.objects.new('Swatch',me)
scene.collection.objects.link(ob)
for n in ['Ribbon','Probe']:me.materials.append(b.data.materials.new(n))
for f in me.polygons:f.material_index=int(f.index>=npan);f.use_smooth=True
guard.apply(scene,ob,ob,[0],[1],leg_offset=.52)
md=ob.modifiers[-1]
positions=np.array(pos,dtype='f')
tri=np.array([tuple(t.vertices) for t in me.loop_triangles],dtype='i')
tp=tri[tri[:,0]<M];ts=tri[tri[:,0]>=M]-M
fpanel=tp.tolist();fball=ts.tolist()
def collisions(panel,ball):
    a=BVHTree.FromPolygons(panel.tolist(),fpanel,all_triangles=True)
    return len(a.overlap(ball))
panels=[];centers=[];hits=[]
for f in range(N):
    t=f/N*2*pi
    center=np.array([.235*sin(t-.82),-.28+.103-.079*cos(2*t-.37),.088*sin(2*t-.6)],dtype='f')
    centers.append(center)
    positions[M:]=sphere+center
    me.vertices.foreach_set('co',positions.ravel());me.update();ob.update_tag()
    scene.frame_set(f+1)
    b.context.view_layer.update()
    dg=b.context.evaluated_depsgraph_get()
    ev=ob.evaluated_get(dg).data
    p=np.empty_like(positions);ev.vertices.foreach_get('co',p.ravel())
    assert np.max(abs(p[M:]-positions[M:]))<1.e-6
    ball=BVHTree.FromPolygons(positions[M:].tolist(),fball,all_triangles=True)
    hits.append([collisions(q,ball) for q in (positions[:M],p[:M])])
    panels.append(p[:M])
a=np.array(hits)
print('GUARD',a.max(axis=0),a.sum(axis=0),(a>0).sum(axis=0),flush=True)
md.show_viewport=False
# Build a completely independent articulated ribbon fixture.
arm=b.data.objects.new('Pendulum',b.data.armatures.new('Swing'))
scene.collection.objects.link(arm)
b.context.view_layer.objects.active=arm;arm.select_set(True)
b.ops.object.mode_set(mode='EDIT')
def bone(name,start,end,parent=None):
    k=arm.data.edit_bones.new(name);k.head=start;k.tail=end
    if parent:k.parent=parent
    return k
root=bone('Pivot',(0,0,.29),(0,0,.39))
for name,x,z in [('上半身',0,0),('首',0,.22),('腕.L',.12,.16),('腕.R',-.12,.16)]:
    bone(name,(x,.55,z),(x,.55,z+.08))
K=7
L=15
chains=[]
for j in range(K):
    names=[]
    parent=root
    def at(q):
        u=(j-3)/3
        z=.267+.031*u*u
        return (u*.255+.023*sin(4.7*q+u)*q,-.017*cos(q*pi*2+u),z-(.59-.12*abs(u)**1.4)*q)
    for k in range(L+1):
        name='Hair_'+str(j)+'_'+str(k)
        parent=bone(name,at(k/L),at((k+1)/L),parent)
        names.append(name)
    chains.append(names)
b.ops.object.mode_set(mode='OBJECT')
p=arm.pose.bones
pivot=p['Pivot']
for f in range(N):
    t=f/N*2*pi
    pivot.location=(.098*sin(2*t-.42),.026*cos(2*t),0.)
    phi=.25*cos(2*t-.2)+.067*sin(4*t)
    pivot.rotation_quaternion=pivot.bone.matrix_local.to_quaternion().inverted()@__import__('mathutils').Quaternion((0,1,0),phi)@pivot.bone.matrix_local.to_quaternion()
    pivot.keyframe_insert('location',frame=f+1)
    pivot.keyframe_insert('rotation_quaternion',frame=f+1)
def chain_positions():
    out=[]
    for f in range(1,N+1):
        scene.frame_set(f)
        out.append([[tuple(p[n].head) for n in names] for names in chains])
    return np.array(out,'f')
before=chain_positions()
mk.hair.bake(dict(frames=[1,N],wind=5.4,hz=1.46,limit_deg=41,damping=.64,gravity=.9,collision=False,strength=1.,fade_in=0,fade_out=7))
after=chain_positions()
disp=np.linalg.norm(before[:,:,-1]-after[:,:,-1],axis=-1)*1000
print('HAIR',np.round([disp.max(),disp.mean()],2),before.min((0,1,2)),after.min((0,1,2)),after.max((0,1,2)))
assert np.allclose(before[:,:,0],after[:,:,0],atol=1.e-5)
np.savez('samples.npz',shape=[V,U],base=positions[:M],panels=np.array(panels),centers=np.array(centers),hits=a,ball=sphere.astype('f'),bt=ts,pt=tp,before=before,after=after,displacement=disp)
import csv
with open('stats.csv','w',encoding='utf-8-sig',newline='') as out:
    rows=csv.writer(out)
    rows.writerow(['镜头内帧序号','防穿关闭相交三角面对数','防穿开启相交三角面对数','各发束末端与刚性跟随的最大偏移_mm'])
    for i in range(N):rows.writerow([i+1,*hits[i],round(float(disp[i].max()),3)])
