"""Small portrait accents anchored to the undeformed mesh, without UV assumptions."""
import re

import bpy
import numpy as np


def _pair(p):
    # Only accept two separated, similarly sized iris patches in local X/Z.
    if len(p) < 24:
        return
    x = np.sort(p[:, 0])
    i = int(np.argmax(np.diff(x)))
    left = p[p[:, 0] <= x[i]]
    right = p[p[:, 0] >= x[i + 1]]
    if min(len(left), len(right)) < max(12, .28 * len(p)):
        return
    centers = [(q.max(0) + q.min(0)) * .5 for q in (left, right)]
    gap = centers[1][0] - centers[0][0]
    if gap <= 1e-7 or x[i + 1] - x[i] < .35 * gap:
        return
    sizes = np.asarray([np.ptp(q, axis=0) for q in (left, right)]) / gap
    if (np.max(np.abs(centers[1][1:] - centers[0][1:])) > .055 * gap or
            np.max(np.abs(sizes[1] - sizes[0])) > .055):
        return
    w, depth, h = sizes.mean(0)
    if not (.145 < w < .48 and .14 < h < .48 and .63 < w/h < 1.65 and depth < .35):
        return
    return (centers[0]+centers[1])*.5, float(gap), (float(w*.5),float(h*.5))


def _face(p):
    # Require actual cheek surfaces on both sides. Find the projecting tip,
    # rejecting flat planes, lips and points at the edge of the search band.
    x,y,z = p.T
    cheek = (np.abs(np.abs(x)-.54)<.145) & (np.abs(z+.245)<.105) & (np.abs(y)<.24)
    if min(np.sum(cheek & (x>0)),np.sum(cheek & (x<0))) < 5:
        return
    origin = np.median(p[cheek,1:],axis=0)
    result = {'cheek':(.54,float(origin[0]),float(origin[1]))}
    strip = p[(abs(x)<.075)&(z<-.14)&(z>-.56)]
    sides = p[(abs(abs(x)-.14)<.055)&(z<-.225)&(z>-.52)]
    if min(len(strip),len(sides)) < 6:
        return result
    sign = np.sign(np.median(strip[:,1])-origin[0])
    tip = strip[np.argmax(sign*strip[:,1])]
    relief = sign*(tip[1]-np.median(sides[:,1]))
    if (abs(tip[0])<.038 and -.51<tip[2]<-.195 and .05<relief<.42 and
            .10 < sign*(tip[1]-origin[0]) < .68 and
            np.sum(np.linalg.norm(strip-tip,axis=1)<.06)>=3):
        result['nose'] = (0.,float(tip[1]),float(tip[2]))
    return result


def _lid(p):
    # Fit the lower envelope in interocular units. Require a matching arc on
    # both sides so that an eyelash decal cannot masquerade as an eye white.
    arcs=[]
    for sign in (-1,1):
        u=sign*p[:,0]-.5
        z=p[:,2]
        keep=(abs(u)<.245)&(abs(p[:,1])<.26)&(z<-.075)&(z>-.32)
        if keep.sum()<6:
            return
        low=z[keep].min()
        points=[]
        for a in np.linspace(-.245,.196,11):
            ids=np.flatnonzero(keep & (u>=a) & (u<a+.0441) & (z<low+.075))
            if len(ids):
                i=ids[np.argmin(z[ids])]
                points.append((u[i],z[i]))
        if len(points)<6:
            return
        xs,zs=np.asarray(points).T
        if xs.min()>-.115 or xs.max()<.115:
            return
        poly=np.polyfit(xs,zs,2)
        if (not .035<poly[0]<3. or abs(poly[1])>.30 or
                np.sqrt(np.mean((np.polyval(poly,xs)-zs)**2))>.016):
            return
        arcs.append(poly)
    if np.max(abs(np.polyval(arcs[0],[-.15,0,.15])-np.polyval(arcs[1],[-.15,0,.15])))<.022:
        return tuple(map(float,np.mean(arcs,axis=0)))


