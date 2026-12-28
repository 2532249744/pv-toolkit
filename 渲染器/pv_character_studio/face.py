"""Soft planes of the face, fitted in rest space and oriented by both eyes."""
import numpy as np
import bpy

def landmarks(ob, idx, data):
    """Measure front profile in eye-spacing units. No fixed names, slots or UVs."""
    if not data or data.get('slots',{}).get(idx)!='FACE' or 'nose' not in data:
        return {}
    mesh=ob.data
    ids=sorted({v for p in mesh.polygons if p.material_index==idx for v in p.vertices})
    if len(ids)<90: return {}
    points=np.asarray([tuple(mesh.vertices[i].co) for i in ids],dtype=float)
    points=(points-np.asarray(data['center']))/data['distance']
    if not np.isfinite(points).all():return {}
    x,y,z=points.T
    tip=np.array(data['nose'])
    front=-1. if tip[1]<data['cheek'][1] else 1.
    depth=front*y
    middle=points[(abs(x)<.018)&(z>-.98)&(z<-.51)&(depth>.015)]
    # Detect the projecting lower lip below the crease in a sampled midline.
    # Reject flat/missing profiles instead of guessing a mouth location.
    result=dict(nose=tuple(tip),front=front,scale=data['scale'],offset=data['offset'])
    contour=sorted(set((round(v[2],4),round(front*v[1],4)) for v in middle))
    choices=[]
    for j,(level,d) in enumerate(contour):
        if not -.905<level<-.61 or j<2 or j+2>=len(contour): continue
        prev,post=contour[j-1][1],contour[j+1][1]
        if d<max(prev,post): continue
        above=[h for q,h in contour if .014<q-level<.105]
        below=[h for q,h in contour if .035<level-q<.145]
        if not above or not below or d-min(above)<.005 or d-min(below)<.016:continue
        patch=points[(abs(z-level)<.04)&(abs(x)<.135)&(abs(depth-d)<.06)]
        if len(patch)<8 or min(np.sum(patch[:,0]<0),np.sum(patch[:,0]>0))<2:continue
        choices.append((level,d))
    if choices:
        level,d=min(choices)
        result['lip']=(0.,front*d,level)
    # Determine the under-chin fold and the outer ear extent independently.
    chin=points[(abs(x)<.10)&(z<-.88)&(z>-1.48)&(depth>-.1)]
    if len(chin)>5:
        level=chin[:,2].min()
        rim=chin[chin[:,2]<level+.055]
        if len(rim)>2: result['chin']=(0.,float(np.median(rim[:,1])),float(level))
    ear=points[(abs(x)>.895)&(depth<-.27)&(depth>-.95)&(abs(z+.29)<.44)]
    if len(ear)>20 and min((ear[:,0]<0).sum(),(ear[:,0]>0).sum())>=8:
        outer=ear[abs(ear[:,0])>=np.percentile(abs(ear[:,0]),55)]
        if np.ptp(outer[:,2])>.16 and abs(outer[:,0]).max()>1.:
            result['ear']=tuple(np.median(np.abs(outer)*[1,-front,1],axis=0)[:2])+(float(np.median(outer[:,2])),)
    return result


def _eye_sign(ob,camera,analysis):
    # Some imports invert the rest X axis. Choose the order from the actual bones.
    rig=ob.find_armature()
    targets=[c.target for c in camera.data.dof.focus_object.constraints if c.type=='COPY_LOCATION' and c.target]
    if len(targets)!=2 or not rig or not all(n and n in rig.data.bones for n in
                (analysis['left_eye'],analysis['right_eye'])):return []
    xform=ob.matrix_world.inverted_safe()@rig.matrix_world
    a,b=[xform@rig.data.bones[analysis[n]].head_local for n in ('left_eye','right_eye')]
    if (a-b).length<1.e-6 or abs(a.x-b.x)<.65*(a-b).length:return []
    return targets if a.x>b.x else list(reversed(targets))


