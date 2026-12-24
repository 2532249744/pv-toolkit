"""Independent shot tools for Blender 5.3 EEVEE."""
bl_info={'name':'PV Studio | Eyes & Lighting','version':(1,0,0),'blender':(5,3,0),'category':'Render','location':'3D View > N > PV Studio'}
import bpy as b
import math,os,sys,json,re,copy,fnmatch
from pathlib import Path
from mathutils import Vector as V
from math import sin,cos,radians,degrees,acos
PFX='PVS '
def merge(a,d):
    out=copy.deepcopy(a)
    for k,v in d.items():
        out[k]=merge(out[k],v) if k in out and isinstance(out[k],dict) and isinstance(v,dict) else copy.deepcopy(v)
    return out
def clip(x,a=0,z=1):return min(z,max(a,x))
def color(c):
    if not isinstance(c,str):return V(c)
    return V(tuple(x/3294.6 if x<=10 else ((x/255+.055)/1.055)**2.4 for x in bytes.fromhex(c.lstrip('#'))))
def lum(c):return V(c[:3]).dot(V((.2126,.7152,.0722)))
def unknown(d,allowed):
    if set(d)-set(allowed):raise ValueError('未知字段 '+str(set(d)-set(allowed)))
def tag(n,name,x,y):
    n.name=PFX+name;n.label=name;n.location=(x,y);return n
def find_head(s,name=''):
    if name:return s.objects[name]
    found=[o for o in s.objects if o.type=='EMPTY' and ('HEAD' in o.name or '头部朝向' in o.name)]
    if len(found)!=1:raise ValueError('Specify head by object name. Found '+str([o.name for o in found]))
    return found[0]
def lamps(s):
    all_l=[o for o in s.objects if 'pv_id' in o and o.type=='LIGHT']
    if len(set(o['pv_id'] for o in all_l))!=len(all_l):raise ValueError('Duplicate pv_id')
    return {o['pv_id']:o for o in all_l}
# Assign only explicitly isolated features. Object:material patterns override guesses.
rules={
 'brow':r'eyebrow|眉毛|眉线|^brow$',
 'lash':r'eyelash|睫毛|眼线|^lash$',
 'eye':r'eyewhite|iris|sclera|眼白|瞳孔|虹膜|眼球|[ •]eye(?:_|\b)|^eye$',
 'hair':r'\bbangs?\b|hair_bangs|刘海|前髪',
 'face':r'• face_?$|^face_?$|脸部|顔肌'}
def classify(ob,m,over):
    for role,patterns in over.items():
        if isinstance(patterns,str):patterns=[patterns]
        if any(fnmatch.fnmatchcase(m.name,p) or fnmatch.fnmatchcase(ob.name+':'+m.name,p) for p in patterns):return role
    for role,regex in rules.items():
        if re.search(regex,m.name,re.I):return role
    return 'skip'
def scan(s,over):
    unknown(over,[*rules,'skip'])
    slots=[];report={k:[] for k in rules}
    for ob in list(s.objects):
        if ob.type not in ('MESH','CURVE','SURFACE') or ob.hide_render:continue
        for slot in ob.material_slots:
            m=slot.material
            if not m or not m.node_tree:continue
            role=classify(ob,m,over)
            if role=='skip':continue
            slots.append((ob,slot,m,role));report[role].append(ob.name+':'+m.name)
    return slots,report