def _iris_surface(mesh, xyz, edges, slot, info):
    """Identify connected iris surfaces and exclude any detached reflection cards."""
    adj={}
    for a,b in edges:
        adj.setdefault(a,set()).add(b)
        adj.setdefault(b,set()).add(a)
    components=[[],[]]
    while adj:
        todo=[next(iter(adj))]
        ids=set()
        while todo:
            v=todo.pop()
            if v in ids:
                continue
            ids.add(v)
            todo.extend(adj.pop(v)-ids)
        pts=xyz[list(ids)]
        span=np.ptp(pts,axis=0)
        components[int(pts[:,0].mean()>info['center'][0])].append((span[0]*span[2],ids))
    main=set()
    counts=[]
    for side in components:
        side.sort(key=lambda q:-q[0])
        if not side or len(side[0][1])<12:
            return set()
        chosen=set(side[0][1])
        base=xyz[list(chosen)]
        for area,ids in side[1:]:
            if area<=.35*side[0][0]:
                continue
            # A separate limbal rim can share both the diameter and UV extent
            # of the main disk. Keep both when their projected bounds agree.
            patch=xyz[list(ids)]
            for fn in (np.min,np.max):
                delta=abs(fn(patch,axis=0)-fn(base,axis=0))
                if max(delta[0],delta[2])>.016*info['distance']:
                    return set()
            chosen.update(ids)
        main.update(chosen)
        counts.append(len(chosen))
    info['iris_vertices']=tuple(counts)
    if len(main)==sum(len(ids) for side in components for _,ids in side):
        return edges
    # Only use a measured, strictly disjoint UV interval as a binary surface ID.
    # Light placement still comes exclusively from rest-space geometry.
    uv=mesh.uv_layers.active
    if not uv:
        return set()
    zones=[[],[]]
    for f in mesh.polygons:
        if f.material_index==slot:
            zones[int(f.vertices[0] not in main)].extend(uv.uv[k].vector[:] for k in f.loop_indices)
    body,card=map(np.asarray,zones)
    for axis in (0,1):
        for sign in (1,-1):
            hi=(sign*body[:,axis]).max()
            lo=(sign*card[:,axis]).min()
            if lo-hi>.001:
                gap=(lo-hi)*.25
                info['iris_separator']=(uv.name,axis,float(sign*(hi+gap)),float(sign*(lo-gap)))
                return {(a,b) for a,b in edges if a in main}
    return set()


def _geometry(mesh,xyz,info):
    """Measure the actual contour at vertical cuts through each half of an eye patch."""
    target={i:r for i,r in info['slots'].items() if r in {'IRIS','SCLERA'}}
    edges={r:set() for r in target.values()}
    for f in mesh.polygons:
        role=target.get(f.material_index)
        if role:
            edges[role].update(f.edge_keys)
    iris=next(i for i,v in target.items() if v=='IRIS')
    edges['IRIS']=_iris_surface(mesh,xyz,edges['IRIS'],iris,info)
    result={}
    for role,ids in edges.items():
        if not ids:
            continue
        pairs=(xyz[np.asarray(list(ids))]-info['center'])/info['distance']
        fits=[]
        for sign in (-1,1):
            half=pairs[(sign*pairs[:,:,0]>.05).all(axis=1)]
            if len(half)<12:
                break
            lo=half.min((0,1))
            hi=half.max((0,1))
            mid=(lo+hi)/2
            radius=(hi-lo)/2
            if role=='IRIS':
                if min(radius[0],radius[2])<.055:
                    break
                cuts=mid[0]+np.linspace(-.75,.75,25)*radius[0]
            else:
                cuts=sign*(.5+np.linspace(-.205,.205,41))
            # Intersect mesh edges, including the silhouette of split/seamed UVs.
            a,b=half[:,0],half[:,1]
            keep=abs(b[:,0]-a[:,0])>1e-7
            a,b=a[keep],b[keep]
            if not len(a):
                break
            f=(cuts[:,None]-a[:,0])/(b[:,0]-a[:,0])
            inside=(f>=-1e-6)&(f<=1.000001)
            if not inside.any(1).all():
                break
            depth=a[:,2]+f*(b[:,2]-a[:,2])
            low=np.where(inside,depth,np.inf).min(1)
            top=np.where(inside,depth,-np.inf).max(1)
            if role=='IRIS':
                # Counter the natural tilt of this eye, without changing the pupil.
                u=(cuts-mid[0])/radius[0]
                v=((top+low)*.5-mid[2])/radius[2]
                tilt=float(np.dot(u,v)/np.dot(u,u))
                if abs(tilt)>.38 or (top-low).min()<.78*radius[2]:
                    break
                fit=(mid[0],mid[2],radius[0],radius[2],tilt)
            else:
                u=(sign*cuts-.5)/.205
                poly=np.polyfit(u,low,4)
                residual=np.polyval(poly,u)-low
                if abs(residual).max()>.012 or (top-low).min()<.027:
                    break
                fit=(*poly,np.sqrt(np.mean(residual**2)))
            fits.append(tuple(map(float,fit)))
        if len(fits)==2:
            result[role]=fits
    return result


