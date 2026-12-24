"""FaceKit • Blender 5.3. Shape keys and animation only. No external packages."""
bl_info={'name':'FaceKit 中文表情库','version':(1,0,0),'blender':(5,3,0),'category':'Animation','location':'3D View > N > 表情库'}
import bpy as b, json, struct, csv, math, re, unicodedata
from pathlib import Path
from bpy_extras.io_utils import ImportHelper
from bpy.props import StringProperty,FloatProperty,BoolProperty,EnumProperty
MAP={
'皱眉':'怒り','愁眉':'困る','笑眉':'にこり','挑眉左':'上左','挑眉右':'上右','压眉左':'下左','压眉右':'下右','眉心':'入',
'眨眼左':'まばたき左|ウィンク２|ウィンク','眨眼右':'まばたき右|ウィンク２右|ウィンク右','双眼闭合':'まばたき','弯眼笑':'笑い','眯眼':'じと目','睁大':'びっくり','锐眼':'キリッ','悲眼':'悲しい目','瞳孔缩小':'瞳小','柔眼':'笑い目',
'看左':'Left','看右':'Right','看上':'Up','看下':'Down',
'笑左':'口角上げ左','笑右':'口角上げ右','撇左':'口角下げ左','撇右':'口角下げ右','嘴偏左':'口左','嘴偏右':'口右',
'A':'あ','I':'い','U':'う','E':'え','O':'お','M':'ん','圆唇':'口横狭げ|口横縮小'}
VOICES=('A','I','U','E','O','M','圆唇')
SETS={
'中性':{},
'浅笑':{'笑眉':.34,'柔眼':.25,'笑左':.6,'笑右':.6},
'开怀':{'笑眉':.7,'弯眼笑':.96,'笑左':.92,'笑右':.92},
'坚定':{'皱眉':.53,'锐眼':.38,'笑左':.16,'笑右':.16},
'不悦':{'皱眉':.74,'眯眼':.39,'撇左':.32,'撇右':.32},
'担心':{'愁眉':.62,'悲眼':.36,'撇左':.27,'撇右':.27},
'惊讶':{'挑眉左':.78,'挑眉右':.76,'睁大':.85,'瞳孔缩小':.24},
'疑惑':{'挑眉左':.79,'压眉右':.32,'眯眼':.19,'嘴偏右':.18},
'轻蔑':{'挑眉右':.65,'眯眼':.62,'笑右':.88,'笑左':.1},
'无奈':{'愁眉':.56,'眯眼':.52,'笑左':.25,'笑右':.2},
'俏皮':{'挑眉右':.44,'眨眼左':1.,'笑左':.74,'笑右':.88},
'冷静':{'锐眼':.26,'眯眼':.27,'压眉左':.18,'压眉右':.18},
'期待':{'挑眉左':.46,'挑眉右':.51,'睁大':.34,'笑左':.53,'笑右':.53}}
def mesh(c):
    ob=c.active_object
    if ob and ob.type=='MESH' and ob.data.shape_keys:return ob
    return max((o for o in c.scene.objects if o.type=='MESH' and o.data.shape_keys),key=lambda o:len(o.data.shape_keys.key_blocks),default=None)
def channels(ob):
    if not ob:raise ValueError('请选择带形态键的角色网格')
    keys=ob.data.shape_keys.key_blocks
    return {name:next(keys[t] for t in names.split('|') if t in keys) for name,names in MAP.items() if any(t in keys for t in names.split('|'))}
def custom(o):return json.loads(o.get('FaceKit.user','{}'))
def put(k,x,f=None):
    k.value=max(k.slider_min,min(k.slider_max,float(x)))
    if f is not None:k.keyframe_insert(data_path='value',frame=f,group='FaceKit')
def pose(ob,preset,gain=1.,f=None,layer=False):
    keys=channels(ob)
    vals={**SETS,**custom(ob)}[preset] if isinstance(preset,str) else preset
    for name,key in keys.items():
        if name in VOICES:continue
        if layer and name not in vals:continue
        put(key,gain*vals.get(name,0),f)
def blink(ob,start,duration=4):
    keys=channels(ob)
    for t,v in [(0,0),(.4,1),(.6,1),(1,0)]:
        for name in ('眨眼左','眨眼右','弯眼笑','眯眼','睁大','锐眼','悲眼','柔眼'):
            if name in keys:
                k=keys[name];put(k,k.value if t==0 else init[name]*(1-v),start+round(duration*t))
        if t==0:init={n:k.value for n,k in keys.items()}
        put(keys['双眼闭合'],v,start+round(duration*t))