def install_eye(s,over):
    if s.get('pvs_installed'):raise ValueError('Use the original scene to build a new variant.')
    if len(s.view_layers)!=1:raise ValueError('Expected one input View Layer for the eye module.')
    slots,report=scan(s,over)
    if not report['hair'] or not any(report[k] for k in ['brow','lash','eye']):raise ValueError('Map separate eye and bang materials via map. '+str(report))
    primary=s.view_layers[0]
    original=b.data.collections.new('PVS Beauty');behind=b.data.collections.new('PVS Behind bangs')
    s.collection.children.link(original);s.collection.children.link(behind)
    # Keep unrelated scene geometry in both layers to occlude hidden features.
    material_cache={};hair_objects=set()
    for ob,slot,m,role in slots:
        if (m,role) not in material_cache:
            nmat=m.copy();nmat.name='PVS '+role+' | '+m.name
            nt=nmat.node_tree
            n=nt.nodes.new('ShaderNodeOutputAOV');n.location=(10,480)
            n.aov_name='PVSurface' if role in ('face','hair') else 'PVDetails'
            n.inputs['Color'].default_value={'hair':(1,0,0,1),'face':(0,1,0,1),'brow':(1,0,0,1),'lash':(0,1,0,1),'eye':(0,0,1,1)}[role]
            material_cache[m,role]=nmat
        slot.link='OBJECT';slot.material=material_cache[m,role]
        if role=='hair':hair_objects.add(ob)
    empty=b.data.materials.new('PVS Invisible fringe');empty.use_nodes=True
    t=empty.node_tree;t.nodes.clear()
    t.links.new(t.nodes.new('ShaderNodeBsdfTransparent').outputs[0],t.nodes.new('ShaderNodeOutputMaterial').inputs[0])
    for ob in hair_objects:
        twin=ob.copy();twin.name='PVS Lift | '+ob.name;behind.objects.link(twin)
        for slot in twin.material_slots:
            if slot.material and slot.material.name.startswith('PVS hair |'):
                slot.link='OBJECT';slot.material=empty
        # A separate projected hull must not mask the eye layer.
        for mod in twin.modifiers:
            if mod.type=='SOLIDIFY' and mod.use_flip_normals:mod.show_render=False;mod.show_viewport=False
        old=list(ob.users_collection)
        original.objects.link(ob)
        for c in old:c.objects.unlink(ob)
    aux=s.view_layers.new('PVS Detail')
    primary.layer_collection.children[behind.name].exclude=True
    aux.layer_collection.children[original.name].exclude=True
    for layer,name in [(primary,'PVSurface'),(aux,'PVDetails')]:
        aov=layer.aovs.add();aov.name=name;aov.type='COLOR';layer.update_render_passes()
    tree=s.compositing_node_group
    if not tree or not s.render.use_compositing:
        tree=b.data.node_groups.new('PVS Composite','CompositorNodeTree');s.compositing_node_group=tree
        tree.interface.new_socket(name='Image',in_out='OUTPUT',socket_type='NodeSocketColor')
        raw=tree.nodes.new('CompositorNodeRLayers');raw.layer=primary.name
        tree.links.new(raw.outputs['Image'],tree.nodes.new('NodeGroupOutput').inputs[0])
    s.render.use_compositing=True
    def node(kind,label,x,y):return tag(tree.nodes.new(kind),label,x,y)
    src=next(n for n in tree.nodes if n.type=='R_LAYERS' and n.layer==primary.name and n.outputs['Image'].is_linked)
    targets=[li.to_socket for li in src.outputs['Image'].links]
    src.location=(-2850,450)
    extra=node('CompositorNodeRLayers','Behind',-2850,-380);extra.layer=aux.name
    for lay in (primary,aux):lay.update_render_passes()
    def link(x,dst):
        if isinstance(x,b.types.NodeSocket):tree.links.new(x,dst)
        else:dst.default_value=x
    def mathnode(op,a,d,name,x,y):
        n=node('ShaderNodeMath',name,x,y);n.operation=op;link(a,n.inputs[0]);link(d,n.inputs[1]);return n.outputs[0]
    def blend(a,d,f,name,x,y,mode='MIX'):
        n=node('ShaderNodeMix',name,x,y);n.data_type='RGBA';n.blend_type=mode
        link(f,n.inputs[0]);link(a,n.inputs[6]);link(d,n.inputs[7]);return n.outputs[2]
    def parts(inp,title,y):
        n=node('CompositorNodeSeparateColor',title,-2580,y);link(inp,n.inputs[0]);return n.outputs
    hair,face=parts(src.outputs['PVSurface'],'Hair / Face',-50)[:2]
    channels=parts(extra.outputs['PVDetails'],'Brow / Lash / Eye',-580)
    strengths=[mathnode('MULTIPLY',ch,0,n,-2330,-520-j*195) for j,(ch,n) in enumerate(zip(channels,['brow','lash','eye']))]
    combined=mathnode('ADD',mathnode('ADD',*strengths[:2],'Lines',-2110,-510),strengths[2],'Features',-1900,-550)
    reveal=mathnode('MULTIPLY',hair,combined,'Overlap',-1660,-510)
    tr=node('CompositorNodeTranslate','offset',-2310,60);link(hair,tr.inputs[0])
    blur=node('CompositorNodeBlur','soft',-2080,60);link(tr.outputs[0],blur.inputs[0])
    shade=mathnode('MULTIPLY',face,blur.outputs[0],'Face only',-1830,60)
    strength=mathnode('MULTIPLY',shade,0,'shadow',-1610,60)
    dark=blend(src.outputs['Image'],(.59,.34,.43,1),strength,'shade',-1360,160,'MULTIPLY')
    final=blend(dark,extra.outputs['Image'],reveal,'reveal',-1100,0)
    for dst in targets:tree.links.new(final,dst)
    s['pvs_installed']=True
    return report