def prepare(ob, roles):
    """Read only local rest coordinates. Return an empty result for ambiguous anatomy."""
    if not ob or ob.type!='MESH' or 'IRIS' not in roles.values():
        return {}
    mesh=ob.data
    if mesh.texco_mesh or not mesh.vertices or ob.mode=='EDIT':
        return {}
    size=np.asarray(mesh.texspace_size,dtype=float)
    loc=np.asarray(mesh.texspace_location,dtype=float)
    if np.any(size<=1e-8) or not np.isfinite((size,loc)).all():
        return {}
    xyz=np.empty((len(mesh.vertices),3),'f')
    mesh.vertices.foreach_get('co',xyz.ravel())
    indices={i:set() for i,r in roles.items() if r in {'IRIS','FACE','SCLERA'}}
    for f in mesh.polygons:
        if f.material_index in indices:
            indices[f.material_index].update(f.vertices)
    pts={i:xyz[list(vs)].astype(float) for i,vs in indices.items() if vs}
    pairs={i:_pair(v) for i,v in pts.items() if roles[i]=='IRIS'}
    primary=[i for i,a in pairs.items() if a is not None]
    if len(primary)!=1:
        return {}
    iris=primary[0]
    center,dist,radius=pairs[iris]
    names={i:slot.material.name for i,slot in enumerate(ob.material_slots) if slot.material}
    extra=len(pairs)>1 or any(re.search(r'eye[ _-]?(hi|light)|highlight|高光|反光|眼睛\d|(?:^|_)hi\d',s,re.I)
                              for i,s in names.items() if i!=iris)
    # Blender maps rest positions to .5 + (co - texspace_location)/(2*texspace_size).
    info={'scale':tuple(map(float,2*size/dist)),'offset':tuple(map(float,(loc-size-center)/dist)),
          'center':tuple(map(float,center)),'distance':dist,'radius':radius,'extra':extra,
          'slots':{iris:'IRIS'},'names':names}
    for i,v in pts.items():
        if roles[i]=='FACE' and 'cheek' not in info:
            marks=_face((v-center)/dist)
            if marks:
                info.update(marks)
                info['slots'][i]='FACE'
        if roles[i]=='SCLERA' and 'lid' not in info:
            lid=_lid((v-center)/dist)
            if lid:
                info['lid']=lid
                info['slots'][i]='SCLERA'
    info['eyes']=_geometry(mesh,xyz,info)
    if 'IRIS' in info['eyes']:
        radius=min(min(fit[2:4]) for fit in info['eyes']['IRIS'])
        world_scale=min(ob.matrix_world.to_3x3().col[i].length for i in (0,2))
        info['iris_span']=float(2.*radius*dist*world_scale)
    return info