def track(ob,fps,rows,start=1,gain=1.):
    # Accept timestamped pinyin, approximate Mandarin finals with the available MMD vowels.
    ks=channels(ob);events={};last=0
    def event(t,d):
        frame=start+round(t*fps)
        events[frame]={k:gain*v for k,v in d.items()}
    for row in rows:
        a,z=float(row['start']),float(row['end'])
        if not 0<=a<z or a+1e-5<last:raise ValueError('时间必须递增且不能重叠')
        syl=row['pinyin'].lower().strip().replace('ü','v').replace('u:','v')
        syl=re.sub('[1-5]$','',syl)
        syl=re.sub('^yu','v',syl);syl=re.sub('^([jqx])u',r'\1v',syl)
        syl=re.sub('^w','u',syl);syl=re.sub('^y','i',syl)
        vow=re.sub('^(zh|ch|sh|[bpmfdtnlgkhjqxrzcsy])','',syl)
        if vow.endswith('ong'):vow='o'
        vow=re.sub('(ng|n|r)$','',vow)
        phones=[v for v in vow if v in 'aiueov']
        if not phones:raise ValueError('请用无声调拼音 '+syl)
        def shape(v):return {'a':{'A':.88},'i':{'I':.63},'u':{'U':.73},'e':{'E':.67},'o':{'O':.7},'v':{'U':.48,'I':.2}}[v]
        if a-last>.095 or not events:event(max(0,a-.055),{})
        if syl[0] in 'bpm':event(a,{'M':.62})
        for j,v in enumerate(phones):
            q=.38 if len(phones)==1 else (.19+.53*j/(len(phones)-1))
            if syl[0] in 'bpm':q=max(.27,q)
            event(a+(z-a)*q,shape(v))
        if z-a>.18:event(z-.038,{k:v*.72 for k,v in shape(phones[-1]).items()})
        last=z
    if not events:raise ValueError('没有音节')
    event(last+.04,{})
    for frame,d in sorted(events.items()):
        for n in VOICES:
            if n in ks:put(ks[n],d.get(n,0),frame)
    return max(events)
def import_vmd(ob,path,fps,start=1,gain=1.,part='UPPER'):
    data=Path(path).read_bytes()
    if not data.startswith(b'Vocaloid Motion Data 0002'):raise ValueError('需要 VMD 0002 文件')
    u=lambda offset:struct.unpack_from('<I',data,offset)[0]
    off=54+111*u(50)
    if off+4>len(data):raise ValueError('骨骼记录不完整')
    count=u(off);off+=4
    if off+23*count>len(data):raise ValueError('表情记录不完整')
    norm=lambda t:unicodedata.normalize('NFKC',t).casefold()
    target={norm(k.name):k for k in ob.data.shape_keys.key_blocks[1:]}
    ks=channels(ob);speech={k.name for n,k in ks.items() if n in VOICES}
    hits={};miss=set()
    for i in range(count):
        raw,t,x=struct.unpack_from('<15sIf',data,off+i*23)
        name=raw.split(b'\0')[0].decode('cp932','replace')
        k=target.get(norm(name))
        if k is None:miss.add(name);continue
        if part=='UPPER' and k.name not in {v.name for n,v in ks.items() if n not in VOICES and not n.startswith(('笑左','笑右','撇','嘴'))}:continue
        if part=='LIPS' and k.name not in speech:continue
        if not math.isfinite(x):continue
        hits.setdefault(k.name,{})[start+round(t*fps/30)]=x*gain
    if not hits:raise ValueError('没有匹配的形态键。检查 VMD 表情轨及导入区域。未匹配 '+str(sorted(miss)[:6]))
    for name,points in hits.items():
        for fr,x in sorted(points.items()):put(ob.data.shape_keys.key_blocks[name],x,fr)
    return {'channels':list(hits),'unmatched':sorted(miss),'end':max(max(d) for d in hits.values())}
def duplicate_action(ob):
    data=ob.data.shape_keys.animation_data
    if data and data.action:
        a=data.action;a.use_fake_user=True;data.action=a.copy()
def fps(s):return s.render.fps/s.render.fps_base
def read_csv(file):
    with open(file,encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))


class FACEKIT_OT_action(b.types.Operator):
    bl_idname='facekit.action'
    bl_label='表情操作'
    bl_options={'REGISTER','UNDO'}
    op:StringProperty()
    def execute(self,c):
        ob=mesh(c);s=c.scene;f=s.frame_current
        try:
            keys=channels(ob)
            if self.op=='save':
                name=s.fk_name.strip()
                if not name or name in SETS:raise ValueError('请另取一个预设名')
                db=custom(ob);db[name]={n:round(k.value,4) for n,k in keys.items() if n not in VOICES and abs(k.value)>.0001}
                ob['FaceKit.user']=json.dumps(db,ensure_ascii=False)
            elif self.op=='blink':blink(ob,f,max(4,round(.19*fps(s))))
            elif self.op in ('key','lipkey','close'):
                for n,k in keys.items():
                    if (self.op=='key')!=(n not in VOICES):continue
                    put(k,0 if self.op=='close' else k.value,f if self.op!='close' or s.fk_insert else None)
            elif self.op=='copy':
                duplicate_action(ob)
            else:pose(ob,self.op,s.fk_gain,f if s.fk_insert else None,s.fk_layer and self.op!='中性')
            c.view_layer.update()
        except Exception as e:
            self.report({'ERROR'},str(e));return {'CANCELLED'}
        return {'FINISHED'}