def frame_set(path,owner,value,f,anim):
    if path=='Width':
        owner[path]=value;owner.update_tag();path='["Width"]'
    else:setattr(owner,path,value)
    if anim:owner.keyframe_insert(data_path=path,frame=f)
def space(s,head):
    cam=s.camera
    M=head.matrix_world
    pos=M.translation.copy()
    forward=(M.to_3x3()@V((0,-1,0))).normalized()
    up=(M.to_3x3()@V((0,0,1))).normalized()
    right=up.cross(forward).normalized()
    camrot=cam.matrix_world.to_quaternion()
    view=(cam.matrix_world.translation-pos).normalized() if cam.data.type!='ORTHO' else camrot@V((0,0,1))
    return pos,forward,up,right,view,camrot@V((1,0,0)),camrot@V((0,1,0))
def smooth(a,z,v):
    q=clip((v-a)/max(.001,z-a));return q*q*(3-2*q)
def set_eye(s,head,job,frame,anim):
    cfg=merge(dict(brow=.64,lash=.45,eye=.19,start=14,end=63,shadow=.28,tint='#B46478',offset=1.45,blur=.46,dx=0,dy=0,gain=1),job)
    unknown(job,'brow lash eye start end shadow tint offset blur dx dy gain enabled'.split())
    if not 0<=cfg['start']<cfg['end']<=180:raise ValueError('start < end required')
    pos,F,U,R,Vw,X,Y=space(s,head)
    angle=degrees(acos(clip(F.dot(Vw),-1,1)))
    gate=(1-smooth(cfg['start'],cfg['end'],angle))*cfg['gain'] if cfg.get('enabled',True) else 0
    t=s.compositing_node_group
    def param(node,i,value):
        frame_set('default_value',t.nodes[PFX+node].inputs[i],value,frame,anim)
    for key in ['brow','lash','eye']:param(key,1,clip(gate*cfg[key]))
    lamp=lamps(s).get('key') or next((o for o in s.objects if o.type=='LIGHT' and o.data.type=='SUN'),None)
    L=lamp.matrix_world.to_quaternion()@V((0,0,1)) if lamp else V((.3,-.5,.81))
    # Size is a percentage of projected head proxy width. Offsets follow the camera basis.
    from bpy_extras.object_utils import world_to_camera_view
    proj=lambda p:world_to_camera_view(s,s.camera,p)
    d=abs(proj(pos+X*.20).x-proj(pos).x)*s.render.resolution_x*s.render.resolution_percentage*.0001
    px=clip(d,.01,35)
    param('offset',1,px*(cfg['dx']-cfg['offset']*L.dot(X)))
    param('offset',2,px*(cfg['dy']-cfg['offset']*L.dot(Y)))
    param('soft',1,(max(0,px*cfg['blur']),)*2)
    param('shade',7,tuple(color(cfg['tint']))+(1,))
    param('shadow',1,clip(cfg['shadow'])*float(cfg.get('enabled',True)))
    return dict(angle=round(angle,2),visibility=round(gate,3),shadow_scale=round(px,2))
def world_info(s):
    tree=s.world.node_tree if s.world else None
    bg=next((n for n in tree.nodes if n.type=='BACKGROUND'),None) if tree else None
    if not bg:return V((.1,.1,.1)),None
    return color(bg.inputs[0].default_value[:3])*bg.inputs[1].default_value,bg
def direction(az,el,front,right):
    h=radians(az);v=radians(el)
    return (front*cos(h)*cos(v)+right*sin(h)*cos(v)+V((0,0,1))*sin(v)).normalized()
styles={
 'portrait':(35,26,2.26,1.22,2.45,'#FFEDE4','#B5CAFF','#9CE7FF','#FFB484'),
 'dusk':(-58,17,2.12,1.41,3.25,'#FFBE83','#97ACFF','#FF9142','#FFCBAA'),
 'moon':(50,34,1.58,1.19,3.42,'#B2C8FF','#D987AB','#9AAAFF','#7AE5FF'),
 'action':(-45,43,2.24,.95,3.85,'#FFD5B9','#AA99FF','#FF6B54','#81E9FF')}