def apply(material, role, info, *, strength=.5, eye_detail=0.):
    """Touch only the enhanced colour input of a new private surfaces group."""
    def skip(reason):
        return dict(changed=False,message=reason)
    detail=float(eye_detail) if role in ('IRIS','SCLERA') else 0.
    if not 0<=detail<=1 or not 0<=strength<=1:
        return skip('眼部参数超出范围')
    fits=info.get('eyes',{}).get(role) if info and detail else None
    if not info or not material or not material.node_tree or not (strength or fits):
        return skip('无有效的双眼定位或已关闭局部光')
    valid=[k for k,r in info['slots'].items() if r==role]
    if not valid:
        return skip('未找到可靠的局部几何')
    label=material.name.removeprefix('PV • ')
    if not any(re.fullmatch(re.escape(info['names'].get(i,''))+r'(?:\.\d+)?',label) for i in valid):
        return skip('此材质不属于已定位的区域')
    host=material.node_tree
    layers=[n for n in host.nodes if n.type=='GROUP' and n.node_tree and n.node_tree.get('pvcs_generated')]
    if len(layers)!=1:
        return skip('需要独立的表面增强组')
    t=layers[0].node_tree
    if t.users!=1 or t.library or t.get('pvcs_portrait'):
        return skip('共享或已处理的着色组')
    final=next((n for n in t.nodes if n.type=='MIX_RGB' and n.label=='保留原色'),None)
    if not final or not final.inputs[2].is_linked:
        return skip('未找到增强颜色分支')
    target=final.inputs[2]
    old=target.links[0].from_socket
    guard=next((n.outputs[0] for n in t.nodes if n.label=='原色高光保护'),None)
    prelit=any(n.type=='GROUP' and n!=layers[0] for n in host.nodes)
    energy=float(strength)*(.57 if prelit else 1.)
    created=[]
    base_y=min(n.location.y for n in t.nodes)-470
    rows={}

    def node(kind,title,inputs=(),**props):
        n=t.nodes.new(kind)
        created.append(n)
        n.label=title
        for key,val in props.items():
            setattr(n,key,val)
        level=0
        for i,v in enumerate(inputs):
            if isinstance(v,bpy.types.NodeSocket):
                t.links.new(v,n.inputs[i])
                level=max(level,depths.get(v.node,-1)+1)
            elif v is not None:
                n.inputs[i].default_value=v
        depths[n]=level
        n.location=(-3500+level*213,base_y-rows.get(level,0)*355)
        rows[level]=rows.get(level,0)+1
        return n

    depths={}
    def scalar(op,*args):
        return node('ShaderNodeMath','局部距离',args,operation=op).outputs[0]

    def vector(op,*args):
        return node('ShaderNodeVectorMath','眼距坐标',args,operation=op).outputs[1 if op=='DOT_PRODUCT' else 0]

    def fade(a,lo,hi):
        return node('ShaderNodeMapRange','柔边',(a,lo,hi,1.,0.),interpolation_type='SMOOTHSTEP').outputs[0]

    def spot(center,radius):
        unit=vector('DIVIDE',vector('SUBTRACT',pos,center),radius)
        return fade(vector('DOT_PRODUCT',unit,unit),.01,1.)

    def blend(src,mask,color,mode,title):
        if guard is not None:
            mask=scalar('MULTIPLY',mask,guard)
        return node('ShaderNodeMixRGB',title,(scalar('MULTIPLY',mask,energy),src,(*color,1.)),
                    blend_type=mode,use_clamp=False).outputs[0]

    def eye_v11():
        # Compare against the complete v1 branch without stacking its waterline or
        # catchlight on top of the new ones. Read live pigment after authored shading.
        side=scalar('GREATER_THAN',x,0.)
        def pick(i):
            a,b=fits[0][i],fits[1][i]
            return scalar('MULTIPLY_ADD',side,b-a,a) if abs(b-a)>1e-7 else a

        src=next(n for n in t.nodes if n.type=='GROUP_INPUT').outputs['原色']
        lum=node('ShaderNodeRGBToBW','原色明度',(src,)).outputs[0]
        room=fade(lum,.45,.92)
        if role=='SCLERA':
            # Signed distance to a quartic fitted independently to each lower lid.
            horizontal=scalar('MULTIPLY',scalar('SUBTRACT',u,.5),1./.205)
            floor=pick(0)
            for i in range(1,5):
                floor=scalar('MULTIPLY_ADD',floor,horizontal,pick(i))
            delta=scalar('SUBTRACT',z,floor)
            edge=fade(scalar('ABSOLUTE',horizontal),.56,.995)
            water=fade(scalar('ABSOLUTE',scalar('SUBTRACT',delta,.008)),.001,.010)
            soft=fade(scalar('ABSOLUTE',scalar('SUBTRACT',delta,.019)),.002,.026)
            # A soft, slightly cooler transition above the film gives white
            # sclerae depth without adding more light to saturated highlights.
            wash=scalar('MULTIPLY',edge,soft)
            wet=scalar('MULTIPLY',edge,scalar('MULTIPLY',water,room))
            base=node('ShaderNodeMixRGB','下睑接触柔色',
                      (scalar('MULTIPLY',wash,energy),old,(.938,.953,.969,1.)),
                      blend_type='MULTIPLY',use_clamp=False).outputs[0]
            return blend(base,wet,(.061,.079,.094),'ADD','沿下睑的水线')

        # Signed, normalized iris coordinates. Both glints face the same light.
        h=scalar('DIVIDE',scalar('SUBTRACT',x,pick(0)),pick(2))
        v=scalar('DIVIDE',scalar('SUBTRACT',z,pick(1)),pick(3))
        v=scalar('SUBTRACT',v,scalar('MULTIPLY',h,pick(4)))
        plane=node('ShaderNodeCombineXYZ','独立虹膜坐标',(h,v,0.)).outputs[0]
        r2=vector('DOT_PRODUCT',plane,plane)
        pigment=scalar('MULTIPLY',room,fade(lum,.035,.002))
        depth=scalar('MULTIPLY',pigment,fade(v,.76,-.16))
        toned=blend(old,depth,(.841,.857,.905),'MULTIPLY','上缘柔影')
        outer=scalar('MULTIPLY',fade(r2,.87,.46),fade(r2,.98,1.16))
        toned=blend(toned,scalar('MULTIPLY',pigment,outer),(.766,.790,.824),
                    'MULTIPLY','虹膜外环')
        band=scalar('MULTIPLY',fade(v,-.68,-.075),fade(r2,.48,.94))
        band=scalar('MULTIPLY',band,pigment)
        toned=blend(toned,band,(1.216,1.259,1.294),'MULTIPLY','虹膜下缘透色')
        toned=blend(toned,band,(.011,.017,.020),'ADD','虹膜底光')

        # Seam-free radial fibers in the fitted iris ring, attenuated in
        # wide shots. No angle discontinuity, fixed pupil, baked map or UV edit.
        span=info.get('iris_span',0.)
        if span>1.e-7:
            dist=node('ShaderNodeCameraData','虹膜观察距离').outputs['View Distance']
            near=fade(dist,span*42.,span*132.)
            radial=vector('NORMALIZE',plane)
            sample=vector('ADD',radial,vector('MULTIPLY',plane,(.136,.136,0.)))
            noise=node('ShaderNodeTexNoise','虹膜放射纹',noise_dimensions='3D')
            t.links.new(sample,noise.inputs['Vector'])
            noise.inputs['Scale'].default_value=6.8
            noise.inputs['Detail'].default_value=.35
            threads=node('ShaderNodeMapRange','纤维亮度范围',
                        (noise.outputs['Fac'],.255,.745,.893,1.107),
                        interpolation_type='SMOOTHSTEP').outputs[0]
            zone=scalar('MULTIPLY',fade(r2,.375,.13),fade(r2,.53,.845))
            mask=scalar('MULTIPLY',near,scalar('MULTIPLY',zone,pigment))
            toned=node('ShaderNodeMixRGB','随距离收敛的虹膜微纹',
                       (scalar('MULTIPLY',mask,energy),toned,threads),
                       blend_type='MULTIPLY',use_clamp=False).outputs[0]
            t['pvcs_iris_span']=span

        def glint(cx,cz,rx,rz):
            q=vector('DIVIDE',vector('SUBTRACT',plane,(cx,cz,0.)),(rx,rz,1.))
            return fade(vector('DOT_PRODUCT',q,q),.008,1.)
        reflection=scalar('MULTIPLY_ADD',glint(-.236,-.114,.052,.042),.52,
                          glint(-.405,-.194,.115,.081))
        gloss=.114 if info['extra'] else .216
        result=blend(toned,scalar('MULTIPLY',room,reflection),
                     (.935*gloss,.97*gloss,gloss),'ADD','双点角膜柔光')
        if 'iris_separator' in info:
            layer,axis,lo,hi=info['iris_separator']
            uv=node('ShaderNodeUVMap','独立反光片识别',uv_map=layer).outputs[0]
            value=node('ShaderNodeSeparateXYZ','材质分区',(uv,)).outputs[axis]
            result=node('ShaderNodeMixRGB','反光片保留原色',(fade(value,lo,hi),src,result),
                        blend_type='MIX',use_clamp=False).outputs[0]
        return result

    try:
        generated=node('ShaderNodeTexCoord','静止网格').outputs['Generated']
        coords=vector('MULTIPLY_ADD',generated,info['scale'],info['offset'])
        x,y,z=node('ShaderNodeSeparateXYZ','双眼中线',(coords,)).outputs[:3]
        if role=='IRIS':
            # The same signed catchlight offset on both irises.
            u=scalar('MULTIPLY_ADD',scalar('SIGN',x),-.5,x)
        else:
            u=scalar('ABSOLUTE',x)
        if role!='SCLERA':
            pos=node('ShaderNodeCombineXYZ','眼周坐标',(u,y,z)).outputs[0]
        if role=='FACE':
            warm=spot(info['cheek'],(.345,.185,.17))
            out=blend(old,warm,(1.045,.949,.943),'MULTIPLY','眼下暖色')
            if 'nose' in info:
                mask=spot(info['nose'],(.036,.042,.047))
                out=blend(out,mask,(.086,.066,.049),'ADD','鼻尖柔光')
        elif role=='IRIS':
            w,h=info['radius']
            lower=spot((0.,0.,-.61*h),(1.04*w,.17,.57*h))
            out=blend(old,lower,(1.121,1.158,1.179),'MULTIPLY','虹膜下缘透色')
            glint=spot((-.335*w,0.,.385*h),(.17*w,.16,.155*h))
            gloss=.109 if info['extra'] else .255
            out=blend(out,glint,(.94*gloss,.975*gloss,gloss),'ADD','角膜微光')
        else:
            a,b,c=info['lid']
            dx=scalar('SUBTRACT',u,.5)
            floor=scalar('MULTIPLY_ADD',scalar('MULTIPLY_ADD',a,dx,b),dx,c+.009)
            rim=fade(scalar('ABSOLUTE',scalar('SUBTRACT',z,floor)),.0015,.017)
            ends=fade(scalar('ABSOLUTE',dx),.123,.215)
            out=blend(old,scalar('MULTIPLY',rim,ends),(.075,.089,.1),'ADD','下睑水线')
        if fits:
            energy=.76 if prelit else 1.
            enhanced=eye_v11()
            switch=node('ShaderNodeMixRGB','眼部精修 1.1',(detail,out,enhanced),
                        blend_type='MIX',use_clamp=False)
            switch['pvcs_11_mix']=True
            out=switch.outputs[0]
        t.links.new(out,target)
        t['pvcs_portrait']=role
    except Exception:
        for n in reversed(created):
            t.nodes.remove(n)
        if not target.is_linked:
            t.links.new(old,target)
        raise
    return dict(changed=True,message={'FACE':'眼下暖色'+('和鼻尖光' if 'nose' in info else ''),
                                      'IRIS':'虹膜透色与角膜微光','SCLERA':'下睑水线'}[role])