class FACEKIT_OT_import(b.types.Operator,ImportHelper):
    bl_idname='facekit.import_track'
    bl_label='导入面部轨道'
    bl_options={'REGISTER','UNDO'}
    filename_ext=''
    filter_glob:StringProperty(default='*.vmd;*.csv',options={'HIDDEN'})
    def execute(self,c):
        ob=mesh(c);s=c.scene
        try:
            keys=channels(ob);duplicate_action(ob)
            if self.filepath.lower().endswith('.vmd'):
                info=import_vmd(ob,self.filepath,fps(s),s.frame_current,s.fk_volume,s.fk_area)
                text='导入 %d 通道，未匹配 %d 个名称'%(len(info['channels']),len(info['unmatched']))
                print(info);end=info['end']
            else:
                end=track(ob,fps(s),read_csv(self.filepath),s.frame_current,s.fk_volume)
                text='已写入音节口型'
            s.frame_end=max(s.frame_end,end);s.frame_set(s.frame_current)
            self.report({'INFO'},text)
        except Exception as e:
            self.report({'ERROR'},str(e));return {'CANCELLED'}
        return {'FINISHED'}
class FACEKIT_PT_panel(b.types.Panel):
    bl_idname='FACEKIT_PT_panel'
    bl_label='表情库 · FaceKit'
    bl_category='表情库'
    bl_space_type='VIEW_3D'
    bl_region_type='UI'
    def draw(self,c):
        ui=self.layout;s=c.scene;ob=mesh(c)
        if not ob:
            ui.label(text='请选择有形态键的网格');return
        ks=channels(ob)
        ui.label(text=ob.name+'  ·  '+str(len(ks))+' 通道')
        ui.prop(s,'fk_gain',slider=True)
        row=ui.row();row.prop(s,'fk_layer');row.prop(s,'fk_insert')
        def op(row,name,task=None):row.operator('facekit.action',text=name).op=task or name
        grid=ui.grid_flow(columns=3,even_columns=True,align=True)
        for name in list(SETS)+list(custom(ob)):op(grid,name)
        row=ui.row();row.prop(s,'fk_name',text='');op(row,'存为预设','save')
        row=ui.row();op(row,'表情打帧','key');op(row,'插入眨眼','blink')
        for name,ns in [('眉毛',list(MAP)[:8]),('眼睛',list(MAP)[8:17]),('视线',list(MAP)[17:21]),('嘴角',list(MAP)[21:27]),('口型',VOICES)]:
            h,body=ui.panel('FaceKit_'+name,default_closed=True)
            h.label(text=name)
            if body:
                for n in ns:
                    if n in ks:body.prop(ks[n],'value',text=n,slider=True)
        row=ui.row();op(row,'口型打帧','lipkey');op(row,'合唇复位','close')
        box=ui.box();box.label(text='从当前帧开始 · 导入后请另存')
        box.prop(s,'fk_area');box.prop(s,'fk_volume')
        box.operator('facekit.import_track',text='导入 VMD 或音节 CSV')
        op(ui,'复制当前表情动作再编辑','copy')
classes=(FACEKIT_OT_action,FACEKIT_OT_import,FACEKIT_PT_panel)
props=('fk_gain','fk_layer','fk_insert','fk_name','fk_area','fk_volume')
def register():
    for cls in classes:
        old=getattr(b.types,cls.__name__,None)
        if old:b.utils.unregister_class(old)
        b.utils.register_class(cls)
    s=b.types.Scene
    s.fk_gain=FloatProperty(name='预设力度',default=1,min=0,max=1.5)
    s.fk_layer=BoolProperty(name='局部叠加',description='只替换本预设指定的通道，其余保持不变')
    s.fk_insert=BoolProperty(name='预设打帧')
    s.fk_name=StringProperty(name='自定义名称',default='表情 01')
    s.fk_area=EnumProperty(name='VMD',items=[('UPPER','眉眼与视线','保留台词'),('LIPS','只取口型','按元音映射'),('ALL','全部匹配形态键','包含其他同名形态键')])
    s.fk_volume=FloatProperty(name='导入力度',default=1,min=0,max=1.5)
def unregister():
    for k in props:
        if hasattr(b.types.Scene,k):delattr(b.types.Scene,k)
    for cls in reversed(classes):b.utils.unregister_class(cls)
if __name__=='__main__':register()