def isolate(s):
    # Break both ambient and visibility dependence on native EEVEE lighting.
    # Only operates in the derived shot. Keep old nodes in the graph for inspection.
    found=[g for g in b.data.node_groups if g.name=='PV3 • Inputs']
    if len(found)!=1:raise ValueError('Expected a single PV3 Inputs node group')
    g=found[0]
    end=next(n for n in g.nodes if n.type=='GROUP_OUTPUT')
    for k in ['Visibility','Sky']:
        socket=end.inputs[k]
        for li in list(socket.links):g.links.remove(li)
    end.inputs['Visibility'].default_value=1
    amb=tag(g.nodes.new('ShaderNodeRGB'),'Character ambient',-270,-1170)
    g.links.new(amb.outputs[0],end.inputs['Sky'])
    for ob in lamps(s).values():
        d=ob.data
        for k in ('diffuse_factor','specular_factor','volume_factor','transmission_factor'):
            if hasattr(d,k):setattr(d,k,0.)
        d.use_shadow=False
    s['PVS lighting']='isolated'
def auto_light(s,head,cfg,frame,anim):
    unknown(cfg,'enabled mode ambient ambient_power style side follow azimuth elevation exposure contrast rim_power scene_mix adapt lock face_lift face_offset face_radius face_color lights'.split())
    lights=lamps(s)
    if not all(k in lights for k in ('key','fill','rimL','rimR','fx4')):raise ValueError('Lighting needs the PV3 rig')
    pos,F,U,R,Vw,X,Y=space(s,head)
    def flat(v):
        x=V((v.x,v.y,0))
        return x.normalized() if x.length>.001 else V((0,-1,0))
    front=flat(flat(Vw).lerp(flat(F),clip(cfg.get('follow',.21))))
    right=V((0,0,1)).cross(front)
    yaw,elev,power,fill,rim,kc,fc,lc,rc=styles[cfg.get('style','portrait')]
    isolated=s.get('PVS lighting')=='isolated'
    scene,bg=world_info(s)
    if isolated:
        scene=color(cfg.get('ambient','#BBC7F3'))*cfg.get('ambient_power',.195)
        g=next(g for g in b.data.node_groups if g.name=='PV3 • Inputs')
        frame_set('default_value',g.nodes[PFX+'Character ambient'].outputs[0],tuple(scene)+(1,),frame,anim)
    manual=cfg.get('lights',{})
    unknown(manual,[*lights,'env'])
    if isolated and 'env' in manual:raise ValueError('Use ambient / ambient_power in isolated mode')
    if 'env' in manual and bg and 'env' not in cfg.get('lock',[]):
        d=manual['env'];unknown(d,['color','power'])
        if 'color' in d:frame_set('default_value',bg.inputs[0],tuple(color(d['color']))+(1,),frame,anim)
        if 'power' in d:frame_set('default_value',bg.inputs[1],d['power'],frame,anim)
        scene,bg=world_info(s)
    adapt=clip(cfg.get('adapt',.68))
    tint=scene/max(.0001,max(scene)) if max(scene)>.001 else V((1,1,1))
    gain=2**clip(cfg.get('exposure',0),-6,6)
    balance=clip((.124-lum(scene))*.96,-.43,.26)*adapt
    gain*=1+balance
    mix=clip(cfg.get('scene_mix',.19))
    contrast=clip(cfg.get('contrast',1),.2,4)
    side=cfg.get('side','preset')
    if side not in ['left','right','preset','auto']:raise ValueError(side)
    if side=='auto' and not isolated:
        # Prefer the brightest non-rig practical. Fall back to the incoming art direction.
        candidates=[o for o in s.objects if o.type=='LIGHT' and 'pv_id' not in o and not o.hide_render and o.data.energy>0]
        if candidates:
            def score(o):return o.data.energy*lum(o.data.color) / (1 if o.data.type=='SUN' else max(.02,(o.matrix_world.translation-pos).length_squared)*12)
            best=max(candidates,key=score)
            vec=best.matrix_world.to_quaternion()@V((0,0,1)) if best.data.type=='SUN' else best.matrix_world.translation-pos
            side='right' if right.dot(vec)>0 else 'left'
    if side in ('left','right'):yaw=abs(yaw)*(-1 if side=='left' else 1)
    yaw=cfg.get('azimuth',yaw);elev=cfg.get('elevation',elev)
    rim=cfg.get('rim_power',rim)
    def direct(y,p,e,c,blend=0):
        return dict(dir=direction(y,p,front,right),power=e*gain,color=color(c).lerp(tint,blend))
    plan={'key':direct(yaw,elev,power,kc,mix*.3),'fill':direct(-48 if yaw>0 else 48,9,fill/contrast,fc,mix),
          'rimL':direct(-119,24,rim,lc,mix*.38),'rimR':direct(119,16,rim*.8,rc,mix*.38)}
    # Camera-relative soft point follows the actual animated head, including root movement.
    if cfg.get('face_lift',12) is not None:
        xyz=cfg.get('face_offset',[0,.19,.04])
        plan['fx4']=dict(pos=pos+X*xyz[0]+Vw*xyz[1]+Y*xyz[2],color=cfg.get('face_color','#FFEBDB'),
                         power=cfg.get('face_lift',12)*gain,radius=cfg.get('face_radius',.34))
    for ident,patch in manual.items():
        if ident!='env':plan[ident]={**plan.get(ident,{}),**patch}
    lock=cfg.get('lock',[])
    if not isinstance(lock,list) or set(lock)-set([*lights,'env']):raise ValueError('Unknown lock')
    info={}
    for k,d in plan.items():
        if k in lock:continue
        ob=lights[k];light=ob.data
        unknown(d,['color','power']+(['dir'] if light.type=='SUN' else ['pos','radius'])+(['width'] if k.startswith('rim') else []))
        if 'dir' in d:
            z=V(d['dir'])
            if z.length<.0001:raise ValueError('Empty light vector')
            frame_set('rotation_euler',ob,z.to_track_quat('Z','Y').to_euler('XYZ',ob.rotation_euler),frame,anim)
        if 'power' in d:frame_set('energy',light,max(0,d['power']),frame,anim)
        if 'color' in d:frame_set('color',light,color(d['color']),frame,anim)
        if 'pos' in d:frame_set('location',ob,d['pos'],frame,anim)
        if 'radius' in d:frame_set('cutoff_distance',light,max(.001,d['radius']),frame,anim)
        if 'width' in d:frame_set('Width',ob,clip(d['width'],.01,.95),frame,anim)
        info[k]=round(light.energy,3)
    b.context.view_layer.update()
    return dict(energy=info,ambient=round(lum(scene),3),linked_world=bool(bg and (bg.inputs[0].is_linked or bg.inputs[1].is_linked)))