def apply(mat,ob,idx,data,camera,analysis,strength):
    if not strength or ob.type!='MESH':return {}
    marks=landmarks(ob,idx,data)
    if not marks:return {}
    groups=[n.node_tree for n in mat.node_tree.nodes if n.type=='GROUP' and n.node_tree and
            n.node_tree.get('pvcs_surface')==mat.get('pvcs_surface') and n.node_tree.get('pvcs_generated')]
    if len(groups)!=1:return {}
    tree=groups[0]
    if tree.users!=1 or tree.get('pvcs_face_planes'):return {}
    end=next(n for n in tree.nodes if n.type=='MIX_RGB' and n.label=='保留原色')
    target=end.inputs[2]
    original=target.links[0].from_socket
    prelit=any(n.type=='GROUP' and n.node_tree!=tree for n in mat.node_tree.nodes)
    y0=min(n.location.y for n in tree.nodes)-530
    nodes={}
    row={}
    def make(typ,label,values=(),**attrs):
        n=tree.nodes.new(typ)
        n.label=label
        n.select=False
        for k,v in attrs.items():setattr(n,k,v)
        level=0
        for j,v in enumerate(values):
            if typ=='ShaderNodeVectorTransform':j='Vector'
            if isinstance(v,bpy.types.NodeSocket):
                tree.links.new(v,n.inputs[j])
                level=max(level,nodes.get(v.node,-1)+1)
            elif v is not None:n.inputs[j].default_value=v
        n.location=(-5570+level*205,y0-370*row.get(level,0))
        nodes[n]=level
        row[level]=row.get(level,0)+1
        return n
    def mathop(op,*vs,label='明暗过渡'):
        return make('ShaderNodeMath',label,vs,operation=op).outputs[0]
    def mul(a,b):return mathop('MULTIPLY',a,b)
    def vec(op,*vs,label='面部坐标'):
        return make('ShaderNodeVectorMath',label,vs,operation=op).outputs[1 if op=='DOT_PRODUCT' else 0]
    def ramp(f,a,b,name):
        return make('ShaderNodeMapRange',name,(f,a,b,0.,1.),interpolation_type='SMOOTHSTEP').outputs[0]
    def mix(f,a,b,label,mode='MULTIPLY'):
        return make('ShaderNodeMixRGB',label,(f,a,tuple(b)+(1.,) if isinstance(b,tuple) else b),
                    blend_type=mode,use_clamp=False).outputs[0]
    def spot(c,r,label):
        v=vec('DIVIDE',vec('SUBTRACT',folded,tuple(map(float,c))),r)
        return ramp(vec('DOT_PRODUCT',v,v),1.,.015,label)

    gen=make('ShaderNodeTexCoord','未变形位置').outputs['Generated']
    pos=vec('MULTIPLY_ADD',gen,marks['scale'],marks['offset'],label='以眼距为单位')
    x,y,z=make('ShaderNodeSeparateXYZ','局部轴',(pos,)).outputs[:3]
    u=mathop('ABSOLUTE',x)
    folded=make('ShaderNodeCombineXYZ','五官对称坐标',(u,y,z)).outputs[0]
    geo=next(n for n in tree.nodes if n.bl_idname=='ShaderNodeNewGeometry')
    albedo=next(n for n in tree.nodes if n.type=='GROUP_INPUT').outputs['原色']
    luma=vec('DOT_PRODUCT',albedo,(.2126,.7152,.0722),label='肌肤原亮度')
    colour_ok=ramp(luma,.055,.33,'避开眉睫和嘴线')
    highlight_ok=ramp(luma,.98,.58,'亮面留余量')
    normal=geo.outputs['Normal']
    eye=geo.outputs['Incoming']
    camera_offset=make('ShaderNodeVectorTransform','左上柔光箱',((-.83,.63,0.),),
                   vector_type='VECTOR',convert_from='CAMERA',convert_to='WORLD').outputs[0]
    key=vec('NORMALIZE',vec('ADD',eye,camera_offset))
    nl=vec('DOT_PRODUCT',normal,key,label='受光方向')
    lit=ramp(nl,-.30,.78,'柔光')
    pair=_eye_sign(ob,camera,analysis)
    if pair:
        # Native transform variables use evaluated world locations. The axis
        # follows head roll and eye motion without a frame callback.
        axis=make('ShaderNodeCombineXYZ','动态双眼横轴')
        for j,channel in enumerate(('LOC_X','LOC_Y','LOC_Z')):
            fc=axis.inputs[j].driver_add('default_value')
            fc.keyframe_points.clear()
            d=fc.driver
            d.type='SCRIPTED'
            for name,obj in zip(('a','b'),pair):
                var=d.variables.new()
                var.name=name
                var.type='TRANSFORMS'
                dst=var.targets[0]
                dst.id=obj
                dst.transform_type=channel
                dst.transform_space='WORLD_SPACE'
            d.expression='a-b'
        lateral=vec('DOT_PRODUCT',key,vec('NORMALIZE',axis.outputs[0]),label='主光相对面部方向')
        across=mul(x,lateral)
        nl_field=mathop('MULTIPLY_ADD',nl,.25,across,label='绕面渐变')
        side=ramp(nl_field,.25,-.48,'转面半影')
    else:
        side=ramp(nl,.65,-.32,'静态转面')
    front=ramp(mul(y,marks['front']),-.49,-.04,'前脸范围')
    cheeks=mul(mul(front,side),ramp(u,.065,.49,'两颊转面'))
    out=mix(cheeks,original,(.875,.797,.822),'颧骨至下颌柔影')
    # A shallow brow plane, separated from the authored eyeliner.
    socket=spot((.48,-.025*marks['front'],.125),(.385,.38,.165),'眉弓下缘')
    out=mix(socket,out,(.961,.864,.888),'眼窝暖影')
    tip=marks['nose']
    bridge=spot((0.,tip[1]*.81,tip[2]+.125),(.075,.185,.192),'鼻梁')
    out=mix(mul(mul(bridge,lit),highlight_ok),out,(.047,.038,.032),'鼻梁反光','ADD')
    under=spot((.039,tip[1]-.066*marks['front'],tip[2]-.065),(.107,.119,.079),'鼻翼下缘')
    out=mix(under,out,(.926,.824,.821),'鼻底散射')
    if 'lip' in marks:
        c=marks['lip']
        lip=spot(c,(.184,.071,.055),'下唇实际轮廓')
        out=mix(lip,out,(1.,.878,.891),'唇色柔化')
        glint=spot((.042,c[1],c[2]+.007),(.086,.049,.014),'下唇反光带')
        out=mix(mul(mul(lit,glint),highlight_ok),out,(.096,.073,.071),'下唇湿润光','ADD')
    if 'chin' in marks:
        c=marks['chin']
        edge=spot((0.,c[1]+.03*marks['front'],c[2]),(.463,.235,.142),'下巴弧面')
        out=mix(edge,out,(.917,.856,.845),'下颌暖反射')
    if 'ear' in marks:
        ear=spot(marks['ear'],(.24,.325,.34),'耳廓')
        out=mix(ear,out,(1.027,.85,.797),'耳廓透红')
    guarded=mix(mul(colour_ok,.61 if prelit else 1.),original,out,'保留原妆与线条','MIX')
    result=mix(float(strength),original,guarded,'面部精修 1.1','MIX')
    result.node['pvcs_11_mix']=True
    tree.links.new(result,target)
    tree['pvcs_face_planes']=True
    tree['pvcs_planes_dynamic']=bool(pair)
    tree['pvcs_regions']=','.join(k for k in ('nose','lip','ear','chin') if k in marks)
    return dict(changed=True,dynamic=bool(pair),regions=tree['pvcs_regions'])
