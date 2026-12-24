"""Stable strand coordinates from the artist's rest UV islands. No changes to UVMap."""
import numpy as np

def fit_strands(obj, slots):
    me=obj.data
    n=len(me.loops)
    vids=np.empty(n,'i')
    me.loops.foreach_get('vertex_index',vids)
    uv=np.empty(2*n,'f')
    me.uv_layers['UVMap'].data.foreach_get('uv',uv)
    uv=uv.reshape(-1,2)
    flow=np.zeros((n,3),'f')
    xyz=np.empty(len(me.vertices)*3,'f')
    me.vertices.foreach_get('co',xyz)
    xyz=xyz.reshape(-1,3)
    faces=[[] for _ in slots]
    for f in me.loop_triangles:
        if f.material_index in slots:
            faces[slots.index(f.material_index)].append(f.loops[:])
    stats=[]
    for mat,tris in zip(slots,faces):
        if not tris: continue
        ix=np.asarray(tris)
        # Preserve UV splits and separate unrelated islands that reuse the same texels.
        ids,inv=np.unique(np.c_[vids[ix.ravel()],np.rint(uv[ix.ravel()]*100000).astype(int)],axis=0,return_inverse=True)
        inv=inv.reshape(ix.shape)
        parent=np.arange(len(ids))
        edges=np.concatenate([inv[:,[0,1]],inv[:,[1,2]]],axis=0)
        a,b=edges.T
        while True:
            lo,hi=np.minimum(parent[a],parent[b]),np.maximum(parent[a],parent[b])
            if (lo==hi).all():break
            np.minimum.at(parent,hi,lo)
            parent=parent[parent]
        crd=ids[:,1:]/100000
        attr=np.zeros((len(ids),3),'f')
        order=parent.argsort()
        parts=np.split(order,np.where(np.diff(parent[order]))[0]+1)
        for part in parts:
            if len(part)<3:continue
            orig=crd[part]
            centered=orig-orig.mean(0)
            values,basis=np.linalg.eigh(centered.T@centered)
            r=centered@basis
            # Track a curved island's center rather than a fixed object-space axis.
            x,y=r.T
            width,height=np.ptp(r,axis=0)
            loc=xyz[ids[part,0]]
            scale=np.clip(np.linalg.norm(np.ptp(loc,axis=0))/max(.0001,np.hypot(width,height)),.16,2.7)
            if len(part)>28 and height>1.16*width and width>.0001:
                grid=np.linspace(y.min(),y.max(),min(44,max(5,len(part)//7)))
                w=np.exp(-((grid[:,None]-y[None,:])/(max(height/len(grid)*1.65,width*.115)))**2)
                mid=(w@x)/(w.sum(axis=1)+1.e-9)
                x=x-.87*np.interp(y,grid,mid)
            attr[part,0]=x*scale
            attr[part,1]=y*scale
            attr[part,2]=((int(part[0])*373)%997)/997.
        flow[ix.ravel()]=attr[inv.ravel()]
        stats.append((mat,len(parts),len(ix)))
    a=me.attributes.get('PV5.Flow') or me.attributes.new('PV5.Flow','FLOAT_VECTOR','CORNER')
    a.data.foreach_set('vector',flow.ravel())
    me.update()
    return stats