def aim(s,d,f,anim):
    unknown(d,['pos','target','roll','lens'])
    cam=s.camera
    if 'pos' in d:frame_set('location',cam,d['pos'],f,anim)
    if 'target' in d:
        from mathutils import Quaternion
        q=(V(d['target'])-cam.location).to_track_quat('-Z','Y')@Quaternion((0,0,1),radians(d.get('roll',0)))
        frame_set('rotation_euler',cam,q.to_euler('XYZ',cam.rotation_euler),f,anim)
    elif 'roll' in d:raise ValueError('roll requires target')
    if 'lens' in d:frame_set('lens',cam.data,d['lens'],f,anim)
    b.context.view_layer.update()
def report_image(s,head,path):
    from bpy_extras.object_utils import world_to_camera_view
    import numpy as np
    m=b.data.images.load(str(path),check_existing=False)
    try:
        w,h=m.size
        pos,F,U,R,_,X,Y=space(s,head)
        def xy(p):
            v=world_to_camera_view(s,s.camera,p)
            return np.array([v.x*w,v.y*h])
        center=xy(pos+F*.07+U*.005);size=max(3,np.linalg.norm(xy(pos+X*.06)-xy(pos)))
        a=np.empty(w*h*4,'f');m.pixels.foreach_get(a)
        x,y=center.round().astype(int);r=round(size)
        report=dict(face_center_px_bottom_left=[int(x),int(y)],sample_radius_px=int(r))
        if not 0<=x<w or not 0<=y<h:return dict(**report,warning='head offscreen')
        crop=a.reshape((h,w,4))[max(0,y-r):y+r,max(0,x-r):x+r,:3]
        l=crop@np.array([.2126,.7152,.0722])
        mid=round(float(np.median(l)),3);hot=round(float(np.mean(crop.max(axis=2)>.985)),3)
        report.update(median=mid,clipped_channels_fraction=hot)
        if hot>.18:report['warning']='bright crop: lower exposure or face_lift'
        elif mid<.24:report['warning']='dark crop: inspect hair occlusion or raise face_lift'
        return report
    finally:b.data.images.remove(m)
def execute(job,dest):
    s=b.context.scene
    unknown(job,['source','eyes','light','camera','head','frames','quality','bake','fix','map','save','render','size','inspect'])
    dest=Path(dest);dest.mkdir(parents=True,exist_ok=True)
    def dump(k,v):(dest/k).write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf8')
    dump('job.json',job)
    data={'input':b.data.filepath,'frames':{},'lights':list(lamps(s))}
    def dump_report():dump('report.json',data)
    if job.get('inspect'):
        data['materials']=sorted({sl.material.name for ob in s.objects for sl in ob.material_slots if sl.material})
        data['objects']=[o.name for o in s.objects if o.type in ('EMPTY','MESH','CAMERA','ARMATURE')]
        data['roles']=scan(s,job.get('map',{}))[1];dump_report();return
    frames=job.get('frames',[s.frame_current])
    if not frames or not all(type(f)==int for f in frames):raise ValueError('frames must be integers')
    track=sorted(set(frames))
    if 'bake' in job:
        lo,hi=job['bake']
        if hi<lo or lo<0:raise ValueError('bake=[first,last]')
        track=sorted(set(track)|set(range(lo,hi+1)))
    fixes=job.get('fix',{})
    if set(fixes)-set(map(str,track)):raise ValueError('Per-frame fix outside frames/bake range')
    anim=len(track)>1
    if anim:s.frame_end=max(s.frame_end,track[-1])
    if 'size' in job:s.render.resolution_x,s.render.resolution_y=job['size']
    scale,samples={'draft':(50,8),'final':(100,40),'high':(100,80),'test':(35,4)}[job.get('quality','draft')]
    s.render.resolution_percentage=scale;s.eevee.taa_render_samples=samples
    if hasattr(s.render.image_settings,'media_type'):s.render.image_settings.media_type='IMAGE'
    s.render.image_settings.file_format='PNG';s.render.image_settings.color_mode='RGBA'
    s.render.filepath='//output_'
    if s.render.engine!='BLENDER_EEVEE':raise ValueError('EEVEE required')
    head=find_head(s,job.get('head'))
    use_eyes=job.get('eyes',{}).get('enabled',False)
    use_light=job.get('light',{}).get('enabled',False)
    if use_light:
        mode=job['light'].get('mode','isolated')
        if mode not in ['isolated','scene']:raise ValueError('light.mode must be isolated or scene')
        data['mode']=mode
        if mode=='isolated':isolate(s)
    if use_eyes:data['roles']=install_eye(s,job.get('map',{}))
    for f in track:
        s.frame_set(f)
        patch=fixes.get(str(f),{})
        unknown(patch,['light','eyes','camera'])
        current=merge(job,patch)
        if 'camera' in current:aim(s,current['camera'],f,anim)
        info={'head':[round(x,4) for x in head.matrix_world.translation]}
        if use_light:
            if current['light'].get('mode','isolated')!=mode:raise ValueError('mode is shot-wide')
            if not current['light'].get('enabled',True):raise ValueError('Use explicit light powers in a per-frame fix')
            info['lighting']=auto_light(s,head,current['light'],f,anim)
        if use_eyes:info['eyes']=set_eye(s,head,current['eyes'],f,anim)
        data['frames'][str(f)]=info
    s.frame_set(frames[0]);dump_report()
    if job.get('save',False):
        b.data.texts.new('PVS Shot.json').write(json.dumps(job,ensure_ascii=False,indent=2))
        b.ops.wm.save_as_mainfile(filepath=str(dest/'shot.blend'),copy=True,compress=True)
    if job.get('render',False):
        for f in frames:
            s.frame_set(f);path=dest/('frame_%04d.png'%f)
            s.render.filepath=str(path);b.ops.render.render(write_still=True)
            if not path.exists():raise RuntimeError('Missing output '+str(path))
            data['frames'][str(f)]['probe']=report_image(s,head,path)
            dump_report()
    print('PV Studio OK',dest,flush=True)
if __name__=='__main__' and '--' in sys.argv:
    args=sys.argv[sys.argv.index('--')+1:]
    execute(json.loads(Path(args[0]).read_text(encoding='utf-8-sig')),args[1])
